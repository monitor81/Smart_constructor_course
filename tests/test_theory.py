import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from services import model_api
from services.course_parser import read_course
from services.theory import DEFAULT_PROMPT, FIELDS, Theory, lecture_context
from services.theory_format import from_markdown, clean_html
from services.theory_review import SCENARIO, concepts, clean_script, problems

ROOT = Path(__file__).resolve().parents[1]


def sample_body(context):
    return '\n\n'.join(name + ' — объяснение на учебном примере.'
                       for name in concepts(context['Обязательные понятия']))


class MemoryCredentials:
    def __init__(self):
        self.keys = {}

    def put(self, key, value):
        self.keys[key] = value
        return 'session'

    def get(self, key, mode=None):
        return self.keys.get(key)

    def delete(self, key):
        self.keys.pop(key, None)


class TheoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.temp.cleanup)
        self.theory = Theory(Path(self.temp.name), 'test')
        self.theory.credentials = MemoryCredentials()
        self.course = read_course(ROOT / 'docs' / 'Карта_курса.md')
        self.l21 = next(l for l in self.course['lectures'] if l['id'] == '2_1')
        self.l22 = next(l for l in self.course['lectures'] if l['id'] == '2_2')
        self.calls = []

    def transport(self, base, key, method, endpoint, payload=None):
        self.calls.append((method, endpoint, payload))
        if method == 'GET':
            return 200, {'data': [{'id': 'model-a'}]}
        context = json.loads(payload['messages'][1]['content'].split('\n', 1)[1])
        return 200, {'choices': [{'message': {'content': '# Заголовок\n\n' + sample_body(context)},
                                   'finish_reason': 'stop'}],
                     'usage': {'prompt_tokens': 123, 'completion_tokens': 45}}

    def model(self):
        return self.theory.save_model({'base': 'https://provider.example/v1/v1', 'model': 'model-a',
                                       'key': 'secret-test-key'}, transport=self.transport)

    def wait(self):
        deadline = time.monotonic() + 10
        while self.theory.running and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertFalse(self.theory.running)

    def test_check_only_models_and_no_secret_in_store(self):
        key = self.model()
        self.assertEqual(self.calls, [('GET', '/models', None)])
        self.assertEqual(self.theory.models()[0]['base'], 'https://provider.example/v1')
        self.assertNotIn('secret-test-key', json.dumps(self.theory.models()))
        with self.theory.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM usage').fetchone()[0], 0)
        with self.assertRaises(ValueError):
            self.theory.save_model({'base': 'https://other.example/v1', 'model': 'model-a'}, key, self.transport)
        self.assertEqual(model_api.check_model('https://x.example', 'k', 'm',
                         lambda *args: (405, None))[0], 'unavailable')
        self.assertEqual(model_api.check_model('https://x.example', 'k', 'm',
                         lambda *args: (200, {'data': []}))[0], 'missing')
        self.assertEqual(model_api.check_model('https://x.example', 'k', 'm',
                         lambda *args: (401, None))[0], 'error')

    def test_address_restrictions(self):
        for value in ('http://example.com', 'https://user:pass@example.com',
                      'https://example.com/v1?key=x', 'https://localhost/v1'):
            with self.assertRaises(ValueError):
                model_api.normalize_base(value)
        for address in ('127.0.0.1', '10.0.0.1', '169.254.169.254', '::1'):
            with patch('services.model_api.socket.getaddrinfo',
                       return_value=[(0, 0, 0, '', (address, 443))]):
                with self.assertRaises(ValueError):
                    model_api.public_addresses('example.com', 443)

    def test_https_transport_paths_and_redirects(self):
        response = type('Response', (), {'status': 200, 'read': lambda self, n: b'{"data":[]}'})()
        connection = type('Connection', (), {
            'request': lambda self, *args, **kwargs: self.sent.append((args, kwargs)),
            'getresponse': lambda self: response, 'close': lambda self: None,
            'sent': []})()
        with patch.object(model_api, 'public_addresses', return_value=['93.184.216.34']), \
                patch.object(model_api, 'PinnedHTTPS', return_value=connection) as connect:
            status, body = model_api.request('https://provider.example/v1/v1', 'secret', 'GET', '/models')
            self.assertEqual((status, body), (200, {'data': []}))
            self.assertEqual(connection.sent[0][0][:2], ('GET', '/v1/models'))
            self.assertEqual(connection.sent[0][1]['headers']['Authorization'], 'Bearer secret')
            self.assertEqual(connect.call_args.args[:3], ('provider.example', 443, '93.184.216.34'))
            response.status = 302
            with self.assertRaises(model_api.ProviderError):
                model_api.request('https://provider.example/v1', 'secret', 'GET', '/models')

    def test_dns_retry_and_manual_recheck_never_generate(self):
        failure = model_api.socket.gaierror(11001, 'temporary DNS failure')
        answer = [(0, 0, 0, '', ('93.184.216.34', 443))]
        with patch.object(model_api.socket, 'getaddrinfo', side_effect=[failure, answer]), \
                patch.object(model_api.time, 'sleep') as sleep:
            self.assertEqual(model_api.public_addresses('provider.example', 443), ['93.184.216.34'])
            sleep.assert_called_once()
        key = self.model()
        self.theory.recheck_model(key, self.transport)
        self.assertEqual(self.calls, [('GET', '/models', None), ('GET', '/models', None)])
        self.assertEqual(self.theory.models()[0]['usage']['input'], 0)

    def test_model_usage_is_scoped_to_provider_and_model(self):
        key = self.model()
        self.theory.start(self.l21, key, 'Промпт', self.transport)
        self.wait()
        self.theory.save_model({'base': 'https://other.example/v1', 'model': 'model-a',
                                'key': 'new-secret'}, key, self.transport)
        self.assertEqual(self.theory.models()[0]['usage']['input'], 0)
        self.assertIsNone(self.theory.models()[0]['generated'])

    def test_context_usage_persistence_and_independent_documents(self):
        key = self.model()
        job = self.theory.start(self.l21, key, 'Мой промпт', self.transport)
        self.wait()
        self.assertEqual(self.theory.draft(job)['state'], 'applied')
        method, endpoint, payload = self.calls[-1]
        self.assertEqual((method, endpoint), ('POST', '/chat/completions'))
        self.assertEqual(payload['messages'][0], {'role': 'system', 'content': 'Мой промпт'})
        context = json.loads(payload['messages'][1]['content'].split('\n', 1)[1])
        self.assertEqual(set(context), set(FIELDS) | {'Номер', 'Название', 'Продолжительность, мин'})
        self.assertEqual(context['Номер'], '2.1')
        self.assertNotIn('Связи с другими лекциями', context)
        self.assertNotIn(self.l22['title'], context['Название'])
        self.theory.record_usage(job, key, 'model-a', {'prompt_tokens': 999, 'completion_tokens': 999})
        self.assertEqual(self.theory.models()[0]['usage']['input'], 123)
        self.assertIsNone(self.theory.document('2_2'))
        self.theory.start(self.l22, key, DEFAULT_PROMPT, self.transport)
        self.wait()
        self.assertIsNotNone(self.theory.document('2_2'))
        reopened = Theory(Path(self.temp.name), 'test')
        reopened.credentials = self.theory.credentials
        self.assertEqual(reopened.models()[0]['usage']['input'], 246)
        self.assertEqual(reopened.models()[0]['usage']['output'], 90)
        self.assertIsNotNone(reopened.document('2_1'))

    def test_regeneration_preserves_manual_edits_and_deleted_model(self):
        key = self.model()
        self.theory.start(self.l21, key, 'Промпт', self.transport)
        self.wait()
        doc = self.theory.document('2_1')
        self.theory.save_document('2_1', '<h2>Ручная правка</h2>', doc['revision'])
        job = self.theory.start(self.l21, key, 'Новый промпт', self.transport)
        self.wait()
        self.assertEqual(self.theory.draft(job)['state'], 'ready')
        current = self.theory.document('2_1')
        self.theory.save_document('2_1', '<p>Более новая правка</p>', current['revision'])
        with self.assertRaises(ValueError):
            self.theory.apply(job)
        self.assertIn('Более новая', self.theory.document('2_1')['html'])
        self.theory.delete_model(key)
        self.assertIn('Более новая', self.theory.document('2_1')['html'])

    def test_failed_response_usage_and_local_recovery(self):
        key = self.model()
        self.theory.start(self.l21, key, 'Промпт', self.transport)
        self.wait()
        saved = self.theory.document('2_1')
        def truncated(*args):
            return 200, {'choices': [{'message': {'content': '# Часть\n\nТекст'}, 'finish_reason': 'length'}],
                         'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}
        job = self.theory.start(self.l21, key, 'Промпт', truncated)
        self.wait()
        self.assertEqual(self.theory.draft(job)['state'], 'incomplete')
        self.assertIn('Контекстное окно', self.theory.draft(job)['message'])
        self.assertEqual(self.theory.document('2_1'), saved)
        self.assertEqual(self.theory.models()[0]['usage']['input'], 133)
        restored = '# Восстановленный текст\n\n' + sample_body(lecture_context(self.l21))
        self.assertEqual(self.theory.recover(job, restored)['state'], 'ready')
        self.assertIn('Часть', self.theory.draft(job)['raw'])
        self.assertIn('Восстановленный текст', self.theory.draft(job)['html'])
        self.assertEqual(len(self.calls), 2)
        def no_usage(*args):
            return 200, {'choices': []}
        self.theory.start(self.l21, key, 'Промпт', no_usage)
        self.wait()
        self.assertEqual(self.theory.models()[0]['usage']['unknown'], 1)

    def test_script_is_not_part_of_the_chapter(self):
        source = next(s for s in self.l21['sections'] if s['title'] == SCENARIO)
        original = source['markdown']
        self.assertIn('00:00–01:30', original)
        self.assertNotIn('00:00–01:30', lecture_context(self.l21)[SCENARIO])
        self.assertEqual(source['markdown'], original)
        text = '## 00:00–01:30. Кадр 3. Цель\nПоказать слайд 4. Смена с 09:00–12:00 длится 3 часа.'
        self.assertEqual(clean_script(text, original), '## Цель\nСмена с 09:00–12:00 длится 3 часа.')
        self.assertTrue(problems('# Цель\n\nНачало:', [], 'stop'))

    def test_missing_coverage_never_auto_applies_or_retries(self):
        key = self.model()
        calls = []
        def partial(*args):
            calls.append(1)
            return 200, {'choices':[{'finish_reason':'stop','message':{'content':'# Тема\n\nТолько промпт.'}}]}
        job = self.theory.start(self.l21, key, DEFAULT_PROMPT, partial)
        self.wait()
        draft = self.theory.draft(job)
        self.assertEqual(draft['state'], 'incomplete')
        self.assertIn('Контекстное окно', draft['message'])
        self.assertIn('Только промпт', draft['raw'])
        self.assertIsNone(self.theory.document('2_1'))
        self.assertEqual(calls, [1])

    def test_interrupted_cloud_stream_retains_partial_text(self):
        key = self.theory.save_model({'base':'https://foundation-models.api.cloud.ru/v1',
                                      'model':'model-a','key':'secret-test-key'}, transport=self.transport)
        def stream(*args, on_text):
            on_text('Часть ')
            on_text('главы.')
            raise model_api.ProviderError('Поток прерван')
        with patch.object(model_api, 'cloud_stream_request', side_effect=stream) as request:
            job = self.theory.start(self.l21, key, DEFAULT_PROMPT)
            self.wait()
            request.assert_called_once()
        draft = self.theory.draft(job)
        self.assertEqual(draft['state'], 'incomplete')
        self.assertEqual(draft['raw'], 'Часть главы.')
        self.assertIsNone(self.theory.document('2_1'))

    def test_markdown_and_html_safety(self):
        folder = self.theory.folder('2_1')
        html = from_markdown('# Заголовок\n\n|А|Б|\n|---|---|\n|1|2|\n\n<script>alert(1)</script>', '2_1', folder)
        self.assertIn('<table>', html)
        self.assertNotIn('<script>', html)
        clean = clean_html('<p onclick="evil()">Текст</p><a href="javascript:evil()">ссылка</a>', '2_1', folder)
        self.assertNotIn('onclick', clean)
        self.assertNotIn('javascript:', clean)
        with self.assertRaises(ValueError):
            clean_html('<img src="assets/' + 'a' * 32 + '.png">', '2_1', folder)


if __name__ == '__main__':
    unittest.main()

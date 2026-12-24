import json
from copy import deepcopy
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from services import model_api, research_responses as responses
from services.researcher import identifier
from research_fixture import fixture, ROOT


class ResponseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.r, self.theory, self.course, self.models, self.calls = fixture(Path(self.tmp.name))
        doc = self.theory.document('1_1')
        html = '<h2>Раздел</h2>' + ''.join(
            '<p>Модель поддерживает 64 единицы. Вторая фраза остаётся.</p>' for _ in range(7))
        self.theory.save_document('1_1', html, doc['revision'])

    def wait(self, key):
        until = time.monotonic() + 15
        while key in self.r.running and time.monotonic() < until:
            time.sleep(.01)
        self.assertNotIn(key, self.r.running)
        return self.r.load(key)

    def start(self):
        return self.r.start({'mode': 'lecture', 'lecture': '1_1', 'model': self.models[0], 'budget': 120000})

    def test_parse_diagnostics_and_encrypted_artifact(self):
        self.assertEqual(responses.parse_response('```json\n{"findings":[]}\n```', 'stop'), {'findings': []})
        for raw, finish, kind in ((None, 'stop', 'empty'), ('{', 'length', 'length'),
                                  ('{\n bad', 'stop', 'json'), ('{}', 'stop', 'schema')):
            with self.assertRaises(responses.ResponseFailure) as caught:
                responses.parse_response(raw, finish, {'prompt_tokens': 10, 'completion_tokens': 2})
            self.assertEqual(caught.exception.kind, kind)
            self.assertEqual(caught.exception.diagnostics['usage']['prompt_tokens'], 10)
            if kind == 'json':
                self.assertIn('line', caught.exception.diagnostics)
        path = Path(self.tmp.name) / 'response.dpapi'
        if responses.os.name == 'nt':
            self.assertTrue(responses.save_raw(path, 'test-secret Bearer token123 bad json', 'test-secret'))
            self.assertNotIn(b'test-secret', path.read_bytes())
            self.assertNotIn('token123', responses.load_raw(path))
        with patch.object(responses, 'protect', side_effect=OSError()):
            self.assertFalse(responses.save_raw(path, 'raw', 'secret'))

    def test_failed_retry_keeps_progress_usage_and_status(self):
        original, n = self.r.transport, 0
        def broken(*args):
            nonlocal n
            n += 1
            code, data = original(*args)
            if n > 1:
                data['choices'][0]['message']['content'] = '{bad'
            return code, data
        self.r.transport = broken
        report = self.wait(self.start())
        self.assertEqual(n, 3)
        self.assertEqual(report['status'], 'Ошибка')
        self.assertEqual(report['coverage'][0]['checked'], 4)
        self.assertEqual(report['coverage'][0]['status'], 'Проверено частично')
        self.assertEqual(len(report['coverage'][0]['unchecked']), 3)
        self.assertEqual(report['budget']['input'], 300)
        self.assertEqual(report['budget']['output'], 60)
        self.assertEqual(report['budget']['uncertain'], 0)
        self.assertEqual(report['diagnostics']['kind'], 'json')
        self.assertEqual(report['diagnostics']['attempt'], 2)
        self.assertTrue(report['findings'])
        self.assertEqual(self.r.public(report['id'])['display_status'], 'Проверено частично · 4 из 7')
        with self.assertRaisesRegex(ValueError, 'исчерпана'):
            self.r.resume(report['id'])

    def test_resume_after_interrupted_request_preserves_findings_and_budget(self):
        original, n = self.r.transport, 0
        def interrupted(*args):
            nonlocal n
            n += 1
            if n == 2:
                raise TimeoutError()
            return original(*args)
        self.r.transport = interrupted
        old = self.wait(self.start())
        self.assertEqual(old['coverage'][0]['checked'], 4)
        self.assertGreater(old['budget']['uncertain'], 0)
        self.r.transport = original
        resumed = self.wait(self.r.resume(old['id']))
        self.assertEqual(resumed['status'], 'Завершено')
        self.assertEqual(resumed['coverage'][0]['checked'], 7)
        self.assertEqual(resumed['findings'][:len(old['findings'])], old['findings'])
        self.assertEqual(resumed['budget']['uncertain'], old['budget']['uncertain'])
        self.assertEqual(resumed['budget']['input'], 200)
        self.assertEqual(self.r.load(old['id'])['status'], 'Ошибка')
        doc = self.theory.document('1_1')
        self.theory.save_document('1_1', '<p>Изменено</p>', doc['revision'])
        with self.assertRaisesRegex(ValueError, 'Редакция'):
            self.r.resume(old['id'])

    def test_legacy_incident_resumes_from_second_portion(self):
        original, n = self.r.transport, 0
        def broken(*args):
            nonlocal n
            n += 1
            code, data = original(*args)
            if n > 1:
                data['choices'][0]['message']['content'] = '{bad'
            return code, data
        self.r.transport = broken
        failed = self.wait(self.start())
        legacy = deepcopy(failed)
        legacy.update(id=identifier(), schema_version=1, limitation='Модель вернула некорректный JSON')
        legacy.pop('_progress')
        legacy.pop('diagnostics')
        legacy['coverage'][0].pop('unchecked')
        legacy['coverage'][0]['status'] = 'Выполняется'
        legacy['budget']['calls'] = legacy['budget']['calls'][:2]
        legacy['budget']['input'], legacy['budget']['output'] = 200, 40
        self.r.write(legacy)
        self.r.transport = original
        resumed = self.wait(self.r.resume(legacy['id']))
        self.assertEqual(resumed['status'], 'Завершено', resumed['limitation'])
        self.assertEqual(resumed['coverage'][0]['checked'], 7)
        self.assertEqual(resumed['budget']['input'], 300)
        self.assertEqual(resumed['findings'][:len(legacy['findings'])], legacy['findings'])
        self.assertEqual(self.r.load(legacy['id'])['coverage'][0]['checked'], 4)

    def test_malformed_json_succeeds_on_single_retry(self):
        original, n = self.r.transport, 0
        def once(*args):
            nonlocal n
            n += 1
            code, data = original(*args)
            if n == 2:
                data['choices'][0]['message']['content'] = '{bad'
            return code, data
        self.r.transport = once
        report = self.wait(self.start())
        self.assertEqual(report['status'], 'Завершено', report['limitation'])
        self.assertEqual(n, 3)
        self.assertEqual(report['coverage'][0]['checked'], 7)
        self.assertEqual(report['budget']['input'], 300)

    def test_truncation_splits_and_successful_retry(self):
        original, n = self.r.transport, 0
        sizes = []
        def truncated(base, key, method, endpoint, payload):
            nonlocal n
            n += 1
            sizes.append(len(json.loads(payload['messages'][1]['content'])['blocks']))
            code, data = original(base, key, method, endpoint, payload)
            if n == 1:
                data['choices'][0]['finish_reason'] = 'length'
            return code, data
        self.r.transport = truncated
        report = self.wait(self.start())
        self.assertEqual(report['status'], 'Завершено', report['limitation'])
        self.assertLess(sizes[1], sizes[0])
        self.assertEqual(report['coverage'][0]['checked'], 7)

    def test_direct_schema_reaches_http_and_cloud_stays_unchanged(self):
        profile = self.r.rules / 'token-policy.yaml'
        with profile.open('a', encoding='utf-8') as f:
            f.write('\n  - base: "https://api.giga.chat/v1"\n    model_pattern: "GigaChat-2-Pro"\n'
                    '    input_bound: "utf8_bytes"\n    overhead: 1024\n    output_parameter: "max_tokens"\n')
        with patch.object(model_api, 'oauth_exchange', return_value=('test-access', time.time()+1800)):
            direct = self.theory.save_model({'connection_type': 'gigachat_oauth', 'model': 'GigaChat-2-Pro',
                                             'key': 'test-key'},
                                            transport=lambda *a: (200, {'data': [{'id': 'GigaChat-2-Pro'}]}))
        sent = []
        def https(url, method, path, headers, body):
            sent.append((urlsplit(url.geturl()).hostname, json.loads(body)))
            return 200, {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"findings":[]}'}}],
                         'usage': {'prompt_tokens': 10, 'completion_tokens': 2}}
        self.r.transport = model_api.request
        with patch.object(model_api, 'oauth_exchange', return_value=('test-access', time.time()+1800)), \
                patch.object(model_api, 'https_request', side_effect=https):
            for model in (direct, self.models[0]):
                report = self.wait(self.r.start({'mode': 'lecture', 'lecture': '1_1',
                                                'model': model, 'budget': 120000}))
                self.assertEqual(report['status'], 'Завершено', report['limitation'])
        direct_payload = next(p for host, p in sent if host == 'api.giga.chat')
        other_payload = next(p for host, p in sent if host == 'model.example')
        self.assertEqual(direct_payload['response_format']['type'], 'json_schema')
        self.assertEqual(direct_payload['response_format']['schema'], responses.SCHEMA)
        self.assertNotIn('response_format', other_payload)


if __name__ == '__main__':
    unittest.main()

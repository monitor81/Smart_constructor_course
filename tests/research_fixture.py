"""Local research fixtures. No network or Windows credentials are used."""
from pathlib import Path
import json
import shutil
import threading

from services.researcher import Researcher
from services.theory import FIELDS, Theory

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://official.example/docs/ai'
EVIDENCE = 'Модель поддерживает 128 единиц в тестовом режиме.'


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


def fixture(root):
    root = Path(root)
    rules = root / 'skills' / 'researcher'
    shutil.copytree(ROOT / 'docs' / 'researcher', rules)
    (rules / 'sources.yaml').write_text('''meta: {version: "test"}
allowed:
  - {domain: official.example, paths: ["/docs/"], reason: "Тест", decided_at: "2026-01-01"}
denied:
  - {url: "https://official.example/docs/blocked", reason: "Тест", decided_at: "2026-01-01"}
  - {domain: blocked.example, reason: "Тест", decided_at: "2026-01-01"}
''', encoding='utf-8')
    (rules / 'token-policy.yaml').write_text('''version: "test"
profiles:
  - base: "https://model.example/v1"
    model_pattern: "model-[ab]"
    input_bound: "utf8_bytes"
    overhead: 1024
    output_parameter: "max_tokens"
''', encoding='utf-8')
    (root / 'docs').mkdir()
    course = root / 'docs' / 'Карта_курса.md'
    lines = ['# Карта курса «Тест»', '', '## Содержание', '']
    for n in (1, 2):
        lines += [f'- [{n}.1 · Тема {n}](#lecture-{n}-1)']
    for n in (1, 2):
        lines += ['', f'## Тема {n}. Тема {n}', '', f'<a id="lecture-{n}-1"></a>',
                  f'### {n}.1 · Лекция {n}', '', 'Продолжительность — 20 мин.', '']
        for field in FIELDS:
            text = ('Модель поддерживает 64 единицы. Вторая фраза остаётся.' if field == 'Содержание и объяснения'
                    else f'Материал темы {n}. ' + ('СЕКРЕТ ТЕМЫ 2.' if n == 2 else 'Учебный пример.'))
            if field == 'Источники':
                text = URL + '\nhttps://official.example/docs/blocked\nhttps://unknown.example/private'
            lines += [f'#### {field}', '', text, '']
    course.write_text('\n'.join(lines), encoding='utf-8')
    theory = Theory(root, 'research-test')
    theory.credentials = MemoryCredentials()
    models = []
    for name in ('model-a', 'model-b'):
        models.append(theory.save_model({'base': 'https://model.example/v1', 'model': name, 'key': 'test-key'},
            transport=lambda *a: (200, {'data': [{'id': 'model-a'}, {'id': 'model-b'}]})))
    for lid in ('1_1', '2_1'):
        theory.save_document(lid, '<h2>Раздел</h2><p>Модель поддерживает 64 единицы. Вторая фраза остаётся.</p>'
                             '<p>Справка для преподавателя.</p><p>' + URL + '</p>', 0)
    researcher = Researcher(root, theory, course, threading.RLock())
    calls = {'model': [], 'fetch': [], 'search': []}

    def fetch(url):
        calls['fetch'].append(url)
        if url.endswith('/redirect'):
            return 302, {'location': 'https://blocked.example/private'}, b''
        if url == URL:
            html = '<html><h2>Характеристики</h2><p>' + EVIDENCE + '</p></html>'
            return 200, {'content-type': 'text/html'}, html.encode('utf-8')
        raise AssertionError('Запрещённый адрес был загружен')

    def discover(query, scopes, start, end):
        calls['search'].append((query, scopes, start, end))
        return [URL, 'https://official.example/docs/redirect', 'https://official.example/docs/blocked',
                'https://unknown.example/private'], False

    def transport(base, secret, method, endpoint, payload):
        calls['model'].append(payload)
        context = json.loads(payload['messages'][1]['content'])
        findings = []
        for block in context['blocks']:
            if 'Модель поддерживает 64 единицы.' not in block['text']:
                continue
            src = context['sources'][0]
            finding = {'title': 'Число единиц', 'status': 'Противоречит источнику',
              'reason': 'В источнике указано другое число.', 'block_id': block['id'],
              'claim': 'Модель поддерживает 64 единицы.', 'source_id': src['id'],
              'evidence_id': src['evidence'][0]['id'], 'quote': EVIDENCE, 'dependent': False,
              'parts': [{'block_id': block['id'], 'original': 'Модель поддерживает 64 единицы.',
                         'operation': 'replace', 'replacement': 'Модель поддерживает 128 единиц.'}]}
            other = next((b for b in context['blocks'] if b['kind'] == block['kind']
                          and 'Справка для преподавателя.' in b['text']), None)
            if other:
                finding['parts'].append({'block_id': other['id'], 'original': 'Справка для преподавателя.',
                    'operation': 'replace', 'replacement': 'Справка для студентов.'})
            findings.append(finding)
        return 200, {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(
            {'findings': findings}, ensure_ascii=False)}}], 'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}

    researcher.fetch, researcher.discover, researcher.transport = fetch, discover, transport
    return researcher, theory, course, models, calls

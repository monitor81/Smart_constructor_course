from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import tempfile
import time
import unittest
import zipfile

from assessment_fixture import fixture, wait
from practice_fake import response
from services import assessment_practice as p


class ExistingPracticeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service, _, self.models, _ = fixture(Path(self.temp.name))
        d = wait(self.service, self.service.start('basic', '1', {'model': self.models[0]}))
        content = deepcopy(d['content'])
        for i, v in enumerate(content['variants']):
            v['ai_responses'] = []
            content['teacher_keys'][i]['answers'] = content['teacher_keys'][i]['answers'][:3 if i == 0 else 2]
        self.d = self.service.save(d['id'], d['revision'], content)

    def tearDown(self):
        self.temp.cleanup()

    def complete(self):
        self.service.transport = lambda base, secret, method, endpoint, payload: response(payload)
        job = self.service.start_completion(self.d['id'], self.d['revision'], 0, self.models[0])
        for _ in range(500):
            result = self.service.completion(job)
            if result['status'] != 'running':
                break
            time.sleep(.01)
        self.assertEqual(result['status'], 'ready', result['error'])
        return job, result

    def test_fill_only_preserves_cases_keys_rules_and_other_variants(self):
        before = deepcopy(self.d['content'])
        check = self.d['practice_readiness']
        self.assertEqual([x['counts']['keys'] for x in check], [3, 2, 2])
        self.assertEqual([r['id'] for r in check[1]['rows'] if r['key_ok']], ['1', '2'])
        plan = p.completion_plan(before, 0, self.d['metadata']['context'], 'basic')
        self.assertEqual(plan['cases'], [])
        self.assertEqual(plan['missing_ai_ids'], list('12345678'))
        self.assertEqual(plan['missing_key_ids'], list('45678'))
        job, result = self.complete()
        self.assertEqual(len(result['result']['preview']['rows']), 8)
        after = self.service.apply_completion(job)
        content = after['content']
        self.assertEqual(content['variants'][0]['cases'], before['variants'][0]['cases'])
        self.assertEqual(content['variants'][0]['rules'], before['variants'][0]['rules'])
        self.assertEqual(content['teacher_keys'][0]['answers'][:3], before['teacher_keys'][0]['answers'])
        self.assertEqual(content['variants'][1:], before['variants'][1:])
        self.assertEqual(content['teacher_keys'][1:], before['teacher_keys'][1:])
        reopened = self.service.get(self.d['id'])
        self.assertEqual(reopened['practice_readiness'], after['practice_readiness'])
        self.assertEqual(reopened['practice_readiness'][0]['counts']['keys'], 8)
        self.assertEqual(reopened['practice_readiness'][0]['counts']['ai'], 8)
        with zipfile.ZipFile(BytesIO(self.service.export(self.d['id'], 'topic-1-basic-variant-1.zip'))) as z:
            self.assertNotIn('teacher.docx', z.namelist())
            self.assertNotIn('material.json', z.namelist())
            with zipfile.ZipFile(BytesIO(z.read('sources.docx'))) as doc:
                xml = doc.read('word/document.xml').decode()
                self.assertIn('Резервные ответы ИИ для сравнения', xml)
                self.assertNotIn('Секретный ключ', xml)
            self.assertIn('cases.csv', z.namelist())

    def test_readiness_rejects_ambiguous_and_empty_answers(self):
        content = deepcopy(self.d['content'])
        key = content['teacher_keys'][1]['answers']
        key[0]['reason'] = ' '
        key.append(deepcopy(key[1]))
        check = self.service.preview_readiness(self.d['id'], self.d['revision'], content)
        self.assertEqual(check[1]['counts']['keys'], 0)
        self.assertIn('Не заполнены', check[1]['rows'][0]['key_reason'])
        self.assertIn('Несколько', check[1]['rows'][1]['key_reason'])
        self.assertIn('отсутствует', check[1]['rows'][2]['key_reason'])
        self.assertEqual(self.service.get(self.d['id'])['practice_readiness'][1]['counts']['keys'], 2)

    def test_partial_existing_fields_are_only_filled(self):
        content = deepcopy(self.d['content'])
        content['teacher_keys'][0]['answers'][0]['reason'] = ''
        content['variants'][0]['ai_responses'] = [{'case_id': '1', 'text': ''}]
        d = self.service.save(self.d['id'], self.d['revision'], content)
        plan = p.completion_plan(d['content'], 0, d['metadata']['context'], 'basic')
        self.assertIn({'kind': 'reason', 'case_id': '1'}, plan['repairs'])
        self.assertNotIn('1', plan['answers'])
        raw = {'cases': [], 'new_cases': [], 'ai_responses': [], 'answers': [], 'rules': [], 'conflicts': [],
               'changes': [{'kind': 'decision', 'case_id': '1', 'value': 'Замена', 'reason': 'Правка'},
                           {'kind': 'reason', 'case_id': '1', 'value': 'Правило №1. «Описание обращения 1»',
                            'reason': 'Заполнить основание'}]}
        accepted, warnings = p.review_completion(d['content'], 0, plan, raw)
        self.assertEqual([x['kind'] for x in accepted['changes']], ['reason'])
        self.assertTrue(warnings)
        result = p.merge_completion(d['content'], 0, plan, accepted, [0])
        self.assertEqual(result['teacher_keys'][0]['answers'][0]['decision'],
                         d['content']['teacher_keys'][0]['answers'][0]['decision'])
        self.assertTrue(result['teacher_keys'][0]['answers'][0]['reason'])

    def test_empty_model_response_cannot_be_applied(self):
        requests = []
        def empty(base, secret, method, endpoint, payload):
            requests.append(payload)
            return 200, {'choices': [{'finish_reason': 'stop', 'message': {'content': '{"items":{}}'}}],
                         'usage': {'prompt_tokens': 100, 'completion_tokens': 20}}
        self.service.transport = empty
        job = self.service.start_completion(self.d['id'], self.d['revision'], 0, self.models[0])
        for _ in range(500):
            result = self.service.completion(job)
            if result['status'] != 'running':
                break
            time.sleep(.01)
        contract = json.loads(requests[0]['messages'][0]['content'].split('Контракт\n')[-1])
        fields = contract['properties']['items']['properties']
        self.assertEqual(set(fields), set('12345678'))
        self.assertEqual(set(fields['1']['properties']), {'ai_text'})
        self.assertEqual(set(fields['4']['properties']), {'ai_text', 'decision', 'reason', 'rule_number'})
        self.assertTrue(result['result']['preview']['warnings'])
        with self.assertRaisesRegex(ValueError, 'пригодных дополнений'):
            self.service.apply_completion(job)
        self.assertEqual(self.service.get(self.d['id'])['revision'], self.d['revision'])

    def test_partial_focused_response_retains_only_usable_records(self):
        content = self.d['content']
        plan = p.completion_plan(content, 0, self.d['metadata']['context'], 'basic')
        fields = p.fill_fields(plan)
        raw = {'items': {'1': {'ai_text': 'По данным «Описание обращения 1» следует запросить отличительные приметы.'},
                         '4': {'decision': 'Уточнить приметы', 'reason': 'Правило №1. «Описание обращения 4»'},
                         '5': {'decision': 'Выдать'}, 'unknown': {'ai_text': 'Лишняя запись'}}}
        additions, warnings = p.fill_reply(raw, plan, fields, content['variants'][0])
        additions, more = p.review_completion(content, 0, plan, additions)
        preview = p.completion_preview(content, 0, plan, additions, warnings + more)
        self.assertEqual([x['case_id'] for x in additions['ai_responses']], ['1'])
        self.assertEqual([x['case_id'] for x in additions['answers']], ['4'])
        self.assertIn('5', preview['remaining']['answers'])
        self.assertIn('2', preview['remaining']['ai_responses'])

    def test_paraphrased_model_text_is_grounded_without_exact_quotations(self):
        content = self.d['content']
        variant = content['variants'][0]
        plan = p.completion_plan(content, 0, self.d['metadata']['context'], 'basic')
        items = {}
        for ident, fields in p.fill_fields(plan).items():
            row = {}
            if 'ai_text' in fields:
                row['ai_text'] = 'Описание требует проверки отличительных примет перед выдачей вещи.'
            if 'decision' in fields:
                row.update(decision='Запросить отличительные приметы',
                           reason='Имеющихся сведений недостаточно для подтверждения принадлежности.',
                           rule_number='1')
            items[ident] = row
        # A model may repeat generic text. Use distinct analysis for each case.
        for ident, row in items.items():
            if 'ai_text' in row:
                row['ai_text'] += ' Проверить обращение ' + ident + '.'
        additions, warnings = p.fill_reply({'items': items}, plan, p.fill_fields(plan), variant)
        accepted, more = p.review_completion(content, 0, plan, additions)
        self.assertFalse(warnings + more)
        self.assertEqual(len(accepted['ai_responses']), 8)
        self.assertEqual(len(accepted['answers']), 5)
        self.assertIn('Правило №1.', accepted['answers'][0]['reason'])
        self.assertTrue(p.case_evidence(accepted['answers'][0]['reason'], variant,
                                        {'cases': [], 'new_cases': []}, '4'))

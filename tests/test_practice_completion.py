import csv
from copy import deepcopy
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile

from assessment_fixture import fixture, wait
from practice_fake import response as practice_response, RULES
from services import assessment_practice as p, assessment_tables as tables


class PracticeCompletionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service, self.theory, self.models, self.calls = fixture(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def incomplete(self):
        d = wait(self.service, self.service.start('basic', '1', {'model': self.models[0]}))
        content = deepcopy(d['content'])
        for variant in content['variants']:
            variant['cases'] = variant['cases'][:3]
            variant['ai_responses'] = []
        for key in content['teacher_keys']:
            key['answers'] = key['answers'][:2]
        content['variants'][0]['cases'][0]['request'] = 'Ручная правка, «телефон»\nВторая строка'
        extra = deepcopy(content['variants'][0])
        extra.update(name='Преподавательские материалы', cases=[], ai_responses=[])
        content['variants'].append(extra)
        return self.service.save(d['id'], d['revision'], content)

    def fake_completion(self, base, secret, method, endpoint, payload):
        return practice_response(payload)

    def approve(self, d, indices=(0,)):
        return self.service.approve_rules(d['id'], d['revision'],
            [{'index': i, 'rules': RULES} for i in indices])

    def finish(self, job):
        for _ in range(500):
            result = self.service.completion(job)
            if result['status'] != 'running':
                return result
            time.sleep(.01)
        self.fail('Дополнение не завершилось')

    def test_completion_backup_and_student_tables(self):
        d = self.incomplete()
        self.assertIn('заявки 3/8', d['validation_error'])
        self.assertIn('Преподавательские материалы', d['validation_error'])
        self.assertEqual(len(self.calls), 1)
        d = self.service.move_teacher(d['id'], d['revision'], 3)
        d = self.approve(d, (0, 1, 2))
        self.assertEqual(len(d['content']['variants']), 3)
        self.assertEqual(len(d['metadata']['teacher_materials']), 1)
        self.service.transport = self.fake_completion
        job = self.service.start_completion(d['id'], d['revision'], 0, self.models[0])
        self.assertEqual(self.finish(job)['status'], 'ready')
        self.assertEqual(len(self.service.get(d['id'])['content']['variants'][0]['cases']), 3)
        d = self.service.apply_completion(job)
        first = d['content']['variants'][0]
        self.assertEqual(len(first['cases']), 8)
        self.assertEqual(len(first['ai_responses']), 8)
        self.assertIn('Ручная правка', first['cases'][0]['request'])
        self.assertEqual(len(d['content']['variants'][1]['cases']), 3)
        self.assertFalse(d['variant_errors'][0], d['variant_errors'][0])
        self.assertTrue(d['variant_errors'][1])
        self.assertTrue(self.service.export(d['id'], 'topic-1-basic-variant-1.zip').startswith(b'PK'))
        with self.assertRaises(ValueError):
            self.service.export(d['id'], 'topic-1-basic-variant-2.zip')
        for index in (1, 2):
            job = self.service.start_completion(d['id'], d['revision'], index, self.models[0])
            self.assertEqual(self.finish(job)['status'], 'ready')
            d = self.service.apply_completion(job)
        self.assertFalse(d['validation_error'], d['validation_error'])
        self.service.decide(d['id'], d['revision'], True)
        csv_name = 'topic-1-basic-variant-1.csv'
        xlsx_name = csv_name.replace('.csv', '.xlsx')
        raw = self.service.export(d['id'], csv_name)
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        rows = list(csv.reader(StringIO(raw.decode('utf-8-sig'))))
        self.assertEqual(len(rows), 9)
        self.assertEqual(rows[1][1], first['cases'][0]['request'])
        with zipfile.ZipFile(BytesIO(self.service.export(d['id'], xlsx_name))) as z:
            for name in z.namelist():
                ET.fromstring(z.read(name))
            self.assertIn('Заявки', z.read('xl/workbook.xml').decode())
            self.assertIn('Шаблон сдачи', z.read('xl/workbook.xml').decode())
            self.assertIn('Ручная правка', z.read('xl/worksheets/sheet1.xml').decode())
        with zipfile.ZipFile(BytesIO(self.service.export(d['id'], csv_name.replace('.csv', '.zip')))) as z:
            self.assertIn('cases.csv', z.namelist())
            self.assertIn('cases.xlsx', z.namelist())
            self.assertNotIn('teacher.docx', z.namelist())
            self.assertNotIn('material.json', z.namelist())
        edited = self.service.fork(d['id'])
        edit = self.service.get(edited)
        edit['content']['variants'][0]['cases'][0]['request'] = 'Новая, "заявка"'
        edit = self.service.save(edited, edit['revision'], edit['content'])
        new_csv = self.service.export(edited, csv_name)
        self.assertEqual(list(csv.reader(StringIO(new_csv.decode('utf-8-sig'))))[1][1], 'Новая, "заявка"')
        with zipfile.ZipFile(BytesIO(self.service.export(edited, xlsx_name))) as z:
            self.assertIn('Новая, &quot;заявка&quot;'.replace('&quot;', '"'), z.read('xl/worksheets/sheet1.xml').decode())
        with self.service.db() as db:
            self.assertGreaterEqual(db.execute("SELECT COUNT(*) FROM drafts WHERE scope='1'").fetchone()[0], 5)

    def test_stale_and_invalid_proposals_do_not_change_draft(self):
        d = self.incomplete()
        d = self.approve(d)
        self.service.transport = self.fake_completion
        job = self.service.start_completion(d['id'], d['revision'], 0, self.models[0])
        self.assertEqual(self.finish(job)['status'], 'ready')
        d['content']['title'] = 'Правка после запуска'
        self.service.save(d['id'], d['revision'], d['content'])
        with self.assertRaisesRegex(ValueError, 'изменился'):
            self.service.apply_completion(job)
        plan = p.completion_plan(d['content'], 0, d['metadata']['context'], 'basic')
        bad = {'cases': [{'id': '1', 'request': 'Замена', 'found_item': 'Предмет'}], 'new_cases': [],
               'ai_responses': [], 'answers': [], 'rules': [], 'conflicts': []}
        with self.assertRaisesRegex(ValueError, 'неизвестный'):
            p.merge_completion(d['content'], 0, plan, bad)

    def test_advanced_requirements_and_table_text(self):
        ctx = self.service.context('advanced', '1')
        self.assertEqual(ctx['case_count'], 12)
        self.assertEqual(ctx['new_case_count'], 3)
        v = {'cases': [{'id': '001', 'request': '=текст, "цитата"\nстрока', 'found_item': 'Вещь'}], 'new_cases': []}
        self.assertEqual(list(csv.reader(StringIO(tables.csv_bytes(v).decode('utf-8-sig'))))[1][1], v['cases'][0]['request'])
        with zipfile.ZipFile(BytesIO(tables.xlsx_bytes(v))) as z:
            self.assertIn('t="inlineStr"', z.read('xl/worksheets/sheet1.xml').decode())

    def test_legacy_solutions_and_tables_are_archived_with_consent(self):
        d = wait(self.service, self.service.start('basic', '1', {'model': self.models[0]}))
        content = deepcopy(d['content'])
        content['tool_guidance'] = 'Используйте ChatGPT. Сравните результаты.'
        content['variants'][0]['materials'] = [
            {'title': 'вариант-1-material-1.csv', 'format': 'csv', 'content': 'a,b\n1,2,3'},
            {'title': 'вариант-1-sample-solution.md', 'format': 'md', 'content': 'Закрытое решение'}]
        d = self.service.save(d['id'], d['revision'], content)
        self.assertTrue(d['validation_error'])
        self.assertEqual(len(d['legacy_materials'][0]['names']), 2)
        d = self.service.neutralize_guidance(d['id'], d['revision'])
        d = self.service.move_legacy_materials(d['id'], d['revision'], 0)
        self.assertFalse(d['validation_error'], d['validation_error'])
        with zipfile.ZipFile(BytesIO(self.service.export(d['id'], 'teacher-materials.zip'))) as z:
            self.assertIn('Закрытое решение', z.read('legacy-2.md').decode())
        with zipfile.ZipFile(BytesIO(self.service.export(d['id'], 'topic-1-basic-variant-1.zip'))) as z:
            self.assertNotIn('legacy-2.md', z.namelist())
            self.assertNotIn('teacher.docx', z.namelist())

    def test_advanced_completion_preserves_new_case_ids(self):
        d = wait(self.service, self.service.start('advanced', '1', {'model': self.models[0]}))
        content = deepcopy(d['content'])
        variant = content['variants'][0]
        original_ids = [x['id'] for x in variant['cases']]
        variant['cases'] = variant['cases'][:10]
        variant['new_cases'] = variant['new_cases'][:1]
        keep = {x['id'] for x in variant['cases'] + variant['new_cases']}
        content['teacher_keys'][0]['answers'] = [a for a in content['teacher_keys'][0]['answers'] if a['case_id'] in keep]
        d = self.service.save(d['id'], d['revision'], content)
        d = self.approve(d)
        self.service.transport = self.fake_completion
        job = self.service.start_completion(d['id'], d['revision'], 0, self.models[0])
        self.assertEqual(self.finish(job)['status'], 'ready')
        d = self.service.apply_completion(job)
        variant = d['content']['variants'][0]
        self.assertEqual([x['id'] for x in variant['cases'][:10]], original_ids[:10])
        self.assertEqual(len(variant['cases']), 12)
        self.assertEqual(len(variant['new_cases']), 3)
        self.assertFalse(d['validation_error'], d['validation_error'])

    def test_rules_and_full_variant_preserve_three_manual_answers(self):
        d = wait(self.service, self.service.start('basic', '1', {'model': self.models[0]}))
        content = deepcopy(d['content'])
        v = content['variants'][0]
        v['cases'] = v['cases'][:3]
        v['ai_responses'] = []
        key = content['teacher_keys'][0]
        key['answers'] = key['answers'][:3]
        key['answers'][0]['decision'] = 'Ручное решение'
        original_cases, original_keys = deepcopy(v['cases']), deepcopy(key['answers'])
        d = self.service.save(d['id'], d['revision'], content)
        with self.assertRaisesRegex(ValueError, 'Сначала согласуйте'):
            self.service.start_completion(d['id'], d['revision'], 0, self.models[0])
        self.service.transport = self.fake_completion
        job = self.service.start_rules(d['id'], d['revision'], [0, 1], self.models[0])
        for _ in range(500):
            proposal = self.service.rules_proposal(job)
            if proposal['status'] != 'running':
                break
            time.sleep(.01)
        self.assertEqual(proposal['status'], 'ready', proposal['error'])
        rules = proposal['result']['variants'][0]['rules']
        d = self.service.approve_rules(d['id'], d['revision'],
            [{'index': 0, 'rules': rules}, {'index': 1, 'rules': rules}], job)
        self.assertEqual(d['rules_approved'][:3], [True, True, False])
        before_other = deepcopy(d['content']['variants'][1])
        job = self.service.start_completion(d['id'], d['revision'], 0, self.models[0])
        result = self.finish(job)
        self.assertEqual(result['status'], 'ready', result['error'])
        self.assertEqual(len(result['result']['preview']['rows']), 8)
        d = self.service.apply_completion(job)
        self.assertEqual(d['content']['variants'][0]['cases'][:3], original_cases)
        self.assertEqual(d['content']['teacher_keys'][0]['answers'][:3], original_keys)
        self.assertEqual(d['content']['variants'][1], before_other)
        self.assertEqual(len(d['content']['variants'][0]['ai_responses']), 8)
        self.assertFalse(d['variant_errors'][0], d['variant_errors'][0])
        for name in ('csv', 'xlsx', 'zip'):
            data = self.service.export(d['id'], 'topic-1-basic-variant-1.' + name)
            if name == 'zip':
                with zipfile.ZipFile(BytesIO(data)) as z:
                    self.assertNotIn('teacher.docx', z.namelist())
                    self.assertNotIn('material.json', z.namelist())
        self.assertEqual(self.service.get(d['id'])['content']['variants'][0]['cases'][:3], original_cases)

    def test_partial_invalid_and_explicit_conflict_approval(self):
        d = self.approve(self.incomplete())
        plan = p.completion_plan(d['content'], 0, d['metadata']['context'], 'basic')
        raw = {'cases': [{'id': plan['cases'][0], 'request': 'Новая заявка', 'found_item': 'Часы'},
                         {'id': plan['cases'][1], 'request': 'Новая заявка', 'found_item': 'Часы'}],
               'new_cases': [], 'ai_responses': [{'case_id': 'unknown', 'text': 'Коротко'}],
               'answers': [{'case_id': plan['cases'][0], 'decision': 'Выдать', 'reason': 'Общее основание'}],
               'rules': [], 'conflicts': [], 'changes': [
                   {'kind': 'decision', 'case_id': '1', 'value': 'Запросить приметы', 'reason': 'Проверить правило'}]}
        accepted, warnings = p.review_completion(d['content'], 0, plan, raw)
        self.assertEqual(len(accepted['cases']), 1)
        self.assertFalse(accepted['answers'])
        self.assertFalse(accepted['ai_responses'])
        self.assertGreaterEqual(len(warnings), 3)
        unchanged = p.merge_completion(d['content'], 0, plan, accepted)
        changed = p.merge_completion(d['content'], 0, plan, accepted, [0])
        self.assertEqual(unchanged['teacher_keys'][0]['answers'][0], d['content']['teacher_keys'][0]['answers'][0])
        self.assertEqual(changed['teacher_keys'][0]['answers'][0]['decision'], 'Запросить приметы')

    def test_rule_approval_is_invalidated_by_manual_change(self):
        d = self.approve(self.incomplete())
        content = deepcopy(d['content'])
        content['variants'][0]['rules'][0] += ' Правка.'
        d = self.service.save(d['id'], d['revision'], content)
        self.assertFalse(d['rules_approved'][0])
        with self.assertRaisesRegex(ValueError, 'Сначала согласуйте'):
            self.service.start_completion(d['id'], d['revision'], 0, self.models[0])


if __name__ == '__main__':
    unittest.main()

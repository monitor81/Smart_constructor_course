import json
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from assessment_fixture import fixture, wait
from services import assessment_content as c
from services import assessment_scopes
from services.course_parser import read_course


class AssessmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service, self.theory, self.models, self.calls = fixture(Path(self.temp.name))

    def generate(self, block, scope, model=0, prompt='Уточнение'):
        key = self.service.start(block, scope, {'model':self.models[model], 'prompt':prompt})
        draft = wait(self.service, key)
        self.assertEqual(draft['status'], 'pending', draft['error'])
        return draft

    def test_pilot_context_and_scoped_rules(self):
        test = self.service.context('test','1_1')
        self.assertEqual(len(test['points']),4)
        self.assertEqual([p['point_id'] for p in test['points']], [f'1_1-h5p-{i}' for i in range(1,5)])
        self.assertEqual(test['points'][0]['type'],'matching')
        self.assertTrue(any(p['slide_id'] for p in test['points']))
        for block, count in [('basic',8),('advanced',12)]:
            ctx = self.service.context(block,'1')
            self.assertEqual(ctx['hours'],{'practice':2,'independent':4})
            self.assertEqual(ctx['case_count'],count)
            self.assertEqual(ctx['total_points'],10)
            self.assertTrue(ctx['indicators'])
            self.assertTrue(any(f['section']=='Проверка индикаторов' for f in ctx['fragments']))
        first = self.generate('test','1_1',0,'Проверить сравнение')
        second = self.generate('basic','1',1,'Без программирования')
        self.assertEqual(first['metadata']['model']['id'],self.models[0])
        self.assertEqual(second['metadata']['model']['id'],self.models[1])
        self.assertEqual(self.service.preferences('test','1_1')['prompt'],'Проверить сравнение')
        self.assertEqual(self.service.preferences('basic','1')['prompt'],'Без программирования')
        self.assertEqual(len(self.calls),2)
        self.assertIn('## Тест',self.calls[0]['messages'][0]['content'])
        self.assertNotIn('## Базовое задание',self.calls[0]['messages'][0]['content'])
        self.assertIn('## Базовое задание',self.calls[1]['messages'][0]['content'])
        self.assertNotIn('## Продвинутое задание',self.calls[1]['messages'][0]['content'])
        self.assertNotIn('response_format',self.calls[1])
        skill = self.service.skill/'SKILL.md'
        skill.write_text(skill.read_text(encoding='utf-8').replace('Подготовь 5–7','ТЕСТОВАЯ ПРАВКА. Подготовь 5–7'),encoding='utf-8')
        third = self.generate('questions','1_1')
        self.assertIn('ТЕСТОВАЯ ПРАВКА',self.calls[2]['messages'][0]['content'])
        self.assertNotEqual(first['metadata']['skill_sha256'],third['metadata']['skill_sha256'])

    def test_edit_approve_and_failure_preserves_work(self):
        draft = self.generate('test','1_1')
        self.assertEqual(len(draft['content']['h5p']),4)
        self.assertEqual(len(draft['content']['final']),6)
        self.assertEqual(draft['content']['h5p'][0]['purpose'],'H5P')
        original_id = draft['content']['final'][0]['id']
        draft['content']['final'][0]['prompt'] = 'Ручная формулировка'
        edited = self.service.save(draft['id'],draft['revision'],draft['content'])
        self.assertEqual(edited['content']['final'][0]['id'],original_id)
        self.service.decide(edited['id'],edited['revision'],True)
        self.service.transport = lambda *args: (200,{'choices':[{'message':{'content':'{broken'}}],
                                                      'usage':{'prompt_tokens':21,'completion_tokens':9}})
        bad = self.service.start('test','1_1',{'model':self.models[0],'prompt':'Сохранить текст'})
        failed = wait(self.service,bad)
        self.assertEqual(failed['status'],'error')
        self.assertEqual(failed['metadata']['usage']['completion_tokens'],9)
        self.assertEqual(self.service.listing('test','1_1')['approved']['draft_id'],edited['id'])
        self.assertEqual(self.service.preferences('test','1_1')['prompt'],'Сохранить текст')
        fork = self.service.get(self.service.fork(edited['id']))
        self.assertEqual(fork['content']['final'][0]['prompt'],'Ручная формулировка')
        fork['content']['final'][0]['options'] = ['Одинаково']*4
        saved = self.service.save(fork['id'],fork['revision'],fork['content'])
        with self.assertRaises(ValueError):
            self.service.decide(saved['id'],saved['revision'],True)
        with self.assertRaises(ValueError):
            self.service.save(saved['id'],1,saved['content'])

    def test_practice_documents_and_manual(self):
        for block in ('basic','advanced'):
            draft = self.generate(block,'1')
            files = ['task.docx','sources.docx','submission.docx','rubric.docx','teacher.docx']
            for name in files:
                data = self.service.export(draft['id'],name)
                with zipfile.ZipFile(BytesIO(data)) as z:
                    for part in z.namelist():
                        ET.fromstring(z.read(part))
            with zipfile.ZipFile(BytesIO(self.service.export(draft['id'],'student.zip'))) as z:
                self.assertEqual(set(z.namelist()),set(files)-{'teacher.docx'})
                for name in z.namelist():
                    with zipfile.ZipFile(BytesIO(z.read(name))) as doc:
                        self.assertNotIn('Секретный ключ',doc.read('word/document.xml').decode())
                        self.assertNotIn('Отдельный пример',doc.read('word/document.xml').decode())
            self.assertIn('Секретный ключ',zipfile.ZipFile(BytesIO(self.service.export(draft['id'],'teacher.docx'))).read('word/document.xml').decode())
        key = self.service.manual('questions','1_1',{'model':'','prompt':'Без API'})
        draft = self.service.get(key)
        self.assertEqual(draft['status'],'pending')
        self.assertEqual(len(draft['content']['items']),5)
        with self.assertRaises(ValueError):
            self.service.decide(key,draft['revision'],True)
        self.assertEqual(len(self.calls),2)

    def test_direct_gigachat_schema_and_single_failed_request(self):
        from services import model_api
        with patch.object(model_api.gigachat_tokens,'get',return_value='fake-access'):
            model = self.theory.save_model({'connection_type':'gigachat_oauth','scope':'GIGACHAT_API_PERS',
                'model':'GigaChat-2-Pro','label':'GigaChat','key':'fake-auth'},
                transport=lambda *args: (200,{'data':[{'id':'GigaChat-2-Pro'}]}))
            calls = []
            def broken(base, secret, method, endpoint, payload):
                calls.append(payload)
                self.assertEqual(secret,'fake-access')
                return 200, {'choices':[{'message':{'content':'{broken'}}],
                             'usage':{'prompt_tokens':10,'completion_tokens':2}}
            self.service.transport = broken
            key = self.service.start('test','1_1',{'model':model,'prompt':'Проверка'})
            draft = wait(self.service,key)
            self.assertEqual(draft['status'],'error')
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0]['response_format']['type'],'json_schema')
            _, aliases = c.model_references(self.service.context('test','1_1'))
            self.assertEqual(calls[0]['response_format']['schema'],c.model_schema(c.SPECS['test'],list(aliases)))
            self.assertEqual(draft['metadata']['usage']['completion_tokens'],2)

    def test_scopes_and_independent_materials(self):
        course = read_course(self.service.course)
        bindings = assessment_scopes.catalog(course)
        self.assertEqual(bindings['by_lecture']['2_1']['scope'],'2_1')
        self.assertEqual(bindings['by_lecture']['2_2']['scope'],'2_2')
        self.assertEqual(bindings['by_lecture']['3_1']['scope'],'3')
        self.assertEqual(bindings['by_lecture']['3_2']['scope'],'3')
        moved = deepcopy(course)
        moved['topics'][1]['lectures'].reverse()
        moved['lectures'][1]['title'] = 'Новое название'
        self.assertEqual(assessment_scopes.catalog(moved)['by_lecture']['2_1']['scope'],'2_1')
        unknown = deepcopy(course)
        for lecture in unknown['lectures']:
            if lecture['id'] in ('3_1','3_2'):
                for section in lecture['sections']:
                    if section['title'] == 'Связь с практическим заданием':
                        section['markdown'] = 'Описание задания без указания привязки.'
        self.assertIsNone(assessment_scopes.catalog(unknown)['by_lecture']['3_1']['scope'])
        drafts = {}
        for scope in ('2_1','2_2'):
            for block in ('basic','advanced','questions','test'):
                draft = self.generate(block,scope)
                drafts[scope,block] = draft
                self.assertEqual({f['lecture'] for f in draft['metadata']['context']['fragments']},{scope})
        a = drafts['2_1','basic']
        # The current map assigns time to each route in lecture 2.1.
        self.assertIsNone(a['metadata']['context']['topic_hours'])
        self.assertEqual(a['metadata']['context']['hours']['independent'],4)
        a['content']['title'] = 'Правка только 2.1'
        self.service.save(a['id'],a['revision'],a['content'])
        for key in (('2_1','advanced'),('2_2','basic'),('2_2','advanced')):
            self.assertNotEqual(self.service.get(drafts[key]['id'])['content']['title'],'Правка только 2.1')
        with zipfile.ZipFile(BytesIO(self.service.export(a['id'],'student.zip'))) as z:
            self.assertIn('variant-1-material-1.csv',z.namelist())
            self.assertIn('номер,значение',z.read('variant-1-material-1.csv').decode('utf-8-sig'))
            self.assertNotIn('teacher.docx',z.namelist())
        self.assertIn('3_1',{l['id'] for l in self.service.context('basic','3')['lectures']})

    def test_legacy_topic_kit_is_preserved(self):
        context = self.service.context('basic','2')
        metadata = {'scope':'2','context':context,'usage':{},'model':{},'prompt':'старый'}
        key = self.service.insert('basic','2','pending',c.blank('basic',context),metadata)
        self.assertEqual(self.service.listing('basic','2')['drafts'][0]['id'],key)
        with self.assertRaises(ValueError):
            self.service.start('basic','2',{'model':self.models[0],'prompt':''})
        self.assertFalse(self.service.listing('basic','2_1')['drafts'])
        self.assertFalse(self.service.listing('basic','2_2')['drafts'])


    def test_cloud_test_uses_single_stream_and_preserves_usage(self):
        from services import model_api
        fake = self.service.transport
        cloud = self.theory.save_model({'base':'https://foundation-models.api.cloud.ru/v1',
            'model':'model-a','label':'Cloud','key':'test-key'},
            transport=lambda *args: (200,{'data':[{'id':'model-a'}]}))
        calls = []
        def stream(base, secret, method, endpoint, payload, progress):
            calls.append(payload)
            progress(2, 20)
            return fake(base, secret, method, endpoint, payload)
        self.service.transport = model_api.request
        with patch.object(model_api,'cloud_stream_request',side_effect=stream):
            key = self.service.start('test','1_1',{'model':cloud,'prompt':'Тест'})
            draft = wait(self.service,key)
        self.assertEqual(draft['status'],'pending',draft['error'])
        self.assertEqual(len(calls),1)
        self.assertEqual(draft['metadata']['usage']['completion_tokens'],20)
        self.assertEqual(len(draft['content']['h5p']),4)
        self.assertFalse(self.service.progress)

    def test_bad_reference_preserves_editable_test_without_retry(self):
        fake = self.service.transport
        calls = []
        def incorrect(*args):
            calls.append(1)
            status, response = fake(*args)
            choice = response['choices'][0]['message']
            data = json.loads(choice['content'])
            data['h5p'][0]['source_ref'] = 'несуществующий фрагмент'
            data['final'][2]['source_ref'] = 'S999'
            choice['content'] = json.dumps(data,ensure_ascii=False)
            return status, response
        self.service.transport = incorrect
        draft = self.generate('test','1_1')
        self.assertIn('H5P · задание 1',draft['validation_error'])
        self.assertIn('Итоговый тест · задание 3',draft['validation_error'])
        self.assertEqual(draft['content']['h5p'][0]['source_ref'],'')
        self.assertEqual(len(calls),1)
        with self.assertRaises(ValueError):
            self.service.decide(draft['id'],draft['revision'],True)
        ref = draft['metadata']['context']['fragments'][0]['id']
        draft['content']['h5p'][0]['source_ref'] = ref
        draft['content']['final'][2]['source_ref'] = ref
        saved = self.service.save(draft['id'],draft['revision'],draft['content'])
        self.assertFalse(saved['validation_error'])
        self.assertFalse(saved['metadata']['review_note'])
        self.service.decide(saved['id'],saved['revision'],True)

    def test_practice_download_does_not_replace_shared_files(self):
        draft = self.generate('basic', '1')
        with patch('services.assessment.exports.materialize', side_effect=AssertionError('unexpected write')):
            self.assertTrue(self.service.export(draft['id'], 'task.docx').startswith(b'PK'))
            self.assertTrue(self.service.export(draft['id'], 'student.zip').startswith(b'PK'))

    def test_cloud_rate_limit_stops_both_practice_levels_without_retry(self):
        from services import model_api
        cloud = self.theory.save_model({'base':'https://foundation-models.api.cloud.ru/v1',
            'model':'model-a','label':'Cloud','key':'practice-rate-test'},
            transport=lambda *args: (200,{'data':[{'id':'model-a'}]}))
        calls = []
        def limited(base, secret, method, endpoint, payload, progress):
            calls.append(payload)
            return 429, {'_studio_rate_limit':{'kind':'tokens','retry_after':60}}
        self.service.transport = model_api.request
        with patch.object(model_api,'cloud_gate',model_api.CloudRequestGate()), \
             patch.object(model_api,'cloud_stream_request',side_effect=limited):
            basic = wait(self.service,self.service.start('basic','1',{'model':cloud,'prompt':'Сохранить'}))
            self.assertEqual(basic['status'],'error')
            self.assertIn('скорость обработки токенов',basic['error'])
            advanced = wait(self.service,self.service.start('advanced','1',{'model':cloud,'prompt':'Другой маршрут'}))
            self.assertEqual(advanced['status'],'error')
            self.assertIn('повторите',advanced['error'].lower())
            self.assertEqual(len(calls),1)
            self.assertEqual(self.service.preferences('advanced','1')['prompt'],'Другой маршрут')


if __name__ == '__main__':
    unittest.main()

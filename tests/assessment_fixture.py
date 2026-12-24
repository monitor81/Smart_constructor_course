"""Isolated assessment fixtures and a deterministic in-process model."""
from pathlib import Path
from copy import deepcopy
import json
import shutil
import time

from services import assessment_content as c
from services.assessment import Assessment
from services.presentation_storage import Storage
from services.theory import Theory
from research_fixture import MemoryCredentials

ROOT = Path(__file__).resolve().parents[1]


def model_content(block, context):
    context = {**context, 'points': [{**p, 'slide_id':'', 'timecode':None} for p in context.get('points', [])]}
    data = c.blank(block, context)
    ref = context['fragments'][0]['id']
    if block == 'questions':
        for i, q in enumerate(data['items']):
            q.update(prompt=f'Объясните принцип на примере {i+1}', block='Основные подходы',
                     source_ref=ref, answer_guidance='Преподавательский ориентир')
    elif block == 'test':
        for q in data['h5p'] + data['final']:
            q.update(prompt='Какое решение подходит?', source_ref=ref, explanation='Обоснование ответа',
                     options=['Первое', 'Второе', 'Третье', 'Четвёртое'], correct_index=0)
            if q.get('type') == 'matching':
                q.update(options=[], correct_index=-1, pairs=[{'left':'Правило','right':'Задано человеком'},
                    {'left':'Модель','right':'Обучается на примерах'}])
    else:
        data.update(title='Учебная работа', goal='Проверить решение', context='Вуз и находки',
                    steps=['Изучите правила', 'Проверьте решение'], submission='Сдайте таблицу',
                    tool_guidance='Сравните ответ ИИ с решением', example='Отдельный пример',
                    control_question='Объясните выбор')
        data['submission_fields'] = ['Решение', 'Ответ ИИ', 'Проверка', 'Обоснование']
        data['teacher_keys'] = []
        count = context['case_count'] or 8
        for i, v in enumerate(data['variants']):
            v.update(name=str(i+1), rules=[], cases=[], new_cases=[], ai_responses=[], materials=[])
            if context['scope'] == '1':
                v['rules'] = ['Проверить описание']
                for j in range(count):
                    v['cases'].append({'id':str(j+1), 'request':'Описание обращения '+str(j+1), 'found_item':'Предмет '+str(j+1)})
                if block == 'advanced':
                    for j in range(3):
                        v['new_cases'].append({'id':'N'+str(j), 'request':'Новое обращение '+str(j), 'found_item':'Находка '+str(j)})
                else:
                    v['ai_responses'] = [{'case_id':x['id'],'text':'Учебный ответ ИИ по обращению '+x['id']} for x in v['cases']]
            else:
                v['materials'] = [{'title':'Учебные наблюдения', 'format':'csv', 'content':'номер,значение\n1,текст'}]
            data['teacher_keys'].append({'variant':v['name'], 'solution':'Эталон для преподавателя', 'answers':[
                {'case_id':x['id'], 'decision':'Секретный ключ', 'reason':'Проверка правил для '+x['id']}
                for x in v['cases']+v['new_cases']]})
        indicators = context['indicators'] or ['ПК-1.1']
        total = context['total_points'] or 10
        data['rubric'] = [{'criterion':'Проверка '+str(i+1), 'max_points':total//len(indicators)+(i<total%len(indicators)),
                           'description':'Обоснование', 'indicator':indicator}
                          for i, indicator in enumerate(indicators)]
    def strip(value, spec):
        if spec['kind'] == 'object':
            return {k:strip(value[k], v) for k,v in spec['fields'].items() if not c.managed(spec,k,v)}
        if spec['kind'] == 'list':
            return [strip(x,spec['item']) for x in value]
        return value
    if block in ('basic','advanced'):
        data = deepcopy(data)
        keys = data.pop('teacher_keys')
        for variant, key in zip(data['variants'], keys):
            for case in variant['cases'] + variant['new_cases']:
                case.pop('id')
            variant['ai_responses'] = [a['text'] for a in variant['ai_responses']]
            variant['key'] = {'answers': [{'decision':a['decision'], 'reason':a['reason']} for a in key['answers']],
                              'solution':key['solution']}
        return data
    return strip(data,c.SPECS[block])


def fixture(root):
    root = Path(root)
    (root/'docs').mkdir(exist_ok=True)
    shutil.copy(ROOT/'docs'/'Карта_курса.md', root/'docs'/'Карта_курса.md')
    shutil.copytree(ROOT/'skills'/'assessment', root/'skills'/'assessment')
    theory = Theory(root, 'assessment-test')
    theory.credentials = MemoryCredentials()
    models = []
    for name in ('model-a','model-b'):
        models.append(theory.save_model({'base':'https://model.example/v1','model':name,'label':name,
            'key':'test-secret'},transport=lambda *args: (200, {'data':[{'id':'model-a'},{'id':'model-b'}]})))
    theory.save_document('1_1', '<h1>Искусственный интеллект</h1><p>Модель обучается на примерах. Правила задаёт человек.</p>', 0)
    for lid in ('2_1','2_2'):
        theory.save_document(lid, '<h1>Учебная лекция</h1><p>Проверка источников и ответов ИИ.</p>', 0)
    storage = Storage(root)
    folder = storage.folder('1_1')
    folder.mkdir(parents=True,exist_ok=True)
    shutil.copy(ROOT/'presentations'/'lecture_1_1'/'index.html', folder/'index.html')
    service = Assessment(root,root/'docs'/'Карта_курса.md',theory,storage)
    calls = []
    def transport(base, secret, method, endpoint, payload):
        user = json.loads(payload['messages'][1]['content'])
        calls.append(payload)
        context = user['materials']
        block = next(b for b, name in c.BLOCKS.items() if name == user['block'])
        content = model_content(block,context)
        return 200, {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(content,ensure_ascii=False)}}],
                     'usage':{'prompt_tokens':100,'completion_tokens':20}}
    service.transport = transport
    return service, theory, models, calls


def wait(service, key):
    for _ in range(500):
        result = service.get(key)
        if result['status'] != 'running':
            return result
        time.sleep(.01)
    raise AssertionError('Генерация не завершилась')

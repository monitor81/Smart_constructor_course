"""Deterministic practice proposals for offline tests."""
import json

RULES = [
    'Возможное совпадение есть, если описание и место согласуются. Совпадение ещё не подтверждает выдачу.',
    'При неполном описании запросите отличительную примету, место и время потери.',
    'При противоречии откажите в выдаче до проверки; спорные случаи передайте сотруднику.',
    'Принадлежность подтверждают непубличные приметы или подтверждение покупки. Личные данные не раскрывайте.'
]


def response(payload):
    user = json.loads(payload['messages'][1]['content'])
    if 'fill_fields' in user:
        cases = {x['id']: x for x in user['variant']['cases']}
        items = {}
        for ident, fields in user['fill_fields'].items():
            quote = '«' + cases[ident]['request'] + '»'
            values = {'ai_text': 'По данным ' + quote + ' предлагаю уточнить отличительные приметы перед выдачей.',
                      'decision': 'Запросить приметы',
                      'reason': 'Правило №1. Для ' + quote + ' нужны отличительные приметы.'}
            items[ident] = {field: values[field] for field in fields}
            if 'reason' in fields:
                items[ident]['rule_number'] = '1'
        result = {'items': items}
    elif 'missing' not in user:
        result = {'variants': [{'index': v['index'], 'rules': RULES, 'note': 'Проверены условия выдачи'}
                               for v in user['variants']]}
    else:
        plan = user['missing']
        cases = [{'id': i, 'request': 'Обращение ' + i, 'found_item': 'Предмет ' + i} for i in plan['cases']]
        new = [{'id': i, 'request': 'Новый случай ' + i, 'found_item': 'Находка ' + i} for i in plan['new_cases']]
        all_cases = {x['id']: x for x in user['variant']['cases'] + user['variant']['new_cases'] + cases + new}
        result = {'cases': cases, 'new_cases': new,
                  'ai_responses': [{'case_id': i, 'text': 'По данным «' + all_cases[i]['request'] +
                                   '» предлагаю уточнить отличительные приметы перед выдачей.'}
                                   for i in plan['ai_responses']],
                  'answers': [{'case_id': i, 'decision': 'Запросить приметы',
                               'reason': 'Правило №' + str(min(2, len(user['variant']['rules']) or 1)) +
                                         '. Для «' + all_cases[i]['request'] + '» нужны приметы.'}
                              for i in plan['answers']],
                  'rules': [], 'conflicts': [], 'changes': []}
    return 200, {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(result, ensure_ascii=False)}}],
                 'usage': {'prompt_tokens': 100, 'completion_tokens': 50}}

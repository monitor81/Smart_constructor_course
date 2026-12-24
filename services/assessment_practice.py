"""Practice diagnostics and non-destructive, ID-based completion."""
from copy import deepcopy
import re

from services import assessment_content as c


def teacher_variant(name):
    return bool(re.fullmatch(r'\s*(?:преподавательские материалы|материалы преподавателя|ключ(?:и)? преподавателя)\s*', name, re.I))


def unverified_services(content):
    guidance = content.get('tool_guidance', '')
    return [name for name, pattern in (
        ('ChatGPT', r'\bChatGPT\b'), ('Yandex Cloud', r'\bYandex\s+Cloud\b'),
        ('Sber AI', r'\bSber\s+AI\b'), ('GigaChat', r'\bGigaChat\b'),
        ('Claude', r'\bClaude\b'), ('Gemini', r'\bGemini\b')) if re.search(pattern, guidance, re.I)]


def neutral_guidance(content):
    guidance = content.get('tool_guidance', '')
    if not unverified_services(content):
        return ''
    sentences = re.split(r'(?<=[.!?])\s+', guidance.strip())
    kept = [s for s in sentences if not unverified_services({'tool_guidance': s})]
    return ' '.join(['Используйте доступный текстовый ИИ-сервис для сравнения решений. '
                     'Если доступ отсутствует, используйте резервные учебные ответы.'] + kept)


def legacy_materials(variant):
    """Identify likely teacher solutions and old generated copies of case tables."""
    found = []
    for i, material in enumerate(variant['materials']):
        title = material['title'].casefold()
        solution = re.search(r'sample[-_ ]solution|решени|teacher|преподавател', title)
        old_table = (variant['cases'] and material['format'] == 'csv' and
                     re.fullmatch(r'(?:вариант|variant)-\d+-material-\d+\.csv', title))
        if solution or old_table:
            found.append(i)
    return found


def move_legacy_materials(content, index, stored):
    result, archived = deepcopy(content), deepcopy(stored)
    if type(index) is not int or not 0 <= index < len(result['variants']):
        raise ValueError('Вариант не найден')
    variant = result['variants'][index]
    indices = set(legacy_materials(variant))
    if not indices:
        raise ValueError('Материалы для переноса не найдены')
    for i in sorted(indices):
        archived.append({'variant': variant['name'], 'material': variant['materials'][i]})
    variant['materials'] = [m for i, m in enumerate(variant['materials']) if i not in indices]
    return result, archived


def quality_notes(content):
    if not re.search(r'служб\w*\s+находок|потерянн\w*\s+вещ|утерянн\w*\s+вещ',
                     content.get('title', '') + ' ' + content.get('context', ''), re.I):
        return []
    notes = []
    for v in content['variants']:
        if not v['cases'] or teacher_variant(v['name']):
            continue
        rules = ' '.join(v['rules']).casefold()
        missing = []
        if not re.search(r'уточн|недостат|непол|неоднознач', rules):
            missing.append('когда запросить уточнение')
        if not re.search(r'отказ|не выда|не возвращ|не переда|переда.*сотрудник', rules):
            missing.append('когда отказать или передать сотруднику')
        if not re.search(r'подтвержд|совпад|провер.*принадлеж', rules):
            missing.append('как подтвердить совпадение')
        if missing:
            notes.append(v['name'] + ' · уточните правила: ' + ', '.join(missing) + '. Проверьте основания по каждой заявке.')
    return notes


def variant_validation(content, index, context, block):
    """Validate a student package independently while retaining full-kit approval rules."""
    variant = content['variants'][index]
    if teacher_variant(variant['name']):
        return 'Раздел преподавателя'
    keys = [k for k in content['teacher_keys'] if k['variant'] == variant['name']]
    if len(keys) != 1 or sum(v['name'] == variant['name'] for v in content['variants']) != 1:
        return 'Нужен однозначный ключ варианта'
    isolated = deepcopy(content)
    isolated['variants'], isolated['teacher_keys'] = [], []
    for i in range(3):
        v, k = deepcopy(variant), deepcopy(keys[0])
        v['name'] = k['variant'] = 'Вариант ' + str(i+1)
        isolated['variants'].append(v)
        isolated['teacher_keys'].append(k)
    try:
        c.validate(isolated, block, context)
        return ''
    except ValueError as exc:
        return str(exc)


def requirements(context, block):
    return {'variants_min': 3, 'cases': context.get('case_count'),
            'new_cases': (context.get('new_case_count') or 3) if block == 'advanced' and context.get('case_count') else None,
            'reserve_per_case': block == 'basic'}


def readiness(content, context, block):
    """One assessment of the supplied revision, including per-case linkage diagnostics."""
    req = requirements(context, block)
    variants = content['variants']
    result = []
    for v in variants:
        cases = v['cases'] + v['new_cases']
        ids = [x['id'] for x in cases]
        keys = [k for k in content['teacher_keys'] if k['variant'] == v['name']]
        unique_variant = sum(x['name'] == v['name'] for x in variants) == 1
        key = keys[0] if unique_variant and len(keys) == 1 else None
        rows = []
        for case in cases:
            ident = case['id']
            unique = bool(ident.strip()) and ids.count(ident) == 1
            answers = [a for a in key['answers'] if a['case_id'] == ident] if key else []
            ai = [a for a in v['ai_responses'] if a['case_id'] == ident] if case in v['cases'] else []
            if not unique:
                reason = 'Пустой или повторяющийся ID заявки'
            elif not key:
                reason = 'Ключ варианта отсутствует или неоднозначен'
            elif not answers:
                reason = 'Решение отсутствует'
            elif len(answers) != 1:
                reason = 'Несколько решений связаны с заявкой'
            elif not answers[0]['decision'].strip() or not answers[0]['reason'].strip():
                reason = 'Не заполнены решение или обоснование'
            else:
                reason = ''
            rows.append({'id': ident, 'key_ok': not reason, 'key_reason': reason,
                         'ai_ok': unique and len(ai) == 1 and bool(ai[0]['text'].strip()),
                         'new': case in v['new_cases']})
        n = {'cases': sum(bool(x['id'].strip() and x['request'].strip() and x['found_item'].strip()
                               and ids.count(x['id']) == 1) for x in v['cases']),
             'new_cases': sum(bool(x['id'].strip() and x['request'].strip() and x['found_item'].strip()
                                   and ids.count(x['id']) == 1) for x in v['new_cases']),
             'ai': sum(r['ai_ok'] for r in rows), 'keys': sum(r['key_ok'] for r in rows)}
        expected = req['cases'] if req['cases'] is not None else len(v['cases'])
        expected_new = req['new_cases'] or 0
        issues = []
        if not unique_variant:
            issues.append('Название варианта повторяется')
        if req['cases'] is not None and n['cases'] != expected:
            issues.append(f'Заявки {n["cases"]}/{expected}')
        if req['reserve_per_case'] and n['ai'] != expected:
            issues.append(f'Резервные ответы {n["ai"]}/{expected}')
        if req['new_cases'] is not None and n['new_cases'] != expected_new:
            issues.append(f'Новые случаи {n["new_cases"]}/{expected_new}')
        if n['keys'] != expected + expected_new:
            issues.append(f'Ключ {n["keys"]}/{expected + expected_new}')
        result.append({'counts': n, 'expected': expected, 'expected_new': req['new_cases'],
                       'expected_keys': expected + expected_new, 'reserve_per_case': req['reserve_per_case'],
                       'rows': rows, 'issues': issues})
    return result


RULE_PROPOSAL = c.obj('Правила', {'variants': c.seq('Варианты', c.obj('Вариант', {
    'index': c.field('int', 'Номер варианта'), 'rules': c.seq('Правила', c.TEXT), 'note': c.TEXT}))})


def rules_digest(rules):
    import json
    return c.digest(json.dumps(rules, ensure_ascii=False, separators=(',', ':')))


def approved_rules(content, metadata, index):
    v = content['variants'][index]
    return bool(v['rules']) and all(s.strip() for s in v['rules']) and (
        metadata.get('approved_practice_rules', {}).get(v['name']) == rules_digest(v['rules']))


def fill_existing(content, index, context, block):
    v = content['variants'][index]
    return (block == 'basic' and bool(context.get('case_count')) and
            len(v['cases']) == context['case_count'] and not v['new_cases'] and
            bool(v['rules']) and all(r.strip() for r in v['rules']))


def selected_variants(content, indices):
    if not isinstance(indices, list) or not indices or any(type(i) is not int for i in indices) or len(set(indices)) != len(indices):
        raise ValueError('Выберите студенческие варианты')
    if any(type(i) is not int or not 0 <= i < len(content['variants']) or
           teacher_variant(content['variants'][i]['name']) for i in indices):
        raise ValueError('Выберите студенческие варианты')
    names = [v['name'] for v in content['variants']]
    if any(names.count(names[i]) != 1 for i in indices):
        raise ValueError('Названия вариантов должны быть уникальны')
    return indices


def validate_rules_proposal(result, indices):
    c.check_shape(result, RULE_PROPOSAL)
    if sorted(x['index'] for x in result['variants']) != sorted(indices):
        raise ValueError('Предложение не соответствует выбранным вариантам')
    if any(not x['rules'] or any(not r.strip() for r in x['rules']) for x in result['variants']):
        raise ValueError('Модель не предложила полные правила')
    return result


def diagnostics(content, context, block):
    if block not in ('basic', 'advanced'):
        return []
    req = requirements(context, block)
    issues = []
    services = unverified_services(content)
    if services:
        issues.append('Проверьте доступность и бесплатный доступ в РФ или уберите рекомендацию: ' + ', '.join(services))
    variants = content.get('variants', [])
    students = [v for v in variants if not teacher_variant(v['name'])]
    if len(students) < 3:
        issues.append('Нужно не менее трёх студенческих вариантов')
    names = [v['name'] for v in students]
    if len(set(names)) != len(names):
        issues.append('Названия студенческих вариантов повторяются')
    checks = readiness(content, context, block)
    for i, v in enumerate(variants):
        name = v['name'] or 'Без названия'
        if teacher_variant(name):
            issues.append(name + ' · находится среди студенческих вариантов')
            continue
        legacy = legacy_materials(v)
        if legacy:
            issues.append(name + ' · проверьте перенос старых таблиц и решений в раздел преподавателя · ' +
                          ', '.join(v['materials'][i]['title'] for i in legacy))
        cases, new = v['cases'], v['new_cases']
        ids = [x['id'] for x in cases + new]
        key = next((k for k in content['teacher_keys'] if k['variant'] == name), {})
        answers = key.get('answers', [])
        ai = v['ai_responses']
        expected = req['cases']
        counts = checks[i]['counts']
        parts = []
        if expected is not None:
            parts.append(f'заявки {counts["cases"]}/{expected}')
            if req['reserve_per_case']:
                parts.append(f'резервные ответы ИИ {counts["ai"]}/{expected}')
            if req['new_cases'] is not None:
                parts.append(f'новые случаи {counts["new_cases"]}/{req["new_cases"]}')
            parts.append(f'ключ {counts["keys"]}/{checks[i]["expected_keys"]}')
        problems = []
        if len(set(ids)) != len(ids):
            problems.append('повторяются ID заявок')
        for label, rows, field in [('заявки', cases + new, 'request'), ('ответы ИИ', ai, 'text'),
                                   ('обоснования', answers, 'reason')]:
            values = [' '.join(x[field].casefold().split()).removeprefix('учебный пример ответа ии. ')
                      for x in rows if x[field].strip()]
            if len(values) != len(set(values)):
                problems.append(label + ' содержат дубликаты')
        for label, rows, allowed in [('ответы ИИ', ai, {x['id'] for x in cases}),
                                     ('ключ', answers, set(ids))]:
            refs = [x['case_id'] for x in rows]
            if len(set(refs)) != len(refs) or set(refs) - allowed:
                problems.append(label + ' содержит повторные или неизвестные ID')
        incomplete = bool(checks[i]['issues'])
        if incomplete or problems:
            issues.append(' · '.join([name, *parts, *problems]))
    return issues


def completion_plan(content, index, context, block):
    variants = content['variants']
    if type(index) is not int or not 0 <= index < len(variants) or teacher_variant(variants[index]['name']):
        raise ValueError('Выберите студенческий вариант')
    v = variants[index]
    req = requirements(context, block)
    keys = [k for k in content['teacher_keys'] if k['variant'] == v['name']]
    if len(keys) > 1 or sum(x['name'] == v['name'] for x in variants) != 1:
        raise ValueError('Сначала устраните неоднозначную связь ключа и варианта')
    key = keys[0] if keys else {'variant': v['name'], 'answers': [], 'solution': ''}
    if fill_existing(content, index, context, block):
        check = readiness(content, context, block)[index]
        for rows, label in ((v['ai_responses'], 'ответов ИИ'), (key['answers'], 'решений')):
            refs = [a['case_id'] for a in rows]
            if len(set(refs)) != len(refs):
                raise ValueError('Устраните повторные связи ' + label + ' с заявками')
        missing_ai = [r['id'] for r in check['rows'] if not r['ai_ok']]
        missing_keys = [r['id'] for r in check['rows'] if not r['key_ok']]
        ai_by_id = {a['case_id']: a for a in v['ai_responses']}
        key_by_id = {a['case_id']: a for a in key['answers']}
        repairs = []
        for ident in missing_ai:
            if ident in ai_by_id:
                repairs.append({'kind': 'ai_text', 'case_id': ident})
        for ident in missing_keys:
            if ident in key_by_id:
                for field in ('decision', 'reason'):
                    if not key_by_id[ident][field].strip():
                        repairs.append({'kind': field, 'case_id': ident})
        return {'cases': [], 'new_cases': [],
                'ai_responses': [i for i in missing_ai if i not in ai_by_id],
                'answers': [i for i in missing_keys if i not in key_by_id],
                'missing_ai_ids': missing_ai, 'missing_key_ids': missing_keys, 'fill_only': True,
                'rules': False, 'requirements': requirements(context, block), 'key': key, 'repairs': repairs}
    used = {x['id'] for x in v['cases'] + v['new_cases']}
    if len(used) != len(v['cases']) + len(v['new_cases']):
        raise ValueError('Сначала исправьте повторяющиеся ID заявок вручную')
    reserved = used | {a['case_id'] for a in v['ai_responses'] + key['answers']}
    def allocate(prefix, count):
        result, n = [], 1
        while len(result) < max(0, count):
            ident = prefix + str(n)
            n += 1
            if ident not in reserved:
                reserved.add(ident)
                result.append(ident)
        return result
    case_ids = allocate('', (req['cases'] or 0) - len(v['cases'])) if req['cases'] else []
    new_ids = allocate('N', (req['new_cases'] or 0) - len(v['new_cases'])) if req['new_cases'] else []
    base_ids = [x['id'] for x in v['cases']] + case_ids
    all_ids = base_ids + [x['id'] for x in v['new_cases']] + new_ids
    repairs = []
    for case in v['cases'] + v['new_cases']:
        for field in ('request', 'found_item'):
            if not case[field].strip():
                repairs.append({'kind': field, 'case_id': case['id']})
    for row in v['ai_responses']:
        if row['case_id'] in used and not row['text'].strip():
            repairs.append({'kind': 'ai_text', 'case_id': row['case_id']})
    for row in key['answers']:
        for field in ('decision', 'reason'):
            if row['case_id'] in used and not row[field].strip():
                repairs.append({'kind': field, 'case_id': row['case_id']})
    for kind, rows, id_field, value_field in (
            ('request', v['cases'] + v['new_cases'], 'id', 'request'),
            ('ai_text', v['ai_responses'], 'case_id', 'text'),
            ('reason', key['answers'], 'case_id', 'reason')):
        seen_text = set()
        for row in rows:
            value = ' '.join(row[value_field].casefold().split())
            if value and value in seen_text and row[id_field] in used:
                repairs.append({'kind': kind, 'case_id': row[id_field]})
            seen_text.add(value)
    return {'cases': case_ids, 'new_cases': new_ids,
            'ai_responses': [i for i in base_ids if i not in {a['case_id'] for a in v['ai_responses']}]
                            if req['reserve_per_case'] and req['cases'] else [],
            'answers': [i for i in all_ids if i not in {a['case_id'] for a in key['answers']}],
            'rules': not bool(v['rules']), 'requirements': req, 'key': key, 'repairs': repairs}


CASE_ADD = c.obj('Заявка', {'id': c.string('ID'), 'request': c.TEXT, 'found_item': c.TEXT})
AI_ADD = c.obj('Ответ', {'case_id': c.string('ID'), 'text': c.TEXT})
KEY_ADD = c.obj('Решение', {'case_id': c.string('ID'), 'decision': c.TEXT, 'reason': c.TEXT})
COMPLETION = c.obj('Дополнения', {'cases': c.seq('Заявки', CASE_ADD), 'new_cases': c.seq('Новые случаи', CASE_ADD),
    'ai_responses': c.seq('Ответы ИИ', AI_ADD), 'answers': c.seq('Ключ', KEY_ADD),
    'rules': c.seq('Правила', c.TEXT), 'conflicts': c.seq('Предлагаемые исправления существующих записей', c.TEXT),
    'changes': c.seq('Предложения правок', c.obj('Правка', {'kind': c.string('Поле'),
        'case_id': c.string('ID заявки'), 'value': c.TEXT, 'reason': c.TEXT}))})


def fill_fields(plan):
    """Only request fields that are actually missing, grouped by saved case ID."""
    fields = {}
    for ident in plan['ai_responses']:
        fields.setdefault(ident, {})['ai_text'] = c.TEXT
    for ident in plan['answers']:
        fields.setdefault(ident, {}).update(decision=c.TEXT, reason=c.TEXT)
    for repair in plan['repairs']:
        fields.setdefault(repair['case_id'], {})[repair['kind']] = c.TEXT
    return fields


def fill_spec(fields, rule_count):
    return c.obj('Дополнение', {'items': c.obj('По ID заявки', {
        ident: c.obj('Недостающие поля', {**values, **(
            {'rule_number': c.field('select', 'Номер правила', choices=[str(i+1) for i in range(rule_count)])}
            if 'reason' in values else {})}) for ident, values in fields.items()})})


def fill_reply(raw, plan, fields, variant):
    """Convert the focused model response into the existing review/preview format."""
    result = {k: [] for k in ('cases', 'new_cases', 'ai_responses', 'answers', 'rules', 'conflicts', 'changes')}
    warnings = []
    items = raw.get('items') if isinstance(raw, dict) else None
    if not isinstance(items, dict):
        return result, ['Модель не вернула записи по ID заявок.']
    if set(items) - set(fields):
        warnings.append('Лишние ID заявок пропущены.')
    def value(ident, field):
        row = items.get(ident)
        text = row.get(field) if isinstance(row, dict) else None
        if not isinstance(text, str) or not text.strip():
            return ''
        try:
            c.check_shape(text, c.TEXT)
        except ValueError:
            return ''
        return text.strip()
    def evidence(ident):
        case = next((x for x in variant['cases'] if x['id'] == ident), None)
        if not case:
            return ''
        text = case['request'].strip() or case['found_item'].strip()
        if len(text) > 100:
            text = text[:100].rsplit(' ', 1)[0] or text[:100]
        return text
    def grounded(ident, field):
        text = value(ident, field)
        if not text:
            return ''
        if field == 'ai_text' and len(text) < 40:
            warnings.append('Слишком короткий ответ ИИ · заявка ' + ident)
            return ''
        if field == 'reason':
            number = value(ident, 'rule_number')
            if number not in {str(i+1) for i in range(len(variant['rules']))}:
                match = re.search(r'правил[оа]\s*(?:№|#)?\s*(\d+)', text, re.I)
                number = match[1] if match else ''
            if number not in {str(i+1) for i in range(len(variant['rules']))}:
                warnings.append('Не указан действующий номер правила · заявка ' + ident)
                return ''
            text = re.sub(r'^\s*Правило\s*№?\s*\d+[. :–-]*', '', text, flags=re.I).strip()
            if len(text) < 15:
                warnings.append('Недостаточно обоснования · заявка ' + ident)
                return ''
            text = 'Правило №' + number + '. ' + text
        if field in ('reason', 'ai_text') and not case_evidence(text, variant, {'cases': [], 'new_cases': []}, ident):
            quote = evidence(ident)
            if quote:
                text += ' Данные заявки: «' + quote + '».'
        return text
    for ident in plan['ai_responses']:
        text = grounded(ident, 'ai_text')
        if text:
            result['ai_responses'].append({'case_id': ident, 'text': text})
    for ident in plan['answers']:
        decision, reason = value(ident, 'decision'), grounded(ident, 'reason')
        if decision and reason:
            result['answers'].append({'case_id': ident, 'decision': decision, 'reason': reason})
    for repair in plan['repairs']:
        ident, field = repair['case_id'], repair['kind']
        text = grounded(ident, field)
        if text:
            result['changes'].append({'kind': field, 'case_id': ident, 'value': text, 'reason': 'Заполнение пустого поля'})
    if any(not value(ident, field) for ident, values in fields.items() for field in values):
        warnings.append('Модель оставила часть запрошенных полей пустыми.')
    return result, warnings


def review_completion(content, index, plan, additions):
    """Keep usable additions from a partial response and report rejected records."""
    additions = deepcopy(additions)
    additions.setdefault('changes', [])
    c.check_shape(additions, COMPLETION)
    v, warnings = content['variants'][index], []
    accepted = {k: [] for k in ('cases', 'new_cases', 'ai_responses', 'answers', 'rules', 'conflicts', 'changes')}
    valid_ids = {x['id'] for x in v['cases'] + v['new_cases']}
    seen_requests = {' '.join(x['request'].casefold().split()) for x in v['cases'] + v['new_cases']}
    seen_ai = {' '.join(x['text'].casefold().split()).removeprefix('учебный пример ответа ии. ') for x in v['ai_responses'] if x['text'].strip()}
    seen_reasons = {' '.join(x['reason'].casefold().split()) for x in plan['key']['answers'] if x['reason'].strip()}
    for field in ('cases', 'new_cases', 'ai_responses', 'answers'):
        id_field = 'id' if field in ('cases', 'new_cases') else 'case_id'
        seen = set()
        for item in additions[field]:
            ident = item[id_field]
            normalized = ' '.join(item.get('request', '').casefold().split())
            valid = (ident in plan[field] and ident not in seen and all(s.strip() for s in item.values()))
            reason = 'неверный или повторный ID либо пустые поля'
            if id_field == 'id' and normalized in seen_requests:
                valid = False
                reason = 'повторная заявка'
            if field == 'ai_responses' and ident not in {x['id'] for x in v['cases']} | {x['id'] for x in accepted['cases']}:
                valid = False
            if field == 'answers' and ident not in valid_ids:
                valid = False
            if field == 'ai_responses' and (len(item['text'].strip()) < 40 or
                    not case_evidence(item['text'], v, accepted, ident) or
                    ' '.join(item['text'].casefold().split()).removeprefix('учебный пример ответа ии. ') in seen_ai):
                valid = False
                reason = 'короткий ответ, повтор или отсутствуют данные заявки'
            if field == 'answers' and (not grounded_reason(item['reason'], v, accepted, ident) or
                    ' '.join(item['reason'].casefold().split()) in seen_reasons):
                valid = False
                reason = 'нет действующего правила, данных заявки или основание повторяется'
            if not valid:
                labels = {'cases': 'заявка', 'new_cases': 'новый случай', 'ai_responses': 'ответ ИИ', 'answers': 'решение'}
                warnings.append('Не принято · ' + labels[field] + ' · заявка ' + ident[:40] + ' · ' + reason)
                continue
            accepted[field].append(item)
            seen.add(ident)
            if field == 'ai_responses':
                seen_ai.add(' '.join(item['text'].casefold().split()))
                item['text'] = 'Учебный пример ответа ИИ. ' + item['text'].removeprefix('Учебный пример ответа ИИ. ')
            if field == 'answers':
                seen_reasons.add(' '.join(item['reason'].casefold().split()))
            if id_field == 'id':
                valid_ids.add(ident)
                seen_requests.add(normalized)
    accepted['conflicts'] = [s for s in additions['conflicts'] if s.strip()]
    # Existing fields are never overwritten by the automatic merge.
    seen_changes = set()
    proposed_values = set()
    for change in additions['changes']:
        target = (change['kind'], change['case_id'])
        if (target[0] not in ('request', 'found_item', 'ai_text', 'decision', 'reason') or
                target[1] not in {x['id'] for x in v['cases'] + v['new_cases']} or
                target in seen_changes or not change['value'].strip() or not change['reason'].strip() or
                change_target(v, plan['key'], *target) is None):
            warnings.append('Не принята правка · ' + target[0][:30] + ' · ' + target[1][:30])
            continue
        if plan.get('fill_only'):
            row, field = change_target(v, plan['key'], *target)
            if target not in {(x['kind'], x['case_id']) for x in plan['repairs']} or row[field].strip():
                warnings.append('Заполненные поля сохранены · ' + target[1])
                continue
        seen_changes.add(target)
        if target[0] == 'reason' and not grounded_reason(change['value'], v, accepted, target[1]):
            warnings.append('Не принято обоснование без правила и данных · ' + target[1])
            continue
        if target[0] == 'ai_text' and (len(change['value'].strip()) < 40 or
                not case_evidence(change['value'], v, accepted, target[1])):
            warnings.append('Не принят ответ без данных заявки · ' + target[1])
            continue
        field = {'request': 'request', 'ai_text': 'text', 'reason': 'reason'}.get(target[0])
        if field:
            rows = (v['cases'] + v['new_cases'] if target[0] == 'request' else
                    v['ai_responses'] if target[0] == 'ai_text' else plan['key']['answers'])
            value = ' '.join(change['value'].casefold().split()).removeprefix('учебный пример ответа ии. ')
            if ((field, value) in proposed_values or any(
                    (x.get('id', x.get('case_id')) != target[1] and
                     ' '.join(x[field].casefold().split()).removeprefix('учебный пример ответа ии. ') == value)
                    for x in rows)):
                warnings.append('Не принята повторная запись · ' + target[1])
                continue
            proposed_values.add((field, value))
        accepted['changes'].append(change)
    if plan['rules']:
        accepted['rules'] = [s for s in additions['rules'] if s.strip()]
    elif additions['rules']:
        warnings.append('Изменения правил требуют отдельного согласования')
    return accepted, warnings


def grounded_reason(reason, variant, additions, ident):
    match = re.search(r'правил[оа]\s*(?:№|#)?\s*(\d+)', reason, re.I)
    return bool(match and 1 <= int(match[1]) <= len(variant['rules']) and case_evidence(reason, variant, additions, ident))


def case_evidence(reason, variant, additions, ident):
    case = next((x for x in variant['cases'] + variant['new_cases'] + additions['cases'] + additions['new_cases']
                 if x['id'] == ident), None)
    if not case:
        return False
    quotes = re.findall(r'«([^»]{3,})»|"([^"]{3,})"', reason)
    haystack = (case['request'] + ' ' + case['found_item']).casefold()
    return any((a or b).casefold() in haystack for a, b in quotes)


def completion_preview(content, index, plan, additions, warnings):
    proposed = merge_completion(content, index, plan, additions)
    v = proposed['variants'][index]
    key = next(k for k in proposed['teacher_keys'] if k['variant'] == v['name'])
    old = content['variants'][index]
    old_ids = {x['id'] for x in old['cases'] + old['new_cases']}
    old_ai = {x['case_id'] for x in old['ai_responses']}
    old_keys = {x['case_id'] for x in plan['key']['answers']}
    rows = []
    for case in v['cases'] + v['new_cases']:
        ident = case['id']
        ai = next((a['text'] for a in v['ai_responses'] if a['case_id'] == ident), '')
        answer = next((a for a in key['answers'] if a['case_id'] == ident), {})
        rows.append({'id': ident, 'request': case['request'], 'found_item': case['found_item'],
                     'ai': ai, 'decision': answer.get('decision', ''), 'reason': answer.get('reason', ''),
                     'added_case': ident not in old_ids, 'added_ai': ident not in old_ai and bool(ai),
                     'added_key': ident not in old_keys and bool(answer)})
    changes = []
    for change in additions['changes']:
        row, field = change_target(old, plan['key'], change['kind'], change['case_id'])
        changes.append({**change, 'before': row[field], 'fill': not bool(row[field].strip())})
    filled = merge_completion(content, index, plan, additions, [i for i, x in enumerate(changes) if x['fill']])
    remaining = completion_plan(filled, index, {'case_count': plan['requirements']['cases'],
        'new_case_count': plan['requirements']['new_cases']}, 'basic' if plan['requirements']['reserve_per_case'] else 'advanced')
    return {'rows': rows, 'changes': changes, 'warnings': warnings + additions['conflicts'],
            'remaining': {k: remaining[k] for k in ('cases', 'new_cases', 'ai_responses', 'answers', 'repairs')}}


def change_target(variant, key, kind, ident):
    if kind in ('request', 'found_item'):
        rows, field = [x for x in variant['cases'] + variant['new_cases'] if x['id'] == ident], kind
    elif kind == 'ai_text':
        rows, field = [x for x in variant['ai_responses'] if x['case_id'] == ident], 'text'
    else:
        rows, field = [x for x in key['answers'] if x['case_id'] == ident], kind
    return (rows[0], field) if len(rows) == 1 else None


def merge_completion(content, index, plan, additions, approved_changes=()):
    additions = deepcopy(additions)
    additions.setdefault('changes', [])
    c.check_shape(additions, COMPLETION)
    result = deepcopy(content)
    v = result['variants'][index]
    key = next((k for k in result['teacher_keys'] if k['variant'] == v['name']), None)
    if key is None:
        key = deepcopy(plan['key'])
        result['teacher_keys'].append(key)
    for field in ('cases', 'new_cases', 'ai_responses', 'answers'):
        id_field = 'id' if field in ('cases', 'new_cases') else 'case_id'
        target = key['answers'] if field == 'answers' else v[field]
        allowed = set(plan[field])
        seen = set()
        for item in additions[field]:
            ident = item[id_field]
            if ident not in allowed or ident in seen:
                raise ValueError('Модель предложила неизвестный или повторный ID: ' + ident[:30])
            if not all(s.strip() for s in item.values()):
                raise ValueError('Модель вернула пустую запись')
            if id_field == 'id' and any(x['request'].strip().casefold() == item['request'].strip().casefold()
                                         for x in v['cases'] + v['new_cases']):
                raise ValueError('Модель предложила дубликат заявки')
            seen.add(ident)
            target.append(deepcopy(item))
    if additions['rules'] and not plan['rules']:
        raise ValueError('Существующие правила изменяются только вручную')
    if plan['rules']:
        v['rules'] = additions['rules']
    if approved_changes:
        if not isinstance(approved_changes, (list, tuple)) or any(type(i) is not int for i in approved_changes):
            raise ValueError('Некорректный выбор правок')
        if len(set(approved_changes)) != len(approved_changes) or any(type(i) is not int or not 0 <= i < len(additions['changes']) for i in approved_changes):
            raise ValueError('Некорректный выбор правок')
        for i in approved_changes:
            change = additions['changes'][i]
            target = change_target(v, key, change['kind'], change['case_id'])
            if not target:
                raise ValueError('Связь правки изменилась')
            row, field = target
            if plan.get('fill_only') and (row[field].strip() or
                    (change['kind'], change['case_id']) not in {(x['kind'], x['case_id']) for x in plan['repairs']}):
                raise ValueError('Заполненные поля нельзя заменять при дополнении')
            value = change['value']
            if change['kind'] == 'ai_text':
                value = 'Учебный пример ответа ИИ. ' + value.removeprefix('Учебный пример ответа ИИ. ')
            row[field] = value
    from collections import Counter
    old_v = content['variants'][index]
    old_key = next((k for k in content['teacher_keys'] if k['variant'] == old_v['name']), {'answers': []})
    for rows, old_rows, field in ((v['cases'] + v['new_cases'], old_v['cases'] + old_v['new_cases'], 'request'),
            (v['ai_responses'], old_v['ai_responses'], 'text'), (key['answers'], old_key['answers'], 'reason')):
        def values(items):
            return Counter(' '.join(x[field].casefold().split()).removeprefix('учебный пример ответа ии. ')
                           for x in items if x[field].strip())
        before, after = values(old_rows), values(rows)
        if approved_changes and any(n > 1 and n > before[value] for value, n in after.items()):
            raise ValueError('После правок остаются дубликаты. Проверьте записи вручную.')
    return result


def move_teacher(content, index, stored):
    result, teacher = deepcopy(content), deepcopy(stored)
    if type(index) is not int or not 0 <= index < len(result['variants']):
        raise ValueError('Раздел не найден')
    v = result['variants'][index]
    if not teacher_variant(v['name']):
        raise ValueError('Это студенческий вариант')
    keys = [k for k in result['teacher_keys'] if k['variant'] == v['name']]
    teacher.append({'variant': v, 'keys': keys})
    result['variants'].pop(index)
    result['teacher_keys'] = [k for k in result['teacher_keys'] if k['variant'] != v['name']]
    return result, teacher

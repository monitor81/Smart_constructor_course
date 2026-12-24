"""Assessment contracts, source selection and local validation."""
from copy import deepcopy
import csv
from hashlib import sha256
from io import StringIO
import re
import uuid

from services import research_documents as documents, assessment_scopes
from services.deck_edit import annotate, info

BLOCKS = {'questions': 'Вопросы по лекции', 'test': 'Тест',
          'basic': 'Базовое задание', 'advanced': 'Продвинутое задание'}
PRACTICE_FIELDS = ('Практика по программе', 'Связь с практическим заданием', 'Проверка индикаторов')
MAP_FIELDS = ('Цель лекции', 'Ожидаемые результаты', 'Обязательные понятия', 'Индикаторы',
              'Содержание и объяснения', 'Демонстрации и интерактивные точки')


def uid():
    return uuid.uuid4().hex


def digest(value):
    return sha256(value.encode('utf-8')).hexdigest()


def field(kind, label, **kw):
    return {'kind': kind, 'label': label, **kw}


def obj(label, fields):
    return field('object', label, fields=fields)


def seq(label, item):
    return field('list', label, item=item)


def string(label, kind='text', **kw):
    return field(kind, label, **kw)


ID = field('hidden', 'ID')
TIME = field('time', 'Временная метка после появления видео')
REF = string('Опорный фрагмент', 'ref')
TEXT = string('Текст', 'long')
PAIR = obj('Пара', {'left': string('Первый элемент'), 'right': string('Соответствие')})
QUESTION = obj('Вопрос', {'id': ID, 'prompt': string('Формулировка', 'long'),
    'block': string('Смысловой блок'), 'source_ref': REF, 'answer_guidance': string('Ориентиры ответа', 'long')})
CHOICE = {'prompt': string('Формулировка', 'long'), 'options': seq('Варианты ответа', TEXT),
          'correct_index': field('int', 'Номер правильного варианта (с нуля)'),
          'explanation': string('Объяснение', 'long'), 'source_ref': REF}
H5P = obj('Контрольная точка', {'id': ID, 'point_id': string('ID точки', 'hidden'),
    'purpose': field('hidden', 'Назначение'), 'lecture': field('hidden', 'Лекция'),
    'block': string('Смысловая привязка'),
    'type': field('select', 'Тип задания', choices=['single_choice', 'matching']),
    **CHOICE, 'pairs': seq('Пары сопоставления', PAIR), 'retry': field('bool', 'Повторная попытка'),
    'placement': string('Место показа'), 'slide_id': string('Слайд', 'slide'),
    'timecode': TIME})
FINAL = obj('Задание', {'id': ID, 'purpose': field('hidden', 'Назначение'), **CHOICE})
CASE = obj('Заявка', {'id': string('Номер'), 'request': string('Обращение', 'long'),
                      'found_item': string('Описание найденного предмета', 'long')})
AI = obj('Ответ ИИ', {'case_id': string('Номер заявки'), 'text': string('Учебный ответ ИИ', 'long')})
MATERIAL = obj('Приложение', {'title': string('Название'), 'format': field('select', 'Формат', choices=['txt', 'csv', 'py', 'html', 'md', 'json']),
                              'content': string('Содержимое файла', 'long')})
VARIANT = obj('Вариант', {'name': string('Название'), 'rules': seq('Правила выдачи', TEXT),
    'cases': seq('Учебные заявки', CASE), 'ai_responses': seq('Резервные ответы ИИ', AI),
    'new_cases': seq('Новые случаи', CASE), 'materials': seq('Файлы исходных материалов', MATERIAL)})
RUBRIC = obj('Критерий', {'criterion': string('Критерий'), 'max_points': field('int', 'Баллы'),
    'description': string('Дескриптор', 'long'), 'indicator': string('Индикатор')})
KEY = obj('Ключ', {'variant': string('Вариант'), 'answers': seq('Ответы', obj('Ответ',
    {'case_id': string('Номер заявки'), 'decision': string('Решение', 'long'),
     'reason': string('Обоснование', 'long')})), 'solution': string('Эталонное решение', 'long')})
PRACTICE = {'title': string('Название'), 'goal': string('Цель', 'long'),
    'context': string('Ситуация', 'long'), 'steps': seq('Шаги', TEXT),
    'submission': string('Результат и порядок сдачи', 'long'),
    'tool_guidance': string('Работа с ИИ и резервный вариант', 'long'),
    'variants': seq('Исходные данные', VARIANT), 'submission_fields': seq('Поля шаблона сдачи', TEXT),
    'rubric': seq('Критерии оценки', RUBRIC), 'example': string('Пример на другом наборе', 'long'),
    'control_question': string('Индивидуальный контрольный вопрос', 'long'),
    'teacher_keys': seq('Ключи преподавателя', KEY), 'assumptions': seq('На согласование', TEXT)}
SPECS = {'questions': obj('Вопросы', {'items': seq('Вопросы по лекции', QUESTION)}),
         'test': obj('Тест', {'h5p': seq('Контрольные точки H5P', H5P),
                              'final': seq('Итоговый тест', FINAL)}),
         'basic': obj('Практика', PRACTICE), 'advanced': obj('Практика', PRACTICE)}

# The model need not repeat IDs and variant names that the application can assign.
WIRE_CASE = obj('Случай', {'request': CASE['fields']['request'], 'found_item': CASE['fields']['found_item']})
WIRE_ANSWER = obj('Решение', {'decision': KEY['fields']['answers']['item']['fields']['decision'],
                              'reason': KEY['fields']['answers']['item']['fields']['reason']})
WIRE_VARIANT = obj('Вариант', {'name': VARIANT['fields']['name'], 'rules': VARIANT['fields']['rules'],
    'cases': seq('Случаи по порядку', WIRE_CASE), 'ai_responses': seq('Ответы ИИ по порядку', TEXT),
    'new_cases': seq('Новые случаи', WIRE_CASE), 'materials': VARIANT['fields']['materials'],
    'key': obj('Ключ', {'answers': seq('Решения в порядке случаев', WIRE_ANSWER),
                        'solution': KEY['fields']['solution']})})
PRACTICE_WIRE = obj('Практика', {**{k: v for k, v in PRACTICE.items() if k != 'teacher_keys'},
                                'variants': seq('Варианты', WIRE_VARIANT)})


def expand_practice(content):
    """Assign case IDs and move teacher keys into their separate section."""
    check_shape(content, PRACTICE_WIRE)
    content = deepcopy(content)
    keys = []
    for variant in content['variants']:
        for i, case in enumerate(variant['cases'], 1):
            case['id'] = str(i)
        for i, case in enumerate(variant['new_cases'], 1):
            case['id'] = 'N' + str(i)
        ids = [c['id'] for c in variant['cases'] + variant['new_cases']]
        variant['ai_responses'] = [{'case_id': variant['cases'][i]['id'] if i < len(variant['cases']) else
                                    'unknown-' + str(i+1), 'text': text}
                                   for i, text in enumerate(variant['ai_responses'])]
        key = variant.pop('key')
        answers = [{**a, 'case_id': ids[i] if i < len(ids) else 'unknown-' + str(i+1)}
                   for i, a in enumerate(key['answers'])]
        keys.append({'variant': variant['name'], 'answers': answers, 'solution': key['solution']})
    content['teacher_keys'] = keys
    return content
MANAGED = {'id', 'placement', 'slide_id', 'timecode'}


def defaults(spec):
    kind = spec['kind']
    if kind == 'object':
        return {k: defaults(v) for k, v in spec['fields'].items()}
    if kind == 'list':
        return []
    if kind == 'int':
        return 0
    if kind == 'bool':
        return True
    if kind == 'select':
        return spec['choices'][0]
    return uid() if spec is ID else None if spec is TIME else ''


def managed(spec, key, child):
    return (child is ID or (spec is H5P and key in ('purpose', 'lecture', 'block', 'placement', 'slide_id', 'timecode'))
            or (spec is FINAL and key == 'purpose'))


def model_schema(spec, reference_ids=None):
    if spec is REF and reference_ids:
        return {'type': 'string', 'enum': list(reference_ids)}
    kind = spec['kind']
    if kind == 'object':
        fields = {k: v for k, v in spec['fields'].items() if not managed(spec, k, v)}
        return {'type': 'object', 'properties': {k: model_schema(v, reference_ids) for k, v in fields.items()},
                'required': list(fields), 'additionalProperties': False}
    if kind == 'list':
        return {'type': 'array', 'items': model_schema(spec['item'], reference_ids)}
    if kind == 'int':
        return {'type': 'integer'}
    if kind == 'bool':
        return {'type': 'boolean'}
    if kind == 'select':
        return {'type': 'string', 'enum': spec['choices']}
    return {'type': 'string'}


def model_references(context):
    """Give the model short, request-local labels and retain the exact source IDs."""
    fragments = context['fragments']
    theory = [f for f in fragments if f['id'].startswith('theory-')]
    if len(theory) > 24:
        selected = {theory[round(i * (len(theory)-1) / 23)]['id'] for i in range(24)}
        fragments = [f for f in fragments if not f['id'].startswith('theory-') or f['id'] in selected]
    aliases = {f'S{i:02d}': f for i, f in enumerate(fragments, 1)}
    return [{**f, 'id': alias} for alias, f in aliases.items()], aliases


def reference_items(content, block):
    groups = ([('Вопросы', content.get('items', []))] if block == 'questions' else
              [('H5P', content.get('h5p', [])), ('Итоговый тест', content.get('final', []))]
              if block == 'test' else [])
    for label, items in groups:
        if isinstance(items, list):
            for i, item in enumerate(items, 1):
                if isinstance(item, dict):
                    yield f'{label} · задание {i}', item


def resolve_references(content, block, aliases):
    """Resolve only exact aliases, IDs, or a uniquely matching source quotation."""
    if not isinstance(content, dict):
        return content, []
    by_id = {f['id']: f['id'] for f in aliases.values()}
    unresolved = []
    for label, item in reference_items(content, block):
        value = item.get('source_ref')
        value = value.strip().strip('`"«» ') if isinstance(value, str) else ''
        match = re.fullmatch(r'[sS]0*(\d{1,3})', value) if len(value) <= 8 else None
        alias = f'S{int(match[1]):02d}' if match else value
        ref = aliases.get(alias)
        target = ref['id'] if ref else by_id.get(value)
        if not target and len(value) >= 24:
            needle = ' '.join(value.casefold().split())
            matches = [f['id'] for f in aliases.values() if needle in ' '.join(f['text'].casefold().split())]
            if len(matches) == 1:
                target = matches[0]
        item['source_ref'] = target or ''
        if not target:
            unresolved.append(label)
    return content, unresolved


def missing_references(content, block, context):
    refs = {f['id'] for f in context['fragments']}
    return [label for label, item in reference_items(content, block) if item.get('source_ref') not in refs]


def check_shape(value, spec, model=False):
    kind = spec['kind']
    if kind == 'object':
        fields = {k: v for k, v in spec['fields'].items() if not (model and managed(spec, k, v))}
        if not isinstance(value, dict) or set(value) != set(fields):
            raise ValueError('Неверные поля структуры материала')
        for key, child in fields.items():
            check_shape(value[key], child, model)
    elif kind == 'list':
        if not isinstance(value, list) or len(value) > 200:
            raise ValueError('Некорректный список материала')
        for item in value:
            check_shape(item, spec['item'], model)
    elif kind == 'int':
        if type(value) is not int or not -1 <= value <= 10000:
            raise ValueError('Некорректное число')
    elif kind == 'bool':
        if type(value) is not bool:
            raise ValueError('Некорректный переключатель')
    elif spec is TIME:
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r'(?:\d{1,2}:)?[0-5]?\d:[0-5]\d(?:\.\d{1,3})?', value)):
            raise ValueError('Укажите временную метку в формате ММ:СС или ЧЧ:ММ:СС')
    elif not isinstance(value, str) or len(value) > 20000 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', value):
        raise ValueError('Некорректный текст материала')
    elif kind == 'select' and value not in spec['choices']:
        raise ValueError('Неизвестный тип задания')


def h5p_points(lecture, slides):
    section = next((s['markdown'] for s in lecture['sections']
                    if s['title'] == 'Демонстрации и интерактивные точки'), '')
    matches = list(re.finditer(r'^Контрольная точка H5P (\d+)\.[ \t]*(.*)$', section, re.M | re.I))
    result = []
    for i, match in enumerate(matches):
        body = section[match.end():matches[i+1].start() if i+1 < len(matches) else len(section)].strip()
        body = re.split(r'\n\s*\n(?=После каждого|Контактный)', body, maxsplit=1)[0].strip()
        placement = match.group(2).strip()
        text = placement + '\n' + body
        typ = 'matching' if re.search(r'сопоставлен', text, re.I) else 'single_choice'
        slide = ''
        hints = [('машинного обучения', 'Правила задаёт человек, примеры изучает модель'),
                 ('языковых моделей', 'Языковая модель выбирает следующий токен')]
        candidates = [s for phrase, title in hints if phrase in placement.lower()
                      for s in slides if s['title'] == title]
        normalized = lambda s: ' '.join(re.findall(r'[\wё]+', s.casefold()))
        candidates += [s for s in slides if len(normalized(s['title'])) >= 10
                       and normalized(s['title']) in normalized(placement)]
        explicit = re.search(r'слайд(?:а|е)?\s+№?\s*(\d+)', placement, re.I)
        if explicit and 1 <= int(explicit[1]) <= len(slides):
            candidates.append(slides[int(explicit[1])-1])
        if 'в конце лекции' in placement.lower() and slides:
            candidates.append(slides[-1])
        candidates = list({s['id']: s for s in candidates}.values())
        if len(candidates) == 1:
            slide = candidates[0]['id'] or ''
        result.append({'point_id': f"{lecture['id']}-h5p-{match.group(1)}", 'type': typ,
                       'placement': placement, 'intent': body, 'slide_id': slide, 'timecode': None})
    return result


def route_text(text, level):
    marks = list(re.finditer(r'(?<!\w)(Базовый|Продвинутый)\s+(?:уровень|маршрут)\b', text, re.I))
    if len(marks) < 2:
        return text
    index = 0 if level == 'basic' else 1
    mark = marks[index]
    end = marks[index+1].start() if index+1 < len(marks) else len(text)
    selected = text[mark.start():end]
    common = re.search(r'^(?:Самостоятельная работа|Для обоих)\b', text[marks[1].start():], re.M | re.I)
    common_start = marks[1].start() + common.start() if common else len(text)
    tail = text[common_start:] if common else ''
    selected_end = min(end, common_start)
    return text[:marks[0].start()] + text[mark.start():selected_end] + tail


def new_case_count(text):
    match = re.search(r'(\d+|тр[её]х|три|двух|два)\s+нов\w*\s+(?:случа\w*|обращен\w*|заявк\w*)', text, re.I)
    if not match:
        return None
    word = match[1].casefold()
    return int(word) if word.isdigit() else 3 if word.startswith('тр') else 2


def hours(text):
    result = {'practice': None, 'independent': None}
    for m in re.finditer(r'(\d+)\s+академическ\w*\s+час\w*\s+(практическ\w*|самостоятельн\w*)', text, re.I):
        result['practice' if m[2].lower().startswith('практическ') else 'independent'] = int(m[1])
    for m in re.finditer(r'(практическ\w*\s+(?:работ\w*|заняти\w*)|самостоятельн\w*\s+работ\w*)\s*[—–:-]\s*(\d+)\s+академическ\w*\s+час', text, re.I):
        result['practice' if m[1].lower().startswith('практическ') else 'independent'] = int(m[2])
    return result


def context_for(block, scope, course, theory, storage):
    if block not in BLOCKS:
        raise ValueError('Неизвестный блок')
    practice = block in ('basic', 'advanced')
    if practice:
        binding = assessment_scopes.resolve(course, scope)
        if binding:
            ids = binding['lectures']
        else:
            # Read-only access to kits created under the former topic-wide binding.
            topic = next((t for t in course['topics'] if t['number'] == scope), None)
            if not topic:
                raise ValueError('Привязка практики не найдена')
            ids = topic['lectures']
    else:
        ids = [scope]
    lectures = [l for l in course['lectures'] if l['id'] in ids]
    if len(lectures) != len(ids) or not lectures:
        raise ValueError('Лекция не найдена')
    fragments, warnings, points, slides, hour_values = [], [], [], [], []
    case_count, total_points, indicators = None, None, set()
    extra_count = None
    seen = set()
    for lecture in lectures:
        lid = lecture['id']
        fields = PRACTICE_FIELDS if practice else MAP_FIELDS
        section_map = {s['title']: s['markdown'] for s in lecture['sections']}
        for name in fields:
            value = section_map.get(name, '').strip()
            if not value:
                warnings.append(f'{lecture["number"]} · отсутствует поле «{name}»')
                continue
            if practice and name == 'Связь с практическим заданием':
                hour_values.append(hours(value))
                value = route_text(value, block)
                count = re.search(r'(\d+)\s+учебн\w*\s+(?:обращен\w*|заявк\w*)', value, re.I)
                if count:
                    case_count = int(count[1])
                extra_count = new_case_count(value)
            if practice and name == 'Проверка индикаторов':
                indicators.update(re.findall(r'ПК-\d+\.\d+', value))
                total = re.search(r'из\s+(\d+)\s+балл', value, re.I)
                if total:
                    total_points = int(total[1])
            if practice and name == 'Практика по программе':
                lines = [x for x in value.splitlines() if x.strip()]
                if len(lines) == 2 and all(x.lstrip().startswith('- ') for x in lines):
                    value = lines[0 if block == 'basic' else 1]
                if not re.search(r'[.!?…»]$', value):
                    warnings.append(f'{lecture["number"]} · поле «{name}» может быть незавершённым')
            key = digest(name + '|' + value)
            if key not in seen:
                seen.add(key)
                fragments.append({'id': 'map-' + key[:16], 'lecture': lid, 'section': name, 'text': value})
        doc = theory.document(lid)
        if not doc:
            warnings.append(f'{lecture["number"]} · нет сохранённого текста лекции')
        else:
            blocks = documents.theory_blocks(doc['html'], lid)
            if practice:
                words = set(re.findall(r'[а-яё]{5,}', ' '.join(section_map.get(n, '') for n in fields).lower()))
                blocks = sorted(blocks, key=lambda b: -len(words & set(re.findall(r'[а-яё]{5,}', b['text'].lower()))))[:8]
            elif len(blocks) > 45:
                # Sample across the lecture in source order.
                blocks = [blocks[round(i * (len(blocks)-1) / 44)] for i in range(45)]
            for b in blocks:
                fragments.append({'id': 'theory-' + b['id'], 'lecture': lid, 'section': b['section'], 'text': b['text']})
        if block == 'test':
            deck = info(annotate(storage.read(lid))) if storage.exists(lid) else []
            slides = deck
            points = h5p_points(lecture, deck)
            if not points:
                warnings.append('Контрольные точки H5P в карте отсутствуют')
    merged_hours = {'practice': None, 'independent': None}
    for key in merged_hours:
        values = {h[key] for h in hour_values if h[key] is not None}
        if len(values) == 1:
            merged_hours[key] = values.pop()
        elif len(values) > 1:
            warnings.append('Объём различается между лекциями темы. Уточните объём маршрута.')
    topic_hours = None
    if practice and '_' in scope:
        topic = next((t for t in course['topics'] if scope in t['lectures']), None)
        if topic:
            totals = []
            for l in course['lectures']:
                if l['id'] not in topic['lectures']:
                    continue
                text = assessment_scopes.section(l, 'Связь с практическим заданием')
                if re.search(r'(?:общая\s+практика\s+темы|общая\s+трудо[ёе]мкость\s+темы)', text, re.I):
                    h = hours(text)
                    if any(v is not None for v in h.values()):
                        totals.append(h)
            if totals:
                topic_hours = totals[0]
                warnings.append('В карте указан общий объём темы. Распределение часов между лекциями требует согласования.')
    if practice and not topic_hours and not any(v is not None for h in hour_values for v in h.values()):
        warnings.append('Объём практики и самостоятельной работы отсутствует в карте')
    return {'scope': scope, 'block': block, 'topic_hours': topic_hours, 'lectures': [{'id': l['id'], 'number': l['number'],
            'title': l['title']} for l in lectures], 'fragments': fragments, 'points': points, 'slides': slides,
            'hours': (merged_hours if not topic_hours else {'practice': None, 'independent': None}),
            'case_count': case_count, 'new_case_count': extra_count, 'total_points': total_points, 'indicators': sorted(indicators),
            'warnings': warnings}


def assign(value, spec, model=False):
    value = deepcopy(value)
    if spec['kind'] == 'object':
        for key, child in spec['fields'].items():
            if child is ID and (model or not value.get(key)):
                value[key] = uid()
            elif key in value:
                value[key] = assign(value[key], child, model)
    elif spec['kind'] == 'list':
        value = [assign(v, spec['item'], model) for v in value]
    return value


def enrich(content, block, context, model=False):
    check_shape(content, SPECS[block], model=model)
    content = assign(content, SPECS[block], model)
    if block == 'test':
        points = {p['point_id']: p for p in context['points']}
        for item in content['h5p']:
            p = points.get(item['point_id'])
            if not p:
                raise ValueError('Неизвестная контрольная точка H5P')
            item.update(purpose='H5P', lecture=context['lectures'][0]['number'], block=p['intent'])
            if model:
                item.update(placement=p['placement'], slide_id=p['slide_id'], timecode=None)
        for item in content['final']:
            item['purpose'] = 'Итоговый тест'
    if model and block in ('basic', 'advanced'):
        for warning in context['warnings']:
            note = 'На согласование · ' + warning
            if note not in content['assumptions']:
                content['assumptions'].append(note)
    check_shape(content, SPECS[block])
    return content


def upgrade(content, block):
    """Read older saved practice drafts without changing their stored revision."""
    content = deepcopy(content)
    if content and block in ('basic', 'advanced'):
        for variant in content.get('variants', []):
            variant.setdefault('materials', [])
        for key in content.get('teacher_keys', []):
            key.setdefault('solution', '')
    return content


def material_name(variant_index, material_index, material):
    return f'variant-{variant_index+1}-material-{material_index+1}.{material["format"]}'


def validate(content, block, context):
    check_shape(content, SPECS[block])
    if block in ('basic', 'advanced'):
        from services.assessment_practice import diagnostics
        issues = diagnostics(content, context, block)
        if issues:
            raise ValueError('; '.join(issues))
    refs = {f['id'] for f in context['fragments']}
    def required(*values):
        if any(not isinstance(v, str) or not v.strip() for v in values):
            raise ValueError('Заполните обязательные поля')
    def reference(value):
        if value not in refs:
            raise ValueError('Укажите существующий опорный фрагмент')
    def choice(item):
        required(item['prompt'], item['explanation'])
        reference(item['source_ref'])
        opts = item['options']
        if len(opts) != 4 or len(set(x.strip().casefold() for x in opts)) != 4 or not all(x.strip() for x in opts):
            raise ValueError('Нужны четыре разных варианта ответа')
        if not 0 <= item['correct_index'] < len(opts):
            raise ValueError('Правильный ответ должен присутствовать среди вариантов')
    if block == 'questions':
        if not 5 <= len(content['items']) <= 7:
            raise ValueError('Нужно 5–7 открытых вопросов')
        for q in content['items']:
            required(q['prompt'], q['block'], q['answer_guidance'])
            reference(q['source_ref'])
    elif block == 'test':
        points = context['points']
        if [(q['point_id'], q['type']) for q in content['h5p']] != [(p['point_id'], p['type']) for p in points]:
            raise ValueError('Точки H5P должны совпадать с картой и сохранять порядок')
        slide_ids = {s['id'] for s in context['slides']}
        for q in content['h5p']:
            required(q['prompt'], q['explanation'], q['placement'])
            reference(q['source_ref'])
            if q['slide_id'] and q['slide_id'] not in slide_ids:
                raise ValueError('Выберите существующий слайд')
            if q['type'] == 'single_choice':
                choice(q)
                if q['pairs']:
                    raise ValueError('Для выбора ответа пары должны быть пустыми')
            else:
                pairs = q['pairs']
                if (len(pairs) < 2 or any(not p['left'].strip() or not p['right'].strip() for p in pairs)
                        or len({p['left'] for p in pairs}) != len(pairs)
                        or len({p['right'] for p in pairs}) != len(pairs) or q['options']):
                    raise ValueError('Нужны однозначные пары сопоставления')
        if not 6 <= len(content['final']) <= 8:
            raise ValueError('Нужно 6–8 заданий итогового теста')
        for q in content['final']:
            choice(q)
    else:
        required(*(content[k] for k in ('title', 'goal', 'context', 'submission', 'tool_guidance',
                                         'example', 'control_question')))
        if not content['steps'] or not all(x.strip() for x in content['steps']):
            raise ValueError('Укажите шаги задания')
        if len(content['variants']) < 3 or len(content['teacher_keys']) != len(content['variants']):
            raise ValueError('Нужны три варианта данных и отдельные ключи к ним')
        sizes = set()
        for v in content['variants']:
            required(v['name'])
            if not v['cases'] and not v['materials']:
                raise ValueError('Добавьте исходные материалы каждого варианта')
            if v['cases'] and not v['rules']:
                raise ValueError('Добавьте правила для учебных заявок')
            sizes.add(len(v['cases']))
            if context.get('case_count') and v['cases'] and len(v['cases']) != context['case_count']:
                raise ValueError('Число заявок должно соответствовать карте')
            for c in v['cases'] + v['new_cases']:
                required(c['id'], c['request'], c['found_item'])
            if len({c['id'] for c in v['cases'] + v['new_cases']}) != len(v['cases'] + v['new_cases']):
                raise ValueError('Номера заявок должны быть уникальны')
            if block == 'advanced' and v['cases'] and len(v['new_cases']) < 3:
                raise ValueError('Добавьте три новых случая для проверки')
            if block == 'basic' and v['cases'] and not v['ai_responses']:
                raise ValueError('Добавьте резервные ответы ИИ')
            if any(a['case_id'] not in {c['id'] for c in v['cases']} for a in v['ai_responses']):
                raise ValueError('Ответ ИИ ссылается на неизвестную заявку')
            for answer in v['ai_responses']:
                required(answer['text'])
            if block == 'basic' and v['cases'] and {a['case_id'] for a in v['ai_responses']} != {c['id'] for c in v['cases']}:
                raise ValueError('Добавьте резервный ответ ИИ для каждой заявки')
            key = next((k for k in content['teacher_keys'] if k['variant'] == v['name']), None)
            if not key or {a['case_id'] for a in key['answers']} != {c['id'] for c in v['cases'] + v['new_cases']}:
                raise ValueError('Ключ должен покрывать заявки своего варианта')
            if v['materials'] and not v['cases']:
                required(key['solution'])
            for answer in key['answers']:
                required(answer['decision'], answer['reason'])
            for material in v['materials']:
                required(material['title'], material['content'])
                if material['format'] == 'csv':
                    try:
                        rows = list(csv.reader(StringIO(material['content']), strict=True))
                    except csv.Error:
                        raise ValueError('Некорректный CSV исходных материалов') from None
                    if len(rows) < 2 or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
                        raise ValueError('CSV должен содержать заголовок и строки одинаковой ширины')
        if len(sizes) != 1:
            raise ValueError('Варианты должны иметь одинаковый объём')
        filenames = {'task.docx', 'sources.docx', 'submission.docx', 'rubric.docx', 'student.zip'}
        for vi, variant in enumerate(content['variants']):
            filenames.update(material_name(vi, mi, m) for mi, m in enumerate(variant['materials']))
        instructions = '\n'.join([content['context'], content['submission'], content['tool_guidance'], *content['steps']])
        mentioned = set(re.findall(r'[\w-]+\.(?:csv|txt|docx|xlsx|pdf|json|py|html|md|png|jpg)', instructions, re.I))
        missing = {f for f in mentioned if f.lower() not in filenames}
        if missing:
            raise ValueError('Нет приложений: ' + ', '.join(sorted(missing)))
        if not content['rubric'] or any(r['max_points'] <= 0 or not r['indicator'].strip() for r in content['rubric']):
            raise ValueError('Укажите баллы и индикаторы критериев')
        if context.get('total_points') and sum(r['max_points'] for r in content['rubric']) != context['total_points']:
            raise ValueError('Сумма баллов должна соответствовать карте')
        if context.get('indicators') and any(r['indicator'] not in context['indicators'] for r in content['rubric']):
            raise ValueError('Критерии должны ссылаться на индикаторы карты')
        if set(context.get('indicators', [])) - {r['indicator'] for r in content['rubric']}:
            raise ValueError('Покройте критериями все индикаторы карты')
        for r in content['rubric']:
            required(r['criterion'], r['description'])
        if not content['submission_fields']:
            raise ValueError('Укажите поля шаблона сдачи')
    return content


def blank(block, context):
    data = defaults(SPECS[block])
    if block == 'questions':
        data['items'] = [defaults(QUESTION) for _ in range(5)]
    if block == 'test':
        for point in context['points']:
            q = defaults(H5P)
            q.update({k: point[k] for k in ('point_id', 'type', 'placement', 'slide_id', 'timecode')})
            q.update(purpose='H5P', lecture=context['lectures'][0]['number'], block=point['intent'])
            data['h5p'].append(q)
        data['final'] = [defaults(FINAL) | {'purpose': 'Итоговый тест'} for _ in range(6)]
    if block in ('basic', 'advanced'):
        data['variants'] = [defaults(VARIANT) for _ in range(3)]
        data['teacher_keys'] = [defaults(KEY) for _ in range(3)]
    return assign(data, SPECS[block])

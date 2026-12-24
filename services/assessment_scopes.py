"""Resolve practice ownership from the current course map."""
import re

# The teacher explicitly requests separate 2.1 and 2.2 kits. The current map
# still describes a shared route for topic 2.
PRACTICE_SCOPE_OVERRIDES = {'2': 'lecture'}


def section(lecture, title):
    return next((s['markdown'] for s in lecture['sections'] if s['title'] == title), '')


def explicit_lecture(text, number):
    return bool(re.search(r'(?:практик\w*|задани\w*|маршрут\w*)\s+(?:для\s+)?лекци\w*\s+' +
                          re.escape(number) + r'\b|отдельн\w*\s+(?:практик\w*|задани\w*)'
                          r'[\s\S]{0,70}лекци\w*', text, re.I))


def catalog(course):
    lectures = {l['id']: l for l in course['lectures']}
    by_lecture, scopes = {}, {}
    for topic in course['topics']:
        ids = topic['lectures']
        if not ids:
            continue
        texts = [section(lectures[i], 'Связь с практическим заданием') for i in ids]
        programs = [section(lectures[i], 'Практика по программе') for i in ids]
        mode = PRACTICE_SCOPE_OVERRIDES.get(topic['number'])
        if not mode:
            if len(ids) == 1:
                mode = 'lecture' if explicit_lecture(texts[0], lectures[ids[0]]['number']) else 'topic'
            elif any(not t.strip() for t in texts):
                mode = 'unknown'
            else:
                combined = '\n'.join(texts)
                continuation = bool(re.search(r'завершает[\s\S]{0,180}(?:начат\w*|лекци\w*\s+\d+\.\d+)', combined, re.I))
                shared = bool(re.search(r'(?:завершение\s+общей\s+практики|общая\s+практика\s+темы)\s+' +
                                        re.escape(topic['number']) + r'\b', combined, re.I))
                same_program = bool(programs[0].strip()) and all(p.strip() == programs[0].strip() for p in programs)
                individual = [explicit_lecture(t, lectures[i]['number']) for i, t in zip(ids, texts)]
                if all(individual):
                    mode = 'lecture'
                elif any(individual):
                    mode = 'unknown'
                elif continuation or (same_program and (shared or re.search(r'завершает\s+', combined, re.I))):
                    mode = 'topic'
                else:
                    mode = 'unknown'
        for lid in ids:
            lecture = lectures[lid]
            if mode == 'unknown':
                by_lecture[lid] = {'scope': None, 'kind': 'unknown', 'message':
                    f'В карте темы {topic["number"]} нужно указать в поле «Связь с практическим заданием», '
                    'является ли практика общей для темы или отдельной для каждой лекции.'}
                continue
            key = topic['number'] if mode == 'topic' else lid
            label = (f'Тема {topic["number"]} · {topic["title"]}' if mode == 'topic'
                     else f'Лекция {lecture["number"]} · {lecture["title"]}')
            by_lecture[lid] = {'scope': key, 'kind': mode, 'message': ''}
            scopes[key] = {'id': key, 'kind': mode, 'label': label, 'lectures': ids if mode == 'topic' else [lid]}
    return {'by_lecture': by_lecture, 'scopes': list(scopes.values())}


def resolve(course, scope):
    return next((s for s in catalog(course)['scopes'] if s['id'] == scope), None)

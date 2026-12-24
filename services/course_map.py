"""Validated, revision-aware editing of the single Markdown course map."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import stat
import sqlite3
import tempfile

from services.course_parser import parse_map, DURATION
from services.theory import FIELDS

RESERVED = re.compile(r'^<!-- paravibe-reserved: (.+) -->\r?\n?', re.M)
TOC = re.compile(r'^[-*] \[(.*?)\]\(#lecture-(\d+)-(\d+)\)[ \t]*(?:\r?\n|$)', re.M)


class CourseConflict(ValueError):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw):
    return raw.decode('utf-8-sig')


def newline(text):
    return '\r\n' if '\r\n' in text else '\n'


def normalize(text):
    return text.replace('\r\n', '\n').replace('\r', '\n')


def material_ids(path):
    root = path.parent.parent
    ids = set()
    for folder, pattern in ((root / 'presentations', r'lecture_(\d+_\d+)'),
                            (root / 'presentations' / '.trash', r'lecture_(\d+_\d+)_[0-9a-f]{32}'),
                            (root / '.studio-work' / 'theory' / 'lectures', r'(\d+_\d+)')):
        if folder.is_dir():
            for entry in folder.iterdir():
                match = re.fullmatch(pattern, entry.name)
                if match:
                    ids.add(match.group(1))
    return ids


def reserved_ids(parsed, path):
    marker = RESERVED.search(parsed['prefix'])
    old = json.loads(marker.group(1)) if marker else {}
    lectures = {l['id'] for t in parsed['topics'] for l in t['lectures']}
    lectures.update(old.get('lectures', []))
    lectures.update(material_ids(path))
    topics = {t['number'] for t in parsed['topics']} | set(old.get('topics', []))
    assessment = path.parent.parent / '.studio-work' / 'assessment' / 'assessment.sqlite3'
    if assessment.is_file():
        try:
            with sqlite3.connect(assessment.resolve().as_uri() + '?mode=ro', uri=True) as db:
                for (scope,) in db.execute('SELECT DISTINCT scope FROM drafts'):
                    (lectures if '_' in scope else topics).add(scope)
        except sqlite3.Error as exc:
            raise ValueError('Не удалось проверить идентификаторы сохранённых заданий') from exc
    return {'topics': topics, 'lectures': lectures}


def editable(parsed):
    return {'title': parsed['title'],
            'metadata': [{k: m[k] for k in ('title', 'value')} for m in parsed['metadata']],
            'notes': [{k: n[k] for k in ('title', 'markdown')} for n in parsed['notes']],
            'topics': [
        {'number': t['number'], 'title': t['title'], 'lectures': [
            {**{k: l[k] for k in ('id', 'title', 'minutes')}, 'sections': [
                {k: s[k] for k in ('index', 'title', 'markdown')} for s in l['sections']]}
            for l in t['lectures']]} for t in parsed['topics']]}


def snapshot(path):
    raw = path.read_bytes()
    parsed = parse_map(decode(raw))
    reserved = reserved_ids(parsed, path)
    return {'revision': digest(raw), 'map': editable(parsed),
            'reserved': {k: sorted(v) for k, v in reserved.items()}, 'required': list(FIELDS)}


def valid_name(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 500 or re.search(r'[\r\n\x00]', value):
        raise ValueError(f'Некорректное поле «{label}»')
    return value.strip()


def validate(data, parsed, reserved):
    if not isinstance(data, dict) or not isinstance(data.get('topics'), list) or not data['topics']:
        raise ValueError('Карта должна содержать хотя бы одну тему')
    valid_name(data.get('title'), 'Название курса')
    for key in ('metadata', 'notes'):
        values = data.get(key)
        if not isinstance(values, list) or len(values) != len(parsed[key]):
            raise ValueError('Некорректные сведения о карте')
        for value, original in zip(values, parsed[key]):
            if not isinstance(value, dict) or value.get('title') != original['title']:
                raise ValueError('Некорректный заголовок сведений о карте')
            content = value.get('value' if key == 'metadata' else 'markdown')
            if not isinstance(content, str) or '\x00' in content or len(content) > 2_000_000:
                raise ValueError('Некорректный текст сведений о карте')
            if key == 'metadata' and (len(content) > 5000 or re.search(r'[\r\n]', content)):
                raise ValueError('Сведения о карте должны занимать одну строку')
    existing_topics = {t['number'] for t in parsed['topics']}
    existing_lectures = {l['id']: l for t in parsed['topics'] for l in t['lectures']}
    topics, lectures = set(), set()
    for topic in data['topics']:
        if not isinstance(topic, dict):
            raise ValueError('Некорректные данные темы')
        number = topic.get('number', '')
        if not isinstance(number, str) or not re.fullmatch(r'[1-9]\d{0,8}', number) or number in topics:
            raise ValueError('Некорректный или повторяющийся номер темы')
        if number in reserved['topics'] and number not in existing_topics:
            raise ValueError('Номер темы уже использовался')
        topics.add(number)
        valid_name(topic.get('title'), 'Название темы')
        if not isinstance(topic.get('lectures'), list):
            raise ValueError('Некорректный список лекций')
        for lecture in topic['lectures']:
            if not isinstance(lecture, dict):
                raise ValueError('Некорректные данные лекции')
            ident = lecture.get('id', '')
            if not isinstance(ident, str) or not re.fullmatch(r'[1-9]\d{0,8}_[1-9]\d{0,8}', ident) or ident in lectures:
                raise ValueError('Некорректный или повторяющийся идентификатор лекции')
            if ident in reserved['lectures'] and ident not in existing_lectures:
                raise ValueError(f'Идентификатор {ident} уже использовался')
            lectures.add(ident)
            valid_name(lecture.get('title'), 'Название лекции')
            minutes = lecture.get('minutes')
            if type(minutes) is not int or not 1 <= minutes <= 1440:
                raise ValueError(f'Укажите продолжительность лекции {ident.replace("_", ".")}')
            sections = lecture.get('sections')
            if not isinstance(sections, list):
                raise ValueError('Некорректные разделы лекции')
            names, indices = set(), set()
            old_sections = existing_lectures.get(ident, {}).get('sections', [])
            for section in sections:
                if not isinstance(section, dict):
                    raise ValueError('Некорректные данные раздела')
                name = valid_name(section.get('title'), 'Заголовок раздела')
                index = section.get('index')
                if name in names or (index is not None and
                    (type(index) is not int or index < 0 or index >= len(old_sections) or index in indices)):
                    raise ValueError(f'Повторяющийся раздел «{name}»')
                if index is not None:
                    indices.add(index)
                names.add(name)
                body = section.get('markdown')
                if not isinstance(body, str) or '\x00' in body or len(body) > 2_000_000:
                    raise ValueError(f'Некорректный текст раздела «{name}»')
                if name in FIELDS and not body.strip():
                    raise ValueError(f'Заполните раздел «{name}»')
            missing = set(FIELDS) - names
            if missing:
                raise ValueError('Отсутствуют обязательные разделы: ' + ', '.join(sorted(missing)))
    return topics, lectures


def replace_header(header, pattern, group, value):
    match = pattern.search(header.rstrip('\r\n'))
    if not match:
        raise ValueError('Не удалось изменить заголовок карты')
    return header[:match.start(group)] + value + header[match.end(group):]


def separated(text, nl):
    if not text:
        return ''
    return text + ('' if text.endswith(nl + nl) else nl if text.endswith(nl) else nl + nl)


def update_prefix(prefix, data, reserved, nl):
    from services.course_parser import METADATA
    area = prefix.split('## Содержание', 1)[0]
    matches = [m for m in METADATA.finditer(area) if m[1] != 'Тем']
    for match, value in reversed(list(zip(matches, data['metadata']))):
        prefix = prefix[:match.start(2)] + value['value'] + prefix[match.end(2):]
    prefix = re.sub(r'^(# Карта курса «).*?(»)', lambda m: m[1] + data['title'].strip() + m[2], prefix, count=1, flags=re.M)
    lectures = [l for t in data['topics'] for l in t['lectures']]
    prefix = re.sub(r'(Тем: )\d+(; лекций: )\d+', lambda m: m[1] + str(len(data['topics'])) + m[2] + str(len(lectures)), prefix, count=1)
    links = list(TOC.finditer(prefix))
    if links:
        originals = {m[2] + '_' + m[3]: m for m in links}
        rows = []
        for l in lectures:
            ident, title = l['id'], l['title'].strip()
            number = ident.replace('_', '.')
            label = number + ' · ' + title.replace('[', '\\[').replace(']', '\\]')
            old = originals.get(ident)
            if old and old[1] == label:
                rows.append(old.group())
            else:
                rows.append(f'- [{label}](#lecture-{ident.replace("_", "-")}){nl}')
        # Preserve any unrelated links and prose between the course entries.
        chunks, cursor = [], 0
        for i, match in enumerate(links):
            chunks.append(prefix[cursor:match.start()])
            if i == 0:
                chunks.append(''.join(rows))
            cursor = match.end()
        prefix = ''.join(chunks) + prefix[cursor:]
    marker = '<!-- paravibe-reserved: ' + json.dumps(
        {k: sorted(v) for k, v in reserved.items()}, ensure_ascii=False, separators=(',', ':')) + ' -->' + nl
    found = RESERVED.search(prefix)
    if found:
        prefix = prefix[:found.start()] + marker + prefix[found.end():]
    else:
        pos = prefix.find(nl) + len(nl)
        prefix = prefix[:pos] + marker + prefix[pos:]
    return prefix


def render_map(parsed, data, reserved, nl):
    old_topics = {t['number']: t for t in parsed['topics']}
    old_lectures = {l['id']: l for t in parsed['topics'] for l in t['lectures']}
    out = update_prefix(parsed['prefix'], data, reserved, nl)
    for topic in data['topics']:
        old = old_topics.get(topic['number'])
        if old:
            header = replace_header(old['header'], re.compile(r'^## Тема (\d+)\.\s*(.+)$'), 2, topic['title'].strip())
            out += header + old['intro']
        else:
            out = separated(out, nl) + f'## Тема {topic["number"]}. {topic["title"].strip()}{nl}{nl}'
        for lecture in topic['lectures']:
            ident = lecture['id']
            previous = old_lectures.get(ident)
            if previous:
                anchor = previous['anchor']
                header = replace_header(previous['header'], re.compile(r'^### (\d+\.\d+)\s*[·—-]\s*(.+)$'), 2, lecture['title'].strip())
                prelude = previous['prelude']
                match = DURATION.search(prelude)
                if match:
                    prelude = prelude[:match.start(1)] + str(lecture['minutes']) + prelude[match.end(1):]
                else:
                    prelude = nl + f'Продолжительность — {lecture["minutes"]} мин.{nl}{nl}' + prelude
            else:
                anchor = f'<a id="lecture-{ident.replace("_", "-")}"></a>{nl}'
                header = f'### {ident.replace("_", ".")} · {lecture["title"].strip()}{nl}'
                prelude = nl + f'Продолжительность — {lecture["minutes"]} мин.{nl}{nl}'
            out = separated(out, nl) + anchor + header + prelude
            for section in lecture['sections']:
                index = section.get('index')
                prior = previous['sections'][index] if previous and index is not None else None
                title, body = section['title'].strip(), normalize(section['markdown']).strip()
                if prior:
                    head = replace_header(prior['header'], re.compile(r'^#### (.+)$'), 1, title)
                    raw = prior['raw']
                    if normalize(prior['markdown']) != body:
                        leading = raw[:len(raw) - len(raw.lstrip())]
                        trailing = raw[len(raw.rstrip()):]
                        raw = leading + body.replace('\n', nl) + trailing
                    out += head + raw
                else:
                    out = separated(out, nl) + f'#### {title}{nl}{nl}' + body.replace('\n', nl) + nl + nl
            # A moved final section may originally end without a blank line.
            out = separated(out, nl)
        if old:
            out += old['tail']
    kept = {t['number'] for t in data['topics']}
    for topic in parsed['topics']:
        if topic['number'] not in kept and topic['tail']:
            out = separated(out, nl) + topic['tail']
    if parsed['suffix']:
        suffix = parsed['suffix']
        if parsed['notes']:
            suffix = ''
            for old, note in zip(parsed['notes'], data['notes']):
                suffix += old['header'] + replace_body(old['raw'], old['markdown'], note['markdown'], nl)
        out = separated(out, nl) + suffix
    return out


def replace_body(raw, old, new, nl):
    body = normalize(new).strip()
    if normalize(old) == body:
        return raw
    leading = raw[:len(raw) - len(raw.lstrip())]
    trailing = raw[len(raw.rstrip()):]
    return leading + body.replace('\n', nl) + trailing


def comparable(data):
    return {'title': data['title'].strip(),
            'metadata': [{'title': m['title'], 'value': m['value']} for m in data['metadata']],
            'notes': [{'title': n['title'], 'markdown': normalize(n['markdown']).strip()} for n in data['notes']],
            'topics': [
        {'number': t['number'], 'title': t['title'].strip(), 'lectures': [
            {'id': l['id'], 'title': l['title'].strip(), 'minutes': l['minutes'], 'sections': [
                {'title': s['title'].strip(), 'markdown': normalize(s['markdown']).strip()} for s in l['sections']]}
            for l in t['lectures']]} for t in data['topics']]}


def archive_copy(path, raw):
    folder = path.parent / 'archive' / 'course-map'
    folder.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime('course-map-%Y%m%dT%H%M%S%fZ.md')
    target = folder / name
    with target.open('xb') as f:
        try:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        except OSError:
            f.close()
            target.unlink(missing_ok=True)
            raise
    return target


def save(path, revision, data):
    raw = path.read_bytes()
    if digest(raw) != revision:
        raise CourseConflict('Карта изменилась на диске. Ваши правки остались в форме. Скопируйте их перед повторным открытием редактора.')
    source = decode(raw)
    parsed = parse_map(source)
    reserved = reserved_ids(parsed, path)
    topics, lectures = validate(data, parsed, reserved)
    if comparable(editable(parsed)) == comparable(data):
        return {'changed': False, 'revision': revision}
    reserved['topics'].update(topics)
    reserved['lectures'].update(lectures)
    updated = render_map(parsed, data, reserved, newline(source))
    if comparable(editable(parse_map(updated))) != comparable(data):
        raise ValueError('Проверка карты не пройдена. Проверьте заголовки и разметку разделов.')
    result = (b'\xef\xbb\xbf' if raw.startswith(b'\xef\xbb\xbf') else b'') + updated.encode('utf-8')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.course-map-', delete=False) as f:
            temporary = Path(f.name)
            f.write(result)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        if digest(path.read_bytes()) != revision:
            raise CourseConflict('Карта изменилась на диске. Ваши правки остались в форме.')
        archive_copy(path, raw)
        if digest(path.read_bytes()) != revision:
            raise CourseConflict('Карта изменилась на диске. Ваши правки остались в форме.')
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {'changed': True, 'revision': digest(result)}

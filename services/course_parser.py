"""Read the course map and retain its original Markdown fragments for editing."""
from pathlib import Path
import re

TOPIC = re.compile(r'^## Тема (\d+)\.\s*(.+)$', re.M)
LECTURE = re.compile(r'^### (\d+\.\d+)\s*[·—-]\s*(.+)$', re.M)
FIELD = re.compile(r'^#### (.+)$', re.M)
HEADING = re.compile(r'^#{1,4} .+$', re.M)
ANCHOR = re.compile(r'^<a id="lecture-(\d+)-(\d+)"></a>[ \t]*\r?\n(?:[ \t]*\r?\n)*\Z', re.M)
DURATION = re.compile(r'Продолжительность[^\n]*?(\d+)\s*мин', re.I)
METADATA = re.compile(r'^- ([^:\r\n]+):[ \t]*([^\r\n]*)', re.M)


def headings(text):
    """Find headings outside fenced code blocks."""
    offset, fence = 0, None
    result = []
    for line in text.splitlines(keepends=True):
        clean = line.rstrip('\r\n')
        marker = re.match(r'^ {0,3}(\x60{3,}|~{3,})', clean)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None and HEADING.fullmatch(clean):
            result.append((offset, offset + len(line), clean))
        offset += len(line)
    return result


def parse_map(text):
    """Return editable nodes with their exact source fragments."""
    hs = headings(text)
    topics = [(a, b, TOPIC.fullmatch(line)) for a, b, line in hs if TOPIC.fullmatch(line)]
    title_match = re.search(r'^# Карта курса «(.+?)»', text, re.M)
    if not title_match or not topics:
        raise ValueError('Не найдены название или темы карты курса')
    prefix = text[:topics[0][0]]
    result = {'title': title_match.group(1), 'prefix': prefix, 'topics': [], 'suffix': ''}
    seen_topics, seen_lectures = set(), set()
    for i, (start, end, match) in enumerate(topics):
        number, title = match.group(1), match.group(2).strip()
        if number in seen_topics:
            raise ValueError(f'Повторяется тема {number}')
        seen_topics.add(number)
        stop = topics[i + 1][0] if i + 1 < len(topics) else len(text)
        # A non-topic level-two heading belongs to the surrounding document.
        boundary = next((a for a, _, line in hs if end <= a < stop and line.startswith('## ') and not TOPIC.fullmatch(line)), stop)
        tail = text[boundary:stop]
        if i == len(topics) - 1:
            result['suffix'] = tail
            tail = ''
        topic = {'number': number, 'title': title, 'header': text[start:end], 'intro': '', 'lectures': [], 'tail': tail}
        lecture_heads = [(a, b, LECTURE.fullmatch(line)) for a, b, line in hs if end <= a < boundary and LECTURE.fullmatch(line)]
        starts = []
        for a, _, lm in lecture_heads:
            anchor = ANCHOR.search(text[end:a])
            if anchor and (anchor.group(1) + '.' + anchor.group(2)) != lm.group(1):
                raise ValueError(f'Якорь лекции {lm.group(1)} не совпадает с номером')
            starts.append(end + anchor.start() if anchor else a)
        topic['intro'] = text[end:starts[0] if starts else boundary]
        for j, (a, b, lm) in enumerate(lecture_heads):
            n = lm.group(1)
            if n in seen_lectures:
                raise ValueError(f'Повторяется лекция {n}')
            seen_lectures.add(n)
            finish = starts[j + 1] if j + 1 < len(starts) else boundary
            fields = [(x, y, FIELD.fullmatch(line)) for x, y, line in hs if b <= x < finish and FIELD.fullmatch(line)]
            prelude = text[b:fields[0][0] if fields else finish]
            duration = DURATION.search(prelude)
            sections = []
            for k, (x, y, fm) in enumerate(fields):
                last = fields[k + 1][0] if k + 1 < len(fields) else finish
                raw = text[y:last]
                sections.append({'index': k, 'title': fm.group(1).strip(), 'header': text[x:y],
                                 'raw': raw, 'markdown': raw.strip()})
            topic['lectures'].append({'number': n, 'id': n.replace('.', '_'), 'title': lm.group(2).strip(),
                                      'minutes': int(duration.group(1)) if duration else None,
                                      'anchor': text[starts[j]:a], 'header': text[a:b], 'prelude': prelude,
                                      'sections': sections})
        result['topics'].append(topic)
    metadata_area = result['prefix'].split('## Содержание', 1)[0]
    result['metadata'] = [
        {'title': m[1], 'value': m[2], 'start': m.start(2), 'end': m.end(2)}
        for m in METADATA.finditer(metadata_area) if m[1] != 'Тем'
    ]
    suffix = result['suffix']
    note_heads = [(a, b, line[3:]) for a, b, line in headings(suffix) if line.startswith('## ')]
    result['notes'] = []
    for i, (a, b, title) in enumerate(note_heads):
        end = note_heads[i + 1][0] if i + 1 < len(note_heads) else len(suffix)
        raw = suffix[b:end]
        result['notes'].append({'title': title, 'header': suffix[a:b], 'raw': raw, 'markdown': raw.strip()})
    return result


def public_course(parsed):
    result = {'title': parsed['title'], 'topics': [], 'lectures': []}
    for topic in parsed['topics']:
        group = {'number': topic['number'], 'title': topic['title'], 'lectures': []}
        for lecture in topic['lectures']:
            item = {key: lecture[key] for key in ('number', 'id', 'title', 'minutes')}
            item['sections'] = [{key: s[key] for key in ('title', 'markdown')} for s in lecture['sections']]
            item['markdown'] = (lecture['prelude'] + ''.join(s['header'] + s['raw'] for s in lecture['sections'])).strip()
            group['lectures'].append(item['id'])
            result['lectures'].append(item)
        result['topics'].append(group)
    return result


def read_course(path: Path) -> dict:
    return public_course(parse_map(path.read_text(encoding='utf-8-sig')))

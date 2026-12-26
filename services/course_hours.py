"""Course workload by stable lecture IDs and practice scopes."""
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from html import escape
import json
import re
import zipfile

from services.assessment_scopes import catalog
from services.assessment_export import docx
from services.presentation_storage import Storage

FIELDS = ('lecture', 'lab', 'practice', 'self')
LABELS = {'lecture': 'Лекции', 'lab': 'Лабораторные занятия', 'practice': 'Практические занятия',
          'combined': 'Лаб. + практ.', 'self': 'Самостоятельная работа', 'total': 'Итого по дисциплине'}


def number(n):
    return format(n.normalize(), 'f').replace('.', ',')


def clean(field, value):
    if not isinstance(value, str) or re.search(r'[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff]', value):
        raise ValueError('Недопустимый символ в поле')
    if field in ('work', 'semester'):
        if len(value) > (20000 if field == 'work' else 40):
            raise ValueError('Слишком длинное описание или семестр')
        return value
    value = value.strip().replace(',', '.')
    if not value:
        return ''
    if not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,10})?', value):
        raise ValueError(LABELS[field] + ' — введите неотрицательное число с запятой или точкой')
    return number(Decimal(value))


def report(course, path, update=None):
    raw = path.read_bytes() if path.exists() else b'{}'
    stored = json.loads(raw)
    bindings = catalog(course)['by_lecture']
    revision = sha256(raw + json.dumps([course['topics'], bindings], sort_keys=True).encode()).hexdigest()
    editing = update is not None
    if editing and (not isinstance(update, dict) or update.get('revision') != revision or
                    not isinstance(update.get('rows'), dict)):
        raise ValueError('Часы или структура курса изменились. Скопируйте правки перед обновлением страницы.')
    rows, owners = {}, {}
    for topic in course['topics']:
        for lid in topic['lectures']:
            scope = bindings[lid]['scope'] or lid
            owner = owners.setdefault(scope, lid)
            fields = ('lecture', 'lab', 'semester', 'self', 'work') + (('practice',) if lid == owner else ())
            if editing:
                values = update['rows'].get(lid)
                if not isinstance(values, dict) or set(values) != set(fields):
                    raise ValueError('Проверьте поля строки ' + lid.replace('_', '.'))
            row = {}
            for field in fields:
                key = 'practice/' + scope if field == 'practice' else 'lecture/' + lid + '/' + field
                if editing:
                    try:
                        stored[key] = clean(field, values[field])
                    except ValueError as exc:
                        raise ValueError(lid.replace('_', '.') + ' · ' + str(exc)) from exc
                row[field] = clean(field, stored.get(key, ''))
            rows[lid] = row
    if editing:
        data = json.dumps(stored, ensure_ascii=False, indent=2, sort_keys=True).encode()
        Storage.atomic_write(path, data)
        return report(course, path)
    labs = any(r['lab'] for r in rows.values())
    covered = {bindings[i]['scope'] or i for i, row in rows.items()
               if row['lab'] or row.get('practice')}

    def sums(ids):
        result = {}
        missing = any((bindings[i]['scope'] or i) not in covered for i in ids)
        for field in FIELDS:
            values = [rows[i][field] for i in ids if field in rows[i]]
            if field == 'lab' and not labs:
                continue
            entered = [Decimal(x.replace(',', '.')) for x in values if x]
            result[field] = {'value': number(sum(entered, Decimal(0))) if entered else '',
                             'partial': missing if field in ('practice', 'lab') else len(entered) < len(values)}
        total = sum((Decimal(x['value'].replace(',', '.')) for x in result.values() if x['value']), Decimal(0))
        result['total'] = {'value': number(total) if any(x['value'] for x in result.values()) else '',
                           'partial': any(x['partial'] for x in result.values())}
        if labs:
            parts = [result[k]['value'] for k in ('lab', 'practice') if result[k]['value']]
            combined = sum((Decimal(v.replace(',', '.')) for v in parts), Decimal(0))
            result['combined'] = {'value': number(combined) if parts else '', 'partial': missing}
        return result

    return {'rows': rows, 'revision': revision, 'labels': LABELS, 'totals': sums(rows),
            'sections': {t['number']: sums(t['lectures']) for t in course['topics']}}


def document(course, hours):
    widths = [3750, 1100, 1000, 1050, 1100, 1750, 4900]
    def paragraph(text, bold=False, center=False):
        runs = '<w:br/>'.join('<w:t xml:space="preserve">' + escape(line) + '</w:t>' for line in text.split('\n'))
        align = 'center' if center else 'left'
        return (f'<w:p><w:pPr><w:jc w:val="{align}"/></w:pPr><w:r><w:rPr>' +
                ('<w:b/>' if bold else '') + '<w:sz w:val="20"/></w:rPr>' + runs + '</w:r></w:p>')

    table = []
    def add(values, style=''):
        header = style.startswith('head')
        cells, col = [], 0
        for text in values:
            span = 3 if style == 'head1' and col == 2 else 7 if style == 'section' else 1
            props = f'<w:tcW w:w="{sum(widths[col:col+span])}" w:type="dxa"/>'
            if span > 1:
                props += f'<w:gridSpan w:val="{span}"/>'
            if header and col not in (2, 3, 4):
                props += '<w:vMerge w:val="' + ('restart' if style == 'head1' else 'continue') + '"/>'
            if style:
                props += '<w:shd w:fill="' + ('D9E5F5' if header else 'EDF2F9') + '"/>'
            cells.append('<w:tc><w:tcPr>' + props + '<w:vAlign w:val="center"/></w:tcPr>' +
                         paragraph(text, bool(style), header or col not in (0, 6)) + '</w:tc>')
            col += span
        table.append('<w:tr>' + ('<w:trPr><w:tblHeader/></w:trPr>' if header else '') + ''.join(cells) + '</w:tr>')

    def subtotal(title, totals):
        suffix = ' (данные неполные)' if totals['total']['partial'] else ''
        add([title, '', *[totals.get(f, {}).get('value', '') for f in FIELDS],
             'Всего, акад. ч. — ' + (totals['total']['value'] or 'не указано') + suffix], 'sum')

    add(['Раздел / тема дисциплины', 'Семестр', 'Аудиторная контактная работа (в акад. часах)',
         'Самостоятельная работа студента', 'Вид самостоятельной работы'], 'head1')
    add(['', '', 'Лек.', 'Лаб. зан.', 'Практ. зан.', '', ''], 'head2')
    lectures = {l['id']: l for l in course['lectures']}
    for t in course['topics']:
        add([t['number'] + '. ' + t['title']], 'section')
        for lid in t['lectures']:
            l, r = lectures[lid], hours['rows'][lid]
            add([l['number'] + ' ' + l['title'], r['semester'], *[r.get(f, '') for f in FIELDS], r['work']])
        subtotal('Итого по разделу', hours['sections'][t['number']])
    subtotal('Итого по дисциплине', hours['totals'])
    borders = ''.join(f'<w:{side} w:val="single" w:sz="4" w:color="8293AB"/>'
                      for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'))
    grid = ''.join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' +
           paragraph(course['title'], True, True) + '<w:tbl><w:tblPr><w:tblW w:w="14650" w:type="dxa"/>'
           '<w:tblBorders>' + borders + '</w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>' +
           grid + '</w:tblGrid>' + ''.join(table) + '</w:tbl>' +
           paragraph('Общая практика темы учтена в строке первой лекции. Пустая ячейка означает отсутствие значения.') +
           '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>'
           '<w:pgMar w:top="850" w:bottom="850" w:left="1000" w:right="1000" w:header="400" w:footer="400" w:gutter="0"/>'
           '</w:sectPr></w:body></w:document>')
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(docx([]))) as base, zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in base.namelist():
            z.writestr(name, xml.encode() if name == 'word/document.xml' else base.read(name))
    return out.getvalue()

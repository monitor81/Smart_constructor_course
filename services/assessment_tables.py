"""Student tables generated from the current structured practice revision."""
import csv
from io import BytesIO, StringIO
from xml.sax.saxutils import escape, quoteattr
import zipfile


def rows(variant):
    return [['ID заявки', 'Обращение', 'Найденный предмет']] + [
        [v['id'], v['request'], v['found_item']] for v in variant['cases'] + variant['new_cases']]


def csv_bytes(variant):
    out = StringIO(newline='')
    csv.writer(out).writerows(rows(variant))
    return out.getvalue().encode('utf-8-sig')


def xlsx_bytes(variant):
    data = rows(variant)
    template = [['ID заявки', 'Самостоятельное решение', 'Ответ ИИ', 'Итоговое решение', 'Обоснование']]
    template += [[v['id'], '', '', '', ''] for v in variant['cases'] + variant['new_cases']]
    sheets = [('Заявки', data), ('Шаблон сдачи', template)]
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    pkg = 'http://schemas.openxmlformats.org/package/2006/relationships'
    def worksheet(table):
        body = ''
        for i, row in enumerate(table, 1):
            cells = ''.join(f'<c r="{chr(65+j)}{i}" t="inlineStr"><is><t xml:space="preserve">'
                            + escape(str(value)) + '</t></is></c>' for j, value in enumerate(row))
            body += f'<row r="{i}">{cells}</row>'
        return f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{ns}"><sheetData>{body}</sheetData></worksheet>'
    overrides = ''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                        for i in range(1, len(sheets)+1))
    types = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
             + overrides + '</Types>')
    workbook = f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>' + ''.join(
        f'<sheet name={quoteattr(name)} sheetId="{i}" r:id="rId{i}"/>' for i, (name, _) in enumerate(sheets, 1)) + '</sheets></workbook>'
    links = f'<Relationships xmlns="{pkg}">' + ''.join(
        f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets)+1)) + '</Relationships>'
    root = f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    out = BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, value in [('[Content_Types].xml', types), ('_rels/.rels', root),
                            ('xl/workbook.xml', workbook), ('xl/_rels/workbook.xml.rels', links)]:
            z.writestr(name, value.encode('utf-8'))
        for i, (_, table) in enumerate(sheets, 1):
            z.writestr(f'xl/worksheets/sheet{i}.xml', worksheet(table).encode('utf-8'))
    return out.getvalue()

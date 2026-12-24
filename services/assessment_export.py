"""Build separate student and teacher exports from a saved assessment revision."""
from html import escape
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from uuid import uuid4
import zipfile

from services.assessment_content import material_name
from services import assessment_tables as tables

NAMES = {'questions': 'Вопросы по лекции', 'test': 'Тест',
         'basic': 'Базовое задание', 'advanced': 'Продвинутое задание'}


def docx(paragraphs):
    """Create an editable, minimal Word document without external dependencies."""
    body = ''.join('<w:p><w:r><w:t xml:space="preserve">' + escape(str(p)) +
                   '</w:t></w:r></w:p>' for p in paragraphs)
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>' + body + '<w:sectPr/></w:body></w:document>')
    types = ('<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>')
    out = BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, value in (('[Content_Types].xml', types), ('_rels/.rels', rels), ('word/document.xml', document)):
            z.writestr(name, value.encode('utf-8'))
    return out.getvalue()


def archive(files):
    out = BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8')


def choices(q):
    return [q['prompt']] + [f'{i+1}. {v}' for i, v in enumerate(q['options'])]


def attachment_names(content, block):
    if block not in ('basic', 'advanced'):
        return []
    return [material_name(i, j, m) for i, v in enumerate(content['variants'])
            for j, m in enumerate(v['materials'])]


def variant_exports(content, block, metadata, student_docs):
    """Create separate student packages and tables for each saved variant."""
    result = {}
    scope = str(metadata['scope']).replace('_', '-')
    for i, variant in enumerate(content['variants'], 1):
        prefix = f'topic-{scope}-{block}-variant-{i}'
        files = dict(student_docs)
        for name in ('task', 'submission', 'rubric'):
            result[prefix + '-' + name + '.docx'] = files[name + '.docx']
        sources = [content['title'], variant['name'], 'Все персональные данные вымышлены.',
                   'Правила', *variant['rules']]
        for case in variant['cases'] + variant['new_cases']:
            sources.append(f'{case["id"]} · {case["request"]} · {case["found_item"]}')
        if variant['ai_responses']:
            sources += ['Резервные ответы ИИ для сравнения'] + [
                f'{a["case_id"]} · {a["text"]}' for a in variant['ai_responses']]
        files['sources.docx'] = docx(sources)
        result[prefix + '-sources.docx'] = files['sources.docx']
        for j, material in enumerate(variant['materials']):
            files[material_name(i-1, j, material)] = material['content'].encode(
                'utf-8-sig' if material['format'] == 'csv' else 'utf-8')
        if variant['cases'] or variant['new_cases']:
            csv_data, xlsx_data = tables.csv_bytes(variant), tables.xlsx_bytes(variant)
            result[prefix + '.csv'], result[prefix + '.xlsx'] = csv_data, xlsx_data
            files['cases.csv'], files['cases.xlsx'] = csv_data, xlsx_data
        result[prefix + '.zip'] = archive(files)
    return result


def variant_names(content, block, metadata):
    if block not in ('basic', 'advanced'):
        return []
    scope = str(metadata['scope']).replace('_', '-')
    result = []
    for i, v in enumerate(content['variants'], 1):
        prefix = f'topic-{scope}-{block}-variant-{i}'
        result += [prefix + '-' + name + '.docx' for name in ('task', 'sources', 'submission', 'rubric')]
        result.append(prefix + '.zip')
        if v['cases'] or v['new_cases']:
            result += [prefix + '.csv', prefix + '.xlsx']
    return result


def teacher_archive(metadata):
    files, manifest = {}, ['Материалы преподавателя. Содержимое исходных файлов сохранено.']
    attachments = list(metadata.get('teacher_attachments', []))
    for section in metadata.get('teacher_materials', []):
        attachments += [{'variant': section['variant']['name'], 'material': m} for m in section['variant']['materials']]
    for i, item in enumerate(attachments, 1):
        material = item['material']
        name = f'legacy-{i}.{material["format"]}'
        files[name] = material['content'].encode('utf-8-sig' if material['format'] == 'csv' else 'utf-8')
        manifest.append(f'{name} · {item["variant"]} · {material["title"]}')
    files['readme.txt'] = '\n'.join(manifest).encode('utf-8-sig')
    return archive(files)


def build(block, content, metadata):
    title = NAMES[block] + ' · ' + metadata['scope']
    if block == 'questions':
        items = content['items']
        student = [title] + [f'{i+1}. {q["prompt"]} · {q["block"]}' for i, q in enumerate(items)]
        teacher = [title] + [f'{i+1}. {q["answer_guidance"]} · {q["source_ref"]}' for i, q in enumerate(items)]
        return {'questions.docx': docx(student), 'teacher.docx': docx(teacher), 'material.json': json_bytes(content)}
    if block == 'test':
        student, teacher = [title], [title]
        for i, q in enumerate(content['final'], 1):
            student += [f'{i}.'] + choices(q)
            teacher.append(f'{i}. {q["correct_index"]+1} · {q["explanation"]} · {q["source_ref"]}')
        return {'final.docx': docx(student), 'teacher.docx': docx(teacher),
                'h5p.json': json_bytes({'h5p': content['h5p']}), 'material.json': json_bytes(content)}
    task = [content['title'], 'Цель', content['goal'], 'Ситуация', content['context'],
            'Объём по карте, академические часы',
            f'Практика: {metadata["context"]["hours"].get("practice") or "не указано"}',
            f'Самостоятельная работа: {metadata["context"]["hours"].get("independent") or "не указано"}',
            'Последовательность действий'] + [f'{i}. {s}' for i, s in enumerate(content['steps'], 1)]
    task += ['Работа с ИИ', content['tool_guidance'], 'Сдача', content['submission'],
             'Контрольный вопрос', content['control_question']]
    topic_hours = metadata['context'].get('topic_hours')
    if topic_hours:
        task += [f'Общий объём темы: практика {topic_hours.get("practice") or "не указано"} ак. ч., '
                 f'самостоятельная работа {topic_hours.get("independent") or "не указано"} ак. ч.',
                 'Распределение между лекциями согласует преподаватель.']
    sources = [content['title'], 'Все персональные данные вымышлены.']
    attachments = {}
    for vi, v in enumerate(content['variants']):
        sources += ['Вариант ' + v['name'], 'Правила'] + v['rules']
        sources += [f'{c["id"]} · {c["request"]} · Найденный предмет: {c["found_item"]}' for c in v['cases']]
        if v['new_cases']:
            sources += ['Новые случаи'] + [f'{c["id"]} · {c["request"]} · {c["found_item"]}' for c in v['new_cases']]
        if v['ai_responses']:
            sources += ['Резервные учебные ответы ИИ'] + [f'{a["case_id"]} · {a["text"]}' for a in v['ai_responses']]
        for mi, material in enumerate(v['materials']):
            name = material_name(vi, mi, material)
            sources.append(material['title'] + ' · ' + name)
            attachments[name] = material['content'].encode('utf-8-sig' if material['format'] == 'csv' else 'utf-8')
    submission = [content['title'], 'ФИО / группа / вариант'] + [x + ' __________________' for x in content['submission_fields']]
    submission += ['Индивидуальный вопрос', content['control_question']]
    rubric = [content['title'], 'Критерии оценки'] + [
        f'{r["criterion"]} · до {r["max_points"]} баллов · {r["indicator"]} · {r["description"]}' for r in content['rubric']]
    teacher = [content['title'], 'Пример на другом наборе', content['example'], 'Ключи преподавателя']
    for key in content['teacher_keys']:
        teacher += ['Вариант ' + key['variant']] + [
            f'{a["case_id"]} · {a["decision"]} · {a["reason"]}' for a in key['answers']]
        if key['solution']:
            teacher.append(key['solution'])
    for section in metadata.get('teacher_materials', []):
        v = section['variant']
        teacher += ['Преподавательские материалы · ' + v['name'], *v['rules']]
        teacher += [f'{x["id"]} · {x["request"]} · {x["found_item"]}' for x in v['cases'] + v['new_cases']]
        teacher += [f'{x["case_id"]} · {x["text"]}' for x in v['ai_responses']]
        teacher += [f'{m["title"]} · {m["content"]}' for m in v['materials']]
        for key in section['keys']:
            teacher += [f'{a["case_id"]} · {a["decision"]} · {a["reason"]}' for a in key['answers']]
            teacher.append(key['solution'])
    teacher += ['На согласование'] + content['assumptions']
    student = {'task.docx': docx(task), 'sources.docx': docx(sources),
               'submission.docx': docx(submission), 'rubric.docx': docx(rubric)}
    student.update(attachments)
    common = {k: student[k] for k in ('task.docx', 'submission.docx', 'rubric.docx')}
    variants = variant_exports(content, block, metadata, common)
    teacher_files = {}
    if metadata.get('teacher_attachments') or metadata.get('teacher_materials'):
        teacher_files['teacher-materials.zip'] = teacher_archive(metadata)
    return {**student, **variants, **teacher_files, 'student.zip': archive(student), 'teacher.docx': docx(teacher),
            'material.json': json_bytes(content)}


def materialize(root, draft_id, revision, block, content, metadata):
    """Publish a complete immutable revision without replacing files in use on Windows."""
    parent = Path(root) / 'files' / draft_id
    parent.mkdir(parents=True, exist_ok=True)
    fingerprint = sha256(json.dumps([block, content, metadata], ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()
    folder = parent / str(revision)
    for existing in [folder, *parent.glob(f'{revision}-*')]:
        marker = existing / '.revision-sha256'
        try:
            if marker.read_text(encoding='ascii') == fingerprint:
                return list(build(block, content, metadata))
        except (FileNotFoundError, PermissionError, NotADirectoryError):
            pass
    files = build(block, content, metadata)
    # Older revisions may already exist without a marker, or contain a partial export.
    # Leave them intact, including files held open by another process.
    if folder.exists():
        folder = parent / (str(revision) + '-' + uuid4().hex)
    stage = Path(tempfile.mkdtemp(prefix='.revision-', dir=parent))
    try:
        for name, data in files.items():
            (stage / name).write_bytes(data)
        (stage / '.revision-sha256').write_text(fingerprint, encoding='ascii')
        for attempt in range(4):
            try:
                os.rename(stage, folder)
                break
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1 * (attempt + 1))
    except OSError as exc:
        raise ValueError('Не удалось записать файлы редакции. Проверьте доступ к папке проекта '
                         'и закройте программы, удерживающие файлы. Черновик сохранён без изменений.') from exc
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
    return list(files)

"""HTTP routes for model settings and theory documents."""
import json
import base64
import re
import uuid

from services import images, theory_pdf
from services.presentation_storage import Storage
from services.theory import DEFAULT_PROMPT
from services.theory_format import ASSET_MIME


def get(handler, path, theory, lecture_lookup):
    if path == '/api/models':
        handler.json({'models': theory.models()})
        return True
    if path == '/api/theory/config':
        handler.json({'defaultPrompt': DEFAULT_PROMPT, 'models': theory.models()})
        return True
    media = re.fullmatch(r'/theory-media/(\d+_\d+)/(assets/[a-f0-9]{32}\.(?:png|jpg|webp|gif|svg))', path)
    if media:
        lecture, ref = media.groups()
        if not lecture_lookup(lecture):
            raise FileNotFoundError()
        file = theory.folder(lecture) / ref
        if not file.is_file():
            raise FileNotFoundError()
        handler.send(200, file.read_bytes(), ASSET_MIME[file.suffix[1:]],
                     {'Content-Security-Policy': "default-src 'none'; sandbox"})
        return True
    match = re.fullmatch(r'/api/theory/(\d+_\d+)(?:/(pdf|draft|raw)/?([a-f0-9]{32})?)?', path)
    if not match:
        return False
    lecture_id, action, draft_id = match.groups()
    lecture = lecture_lookup(lecture_id)
    if not lecture:
        raise ValueError('Лекция не найдена')
    if action == 'pdf' and not draft_id:
        document = theory.document(lecture_id)
        if not document:
            raise ValueError('Сначала сохраните материал')
        warnings = []
        data = theory_pdf.export_pdf(lecture, document, theory.folder(lecture_id), warnings=warnings)
        headers = {'Content-Disposition': 'attachment; filename="lecture-' + lecture_id + '.pdf"'}
        if warnings:
            encoded = json.dumps(warnings, ensure_ascii=False).encode('utf-8')
            headers['X-Theory-Formula-Warnings'] = base64.urlsafe_b64encode(encoded).decode('ascii')
        handler.send(200, data, 'application/pdf', headers)
    elif action == 'draft' and draft_id:
        draft = theory.draft(draft_id)
        if draft['lecture'] != lecture_id or draft['state'] != 'ready':
            raise ValueError('Черновик недоступен')
        handler.json({'draft': {k: draft[k] for k in ('id', 'html', 'metadata', 'base_revision')}})
    elif action == 'raw' and draft_id:
        draft = theory.draft(draft_id)
        if draft['lecture'] != lecture_id or draft['state'] not in ('error', 'incomplete') or not draft['raw']:
            raise ValueError('Текст для восстановления недоступен')
        handler.json({'raw': draft['raw']})
    elif not action:
        with theory.lock:
            result = {'lecture': {k: lecture[k] for k in ('id', 'number', 'title')},
                      'document': theory.document(lecture_id), 'drafts': theory.drafts(lecture_id)}
        handler.json(result)
    else:
        raise ValueError('Неизвестная операция')
    return True


def post(handler, path, raw, theory, lecture_lookup):
    if not (path.startswith('/api/models/') or path.startswith('/api/theory/')):
        return False
    if path == '/api/models/save':
        data = json.loads(raw.decode('utf-8'))
        if not isinstance(data, dict):
            raise ValueError('Некорректные данные подключения')
        key = theory.save_model(data, data.get('id') or None)
        handler.json({'id': key, 'models': theory.models()})
        return True
    if path == '/api/models/delete':
        data = json.loads(raw.decode('utf-8'))
        theory.delete_model(data.get('id', ''))
        handler.json({'ok': True})
        return True
    if path == '/api/models/recheck':
        data = json.loads(raw.decode('utf-8'))
        if not isinstance(data, dict):
            raise ValueError('Некорректные данные подключения')
        theory.recheck_model(data.get('id', ''))
        handler.json({'models': theory.models()})
        return True
    match = re.fullmatch(r'/api/theory/(\d+_\d+)/(generate|save|image|apply|recover|cancel)', path)
    if not match:
        raise ValueError('Неизвестная операция')
    lecture_id, action = match.groups()
    lecture = lecture_lookup(lecture_id)
    if not lecture:
        raise ValueError('Лекция не найдена')
    if action == 'image':
        ext, safe = images.validate(raw)
        ref = 'assets/' + uuid.uuid4().hex + '.' + ext
        Storage.atomic_write(theory.folder(lecture_id) / ref, safe)
        handler.json({'path': ref})
        return True
    data = json.loads(raw.decode('utf-8') or '{}')
    if not isinstance(data, dict):
        raise ValueError('Некорректные данные операции')
    if action == 'generate':
        key = theory.start(lecture, data.get('connection', ''), data.get('prompt', ''))
        handler.json({'id': key}, 202)
    elif action == 'save':
        # The handler accepts only the local Studio hosts.
        origin = 'http://' + handler.headers.get('Host', '')
        revision = theory.save_document(lecture_id, data.get('html'), data.get('revision'), origin=origin)
        handler.json({'document': theory.document(lecture_id), 'revision': revision})
    else:
        key = data.get('id', '')
        draft = theory.draft(key)
        if draft['lecture'] != lecture_id:
            raise ValueError('Черновик относится к другой лекции')
        if action == 'apply':
            handler.json({'document': theory.apply(key)})
        elif action == 'recover':
            if draft['state'] not in ('error', 'incomplete'):
                raise ValueError('Восстановление доступно после завершения задания')
            result = theory.recover(key, data.get('raw'))
            handler.json({'state': result['state']})
        elif action == 'cancel':
            if draft['state'] != 'ready':
                raise ValueError('Черновик недоступен')
            theory.update_draft(key, state='cancelled', message='Черновик отменён')
            handler.json({'ok': True})
    return True

"""HTTP routes for the independent Control and Practice sections."""
import json
import re
from urllib.parse import quote

from services import assessment_content as c, assessment_scopes
from services.course_parser import read_course


def get(handler, path, service):
    if path == '/api/assessment/config':
        course = read_course(service.course)
        bindings = assessment_scopes.catalog(course)
        active = {s['id'] for s in bindings['scopes']}
        legacy = service.legacy_scopes(course, active)
        models = [{k: m[k] for k in ('id', 'label', 'model', 'status', 'key_configured')}
                  for m in service.theory.models()]
        handler.json({'topics': [{'number': t['number'], 'title': t['title'], 'lectures': t['lectures']} for t in course['topics']],
                      'lectures': [{k: l[k] for k in ('id', 'number', 'title')} for l in course['lectures']],
                      'models': models, 'specs': c.SPECS, 'blocks': c.BLOCKS,
                      'practice': bindings, 'legacy_scopes': legacy})
    elif match := re.fullmatch(r'/api/assessment/blocks/(questions|test|basic|advanced)/(\d+(?:_\d+)?)', path):
        handler.json(service.listing(match[1], match[2]))
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})', path):
        handler.json(service.get(match[1]))
    elif match := re.fullmatch(r'/api/assessment/completions/([a-f0-9]{32})', path):
        handler.json(service.completion(match[1]))
    elif match := re.fullmatch(r'/api/assessment/rule-proposals/([a-f0-9]{32})', path):
        handler.json(service.rules_proposal(match[1]))
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/files/([a-z0-9-]+\.(?:docx|json|zip|txt|csv|xlsx|py|html|md))', path):
        data = service.export(match[1], match[2])
        mime = {'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                'json': 'application/json', 'zip': 'application/zip'}.get(match[2].rsplit('.', 1)[1],
                                                                         'application/octet-stream')
        handler.send(200, data, mime, {'Content-Disposition': 'attachment; filename="' + match[2] + '"'})
    else:
        return False
    return True


def post(handler, path, raw, service):
    if not path.startswith('/api/assessment/'):
        return False
    data = json.loads(raw.decode('utf-8') or '{}')
    if not isinstance(data, dict):
        raise ValueError('Некорректные данные')
    if match := re.fullmatch(r'/api/assessment/blocks/(questions|test|basic|advanced)/(\d+(?:_\d+)?)/(preferences|create|manual)', path):
        block, scope, action = match.groups()
        if action == 'preferences':
            handler.json(service.preferences(block, scope, data))
        else:
            key = service.start(block, scope, data) if action == 'create' else service.manual(block, scope, data)
            handler.json({'id': key}, 202 if action == 'create' else 200)
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/complete', path):
        handler.json({'id': service.start_completion(match[1], data.get('revision'), data.get('variant'), data.get('model'))}, 202)
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/readiness', path):
        handler.json(service.preview_readiness(match[1], data.get('revision'), data.get('content')))
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/propose-rules', path):
        handler.json({'id': service.start_rules(match[1], data.get('revision'), data.get('variants'), data.get('model'))}, 202)
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/approve-rules', path):
        handler.json(service.approve_rules(match[1], data.get('revision'), data.get('rules'), data.get('job')))
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/move-teacher', path):
        handler.json(service.move_teacher(match[1], data.get('revision'), data.get('variant')))
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/neutral-guidance', path):
        handler.json(service.neutralize_guidance(match[1], data.get('revision')))
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/move-materials', path):
        handler.json(service.move_legacy_materials(match[1], data.get('revision'), data.get('variant')))
    elif match := re.fullmatch(r'/api/assessment/completions/([a-f0-9]{32})/(apply|discard)', path):
        if match[2] == 'apply':
            handler.json(service.apply_completion(match[1], data.get('changes', [])))
        else:
            service.discard_completion(match[1])
            handler.json({'ok': True})
    elif match := re.fullmatch(r'/api/assessment/drafts/([a-f0-9]{32})/(save|approve|reject|fork)', path):
        key, action = match.groups()
        if action == 'fork':
            handler.json({'id': service.fork(key)})
        elif action == 'save':
            handler.json(service.save(key, data.get('revision'), data.get('content')))
        else:
            handler.json(service.decide(key, data.get('revision'), action == 'approve'))
    else:
        raise ValueError('Неизвестная операция оценивания')
    return True

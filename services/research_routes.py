"""HTTP endpoints for the isolated researcher module."""
import json
import re


def get(handler, path, researcher):
    if path == '/api/researcher/config':
        handler.json(researcher.config())
    elif path == '/api/researcher/runs':
        handler.json({'runs': researcher.list()})
    elif match := re.fullmatch(r'/api/researcher/runs/([0-9a-f]{32})', path):
        handler.json(researcher.public(match[1]))
    else:
        return False
    return True


def post(handler, path, raw, researcher):
    if not path.startswith('/api/researcher/'):
        return False
    data = json.loads(raw.decode('utf-8') or '{}')
    if not isinstance(data, dict):
        raise ValueError('Некорректные данные проверки')
    if path == '/api/researcher/runs':
        handler.json({'id': researcher.start(data)}, 202)
    elif match := re.fullmatch(r'/api/researcher/runs/([0-9a-f]{32})/(preview|decision|resume)', path):
        key, action = match.groups()
        if action == 'resume':
            handler.json({'id': researcher.resume(key)}, 202)
        else:
            handler.json(researcher.preview(key, data) if action == 'preview' else researcher.decide(key, data))
    else:
        raise ValueError('Неизвестная операция Исследователя')
    return True

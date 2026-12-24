"""Structured researcher responses and user-bound encrypted diagnostics."""
import ctypes
import json
import os
import re
from pathlib import Path

from services.presentation_storage import Storage

STATUSES = ('Подтверждено', 'Подтверждено с оговоркой', 'Противоречит источнику',
            'Содержание источника недоступно', 'Подтверждение не найдено')


def obj(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties),
            'additionalProperties': False}


STRING = {'type': 'string'}
PART = obj({'block_id': STRING, 'original': STRING,
            'operation': {'type': 'string', 'enum': ['replace', 'insert_after']}, 'replacement': STRING})
FINDING = obj({'title': STRING, 'status': {'type': 'string', 'enum': list(STATUSES)},
               'reason': STRING, 'block_id': STRING, 'claim': STRING, 'source_id': STRING,
               'evidence_id': STRING, 'quote': STRING, 'dependent': {'type': 'boolean'},
               'parts': {'type': 'array', 'items': PART}})
SCHEMA = obj({'findings': {'type': 'array', 'items': FINDING}})


class ResponseFailure(ValueError):
    def __init__(self, kind, diagnostics, raw=None):
        self.kind, self.diagnostics, self.raw = kind, diagnostics, raw
        names = {'empty': 'Пустой ответ модели', 'length': 'Ответ оборван по лимиту',
                 'json': 'Ошибка разбора JSON', 'schema': 'Ответ не соответствует схеме',
                 'finish': 'Ответ модели не завершён', 'unsupported': 'Неподдерживаемый ответ модели'}
        message = names.get(kind, 'Ошибка ответа модели')
        if kind == 'json' and 'line' in diagnostics:
            message += f" · строка {diagnostics['line']}, столбец {diagnostics['column']}"
        super().__init__(message)


def validate(value, schema=SCHEMA):
    kind = schema['type']
    if kind == 'object':
        return (isinstance(value, dict) and set(value) == set(schema['required'])
                and all(validate(value[k], s) for k, s in schema['properties'].items()))
    if kind == 'array':
        return (isinstance(value, list) and len(value) <= (30 if schema is SCHEMA['properties']['findings'] else 12)
                and all(validate(item, schema['items']) for item in value))
    if kind == 'boolean':
        return type(value) is bool
    return (isinstance(value, str) and len(value) <= 12000
            and ('enum' not in schema or value in schema['enum']))


def describe(raw, finish_reason=None, usage=None):
    finish = finish_reason if finish_reason in ('stop', 'length', 'content_filter', 'tool_calls', 'function_call') else 'unknown'
    counts = {k: v for k, v in (usage or {}).items()
              if k in ('prompt_tokens', 'completion_tokens') and type(v) is int and v >= 0} if isinstance(usage, dict) else {}
    return {'finish_reason': finish, 'usage': counts, 'response_chars': len(raw) if isinstance(raw, str) else 0}


def parse_response(raw, finish_reason=None, usage=None):
    diag = describe(raw, finish_reason, usage)
    finish = diag['finish_reason']
    if finish == 'length':
        raise ResponseFailure('length', diag, raw)
    if finish in ('content_filter', 'tool_calls', 'function_call'):
        raise ResponseFailure('finish', diag)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise ResponseFailure('empty', diag)
    if not isinstance(raw, str) or len(raw) > 50000:
        raise ResponseFailure('unsupported', diag)
    text = raw.strip().lstrip('\ufeff').strip()
    fence = re.fullmatch(r'```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n?```', text, re.I)
    if fence:
        text = fence.group(1).strip()
    try:
        value = json.loads(text, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except json.JSONDecodeError as exc:
        diag.update(line=exc.lineno, column=exc.colno, position=exc.pos)
        raise ResponseFailure('json', diag, raw) from None
    except ValueError:
        raise ResponseFailure('json', diag, raw) from None
    if not validate(value):
        raise ResponseFailure('schema', diag, raw)
    return value


class Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    """DPAPI for the current Windows user. No plaintext fallback."""
    if os.name != 'nt':
        raise OSError('DPAPI unavailable')
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Blob)]
    fn.restype = ctypes.c_int
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source, output = Blob(len(data), buf), Blob()
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise OSError('DPAPI failed')
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel.LocalFree(output.data)


def save_raw(path, raw, secret):
    if not isinstance(raw, str) or len(raw) > 50000:
        return False
    # Remove known credentials and common authorization/token representations.
    if secret:
        raw = raw.replace(secret, '[скрыто]')
    raw = re.sub(r'(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+', '[скрыто]', raw)
    raw = re.sub(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', '[скрыто]', raw)
    try:
        encrypted = protect(raw.encode('utf-8'))
        Storage.atomic_write(Path(path), encrypted)
        return True
    except OSError:
        return False


def load_raw(path):
    try:
        return protect(Path(path).read_bytes(), decrypt=True).decode('utf-8')
    except (OSError, UnicodeError):
        return None

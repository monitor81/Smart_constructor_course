"""OpenAI-compatible connections and server-side credentials."""
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import http.client
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import socket
import ssl
import threading
import time
import uuid
from urllib.parse import urlencode, urlsplit, urlunsplit


GIGACHAT_BASE = 'https://api.giga.chat/v1'
GIGACHAT_OAUTH = 'https://ngw.devices.sberbank.ru:9443/api/v2/oauth'
CONNECTION_TYPES = ('openai', 'gigachat_oauth')
GIGACHAT_SCOPES = ('GIGACHAT_API_PERS', 'GIGACHAT_API_B2B', 'GIGACHAT_API_CORP')


def normalize_base(value):
    value = str(value).strip().rstrip('/')
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError as exc:
        raise ValueError('Некорректный адрес API') from exc
    if (url.scheme.lower() != 'https' or not url.hostname or url.username or url.password
            or url.query or url.fragment or port == 0):
        raise ValueError('Укажите HTTPS-адрес API без логина, параметров и фрагмента')
    host = url.hostname.encode('idna').decode('ascii').lower()
    if (not re.fullmatch(r'[a-z0-9.-]+', host) or host in ('localhost', 'local')
            or host.endswith(('.localhost', '.local'))):
        raise ValueError('Недопустимый адрес API')
    path = url.path.rstrip('/')
    if re.search(r'[^a-zA-Z0-9._~/-]', path) or '..' in path.split('/'):
        raise ValueError('Некорректный путь API')
    path = re.sub(r'(?:/v1)+$', '/v1', path)
    if not path.endswith('/v1'):
        path += '/v1'
    netloc = host + (f':{port}' if port and port != 443 else '')
    return urlunsplit(('https', netloc, path, '', ''))


def public_addresses(host, port):
    for attempt in range(3):
        try:
            addresses = list(dict.fromkeys(row[4][0] for row in socket.getaddrinfo(
                host, port, type=socket.SOCK_STREAM)))
            break
        except socket.gaierror as exc:
            if attempt == 2:
                raise ValueError('DNS не разрешил адрес провайдера. Проверьте сеть и повторите проверку.') from exc
            time.sleep((0.25, 0.75)[attempt])
        except OSError as exc:
            raise ValueError('Не удалось определить адрес провайдера') from exc
    if not addresses:
        raise ValueError('Адрес провайдера не найден')
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast or getattr(ip, 'ipv4_mapped', None):
            raise ValueError('Локальные и служебные сетевые адреса запрещены')
    return addresses


class PinnedHTTPS(http.client.HTTPSConnection):
    """Connect to the validated IP while retaining the provider's TLS hostname."""
    def __init__(self, host, port, address, timeout, context=None):
        super().__init__(host, port, timeout=timeout, context=context or ssl.create_default_context())
        self.address = address

    def connect(self):
        sock = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


class ProviderError(ValueError):
    pass


class LocalRateLimitError(ProviderError):
    pass


def rate_limit_details(retry_after, result):
    """Keep only bounded, non-secret rate-limit metadata from a provider response."""
    delay = None
    try:
        if retry_after:
            delay = int(retry_after) if str(retry_after).isdigit() else int(
                (parsedate_to_datetime(str(retry_after)) - datetime.now(timezone.utc)).total_seconds())
            delay = max(1, min(delay, 86400))
    except (ValueError, TypeError, OverflowError):
        pass
    error = result.get('error', {}) if isinstance(result, dict) else {}
    if not isinstance(error, dict):
        error = {}
    hints = ' '.join(str(error.get(k, ''))[:300].lower() for k in ('code', 'type', 'message'))
    if any(s in hints for s in ('insufficient_quota', 'quota_exceeded', 'billing', 'balance', 'баланс', 'квот')):
        kind = 'quota'
    elif any(s in hints for s in ('tokens_per_minute', 'token_rate', 'tpm', 'tokens per minute')):
        kind = 'tokens'
    elif any(s in hints for s in ('requests_per_minute', 'requests per minute', 'rpm')):
        kind = 'requests'
    else:
        kind = 'unknown'
    return {'kind': kind, 'retry_after': delay}


def is_direct_gigachat(url):
    return url.scheme == 'https' and url.hostname == 'api.giga.chat' and (url.port or 443) == 443 and url.path == '/v1'


def is_gigachat_oauth(url):
    return (url.scheme == 'https' and url.hostname == 'ngw.devices.sberbank.ru'
            and url.port == 9443 and url.path == '/api/v2/oauth')


def gigachat_tls_context(url):
    """Load additional trust only for the direct GigaChat API and its OAuth endpoint."""
    if not (is_direct_gigachat(url) or is_gigachat_oauth(url)):
        return None
    context = ssl.create_default_context()
    ca_file = os.environ.get('GIGACHAT_CA_FILE', '').strip()
    if ca_file:
        path = Path(ca_file)
        if not path.is_absolute() or not path.is_file():
            raise ProviderError('Файл GIGACHAT_CA_FILE не найден или путь не абсолютный.')
        try:
            context.load_verify_locations(cafile=str(path))
        except (OSError, ssl.SSLError) as exc:
            raise ProviderError('Файл GIGACHAT_CA_FILE не читается или не содержит корректных PEM-сертификатов.') from exc
    return context


def request(base, key, method, endpoint, payload=None):
    url = urlsplit(normalize_base(base))
    headers = {'Authorization': 'Bearer ' + key, 'Accept': 'application/json'}
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    return https_request(url, method, url.path + endpoint, headers, data)


def cloud_stream_request(base, key, method, endpoint, payload, on_chunk, *, on_text=None):
    """Cloud.ru supports SSE with a final usage chunk. One request, no retries."""
    url = urlsplit(normalize_base(base))
    if (url.hostname != 'foundation-models.api.cloud.ru' or (url.port or 443) != 443 or url.path != '/v1'
            or method != 'POST' or endpoint != '/chat/completions'):
        raise ProviderError('Потоковый режим доступен только для Cloud.ru Foundation Models.')
    body = {**payload, 'stream': True, 'stream_options': {'include_usage': True}}
    headers = {'Authorization': 'Bearer ' + key, 'Accept': 'text/event-stream', 'Content-Type': 'application/json'}
    return https_request(url, method, url.path + endpoint, headers, json.dumps(body, ensure_ascii=False).encode('utf-8'),
                         timeout=600, stream_callback=on_chunk, on_text=on_text)


def read_chat_stream(response, on_chunk, on_text=None):
    parts, event, usage, finish = [], [], None, None
    size, chunks, characters, done = 0, 0, 0, False
    def consume(lines):
        nonlocal usage, finish, chunks, characters, done
        data = '\n'.join(lines)
        if data == '[DONE]':
            done = True
            return
        try:
            item = json.loads(data)
        except ValueError:
            raise ProviderError('Cloud.ru вернул повреждённый поток ответа.') from None
        if not isinstance(item, dict) or item.get('error'):
            raise ProviderError('Провайдер прервал поток ответа.')
        if isinstance(item.get('usage'), dict):
            usage = item['usage']
        choices = item.get('choices') or []
        if choices and isinstance(choices[0], dict):
            choice = choices[0]
            finish = choice.get('finish_reason') or finish
            delta = choice.get('delta') or {}
            content = delta.get('content') if isinstance(delta, dict) else None
            if isinstance(content, str):
                characters += len(content)
                if characters > 500000:
                    raise ProviderError('Ответ модели слишком велик.')
                parts.append(content)
                if on_text:
                    on_text(content)
        chunks += 1
        on_chunk(chunks, characters)
    while not done:
        line = response.readline(1024 * 1024 + 1)
        if not line:
            if event:
                consume(event)
            break
        size += len(line)
        if len(line) > 1024 * 1024 or size > 8 * 1024 * 1024:
            raise ProviderError('Поток ответа провайдера слишком велик.')
        try:
            line = line.decode('utf-8').rstrip('\r\n')
        except UnicodeError:
            raise ProviderError('Cloud.ru вернул поток с некорректной кодировкой.') from None
        if not line:
            if event:
                consume(event)
                event = []
        elif line.startswith('data:'):
            event.append(line[5:].lstrip(' '))
    if not done and not finish:
        raise ProviderError('Поток ответа прервался до завершения генерации.')
    return {'choices': [{'finish_reason': finish, 'message': {'content': ''.join(parts)}}], 'usage': usage}


def https_request(url, method, path, headers, data=None, timeout=None, stream_callback=None, on_text=None):
    port = url.port or 443
    context = gigachat_tls_context(url)
    addresses = public_addresses(url.hostname, port)
    conn = PinnedHTTPS(url.hostname, port, addresses[0], timeout or (180 if method == 'POST' else 20), context=context)
    stage = 'подключения и отправки запроса'
    try:
        conn.request(method, path, body=data, headers=headers)
        stage = 'ожидания заголовков ответа'
        response = conn.getresponse()
        status = response.status
        if 300 <= status < 400:
            raise ProviderError('Перенаправление API запрещено. Укажите конечный HTTPS-адрес.')
        stage = 'чтения ответа'
        if stream_callback and 200 <= status < 300 and 'text/event-stream' in (response.getheader('Content-Type') or '').lower():
            return status, read_chat_stream(response, stream_callback, on_text)
        body = response.read(8 * 1024 * 1024 + 1)
        if len(body) > 8 * 1024 * 1024:
            raise ProviderError('Ответ провайдера слишком велик')
        try:
            result = json.loads(body.decode('utf-8'))
        except (UnicodeError, ValueError):
            result = None
        if status == 429:
            return status, {'_studio_rate_limit': rate_limit_details(response.getheader('Retry-After'), result)}
        return status, result
    except (TimeoutError, socket.timeout) as exc:
        raise ProviderError('Истекло время ожидания API на этапе ' + stage + '.') from exc
    except ssl.SSLCertVerificationError as exc:
        if is_direct_gigachat(url) or is_gigachat_oauth(url):
            hint = '' if os.environ.get('GIGACHAT_CA_FILE') else ' Задайте GIGACHAT_CA_FILE.'
            raise ProviderError('TLS GigaChat не прошёл проверку сертификата или имени сервера.' + hint) from exc
        raise ProviderError('Не удалось проверить TLS-сертификат провайдера') from exc
    except ssl.SSLError as exc:
        raise ProviderError('Не удалось проверить TLS-сертификат провайдера') from exc
    except (OSError, http.client.HTTPException) as exc:
        raise ProviderError('Не удалось подключиться к API провайдера') from exc
    finally:
        conn.close()


def oauth_exchange(authorization_key, scope):
    """Exchange the cabinet's pre-encoded key. Never return provider error bodies."""
    if scope not in GIGACHAT_SCOPES:
        raise ProviderError('Неизвестная категория доступа GigaChat.')
    if not isinstance(authorization_key, str) or not re.fullmatch(r'[!-~]+', authorization_key):
        raise ProviderError('Проверьте ключ авторизации GigaChat.')
    url = urlsplit(GIGACHAT_OAUTH)
    headers = {'Authorization': 'Basic ' + authorization_key, 'RqUID': str(uuid.uuid4()),
               'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'}
    try:
        code, result = https_request(url, 'POST', url.path, headers, urlencode({'scope': scope}).encode('ascii'))
    except ValueError as exc:
        raise ProviderError('Ошибка OAuth GigaChat. ' + str(exc)) from exc
    if not 200 <= code < 300:
        if code in (401, 403):
            raise ProviderError(f'OAuth GigaChat отклонил ключ или категорию доступа (HTTP {code}).')
        raise ProviderError(f'Ошибка обмена OAuth GigaChat (HTTP {code}).')
    if not isinstance(result, dict):
        raise ProviderError('OAuth GigaChat вернул некорректный ответ.')
    token = result.get('access_token')
    expires = result.get('expires_at')
    if type(expires) in (int, float):
        expires = expires / 1000  # GigaChat returns Unix milliseconds.
    elif type(result.get('expires_in')) in (int, float):
        expires = time.time() + result['expires_in']
    else:
        expires = None
    if (not isinstance(token, str) or not token or re.search(r'[\s\x00-\x1f\x7f]', token)
            or not expires or not math.isfinite(expires) or expires <= time.time()):
        raise ProviderError('OAuth GigaChat не вернул действующий токен и срок его действия.')
    return token, expires


class GigaChatTokens:
    """Process-local, per-connection tokens. A changed key or scope cannot reuse a token."""
    def __init__(self):
        self.lock = threading.Lock()
        self.tokens = {}

    def clear(self, connection):
        with self.lock:
            self.tokens.pop(connection, None)

    def get(self, connection, key, scope):
        fingerprint = hashlib.sha256(key.encode('utf-8')).digest(), scope
        with self.lock:
            cached = self.tokens.get(connection)
            if cached and cached[0] == fingerprint and cached[2] > time.time() + 30:
                return cached[1]
            self.tokens.pop(connection, None)
            token, expires = oauth_exchange(key, scope)
            self.tokens[connection] = fingerprint, token, expires
            return token


gigachat_tokens = GigaChatTokens()


class CloudRequestGate:
    """Prevent overlapping local Cloud.ru calls and respect provider cooldowns."""
    def __init__(self):
        self.lock = threading.Lock()
        self.active, self.until = set(), {}

    def enter(self, base, secret):
        key = hashlib.sha256((base + '\0' + secret).encode('utf-8')).digest()
        with self.lock:
            remaining = math.ceil(self.until.get(key, 0) - time.monotonic())
            if remaining > 0:
                raise LocalRateLimitError(f'Cloud.ru ограничил запросы. Повторите вручную через {remaining} с.')
            if key in self.active:
                raise LocalRateLimitError('Это подключение уже выполняет запрос Cloud.ru. Дождитесь его завершения.')
            self.active.add(key)
        return key

    def leave(self, key, status=None, result=None):
        with self.lock:
            self.active.discard(key)
            if status == 429:
                details = result.get('_studio_rate_limit', {}) if isinstance(result, dict) else {}
                if details.get('kind') != 'quota':
                    self.until[key] = time.monotonic() + (details.get('retry_after') or 30)


cloud_gate = CloudRequestGate()


def authorized_request(connection, secret, method, endpoint, payload=None, transport=None):
    key = secret
    if connection.get('connection_type', 'openai') == 'gigachat_oauth':
        if connection['base'] != GIGACHAT_BASE:
            raise ProviderError('Некорректный адрес прямого GigaChat.')
        key = gigachat_tokens.get(connection['id'], secret, connection['scope'])
    sender = transport or request
    cloud = (method == 'POST' and endpoint == '/chat/completions' and
             normalize_base(connection['base']) == 'https://foundation-models.api.cloud.ru/v1')
    gate = cloud_gate.enter(connection['base'], key) if cloud else None
    status, result = None, None
    try:
        if payload is None:
            status, result = sender(connection['base'], key, method, endpoint)
        else:
            status, result = sender(connection['base'], key, method, endpoint, payload)
        return status, result
    finally:
        if gate is not None:
            cloud_gate.leave(gate, status, result)


def status_error(code, result=None):
    if code in (401, 403):
        return 'Ключ отклонён провайдером'
    if code == 429:
        details = result.get('_studio_rate_limit') if isinstance(result, dict) else None
        if isinstance(details, dict):
            kind = details.get('kind')
            message = {'quota': 'Провайдер сообщил об исчерпанной квоте или балансе. Проверьте проект Cloud.ru.',
                       'tokens': 'Провайдер ограничил скорость обработки токенов.',
                       'requests': 'Провайдер ограничил частоту запросов.'}.get(
                           kind, 'Провайдер ограничил запросы. Вид лимита не указан.')
            delay = details.get('retry_after')
            return message + (f' Повторите вручную через {delay} с.' if delay and kind != 'quota' else '') + ' (HTTP 429)'
        return 'Превышен лимит запросов провайдера'
    if code == 404:
        return 'Адрес или модель не найдены'
    return f'Провайдер вернул HTTP {code}'


def check_model(base, key, model, transport=request, connection=None):
    try:
        base = normalize_base(base)
        if connection:
            code, result = authorized_request(connection, key, 'GET', '/models', transport=transport)
        else:
            code, result = transport(base, key, 'GET', '/models')
        if connection and connection.get('connection_type') == 'gigachat_oauth':
            if not 200 <= code < 300:
                return 'error', f'Список моделей GigaChat недоступен (HTTP {code}).'
            if not isinstance(result, dict) or not isinstance(result.get('data'), list):
                return 'error', 'GigaChat вернул некорректный список моделей.'
            found = any(isinstance(item, dict) and item.get('id') == model for item in result['data'])
            return (('found', 'OAuth выполнен, модель найдена') if found
                    else ('missing', 'OAuth выполнен, модель отсутствует в списке'))
        if code in (404, 405, 501):
            return 'unavailable', 'Проверка недоступна'
        if is_direct_gigachat(urlsplit(base)):
            if code == 401:
                return 'error', ('TLS пройден. Нужен Bearer Access Token GigaChat. '
                                 'Ключ авторизации сначала обменивается через OAuth.')
            if code == 403:
                return 'error', 'TLS пройден. GigaChat запретил доступ (403). Проверьте права токена.'
        if not 200 <= code < 300:
            return 'error', status_error(code, result)
        if not isinstance(result, dict) or not isinstance(result.get('data'), list):
            return 'unavailable', 'Проверка недоступна'
        found = any(isinstance(item, dict) and item.get('id') == model for item in result['data'])
        return ('found', 'Модель найдена') if found else ('missing', 'Список получен, модель не найдена')
    except ValueError as exc:
        return 'error', str(exc)


class Credential(ctypes.Structure):
    _fields_ = [('Flags', wintypes.DWORD), ('Type', wintypes.DWORD),
                ('TargetName', wintypes.LPWSTR), ('Comment', wintypes.LPWSTR),
                ('LastWritten', wintypes.FILETIME), ('CredentialBlobSize', wintypes.DWORD),
                ('CredentialBlob', ctypes.POINTER(ctypes.c_ubyte)), ('Persist', wintypes.DWORD),
                ('AttributeCount', wintypes.DWORD), ('Attributes', ctypes.c_void_p),
                ('TargetAlias', wintypes.LPWSTR), ('UserName', wintypes.LPWSTR)]


class Credentials:
    """Use Windows Credential Manager, with an explicit process-only fallback."""
    def __init__(self, namespace):
        # Keep the existing Windows credential target names for saved API keys.
        self.prefix = 'AI Lecture Studio/' + namespace + '/'
        self.session = {}
        self.api = None
        if os.name == 'nt':
            try:
                api = ctypes.WinDLL('Advapi32', use_last_error=True)
                api.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
                api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                          ctypes.POINTER(ctypes.POINTER(Credential))]
                api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
                api.CredFree.argtypes = [ctypes.c_void_p]
                self.api = api
            except OSError:
                pass

    def put(self, ident, key):
        if self.api:
            raw = key.encode('utf-8')
            buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
            cred = Credential(Type=1, TargetName=self.prefix + ident, CredentialBlobSize=len(raw),
                              CredentialBlob=buf, Persist=2, UserName='ПараВайб')
            if self.api.CredWriteW(ctypes.byref(cred), 0):
                self.session.pop(ident, None)
                return 'os'
            self.api.CredDeleteW(self.prefix + ident, 1, 0)
        self.session[ident] = key
        return 'session'

    def get(self, ident, mode=None):
        if ident in self.session:
            return self.session[ident]
        if mode == 'session':
            return None
        if self.api:
            ptr = ctypes.POINTER(Credential)()
            if self.api.CredReadW(self.prefix + ident, 1, 0, ctypes.byref(ptr)):
                try:
                    return ctypes.string_at(ptr.contents.CredentialBlob,
                                            ptr.contents.CredentialBlobSize).decode('utf-8')
                finally:
                    self.api.CredFree(ptr)
        return None

    def delete(self, ident):
        self.session.pop(ident, None)
        if self.api:
            self.api.CredDeleteW(self.prefix + ident, 1, 0)

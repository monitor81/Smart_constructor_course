"""Connections, usage and lecture-specific editable theory documents."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import json
import re
import sqlite3
import threading
import uuid
from urllib.parse import urlsplit

from services import model_api
from services.theory_format import clean_html, from_markdown
from services.theory_review import DEFAULT_PROMPT, SCENARIO, clean_script, concepts, problems


DEFAULT_TRANSPORT = model_api.request
FIELDS = ('Цель лекции', 'Ожидаемые результаты', 'Обязательные понятия',
          'Дополнительные понятия', 'Глубина раскрытия понятий',
          'Содержание и объяснения', SCENARIO, 'Границы кейса', 'Риски дублирования',
          'Демонстрации и интерактивные точки', 'Источники')


def lecture_context(lecture):
    fields = {s['title']: s['markdown'] for s in lecture['sections']}
    if SCENARIO in fields:
        fields[SCENARIO] = clean_script(fields[SCENARIO])
    return {'Номер': lecture['number'], 'Название': lecture['title'],
            'Продолжительность, мин': lecture['minutes'],
            **{name: fields[name] for name in FIELDS if name in fields}}


def now():
    return datetime.now(timezone.utc).isoformat()


def ident():
    return uuid.uuid4().hex


class Theory:
    def __init__(self, root, namespace):
        self.root = Path(root) / '.studio-work' / 'theory'
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / 'studio.sqlite3'
        self.credentials = model_api.Credentials(namespace)
        self.lock = threading.RLock()
        self.running = set()
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS models (
                    id TEXT PRIMARY KEY, label TEXT, base TEXT, model TEXT,
                    status TEXT, detail TEXT, credential_mode TEXT, generated TEXT);
                CREATE TABLE IF NOT EXISTS usage (
                    id TEXT PRIMARY KEY, date TEXT, connection TEXT, model TEXT,
                    input INTEGER, output INTEGER, base TEXT);
                CREATE TABLE IF NOT EXISTS documents (
                    lecture TEXT PRIMARY KEY, revision INTEGER, html TEXT, metadata TEXT);
                CREATE TABLE IF NOT EXISTS versions (
                    lecture TEXT, revision INTEGER, html TEXT, metadata TEXT,
                    PRIMARY KEY (lecture, revision));
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY, lecture TEXT, base_revision INTEGER, state TEXT,
                    message TEXT, raw TEXT, html TEXT, metadata TEXT, created TEXT);
            """)
            if 'base' not in {r['name'] for r in db.execute('PRAGMA table_info(usage)')}:
                db.execute('ALTER TABLE usage ADD COLUMN base TEXT')
            columns = {r['name'] for r in db.execute('PRAGMA table_info(models)')}
            if 'connection_type' not in columns:
                db.execute("ALTER TABLE models ADD COLUMN connection_type TEXT NOT NULL DEFAULT 'openai'")
            if 'scope' not in columns:
                db.execute("ALTER TABLE models ADD COLUMN scope TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE drafts SET state='error', message='Работа прервана перезапуском студии' WHERE state='running'")

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.database, timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def folder(self, lecture):
        if not re.fullmatch(r'\d+_\d+', lecture):
            raise ValueError('Некорректная лекция')
        path = (self.root / 'lectures' / lecture).resolve()
        if path.parent != (self.root / 'lectures').resolve():
            raise ValueError('Недопустимый путь')
        path.mkdir(parents=True, exist_ok=True)
        return path

    def model(self, key):
        with self.db() as db:
            row = db.execute('SELECT * FROM models WHERE id=?', (key,)).fetchone()
        if not row:
            raise ValueError('Подключение не найдено')
        return dict(row)

    def models(self):
        with self.db() as db:
            rows = [dict(r) for r in db.execute('SELECT * FROM models ORDER BY label, model')]
            counts = {(r['connection'], r['model'], r['base']): dict(r) for r in db.execute("""
                SELECT connection, model, base, SUM(input) AS input, SUM(output) AS output,
                SUM(CASE WHEN input IS NULL OR output IS NULL THEN 1 ELSE 0 END) AS unknown
                FROM usage GROUP BY connection, model, base""")}
        for row in rows:
            usage = counts.get((row['id'], row['model'], row['base']))
            row['usage'] = usage or {'input': 0, 'output': 0, 'unknown': 0}
            row['key_configured'] = bool(self.credentials.get(row['id'], row['credential_mode']))
            if not row['key_configured']:
                row['status'], row['detail'] = 'key_missing', 'Введите ключ снова'
        return rows

    def save_model(self, data, key=None, transport=None):
        with self.lock:
            old = self.model(key) if key else None
            kind = data.get('connection_type', old['connection_type'] if old else 'openai')
            if kind not in model_api.CONNECTION_TYPES:
                raise ValueError('Выберите тип подключения')
            if kind == 'gigachat_oauth':
                base = model_api.GIGACHAT_BASE
                if data.get('base') and model_api.normalize_base(data['base']) != base:
                    raise ValueError('Для GigaChat (OAuth) используется адрес api.giga.chat')
                scope = data.get('scope', old['scope'] if old and old['connection_type'] == kind else 'GIGACHAT_API_PERS')
                if scope not in model_api.GIGACHAT_SCOPES:
                    raise ValueError('Выберите категорию доступа GigaChat')
            else:
                base = model_api.normalize_base(data.get('base', ''))
                scope = ''
            model = str(data.get('model', '')).strip()
            label = str(data.get('label', '')).strip() or (urlsplit(base).netloc + ' · ' + model)
            secret = str(data.get('key', '')).strip()
            if (not model or len(model) > 200 or len(label) > 250 or len(secret) > 4096
                    or re.search(r'[\x00-\x1f\x7f]', model + label + secret)):
                raise ValueError('Проверьте название, модель и ключ')
            if key:
                old_secret = self.credentials.get(key, old['credential_mode'])
                if (base != old['base'] or kind != old['connection_type']) and not secret:
                    raise ValueError('При смене типа или адреса API введите ключ заново')
                secret = secret or old_secret
            else:
                key = ident()
            if not secret:
                raise ValueError('Введите API-ключ')
            connection = {'id': key, 'base': base, 'connection_type': kind, 'scope': scope}
            if old and (secret != old_secret or kind != old['connection_type'] or scope != old['scope'] or base != old['base']):
                model_api.gigachat_tokens.clear(key)
            status, detail = model_api.check_model(base, secret, model, transport or model_api.request, connection)
            mode = self.credentials.put(key, secret)
            with self.db() as db:
                db.execute("""INSERT INTO models(id,label,base,model,status,detail,credential_mode,generated,connection_type,scope)
                    VALUES(?,?,?,?,?,?,?,NULL,?,?) ON CONFLICT(id) DO UPDATE SET
                    label=excluded.label,base=excluded.base,model=excluded.model,status=excluded.status,
                    detail=excluded.detail,credential_mode=excluded.credential_mode,connection_type=excluded.connection_type,scope=excluded.scope,
                    generated=CASE WHEN models.base=excluded.base AND models.model=excluded.model AND models.connection_type=excluded.connection_type
                                   THEN models.generated ELSE NULL END""",
                           (key, label, base, model, status, detail, mode, kind, scope))
        return key

    def delete_model(self, key):
        with self.lock:
            self.model(key)
            with self.db() as db:
                db.execute('DELETE FROM models WHERE id=?', (key,))
            self.credentials.delete(key)
            model_api.gigachat_tokens.clear(key)

    def recheck_model(self, key, transport=None):
        with self.lock:
            model = self.model(key)
            secret = self.credentials.get(key, model['credential_mode'])
            if not secret:
                raise ValueError('Введите ключ снова')
            status, detail = model_api.check_model(model['base'], secret, model['model'], transport or model_api.request, model)
            with self.db() as db:
                db.execute('UPDATE models SET status=?,detail=? WHERE id=?', (status, detail, key))

    def record_usage(self, operation, connection, model, usage, base=None):
        def count(name):
            n = usage.get(name) if isinstance(usage, dict) else None
            return n if type(n) is int and n >= 0 else None
        with self.db() as db:
            db.execute('INSERT OR IGNORE INTO usage(id,date,connection,model,input,output,base) VALUES(?,?,?,?,?,?,?)',
                       (operation, now(), connection, model, count('prompt_tokens'), count('completion_tokens'), base))

    def document(self, lecture):
        self.folder(lecture)
        with self.db() as db:
            row = db.execute('SELECT * FROM documents WHERE lecture=?', (lecture,)).fetchone()
        if not row:
            return None
        result = dict(row)
        result['metadata'] = json.loads(result['metadata'])
        return result

    def summaries(self):
        with self.db() as db:
            documents = {r['lecture'] for r in db.execute('SELECT lecture FROM documents')}
            latest = {}
            for row in db.execute('SELECT lecture,id,state,message,length(raw) AS raw_size FROM drafts ORDER BY created DESC'):
                if row['lecture'] not in latest:
                    latest[row['lecture']] = {'id': row['id'], 'state': row['state'], 'message': row['message'],
                                               'recover': bool(row['raw_size']) and row['state'] in ('error', 'incomplete')}
        return {key: {'exists': key in documents, 'job': latest.get(key)}
                for key in documents | set(latest)}

    def save_document(self, lecture, html, revision, metadata=None, origin=None):
        html = clean_html(html, lecture, self.folder(lecture), origin)
        with self.lock, self.db() as db:
            row = db.execute('SELECT * FROM documents WHERE lecture=?', (lecture,)).fetchone()
            old_revision = row['revision'] if row else 0
            if revision != old_revision:
                raise ValueError('Документ изменился. Ваш текст остался в редакторе. Откройте актуальную версию отдельно.')
            if row:
                db.execute('INSERT OR IGNORE INTO versions VALUES(?,?,?,?)',
                           (lecture, old_revision, row['html'], row['metadata']))
            meta = json.dumps(metadata, ensure_ascii=False) if metadata is not None else (row['metadata'] if row else '{}')
            db.execute('INSERT OR REPLACE INTO documents VALUES(?,?,?,?)',
                       (lecture, old_revision + 1, html, meta))
        return old_revision + 1

    def drafts(self, lecture):
        self.folder(lecture)
        with self.db() as db:
            rows = db.execute('SELECT id,lecture,base_revision,state,message,metadata,created, '
                              'CASE WHEN raw IS NOT NULL AND length(raw)>0 THEN 1 ELSE 0 END AS recover '
                              'FROM drafts WHERE lecture=? ORDER BY created DESC', (lecture,)).fetchall()
        return [dict(r) | {'metadata': json.loads(r['metadata'])} for r in rows]

    def draft(self, key):
        with self.db() as db:
            row = db.execute('SELECT * FROM drafts WHERE id=?', (key,)).fetchone()
        if not row:
            raise ValueError('Черновик не найден')
        return dict(row) | {'metadata': json.loads(row['metadata'])}

    def update_draft(self, key, **values):
        if not values.keys() <= {'state', 'message', 'raw', 'html'}:
            raise ValueError('Некорректное обновление')
        with self.db() as db:
            db.execute('UPDATE drafts SET ' + ','.join(k + '=?' for k in values) + ' WHERE id=?',
                       (*values.values(), key))

    def start(self, lecture, connection, prompt, transport=None):
        lid = lecture['id']
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 16000:
            raise ValueError('Введите системный промпт длиной до 16 000 символов')
        with self.lock:
            if lid in self.running:
                raise ValueError('Материал уже создаётся')
            model = self.model(connection)
            secret = self.credentials.get(connection, model['credential_mode'])
            if not secret or model['status'] not in ('found', 'unavailable'):
                raise ValueError('Проверьте подключение к модели в настройках')
            doc = self.document(lid)
            key = ident()
            context = lecture_context(lecture)
            scenario = next((s['markdown'] for s in lecture['sections'] if s['title'] == SCENARIO), '')
            meta = {'required': concepts(context.get('Обязательные понятия', '')), 'scenario': scenario,
                    'prompt': prompt.replace(secret, '[ключ удалён]'), 'connection': connection,
                    'model': model['model'], 'label': model['label'], 'created': now()}
            with self.db() as db:
                db.execute('INSERT INTO drafts VALUES(?,?,?,?,?,NULL,NULL,?,?)',
                           (key, lid, doc['revision'] if doc else 0, 'running', 'Создаётся материал',
                            json.dumps(meta, ensure_ascii=False), now()))
            self.running.add(lid)
            threading.Thread(target=self._generate, args=(key, context, model, secret, transport or model_api.request),
                             daemon=True).start()
            return key

    def _generate(self, key, context, model, secret, transport):
        draft = self.draft(key)
        lid = draft['lecture']
        try:
            payload = {'model': model['model'], 'stream': False, 'messages': [
                {'role': 'system', 'content': draft['metadata']['prompt']},
                {'role': 'user', 'content': 'Методические данные выбранной лекции:\n' + json.dumps(context, ensure_ascii=False)}]}
            parts = []
            if transport is DEFAULT_TRANSPORT and model['base'] == 'https://foundation-models.api.cloud.ru/v1':
                def transport(base, token, method, endpoint, body):
                    return model_api.cloud_stream_request(base, token, method, endpoint, body,
                                                          lambda *_: None, on_text=parts.append)
            try:
                status, result = model_api.authorized_request(model, secret, 'POST', '/chat/completions', payload, transport)
            except model_api.LocalRateLimitError:
                self.record_usage(key, model['id'], model['model'], {'prompt_tokens': 0, 'completion_tokens': 0}, model['base'])
                raise
            except ValueError:
                self.record_usage(key, model['id'], model['model'], None, model['base'])
                partial = ''.join(parts).replace(secret, '[ключ удалён]')
                if partial.strip():
                    self.update_draft(key, raw=partial)
                    self.recover(key, finish='interrupted')
                    return
                raise
            self.record_usage(key, model['id'], model['model'], result.get('usage') if isinstance(result, dict) else None,
                              model['base'])
            if not 200 <= status < 300:
                raise ValueError(model_api.status_error(status, result))
            choices = result.get('choices') if isinstance(result, dict) else None
            choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
            message = choice.get('message') or {}
            raw = message.get('content') if isinstance(message, dict) else None
            if not isinstance(raw, str) or not raw.strip():
                raise ValueError('Провайдер вернул пустой или неподдерживаемый ответ')
            raw = raw.replace(secret, '[ключ удалён]')
            self.update_draft(key, raw=raw)
            self.recover(key, finish=choice.get('finish_reason'))
            with self.db() as db:
                db.execute('UPDATE models SET generated=? WHERE id=? AND model=? AND base=?',
                           (now(), model['id'], model['model'], model['base']))
        except ValueError as exc:
            self.update_draft(key, state='error', message=str(exc))
        except Exception:
            self.update_draft(key, state='error', message='Не удалось обработать ответ. Полученный текст сохранён, если он доступен.')
        finally:
            with self.lock:
                self.running.discard(lid)

    def recover(self, key, edited_raw=None, finish=None):
        draft = self.draft(key)
        if not draft['raw'] or draft['state'] not in ('running', 'error', 'incomplete'):
            raise ValueError('Нет текста для восстановления')
        raw = draft['raw'] if edited_raw is None else edited_raw
        meta = draft['metadata']
        if draft['state'] == 'incomplete' and (not edited_raw or edited_raw.strip() == draft['raw'].strip()):
            raise ValueError(draft['message'])
        if not isinstance(raw, str):
            raise ValueError('Ожидается текст черновика')
        text = clean_script(raw, meta.get('scenario', ''))
        issues = problems(text, meta.get('required', []), finish)
        if len(text) > 1_000_000:
            issues.append('Сократите текст до 1 000 000 символов')
        if issues:
            message = 'Неполный черновик. ' + '. '.join(issues)
            if edited_raw is not None:
                raise ValueError(message)
            self.update_draft(key, state='incomplete', message=message)
            return self.draft(key)
        html = from_markdown(text, draft['lecture'], self.folder(draft['lecture']))
        with self.lock:
            if not self.document(draft['lecture']) and draft['base_revision'] == 0:
                self.save_document(draft['lecture'], html, 0, draft['metadata'])
                self.update_draft(key, html=html, state='applied', message='Материал сохранён')
            else:
                self.update_draft(key, html=html, state='ready', message='Черновик готов к просмотру')
        return self.draft(key)

    def apply(self, key):
        with self.lock:
            draft = self.draft(key)
            if draft['state'] != 'ready' or not draft['html']:
                raise ValueError('Черновик не готов')
            self.save_document(draft['lecture'], draft['html'], draft['base_revision'], draft['metadata'])
            self.update_draft(key, state='applied', message='Материал сохранён')
        return self.document(draft['lecture'])

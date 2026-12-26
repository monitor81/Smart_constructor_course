"""ПараВайб — loopback-only local web application."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from io import BytesIO
import hashlib
import hmac
import json
import mimetypes
import re
import sys
import threading
import uuid
import zipfile

from services.course_parser import read_course
from services.presentation_storage import Storage
from services.presentation_generator import Generator
from services.deck_edit import annotate, apply_ops, info, preview_html, embed_svg_images
from services.markup import render
from services import images
from services.runtime import project_id, source_version
from services.codex_edits import EditJobs, digest
from services.theory import Theory
from services import theory_routes
from services import course_map, course_hours
from services.researcher import Researcher
from services import research_routes
from services.assessment import Assessment
from services import assessment_routes, assessment_scopes

ROOT = Path(__file__).resolve().parent
COURSE = ROOT / 'docs' / 'Карта_курса.md'
STORAGE = Storage(ROOT)
GENERATOR = Generator(ROOT, STORAGE)
MUTATION_LOCK = threading.RLock()
EDIT_JOBS = EditJobs(ROOT, STORAGE, MUTATION_LOCK)
BRIDGE = (ROOT / 'static' / 'js' / 'bridge.js').read_text(encoding='utf-8')
PORT = 8787
PROJECT_ID = project_id(ROOT)
THEORY = Theory(ROOT, PROJECT_ID)
RESEARCHER = Researcher(ROOT, THEORY, COURSE, MUTATION_LOCK)
ASSESSMENT = Assessment(ROOT, COURSE, THEORY, STORAGE, MUTATION_LOCK)
SOURCE_VERSION = source_version(ROOT)
SHUTDOWN_TOKEN = uuid.uuid4().hex


class StudioHTTPServer(ThreadingHTTPServer):
    # Browsers request the editor's scripts and styles in parallel.
    request_queue_size = 128


def revision(html):
    return hashlib.sha256(html.encode('utf-8')).hexdigest()


def course_data():
    course = read_course(COURSE)
    course['hours'] = course_hours.report(course, COURSE.with_name('course-hours.json'))
    jobs = GENERATOR.status()
    theory = THEORY.summaries()
    bindings = assessment_scopes.catalog(course)['by_lecture']
    inventory = ASSESSMENT.inventory()
    for lecture in course['lectures']:
        practice = bindings[lecture['id']]
        lecture['assessment'] = {
            'control': any((lecture['id'], b) in inventory for b in ('questions', 'test')),
            'practice': {**practice, 'exists': any((practice['scope'], b) in inventory for b in ('basic', 'advanced'))}}
        lecture['exists'] = STORAGE.exists(lecture['id'])
        lecture['edited'] = (STORAGE.folder(lecture['id']) / '.studio-edited').is_file()
        lecture['job'] = jobs.get(lecture['id'])
        lecture['theory'] = theory.get(lecture['id'], {'exists': False, 'job': None})
        for section in lecture['sections']:
            section['html'] = render(section.pop('markdown'))
        lecture.pop('markdown')
    return course


def get_lecture(key):
    return next((x for x in read_course(COURSE)['lectures'] if x['id'] == key), None)


class Handler(BaseHTTPRequestHandler):
    server_version = 'LectureStudio/1'

    def log_message(self, fmt, *args):
        sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))

    def send(self, code, body, mime='application/json; charset=utf-8', headers=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def json(self, data, code=200):
        self.send(code, json.dumps(data, ensure_ascii=False))

    def valid_host(self):
        return self.headers.get('Host', '') in (f'127.0.0.1:{PORT}', f'localhost:{PORT}')

    def route(self):
        if not self.valid_host():
            self.json({'error': 'Недопустимый адрес'}, 403)
            return None
        url = urlsplit(self.path)
        return unquote(url.path), parse_qs(url.query)

    def do_GET(self):
        route = self.route()
        if not route:
            return
        path, query = route
        try:
            if path in ('/control', '/practice'):
                return self.send(200, (ROOT / 'templates' / 'assessment.html').read_bytes(), 'text/html; charset=utf-8')
            if assessment_routes.get(self, path, ASSESSMENT):
                return
            if path in ('/settings/models', '/theory', '/researcher'):
                file = ROOT / 'templates' / {'/settings/models': 'models.html', '/theory': 'theory.html',
                                             '/researcher': 'researcher.html'}[path]
                return self.send(200, file.read_bytes(), 'text/html; charset=utf-8')
            if research_routes.get(self, path, RESEARCHER):
                return
            if theory_routes.get(self, path, THEORY, get_lecture):
                return
            if path in ('/', '/view', '/edit'):
                file = ROOT / 'templates' / ('index.html' if path == '/' else 'editor.html')
                return self.send(200, file.read_bytes(), 'text/html; charset=utf-8')
            if path == '/api/course-hours.docx':
                with MUTATION_LOCK:
                    course = read_course(COURSE)
                    hours = course_hours.report(course, COURSE.with_name('course-hours.json'))
                return self.send(200, course_hours.document(course, hours),
                    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    {'Content-Disposition': 'attachment; filename="course-program.docx"'})
            if path == '/api/course':
                return self.json(course_data())
            if path == '/api/course-map':
                return self.json(course_map.snapshot(COURSE))
            if path == '/api/health':
                return self.json({'app': 'ПараВайб', 'version': 2, 'project': PROJECT_ID,
                                  'source': SOURCE_VERSION, 'shutdown_token': SHUTDOWN_TOKEN})
            if path == '/api/status':
                return self.json(GENERATOR.status())
            match = re.fullmatch(r'/api/decks/(\d+_\d+)/edit-jobs', path)
            if match:
                key = match.group(1)
                if not get_lecture(key):
                    raise FileNotFoundError()
                return self.json({'jobs': EDIT_JOBS.list(key)})
            match = re.fullmatch(r'/api/edit-jobs/([0-9a-f]{32})/preview', path)
            if match:
                ident = match.group(1)
                job = EDIT_JOBS.get(ident)
                channel = query.get('channel', [''])[0]
                if not re.fullmatch(r'[a-z0-9]{16,64}', channel):
                    raise ValueError('Некорректный канал просмотра')
                html = EDIT_JOBS.draft_html(ident)
                base = f'http://{self.headers["Host"]}/edit-media/{ident}/'
                page = preview_html(html, BRIDGE, channel, False, base)
                # Drafts may contain a new script. Keep the preview local and isolated.
                policy = (f"default-src 'none'; script-src 'unsafe-inline' {base}; style-src 'unsafe-inline' {base}; "
                          f"img-src data: blob: {base}; font-src data: {base}; "
                          "connect-src 'none'; frame-src 'none'; object-src 'none'")
                from html import escape
                head = re.search(r'<head\b[^>]*>', page, re.I)
                if head:
                    meta = '<meta http-equiv="Content-Security-Policy" content="' + escape(policy, quote=True) + '">'
                    monitor = ("<script>window.__studioErrors=[];window.addEventListener('error',e=>"
                               "window.__studioErrors.push(e.message||'Ошибка ресурса'),true);</script>")
                    page = page[:head.end()] + meta + monitor + page[head.end():]
                changed = digest(STORAGE.read(job['lecture'])) != job['revision']
                return self.json({'html': page, 'slides': info(html), 'job': job, 'sourceChanged': changed})
            match = re.fullmatch(r'/edit-media/([0-9a-f]{32})/(.+)', path)
            if match:
                ident, relative = match.groups()
                EDIT_JOBS.get(ident)
                folder = EDIT_JOBS.folder(ident) / 'draft'
                target = (folder / relative).resolve()
                if (not target.is_relative_to(folder.resolve()) or not target.is_file()
                    or target.suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.gif','.svg','.css','.js','.woff','.woff2','.ttf'}):
                    raise FileNotFoundError()
                return self.send(200, target.read_bytes(), mimetypes.guess_type(target.name)[0] or 'application/octet-stream',
                                 {'Content-Security-Policy': 'sandbox allow-scripts'})
            if path.startswith('/static/'):
                target = (ROOT / path.lstrip('/')).resolve()
                if not target.is_relative_to((ROOT / 'static').resolve()) or not target.is_file():
                    raise FileNotFoundError()
                return self.send(200, target.read_bytes(), mimetypes.guess_type(target.name)[0] or 'application/octet-stream')
            match = re.fullmatch(r'/(api/decks|deck|download)/([0-9]+_[0-9]+)', path)
            if match:
                action, key = match.groups()
                if not get_lecture(key) or not STORAGE.exists(key):
                    raise FileNotFoundError()
                html = STORAGE.read(key)
                if action == 'api/decks':
                    return self.json({'revision': revision(html), 'slides': info(annotate(html))})
                if action == 'deck':
                    channel = query.get('channel', [''])[0]
                    if not re.fullmatch(r'[a-z0-9]{16,64}', channel):
                        raise ValueError('Некорректный канал просмотра')
                    base = f'http://{self.headers["Host"]}/media/{key}/'
                    page = preview_html(annotate(html), BRIDGE, channel, False, base)
                    return self.send(200, page, 'text/html; charset=utf-8',
                                     {'Content-Security-Policy': 'sandbox allow-scripts'})
                folder = STORAGE.folder(key)
                export_html = embed_svg_images(html, folder)
                files = [p for p in folder.rglob('*') if p.is_file() and not p.is_symlink()
                         and p.resolve().is_relative_to(folder)
                         and 'backup' not in p.relative_to(folder).parts and not p.name.startswith('.')]
                name = f'lecture_{key}'
                if len(files) == 1:
                    return self.send(200, export_html, 'text/html; charset=utf-8',
                                     {'Content-Disposition': f'attachment; filename="{name}.html"'})
                stream = BytesIO()
                with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr('index.html', export_html)
                    for p in files:
                        if p != folder / 'index.html':
                            archive.write(p, p.relative_to(folder).as_posix())
                return self.send(200, stream.getvalue(), 'application/zip',
                                 {'Content-Disposition': f'attachment; filename="{name}.zip"'})
            match = re.fullmatch(r'/media/(\d+_\d+)/(.+)', path)
            if match:
                key, relative = match.groups()
                folder = STORAGE.folder(key)
                target = (folder / relative).resolve()
                if (not target.is_relative_to(folder) or not target.is_file()
                    or 'backup' in target.relative_to(folder).parts or target.name == 'index.html'):
                    raise FileNotFoundError()
                mime = mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
                return self.send(200, target.read_bytes(), mime,
                                 {'Content-Security-Policy': 'sandbox allow-scripts'})
            raise FileNotFoundError()
        except FileNotFoundError:
            self.json({'error': 'Файл не найден'}, 404)
        except (ValueError, OSError) as exc:
            self.json({'error': str(exc)}, 400)

    def do_POST(self):
        if urlsplit(self.path).path.startswith(('/api/models/', '/api/theory/', '/api/researcher/', '/api/assessment/')):
            return self.handle_post()
        with MUTATION_LOCK:
            return self.handle_post()

    def handle_post(self):
        route = self.route()
        if not route:
            return
        path, _ = route
        origin = self.headers.get('Origin')
        if (self.headers.get('X-Studio-Request') != '1' or
            (origin and origin != 'http://' + self.headers.get('Host', ''))):
            return self.json({'error': 'Запрос отклонён'}, 403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 <= size <= 16 * 1024 * 1024:
                return self.json({'error': 'Слишком большой запрос'}, 413)
            raw = self.rfile.read(size)
            if path == '/api/course-hours':
                return self.json(course_hours.report(read_course(COURSE), COURSE.with_name('course-hours.json'),
                                                     json.loads(raw) or {}))
            if assessment_routes.post(self, path, raw, ASSESSMENT):
                return
            if research_routes.post(self, path, raw, RESEARCHER):
                return
            if path == '/api/course-map':
                data = json.loads(raw.decode('utf-8') or '{}')
                if not isinstance(data, dict):
                    raise ValueError('Некорректные данные карты')
                try:
                    return self.json(course_map.save(COURSE, data.get('revision'), data.get('map')))
                except OSError as exc:
                    return self.json({'error': f'Не удалось сохранить карту курса: {exc}'}, 400)
            if theory_routes.post(self, path, raw, THEORY, get_lecture):
                return
            if path == '/api/shutdown':
                data = json.loads(raw.decode('utf-8') or '{}')
                token = str(data.get('token', ''))
                if not hmac.compare_digest(token, SHUTDOWN_TOKEN):
                    return self.json({'error': 'Запрос отклонён'}, 403)
                if (any(job.get('state') == 'running' for job in GENERATOR.status().values())
                    or THEORY.running or RESEARCHER.running or ASSESSMENT.running
                    or any(EDIT_JOBS.running(l['id']) for l in read_course(COURSE)['lectures'])):
                    return self.json({'error': 'Выполняется задание Codex'}, 409)
                self.json({'ok': True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if path == '/api/restore':
                data = json.loads(raw.decode('utf-8') or '{}')
                STORAGE.restore(str(data.get('trash', '')))
                return self.json({'ok': True})
            match = re.fullmatch(r'/api/edit-jobs/([0-9a-f]{32})/(apply|cancel)', path)
            if match:
                ident, action = match.groups()
                if action == 'apply':
                    return self.json(EDIT_JOBS.apply(ident))
                EDIT_JOBS.cancel(ident)
                return self.json({'ok': True})
            match = re.fullmatch(r'/api/decks/(\d+_\d+)/edit-jobs', path)
            if match:
                key = match.group(1)
                if not get_lecture(key) or not STORAGE.exists(key):
                    raise ValueError('Презентация не найдена')
                if GENERATOR.status().get(key, {}).get('state') == 'running':
                    raise ValueError('Дождитесь завершения создания презентации')
                data = json.loads(raw.decode('utf-8') or '{}')
                job = EDIT_JOBS.start(key, data.get('revision'), data.get('slide'), data.get('prompt'))
                return self.json({'job': job}, 202)
            match = re.fullmatch(r'/api/decks/(\d+_\d+)/(generate|render|save|image|delete)', path)
            if not match:
                raise ValueError('Неизвестная операция')
            key, action = match.groups()
            lecture = get_lecture(key)
            if not lecture:
                raise ValueError('Лекция не найдена')
            if action == 'image':
                if not STORAGE.exists(key):
                    raise ValueError('Презентация не найдена')
                return self.json({'path': images.store(STORAGE, key, raw)})
            data = json.loads(raw.decode('utf-8') or '{}')
            if action == 'generate':
                if EDIT_JOBS.active(key):
                    raise ValueError('Завершите или отмените черновик Codex')
                if STORAGE.exists(key) and not data.get('confirm'):
                    raise ValueError('Подтвердите повторную генерацию')
                GENERATOR.start(lecture, str(data.get('wishes', ''))[:2000])
                return self.json({'state': 'running'}, 202)
            if GENERATOR.status().get(key, {}).get('state') == 'running':
                raise ValueError('Дождитесь завершения генерации')
            if action == 'delete':
                if EDIT_JOBS.active(key):
                    raise ValueError('Завершите или отмените черновик Codex')
                return self.json({'trash': STORAGE.trash(key)})
            html = STORAGE.read(key)
            if data.get('revision') != revision(html):
                return self.json({'error': 'Презентация изменилась. Откройте редактор заново.'}, 409)
            edited = apply_ops(html, data.get('operations', []))
            if action == 'save':
                STORAGE.save(key, edited)
                if data.get('operations'):
                    STORAGE.mark_edited(key)
                return self.json({'revision': revision(edited), 'slides': info(edited)})
            channel = str(data.get('channel', ''))
            if not re.fullmatch(r'[a-z0-9]{16,64}', channel):
                raise ValueError('Некорректный канал')
            base = f'http://{self.headers["Host"]}/media/{key}/'
            return self.json({'html': preview_html(edited, BRIDGE, channel, True, base), 'slides': info(edited)})
        except course_map.CourseConflict as exc:
            self.json({'error': str(exc)}, 409)
        except FileNotFoundError:
            self.json({'error': 'Презентация не найдена'}, 404)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.json({'error': str(exc)}, 400)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    try:
        server = StudioHTTPServer(('127.0.0.1', PORT), Handler)
    except OSError as exc:
        print(f'Не удалось открыть 127.0.0.1:{PORT}: {exc}', file=sys.stderr)
        raise SystemExit(1)
    print(f'ПараВайб: http://127.0.0.1:{PORT}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()

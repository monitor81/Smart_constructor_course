"""One explicit, bounded live GigaChat check on a temporary lecture excerpt."""
import argparse
from html import escape
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright
from services import model_api, research_routes, research_documents
from services.researcher import Researcher
from services.runtime import project_id
from services.theory import Theory

EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
INCIDENT = '31f6d1a3975748dfa188d97c49b55b8b'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true', required=True)
    parser.parse_args()
    os.environ.setdefault('GIGACHAT_CA_FILE', r'D:\GIT_projects\ii_metodist\certificates\cacert.pem')
    incident = json.loads((ROOT / '.studio-work/researcher/runs' / INCIDENT / 'report.json').read_text(encoding='utf-8'))
    model_id = incident['model']['id']
    original_db = ROOT / '.studio-work/theory/studio.sqlite3'
    with sqlite3.connect(original_db.as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        model = dict(db.execute('SELECT * FROM models WHERE id=?', (model_id,)).fetchone())
        original_html = db.execute("SELECT html FROM documents WHERE lecture='1_1'").fetchone()[0]
    if (model['base'] != model_api.GIGACHAT_BASE or model['model'] != 'GigaChat-2-Pro'
            or model['connection_type'] != 'gigachat_oauth'):
        raise RuntimeError('Подключение инцидента больше не соответствует прямому GigaChat-2-Pro.')
    finding = incident['findings'][0]
    source = next(s for s in incident['sources'] if s['id'] == finding['source_id'])
    if not any(finding['claim'] in b['text'] for b in research_documents.theory_blocks(original_html, '1_1')):
        raise RuntimeError('Цитата больше не найдена в лекции.')

    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        root = Path(temp)
        (root / 'docs').mkdir()
        course = root / 'docs' / 'Карта_курса.md'
        shutil.copyfile(ROOT / 'docs' / 'Карта_курса.md', course)
        shutil.copytree(ROOT / 'docs/researcher', root / 'docs/researcher')
        theory = Theory(root, project_id(ROOT))
        # Reuse the existing Windows credential reference. No secret is copied.
        with theory.db() as db:
            columns = list(model)
            db.execute('INSERT INTO models (' + ','.join(columns) + ') VALUES (' +
                       ','.join('?' for _ in columns) + ')', [model[c] for c in columns])
        if not theory.credentials.get(model_id, model['credential_mode']):
            raise RuntimeError('Сохранённое подключение недоступно текущему пользователю Windows.')
        excerpt = ('<h2><a href="' + escape(source['url'], quote=True) + '">Источник</a></h2><p>' +
                   escape(finding['claim']) + '</p>')
        theory.save_document('1_1', excerpt, 0)
        researcher = Researcher(root, theory, course, threading.RLock())
        # The excerpt already points to its admitted source. Avoid a broad web search.
        researcher.discover = lambda *args: ([], True)
        calls = []
        def one_request(*args):
            if calls:
                raise ValueError('Короткая проверка ограничена одним запросом модели.')
            calls.append(True)
            return model_api.request(*args)
        researcher.transport = one_request

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(ROOT), **kwargs)

            def log_message(self, *args):
                pass

            def json(self, data, code=200):
                body = json.dumps(data, ensure_ascii=False).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlsplit(self.path).path
                if path == '/researcher':
                    body = (ROOT / 'templates/researcher.html').read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    return self.wfile.write(body)
                if path.startswith('/api/researcher/'):
                    try:
                        if research_routes.get(self, path, researcher):
                            return
                    except ValueError as exc:
                        return self.json({'error': str(exc)}, 400)
                    return self.json({'error': 'Not found'}, 404)
                if path.startswith('/static/'):
                    return super().do_GET()
                return self.send_error(404)

            def do_POST(self):
                path = urlsplit(self.path).path
                if (self.headers.get('X-Studio-Request') != '1' or
                        self.headers.get('Origin') not in (None, 'http://' + self.headers.get('Host', ''))):
                    return self.json({'error': 'Request rejected'}, 403)
                try:
                    size = int(self.headers.get('Content-Length', '0'))
                    if not 0 <= size <= 10000:
                        return self.json({'error': 'Request too large'}, 413)
                    if research_routes.post(self, path, self.rfile.read(size), researcher):
                        return
                except ValueError as exc:
                    return self.json({'error': str(exc)}, 400)
                return self.json({'error': 'Not found'}, 404)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=EDGE, headless=True)
                page = browser.new_page()
                page.goto(f'http://127.0.0.1:{server.server_port}/researcher')
                page.locator('#research-mode').select_option('lecture')
                page.locator('#research-lecture').select_option('1_1')
                page.locator('#research-model').select_option(model_id)
                page.locator('#research-budget').fill('120000')
                with page.expect_response(lambda r: r.url.endswith('/api/researcher/runs')
                                          and r.request.method == 'POST') as response:
                    page.locator('#research-start').click()
                key = response.value.json()['id']
                deadline = time.monotonic() + 240
                while key in researcher.running and time.monotonic() < deadline:
                    page.wait_for_timeout(500)
                if key in researcher.running:
                    raise TimeoutError('Проверка не завершилась за 240 секунд.')
                page.wait_for_function('(id) => activeReport === id', arg=key)
                report = researcher.load(key)
                browser.close()
            print(json.dumps({'status': report['status'], 'limitation': report['limitation'],
                              'model_requests': len(calls), 'budget': {
                                  k: report['budget'][k] for k in ('limit', 'input', 'output', 'uncertain')},
                              'calls': [{k: c.get(k) for k in ('schema_sent', 'response')} for c in report['budget']['calls']],
                              'coverage': [{k: c[k] for k in ('checked', 'total')} for c in report['coverage']]},
                             ensure_ascii=True))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    main()

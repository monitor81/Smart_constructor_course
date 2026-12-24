"""Verify the settings form in Edge against a temporary store and fake providers."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from services import model_api
from services.theory import Theory
from tests.research_fixture import MemoryCredentials

ROOT = Path(__file__).resolve().parents[1]
EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'


def main():
    with tempfile.TemporaryDirectory() as temp:
        theory = Theory(temp, 'browser-oauth-test')
        theory.credentials = MemoryCredentials()
        calls = []

        def transport(base, key, method, endpoint, payload=None):
            calls.append((base, key, method, endpoint))
            return 200, {'data': [{'id': 'GigaChat-2-Pro'}, {'id': 'cloud-model'}]}

        theory.save_model({'base': 'https://foundation-models.api.cloud.ru/v1',
                           'model': 'cloud-model', 'key': 'cloud-test'}, transport=transport)

        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(ROOT), **kwargs)

            def log_message(self, *args):
                pass

            def reply(self, body, content_type='application/json'):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == '/settings/models':
                    return self.reply((ROOT / 'templates/models.html').read_bytes(), 'text/html; charset=utf-8')
                if self.path == '/api/models':
                    return self.reply({'models': theory.models()})
                super().do_GET()

            def do_POST(self):
                if self.path != '/api/models/save':
                    return self.send_error(404)
                data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                key = theory.save_model(data, data.get('id'), transport)
                self.reply({'id': key, 'models': theory.models()})

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(model_api, 'oauth_exchange', return_value=('test-access', time.time()+1800)) as exchange:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=EDGE, headless=True)
                    page = browser.new_page()
                    page.goto(f'http://127.0.0.1:{server.server_port}/settings/models')
                    page.locator('#model-add').click()
                    page.locator('#model-type').select_option('gigachat_oauth')
                    assert page.locator('#model-scope').input_value() == 'GIGACHAT_API_PERS'
                    assert page.locator('#model-key-label').inner_text() == 'Ключ авторизации GigaChat'
                    page.locator('#model-key').fill('cabinet-test')
                    page.locator('#model-save').click()
                    page.locator('#model-dialog').wait_for(state='hidden')
                    row = page.locator('#model-rows tr').filter(has_text='GigaChat-2-Pro')
                    assert 'OAuth выполнен, модель найдена' in row.inner_text()
                    row.locator('summary').click()
                    row.locator('[data-edit]').click()
                    assert page.locator('#model-type').input_value() == 'gigachat_oauth'
                    assert page.locator('#model-key').input_value() == ''
                    page.locator('#model-type').select_option('openai')
                    assert page.locator('#model-key').get_attribute('type') == 'password'
                    assert page.locator('#model-key').evaluate('(el) => el.required')
                    page.locator('#model-close').click()
                    browser.close()
                assert exchange.call_count == 1
                assert (model_api.GIGACHAT_BASE, 'test-access', 'GET', '/models') in calls
                assert ('https://foundation-models.api.cloud.ru/v1', 'cloud-test', 'GET', '/models') in calls
                assert all(call[2:] == ('GET', '/models') for call in calls)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
    print('GigaChat OAuth settings UI: OK (fake providers)')


if __name__ == '__main__':
    main()

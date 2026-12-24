"""Regression for switching and replacing images in each phase of a slide."""
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import os
import shutil
import sys
import tempfile
import threading
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / '.test-deps').exists():
    sys.path.insert(0, str(ROOT / '.test-deps'))
from PIL import Image
from playwright.sync_api import sync_playwright
import app
from services.presentation_storage import Storage


def main():
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        storage = Storage(Path(temp))
        shutil.copytree(ROOT / 'presentations/lecture_1_1', storage.folder('1_1'),
                        ignore=shutil.ignore_patterns('backup'))
        app.STORAGE = storage
        app.PORT = 8788
        server = ThreadingHTTPServer(('127.0.0.1', app.PORT), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get('STUDIO_BROWSER') or
                    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', headless=True)
                page = browser.new_page(viewport={'width': 1536, 'height': 864})
                failures = []
                page.on('response', lambda r: failures.append((r.status, r.url)) if r.status >= 400 else None)
                page.on('pageerror', lambda e: failures.append(str(e)))
                page.goto('http://127.0.0.1:8788/edit?id=1_1&slide=12')
                frame = page.frame_locator('#deck-frame')
                tabs = frame.locator('section.is-current .phase-tabs button')
                tabs.first.wait_for(timeout=15000)
                paths = []
                for i in range(3):
                    tabs.nth(i).click()
                    page.wait_for_timeout(150)
                    assert tabs.nth(i).get_attribute('aria-current') == 'step'
                    visual = frame.locator('section.is-current .scene-layer:not(.phase-off) g[data-image-box]').first
                    visual.click()
                    page.locator('#replace-image').click()
                    stream = BytesIO()
                    Image.new('RGB', (160, 90), ['red', 'green', 'blue'][i]).save(stream, 'PNG')
                    page.locator('#file-input').set_input_files({'name': f'{i}.png', 'mimeType': 'image/png',
                                                                 'buffer': stream.getvalue()})
                    image = frame.locator('section.is-current .scene-layer:not(.phase-off) g[data-image-box] image')
                    image.wait_for()
                    paths.append(image.evaluate("el => new URL(el.getAttribute('href'), document.baseURI).href"))
                assert len(set(paths)) == 3
                page.locator('#save').click()
                page.wait_for_function("document.querySelector('#save-state').textContent==='Сохранено'", timeout=30000)
                page.reload()
                tabs.first.wait_for(timeout=15000)
                for i in [2, 0, 1, 2]:
                    tabs.nth(i).click()
                    image = frame.locator('section.is-current .scene-layer:not(.phase-off) g[data-image-box] image')
                    image.wait_for()
                    assert image.evaluate("el => new URL(el.getAttribute('href'), document.baseURI).href") == paths[i]
                    assert frame.locator('section.is-current .scene-layer:not(.phase-off) svg text').count() > 0
                    shot = Image.open(BytesIO(image.screenshot())).convert('RGB')
                    color = [(255, 0, 0), (0, 128, 0), (0, 0, 255)][i]
                    assert sum(pixel == color for pixel in shot.getdata()) > 1000
                response = page.request.get('http://127.0.0.1:8788/download/1_1')
                assert response.ok
                exported = Path(temp) / 'exported'
                zipfile.ZipFile(BytesIO(response.body())).extractall(exported)
                offline = browser.new_page(viewport={'width': 1536, 'height': 864})
                offline.context.set_offline(True)
                offline.goto((exported / 'index.html').as_uri() + '#12.1')
                offline.locator('section.is-current .phase-tabs button').first.wait_for()
                for i in range(3):
                    offline.locator('section.is-current .phase-tabs button').nth(i).click()
                    offline.wait_for_timeout(350)  # Wait for the slide's reveal animation.
                    image = offline.locator('section.is-current .scene-layer:not(.phase-off) g[data-image-box] image')
                    shot = Image.open(BytesIO(image.screenshot())).convert('RGB')
                    color = [(255, 0, 0), (0, 128, 0), (0, 0, 255)][i]
                    assert sum(pixel == color for pixel in shot.getdata()) > 1000
                offline.close()
                assert not failures, failures
                browser.close()
                print('Tab replacement regression passed')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

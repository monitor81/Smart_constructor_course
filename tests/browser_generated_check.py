"""Verify the generated lecture in a temporary Studio storage."""
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import os
import shutil
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / '.test-deps').exists():
    sys.path.insert(0, str(ROOT / '.test-deps'))
from playwright.sync_api import sync_playwright
from PIL import Image
import app
from services.presentation_storage import Storage


def main():
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        storage = Storage(Path(temp))
        shutil.copytree(ROOT / 'presentations/lecture_2_1', storage.folder('2_1'),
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
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                base = 'http://127.0.0.1:8788'
                page.goto(base + '/view?id=2_1')
                frame = page.frame_locator('#deck-frame')
                frame.locator('section.is-current').wait_for(timeout=15000)
                count = page.locator('#slide-select option').count()
                assert 18 <= count <= 30, count
                overflows = []
                for number in range(1, count + 1):
                    page.locator('#slide-select').select_option(str(number))
                    frame.locator('section.slide').nth(number - 1).wait_for(state='visible')
                    current = frame.locator('section.is-current')
                    current.wait_for()
                    assert current.locator('h1,h2').count() >= 1
                    geometry = current.evaluate("""el => {
                      const r=el.getBoundingClientRect();
                      return [...el.querySelectorAll('h1,h2,p,svg,article')].filter(n=>{
                        if(n.closest('.phase-off')||n.closest('[hidden]'))return false;
                        const b=n.getBoundingClientRect();
                        return b.width && b.height && (b.right>r.right+2||b.bottom>r.bottom+2||b.left<r.left-2);
                      }).map(n=>n.tagName+'.'+n.className.baseVal);
                    }""")
                    if geometry:
                        overflows.append((number, geometry))
                page.locator('#slide-select').select_option('1')
                tabs = frame.locator('section.is-current .phase-tabs button')
                if tabs.count() > 1:
                    tabs.nth(1).click()
                    assert tabs.nth(1).get_attribute('aria-current') == 'step'
                page.locator('#edit-link').click()
                page.wait_for_url('**/edit?**')
                frame = page.frame_locator('#deck-frame')
                frame.locator('section.is-current').wait_for()
                page.locator('#slide-select').select_option('2')
                title = frame.locator('section.is-current h2')
                title.dblclick()
                title.fill('Проверка редактирования')
                page.locator('#save').click()
                page.wait_for_function("document.querySelector('#save-state').textContent==='Сохранено'")
                page.locator('#slide-select').select_option('2')
                assert frame.locator('section.is-current h2').inner_text() == 'Проверка редактирования'
                graphic = frame.locator('section.is-current .lecture-panel svg').first
                label = graphic.locator('text[data-studio-id]').first
                label.click()
                page.locator('#svg-text').fill('Новая подпись')
                page.locator('#svg-text').press('Tab')
                page.wait_for_function("document.querySelector('#save-state').textContent.includes('несохранённые')")
                page.locator('#save').click()
                page.wait_for_function("document.querySelector('#save-state').textContent==='Сохранено'")
                assert graphic.locator('text').first.text_content() == 'Новая подпись'
                graphic.click(position={'x': 2, 'y': 2})
                page.locator('#replace-image').click()
                stream = BytesIO()
                Image.new('RGB', (160, 90), 'blue').save(stream, 'PNG')
                page.locator('#file-input').set_input_files({'name':'test.png', 'mimeType':'image/png',
                                                            'buffer':stream.getvalue()})
                page.wait_for_function("document.querySelector('#save-state').textContent.includes('несохранённые')")
                page.locator('#save').click()
                page.wait_for_function("document.querySelector('#save-state').textContent==='Сохранено'")
                page.goto(base + '/view?id=2_1&slide=2')
                frame = page.frame_locator('#deck-frame')
                frame.locator('section.is-current img').first.wait_for()
                assert frame.locator('section.is-current img').first.evaluate('el => el.complete && el.naturalWidth > 0')
                browser.close()
                print('Slides:', count, 'Overflow:', overflows, 'Page errors:', errors)
                assert not errors, errors
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

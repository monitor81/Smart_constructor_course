"""Exercise settings, generation, editing and PDF with an in-process fake API."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image
from pypdf import PdfReader
from playwright.sync_api import sync_playwright
import app
from services import model_api
from services.codex_edits import copy_deck
from services.presentation_storage import Storage
from services.theory import Theory
from tests.test_theory import MemoryCredentials, sample_body


def image_file():
    stream = BytesIO()
    Image.new('RGB', (480, 240), '#5478b7').save(stream, 'PNG')
    return {'name': 'diagram.png', 'mimeType': 'image/png', 'buffer': stream.getvalue()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pdf-dir')
    args = parser.parse_args()
    calls = []
    fail = False
    truncate = False

    def fake(base, key, method, endpoint, payload=None):
        nonlocal fail, truncate
        calls.append((method, endpoint, payload))
        if method == 'GET':
            return 200, {'data': [{'id': 'test-model'}]}
        if fail:
            fail = False
            return 429, {'usage': {'prompt_tokens': 7, 'completion_tokens': 0}}
        if truncate:
            truncate = False
            return 200, {'choices': [{'message': {'content': '# Часть текста'}, 'finish_reason': 'length'}],
                         'usage': {'prompt_tokens': 10, 'completion_tokens': 3}}
        rows = '\n'.join(f'| Понятие {i} | Объяснение {i} |' for i in range(55))
        context = json.loads(payload['messages'][1]['content'].split('\n',1)[1])
        text = '# Тестовый материал\n\n## 00:00–01:30. Введение\n\n' + sample_body(context)
        text += '\n\n| Понятие | Значение |\n|---|---|\n' + rows
        return 200, {'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}],
                     'usage': {'prompt_tokens': 120, 'completion_tokens': 80}}

    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        root = Path(temp)
        app.STORAGE = Storage(root)
        copy_deck(ROOT / 'presentations/lecture_1_1', app.STORAGE.folder('1_1'))
        app.THEORY = Theory(root, 'browser-test')
        app.THEORY.credentials = MemoryCredentials()
        app.PORT = 8792
        server = app.StudioHTTPServer(('127.0.0.1', app.PORT), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with patch.object(model_api, 'request', fake), sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', headless=True)
                page = browser.new_page(viewport={'width': 1536, 'height': 864}, accept_downloads=True)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                pending = set()
                failures = []
                page.on('request', lambda r: pending.add(r.url))
                page.on('requestfinished', lambda r: pending.discard(r.url))
                def request_failed(r):
                    pending.discard(r.url)
                    failures.append([r.url, r.failure])
                page.on('requestfailed', request_failed)

                def wait_visible(selector):
                    try:
                        page.locator(selector).wait_for(timeout=20000)
                    except Exception:
                        print('Page diagnostics:', json.dumps({
                            'url': page.url, 'ready': page.evaluate('document.readyState'),
                            'pending': sorted(pending), 'errors': errors,
                            'failures': failures, 'document': page.evaluate("""() => ({
                              url: document.URL, title: document.title,
                              scripts: Array.from(document.scripts).map(s=>s.src),
                              editor: typeof refreshTheory,
                              body: document.body?.innerText.slice(0,300)
                            })"""),
                            'drafts': [{k: d[k] for k in ('id', 'state', 'message')}
                                       for d in app.THEORY.drafts('2_1')],
                        }, ensure_ascii=True), flush=True)
                        raise
                base = f'http://127.0.0.1:{app.PORT}'
                page.goto(base + '/')
                page.locator('.lecture-row').first.wait_for()
                for width in (1920, 1366, 768, 390):
                    page.set_viewport_size({'width': width, 'height': 864})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), width
                page.set_viewport_size({'width': 1536, 'height': 864})
                page.get_by_text('Настройки', exact=True).click()
                page.get_by_role('link', name='ИИ-модели').click()
                page.locator('#model-add').click()
                page.locator('#model-base').fill('https://provider.example/v1')
                page.locator('#model-key').fill('fake-secret-for-browser-test')
                page.locator('#model-name').fill('test-model')
                page.locator('#model-save').click()
                page.get_by_text('Модель найдена', exact=True).wait_for()
                assert [(m, e) for m, e, _ in calls] == [('GET', '/models')]
                assert 'fake-secret-for-browser-test' not in page.content()
                assert 'fake-secret-for-browser-test' not in json.dumps(app.THEORY.models())
                page.get_by_role('link', name='Карта курса').click()
                row = page.locator('tr.lecture-row').filter(has_text='Промпт-инжиниринг и управление контекстом')
                row.locator('[data-action="theory"]').click()
                page.locator('#theory-prompt').fill('Изменённый системный промпт')
                page.locator('#theory-generate-submit').click()
                page.wait_for_url('**/theory?id=2_1&job=*')
                wait_visible('#theory-content h1')
                post = next(payload for method, _, payload in calls if method == 'POST')
                assert post['messages'][0]['content'] == 'Изменённый системный промпт'
                context = json.loads(post['messages'][1]['content'].split('\n', 1)[1])
                assert context['Номер'] == '2.1' and 'Связи с другими лекциями' not in context
                assert '00:00–01:30' not in json.dumps(context, ensure_ascii=False)
                assert '00:00–01:30' not in page.locator('#theory-content').inner_text()
                page.locator('#theory-content h1').fill('Отредактированный заголовок')
                page.locator('#theory-image-file').set_input_files(image_file())
                page.locator('#image-tools').wait_for()
                page.locator('#image-width').fill('45')
                page.locator('#image-align').select_option('right')
                page.locator('#image-caption').fill('Подпись к схеме')
                page.locator('#image-alt').fill('Описание схемы')
                page.locator('#theory-save').click()
                page.get_by_text('Сохранено', exact=True).wait_for()
                page.reload()
                page.get_by_role('heading', name='Отредактированный заголовок').wait_for()
                assert '00:00–01:30' not in page.locator('#theory-content').inner_text()
                assert page.locator('#theory-content figure img').get_attribute('alt') == 'Описание схемы'
                assert page.locator('#theory-content figure').get_attribute('class') == 'align-right'
                assert page.locator('#theory-content figure img').evaluate('el => el.style.width') == '45%'
                page.locator('#theory-content h1').fill('Отредактированный заголовок')
                with page.expect_download(timeout=60000) as downloaded:
                    page.locator('#theory-pdf').click()
                    page.get_by_role('button', name='Сохранить и экспортировать').click()
                pdf = downloaded.value
                if args.pdf_dir:
                    output = Path(args.pdf_dir)
                    output.mkdir(parents=True, exist_ok=True)
                    pdf.save_as(output / 'theory-check.pdf')
                assert Path(pdf.path()).read_bytes().startswith(b'%PDF-')
                printed = '\n'.join(p.extract_text() for p in PdfReader(pdf.path()).pages)
                assert 'Введение' in printed and '00:00' not in printed
                page.locator('.row-menu summary').click()
                page.locator('#theory-regenerate').click()
                page.wait_for_function("document.querySelector('#theory-prompt').value.includes('главу учебника')")
                page.locator('#theory-generate-submit').click()
                wait_visible('#theory-draft-bar')
                page.locator('#theory-draft-cancel').click()
                page.get_by_role('heading', name='Отредактированный заголовок').wait_for()
                fail = True
                page.locator('.row-menu summary').click()
                page.locator('#theory-regenerate').click()
                page.locator('#theory-generate-submit').click()
                page.get_by_text('Превышен лимит запросов провайдера').wait_for(timeout=20000)
                page.get_by_role('heading', name='Отредактированный заголовок').wait_for()
                assert app.THEORY.document('2_2') is None
                assert app.THEORY.models()[0]['usage']['input'] == 247
                page.locator('.row-menu summary').click()
                page.locator('#theory-regenerate').click()
                page.locator('#theory-generate-submit').click()
                wait_visible('#theory-draft-bar')
                page.locator('#theory-draft-apply').click()
                page.locator('#theory-draft-bar').wait_for(state='hidden')
                page.get_by_role('heading', name='Тестовый материал').wait_for()
                with app.THEORY.db() as db:
                    old = db.execute('SELECT html FROM versions WHERE lecture=? ORDER BY revision DESC', ('2_1',)).fetchone()
                    assert 'Отредактированный заголовок' in old['html']
                page.goto(base + '/')
                row22 = page.locator('tr.lecture-row').filter(has_text='От чат-ботов к интеллектуальным помощникам')
                row22.locator('[data-action="theory"]').click()
                page.locator('#theory-generate-submit').click()
                page.wait_for_url('**/theory?id=2_2&job=*')
                wait_visible('#theory-content h1')
                assert app.THEORY.document('2_1') and app.THEORY.document('2_2')
                assert app.THEORY.models()[0]['usage']['input'] == 487
                truncate = True
                page.locator('.row-menu summary').click()
                page.locator('#theory-regenerate').click()
                page.locator('#theory-generate-submit').click()
                page.get_by_role('button', name='Восстановить текст').wait_for(timeout=20000)
                count = len(calls)
                page.get_by_role('button', name='Восстановить текст').click()
                last = json.loads(calls[-1][2]['messages'][1]['content'].split('\n',1)[1])
                page.locator('#theory-recovery-text').fill('# Восстановленный материал\n\n'+sample_body(last))
                page.locator('#theory-recovery-submit').click()
                wait_visible('#theory-draft-bar')
                page.locator('#theory-draft-apply').click()
                page.get_by_role('heading', name='Восстановленный материал').wait_for()
                assert len(calls) == count
                page.goto(base + '/view?id=1_1')
                page.frame_locator('#deck-frame').locator('section.is-current').wait_for()
                page.goto(base + '/edit?id=1_1')
                page.locator('#codex-open').click()
                page.locator('#codex-dialog').wait_for()
                assert not errors, errors
                browser.close()
                print('Browser: settings, generation, editing, image, PDF, cancellation, failure, HTML editor passed')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

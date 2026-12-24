"""Exercise Codex editing on a copy of lecture 1.1. Pass --real to use Codex CLI."""
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import argparse
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / '.test-deps').exists():
    sys.path.insert(0, str(ROOT / '.test-deps'))
from playwright.sync_api import sync_playwright
from PIL import Image
import app
from services.codex_edits import EditJobs, copy_deck
from services.codex_edits import slides_in
from services.presentation_storage import Storage

PROMPT = ('Добавь после этого слайда интерактивный слайд об обучении и применении '
          'модели на примере дефектов металла. Сделай один SVG с переключателем режимов. '
          'В режиме обучения покажи прогноз, сравнение с меткой и обновление весов. '
          'В режиме применения покажи новый снимок и расчёт с уже обученными весами.')


class FixtureJobs(EditJobs):
    def _run(self, ident):
        job = self.get(ident)
        time.sleep(.5)
        if job['prompt'].startswith('FAIL'):
            self.update(ident, state='error', message='Тестовая ошибка Codex')
            return
        response = f'''<!-- STUDIO:insert_after {job['slide']} -->
<section class="slide" data-title="Обучение и применение модели" data-step-count="2" hidden>
  <header class="slide-header"><p class="kicker">Дефекты металла</p>
  <h2>Обучение и применение модели</h2><nav class="phase-tabs">
  <button type="button" data-go-step="0">Обучение</button>
  <button type="button" data-go-step="1">Применение</button></nav></header>
  <div class="content"><div class="lecture-main"><div class="scene">
  <svg viewBox="0 0 900 280" role="img"><g data-from="0" data-until="0">
  <text x="20" y="80">Прогноз → сравнение с меткой → обновление весов</text></g>
  <g data-from="1" data-until="1"><text x="20" y="80">Новый снимок → обученные веса → расчёт</text></g>
  </svg></div></div></div><span class="slide-number">11</span>
</section><!-- /STUDIO -->'''
        try:
            self.finish(ident, response)
        except Exception as exc:
            self.update(ident, state='error', message=str(exc))


def image_file():
    stream = BytesIO()
    Image.new('RGB', (160, 90), 'steelblue').save(stream, 'PNG')
    return {'name':'sample.png', 'mimeType':'image/png', 'buffer':stream.getvalue()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--real', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        storage = Storage(Path(temp))
        copy_deck(ROOT / 'presentations/lecture_1_1', storage.folder('1_1'))
        original_count = len(slides_in(storage.read('1_1')))
        app.STORAGE, app.PORT = storage, (8789 if args.real else 8788)
        app.EDIT_JOBS = (EditJobs if args.real else FixtureJobs)(ROOT, storage, app.MUTATION_LOCK)
        server = ThreadingHTTPServer(('127.0.0.1', app.PORT), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get('STUDIO_BROWSER') or
                    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', headless=True)
                page = browser.new_page(viewport={'width':1536, 'height':864})
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.on('response', lambda r: print('HTTP', r.status, r.url, r.text(), flush=True)
                        if r.status >= 400 and '/api/' in r.url else None)
                base = f'http://127.0.0.1:{app.PORT}'
                page.goto(base + '/edit?id=1_1&slide=10')
                frame = page.frame_locator('#deck-frame')
                frame.locator('section.is-current h2').wait_for()
                page.locator('#codex-open').click()
                page.locator('#codex-prompt').fill(PROMPT)
                page.locator('#codex-send').click()
                print('Sent', 'real Codex' if args.real else 'fixture', flush=True)
                deadline = time.monotonic() + (940 if args.real else 60)
                while time.monotonic() < deadline:
                    jobs = app.EDIT_JOBS.list('1_1')
                    if jobs and jobs[0]['state'] == 'error':
                        folder = app.EDIT_JOBS.folder(jobs[0]['id'])
                        if (folder / 'response.txt').exists():
                            log = ROOT / '.studio-work' / 'logs' / 'codex-check-real-response.txt'
                            log.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(folder / 'response.txt', log)
                            print('Response saved:', log, flush=True)
                        raise AssertionError(jobs[0]['message'])
                    if jobs and jobs[0]['state'] == 'ready':
                        break
                    page.wait_for_timeout(2000)
                else:
                    raise AssertionError('Codex timeout')
                page.locator('#codex-preview-bar').wait_for(state='visible', timeout=20000)
                assert page.locator('#slide-select option').count() == original_count + 1
                assert page.locator('#slide-select').input_value() == '11'
                frame.locator('section.is-current svg').first.wait_for()
                tabs = frame.locator('section.is-current .phase-tabs button')
                assert tabs.count() == 2, 'Expected two mode tabs'
                tabs.nth(1).click()
                assert tabs.nth(1).get_attribute('aria-current') == 'step'
                tabs.nth(0).click()
                page.locator('#codex-apply').click()
                page.locator('#codex-preview-bar').wait_for(state='hidden')
                page.reload()
                frame = page.frame_locator('#deck-frame')
                frame.locator('section.is-current').wait_for()
                assert page.locator('#slide-select option').count() == original_count + 1
                page.locator('#slide-select').select_option('11')
                frame.locator('section.is-current .phase-tabs button').nth(1).click()
                assert not errors, errors
                print('Apply, reload, modes passed', flush=True)
                if not args.real:
                    # Preserve a manual image and rebase an unrelated edit made after submission.
                    page.locator('#slide-select').select_option('10')
                    page.locator('#add-image').click()
                    page.locator('#file-input').set_input_files(image_file())
                    page.wait_for_function("document.querySelector('#save-state').textContent.includes('несохранённые')")
                    page.locator('#codex-open').click()
                    page.locator('#codex-prompt').fill('FAIL test')
                    page.locator('#codex-send').click()
                    page.locator('#codex-save-send').click()
                    page.wait_for_function("document.querySelector('#save-state').textContent==='Сохранено'")
                    page.wait_for_function("!document.querySelector('#codex-indicator').hidden")
                    page.wait_for_function("document.querySelector('#codex-indicator').hidden", timeout=15000)
                    failed = app.EDIT_JOBS.list('1_1')[0]
                    snapshot = app.EDIT_JOBS.folder(failed['id']) / 'base'
                    assert list((snapshot / 'assets').glob('*.png')), 'Uploaded image missing from snapshot'
                    page.locator('#codex-open').click()
                    assert page.locator('#codex-prompt').input_value() == 'FAIL test'
                    page.locator('#codex-prompt').fill(PROMPT)
                    page.locator('#codex-send').click()
                    page.locator('#codex-preview-bar').wait_for(state='visible', timeout=20000)
                    page.locator('#codex-cancel').click()
                    page.locator('#codex-preview-bar').wait_for(state='hidden')
                    page.reload()
                    frame = page.frame_locator('#deck-frame')
                    frame.locator('section.is-current').wait_for()
                    assert page.locator('#slide-select option').count() == original_count + 1
                    assert any((storage.folder('1_1') / 'assets').glob('*.png'))
                    # Preserve a later manual edit when applying a non-conflicting draft.
                    page.locator('#codex-open').click()
                    page.locator('#codex-prompt').fill(PROMPT)
                    page.locator('#codex-send').click()
                    page.locator('#codex-preview-bar').wait_for(state='visible', timeout=20000)
                    page.locator('#codex-return').click()
                    page.locator('#codex-preview-bar').wait_for(state='hidden')
                    page.locator('#slide-select').select_option('2')
                    frame.locator('section.slide').nth(1).wait_for(state='visible')
                    title = frame.locator('section.is-current h2')
                    title.dblclick()
                    title.fill('Ручная правка после запуска')
                    page.locator('#save').click()
                    page.wait_for_function("document.querySelector('#save-state').textContent==='Сохранено'")
                    assert 'Ручная правка после запуска' in storage.read('1_1'), 'Manual save failed'
                    page.locator('#codex-open').click()
                    page.locator('#codex-open-draft').click()
                    page.locator('#codex-preview-bar').wait_for(state='visible')
                    page.locator('#codex-apply').click()
                    page.locator('#codex-preview-bar').wait_for(state='hidden')
                    assert 'Ручная правка после запуска' in storage.read('1_1'), 'Manual edit lost on apply'
                    page.locator('#slide-select').select_option('2')
                    frame.get_by_role('heading', name='Ручная правка после запуска').wait_for(state='visible')
                    assert frame.locator('section.is-current h2').inner_text() == 'Ручная правка после запуска'
                    assert page.locator('#slide-select option').count() == original_count + 2
                    print('Failure, retained prompt, save-before-send, cancellation and image passed', flush=True)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

"""Replay a saved metal-weights Codex response on a temporary browser copy."""
import argparse
import json
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.test-deps'))
from playwright.sync_api import sync_playwright
import app
from services.codex_edits import EditJobs, copy_deck, digest
from services.presentation_storage import Storage


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('job_id')
    args = parser.parse_args()
    if len(args.job_id) != 32 or any(c not in '0123456789abcdef' for c in args.job_id):
        parser.error('Invalid job ID')
    jobdir = ROOT / '.studio-work' / 'edit-jobs' / args.job_id
    original = json.loads((jobdir / 'job.json').read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='.replay-', dir=ROOT) as temp:
        storage = Storage(Path(temp))
        copy_deck(jobdir / 'base', storage.folder(original['lecture']))
        app.STORAGE = storage
        app.EDIT_JOBS = EditJobs(ROOT, storage, app.MUTATION_LOCK)
        with patch('services.codex_edits.threading.Thread.start'):
            job = app.EDIT_JOBS.start(original['lecture'], digest(storage.read(original['lecture'])),
                                      original['slide'], original['prompt'])
        app.EDIT_JOBS.finish(job['id'], (jobdir / 'response.txt').read_text(encoding='utf-8'))
        app.PORT = 8791
        server = ThreadingHTTPServer(('127.0.0.1', app.PORT), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', headless=True)
                page = browser.new_page(viewport={'width': 1536, 'height': 864})
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{app.PORT}/edit?id={original['lecture']}&slide={original['slideNumber']}")
                page.locator('#codex-preview-bar').wait_for(state='visible', timeout=20000)
                frame = page.frame_locator('#deck-frame')
                frame.locator('#metal-weights-demo.is-current').wait_for(timeout=8000)
                frame.locator('.mw-actions button[data-go-step="1"]').click()
                assert frame.locator('#mw-score').text_content() == '0,40'
                frame.locator('.mw-actions button[data-go-step="2"]').click()
                frame.locator('.mw-actions button[data-go-step="3"]').click()
                assert frame.locator('#mw-score').text_content() == '0,65'
                frame.locator('[data-mw-mode="apply"]').click()
                frame.locator('.mw-actions button[data-go-step="5"]').click()
                assert frame.locator('#mw-score').text_content() == '0,52'
                frame.locator('[data-mw-repeat]').click()
                assert frame.locator('#metal-weights-demo').get_attribute('data-current-step') == '0'
                frame.locator('[data-mw-mode="apply"]').click()
                frame.locator('.mw-actions button[data-go-step="5"]').click()
                assert frame.locator('#mw-score').text_content() == '0,52'
                page.locator('#next').click()
                frame.locator('section.is-current:not(#metal-weights-demo)').wait_for()
                page.locator('#prev').click()
                frame.locator('#metal-weights-demo.is-current').wait_for()
                page.wait_for_function("!document.querySelector('#codex-apply').disabled", timeout=15000)
                page.locator('#codex-apply').click()
                page.locator('#codex-preview-bar').wait_for(state='hidden')
                page.reload()
                assert 'metal-weights-demo' in storage.read(original['lecture'])
                assert not errors, errors
                print('Saved response: 0.40, 0.65, 0.52, repeat, apply and reload passed')
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

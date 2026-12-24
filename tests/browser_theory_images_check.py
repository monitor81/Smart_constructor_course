"""Verify theory images in Edge on a temporary lecture copy."""
import argparse
from io import BytesIO
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image
from playwright.sync_api import sync_playwright
import app
from services import images
from services.presentation_storage import Storage
from services.theory import Theory


def image_file(name, color):
    buffer = BytesIO()
    Image.new('RGB', (480, 240), color).save(buffer, 'PNG')
    return {'name': name, 'mimeType': 'image/png', 'buffer': buffer.getvalue()}


def seed_copy(theory, copy_existing):
    if not copy_existing:
        theory.save_document('1_1', '<h1>Проверка</h1><p>Текст лекции</p>', 0)
        return
    database = ROOT / '.studio-work/theory/studio.sqlite3'
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        row = db.execute('SELECT html FROM documents WHERE lecture=?', ('1_1',)).fetchone()
    if not row:
        raise RuntimeError('No saved lecture 1.1 to copy')
    source = database.parent / 'lectures/1_1'
    if source.is_dir():
        shutil.copytree(source, theory.folder('1_1'), dirs_exist_ok=True)
    theory.save_document('1_1', row[0], 0)


def choose(page, files, replacement=False):
    button = '#image-replace' if replacement else '#format-image'
    with page.expect_file_chooser() as chooser:
        page.locator(button).click()
    chooser.value.set_files(files)


def saved(page):
    page.get_by_text('Сохранено', exact=True).wait_for(timeout=30000)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--copy-existing', action='store_true')
    parser.add_argument('--pdf-dir')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        root = Path(temp)
        app.STORAGE = Storage(root)
        app.THEORY = Theory(root, 'browser-images-test')
        seed_copy(app.THEORY, args.copy_existing)
        server = app.StudioHTTPServer(('127.0.0.1', 0), app.Handler)
        app.PORT = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        release = threading.Event()
        original_validate = images.validate
        bad = b'not an image'

        def delayed_validate(raw):
            if not release.wait(20):
                raise ValueError('Тестовая загрузка прервана')
            if raw == bad:
                raise ValueError('Тестовый сбой загрузки')
            return original_validate(raw)

        try:
            with patch.object(images, 'validate', delayed_validate), sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                    headless=True)
                page = browser.new_page(viewport={'width': 1440, 'height': 900}, accept_downloads=True)
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                base = f'http://127.0.0.1:{app.PORT}/theory?id=1_1'
                page.goto(base)
                page.locator('#theory-content h1').first.wait_for()
                initial_images = page.locator('#theory-content img').count()
                page.locator('#theory-content').click(position={'x': 20, 'y': 20})
                page.keyboard.press('Control+End')
                page.keyboard.press('Enter')
                page.keyboard.insert_text('Ручная правка перед загрузкой')
                files = [image_file('red.png', 'red'), image_file('green.png', 'green'),
                         image_file('blue.png', 'blue')]
                for file in files:
                    choose(page, file)
                page.locator('#theory-save').click()
                page.get_by_text('Загрузка изображений…', exact=True).wait_for()
                release.set()
                saved(page)
                page.reload()
                page.locator('#theory-content h1').first.wait_for()
                page.wait_for_function(
                    '(n) => document.querySelectorAll("#theory-content img").length === n && '
                    'Array.from(document.querySelectorAll("#theory-content img")).every(i => i.complete && i.naturalWidth > 0)',
                    arg=initial_images + 3)
                figures = page.locator('#theory-content figure:has(img)')
                first, second = figures.nth(initial_images), figures.nth(initial_images + 1)
                first.locator('img').drag_to(second.locator('img'))
                row = page.locator('#theory-content .image-row').last
                row.locator('figure').nth(1).wait_for()
                row.locator('figure').first.locator('img').click()
                page.locator('#image-width').fill('75')
                page.locator('#image-caption').fill('Первая подпись')
                page.locator('#image-alt').fill('Первая схема')
                row.locator('figure').nth(1).locator('img').click()
                page.locator('#image-width').fill('75')
                page.locator('#image-caption').fill('Вторая подпись')
                page.locator('#image-replace').wait_for()
                replacement = image_file('replacement.png', 'yellow')
                choose(page, replacement, replacement=True)
                page.locator('#theory-save').click()
                saved(page)
                page.reload()
                row = page.locator('#theory-content .image-row').last
                row.locator('figure').nth(1).wait_for()
                assert row.locator('figcaption').all_text_contents() == ['Первая подпись', 'Вторая подпись']
                assert row.locator('img').evaluate_all('(imgs) => imgs.map(i => i.style.width)') == ['75%', '75%']
                ref = row.locator('img').nth(1).get_attribute('src')
                asset = ref.split('/theory-media/1_1/', 1)[1]
                assert (app.THEORY.folder('1_1') / asset).read_bytes() == replacement['buffer']
                document = app.THEORY.document('1_1')
                assert '/theory-media/' not in document['html'] and 'blob:' not in document['html']
                assert len(re.findall(r'src="assets/', document['html'])) == initial_images + 3
                with page.expect_download(timeout=60000) as downloaded:
                    page.locator('#theory-pdf').click()
                pdf = downloaded.value
                assert Path(pdf.path()).read_bytes().startswith(b'%PDF-')
                if args.pdf_dir:
                    output = Path(args.pdf_dir)
                    output.mkdir(parents=True, exist_ok=True)
                    pdf.save_as(output / 'theory-images.pdf')

                release.clear()
                page.locator('#theory-content').click(position={'x': 20, 'y': 20})
                page.keyboard.press('Control+End')
                page.keyboard.press('Enter')
                page.keyboard.insert_text('Правка при сбое загрузки')
                choose(page, [image_file('valid.png', 'purple'),
                              {'name': 'broken.png', 'mimeType': 'image/png', 'buffer': bad}])
                page.locator('#theory-save').click()
                page.get_by_text('Загрузка изображений…', exact=True).wait_for()
                release.set()
                page.locator('#theory-save-state').get_by_text('broken.png', exact=False).wait_for()
                assert 'Правка при сбое загрузки' in page.locator('#theory-content').inner_text()
                assert app.THEORY.document('1_1')['revision'] == document['revision']
                other = browser.new_page()
                other.goto(base)
                other.locator('#theory-content h1').first.wait_for()
                assert 'Правка при сбое загрузки' not in other.locator('#theory-content').inner_text()
                other.close()
                page.locator('#theory-content .upload-failed').click()
                choose(page, image_file('retry.png', 'orange'), replacement=True)
                page.locator('#theory-save').click()
                saved(page)
                page.reload()
                page.get_by_text('Правка при сбое загрузки', exact=True).wait_for()
                assert page.locator('#theory-content img').count() == initial_images + 5
                assert not errors, errors
                browser.close()
                print('Browser: rapid uploads, immediate save, drag into row, sizes, captions, replacement, reload, PDF, failure and retry passed')
        finally:
            release.set()
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

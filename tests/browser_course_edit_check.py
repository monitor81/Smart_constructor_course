"""Exercise the course editor in Edge against an isolated copy of the project data."""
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
from playwright.sync_api import sync_playwright
import app
from services import course_map
from services.presentation_generator import Generator
from services.presentation_storage import Storage
from services.theory import Theory

EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'


def seed(root):
    (root / 'docs').mkdir()
    app.COURSE = root / 'docs' / 'Карта_курса.md'
    shutil.copyfile(ROOT / 'docs' / 'Карта_курса.md', app.COURSE)
    app.STORAGE = Storage(root)
    app.GENERATOR = Generator(root, app.STORAGE)
    app.THEORY = Theory(root, 'course-editor-browser-test')
    shutil.copytree(ROOT / 'presentations' / 'lecture_2_1', app.STORAGE.folder('2_1'))
    db_path = ROOT / '.studio-work' / 'theory' / 'studio.sqlite3'
    with sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True) as db:
        html = db.execute('SELECT html FROM documents WHERE lecture=?', ('1_1',)).fetchone()[0]
    assets = db_path.parent / 'lectures' / '1_1'
    for key in ('1_1', '2_1'):
        shutil.copytree(assets, app.THEORY.folder(key), dirs_exist_ok=True)
        app.THEORY.save_document(key, html, 0)


def open_topic(page, number):
    topic = page.locator(f'details.map-topic[data-key="t{number}"]')
    if not topic.evaluate('(d) => d.open'):
        topic.locator(':scope > summary').click()
    return topic


def open_lecture(topic, ident):
    card = topic.locator(f'details.map-lecture-card[data-key="l{ident}"]')
    if not card.evaluate('(d) => d.open'):
        card.locator(':scope > summary').click()
    return card


def open_section(card, title):
    section = card.locator('details.map-section').filter(has=card.page.locator('summary', has_text=title)).first
    if not section.evaluate('(d) => d.open'):
        section.locator(':scope > summary').click()
    return section


def enter(page):
    page.locator('#course-edit').click()
    page.locator('#course-editor').wait_for(state='visible')


def save(page):
    page.locator('#course-save').click()
    page.get_by_text('Карта сохранена', exact=True).wait_for(timeout=30000)


def main():
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        root = Path(temp)
        seed(root)
        original = app.COURSE.read_bytes()
        deck = app.STORAGE.read('2_1')
        theory = app.THEORY.document('2_1')
        server = app.StudioHTTPServer(('127.0.0.1', 0), app.Handler)
        app.PORT = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{app.PORT}'
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=EDGE, headless=True)
                page = browser.new_page(viewport={'width': 1440, 'height': 900}, accept_downloads=True)
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.on('dialog', lambda dialog: dialog.accept())
                page.goto(base)
                enter(page)
                card = open_lecture(open_topic(page, 2), '2_1')
                card.locator('[data-map-prop="lectureTitle"]').fill('Обновлённая лекция 2.1')
                section = open_section(card, 'Содержание и объяснения')
                body = 'Проверка генератора $x^2$.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |'
                section.locator('textarea').fill(body)
                card.locator('[data-map-action="addSection"]').click()
                open_section(card, 'Новый раздел')
                section = card.locator('details.map-section').last
                section.locator('[data-map-prop="sectionTitle"]').fill('Примечание преподавателя')
                section.locator('textarea').fill('Дополнительный материал')
                save(page)
                first_archive = list((root / 'docs/archive/course-map').glob('*.md'))
                assert len(first_archive) == 1 and first_archive[0].read_bytes() == original
                assert 'Обновлённая лекция 2.1' in app.COURSE.read_text(encoding='utf-8')
                page.reload()
                page.get_by_text('Обновлённая лекция 2.1', exact=True).wait_for()
                # The existing generation endpoint must receive the current map content.
                with patch.object(app.GENERATOR, 'start') as start:
                    row_menu = page.locator('[data-action="menu"][data-id="2_1"]')
                    row_menu.click()
                    page.locator('[data-action="regenerate"][data-id="2_1"]').click()
                    with page.expect_response(lambda r: r.url.endswith('/api/decks/2_1/generate')) as response:
                        page.locator('#dialog-confirm').click()
                    assert response.value.status == 202
                    assert start.call_count == 1
                    assert body in start.call_args.args[0]['markdown']
                enter(page)
                card = open_lecture(open_topic(page, 2), '2_1')
                section = open_section(card, 'Примечание преподавателя')
                section.locator('.map-menu > summary').click()
                section.locator('[data-map-action="deleteSection"]').click()
                card.locator('.map-menu > summary').first.click()
                card.locator('[data-map-destination]').select_option('3')
                card.locator('[data-map-action="moveTopic"]').click()
                save(page)
                assert app.STORAGE.read('2_1') == deck
                assert app.THEORY.document('2_1') == theory
                other = browser.new_page()
                other.goto(base + '/edit?id=2_1')
                other.locator('#deck-title').get_by_text('Обновлённая лекция 2.1').wait_for()
                other.goto(base + '/theory?id=2_1')
                other.locator('#theory-content img').first.wait_for()
                other.close()
                enter(page)
                topic = open_topic(page, 2)
                topic.locator('[data-map-action="addLecture"]').click()
                new_card = open_lecture(open_topic(page, 2), '2_3')
                new_card.locator('[data-map-prop="lectureTitle"]').fill('Временная лекция')
                for section in new_card.locator('details.map-section').all():
                    section.locator(':scope > summary').click()
                    section.locator('textarea').fill('Учебный текст')
                save(page)
                enter(page)
                card = open_lecture(open_topic(page, 2), '2_3')
                card.locator('.map-menu > summary').first.click()
                card.locator('[data-map-action="deleteLecture"]').click()
                save(page)
                assert '2_3' in course_map.snapshot(app.COURSE)['reserved']['lectures']
                assert app.STORAGE.read('2_1') == deck
                enter(page)
                page.locator('[data-map-action="addTopic"]').click()
                topic = open_topic(page, 9)
                topic.locator('[data-map-prop="topicTitle"]').fill('Временная тема')
                save(page)
                enter(page)
                topic = open_topic(page, 9)
                topic.locator('.map-menu > summary').first.click()
                topic.locator('[data-map-action="deleteTopic"]').click()
                save(page)
                # Cancel leaves the file untouched.
                before = app.COURSE.read_bytes()
                enter(page)
                page.locator('[data-map-prop="courseTitle"]').fill('Отменённое название')
                page.locator('#course-cancel').click()
                assert app.COURSE.read_bytes() == before
                # An external edit conflicts, and the typed text remains in the form.
                enter(page)
                page.locator('[data-map-prop="courseTitle"]').fill('Несохранённое название')
                app.COURSE.write_bytes(before + b'\n<!-- external edit -->\n')
                page.locator('#course-save').click()
                page.locator('#course-edit-status').get_by_text('Карта изменилась', exact=False).wait_for()
                assert page.locator('[data-map-prop="courseTitle"]').input_value() == 'Несохранённое название'
                page.locator('#course-cancel').click()
                # A failed archive prevents replacement and keeps the editor open.
                enter(page)
                before = app.COURSE.read_bytes()
                page.locator('[data-map-prop="courseTitle"]').fill('Не удалось записать')
                with patch.object(course_map, 'archive_copy', side_effect=OSError('Нет доступа к архиву')):
                    page.locator('#course-save').click()
                    page.locator('#course-edit-status').get_by_text('Нет доступа к архиву', exact=False).wait_for()
                assert page.locator('[data-map-prop="courseTitle"]').input_value() == 'Не удалось записать'
                assert app.COURSE.read_bytes() == before
                page.locator('#course-cancel').click()
                page.goto(base + '/theory?id=1_1')
                page.locator('#theory-content img').first.wait_for()
                assert re.search(r'\$[^$]+\$', app.THEORY.document('1_1')['html'])
                page.locator('#theory-content').click(position={'x': 20, 'y': 20})
                page.keyboard.press('Control+End')
                page.keyboard.press('Enter')
                page.keyboard.insert_text('Проверка редактора после изменения карты')
                with page.expect_response(lambda r: r.url.endswith('/api/theory/1_1/save')) as response:
                    page.locator('#theory-save').click()
                assert response.value.ok
                assert 'Проверка редактора после изменения карты' in app.THEORY.document('1_1')['html']
                page.reload()
                page.locator('#theory-content').get_by_text('Проверка редактора после изменения карты').wait_for()
                assert page.locator('#theory-content img').count() == 2
                assert re.search(r'\$[^$]+\$', app.THEORY.document('1_1')['html'])
                with page.expect_download(timeout=90000) as download:
                    page.locator('#theory-pdf').click()
                assert Path(download.value.path()).read_bytes().startswith(b'%PDF-')
                assert not errors, errors
                browser.close()
                print('Edge: edit, archive, reload, fake generation, move, materials, add/delete, cancel, conflict, failed save and PDF passed')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == '__main__':
    main()

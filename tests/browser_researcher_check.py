"""Exercise the researcher in Edge with local source and model doubles."""
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright
from PIL import Image
import app
from services.researcher import Researcher
from services.presentation_storage import Storage
from services.presentation_generator import Generator
from research_fixture import fixture

EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'


def wait_run(page, status):
    page.locator('#research-report').get_by_text(status, exact=False).first.wait_for(timeout=30000)


def start(page, model, mode='course', budget='150000', scope='selected'):
    page.locator('#research-mode').select_option(mode)
    if mode == 'course':
        page.locator('#research-scope').select_option(scope)
        if scope == 'selected':
            page.locator('#topic-list input[value="1"]').check()
    else:
        page.locator('#research-lecture').select_option('1_1')
    page.locator('#research-budget').fill(budget)
    page.locator('#research-model').select_option(model)
    with page.expect_response(lambda r: r.url.endswith('/api/researcher/runs') and r.request.method == 'POST') as response:
        page.locator('#research-start').click()
    key = response.value.json()['id']
    page.wait_for_function('(id) => activeReport === id', arg=key)
    page.locator('#research-report').get_by_text('Отчёт проверки').wait_for()
    return key


def main():
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        root = Path(temp)
        r, theory, course, models, calls = fixture(root)
        theory_settings = [(m['id'], m['generated']) for m in theory.models()]
        app.COURSE, app.THEORY, app.RESEARCHER = course, theory, r
        r.mutation_lock = app.MUTATION_LOCK
        app.STORAGE = Storage(root)
        app.GENERATOR = Generator(root, app.STORAGE)
        shutil.copytree(ROOT / 'presentations/lecture_1_1', app.STORAGE.folder('1_1'))
        doc = theory.document('1_1')
        asset = 'assets/' + 'a' * 32 + '.png'
        image = theory.folder('1_1') / asset
        image.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (160, 90), 'blue').save(image)
        theory.save_document('1_1', doc['html'] + '<figure><img src="' + asset + '"></figure>', doc['revision'])
        server = app.StudioHTTPServer(('127.0.0.1', 0), app.Handler)
        app.PORT = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{app.PORT}'
        release, entered = threading.Event(), threading.Event()
        original = r.transport
        def delayed(*args):
            entered.set()
            if not release.wait(60):
                raise TimeoutError('test timeout')
            return original(*args)
        r.transport = delayed
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=EDGE, headless=True)
                page = browser.new_page(viewport={'width': 1400, 'height': 900}, accept_downloads=True)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.goto(base + '/researcher')
                page.locator('#research-model option[value="' + models[0] + '"]').wait_for(state='attached')
                assert calls == {'model': [], 'fetch': [], 'search': []}
                page.locator('#research-scope').select_option('selected')
                page.locator('#research-model').select_option(models[1])
                assert page.locator('#research-start').is_disabled()
                start(page, models[1])
                assert entered.wait(10)
                # Other editors and PDF remain available while research is waiting.
                other = browser.new_page()
                other.goto(base)
                other.locator('#course-edit').click()
                other.locator('[data-map-prop="courseTitle"]').fill('Курс во время проверки')
                other.locator('#course-save').click()
                other.get_by_text('Карта сохранена', exact=True).wait_for()
                other.goto(base + '/view?id=1_1')
                other.locator('#slide-select option').first.wait_for(state='attached')
                other.goto(base + '/theory?id=1_1')
                other.locator('#theory-content img').first.wait_for()
                other.locator('#theory-content p').first.fill('Модель поддерживает 64 единицы. Вторая фраза изменена вручную.')
                other.locator('#theory-save').click()
                other.get_by_text('Сохранено', exact=True).wait_for()
                other.close()
                # Download in the separate theory tab while the worker remains blocked.
                pdf_page = browser.new_page(accept_downloads=True)
                pdf_page.goto(base + '/theory?id=1_1')
                pdf_page.locator('#theory-content img').first.wait_for()
                with pdf_page.expect_download(timeout=90000) as pdf:
                    pdf_page.locator('#theory-pdf').click()
                assert Path(pdf.value.path()).read_bytes().startswith(b'%PDF-')
                pdf_page.close()
                release.set()
                wait_run(page, 'Завершено')
                assert calls['model'] and all(c['model'] == 'model-b' for c in calls['model'])
                assert 'СЕКРЕТ ТЕМЫ 2' not in str(calls['model'])
                assert all('blocked.example' not in url and 'unknown.example' not in url for url in calls['fetch'])
                old_prompt = calls['model'][0]['messages'][0]['content']
                r.transport = original
                calls['model'].clear()
                start(page, models[1], scope='all')
                wait_run(page, 'Завершено')
                contexts = [__import__('json').loads(c['messages'][1]['content']) for c in calls['model']]
                assert {c['lecture'] for c in contexts} == {'1.1', '2.1'}
                rules = r.rules / 'SKILL.md'
                rules.write_text(rules.read_text(encoding='utf-8') + '\n## Проверка редакции\nНОВЫЙ МАРКЕР\n', encoding='utf-8')
                r.transport = original
                calls['model'].clear()
                start(page, models[0], mode='lecture')
                wait_run(page, 'Завершено')
                assert calls['model'][0]['model'] == 'model-a'
                assert [(m['id'], m['generated']) for m in theory.models()] == theory_settings
                assert 'НОВЫЙ МАРКЕР' in calls['model'][0]['messages'][0]['content']
                assert old_prompt != calls['model'][0]['messages'][0]['content']
                report_id = page.locator('#research-history [data-run]').first.get_attribute('data-run')
                other = browser.new_page()
                other.goto(base + '/theory?id=1_1')
                other.locator('#theory-content p').first.fill('Модель поддерживает 64 единицы. Вторая фраза уточнена вручную.')
                with other.expect_response(lambda r: r.url.endswith('/api/theory/1_1/save')) as saved:
                    other.locator('#theory-save').click()
                assert saved.value.ok
                other.close()
                card = page.locator('.research-finding').first
                card.locator('details > summary').click()
                card.locator('[data-part]').nth(1).uncheck()
                card.locator('[data-decision="accept"]').click()
                page.get_by_text('Объединено с ручными изменениями', exact=True).wait_for()
                page.locator('#review-confirm').click()
                page.get_by_text('Применено частично', exact=False).first.wait_for()
                # Change the same text targeted by the remaining proposal.
                other = browser.new_page()
                other.goto(base + '/theory?id=1_1')
                other.locator('#theory-content p').nth(1).fill('Справка для преподавателей.')
                with other.expect_response(lambda r: r.url.endswith('/api/theory/1_1/save')) as saved:
                    other.locator('#theory-save').click()
                assert saved.value.ok
                other.close()
                card = page.locator('.research-finding').first
                card.locator('[data-decision="accept"]').click()
                page.get_by_text('Выберите точное место и составьте итоговый текст.').wait_for()
                page.locator('#review-close').click()
                with page.expect_response(lambda r: r.url.endswith('/decision')) as rejected:
                    card.locator('[data-decision="reject"]').click()
                assert rejected.value.ok
                card.locator('label').filter(has_text='Отклонено').wait_for(state='attached')
                assert '128 единиц' in theory.document('1_1')['html']
                assert 'уточнена вручную' in theory.document('1_1')['html']
                assert 'Справка для преподавателей.' in theory.document('1_1')['html']
                # Edit and approve a separate map recommendation.
                r.transport = original
                start(page, models[0], scope='selected')
                wait_run(page, 'Завершено')
                map_card = page.locator('.research-finding').filter(has_text='Карта').first
                map_card.locator('[data-decision="edit"]').click()
                page.locator('[data-edit]').first.fill('Модель поддерживает 256 единиц.')
                page.locator('#review-confirm').click()
                page.get_by_text('Готово к применению', exact=True).first.wait_for()
                page.locator('#review-confirm').click()
                page.locator('#research-review').wait_for(state='hidden')
                assert '256 единиц' in course.read_text(encoding='utf-8')
                # Low budget never sends a model request.
                calls['model'].clear()
                start(page, models[0], mode='lecture', budget='1')
                wait_run(page, 'Остановлено по лимиту')
                assert not calls['model']
                def missing(*args):
                    code, response = original(*args)
                    response.pop('usage')
                    return code, response
                r.transport = missing
                start(page, models[0], mode='lecture')
                wait_run(page, 'Завершено')
                full_id = start(page, models[0], scope='all')
                wait_run(page, 'Завершено')
                reserve = r.load(full_id)['budget']['calls'][0]['reserve']
                calls['model'].clear()
                partial_id = start(page, models[0], scope='all', budget=str(reserve + 10))
                wait_run(page, 'Остановлено по лимиту')
                assert len(calls['model']) == 1
                assert any(c['status'] == 'Не проверено из-за лимита' for c in r.load(partial_id)['coverage'])
                def timeout(*args):
                    raise TimeoutError('test after send')
                r.transport = timeout
                start(page, models[0], mode='lecture')
                wait_run(page, 'Ошибка')
                other = browser.new_page()
                other.goto(base + '/theory?id=1_1')
                other.locator('#theory-content img').first.wait_for()
                other.close()
                app.RESEARCHER = Researcher(root, theory, course, app.MUTATION_LOCK)
                page.reload()
                page.locator('[data-run="' + report_id + '"]').click()
                page.get_by_text('Применено частично', exact=False).first.wait_for()
                page.locator('[data-run="' + partial_id + '"]').click()
                wait_run(page, 'Остановлено по лимиту')
                assert not errors, errors
                browser.close()
                print('Edge researcher: manual runs, scopes, models, instructions, sources, budgets, review, persistence, editors and PDF passed')
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == '__main__':
    main()

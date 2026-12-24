"""Check sticky tools, image frames and real PDF export on a lecture copy."""
import argparse
from io import BytesIO
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright
import app
from services import theory_pdf
from services.presentation_storage import Storage
from services.theory import Theory
from tests.browser_theory_images_check import choose, saved, seed_copy


def image_file(name, size, color):
    buffer = BytesIO()
    image = Image.new('RGB', size, color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((4, 4, size[0] - 5, size[1] - 5), outline='black', width=8)
    radius = min(size) // 5
    x, y = size[0] // 2, size[1] // 2
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill='white', outline='black', width=5)
    image.save(buffer, 'PNG')
    return {'name': name, 'mimeType': 'image/png', 'buffer': buffer.getvalue()}


def formula_fixture():
    return (r'<h2>Проверка формул</h2>'
            r'<p>Фраза для форматирования в конце лекции</p>'
            r'<p>Индексы $x_1, x_2, x_3$ и степень $w_i^2$.</p>'
            r'<p>$$y = \sum_{i=1}^{n} w_i x_i$$</p>'
            r'<p>Исправляемая формула $\frac{a+b}{c}$</p>'
            r'<p>Цена $20 и \$40. Код <code>$x_1$ \frac{a}{b}</code>.</p>'
            r'<p>Некорректная $\frac{a}{$</p>'
            r'<ul><li>Список \(a+b\)</li></ul>'
            r'<table><tbody><tr><td>Ячейка \[\frac{1}{2}\]</td></tr></tbody></table>'
            r'<p>$$<br>y = x_1 + x_2<br>$$</p>')


def check_print(browser, theory):
    doc = theory.document('1_1')
    lecture = app.get_lecture('1_1')
    html = theory_pdf.printable(lecture, doc['html'], theory.folder('1_1'))
    page = browser.new_page()
    page.route('**/*', lambda route: theory_pdf.print_resource(route, html))
    page.emulate_media(media='print')
    page.goto(theory_pdf.PRINT_ORIGIN + '/', wait_until='load')
    warnings = page.evaluate('''async () => {
      TheoryLayout.apply(document.querySelector('main'));
      const warnings=renderTheoryMath();
      document.body.getBoundingClientRect(); await document.fonts.ready; return warnings;
    }''')
    assert any(r'\frac{a}{$' in w['source'] for w in warnings), warnings
    assert page.locator('.math-print .katex').count() >= 7
    assert page.locator('.math-print-display .katex').count() >= 3
    assert page.locator('code').filter(has_text='$x_1$').count() >= 1
    assert '$20' in page.locator('main').inner_text() and '$40' in page.locator('main').inner_text()
    assert page.evaluate("document.fonts.check('16px KaTeX_Main')")
    page.close()


def download_pdf(page, destination=None):
    with page.expect_download(timeout=90000) as downloaded:
        page.locator('#theory-pdf').click()
    pdf = downloaded.value
    assert Path(pdf.path()).read_bytes().startswith(b'%PDF-')
    if destination:
        pdf.save_as(destination)


def frame_sizes(row):
    return row.locator('.image-frame').evaluate_all(
        '''frames => frames.map(f => {
          const r=f.getBoundingClientRect();
          return [r.width,r.height,r.top,getComputedStyle(f.querySelector('img')).objectFit];
        })''')


def click_visible(page, selector):
    box = page.locator(selector).bounding_box()
    assert box and 0 <= box['y'] < page.viewport_size['height'], box
    page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pdf-dir')
    args = parser.parse_args()
    output = Path(args.pdf_dir) if args.pdf_dir else None
    if output:
        output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        root = Path(temp)
        app.STORAGE = Storage(root)
        app.THEORY = Theory(root, 'browser-layout-test')
        seed_copy(app.THEORY, True)
        doc = app.THEORY.document('1_1')
        app.THEORY.save_document('1_1', doc['html'] + formula_fixture(), doc['revision'])
        # Use the saved lecture's actual row and image for legacy copies.
        row_html = re.search(r'<div class="image-row">.*?</div>', doc['html'], re.S).group()
        single_html = re.search(r'<figure\b.*?</figure>', row_html, re.S).group()
        for lecture, row in [('2_1', False), ('2_2', True)]:
            folder = app.THEORY.folder(lecture) / 'assets'
            folder.mkdir()
            body = row_html if row else single_html
            refs = re.findall(r'src="(assets/[^"]+)"', body)
            for ref in refs:
                shutil.copy2(app.THEORY.folder('1_1') / ref, folder.parent / ref)
            app.THEORY.save_document(lecture, '<h1>Старый материал</h1>' + body, 0)
        server = app.StudioHTTPServer(('127.0.0.1', 0), app.Handler)
        app.PORT = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                    headless=True)
                page = browser.new_page(viewport={'width': 1400, 'height': 850}, accept_downloads=True)
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                base = f'http://127.0.0.1:{app.PORT}/theory?id='
                page.goto(base + '1_1')
                phrase = page.get_by_text('Фраза для форматирования в конце лекции', exact=True)
                phrase.click()
                page.keyboard.press('Home')
                page.keyboard.press('Shift+End')
                assert page.evaluate('getSelection().toString()') == 'Фраза для форматирования в конце лекции'
                before = page.evaluate('scrollY')
                assert page.locator('#format-tools').evaluate('(el) => el.getBoundingClientRect().top') >= 0
                click_visible(page, '[data-command="bold"]')
                after = page.evaluate('scrollY')
                assert abs(after - before) <= 2, (before, after)
                assert page.locator('#theory-content b, #theory-content strong').filter(
                    has_text='Фраза для форматирования в конце лекции').count() == 1
                page.once('dialog', lambda dialog: dialog.accept('https://example.org/lesson'))
                click_visible(page, '#format-link')
                after = page.evaluate('scrollY')
                assert abs(after - before) <= 2, (before, after)
                assert page.locator('#theory-content a[href="https://example.org/lesson"]').count() == 1
                page.locator('#theory-content').click(position={'x': 20, 'y': 20})
                page.keyboard.press('Control+End')
                original_rows = page.locator('#theory-content .image-row').count()
                choose(page, [image_file('wide.png', (900, 260), 'red'),
                              image_file('portrait.png', (260, 900), 'yellow')])
                figures = page.locator('#theory-content figure:has(img)')
                figures.nth(figures.count() - 1).locator('img').wait_for()
                figures.last.locator('img').click()
                page.locator('#image-row').click()
                assert page.locator('#theory-content .image-row').count() == original_rows + 1
                row = page.locator('#theory-content .image-row').last
                row.locator('figure').nth(1).wait_for()
                assert row.locator('img').evaluate_all('(imgs) => imgs.map(i => i.naturalWidth)') == [900, 260]
                row.locator('figure').first.locator('img').click()
                page.locator('#row-equalize').click()
                assert page.locator('#row-fit').input_value() == 'contain'
                page.locator('#row-width').fill('1200')
                page.locator('#row-width').press('Tab')
                assert int(page.locator('#row-width').input_value()) < 1200
                page.locator('#row-width').fill('260')
                page.locator('#row-height').fill('180')
                page.locator('#row-fit').select_option('contain')
                sizes = frame_sizes(row)
                assert len(sizes) == 2 and all(abs(sizes[0][i] - sizes[1][i]) < 1 for i in range(3)), sizes
                assert all(s[3] == 'contain' for s in sizes)
                page.locator('#image-caption').fill('Широкая схема')
                page.locator('#theory-save').click()
                saved(page)
                download_pdf(page, output / 'contain.pdf' if output else None)
                row = page.locator('#theory-content .image-row[data-frame-width]').last
                row.locator('figure').first.locator('img').click()
                page.locator('#row-fit').select_option('cover')
                sizes = frame_sizes(row)
                assert all(s[3] == 'cover' for s in sizes)
                page.locator('#theory-save').click()
                saved(page)
                page.reload()
                row = page.locator('#theory-content .image-row[data-frame-width]').last
                row.locator('.image-frame img').nth(1).wait_for()
                sizes = frame_sizes(row)
                assert all(abs(sizes[0][i] - sizes[1][i]) < 1 for i in range(3)), sizes
                assert all(s[3] == 'cover' for s in sizes)
                assert row.get_attribute('data-frame-width') == '260'
                assert row.get_attribute('data-frame-height') == '180'
                assert 'Широкая схема' in row.inner_text()
                check_print(browser, app.THEORY)
                download_pdf(page, output / 'before.pdf' if output else None)
                page.locator('#theory-notice').get_by_text('Некорректные формулы', exact=False).wait_for()
                p = page.locator('#theory-content p').filter(has_text='Исправляемая формула')
                p.fill(r'Исправляемая формула $\frac{a+b}{d}$')
                bad = page.locator('#theory-content p').filter(has_text='Некорректная')
                bad.fill(r'Исправленная формула $\frac{a}{b}$')
                page.locator('#theory-save').click()
                saved(page)
                page.reload()
                page.get_by_text(r'Исправляемая формула $\frac{a+b}{d}$', exact=True).wait_for()
                document = app.THEORY.document('1_1')
                assert r'$\frac{a+b}{d}$' in document['html']
                assert r'$\frac{a}{b}$' in document['html']
                download_pdf(page, output / 'after.pdf' if output else None)
                assert page.locator('#theory-notice').is_hidden()
                for lecture in ('2_1', '2_2'):
                    page.goto(base + lecture)
                    page.locator('#theory-content img').first.wait_for()
                    assert page.locator('#theory-content [data-frame-width]').count() == 0
                    download_pdf(page)
                assert not errors, errors
                browser.close()
                print('Browser: sticky formatting, selection, frame sizes and fit, reload, PDF, TeX warnings and legacy exports passed')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

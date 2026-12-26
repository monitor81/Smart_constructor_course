"""Run manually with Playwright and Edge against a disposable deck."""
from io import BytesIO
from pathlib import Path
import shutil
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.test-deps'))
from PIL import Image
from playwright.sync_api import sync_playwright, expect


def pixels(locator):
    return Image.open(BytesIO(locator.screenshot())).convert('RGB')


def check(browser, url, folder, number):
    expect.set_options(timeout=20000)
    def open_editor():
        page = browser.new_page(viewport={'width': 1536, 'height': 864})
        page.set_default_timeout(20000)
        page.goto(url)
        return page

    def heading():
        return page.frame_locator('#deck-frame').locator('section.is-current h2').first

    def visual():
        return page.frame_locator('#deck-frame').locator(
            'section.is-current .scene-layer:not(.phase-off) g[data-image-box]').first

    def card():
        return page.locator('.thumb-card').nth(number-1)

    def save():
        expect(page.locator('#save-state')).to_have_text('Есть несохранённые изменения')
        page.locator('#save').click()
        expect(page.locator('#save-state')).to_have_text('Сохранено')

    title = 'Проверка обновления заголовка'
    page = open_editor()
    visual().wait_for()
    card().locator('img').wait_for()
    before = pixels(card()).tobytes()
    heading().dblclick()
    heading().fill(title)
    heading().press('Tab')
    save()
    page.close()
    page = open_editor()
    expect(heading()).to_have_text(title)
    card().locator('img').wait_for()
    assert pixels(card()).tobytes() != before
    visual().click()
    page.locator('#replace-image').click()
    stream = BytesIO()
    Image.new('RGB', (160, 90), 'magenta').save(stream, 'PNG')
    page.locator('#file-input').set_input_files({'name':'test.png','mimeType':'image/png','buffer':stream.getvalue()})
    save()

    def compare(color):
        expect(heading()).to_have_text(title)
        expect(page.locator('.thumb').nth(number-1)).to_have_attribute('title', title)
        for loc in (visual().locator('image').first, card()):
            assert pixels(loc).tobytes().count(bytes(color)) > 40, str(loc)

    compare((255,0,255))
    page.close()
    page = open_editor()
    compare((255,0,255))
    page.reload()
    compare((255,0,255))
    href = visual().locator('image').first.get_attribute('href')
    path = (folder / href).resolve()
    assert folder in path.parents
    Image.new('RGB',(160,90),'cyan').save(path,'PNG')
    page.reload()
    compare((0,255,255))
    print('Title, image, reopen, reload, same filename OK')

    def order():
        return page.locator('.thumb').evaluate_all('(nodes)=>nodes.map(n=>n.dataset.slideId)')

    def check_order(ids):
        expect(page.locator('.thumb img')).to_have_count(len(ids), timeout=20000)
        assert order() == ids
        sections = page.frame_locator('#deck-frame').locator('#deck > section.slide')
        assert sections.evaluate_all('(nodes)=>nodes.map(n=>n.dataset.studioId)') == ids
        page.wait_for_function(
            "Array.from(document.querySelectorAll('.thumb img')).every(img=>img.naturalWidth>0)")

    ids = order()
    check_order(ids)
    buttons = page.locator('.thumb')
    buttons.nth(number-1).evaluate("node=>node.scrollIntoView({block:'center'})")
    buttons.nth(number-1).drag_to(buttons.nth(number))
    ids.insert(number, ids.pop(number-1))
    expect(buttons.nth(number)).to_have_attribute('data-slide-id',ids[number],timeout=15000)
    check_order(ids)
    buttons.nth(number).click()
    number += 1
    compare((0,255,255))
    page.locator('#add-slide').click()
    expect(buttons).to_have_count(len(ids)+1,timeout=15000)
    added = order()[-1]
    assert added and added not in ids
    check_order(ids+[added])
    page.locator('#delete-slide').click()
    check_order(ids)
    save()
    page.reload()
    check_order(ids)
    print('Move, add, delete, save and reload OK')
    page.close()


def main():
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        root = Path(temp)
        shutil.copy(ROOT/'app.py',root)
        for name in ('services','static','templates','scripts','skills','docs'):
            if (ROOT/name).exists():
                shutil.copytree(ROOT/name, root/name)
        sys.path.insert(0, str(root))
        import app
        folder = app.STORAGE.folder('1_1')
        shutil.copytree(ROOT/'presentations/lecture_1_1',folder,ignore=shutil.ignore_patterns('backup'))
        html = (folder/'index.html').read_text('utf8')
        number = html[:html.index('data-image-box')].count('<section')
        server = app.StudioHTTPServer(('127.0.0.1',0),app.Handler)
        app.PORT = server.server_address[1]
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel='msedge',headless=True)
                check(browser,f'http://127.0.0.1:{app.PORT}/edit?id=1_1&slide={number}',folder,number)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

"""Playwright checks against an isolated copy of the pilot."""
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import os
import shutil
import sys
import tempfile
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
if (ROOT/'.test-deps').exists():
    sys.path.insert(0,str(ROOT/'.test-deps'))
from playwright.sync_api import sync_playwright
from PIL import Image, ImageDraw
import app
from services.presentation_storage import Storage
from services.presentation_generator import Generator
import time

SHOTS=ROOT/'screenshots'
SHOTS.mkdir(exist_ok=True)


def contact_sheet():
    files=sorted(SHOTS.glob('slide-*.png'))
    sheet=Image.new('RGB',(1200,((len(files)+3)//4)*185),'#cdd4df')
    draw=ImageDraw.Draw(sheet)
    for i,path in enumerate(files):
        x,y=(i%4)*300,(i//4)*185
        image=Image.open(path)
        image.thumbnail((294,165))
        sheet.paste(image,(x,y))
        draw.text((x+4,y+166),path.stem,fill='black')
    sheet.save(SHOTS/'contact-sheet.png')


def image_bytes(fmt):
    image=Image.new('RGB',(360,220),'#dbe9f7')
    draw=ImageDraw.Draw(image)
    draw.ellipse((253,24,297,68),fill='#e8a34e')
    draw.polygon([(0,166),(100,54),(190,154),(248,80),(360,169),(360,220),(0,220)],fill='#789bc3')
    draw.polygon([(0,190),(110,119),(195,178),(280,125),(360,166),(360,220),(0,220)],fill='#456c9c')
    draw.polygon([(0,200),(98,180),(188,195),(270,163),(360,180),(360,220),(0,220)],fill='#24476e')
    b=BytesIO();image.save(b,fmt)
    return b.getvalue()


class FixtureGenerator(Generator):
    """Exercise UI job states without spending a Codex subscription request."""
    def _run(self, key_lecture, wishes):
        key=key_lecture['id']
        time.sleep(.4)
        with tempfile.TemporaryDirectory(dir=self.storage.root) as temp:
            source=Path(temp)
            shutil.copy2(ROOT/'presentations/lecture_1_1/index.html',source/'index.html')
            self.storage.install(key,source)
        with self.lock:
            self.jobs[key]={'state':'done'}


def main():
    with tempfile.TemporaryDirectory(prefix='.test-work-',dir=ROOT) as temp:
        storage=Storage(Path(temp))
        target=storage.folder('1_1')
        shutil.copytree(ROOT/'presentations/lecture_1_1',target,ignore=shutil.ignore_patterns('backup'))
        app.STORAGE=storage
        app.GENERATOR=FixtureGenerator(ROOT,storage)
        app.PORT=8788
        server=ThreadingHTTPServer(('127.0.0.1',app.PORT),app.Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as pw:
                executable=os.environ.get('STUDIO_BROWSER') or r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
                browser=pw.chromium.launch(executable_path=executable,headless=True)
                page=browser.new_page(viewport={'width':1536,'height':864},device_scale_factor=1)
                errors=[]
                page.on('pageerror',lambda e: errors.append(str(e)))
                page.on('response',lambda r: print('HTTP ERROR',r.status,r.url,r.text()) if r.status>=400 and '/api/' in r.url else None)
                base='http://127.0.0.1:8788'
                page.goto(base)
                assert page.request.post(base+'/api/decks/1_1/delete',data='{}').status==403
                page.get_by_text('Лекции курса').wait_for()
                page.locator('.lecture-row').first.wait_for()
                assert page.locator('.lecture-row').count()==13
                page.screenshot(path=str(SHOTS/'01-home.png'))
                page.locator('.lecture-toggle').first.click()
                assert page.get_by_text('Цель и результаты обучения').is_visible()
                page.screenshot(path=str(SHOTS/'02-course-detail.png'))
                page.locator('.lecture-toggle').first.click()
                for w,h in [(1366,768),(1920,1080)]:
                    page.set_viewport_size({'width':w,'height':h})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    page.screenshot(path=str(SHOTS/f'home-{w}.png'))
                page.set_viewport_size({'width':1536,'height':864})
                page.locator('[data-action=generate][data-id="2_1"]').click()
                page.locator('a[href="/view?id=2_1"]').wait_for(timeout=10000)
                page.locator('[data-action=menu][data-id="2_1"]').click()
                page.locator('[data-action=delete][data-id="2_1"]').click()
                page.locator('#dialog-confirm').click()
                page.wait_for_timeout(300)
                assert not storage.exists('2_1')
                page.goto(base+'/view?id=1_1')
                frame=page.frame_locator('#deck-frame')
                frame.locator('#deck').wait_for()
                page.wait_for_function("document.querySelector('#slide-select').options.length===26")
                page.screenshot(path=str(SHOTS/'03-viewer.png'))
                for i in range(1,27):
                    page.locator('#slide-select').select_option(str(i))
                    page.wait_for_timeout(180)
                    page.locator('.stage').screenshot(path=str(SHOTS/f'slide-{i:02d}.png'))
                contact_sheet()
                page.locator('#slide-select').select_option('7')
                frame.locator('section.is-current .quiz-choice').first.click()
                assert frame.locator('section.is-current .pilot-answer').evaluate('(el) => el.open')
                page.locator('#slide-select').select_option('12')
                frame.locator('section.is-current .phase-tabs button').nth(2).click()
                page.wait_for_timeout(150)
                page.locator('.stage').screenshot(path=str(SHOTS/'05-wolf-husky.png'))
                page.locator('#slide-select').select_option('18')
                frame.locator('section.is-current .phase-tabs button').nth(2).click()
                page.wait_for_timeout(150)
                page.locator('.stage').screenshot(path=str(SHOTS/'06-token-generation.png'))
                page.locator('#slide-select').select_option('12')
                page.wait_for_timeout(200)
                frame.locator('.phase-tabs button').nth(1).click()
                page.wait_for_timeout(100)
                page.locator('#full-btn').click()
                assert page.evaluate('!!document.fullscreenElement')
                page.evaluate('document.exitFullscreen()')
                page.locator('#edit-link').click()
                page.wait_for_url('**/edit?**')
                frame=page.frame_locator('#deck-frame')
                frame.locator('section.slide.is-current').wait_for()
                page.locator('#slide-select').select_option('2')
                page.wait_for_timeout(250)
                page.locator('#add-image').click()
                page.locator('#file-input').set_input_files({'name':'test.png','mimeType':'image/png','buffer':image_bytes('PNG')})
                page.wait_for_timeout(500)
                image=frame.locator('section.is-current img').last
                image.wait_for()
                assert image.evaluate('(el) => el.complete && el.naturalWidth > 0')
                image.click()
                page.wait_for_timeout(100)
                bounds=image.bounding_box()
                page.mouse.move(bounds['x']+bounds['width']/2,bounds['y']+bounds['height']/2)
                page.mouse.down();page.mouse.move(bounds['x']+bounds['width']/2+570,bounds['y']+bounds['height']/2+220,steps=8);page.mouse.up()
                handle=frame.locator('.studio-handle').nth(4).bounding_box()
                page.mouse.move(handle['x']+5,handle['y']+5);page.mouse.down()
                page.mouse.move(handle['x']+30,handle['y']+20,steps=5);page.mouse.up()
                page.screenshot(path=str(SHOTS/'04-editor-image.png'))
                heading=frame.locator('section.is-current h2')
                heading.dblclick()
                heading.fill('Изменённый заголовок')
                heading.press('Tab')
                page.locator('#add-text').click()
                page.wait_for_timeout(500)
                page.locator('#add-image').click()
                page.locator('#file-input').set_input_files({'name':'test.jpg','mimeType':'image/jpeg','buffer':image_bytes('JPEG')})
                page.wait_for_timeout(500)
                frame.locator('section.is-current img').last.click()
                page.locator('#prop-width').fill('400');page.locator('#prop-width').press('Tab')
                page.locator('#replace-image').click()
                page.locator('#file-input').set_input_files({'name':'replace.png','mimeType':'image/png','buffer':image_bytes('PNG')})
                page.wait_for_timeout(300)
                page.locator('#duplicate-slide').click()
                page.wait_for_function("document.querySelector('#slide-select').options.length===27",timeout=20000)
                assert page.locator('#slide-select option').count()==27
                page.locator('#delete-slide').click()
                page.wait_for_function("document.querySelector('#slide-select').options.length===26",timeout=20000)
                assert page.locator('#slide-select option').count()==26
                page.locator('#undo').click()
                page.wait_for_function("document.querySelector('#slide-select').options.length===27",timeout=20000)
                assert page.locator('#slide-select option').count()==27
                before=page.locator('#thumbs .thumb').evaluate_all('(els)=>els.map(e=>e.title)')
                page.locator('#thumbs .thumb').nth(2).drag_to(page.locator('#thumbs .thumb').nth(3))
                page.wait_for_function("(old)=>document.querySelectorAll('#thumbs .thumb')[3]?.title===old[2]",arg=before,timeout=20000)
                page.locator('#add-slide').click()
                page.wait_for_function("document.querySelector('#slide-select').options.length===28",timeout=20000)
                page.locator('#delete-slide').click()
                page.wait_for_function("document.querySelector('#slide-select').options.length===27",timeout=20000)
                page.locator('#save').click()
                page.wait_for_function("document.querySelector('#save-state').textContent==='Сохранено'",timeout=30000)
                page.locator('#back-link').click()
                page.wait_for_url('**/view?**')
                page.wait_for_timeout(300)
                page.locator('#slide-select').select_option('2')
                page.frame_locator('#deck-frame').locator('section.is-current h2').wait_for()
                assert page.frame_locator('#deck-frame').locator('section.is-current h2').inner_text()=='Изменённый заголовок'
                assert page.frame_locator('#deck-frame').locator('section.is-current img').evaluate_all(
                    "(els)=>els.some(e=>!!e.style.translate)")
                response=page.request.get(base+'/download/1_1')
                assert response.ok
                import zipfile
                archive=zipfile.ZipFile(BytesIO(response.body()))
                exported=Path(temp)/'export';archive.extractall(exported)
                offline=browser.new_page()
                offline.context.set_offline(True)
                offline.goto((exported/'index.html').as_uri())
                offline.locator('#next').click()
                assert offline.locator('section.is-current h2').inner_text()=='Изменённый заголовок'
                offline.locator('section.is-current img').first.wait_for()
                assert offline.locator('section.is-current img').first.evaluate('(el) => el.complete && el.naturalWidth > 0')
                offline.close()
                page.goto(base)
                page.locator('[data-action=menu]').first.click()
                page.locator('[data-action=delete]').click()
                page.locator('#dialog-confirm').click()
                page.wait_for_timeout(300)
                assert not storage.exists('1_1')
                assert not errors, errors
                browser.close()
                print('Browser checks passed; screenshots:',SHOTS)
        finally:
            server.shutdown();server.server_close()


if __name__=='__main__':
    main()

"""Verify course-table entry points and practice ownership in an isolated Edge session."""
from io import BytesIO
from pathlib import Path
import importlib
import json
import shutil
import sys
import tempfile
import threading
import zipfile
import xml.etree.ElementTree as ET

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'


def main():
    with tempfile.TemporaryDirectory(prefix='.test-work-', dir=ROOT) as temp:
        root = Path(temp)
        shutil.copy(ROOT/'app.py',root/'app.py')
        for folder in ('services','static','templates','skills','docs','scripts'):
            shutil.copytree(ROOT/folder,root/folder,ignore=shutil.ignore_patterns('__pycache__'))
        sys.path.insert(0,str(root))
        app = importlib.import_module('app')
        from assessment_fixture import model_content
        from research_fixture import MemoryCredentials
        from services import assessment_content as c
        app.THEORY.credentials = MemoryCredentials()
        model = app.THEORY.save_model({'base':'https://model.example/v1','model':'model-a','key':'fake'},
            transport=lambda *args: (200,{'data':[{'id':'model-a'}]}))
        for lid in ('1_1','2_1','2_2','3_1','3_2'):
            app.THEORY.save_document(lid,'<h1>Учебная лекция</h1><p>Проверка работы и источников ИИ.</p>',0)
        shutil.copytree(ROOT/'presentations'/'lecture_1_1',app.STORAGE.folder('1_1'))
        legacy_context = app.ASSESSMENT.context('basic','2')
        legacy = app.ASSESSMENT.insert('basic','2','pending',c.blank('basic',legacy_context),
            {'scope':'2','context':legacy_context,'model':{},'usage':{},'prompt':'Прежний комплект'})
        calls = []
        def fake(base, secret, method, endpoint, payload):
            user = json.loads(payload['messages'][1]['content'])
            calls.append(user)
            block = next(b for b,n in c.BLOCKS.items() if n == user['block'])
            content = model_content(block,user['materials'])
            return 200, {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(content,ensure_ascii=False)}}],
                         'usage':{'prompt_tokens':100,'completion_tokens':20}}
        app.ASSESSMENT.transport = fake
        server = app.StudioHTTPServer(('127.0.0.1',0),app.Handler)
        app.PORT = server.server_address[1]
        threading.Thread(target=server.serve_forever,daemon=True).start()
        base = f'http://127.0.0.1:{app.PORT}'
        def entry(page, lid, kind):
            page.goto(base)
            link = page.locator(f'a[href="/control?scope={lid}"]' if kind=='control'
                                else f'a[href="/practice?lecture={lid}"]')
            link.click()
            page.locator('#assessment-cards .assessment-card').first.wait_for()
        def generate(page, block):
            card = page.locator(f'[data-block="{block}"]')
            if card.get_by_role('button',name='Создать',exact=True).count():
                card.get_by_role('button',name='Создать',exact=True).click()
            else:
                card.get_by_text('Дополнительные действия').click()
                card.get_by_role('button',name='Создать заново').click()
            card.get_by_label('Модель ИИ').select_option(model)
            card.get_by_label('Уточнения преподавателя').fill('Проверка '+block)
            card.get_by_role('button',name='Сгенерировать черновик').click()
            card.get_by_role('button',name='Открыть',exact=True).first.wait_for(timeout=30000)
            card.get_by_role('button',name='Открыть',exact=True).first.click()
            page.locator('#draft-panel').wait_for()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=EDGE,headless=True)
                page = browser.new_page(viewport={'width':1400,'height':900},accept_downloads=True)
                errors = []
                page.on('pageerror',lambda e: errors.append(str(e)))
                page.goto(base)
                page.locator('a[href="/control?scope=2_1"]').wait_for()
                assert page.locator('.course-table thead th').count()==6
                assert page.locator('.lecture-row').count()==len(app.read_course(app.COURSE)['lectures'])
                assert page.locator('.lecture-row td:nth-child(5) a').count()==page.locator('.lecture-row').count()
                assert page.locator('.lecture-row td:nth-child(6) a').count()==page.locator('.lecture-row').count()
                assert not calls
                for lid in ('2_1','2_2'):
                    entry(page,lid,'control')
                    assert page.locator('#assessment-scope').input_value()==lid
                    generate(page,'questions')
                    page.locator('[data-field="questions.items.0.prompt"]').fill('Вопрос '+lid)
                    page.locator('#draft-save').click()
                    page.get_by_text('Черновик сохранён',exact=True).wait_for()
                    page.locator('#draft-close').click()
                entry(page,'2_1','control')
                page.locator('[data-block="questions"]').get_by_role('button',name='Открыть',exact=True).first.click()
                assert page.locator('[data-field="questions.items.0.prompt"]').input_value()=='Вопрос 2_1'
                page.locator('#draft-close').click()
                for lid in ('2_1','2_2'):
                    entry(page,lid,'practice')
                    assert page.locator('#assessment-scope').input_value()==lid
                    page.get_by_role('link',name='Прежний общий комплект',exact=False).wait_for()
                    for block in ('basic','advanced'):
                        generate(page,block)
                        if lid=='2_1' and block=='basic':
                            page.locator('[data-field="basic.title"]').fill('Правка только 2.1')
                            page.locator('#draft-save').click()
                            page.get_by_text('Черновик сохранён',exact=True).wait_for()
                            page.locator('#draft-approve').click()
                            page.get_by_text('Материал утверждён',exact=True).wait_for()
                        with page.expect_download() as result:
                            page.locator('#draft-files').get_by_role('link',name='Студенческий ZIP').click()
                        with zipfile.ZipFile(BytesIO(Path(result.value.path()).read_bytes())) as z:
                            assert 'variant-1-material-1.csv' in z.namelist()
                            assert 'teacher.docx' not in z.namelist()
                            assert z.read('variant-1-material-1.csv').decode('utf-8-sig').startswith('номер,значение')
                        if lid=='2_1' and block=='basic':
                            for label in ('Задание','Исходные материалы','Шаблон сдачи','Критерии'):
                                with page.expect_download() as doc:
                                    page.locator('#draft-files').get_by_role('link',name=label,exact=True).click()
                                with zipfile.ZipFile(BytesIO(Path(doc.value.path()).read_bytes())) as z:
                                    ET.fromstring(z.read('word/document.xml'))
                            with page.expect_download() as csv:
                                page.locator('#draft-files').get_by_role('link',name='variant-1-material-1.csv').click()
                            assert 'номер,значение' in Path(csv.value.path()).read_text(encoding='utf-8-sig')
                        page.locator('#draft-close').click()
                entry(page,'2_2','practice')
                page.locator('[data-block="basic"]').get_by_role('button',name='Открыть',exact=True).first.click()
                assert page.locator('[data-field="basic.title"]').input_value()!='Правка только 2.1'
                page.locator('#draft-close').click()
                page.get_by_role('link',name='Прежний общий комплект',exact=False).click()
                page.locator('[data-block="basic"]').get_by_role('button',name='Открыть',exact=True).first.click()
                page.locator('#draft-title').wait_for()
                page.locator('#draft-close').click()
                entry(page,'3_1','practice')
                assert page.locator('#assessment-scope').input_value()=='3'
                card=page.locator('[data-block="basic"]')
                card.get_by_role('button',name='Создать',exact=True).click()
                card.get_by_role('button',name='Создать вручную').click()
                page.locator('[data-field="basic.title"]').fill('Общая тема 3')
                page.locator('#draft-save').click()
                page.get_by_text('Черновик сохранён',exact=False).wait_for()
                entry(page,'3_2','practice')
                assert page.locator('#assessment-scope').input_value()=='3'
                page.locator('[data-block="basic"]').get_by_role('button',name='Открыть',exact=True).first.click()
                assert page.locator('[data-field="basic.title"]').input_value()=='Общая тема 3'
                for call in calls:
                    scope=call['materials']['scope']
                    assert {f['lecture'] for f in call['materials']['fragments']}=={scope}
                assert len(calls)==6 and not errors, errors
                page.set_viewport_size({'width':650,'height':850})
                page.goto(base)
                page.locator('.lecture-row').first.wait_for()
                assert page.locator('.course-table-scroll').evaluate('(e)=>e.scrollWidth > e.clientWidth')
                for path, selector in [('/theory?id=2_1','#theory-content'),('/view?id=1_1','#slide-select'),
                                       ('/researcher','#research-form')]:
                    page.goto(base+path)
                    page.locator(selector).wait_for()
                    if path.startswith('/view'):
                        page.locator('#slide-select option').first.wait_for(state='attached')
                    if path.startswith('/theory'):
                        page.locator('#theory-content p').first.wait_for()
                browser.close()
                print('PASS: table, 2.1/2.2 independent drafts and four practice kits, legacy topic 2, shared topic 3, ZIP/CSV, narrow table and existing screens; 6 fake requests')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

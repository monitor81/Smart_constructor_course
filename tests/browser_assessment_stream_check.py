"""Verify Cloud.ru progress and approval in Edge without contacting a provider."""
from pathlib import Path
import importlib
import json
import shutil
import sys
import tempfile
import threading
from unittest.mock import patch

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
        from services import assessment_content as c, model_api
        app.THEORY.credentials = MemoryCredentials()
        model = app.THEORY.save_model({'base':'https://foundation-models.api.cloud.ru/v1',
            'model':'test-model','key':'fake'},transport=lambda *a: (200,{'data':[{'id':'test-model'}]}))
        app.THEORY.save_document('1_1','<h1>Лекция</h1><p>Учебная теория.</p>',0)
        shutil.copytree(ROOT/'presentations'/'lecture_1_1',app.STORAGE.folder('1_1'))
        release, started = threading.Event(), threading.Event()
        calls = []
        def fake(base, secret, method, endpoint, payload, progress):
            calls.append(payload)
            progress(2, 120)
            started.set()
            if not release.wait(30):
                raise ValueError('Тест не завершён')
            context = json.loads(payload['messages'][1]['content'])['materials']
            content = model_content('test',context)
            content['h5p'][0]['source_ref'] = 'S999'
            content['final'][2]['source_ref'] = 'неизвестный фрагмент'
            return 200, {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(content,ensure_ascii=False)}}],
                         'usage':{'prompt_tokens':100,'completion_tokens':20}}
        server = app.StudioHTTPServer(('127.0.0.1',0),app.Handler)
        app.PORT = server.server_address[1]
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with patch.object(model_api,'cloud_stream_request',side_effect=fake), sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=EDGE,headless=True)
                page = browser.new_page(viewport={'width':1400,'height':900})
                page.goto(f'http://127.0.0.1:{app.PORT}/control?scope=1_1')
                card = page.locator('[data-block="test"]')
                card.get_by_role('button',name='Создать',exact=True).click()
                card.get_by_label('Модель ИИ').select_option(model)
                card.get_by_role('button',name='Сгенерировать черновик').click()
                assert started.wait(10)
                card.get_by_text('Получено символов · 120',exact=False).wait_for(timeout=10000)
                release.set()
                card.get_by_role('button',name='Открыть',exact=True).first.wait_for(timeout=30000)
                card.get_by_role('button',name='Открыть',exact=True).first.click()
                page.locator('#draft-status').filter(has_text='Выберите опорный фрагмент · H5P').wait_for()
                for field in ('test.h5p.0.source_ref','test.final.2.source_ref'):
                    select=page.locator('[data-field="'+field+'"]')
                    select.evaluate("(e)=>{for(let p=e.parentElement;p;p=p.parentElement) if(p.tagName==='DETAILS') p.open=true;}")
                    select.select_option(index=1)
                page.locator('#draft-save').click()
                page.get_by_text('Черновик сохранён',exact=True).wait_for()
                page.locator('#draft-approve').click()
                page.get_by_text('Материал утверждён',exact=True).wait_for()
                page.reload()
                card.get_by_role('button',name='Открыть утверждённый материал').click()
                page.locator('#draft-title').wait_for()
                assert len(calls)==1
                browser.close()
                print('PASS: simulated Cloud stream, invalid references retained for editing, correction and approval after reload')
        finally:
            release.set()
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

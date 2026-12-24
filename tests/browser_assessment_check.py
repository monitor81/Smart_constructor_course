"""Exercise assessment pages in Edge with a temporary project and fake model."""
from io import BytesIO
from pathlib import Path
import importlib
import json
import os
import re
import sqlite3
import shutil
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
import zipfile

from playwright.sync_api import sync_playwright
from practice_fake import response as practice_response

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
        models = [app.THEORY.save_model({'base':'https://model.example/v1','model':m,'label':m,'key':'fake-secret'},
                  transport=lambda *args: (200,{'data':[{'id':'model-a'},{'id':'model-b'}]}))
                  for m in ('model-a','model-b')]
        app.THEORY.save_document('1_1','<h1>Искусственный интеллект</h1><p>Модель обучается на примерах.</p>',0)
        deck = app.STORAGE.folder('1_1')
        shutil.copytree(ROOT/'presentations'/'lecture_1_1',deck)
        calls = []
        def fake(base, secret, method, endpoint, payload):
            user = json.loads(payload['messages'][1]['content'])
            calls.append(payload)
            if 'missing' in user or 'variants' in user:
                return practice_response(payload)
            block = next(b for b,n in c.BLOCKS.items() if n == user['block'])
            content = model_content(block,user['materials'])
            return 200, {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(content,ensure_ascii=False)}}],
                         'usage':{'prompt_tokens':100,'completion_tokens':20}}
        app.ASSESSMENT.transport = fake
        server = app.StudioHTTPServer(('127.0.0.1',0),app.Handler)
        app.PORT = server.server_address[1]
        threading.Thread(target=server.serve_forever,daemon=True).start()
        base = f'http://127.0.0.1:{app.PORT}'
        def generate(page, block, model, notes):
            card = page.locator(f'[data-block="{block}"]')
            card.get_by_role('button',name='Создать',exact=True).click()
            card.get_by_label('Модель ИИ').select_option(model)
            card.get_by_label('Уточнения преподавателя').fill(notes)
            card.get_by_role('button',name='Сгенерировать черновик').click()
            card.get_by_role('button',name='Открыть',exact=True).first.wait_for(timeout=30000)
            card.get_by_role('button',name='Открыть',exact=True).first.click()
            page.locator('#draft-panel').wait_for()
            return card
        def download(page, name, selector='#draft-files'):
            with page.expect_download() as result:
                page.locator(selector).get_by_role('link',name=name,exact=True).click()
            return Path(result.value.path()).read_bytes()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=EDGE,headless=True)
                page = browser.new_page(viewport={'width':1400,'height':900},accept_downloads=True)
                errors = []
                page.on('pageerror',lambda e: errors.append(str(e)))
                if os.environ.get('PRACTICE_FILL_CHECK'):
                    uri=Path(os.environ['PRACTICE_COPY_DB']).resolve().as_uri()+'?mode=ro'
                    source=sqlite3.connect(uri,uri=True)
                    row=source.execute("SELECT content,metadata FROM drafts WHERE block='basic' AND scope='1' "
                                       "AND content IS NOT NULL ORDER BY updated DESC LIMIT 1").fetchone()
                    source.close()
                    key=app.ASSESSMENT.insert('basic','1','pending',json.loads(row[0]),json.loads(row[1]))
                    before=app.ASSESSMENT.get(key)['content']
                    page.goto(base+'/practice?scope=1')
                    page.locator('[data-block="basic"]').get_by_role('button',name='Открыть',exact=True).first.click()
                    page.get_by_role('tab',name='Варианты').click()
                    page.get_by_role('button',name='Дополнить черновик').click()
                    page.locator('#practice-completion').get_by_label('Модель ИИ').select_option(models[0])
                    page.get_by_role('button',name='Запустить дополнение').click()
                    page.get_by_role('button',name='Применить дополнения').wait_for(timeout=30000)
                    assert len(calls)==1
                    plan=json.loads(calls[0]['messages'][1]['content'])['missing']
                    assert len(plan['missing_ai_ids'])==8 and len(plan['missing_key_ids'])==5
                    assert 'fill_fields' in json.loads(calls[0]['messages'][1]['content'])
                    page.get_by_role('button',name='Применить дополнения').click()
                    page.get_by_role('tab',name='Комплект студента').click()
                    page.locator('#practice-editor').get_by_role('link',name='Студенческий ZIP').wait_for()
                    with page.expect_download() as result:
                        page.locator('#practice-editor').get_by_role('link',name='Студенческий ZIP').click()
                    with zipfile.ZipFile(BytesIO(Path(result.value.path()).read_bytes())) as z:
                        assert 'teacher.docx' not in z.namelist()
                        with zipfile.ZipFile(BytesIO(z.read('sources.docx'))) as doc:
                            assert 'Резервные ответы ИИ для сравнения' in doc.read('word/document.xml').decode()
                    after=app.ASSESSMENT.get(key)
                    assert after['content']['variants'][0]['cases']==before['variants'][0]['cases']
                    assert after['content']['variants'][0]['rules']==before['variants'][0]['rules']
                    assert after['content']['teacher_keys'][0]['answers'][:3]==before['teacher_keys'][0]['answers']
                    assert after['content']['variants'][1:]==before['variants'][1:]
                    assert after['content']['teacher_keys'][1:]==before['teacher_keys'][1:]
                    assert [x['counts']['keys'] for x in after['practice_readiness']]==[8,2,2]
                    page.reload()
                    page.locator('[data-block="basic"]').get_by_role('button',name='Открыть',exact=True).first.click()
                    page.get_by_role('tab',name='Комплект студента').click()
                    page.locator('#practice-editor').get_by_text('заявки 8/8 · резервные ответы 8/8 · ключ 8/8').first.wait_for()
                    assert not errors, errors
                    browser.close()
                    print('PASS: copied draft, 8/0/3 to 8/8/8, other variants unchanged, reload and student ZIP; fake model')
                    return
                page.goto(base+'/control')
                page.get_by_role('heading',name='Контроль',exact=True).wait_for()
                q = page.locator('[data-block="questions"]')
                q.get_by_role('button',name='Создать',exact=True).click()
                q.get_by_label('Модель ИИ').select_option(models[0])
                q.get_by_label('Уточнения преподавателя').fill('Вопросы для обсуждения')
                generate(page,'test',models[1],'Проверь сопоставление')
                assert page.locator('#draft-fields .list-group').first.locator(':scope > .list-item').count() == 4
                assert page.locator('#draft-fields [data-field^="test.final."]').count() > 0
                assert calls[0]['model']=='model-b'
                page.locator('[data-field="test.h5p.0.prompt"]').fill('Ручной вопрос H5P')
                page.locator('#draft-save').click()
                page.get_by_text('Черновик сохранён',exact=True).wait_for()
                page.locator('#draft-approve').click()
                page.get_by_text('Материал утверждён',exact=True).wait_for()
                h5p = json.loads(download(page,'Контрольные точки H5P'))
                assert len(h5p['h5p'])==4 and h5p['h5p'][0]['prompt']=='Ручной вопрос H5P'
                with zipfile.ZipFile(BytesIO(download(page,'Итоговый тест для студентов'))) as z:
                    ET.fromstring(z.read('word/document.xml'))
                page.reload()
                page.get_by_role('button',name='Открыть утверждённый материал').click()
                assert page.locator('[data-field="test.h5p.0.prompt"]').input_value()=='Ручной вопрос H5P'
                page.locator('#draft-close').click()
                q = page.locator('[data-block="questions"]')
                q.get_by_role('button',name='Создать',exact=True).click()
                assert q.get_by_label('Модель ИИ').input_value()==models[0]
                assert q.get_by_label('Уточнения преподавателя').input_value()=='Вопросы для обсуждения'
                q.get_by_role('button',name='Сгенерировать черновик').click()
                q.get_by_role('button',name='Открыть',exact=True).first.wait_for(timeout=30000)
                q.get_by_role('button',name='Открыть',exact=True).first.click()
                page.locator('#draft-panel').wait_for()
                assert page.locator('#draft-fields .list-item').count()==5
                with zipfile.ZipFile(BytesIO(download(page,'Вопросы для студентов'))) as z:
                    assert 'Преподавательский ориентир' not in z.read('word/document.xml').decode()
                page.locator('#draft-close').click()
                page.goto(base+'/practice')
                page.get_by_role('heading',name='Практика',exact=True).wait_for()
                for block, model in [('basic',models[0]),('advanced',models[1])]:
                    generate(page,block,model,'Уточнения '+block)
                    page.get_by_role('tab',name='Комплект студента').click()
                    for label in ('Задание','Исходные материалы','Шаблон сдачи','Критерии'):
                        with zipfile.ZipFile(BytesIO(download(page,label,'#practice-editor'))) as z:
                            ET.fromstring(z.read('word/document.xml'))
                    with zipfile.ZipFile(BytesIO(download(page,'Студенческий ZIP','#practice-editor'))) as z:
                        assert {'task.docx','sources.docx','submission.docx','rubric.docx','cases.csv','cases.xlsx'} <= set(z.namelist())
                        for name in z.namelist():
                            if not name.endswith('.docx'):
                                continue
                            with zipfile.ZipFile(BytesIO(z.read(name))) as d:
                                assert 'Секретный ключ' not in d.read('word/document.xml').decode()
                    page.get_by_role('tab',name='Оценивание').click()
                    with zipfile.ZipFile(BytesIO(download(page,'Скачать ключ преподавателя','#practice-editor'))) as z:
                        ET.fromstring(z.read('word/document.xml'))
                    page.locator('#draft-close').click()
                assert [x['model'] for x in calls]==['model-b','model-a','model-a','model-b']
                assert [json.loads(x['messages'][1]['content'])['teacher_notes'] for x in calls]==[
                    'Проверь сопоставление','Вопросы для обсуждения','Уточнения basic','Уточнения advanced']
                if os.environ.get('PRACTICE_COPY_DB'):
                    uri=Path(os.environ['PRACTICE_COPY_DB']).resolve().as_uri()+'?mode=ro'
                    source=sqlite3.connect(uri,uri=True)
                    row=source.execute("SELECT content,metadata FROM drafts WHERE block='basic' AND scope='1' "
                                       "AND content IS NOT NULL ORDER BY updated DESC LIMIT 1").fetchone()
                    source.close()
                    key=app.ASSESSMENT.insert('basic','1','pending',json.loads(row[0]),json.loads(row[1]))
                    draft=app.ASSESSMENT.get(key)
                    for item in reversed(draft['legacy_materials']):
                        draft=app.ASSESSMENT.move_legacy_materials(key,draft['revision'],item['variant'])
                    if draft.get('guidance_suggestion'):
                        draft=app.ASSESSMENT.neutralize_guidance(key,draft['revision'])
                    teacher=[i for i,v in enumerate(draft['content']['variants']) if v['name']=='Преподавательские материалы']
                    for i in reversed(teacher):
                        draft=app.ASSESSMENT.move_teacher(key,draft['revision'],i)
                else:
                    key = app.ASSESSMENT.listing('basic','1')['drafts'][0]['id']
                    draft = app.ASSESSMENT.get(key)
                    draft['content']['variants'][0]['cases'] = draft['content']['variants'][0]['cases'][:3]
                    draft['content']['variants'][0]['ai_responses'] = []
                    draft['content']['teacher_keys'][0]['answers'] = draft['content']['teacher_keys'][0]['answers'][:2]
                    app.ASSESSMENT.save(key, draft['revision'], draft['content'])
                page.goto(base+'/practice?scope=1')
                other_before=json.loads(json.dumps(app.ASSESSMENT.get(key)['content']['variants'][1]))
                card=page.locator('[data-block="basic"]')
                card.get_by_role('button',name='Открыть',exact=True).first.click()
                page.get_by_role('button',name=re.compile(r'^(?:Вариант )?1 · заявки',re.I)).click()
                page.get_by_label('Текст обращения').fill('Ручная правка, «телефон»')
                page.get_by_label('Выберите вариант').select_option('1')
                page.get_by_label('Выберите вариант').select_option('0')
                page.get_by_role('button',name='Заявка № 1',exact=True).click()
                assert page.get_by_label('Текст обращения').input_value()=='Ручная правка, «телефон»'
                assert page.get_by_text('Есть несохранённые изменения',exact=False).count()
                page.locator('#draft-close').click()
                page.get_by_role('button',name='Вернуться к редактированию').click()
                assert page.get_by_label('Текст обращения').input_value()=='Ручная правка, «телефон»'
                page.route('**/save',lambda route:route.fulfill(status=500,content_type='application/json',
                           body=json.dumps({'error':'Тестовая ошибка записи'})))
                page.locator('#draft-save').click()
                page.get_by_text('Тестовая ошибка записи',exact=True).wait_for()
                assert page.get_by_label('Текст обращения').input_value()=='Ручная правка, «телефон»'
                page.unroute('**/save')
                page.locator('#draft-save').click()
                page.get_by_text('Все изменения сохранены',exact=False).wait_for()
                page.get_by_role('button',name='Дополнить черновик').click()
                page.locator('#practice-completion').get_by_label('Модель ИИ').select_option(models[0])
                page.get_by_role('button',name='Предложить правила').click()
                page.get_by_text('Проверены условия выдачи').wait_for(timeout=30000)
                page.locator('#practice-completion').get_by_role('button',name='Согласовать правила').click()
                page.locator('#practice-completion').get_by_role('button',name='Запустить дополнение').click()
                page.get_by_role('button',name='Применить дополнения').wait_for(timeout=30000)
                page.get_by_role('button',name='Применить дополнения').click()
                page.get_by_role('tab',name='Комплект студента').click()
                page.locator('#practice-editor').get_by_role('link',name='Заявки CSV').wait_for()
                for ext,label in [('csv','Заявки CSV'),('xlsx','Заявки XLSX'),('zip','Студенческий ZIP')]:
                    with page.expect_download() as result:
                        page.locator('#practice-editor').get_by_role('link',name=label,exact=True).click()
                    data=Path(result.value.path()).read_bytes()
                    if ext == 'csv':
                        assert data.startswith(b'\xef\xbb\xbf')
                        assert 'Ручная правка' in data.decode('utf-8-sig')
                    else:
                        with zipfile.ZipFile(BytesIO(data)) as package:
                            assert package.namelist()
                            assert 'teacher.docx' not in package.namelist()
                saved=app.ASSESSMENT.get(key)['content']
                assert len(saved['variants'][0]['cases'])==8
                assert saved['variants'][0]['cases'][0]['request']=='Ручная правка, «телефон»'
                assert saved['variants'][1]==other_before
                page.locator('#draft-close').click()
                page.locator('[data-block="advanced"]').get_by_role('button',name='Открыть',exact=True).first.click()
                page.get_by_role('tab',name='Варианты').click()
                assert '12/12' in page.get_by_label('Выберите вариант').locator('option').first.inner_text()
                page.locator('#draft-close').click()
                for path, selector in [('/','.course-sheet'),('/theory?id=1_1','#theory-content'),
                                       ('/view?id=1_1','#slide-select'),('/researcher','#research-form')]:
                    page.goto(base+path)
                    page.locator(selector).wait_for()
                assert not errors, errors
                browser.close()
                print('PASS: independent settings, questions, H5P/final, edit/approve/reopen, both practice routes, DOCX/ZIP and existing pages; 4 fake requests')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    main()

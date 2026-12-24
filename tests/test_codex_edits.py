import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from services.codex_edits import EditJobs, apply_blocks, digest, validate_script
from services.deck_edit import annotate, apply_ops, info, Source
from services.presentation_storage import Storage

ROOT = Path(__file__).resolve().parents[1]
HTML = ('<!doctype html><html><head><style>body{color:blue}</style></head><body>'
        '<main id="deck"><section class="slide"><h2>Первый</h2><p>Текст</p></section>'
        '<section class="slide"><h2>Второй</h2></section></main>'
        '<button id="prev"></button><button id="next"></button><script>window.ok=true;</script></body></html>')


class CodexEditTests(unittest.TestCase):
    def make_job(self, root):
        storage = Storage(root)
        storage.save('1_1', HTML)
        assets = storage.folder('1_1') / 'assets'
        assets.mkdir()
        (assets / 'sample.png').write_bytes(b'test image')
        jobs = EditJobs(ROOT, storage, threading.RLock())
        slides = info(annotate(HTML))
        with patch('services.codex_edits.threading.Thread.start'):
            job = jobs.start('1_1', digest(HTML), slides[0]['id'], 'Добавить слайд')
        return storage, jobs, job, slides

    def test_insert_rebase_and_backup(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            storage, jobs, job, slides = self.make_job(Path(temp))
            folder = jobs.folder(job['id'])
            self.assertTrue((folder / 'base/assets/sample.png').is_file())
            with self.assertRaises(ValueError):
                jobs.start('1_1', digest(HTML), slides[0]['id'], 'Повтор')
            response = ('<!-- STUDIO:insert_after ' + slides[0]['id'] + ' -->'
                        '<section class="slide"><h2>Новый</h2><p>Описание</p></section>'
                        '<!-- /STUDIO -->')
            jobs.finish(job['id'], response)
            self.assertEqual(len(info(annotate(storage.read('1_1')))), 2)
            marked = annotate(HTML)
            title = next(n for n in Source(marked).nodes
                         if n.tag == 'h2' and marked[n.opening_end:n.end_start] == 'Второй')
            current = apply_ops(HTML, [{'type':'text', 'id':title.attrs['data-studio-id'], 'text':'Ручная правка'}])
            storage.save('1_1', current)
            result = jobs.apply(job['id'])
            self.assertTrue(result['rebased'])
            self.assertIn('Ручная правка', storage.read('1_1'))
            self.assertEqual([x['title'] for x in info(storage.read('1_1'))], ['Первый', 'Новый', 'Ручная правка'])
            self.assertTrue(list((storage.folder('1_1') / 'backup').glob('*.html')))
            self.assertTrue((storage.folder('1_1') / 'assets/sample.png').is_file())

    def test_conflict_keeps_manual_version_and_draft(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            storage, jobs, job, _ = self.make_job(Path(temp))
            marked = annotate(HTML)
            target = next(n for n in Source(marked).nodes if n.tag == 'p')
            ident = target.attrs['data-studio-id']
            jobs.finish(job['id'], f'<!-- STUDIO:replace_text {ident} -->Ответ Codex<!-- /STUDIO -->')
            storage.save('1_1', apply_ops(HTML, [{'type':'text','id':ident,'text':'Ручная правка'}]))
            self.assertTrue(jobs.apply(job['id'])['conflict'])
            self.assertIn('Ручная правка', storage.read('1_1'))
            self.assertIn('Ответ Codex', jobs.draft_html(job['id']))
            self.assertEqual(jobs.get(job['id'])['state'], 'conflict')
            jobs.cancel(job['id'])
            self.assertIn('Ручная правка', storage.read('1_1'))

    def test_reject_unsafe_and_incomplete_markup(self):
        ident = info(annotate(HTML))[0]['id']
        for value in ('<section class="slide"><script>alert(1)</script></section>',
                      '<section class="slide"><img src="https://example.com/a.png"></section>',
                      '<section class="slide"><p>Незакрыто', '<section class="slide" onclick="x()"></section>'):
            with self.assertRaises(ValueError):
                apply_blocks(HTML, f'<!-- STUDIO:insert_after {ident} -->{value}<!-- /STUDIO -->', set())

    def test_replace_preserves_slide_and_svg_ids(self):
        ident = info(annotate(HTML))[0]['id']
        value = ('<section class="slide"><h2 id="title-one">Обновлено</h2>'
                 '<svg><defs><linearGradient id="shade"><stop offset="0" /></linearGradient></defs>'
                 '<rect fill="url(#shade)" /></svg></section>')
        result = apply_blocks(HTML, f'<!-- STUDIO:replace_slide {ident} -->{value}<!-- /STUDIO -->', set())
        self.assertEqual(info(result)[0]['id'], ident)
        self.assertIn('id="shade"', result)
        self.assertIn('url(#shade)', result)
        with self.assertRaises(ValueError):
            apply_blocks(HTML, f'<!-- STUDIO:replace_slide {ident} -->'
                         '<section class="slide"><h2 id="next">Ошибка</h2></section><!-- /STUDIO -->', set())

    def test_script_functions_and_inserted_ids(self):
        validate_script('function render() { return document.getElementById("demo"); }')
        for script in ('new Function("return 1")', 'eval("1")', 'fetch("/x")',
                       'parent.document', '</script><script>'):
            with self.assertRaises(ValueError):
                validate_script(script)
        ident = info(annotate(HTML))[0]['id']
        response = (f'<!-- STUDIO:insert_after {ident} -->'
                    '<section class="slide" id="demo"><h2>Пример</h2></section><!-- /STUDIO -->'
                    '<!-- STUDIO:append_js -->function render() { return document.getElementById("demo"); }'
                    '<!-- /STUDIO -->')
        result = apply_blocks(HTML, response, set())
        self.assertIn('id="demo"', result)
        self.assertIn('getElementById("demo")', result)
        with self.assertRaises(ValueError):
            apply_blocks(HTML, response.replace('id="demo"', 'id="next"'), set())


if __name__ == '__main__':
    unittest.main()

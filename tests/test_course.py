import unittest
from pathlib import Path
from services.course_parser import read_course
from services.deck_edit import annotate, apply_ops, info, Source, preview_html
from services.images import validate
from io import BytesIO
from PIL import Image
from services.presentation_storage import Storage
from services.presentation_generator import Generator, extract_slides, validate_deck, make_prompt, assemble
from unittest.mock import patch
from subprocess import CompletedProcess
import shutil
import tempfile
import time
import subprocess

ROOT = Path(__file__).resolve().parents[1]


class CourseTests(unittest.TestCase):
    def test_approved_map(self):
        course = read_course(ROOT / 'docs' / 'Карта_курса.md')
        self.assertEqual(len(course['topics']), 8)
        self.assertEqual(len(course['lectures']), 13)
        self.assertEqual(len({l['id'] for l in course['lectures']}), 13)
        durations = [int(line.split('—')[1].split()[0])
                     for line in (ROOT / 'docs' / 'Карта_курса.md').read_text(encoding='utf-8').splitlines()
                     if line.startswith('Продолжительность — ')]
        self.assertEqual([l['minutes'] for l in course['lectures']], durations)
        for lecture in course['lectures']:
            fields = {s['title']: s['markdown'] for s in lecture['sections']}
            for name in ('Цель лекции', 'Ожидаемые результаты', 'Содержание и объяснения', 'Источники'):
                self.assertTrue(fields.get(name), (lecture['number'], name))

    def test_source_edits_and_slide_operations(self):
        original = ('<!doctype html><html><body><main id="deck">'
                    '<section class="slide" data-title="Первый"><h2 id="a">Первый</h2><p>Текст</p></section>'
                    '<section class="slide" data-title="Второй"><h2 id="b">Второй</h2></section>'
                    '</main><script>window.kept = true;</script></body></html>')
        annotated = annotate(original)
        slides = info(annotated)
        p = next(n for n in Source(annotated).nodes if n.tag == 'p')
        ops = [{'type':'text','id':p.attrs['data-studio-id'],'text':'Новый <текст>'},
               {'type':'duplicate_slide','slide':slides[0]['id'],'nonce':'abcdefgh'},
               {'type':'move_slide','slide':slides[0]['id']+'-abcdefgh','index':2},
               {'type':'delete_slide','slide':slides[1]['id']}]
        edited = apply_ops(original, ops)
        self.assertIn('Новый &lt;текст&gt;', edited)
        self.assertIn('window.kept = true;', edited)
        self.assertEqual(len(info(edited)), 2)

    def test_image_validation(self):
        for fmt, expected in [('PNG','png'),('JPEG','jpg'),('WEBP','webp'),('GIF','gif')]:
            stream=BytesIO(); Image.new('RGB',(20,20),'blue').save(stream,fmt)
            self.assertEqual(validate(stream.getvalue())[0], expected)
        with self.assertRaises(ValueError):
            validate(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        with self.assertRaises(ValueError):
            validate(b'not an image')
        self.assertEqual(validate(b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>')[0], 'svg')

    def test_editable_svg_groups_keep_other_phases_and_labels(self):
        source = ('<html><head></head><body><main id="deck"><section class="slide">'
                  '<svg><g data-editable data-image-box="0 0 320 215"><path d="M0 0"/></g>'
                  '<text>Волк</text></svg><svg><g data-editable data-image-box="0 0 320 215">'
                  '<path d="M1 1"/></g><text>Хаски</text></svg></section></main></body></html>')
        marked = annotate(source)
        groups = [n for n in Source(marked).nodes if n.tag == 'g']
        self.assertEqual(len(groups), 2)
        path = 'assets/' + 'a' * 32 + '.png'
        edited = apply_ops(source, [{'type': 'replace_image', 'id': groups[1].attrs['data-studio-id'], 'path': path}])
        self.assertIn('>Хаски</text>', edited)
        self.assertIn('<path d="M0 0"/>', edited)
        self.assertIn(f'<image href="{path}"', edited)
        self.assertNotIn('<path d="M1 1"/>', edited)
        preview = preview_html(source, '', 'abcdefghijklmnop', True, 'http://localhost/media/1_1/')
        self.assertLess(preview.index('history.replaceState = local'), preview.index('<body>'))

    def test_editable_svg_text_preserves_shapes(self):
        source = ('<html><body><main id="deck"><section class="slide"><h2>Схема</h2>'
                  '<svg><rect width="20" height="20"/><text x="2" y="12">Подпись</text>'
                  '<text><tspan>Сложная</tspan></text></svg></section></main></body></html>')
        marked = annotate(source)
        texts = [n for n in Source(marked).nodes if n.tag == 'text']
        self.assertIn('data-studio-id', texts[0].attrs)
        self.assertNotIn('data-studio-id', texts[1].attrs)
        edited = apply_ops(source, [{'type':'text', 'id':texts[0].attrs['data-studio-id'],
                                     'text':'Новая & подпись'}])
        self.assertIn('<rect width="20" height="20"/>', edited)
        self.assertIn('Новая &amp; подпись', edited)

    def test_generator_stages_skill_and_preserves_previous(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = Path(temp)
            shutil.copytree(ROOT/'interactive-presentations', root/'interactive-presentations',
                            ignore=shutil.ignore_patterns('__pycache__'))
            storage = Storage(root)
            storage.save('1_1', '<html>Previous</html>')
            generator = Generator(root, storage)
            seen = []
            real_run = subprocess.run
            def fake_run(command, **kwargs):
                if '--plan' in command:
                    return real_run(command, **kwargs)
                if 'login' in command:
                    return CompletedProcess(command, 0, 'Logged in using ChatGPT', '')
                stage = kwargs['cwd']
                self.assertTrue((stage/'.agents/skills/interactive-presentations/SKILL.md').is_file())
                self.assertIn('interactive-presentations', kwargs['input'])
                self.assertIn('--sandbox', command)
                self.assertEqual(command[command.index('--sandbox') + 1], 'read-only')
                self.assertNotIn('Другие лекции', kwargs['input'])
                seen.append(command)
                (stage/'slides.html').write_text(
                    '<section class="slide"><header class="slide-header"><h2>Тест</h2></header></section>' * 18,
                    encoding='utf-8')
                return CompletedProcess(command, 0, '', '')
            with patch('services.presentation_generator.shutil.which', return_value='codex'), \
                 patch('services.presentation_generator.subprocess.run', side_effect=fake_run):
                generator.start({'id':'1_1','number':'1.1','title':'Тест','minutes':20,'markdown':'Данные лекции'})
                for _ in range(100):
                    if generator.status()['1_1']['state'] != 'running':
                        break
                    time.sleep(.05)
            self.assertEqual(generator.status()['1_1']['state'], 'done')
            self.assertEqual(len(seen), 1)
            self.assertIn('Тест', storage.read('1_1'))
            self.assertEqual(validate_deck(storage.folder('1_1') / 'index.html'), 18)
            self.assertTrue(any((storage.folder('1_1')/'backup').rglob('index.html')))

    def test_generated_markup_rejects_executable_content(self):
        slide = '<section class="slide"><h2>Тест</h2>{}</section>'
        for unsafe in ('<script>alert(1)</script>', '<p onclick="alert(1)">Текст</p>',
                       '<a href="javascript:alert(1)">Ссылка</a>', '<iframe src="https://example.com"></iframe>'):
            with self.assertRaises(ValueError):
                extract_slides(slide.format(unsafe) * 18)

    def test_generated_markup_accepts_local_svg_patterns_and_citations(self):
        slide = ('<section class="slide"><h2>Тест</h2><svg viewBox="0 0 100 100">'
                 '<defs><pattern id="dots" width="10" height="10"><circle r="2"/></pattern></defs>'
                 '<rect width="100" height="100" fill="url(#dots)"/></svg>'
                 '<cite>Источник</cite></section>')
        self.assertIn('<pattern', extract_slides(slide * 18))
        with self.assertRaises(ValueError):
            extract_slides(slide.replace('url(#dots)', 'url(https://example.com/a)') * 18)

    def test_all_lectures_can_be_assembled_and_edited(self):
        lectures = read_course(ROOT / 'docs' / 'Карта_курса.md')['lectures']
        skill = ROOT / 'interactive-presentations'
        sample = ('<section class="slide"><header class="slide-header"><h2>Проверка</h2></header>'
                  '<div class="content"><div class="lecture-main"><p class="lead">Исходный текст</p>'
                  '</div></div></section>') * 18
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            for lecture in lectures:
                prompt = make_prompt(skill, lecture, '')
                self.assertIn(lecture['markdown'], prompt)
                self.assertIn(lecture['title'], prompt)
                with tempfile.TemporaryDirectory(dir=temp) as stage:
                    html = assemble(ROOT, Path(stage), lecture, sample)
                    out = Path(stage) / 'index.html'
                    out.write_text(html, encoding='utf-8')
                    self.assertEqual(validate_deck(out), 18)
                    lead = next(n for n in Source(html).nodes if n.tag == 'p' and
                                'lead' in (n.attrs.get('class') or '').split())
                    edited = apply_ops(html, [{'type':'text', 'id':lead.attrs['data-studio-id'],
                                               'text':'Изменённый текст'}])
                    self.assertIn('Изменённый текст', edited)

    def test_generation_failure_keeps_previous(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            root = Path(temp)
            shutil.copytree(ROOT/'interactive-presentations', root/'interactive-presentations',
                            ignore=shutil.ignore_patterns('__pycache__'))
            storage = Storage(root)
            storage.save('1_1', '<html>Previous</html>')
            generator = Generator(root, storage)
            def failed_run(command, **kwargs):
                if 'login' in command:
                    return CompletedProcess(command, 0, 'Logged in using ChatGPT', '')
                return CompletedProcess(command, 1, '', 'connection failed')
            with patch('services.presentation_generator.shutil.which', return_value='codex'), \
                 patch('services.presentation_generator.subprocess.run', side_effect=failed_run):
                generator.start({'id':'1_1','number':'1.1','title':'Тест','minutes':20,'markdown':'Данные'})
                for _ in range(100):
                    if generator.status()['1_1']['state'] != 'running':
                        break
                    time.sleep(.05)
            self.assertEqual(generator.status()['1_1']['state'], 'error')
            self.assertEqual(storage.read('1_1'), '<html>Previous</html>')


if __name__ == '__main__':
    unittest.main()

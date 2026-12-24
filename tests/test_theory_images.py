"""Image reference validation and atomic theory saves."""
from pathlib import Path
import tempfile
import unittest

from services.theory import Theory
from services.theory_format import asset_reference, clean_html
from services.theory_pdf import printable


class TheoryImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.theory = Theory(Path(self.temp.name), 'test-theory-images')
        self.folder = self.theory.folder('2_1')
        (self.folder / 'assets').mkdir()
        self.ref = 'assets/' + 'a' * 32 + '.png'
        (self.folder / self.ref).write_bytes(b'test image')
        self.origin = 'http://127.0.0.1:8787'
        self.route = '/theory-media/2_1/' + self.ref

    def test_local_urls_are_saved_as_permanent_references_inside_rows(self):
        html = ('<div class="image-row"><figure class="align-center">'
                '<img src="' + self.origin + self.route + '" alt="Первая" style="width:75%">'
                '<figcaption>Подпись</figcaption></figure><figure>'
                '<img src="' + self.route + '"></figure></div>')
        cleaned = clean_html(html, '2_1', self.folder, self.origin)
        self.assertEqual(cleaned.count('src="' + self.ref + '"'), 2)
        self.assertIn('class="image-row"', cleaned)
        self.assertIn('width:75%', cleaned)
        self.assertIn('Подпись', cleaned)
        rendered = printable({'number': '2.1', 'title': 'Тест'}, cleaned, self.folder)
        self.assertEqual(rendered.count('src="data:image/png;base64,'), 2)
        self.assertIn('.image-row > figure', rendered)

    def test_foreign_temporary_and_missing_references_are_rejected(self):
        other = self.theory.folder('2_2')
        (other / 'assets').mkdir()
        missing = 'assets/' + 'b' * 32 + '.png'
        (other / missing).write_bytes(b'other lecture')
        for src in ('blob:' + self.origin + '/123', 'https://example.org' + self.route,
                    '/theory-media/2_2/' + self.ref, self.route + '?temporary=1',
                    missing, ''):
            with self.subTest(src=src):
                with self.assertRaisesRegex(ValueError, 'Схема'):
                    clean_html('<img alt="Схема" src="' + src + '">', '2_1', self.folder, self.origin)
        self.assertIsNone(asset_reference('//example.org' + self.route, '2_1', self.origin))

    def test_failed_save_keeps_previous_revision_and_history(self):
        self.theory.save_document('2_1', '<p>Первая версия</p>', 0)
        with self.assertRaisesRegex(ValueError, '№1'):
            self.theory.save_document('2_1', '<p>Новые правки</p><img src="blob:bad">', 1)
        self.assertEqual(self.theory.document('2_1')['revision'], 1)
        self.assertIn('Первая версия', self.theory.document('2_1')['html'])
        self.theory.save_document('2_1', '<p>Вторая версия</p>', 1)
        with self.theory.db() as db:
            old = db.execute('SELECT html FROM versions WHERE lecture=? AND revision=1', ('2_1',)).fetchone()
        self.assertIn('Первая версия', old['html'])


if __name__ == '__main__':
    unittest.main()

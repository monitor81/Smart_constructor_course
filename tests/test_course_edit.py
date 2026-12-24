"""Course map edits use temporary copies of the real Markdown file."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from services import course_map
from services.course_parser import read_course
from services.presentation_generator import make_prompt
from services.theory import FIELDS, lecture_context

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'docs' / 'Карта_курса.md'


class CourseEditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.root = Path(self.temp.name)
        (self.root / 'docs').mkdir()
        self.path = self.root / 'docs' / 'Карта_курса.md'
        shutil.copyfile(SOURCE, self.path)
        self.original = self.path.read_bytes()

    def tearDown(self):
        self.temp.cleanup()

    def snapshot(self):
        return course_map.snapshot(self.path)

    def save(self, snapshot):
        return course_map.save(self.path, snapshot['revision'], snapshot['map'])

    def archives(self):
        return list((self.path.parent / 'archive' / 'course-map').glob('*.md'))

    def test_edit_archive_and_generation_context(self):
        s = self.snapshot()
        lecture = s['map']['topics'][1]['lectures'][0]
        lecture['title'] = 'Новое название 2.1'
        body = 'Первый абзац. $E=mc^2$\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n[Источник](https://example.org)'
        next(x for x in lecture['sections'] if x['title'] == 'Содержание и объяснения')['markdown'] = body
        self.assertTrue(self.save(s)['changed'])
        self.assertEqual(self.archives()[0].read_bytes(), self.original)
        text = self.path.read_text(encoding='utf-8')
        self.assertIn('[2.1 · Новое название 2.1](#lecture-2-1)', text)
        self.assertIn('<a id="lecture-2-1"></a>', text)
        self.assertIn('## Решение об утверждении', text)
        actual = next(l for l in read_course(self.path)['lectures'] if l['id'] == '2_1')
        self.assertEqual(lecture_context(actual)['Содержание и объяснения'], body)
        self.assertIn(body, make_prompt(ROOT / 'interactive-presentations', actual, ''))
        self.assertEqual(actual['title'], lecture['title'])

    def test_move_delete_and_reserved_ids(self):
        s = self.snapshot()
        topics = s['map']['topics']
        moved = topics[1]['lectures'].pop(0)
        topics[2]['lectures'].append(moved)
        topics[0], topics[2] = topics[2], topics[0]
        self.save(s)
        again = self.snapshot()
        target = next(t for t in again['map']['topics'] if t['number'] == '3')
        self.assertEqual(target['lectures'][-1]['id'], '2_1')
        target['lectures'].pop()
        self.save(again)
        third = self.snapshot()
        self.assertIn('2_1', third['reserved']['lectures'])
        third['map']['topics'][0]['lectures'].append(moved)
        with self.assertRaisesRegex(ValueError, 'уже использовался'):
            self.save(third)
        moved['id'] = '2_99'
        for section in moved['sections']:
            section['index'] = None
        self.save(third)
        self.assertIn('2_99', self.snapshot()['reserved']['lectures'])

    def test_unknown_content_and_optional_sections(self):
        source = self.original.decode('utf-8')
        source = source.replace('## Тема 1.', '<!-- неизвестные данные -->\n\n## Тема 1.', 1)
        source = source.replace('#### Цель лекции', '#### Неизвестный раздел\n\nТекст $x^2$.\n\n#### Цель лекции', 1)
        self.path.write_bytes(source.encode('utf-8'))
        s = self.snapshot()
        lecture = s['map']['topics'][0]['lectures'][0]
        lecture['sections'].append({'index': None, 'title': 'Примечание', 'markdown': '~~~\n#### Код\n~~~'})
        s['map']['title'] = 'Проверка карты'
        self.save(s)
        out = self.path.read_text(encoding='utf-8')
        self.assertIn('<!-- неизвестные данные -->', out)
        self.assertIn('#### Неизвестный раздел\n\nТекст $x^2$.', out)
        self.assertIn('~~~\n#### Код\n~~~', out)
        self.assertIn('## Решение об утверждении', out)
        self.assertEqual(read_course(self.path)['title'], 'Проверка карты')

    def test_noop_conflict_and_failed_archive(self):
        s = self.snapshot()
        self.assertFalse(self.save(s)['changed'])
        self.assertEqual(self.archives(), [])
        s['map']['title'] = 'Изменение'
        with patch.object(course_map, 'archive_copy', side_effect=OSError('Нет доступа')):
            with self.assertRaisesRegex(OSError, 'Нет доступа'):
                self.save(s)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.path.write_bytes(self.original + b'\n')
        with self.assertRaises(course_map.CourseConflict):
            self.save(s)
        self.assertEqual(self.path.read_bytes(), self.original + b'\n')

    def test_failed_replace_and_invalid_content_keep_current_file(self):
        s = self.snapshot()
        s['map']['title'] = 'Изменение'
        with patch.object(course_map.os, 'replace', side_effect=OSError('Файл занят')):
            with self.assertRaisesRegex(OSError, 'Файл занят'):
                self.save(s)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.archives()[0].read_bytes(), self.original)
        self.assertEqual(list(self.path.parent.glob('.course-map-*')), [])
        s['map']['topics'][0]['lectures'][0]['sections'] = []
        with self.assertRaisesRegex(ValueError, 'обязательные'):
            self.save(s)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_existing_orphan_material_ids_are_reserved(self):
        (self.root / 'presentations' / 'lecture_2_77').mkdir(parents=True)
        (self.root / '.studio-work' / 'theory' / 'lectures' / '2_78').mkdir(parents=True)
        s = self.snapshot()
        self.assertTrue({'2_77', '2_78'} <= set(s['reserved']['lectures']))
        new = {'id': '2_77', 'title': 'Новая', 'minutes': 20,
               'sections': [{'index': None, 'title': f, 'markdown': 'Текст'} for f in FIELDS]}
        s['map']['topics'][1]['lectures'].append(new)
        with self.assertRaisesRegex(ValueError, 'уже использовался'):
            self.save(s)

    def test_course_metadata_and_approval_notes(self):
        s = self.snapshot()
        program = next(m for m in s['map']['metadata'] if m['title'] == 'Программа')
        program['value'] = 'v3 (data/course_v3.docx)'
        note = next(n for n in s['map']['notes'] if n['title'] == 'Решение об утверждении')
        note['markdown'] = 'Замечание преподавателя.\n\n- Проверить источники.'
        self.save(s)
        again = self.snapshot()['map']
        self.assertIn(program, again['metadata'])
        self.assertIn(note, again['notes'])
        self.assertEqual(self.archives()[0].read_bytes(), self.original)


if __name__ == '__main__':
    unittest.main()

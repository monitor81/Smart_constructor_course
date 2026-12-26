import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from services.course_parser import read_course
from services.course_hours import report, document


class CourseHoursTests(unittest.TestCase):
    def test_lab_and_practice_are_alternatives(self):
        course = read_course(Path(__file__).resolve().parents[1] / 'docs' / 'Карта_курса.md')
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'hours.json'
            data = report(course, path)
            for row in data['rows'].values():
                row.update(lecture='1', self='0')
                if 'practice' in row:
                    row['practice'] = '0'
            data['rows']['2_1'].update(lab='1,15', practice='')
            data['rows']['2_2']['practice'] = '2'
            data['rows']['3_1'].update(lab='1', practice='3')
            totals = report(course, path, data)['totals']
            self.assertEqual(totals['combined'], {'value': '7,15', 'partial': False})
            self.assertEqual(totals['total'], {'value': '20,15', 'partial': False})

    def test_roundtrip(self):
        course = read_course(Path(__file__).resolve().parents[1] / 'docs' / 'Карта_курса.md')
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'hours.json'
            data = report(course, path)
            rows = data['rows']
            rows['2_1'].update(lecture='0', practice='0.15', self='2', work='Один & два\nТри')
            rows['2_2'].update(practice='0,15', self='4')
            rows['3_1']['practice'] = '4'
            self.assertNotIn('practice', rows['3_2'])
            saved = report(course, path, data)
            self.assertEqual(saved['totals']['practice']['value'], '4,3')
            self.assertEqual(saved['totals']['total'], {'value': '10,3', 'partial': True})
            self.assertNotIn('lab', saved['totals'])
            self.assertEqual(saved['rows']['2_1']['lecture'], '0')
            self.assertEqual(saved['rows']['2_2']['lecture'], '')
            with self.assertRaises(ValueError):
                report(course, path, data)
            saved['rows']['2_1']['lab'] = '-1'
            with self.assertRaises(ValueError):
                report(course, path, saved)
            course['topics'][2]['lectures'].reverse()
            current = report(course, path)
            self.assertEqual(current['rows']['3_2']['practice'], '4')
            with ZipFile(BytesIO(document(course, current))) as z:
                xml = ET.fromstring(z.read('word/document.xml'))
                self.assertIn('Один & два', ''.join(xml.itertext()))
                self.assertIn('10,3', ''.join(xml.itertext()))
                self.assertTrue(xml.findall('.//{*}br'))

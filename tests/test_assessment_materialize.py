from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from assessment_fixture import fixture, wait
from services import assessment_export as exports


class AssessmentMaterializeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.service, _, self.models, _ = fixture(self.root)
        self.draft = wait(self.service, self.service.start('basic', '1', {'model': self.models[0]}))

    def tearDown(self):
        self.temp.cleanup()

    def test_approval_does_not_replace_existing_zip(self):
        d = self.draft
        folder = self.service.folder / 'files' / d['id'] / str(d['revision'])
        archive = folder / 'topic-1-basic-variant-1.zip'
        original = archive.read_bytes()
        # A Windows application may hold the archive open without delete sharing.
        with archive.open('rb'), patch('os.replace', side_effect=PermissionError('locked')):
            result = self.service.decide(d['id'], d['revision'], True)
        self.assertEqual(result['status'], 'approved')
        self.assertEqual(archive.read_bytes(), original)

    @unittest.skipUnless(os.name == 'nt', 'Windows file sharing')
    def test_approval_with_windows_exclusive_zip_handle(self):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                       wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        d = self.draft
        archive = self.service.folder / 'files' / d['id'] / str(d['revision']) / 'topic-1-basic-variant-1.zip'
        handle = kernel.CreateFileW(str(archive), 0x80000000, 0x00000001, None, 3, 0x80, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self.assertEqual(self.service.decide(d['id'], d['revision'], True)['status'], 'approved')
        finally:
            kernel.CloseHandle(handle)

    def test_legacy_folder_and_changed_content_are_preserved(self):
        d = self.draft
        folder = self.service.folder / 'files' / d['id'] / str(d['revision'])
        archive = folder / 'topic-1-basic-variant-1.zip'
        original = archive.read_bytes()
        content = {**d['content'], 'title': 'Другая редакция'}
        exports.materialize(self.service.folder, d['id'], d['revision'], 'basic', content, d['metadata'])
        self.assertEqual(archive.read_bytes(), original)
        self.assertTrue(list(folder.parent.glob(str(d['revision']) + '-*')))

    def test_failed_publication_leaves_saved_draft_available(self):
        d = self.draft
        content = {**d['content'], 'title': 'Ручная правка'}
        with patch('services.assessment_export.os.rename', side_effect=PermissionError('locked')), \
                patch('services.assessment_export.time.sleep'):
            with self.assertRaisesRegex(ValueError, 'Не удалось записать файлы редакции'):
                self.service.save(d['id'], d['revision'], content)
        saved = self.service.get(d['id'])
        self.assertEqual(saved['revision'], d['revision'])
        self.assertEqual(saved['content'], d['content'])
        self.assertFalse(list((self.service.folder / 'files' / d['id']).glob('.revision-*')))

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.runtime import project_id, source_version
from scripts import launch


class RuntimeTests(unittest.TestCase):
    def test_source_version_changes_with_runtime_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'scripts').mkdir()
            (root / 'app.py').write_text('first', encoding='utf-8')
            (root / 'scripts/launch.py').write_text('launcher', encoding='utf-8')
            original = source_version(root)
            (root / 'app.py').write_text('second', encoding='utf-8')
            self.assertNotEqual(original, source_version(root))
            self.assertEqual(project_id(root), project_id(root / '.'))

    def test_launcher_never_stops_another_project(self):
        with patch('scripts.launch.urllib.request.urlopen') as request:
            self.assertFalse(launch.stop_stale_server({'project': 'other', 'shutdown_token': 'token'}))
            request.assert_not_called()


if __name__ == '__main__':
    unittest.main()

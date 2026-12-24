"""Identify the running project and the source version loaded by the server."""
import hashlib
from pathlib import Path


def project_id(root: Path) -> str:
    return hashlib.sha256(str(root.resolve()).encode('utf-8')).hexdigest()


def source_version(root: Path) -> str:
    files = [root / 'app.py', root / 'scripts' / 'launch.py']
    files += sorted((root / 'services').glob('*.py'))
    files += sorted((root / 'static' / 'js').glob('*.js'))
    files += sorted((root / 'templates').glob('*.html'))
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.relative_to(root).as_posix().encode('utf-8'))
        digest.update(file.read_bytes())
    return digest.hexdigest()

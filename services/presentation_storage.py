"""Project-local presentation storage and safe file operations."""
from pathlib import Path
import os
import re
import shutil
import tempfile
import time
import uuid


class Storage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.presentations = self.root / 'presentations'
        self.presentations.mkdir(exist_ok=True)
        if self.presentations.resolve() != self.root / 'presentations':
            raise ValueError('Каталог презентаций должен находиться в проекте')

    def folder(self, lecture_id: str) -> Path:
        if not re.fullmatch(r'\d+_\d+', lecture_id):
            raise ValueError('Некорректный номер лекции')
        path = (self.presentations / f'lecture_{lecture_id}').resolve()
        if path.parent != self.presentations.resolve() or path.name != f'lecture_{lecture_id}':
            raise ValueError('Недопустимый путь')
        return path

    @staticmethod
    def child(folder, *parts):
        target = folder.joinpath(*parts).resolve()
        if not target.is_relative_to(folder.resolve()):
            raise ValueError('Недопустимый путь к файлу')
        return target

    def exists(self, lecture_id):
        return self.child(self.folder(lecture_id), 'index.html').is_file()

    def read(self, lecture_id):
        return self.child(self.folder(lecture_id), 'index.html').read_text(encoding='utf-8')

    @staticmethod
    def atomic_write(path: Path, data: bytes):
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def save(self, lecture_id, html):
        folder = self.folder(lecture_id)
        file = self.child(folder, 'index.html')
        if file.exists():
            backup = self.child(folder, 'backup', f'{time.time_ns()}.html')
            self.atomic_write(backup, file.read_bytes())
        self.atomic_write(file, html.encode('utf-8'))

    def install(self, lecture_id, source: Path):
        target = self.folder(lecture_id)
        staging = self.presentations / ('.install-' + uuid.uuid4().hex)
        previous = self.presentations / ('.previous-' + uuid.uuid4().hex)
        for path in source.rglob('*'):
            if path.is_symlink():
                raise ValueError('Символические ссылки в результате запрещены')
        try:
            shutil.copytree(source, staging)
            if target.exists():
                target.rename(previous)
            try:
                staging.rename(target)
            except OSError:
                if previous.exists():
                    previous.rename(target)
                raise
            if previous.exists():
                backups = self.child(target, 'backup')
                backups.mkdir(exist_ok=True)
                previous.rename(backups / str(time.time_ns()))
        finally:
            if staging.exists() and staging.resolve().parent == self.presentations.resolve() and staging.name.startswith('.install-'):
                shutil.rmtree(staging)

    def mark_edited(self, lecture_id):
        self.atomic_write(self.child(self.folder(lecture_id), '.studio-edited'), b'1')

    def trash(self, lecture_id):
        folder = self.folder(lecture_id)
        if not folder.exists():
            raise FileNotFoundError()
        trash = self.child(self.presentations, '.trash')
        if trash.parent != self.presentations.resolve() or trash.name != '.trash':
            raise ValueError('Недопустимый путь к корзине')
        trash.mkdir(exist_ok=True)
        dest = trash / f'lecture_{lecture_id}_{uuid.uuid4().hex}'
        shutil.move(str(folder), str(dest))
        return dest.name

    def restore(self, name):
        if not re.fullmatch(r'lecture_\d+_\d+_[0-9a-f]{32}', name):
            raise ValueError('Некорректная запись корзины')
        source = self.child(self.presentations, '.trash', name)
        if source.name != name or source.parent.name != '.trash':
            raise ValueError('Недопустимая запись корзины')
        lecture_id = '_'.join(name.split('_')[1:3])
        dest = self.folder(lecture_id)
        if dest.exists():
            raise ValueError('Презентация уже существует')
        shutil.move(str(source), str(dest))

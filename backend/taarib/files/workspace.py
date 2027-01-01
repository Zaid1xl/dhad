"""Safe changes to a game's folder: nothing is written before its original is backed up."""

import contextlib
import hashlib
import os
import shutil
import time
from pathlib import Path

from . import fonts
from .text import FileError

_FONTS = ".dhad-fonts"  # a folder among the backups


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Workspace:
    """`backups` lies outside the game, so an update or reinstall cannot take the originals along."""

    def __init__(self, root: Path, backups: Path):
        self.root = root
        self.backups = backups

    def live(self, path: str) -> Path:
        full = (self.root / path).resolve()
        if not full.is_relative_to(self.root.resolve()) or full == self.root.resolve():
            raise FileError("outside")
        return full

    def backup(self, path: str) -> Path:
        self.live(path)  # rejects paths that leave the folder
        return self.backups / path

    def read(self, path: str) -> bytes:
        return _read(self.live(path))

    def read_backup(self, path: str) -> bytes:
        return _read(self.backup(path), "backup_missing")

    def keep(self, path: str, data: bytes) -> None:
        """Stores an original. A different one from before, such as from an older game version,
        is renamed rather than lost."""
        target = self.backup(path)
        if target.exists():
            old = target.read_bytes()
            if old == data:
                return
            target.replace(target.with_name(f"{target.name}.{sha(old)[:8]}.old"))
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            _write(target, data)
            if target.read_bytes() != data:
                raise OSError("the copy differs")
        except OSError as error:
            raise FileError("backup_failed", str(error))

    def keep_font(self, data: bytes) -> str:
        """Stores a copy of the user's own font, and returns its name for `font`."""
        name = sha(data)[:16] + (".otf" if data.startswith(b"OTTO") else ".ttf")
        try:
            (self.backups / _FONTS).mkdir(parents=True, exist_ok=True)
            _write(self.backups / _FONTS / name, data)
        except OSError as error:
            raise FileError("backup_failed", str(error))
        return name

    def font(self, choice: str, replaced: str) -> bytes:
        """`choice` is a bundled font or what `keep_font` returned."""
        if choice in fonts.BUNDLED:
            return fonts.replacement(choice, replaced)
        return fonts.replacement(str(self.backups / _FONTS / Path(choice).name), replaced)

    def write(self, path: str, data: bytes) -> None:
        target = self.live(path)
        try:
            _write(target, data)
        except PermissionError as error:
            raise FileError("access_denied", str(error))
        except OSError as error:
            raise FileError("write_failed", str(error))

    def create(self, path: str, data: bytes) -> bool:
        """Writes a file that the game never had. True when its folder is new as well."""
        folder = self.live(path).parent
        new = not folder.exists()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except PermissionError as error:
            raise FileError("access_denied", str(error))
        except OSError as error:
            raise FileError("write_failed", str(error))
        try:
            self.write(path, data)
        except FileError:
            if new:
                self._remove_folder(folder)
            raise
        return new

    def remove(self, path: str, folder_too: bool) -> None:
        """Takes away what `create` made. The folder stays if anything else is in it."""
        target = self.live(path)
        try:
            target.unlink(missing_ok=True)
        except PermissionError as error:
            raise FileError("access_denied", str(error))
        except OSError as error:
            raise FileError("write_failed", str(error))
        if folder_too:
            self._remove_folder(target.parent)

    @staticmethod
    def _remove_folder(folder: Path) -> None:
        with contextlib.suppress(OSError):  # not empty
            folder.rmdir()

    def forget(self) -> None:
        shutil.rmtree(self.backups, ignore_errors=True)


def _read(path: Path, missing: str = "file_missing") -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise FileError(missing, str(path))
    except PermissionError as error:
        raise FileError("access_denied", str(error))
    except OSError as error:
        raise FileError("file_missing", str(error))


def _write(path: Path, data: bytes) -> None:
    """All or nothing: a crash halfway leaves the old file."""
    draft = path.with_name(path.name + ".taarib-new")
    try:
        with draft.open("wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        for wait in (0.1, 0.2, 0.4, 0.8, None):
            try:
                os.replace(draft, path)
                break
            except PermissionError:  # often only a virus scanner that is reading the file just now
                if wait is None:
                    raise
                time.sleep(wait)
    finally:
        with contextlib.suppress(OSError):
            draft.unlink(missing_ok=True)

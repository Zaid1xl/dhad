"""Safe changes to a game's folder: nothing is written before its original is backed up."""

import contextlib
import hashlib
import os
import shutil
from pathlib import Path

from .text import FileError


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

    def write(self, path: str, data: bytes) -> None:
        target = self.live(path)
        try:
            _write(target, data)
        except PermissionError as error:
            raise FileError("access_denied", str(error))
        except OSError as error:
            raise FileError("write_failed", str(error))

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
        os.replace(draft, path)
    finally:
        with contextlib.suppress(OSError):
            draft.unlink(missing_ok=True)

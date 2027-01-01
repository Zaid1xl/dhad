"""The text inside an Unreal game's archives, and the small archive that puts Arabic over it.

A file inside an archive is named "<archive>|<path in the game>". Windows allows no "|" in names.
"""

import re
from functools import lru_cache
from pathlib import Path, PurePosixPath

from ..text import FileError
from .iostore import beside
from .pak import Pak, PakError, build, parse_key, version_for

SEPARATOR = "|"
# Unreal reads archives in every folder below Paks, and "_P" ones after, and so over, the others.
PATCH = "~mods/Dhad_Arabic_P.pak"
_ERRORS = {"locked": "pak_locked", "bad_key": "pak_key", "compression": "pak_compression"}


def split(path: str) -> tuple[str, str]:
    """(archive, path inside), or (path, "") for an ordinary file."""
    archive, _, inner = path.partition(SEPARATOR)
    return archive, inner


def patch_for(archive: str) -> str:
    """Where the Arabic for an archive goes: below the Paks folder that holds it."""
    parts = PurePosixPath(archive).parts[:-1]
    paks = next((n for n in range(len(parts), 0, -1) if parts[n - 1].lower() == "paks"), len(parts))
    return "/".join([*parts[:paks], PATCH])


def is_patch(path: str) -> bool:
    return path.lower().endswith(PATCH.lower().rsplit("/", 1)[-1])


def check_key(text: str) -> str:
    """The key as it is saved. Empty: none."""
    if not text.strip():
        return ""
    try:
        return parse_key(text).hex()
    except PakError:
        raise FileError("pak_key")


def _problem(error: PakError) -> FileError:
    return FileError(_ERRORS.get(error.code, "pak_damaged"), str(error))


@lru_cache(8)
def _open(path: str, changed: int, size: int, key: str) -> Pak:
    return Pak(Path(path), bytes.fromhex(key) if key else None)


@lru_cache(16)
def _member(path: str, changed: int, size: int, key: str, inner: str) -> bytes:
    pak = _open(path, changed, size, key)
    name = next((n for n in pak.names() if pak.full(n) == inner), None)
    if name is None:
        raise FileError("file_missing", inner)
    return pak.read(name)


def _stamp(path: Path, key: str) -> tuple[str, int, int, str]:
    try:
        info = path.stat()
    except OSError as error:
        raise FileError("file_missing", str(error))
    return str(path), info.st_mtime_ns, info.st_size, key


def open_pak(path: Path, key: str) -> Pak:
    """Raises PakError, which the search for text tells apart."""
    return _open(*_stamp(path, key))


def read(path: Path, inner: str, key: str) -> bytes:
    """One file from an archive. The last ones are remembered while the archive stays the same."""
    try:
        return _member(*_stamp(path, key), inner)
    except PakError as error:
        raise _problem(error)
    except OSError as error:
        raise FileError("access_denied", str(error))


def pack(archive: Path, key: str, files: dict[str, bytes]) -> bytes:
    """The archive with the Arabic, in a version that the game's engine reads."""
    try:
        return build(files, version_for(open_pak(archive, key)))
    except PakError as error:
        raise _problem(error)


def added(target: str, archive: Path) -> dict[str, bytes]:
    """Files that go with the patch at `target`, for the game to accept it: {path: content}"""
    return {str(PurePosixPath(target).with_suffix(end)): data for end, data in beside(archive).items()}


def order(path: str) -> tuple:
    """Archives the engine reads later come later. Their files win."""
    patch = re.search(r"(?:_(\d+))?_P\.pak$", path, re.IGNORECASE)
    return (int(patch[1] or 0) + 1 if patch else 0, path.lower())

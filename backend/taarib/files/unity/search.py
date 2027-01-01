"""Finds the fonts in all files of a Unity game."""

import os
from collections import OrderedDict
from pathlib import Path

from ..text import FileError
from . import embedded
from .embedded import SEPARATOR, Embedded
from .peek import MARKS, holds_fonts, version

_BUILT_IN = {"unity default resources", "unity_builtin_extra"}  # Unity's own, with a font of Windows
# Sound, video, programs and the like. Bundles can have any ending, or none.
_OTHER = (
    ".dll", ".exe", ".ress", ".resource", ".json", ".txt", ".xml", ".config", ".bank", ".wem", ".mp4", ".webm",
    ".ogg", ".wav", ".png", ".jpg", ".pdb", ".info", ".hash", ".manifest", ".ttf", ".otf", ".dat", ".taarib-new",
)  # fmt: skip
_SEEN: OrderedDict[tuple, list[Embedded]] = OrderedDict()  # by path, size and time
_REMEMBER = 50_000


def split(path: str) -> tuple[str, str]:
    """(file, key of the font in it). The key is "" for an ordinary path."""
    file, _, key = path.partition(SEPARATOR)
    return file, key


def find(root: Path) -> dict[str, list[Embedded]]:
    """{file: its fonts}, for files that have any."""
    found = {}
    for folder in _data_folders(root):
        for place, _, names in os.walk(folder):
            for name in names:
                if name.lower().endswith(_OTHER) or name in _BUILT_IN:
                    continue
                path = Path(place, name)
                if fonts := look(path):
                    found[path.relative_to(root).as_posix()] = fonts
    return dict(sorted(found.items()))


def _data_folders(root: Path) -> list[Path]:
    """Those with Unity's own files: "<Game>_Data", at most three folders down."""
    found, names_of_game = [], set(MARKS)
    for folder, below, names in os.walk(root):
        if not names_of_game.isdisjoint(names):
            found.append(Path(folder))
            below.clear()
        elif len(Path(folder).relative_to(root).parts) >= 3:
            below.clear()
    return found


def look(path: Path) -> list[Embedded]:
    try:
        facts = path.stat()
        mark = (str(path), facts.st_size, facts.st_mtime_ns)
        if (known := _SEEN.get(mark)) is not None:
            return known
        fonts = []
        if facts.st_size > 64 and holds_fonts(path):
            if facts.st_size > embedded.LARGEST:
                fonts = [Embedded("", path.name, "file", problem="unity_large")]
            else:
                fonts = embedded.read(path.read_bytes(), version(path))
    except (OSError, FileError):
        return []  # in use, or not what it seemed
    _SEEN[mark] = fonts
    if len(_SEEN) > _REMEMBER:
        _SEEN.popitem(last=False)
    return fonts

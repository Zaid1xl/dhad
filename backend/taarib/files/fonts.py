"""Finds a game's loose font files and says whether they can show Arabic."""

import io
import os
import re
from functools import lru_cache
from pathlib import Path

from fontTools.ttLib import TTFont, TTLibError

from .text import FileError

SUFFIXES = (".ttf", ".otf")
MAX_FILES = 200
_FOLDER = Path(__file__).with_name("bundled_fonts")
BUNDLED = {
    "cairo": {"name": "Cairo", "regular": "Cairo-Regular.ttf", "bold": "Cairo-Bold.ttf", "license": "Cairo-OFL.txt"},
    "tajawal": {"name": "Tajawal", "regular": "Tajawal-Regular.ttf", "bold": "Tajawal-Bold.ttf", "license": "Tajawal-OFL.txt"},
}  # fmt: skip
# One letter of each kind: plain, hamza, and the marks and punctuation every text needs.
_LETTERS = [ord(c) for c in "ابتثجحخدذرزسشصضطظعغفقكلمنهويىةءأإآؤئ،؟"]
# Joined shapes, which the legacy fix writes.
_SHAPES = [ord(c) for c in "ﺑﺒﺐﻛﻜﻚﻫﻬﻪﻳﻴﻲﻻﻼ"]


def find(root: Path) -> list[str]:
    found = []
    for folder, _, names in os.walk(root):
        for name in names:
            if name.lower().endswith(SUFFIXES):
                found.append((Path(folder) / name).relative_to(root).as_posix())
                if len(found) == MAX_FILES:
                    return found
    return sorted(found)


@lru_cache(64)
def letters(data: bytes) -> frozenset[int]:
    """The characters a font file can show."""
    try:
        with TTFont(io.BytesIO(data), lazy=True, fontNumber=0) as font:
            return frozenset(font.getBestCmap() or ())
    except (TTLibError, KeyError, AssertionError, OSError, ValueError, TypeError) as error:
        raise FileError("bad_font", str(error))


def covers(known) -> tuple[bool, bool]:
    """Whether these characters are enough for Arabic, and for the joined shapes of the legacy fix."""
    return all(c in known for c in _LETTERS), all(c in known for c in _SHAPES)


@lru_cache(512)
def _describe(data: bytes) -> dict:
    try:
        with TTFont(io.BytesIO(data), lazy=True) as font:
            letters = font.getBestCmap() or {}
            family = font["name"].getBestFamilyName() or ""
    except (TTLibError, KeyError, AssertionError, OSError, ValueError, TypeError) as error:
        raise FileError("bad_font", str(error))
    return {
        "family": family,
        "arabic": all(c in letters for c in _LETTERS),
        "shapes": all(c in letters for c in _SHAPES),
    }


def describe(data: bytes) -> dict:
    return dict(_describe(data))


def replacement(choice: str, replaced: str) -> bytes:
    """`choice` is a bundled font's id or the path of the user's own font."""
    if font := BUNDLED.get(choice):
        bold = re.search(r"bold|black|heavy|(?<![a-z])bd(?![a-z])", Path(replaced).stem, re.IGNORECASE)
        return (_FOLDER / font["bold" if bold else "regular"]).read_bytes()
    if not choice.lower().endswith(SUFFIXES):
        raise FileError("bad_font")
    try:
        data = Path(choice).read_bytes()
    except OSError as error:
        raise FileError("file_missing", str(error))
    if not describe(data)["arabic"]:
        raise FileError("font_no_arabic")
    return data


def license_text(choice: str) -> str:
    return (_FOLDER / BUNDLED[choice]["license"]).read_text(encoding="utf-8")

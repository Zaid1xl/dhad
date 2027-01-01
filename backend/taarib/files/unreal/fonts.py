"""Arabic letters for the fonts inside an Unreal game's archives.

Unreal keeps a font's file as it is in a .ufont. A font with English letters but no Arabic ones, which
games often use for headings, gets those of another font: one of the game's own if there is any, else
Cairo. All that was in it stays, so English looks the same.
"""

import io
import re
import struct
from functools import lru_cache
from pathlib import Path

from fontTools import merge, subset
from fontTools.ttLib import TTFont
from fontTools.ttLib.scaleUpem import scale_upem

from .. import fonts
from ..text import FileError
from .game import is_patch, open_pak, order
from .pak import PakError

_MOST = 8_000_000  # larger ones hold Chinese, Japanese or Korean, or pictures
_MOST_FONTS = 40
_NOT_TEXT = re.compile(r"emoji|symbol|icon|cjk|awesome", re.IGNORECASE)
_ENGLISH = {*range(ord("A"), ord("Z") + 1), *range(ord("a"), ord("z") + 1)}
_ARABIC = [*range(0x600, 0x700), *range(0x750, 0x780), *range(0xFB50, 0xFE00), *range(0xFE70, 0xFEFD)]
_STARTS = (b"\0\1\0\0", b"true", b"OTTO")
# What a merged font needs of the other one, and what would no longer be right in it.
_NEEDED = {"GlyphOrder", "head", "hhea", "maxp", "OS/2", "hmtx", "cmap", "loca", "glyf", "name", "post", "GDEF", "GSUB", "GPOS"}  # fmt: skip
_STALE = ("DSIG", "LTSH", "VDMX", "hdmx", "vhea", "vmtx", "VORG", "STAT")
_METRICS = {
    "hhea": ("ascent", "descent", "lineGap"),
    "OS/2": ("sTypoAscender", "sTypoDescender", "sTypoLineGap", "usWinAscent", "usWinDescent", "usWeightClass",
             "fsSelection"),
}  # fmt: skip


def _unwrap(data: bytes) -> tuple[bytes, bytes, bytes] | None:
    """(what stands before the font, the font, what follows). None: not a single font."""
    if data[:4] in _STARTS:
        return b"", data, b""
    size = int.from_bytes(data[:4], "little")
    if data[4:8] in _STARTS and 4 + size <= len(data):
        return struct.pack("<I", size), data[4 : 4 + size], data[4 + size :]
    return None


def arabic(folder: Path, key: str, shapes: bool) -> tuple[dict[str, bytes], list[str]]:
    """The fonts of a Paks folder that lack Arabic, with it: {path in the game: file}, and the paths of
    those that could not get it. `shapes`: with the joined letters that the legacy fix writes."""
    paks = [p for p in folder.rglob("*") if p.suffix.lower() == ".pak" and not is_patch(p.name)]
    stamps = tuple((str(p), (info := p.stat()).st_mtime_ns, info.st_size) for p in sorted(paks, key=lambda p: order(p.as_posix())))  # fmt: skip
    done, failed = _arabic(stamps, key, shapes)
    return dict(done), list(failed)


@lru_cache(2)
def _arabic(paks: tuple, key: str, shapes: bool) -> tuple[dict[str, bytes], list[str]]:
    lacking, able = {}, []
    for path, (data, font) in _text_fonts([p for p, _, _ in paks], key).items():
        known = fonts.letters(font)
        letters, joined = fonts.covers(known)
        if letters and (joined or not shapes):
            able.append(font)
        elif known >= _ENGLISH and len(lacking) < _MOST_FONTS:
            lacking[path] = data
    donors = [(_weight(font), font) for font in able if _plain(font)]
    done, failed = {}, []
    for path, data in lacking.items():
        before, font, after = _unwrap(data)
        weight = _weight(font)
        if donors:
            donor = min(donors, key=lambda d: abs(d[0] - weight))[1]
        else:
            donor = fonts.replacement("cairo", "bold" if weight >= 600 else "regular")
        try:
            new = extend(font, donor)
        except Exception:  # fontTools raises all kinds of errors for the many odd fonts there are
            failed.append(path)
            continue
        done[path] = (struct.pack("<I", len(new)) if before else b"") + new + after
    return done, failed


def _text_fonts(paks: list[str], key: str) -> dict[str, tuple[bytes, bytes]]:
    """{path in the game: (file, the font in it)}. Those of the engine are only for its own tools."""
    found = {}
    for path in paks:
        try:
            pak = open_pak(Path(path), key)
        except (PakError, FileError, OSError):
            continue
        for name in pak.names():
            full = pak.full(name)
            if not full.lower().endswith((".ufont", *fonts.SUFFIXES)) or full.startswith("Engine/"):
                continue
            if _NOT_TEXT.search(full.rpartition("/")[2]):
                continue
            try:
                data = pak.read(name, _MOST)
                if parts := _unwrap(data):
                    fonts.letters(parts[1])  # raises if it is damaged
                    found[full] = (data, parts[1])
            except (PakError, FileError, OSError):
                continue
    return found


def _weight(font: bytes) -> int:
    with TTFont(io.BytesIO(font), lazy=True) as opened:
        return opened["OS/2"].usWeightClass if "OS/2" in opened else 400


def _plain(font: bytes) -> bool:
    """Ordinary outlines, the only kind that can be merged."""
    with TTFont(io.BytesIO(font), lazy=True) as opened:
        return "glyf" in opened and "fvar" not in opened


def extend(font: bytes, donor: bytes) -> bytes:
    """`font` with the Arabic letters of `donor`. Everything else, line height included, stays."""
    if not _plain(font):
        raise ValueError("the outlines are of another kind")
    base, other = TTFont(io.BytesIO(font)), TTFont(io.BytesIO(donor))
    had = base.getBestCmap()
    if other["head"].unitsPerEm != base["head"].unitsPerEm:
        scale_upem(other, base["head"].unitsPerEm)
    options = subset.Options(hinting=False, notdef_outline=True)
    # A font with some Arabic already has its rules for joining. Two sets would get in each other's way.
    options.layout_features = [] if 0x628 in had else ["*"]
    letters = subset.Subsetter(options)
    letters.populate(unicodes=[c for c in _ARABIC if c not in had])
    letters.subset(other)
    for tag in _STALE:
        if tag in base:
            del base[tag]
    for tag in set(other.keys()) - _NEEDED:
        del other[tag]
    files = [io.BytesIO(), io.BytesIO()]
    base.save(files[0])
    other.save(files[1])
    merged = merge.Merger().merge(files)
    for table, names in _METRICS.items():
        for name in names:
            if table in base and hasattr(base[table], name):
                setattr(merged[table], name, getattr(base[table], name))
    out = io.BytesIO()
    merged.save(out)
    _check(base, had, out.getvalue())
    return out.getvalue()


def _check(base: TTFont, had: dict[int, str], data: bytes) -> None:
    new = TTFont(io.BytesIO(data), lazy=True)
    now = new.getBestCmap()
    if not fonts.covers(now)[0]:
        raise ValueError("letters are missing")
    if any(c not in now or new["hmtx"][now[c]][0] != base["hmtx"][name][0] for c, name in had.items()):
        raise ValueError("other letters changed")

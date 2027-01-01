"""Reads the fonts in a Unity file, and writes the file again with Arabic letters in them.

Two kinds of font show text in Unity games:

- Font: a whole .ttf or .otf file, drawn by the game as it runs. The file is exchanged.
- TMP_FontAsset (TextMeshPro): a texture with drawn letters, and a table of where each one is.
  "Dynamic" ones draw missing letters themselves from a Font, so they are emptied and get a larger
  texture. "Static" ones have only what was drawn in advance. They keep it all, and the Arabic letters
  are drawn into space added to their texture.
"""

import contextlib
import io
import threading
import unicodedata
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from struct import unpack_from

import lz4.block
import numpy as np
import UnityPy
from UnityPy.helpers import CompressionHelper
from UnityPy.helpers.TypeTreeHelper import write_typetree
from UnityPy.streams import EndianBinaryReader, EndianBinaryWriter

from .. import fonts
from ..text import FileError
from . import checksum, drawing, layouts, peek
from .peek import TMP_FONT

_LOCK = threading.Lock()  # around settings of UnityPy that every file shares
SEPARATOR = "|"
LARGEST = 1_500_000_000  # bytes. Everything is held in memory
_BLOCK = 1 << 17  # Unity's own size for LZ4
_ATLAS = 2048  # room for some 500 letters at the usual size
_ALPHA8, _R8 = 1, 63  # formats of a texture with one byte for each pixel
_MARK = b"\x05\0\0\x001.1.0\0\0\0"  # the version in every TMP_FontAsset since Unity 2018.3
_STATIC, _DYNAMIC, _BITMAP_KIND = 0, 1, 2
_DYNAMIC_FONT = -2  # m_ConvertCase of a Font that is drawn as the game runs
# What a font needs for Arabic text with numbers, punctuation and English names in it.
_WANTED = [
    *range(0x20, 0x7F), *range(0xA0, 0x100), *range(0x2010, 0x2027), 0x2030, 0x2039, 0x203A, 0x20AC, 0x2122,
    *range(0x600, 0x700), *range(0xFB50, 0xFE00), *range(0xFE70, 0xFF00),
]  # fmt: skip


@dataclass
class Embedded:
    """`key` names the font within its file. `linked` are the fonts that must change together with it."""

    key: str
    name: str
    kind: str  # font, tmp_dynamic, tmp_static, or file for one that is too large to look into
    family: str = ""
    arabic: bool = False
    shapes: bool = False
    suggested: bool = False
    problem: str = ""
    linked: list[str] = field(default_factory=list)


def _load(data: bytes, version: str):
    """`version` is for files that do not say which Unity they were made with."""
    try:
        with _LOCK, contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            UnityPy.config.FALLBACK_UNITY_VERSION = version or None
            env = UnityPy.load(data)
        assets = [asset for asset in env.assets if asset.objects]
        if env.file in assets:
            env.file.name = ""  # UnityPy makes one up, a new one each time
        return env, assets
    except Exception as error:  # of any kind, from a library that reads what others wrote
        raise FileError("unity_unreadable", f"{type(error).__name__}: {error}")


def _key(asset, number: int) -> str:
    return f"{asset.name or ''}#{number}"


def _tmp(asset, reader, scripts: dict[int, str]) -> tuple[dict, str] | None:
    """The values and layout of a TMP_FontAsset, None for other objects."""
    if reader.type.name != "MonoBehaviour":
        return None
    raw = bytes(reader.get_raw_data())
    kind = getattr(reader.serialized_type, "script_id", None)
    here, script = unpack_from("<iq", raw, 16)
    known = kind in TMP_FONT or (here == 0 and scripts.get(script) == "TMP_FontAsset")
    if not known and _MARK not in raw[:256]:
        return None
    found = layouts.read(raw)
    if found and "m_fontInfo" in found[0]:
        return found
    return ({"m_Name": _name(raw)}, "") if known else None


def _name(raw: bytes) -> str:
    size = unpack_from("<i", raw, 28)[0]
    return raw[32 : 32 + size].decode("utf-8", "replace") if 0 <= size < 200 else ""


def _scripts(asset) -> dict[int, str]:
    return {n: o.read().m_ClassName for n, o in asset.objects.items() if o.type.name == "MonoScript"}


def _font_data(font) -> bytes:
    data = font.m_FontData or b""
    return data if isinstance(data, bytes) else np.asarray(data, np.int16).astype(np.uint8).tobytes()


def _source(values: dict) -> int | None:
    """The Font in the same file that a dynamic TMP_FontAsset draws from."""
    source = values.get("m_SourceFontFile") or {"m_FileID": 1, "m_PathID": 0}
    if values.get("m_AtlasPopulationMode") != _DYNAMIC or source["m_FileID"] or not source["m_PathID"]:
        return None
    return source["m_PathID"]


def _atlas(values: dict) -> dict:
    drawn = [t for t in values.get("m_AtlasTextures", []) if t["m_PathID"]]
    return drawn[0] if drawn else values["atlas"]


def _letters(values: dict) -> set[int]:
    if "m_CharacterTable" in values:
        return {c["m_Unicode"] for c in values["m_CharacterTable"]}
    return {g["id"] for g in values["m_glyphInfoList"]}


def read(data: bytes, version: str = "") -> list[Embedded]:
    _, assets = _load(data, version)
    try:
        return [found for asset in assets for found in _read(asset)]
    except Exception as error:
        raise FileError("unity_unreadable", f"{type(error).__name__}: {error}")


def _read(asset) -> list[Embedded]:
    found: dict[int, Embedded] = {}
    scripts, behind = _scripts(asset), {}
    for number, reader in asset.objects.items():
        if reader.type.name == "Font":
            font = reader.read()
            entry = Embedded(_key(asset, number), font.m_Name, "font", next(iter(font.m_FontNames), ""))
            if not (data := _font_data(font)):
                if font.m_ConvertCase == _DYNAMIC_FONT:
                    continue  # Windows' own font of that name, which brings its Arabic letters
                entry.problem = "font_bitmap"
            else:
                _describe(entry, data)
            found[number] = entry
        elif tmp := _tmp(asset, reader, scripts):
            values, layout = tmp
            source = _source(values) if layout else None
            entry = Embedded(_key(asset, number), values["m_Name"], "tmp_dynamic" if source else "tmp_static")
            if not layout:
                entry.problem = "font_layout"
            elif source:
                behind[number] = source
            elif values.get("m_AtlasPopulationMode") == 2:  # a font of Windows
                continue
            else:
                entry.problem = _cannot_draw(asset, values)
                letters = _letters(values)
                entry.arabic, entry.shapes = fonts.covers(letters)
                entry.suggested = _suggest(entry.arabic, letters)
            found[number] = entry
    for number, source in behind.items():
        entry, font = found[number], found.get(source)
        if not font:
            entry.problem = "font_layout"
            continue
        entry.family, entry.arabic, entry.shapes = font.family, font.arabic, font.shapes
        entry.suggested, entry.problem = font.suggested, font.problem
        entry.linked.append(font.key)
        font.linked.append(entry.key)
    return list(found.values())


def _describe(entry: Embedded, data: bytes) -> None:
    try:
        letters = fonts.letters(data)
    except FileError:
        return  # a broken or unusual font can still be exchanged
    entry.arabic, entry.shapes = fonts.covers(letters)
    entry.suggested = _suggest(entry.arabic, letters)


def _suggest(arabic: bool, letters) -> bool:
    """Not fonts of symbols, nor those for Chinese, Japanese and Korean. Games keep them in reserve for
    signs that other fonts lack, and would lose those."""
    return not arabic and ord("a") in letters and not any(c in letters for c in (0x4E00, 0x3042, 0xAC00))


def _cannot_draw(asset, values: dict) -> str:
    place = _atlas(values)
    texture = asset.objects.get(place["m_PathID"]) if not place["m_FileID"] else None
    if not texture or texture.type.name != "Texture2D":
        return "font_layout"
    return "" if texture.read().m_TextureFormat in (_ALPHA8, _R8) else "font_layout"


# Writing


def patch(path: Path, data: bytes, chosen: dict[str, bytes]) -> bytes:
    """The file with the fonts `chosen` names drawn from the given font files. `path` is where the file
    lies, for textures kept beside it. Raises unless everything else stays exactly as it was."""
    version = peek.version(path)
    env, assets = _load(data, version)
    changed: dict[tuple[str, int], bytes] = {}
    missing = set(chosen)
    for asset in assets:
        here = {n: chosen[_key(asset, n)] for n in asset.objects if _key(asset, n) in chosen}
        if here:
            missing -= {_key(asset, n) for n in here}
            try:
                work = _Asset(env, asset, path.parent)
                work.change(here)
            except FileError:
                raise
            except Exception as error:  # a game's own variant of something
                raise FileError("font_layout", f"{type(error).__name__}: {error}")
            for number, raw in work.raw.items():
                asset.objects[number].set_raw_data(raw)
                changed[asset.name, number] = raw
    if missing:
        raise FileError("font_layout", ", ".join(sorted(missing)))
    try:
        if hasattr(env.file, "signature"):
            out = _bundle(env.file, {name for name, _ in changed}, peek.checksum(data), version)
        else:
            out = env.file.save()
    except FileError:
        raise
    except Exception as error:
        raise FileError("unity_unreadable", f"{type(error).__name__}: {error}")
    del env, assets
    before, after = _objects(data, version), _objects(out, version)
    if before | changed != after:
        raise FileError("unity_unreadable", "the new file differs in more than its fonts")
    return out


def _objects(data: bytes, version: str) -> dict[tuple[str, int], bytes]:
    _, assets = _load(data, version)
    return {(a.name, n): bytes(o.get_raw_data()) for a in assets for n, o in a.objects.items()}


def _bundle(bundle, changed: set[str], wanted: int, version: str) -> bytes:
    names = list(bundle.files)
    parts = [
        bytes(file.bytes if isinstance(file, (EndianBinaryReader, EndianBinaryWriter)) else file.save())
        for file in bundle.files.values()
    ]
    for which, name in enumerate(names):
        if name in changed and (slack := _slack(parts[which], version)):
            parts[which] = checksum.keep(parts, which, slack, wanted)
            break
    else:
        raise FileError("unity_unreadable", "no room for the checksum")
    for name, part in zip(names, parts, strict=True):
        flags, bundle.files[name] = bundle.files[name].flags, EndianBinaryReader(part)
        bundle.files[name].flags = flags
    flags = int(bundle.dataflags)
    with _LOCK:
        theirs = CompressionHelper.chunk_based_compress
        CompressionHelper.chunk_based_compress = _pack
        try:
            return bundle.save(packer=(flags & 0x280 | 0x43, 3))
        finally:
            CompressionHelper.chunk_based_compress = theirs


def _pack(data, flag: int, version: int) -> tuple[bytes, list]:
    """Like UnityPy's own, which leaves all but the first block unpacked."""
    blocks = [bytes(data[at : at + _BLOCK]) for at in range(0, len(data), _BLOCK)]
    with ThreadPoolExecutor(4) as threads:
        packed = list(threads.map(
            lambda b: lz4.block.compress(b, mode="high_compression", compression=9, store_size=False), blocks
        ))  # fmt: skip
    info, out = [], bytearray()
    for block, small in zip(blocks, packed, strict=True):
        smaller = len(small) < len(block)
        start = len(out) if version >= 9 else None
        out += small if smaller else block
        info.append(
            CompressionHelper.BlockInfo(
                len(block), len(small) if smaller else len(block), flag if smaller else flag & ~0x3F, start
            )
        )
        if version >= 9:
            out += bytes(-len(out) % 16)
    return bytes(out), info


def _slack(part: bytes, version: str) -> int:
    """Where four unused bytes lie between two objects, or 0."""
    _, assets = _load(part, version)
    places = sorted((o.byte_start, o.byte_size) for o in assets[0].objects.values())
    for (start, size), (following, _) in zip(places, places[1:], strict=False):
        if following - start - size >= 4 and part[following - 4 : following] == bytes(4):
            return following - 4
    return 0


class _Asset:
    def __init__(self, env, asset, folder: Path):
        self._env, self._asset, self._folder = env, asset, folder
        self.raw: dict[int, bytes] = {}
        self._scripts = _scripts(asset)

    def change(self, chosen: dict[int, bytes]) -> None:
        static: dict[int, list] = {}  # by texture, which several fonts can share
        for number, font in chosen.items():
            reader = self._asset.objects[number]
            if reader.type.name == "Font":
                self._exchange(reader, font)
                continue
            values, layout = _tmp(self._asset, reader, self._scripts) or ({}, "")
            if not layout:
                raise ValueError("unknown layout")
            if _source(values):
                self._empty(number, values, layout)
            else:
                static.setdefault(_atlas(values)["m_PathID"], []).append((number, values, layout, font))
        for texture, sharing in static.items():
            self._add(texture, sharing)

    # Objects that Unity itself describes

    def _values(self, number: int) -> dict:
        reader = self._asset.objects[number]
        values = reader.read_typetree()
        if self._bytes(number, values) != bytes(reader.get_raw_data()):
            raise ValueError(f"{reader.type.name} cannot be written safely")
        return values

    def _bytes(self, number: int, values: dict) -> bytes:
        reader = self._asset.objects[number]
        out = EndianBinaryWriter(endian=reader.reader.endian)
        write_typetree(values, reader._get_typetree_node(None), out, self._asset)
        return bytes(out.bytes)

    def _exchange(self, reader, font: bytes) -> None:
        number, raw, old = reader.path_id, bytes(reader.get_raw_data()), reader.read()
        was = _font_data(old)
        if not was:
            raise ValueError("this Font has no font file")
        if old.m_CharacterRects or old.m_ConvertCase != _DYNAMIC_FONT:
            values = self._values(number)
            values["m_CharacterRects"], values["m_KerningValues"] = [], []
            values["m_ConvertCase"] = _DYNAMIC_FONT
            raw = self._bytes(number, values)
        order = "little" if self._asset.header.endian == "<" else "big"
        held = len(was).to_bytes(4, order) + was
        at = raw.find(held)
        if at < 0 or at % 4:
            raise ValueError("font file not found")
        end = at + len(held) + (-len(held) % 4)
        self.raw[number] = (
            raw[:at] + len(font).to_bytes(4, order) + font + bytes(-len(font) % 4) + raw[end:]
        )

    # Dynamic TextMeshPro

    def _empty(self, number: int, values: dict, layout: str) -> None:
        """Its tables name letters by their place in the old font. The game fills them anew."""
        values["m_GlyphTable"], values["m_CharacterTable"] = [], []
        values["m_KerningTable"]["kerningPairs"] = []
        values["m_glyphInfoList"] = []
        for table in values["m_FontFeatureTable"]:
            values["m_FontFeatureTable"][table] = []
        values["m_FaceInfo"]["m_FaceIndex"] = 0
        width = max(_ATLAS, values["m_AtlasWidth"])
        height = max(_ATLAS, values["m_AtlasHeight"])
        values["m_AtlasWidth"], values["m_AtlasHeight"] = width, height
        values["m_UsedGlyphRects"] = []
        values["m_FreeGlyphRects"] = [{"m_X": 0, "m_Y": 0, "m_Width": width - 1, "m_Height": height - 1}]
        values["m_AtlasTextureIndex"] = 0
        if "m_IsMultiAtlasTexturesEnabled" in values:
            values["m_IsMultiAtlasTexturesEnabled"] = 1  # more textures once this one is full
        for place in values["m_AtlasTextures"]:
            if place["m_FileID"] or place["m_PathID"] not in self._asset.objects:
                continue
            texture = self._values(place["m_PathID"])
            # One without a size is made by the game. Others must have the new size already.
            if texture["m_Width"] > 1 and texture["m_Height"] > 1:
                self._draw_over(place["m_PathID"], texture, np.zeros((height, width), np.uint8))
            self._resize_materials(place["m_PathID"], width, height)
        self.raw[number] = layouts.write(values, layout)

    # Static TextMeshPro

    def _add(self, number: int, sharing: list) -> None:
        texture = self._values(number)
        if texture["m_TextureFormat"] not in (_ALPHA8, _R8):
            raise ValueError("texture format")
        old = self._pixels(texture)
        wide, high = old.shape[1], old.shape[0]
        for size in (1.0, 0.75, 0.5, 0.35, 0.25):
            plans = [self._plan(values, font, size) for _, values, _, font in sharing]
            if room := _room(wide, high, [item for _, plan in plans for item in plan]):
                break
        else:
            raise ValueError("no room in the texture")
        new_wide, new_high, places = room
        drawn = np.zeros((new_high, new_wide), np.uint8)
        drawn[:high, :wide] = old
        at = iter(places)
        for (font_number, values, layout, font), (margin, plan) in zip(sharing, plans, strict=True):
            scale = self._scale(values, number)
            placed = []
            for letter in plan:
                x, y = next(at)
                if letter.width:
                    full = drawing.letter(
                        font, letter.code, _point_size(values) * size, margin, _mode(values), scale * size if scale else 0
                    )
                    rows, columns = full.pixels.shape
                    drawn[y : y + rows, x : x + columns] = full.pixels
                placed.append((letter, x + margin, y + margin))
            _enter(values, placed, 1 / size, new_wide, new_high, high)
            self.raw[font_number] = layouts.write(values, layout)
        self._draw_over(number, texture, drawn)
        self._resize_materials(number, new_wide, new_high)

    def _plan(self, values: dict, font: bytes, size: float) -> tuple[int, list[drawing.Letter]]:
        margin = max(1, round(_padding(values) * size))
        there, has = _letters(values), fonts.letters(font)
        plan = []
        for code in _WANTED:
            if code in has and code not in there and unicodedata.category(chr(code)) not in ("Cf", "Cn", "Cc"):
                plan.append(drawing.letter(font, code, _point_size(values) * size, margin, 0, draw=False))
        return margin, plan

    def _scale(self, values: dict, texture: int) -> float:
        """How many pixels the distance in this font's texture spans, as its material says."""
        if not _mode(values) & 0x60:
            return 0
        place = values.get("m_Material") or values["material"]
        if not place["m_FileID"] and place["m_PathID"] in self._asset.objects:
            floats = self._asset.objects[place["m_PathID"]].read_typetree()["m_SavedProperties"]["m_Floats"]
            if (found := dict(_pairs(floats)).get("_GradientScale", 0)) > 0:
                return found
        return _padding(values) + 1

    # Textures and materials

    def _pixels(self, texture: dict) -> np.ndarray:
        wide, high = texture["m_Width"], texture["m_Height"]
        data, beside = bytes(texture["image data"]), texture.get("m_StreamData") or {"path": "", "size": 0}
        if not data and beside["size"]:
            data = self._beside(beside["path"], beside["offset"], beside["size"])
        if wide <= 1 or high <= 1:
            return np.zeros((0, 0), np.uint8)
        if len(data) < wide * high:
            raise ValueError("the texture is cut off")
        return np.frombuffer(data[: wide * high], np.uint8).reshape(high, wide)

    def _beside(self, path: str, offset: int, size: int) -> bytes:
        name = PurePosixPath(path).name
        if held := getattr(self._env.file, "files", {}).get(name):
            return bytes(held.bytes[offset : offset + size])
        try:
            with (self._folder / name).open("rb") as file:
                file.seek(offset)
                return file.read(size)
        except OSError as error:
            raise FileError("file_missing", str(error))

    def _draw_over(self, number: int, texture: dict, drawn: np.ndarray) -> None:
        high, wide = drawn.shape
        texture |= {"m_Width": wide, "m_Height": high, "m_CompleteImageSize": drawn.size, "image data": drawn.tobytes()}
        if "m_MipCount" in texture:
            texture["m_MipCount"] = 1
        if "m_MipMap" in texture:
            texture["m_MipMap"] = False
        if "m_StreamData" in texture:
            texture["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
        self.raw[number] = self._bytes(number, texture)

    def _resize_materials(self, texture: int, wide: int, high: int) -> None:
        for number, reader in self._asset.objects.items():
            if reader.type.name != "Material":
                continue
            saved = reader.read_typetree()["m_SavedProperties"]
            uses = (dict(_pairs(saved["m_TexEnvs"])).get("_MainTex") or {}).get("m_Texture")
            if not uses or uses["m_FileID"] or uses["m_PathID"] != texture:
                continue
            values = self._values(number)
            sizes = {"_TextureWidth": float(wide), "_TextureHeight": float(high)}
            values["m_SavedProperties"]["m_Floats"] = [
                (name, sizes.get(name, value)) for name, value in _pairs(values["m_SavedProperties"]["m_Floats"])
            ]
            self.raw[number] = self._bytes(number, values)


def _pairs(items) -> list[tuple]:
    return [(name if isinstance(name, str) else name["name"], value) for name, value in items]


def _point_size(values: dict) -> float:
    return values["m_FaceInfo"]["m_PointSize"] if "m_FaceInfo" in values else values["m_fontInfo"]["PointSize"]


def _padding(values: dict) -> int:
    return values["m_AtlasPadding"] if "m_AtlasPadding" in values else round(values["m_fontInfo"]["Padding"])


def _mode(values: dict) -> int:
    if "m_AtlasRenderMode" in values:
        return values["m_AtlasRenderMode"]
    return 0x10 if values["fontAssetType"] == _BITMAP_KIND else 0x20


def _room(wide: int, high: int, letters: list[drawing.Letter]):
    """(width, height, a place for each letter) of the smallest texture with the old one in its corner."""
    wide, high = max(wide, 0), max(high, 0)
    most = 4096 if max(wide, high) < 4096 else 8192
    sizes = [
        (w, h)
        for w in {wide or 256} | {2**n for n in range(8, 14)}
        for h in {high or 256} | {2**n for n in range(8, 14)}
        if max(wide, 1) <= w <= most and max(high, 1) <= h <= most
    ]
    order = sorted(range(len(letters)), key=lambda n: -letters[n].height)
    need = sum(_cell(x)[0] * _cell(x)[1] for x in letters)
    for w, h in sorted(sizes, key=lambda s: (s[0] * s[1], abs(s[0] - s[1]))):
        if w * h - wide * high < need:
            continue
        shelves = drawing.Shelves([(wide, 0, w - wide, high), (0, high, w, h - high)])
        places: list = [(0, 0)] * len(letters)
        for n in order:
            if letters[n].width:
                if not (place := shelves.place(*_cell(letters[n]))):
                    break
                places[n] = place
        else:
            return w, h, places
    return None


def _cell(letter: drawing.Letter) -> tuple[int, int]:
    return (letter.width + 2 * letter.margin + 1, letter.height + 2 * letter.margin + 1) if letter.width else (0, 0)


def _enter(values: dict, placed: list, scale: float, wide: int, high: int, was_high: int) -> None:
    """Adds the drawn letters to the font's tables."""
    if values.get("m_AtlasPopulationMode") == _DYNAMIC:  # names letters by their place in a font
        for table in values["m_FontFeatureTable"]:
            values["m_FontFeatureTable"][table] = []
    if "m_GlyphTable" not in values:
        for glyph in values["m_glyphInfoList"]:
            glyph["y"] += high - was_high  # counted from the top in these versions
        for letter, x, y in placed:
            values["m_glyphInfoList"].append({
                "id": letter.code, "x": float(x), "y": float(high - y - letter.height),
                "width": float(letter.width), "height": float(letter.height),
                "xOffset": float(letter.left), "yOffset": float(letter.top),
                "xAdvance": float(letter.advance), "scale": scale,
            })  # fmt: skip
        info = values["m_fontInfo"]
        info["AtlasWidth"], info["AtlasHeight"] = float(wide), float(high)
        info["CharacterCount"] = len(values["m_glyphInfoList"])
        return
    table = values["m_GlyphTable"]
    index = max((g["m_Index"] for g in table), default=0)
    extra = {"m_ClassDefinitionType": table[0]["m_ClassDefinitionType"] if table else 0} if (
        "m_UnitsPerEM" in values["m_FaceInfo"]
    ) else {}  # fmt: skip
    for letter, x, y in placed:
        index += 1
        place = (x, y, letter.width, letter.height) if letter.width else (0, 0, 0, 0)
        table.append({
            "m_Index": index,
            "m_Metrics": {
                "m_Width": float(letter.width), "m_Height": float(letter.height),
                "m_HorizontalBearingX": float(letter.left), "m_HorizontalBearingY": float(letter.top),
                "m_HorizontalAdvance": float(letter.advance),
            },
            "m_GlyphRect": dict(zip(("m_X", "m_Y", "m_Width", "m_Height"), place, strict=True)),
            "m_Scale": scale, "m_AtlasIndex": 0, **extra,
        })  # fmt: skip
        values["m_CharacterTable"].append(
            {"m_ElementType": 1, "m_Unicode": letter.code, "m_GlyphIndex": index, "m_Scale": 1.0}
        )
    values["m_AtlasWidth"], values["m_AtlasHeight"] = wide, high
    values["m_AtlasPopulationMode"] = _STATIC

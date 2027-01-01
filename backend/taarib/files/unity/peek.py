"""Says from the first bytes of a Unity file whether it can hold a font. Games have thousands."""

import io
import lzma
import re
import zlib
from pathlib import Path
from struct import unpack, unpack_from

import lz4.block

# What Unity calls the class TMP_FontAsset in its files: in TextMeshPro's package, in bundles of
# Unity 2019 and older, and in the version from before Unity included it.
TMP_FONT = {
    bytes.fromhex("95a18f96f4201d2d26ded9ca2123d2ad"),
    bytes.fromhex("8a3a4fd52f8be968f65f978e60af78e2"),
    bytes.fromhex("ae1aa9cff8e74e05bda618d71ba1842a"),
}
MARKS = ("globalgamemanagers", "data.unity3d", "mainData")  # only in the main folder of a game
_FONT, _BEHAVIOUR = 128, 114
_ENOUGH = 1 << 22  # the list of types is at the front. Few are longer than some kilobytes


def holds_fonts(path: Path) -> bool:
    """Also True when it cannot be told, so that a proper look follows. False for other files."""
    with path.open("rb") as file:
        start = file.read(64)
        if start.startswith(b"UnityFS\0"):
            try:
                return any(_types(part) for part in _bundled(file))
            except (ValueError, IndexError, EOFError, lzma.LZMAError, lz4.block.LZ4BlockError, OSError):
                return True
            except Exception:  # struct.error and the like: cut off or not what it seems
                return False
        if len(start) < 48 or start[16] not in (0, 1) or start[17:20] != b"\0\0\0":
            return False
        version = unpack_from(">I", start, 8)[0]
        if not 9 <= version < 100:
            return False
        size = unpack_from(">I", start, 20 if version >= 22 else 0)[0]
        file.seek(0)
        try:
            return _types(file.read(min(size + 64, _ENOUGH)))
        except Exception:
            return False


def _types(data: bytes) -> bool:
    """Whether a serialized file has a type of object that is a font."""
    version = unpack_from(">I", data, 8)[0]
    if not 9 <= version < 100:
        return False
    order = ">" if data[16] else "<"
    at = 48 if version >= 22 else 20
    at = data.index(b"\0", at) + 1  # Unity's version
    at += 4  # platform
    trees = version >= 13 and data[at] != 0
    at += version >= 13
    count = unpack_from(order + "i", data, at)[0]
    at += 4
    for _ in range(count):
        kind = unpack_from(order + "i", data, at)[0]
        at += 4 + (version >= 16) + 2 * (version >= 17)
        if kind == _FONT:
            return True
        if version >= 13:
            if (version < 16 and kind < 0) or (version >= 16 and kind == _BEHAVIOUR):
                if data[at : at + 16] in TMP_FONT:
                    return True
                at += 16
            at += 16
        if trees:
            if version < 12 and version != 10:
                return True
            nodes, letters = unpack_from(order + "2i", data, at)
            at += 8 + nodes * (32 if version >= 19 else 24) + letters
            if version >= 21:
                at += 4 + 4 * unpack_from(order + "i", data, at)[0]
    return False


def _unpack(data: bytes, size: int, method: int) -> bytes:
    if method == 0:
        return data
    if method == 1:
        known, packed = data[:5], data[5:]
        bits, window = known[0], unpack("<I", known[1:])[0]
        rule = {"id": lzma.FILTER_LZMA1, "dict_size": window, "lc": bits % 9, "lp": bits // 9 % 5, "pb": bits // 45}
        return lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[rule]).decompress(packed, size)
    if method in (2, 3):
        return lz4.block.decompress(data, size)
    raise ValueError("unknown compression")


def _table(file) -> tuple[int, list, list]:
    """(where the contents start, packed blocks, files in the bundle as (offset, name, kind))"""
    file.seek(8)
    version = unpack(">I", file.read(4))[0]
    for _ in range(2):  # versions of Unity
        while file.read(1) not in (b"\0", b""):
            pass
    _, packed, size, flags = unpack(">qIII", file.read(20))
    if version >= 7:
        file.seek(-file.tell() % 16, 1)
    at = file.tell()
    if flags & 0x80:
        file.seek(-packed, 2)
    info = _unpack(file.read(packed), size, flags & 0x3F)
    start = at if flags & 0x80 else file.tell()
    if flags & 0x200:
        start += -start % 16
    blocks, at = [], 20
    for _ in range(unpack_from(">I", info, 16)[0]):
        blocks.append(unpack_from(">IIH", info, at))
        at += 10
    parts, count = [], unpack_from(">I", info, at)[0]
    at += 4
    for _ in range(count):
        offset, _, kind = unpack_from(">qqI", info, at)
        end = info.index(b"\0", at + 20)
        parts.append((offset, info[at + 20 : end].decode(errors="replace"), kind))
        at = end + 1
    return start, blocks, parts


def _bundled(file: io.BufferedReader):
    """The beginning of each serialized file in a bundle."""
    start, blocks, parts = _table(file)
    for offset, name, kind in parts:
        if kind & 4 or not name.endswith((".resS", ".resource")):
            yield _section(file, start, blocks, offset)


def checksum(data: bytes) -> int:
    """CRC-32 of everything in a bundle."""
    file = io.BytesIO(data)
    start, blocks, _ = _table(file)
    file.seek(start)
    total = 0
    for size, packed, flags in blocks:
        total = zlib.crc32(_unpack(file.read(packed), size, flags & 0x3F), total)
    return total


def version(path: Path) -> str:
    """The Unity version of the game that `path` belongs to. Some files do not name it."""
    for folder in path.parents:
        for name in MARKS:
            try:
                with (folder / name).open("rb") as file:
                    start = file.read(128)
            except OSError:
                continue
            at = start.find(b"\0", 12) + 1 if start.startswith(b"UnityFS\0") else 0
            for place in (at, 48, 20):
                found = start[place : max(place, start.find(b"\0", place))]
                if re.fullmatch(rb"\d+\.\d+\.\d+[a-z]\d+.*", found):
                    return found.decode()
    return ""


def _section(file, start: int, blocks: list, wanted: int) -> bytes:
    """Unpacked bytes from `wanted` on, as many as the list of types needs."""
    found, here, need = b"", 0, _ENOUGH
    for size, packed, flags in blocks:
        if here + size > wanted and len(found) < need:
            file.seek(start)
            data = _unpack(file.read(packed), size, flags & 0x3F)
            found += data[max(0, wanted - here) :]
            if need == _ENOUGH and len(found) >= 48:
                version, long = unpack_from(">I", found, 8)[0], unpack_from(">I", found, 20)[0]
                need = min(_ENOUGH, (long if version >= 22 else unpack_from(">I", found)[0]) + 64)
        here += size
        start += packed
    return found

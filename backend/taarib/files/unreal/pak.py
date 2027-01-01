"""Unreal's .pak archives: reads single files out of one, and writes a small one of its own.

Every layout since version 3 (Unreal 4.0 to 5.x) can be read. Written archives are neither compressed
nor encrypted, in a version that the game's own engine reads.
"""

import base64
import binascii
import hashlib
import re
import struct
import subprocess
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .binary import BinaryError, Reader, string

MAGIC = 0x5A6F12E1
ROOT = "../../../"  # where Unreal mounts a game
MAX_INDEX = 500_000_000
_NAMES = 32  # bytes for the name of a compression method
_FOOTERS = [  # size of the whole footer, versions it belongs to, number of method names
    (221, (8, 10, 11, 12), 5),
    (222, (9,), 5),
    (189, (8,), 4),
    (61, (7,), 0),
    (45, (4, 5, 6), 0),
    (44, (1, 2, 3), 0),
]
_OODLE = Path(__file__).parent / "oodle" / "unpack.py"
_OLD_METHODS = {0: "", 1: "Zlib", 2: "Gzip", 4: "Custom"}


class PakError(Exception):
    """`code`: not_pak, damaged, unsupported, locked (needs a key), bad_key, compression"""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass
class Entry:
    offset: int
    size: int
    full_size: int
    method: int
    encrypted: bool = False
    block_size: int = 0
    blocks: list[tuple[int, int]] = field(default_factory=list)  # from the start of the entry


def parse_key(text: str) -> bytes:
    """AES-256 as hex, with or without 0x, or as base64."""
    plain = re.sub(r"\s", "", text)
    try:
        key = bytes.fromhex(re.sub(r"^0[xX]", "", plain))
    except ValueError:
        try:
            key = base64.b64decode(plain, validate=True)
        except binascii.Error:
            key = b""
    if len(key) != 32:
        raise PakError("bad_key")
    return key


def _decrypt(data: bytes, key: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return decryptor.update(data) + decryptor.finalize()


def _aligned(size: int) -> int:
    return (size + 15) & ~15


class Pak:
    """The list of files in one archive. Opening it reads only that list."""

    def __init__(self, path: Path, key: bytes | None = None):
        self.path = path
        self.key = key
        self._names: dict[str, Entry] = {}
        self._encoded = b""
        self._places: dict[str, int] = {}
        try:
            with path.open("rb") as file:
                self._read_footer(file)
                self._read_index(file)
        except (BinaryError, struct.error, UnicodeDecodeError, OverflowError) as error:
            raise PakError("damaged", str(error))

    def _read_footer(self, file) -> None:
        size = file.seek(0, 2)
        for length, versions, names in _FOOTERS:
            if length > size:
                continue
            file.seek(size - length)
            footer = file.read(length)
            before = length - 44 - names * _NAMES - (length == 222)
            magic, version = struct.unpack_from("<II", footer, before)
            if magic != MAGIC or version not in versions:
                continue
            self.version = version
            self.wide_method = not (version == 8 and names == 4)
            self.locked = version >= 4 and footer[before - 1] != 0
            self.index_offset, self.index_size = struct.unpack_from("<QQ", footer, before + 8)
            self.index_hash = footer[before + 24 : before + 44]
            tail = footer[length - names * _NAMES :] if names else b""
            self.methods = ["", *(tail[n : n + _NAMES].split(b"\0")[0].decode("latin-1") for n in range(0, len(tail), _NAMES))]  # fmt: skip
            if self.index_offset + self.index_size > size or self.index_size > MAX_INDEX:
                raise PakError("damaged")
            return
        raise PakError("not_pak")

    def _part(self, file, offset: int, size: int, digest: bytes) -> Reader:
        file.seek(offset)
        data = file.read(size)
        if self.locked:
            if not self.key:
                raise PakError("locked")
            if len(data) % 16:
                raise PakError("damaged")
            data = _decrypt(data, self.key)
        if hashlib.sha1(data).digest() != digest:
            raise PakError("bad_key" if self.locked else "damaged")
        return Reader(data)

    def _read_index(self, file) -> None:
        index = self._part(file, self.index_offset, self.index_size, self.index_hash)
        self.mount = index.string()
        if self.version < 10:
            for _ in range(index.count(40)):
                name = index.string()
                self._names[name] = self._entry(index)
            return
        index.one("I")  # number of files
        index.one("Q")  # seed of the path hashes
        if index.one("I"):
            index.take(36)  # hashes of the paths, for lookups without names
        if not index.one("I"):
            raise PakError("unsupported", "the archive lists no names")
        offset, size, digest = index.one("q"), index.one("q"), index.take(20)
        self._encoded = index.take(index.count())
        plain = [self._entry(index) for _ in range(index.count(40))]
        folders = self._part(file, offset, size, digest)
        for _ in range(folders.count(8)):
            folder = folders.string()
            for _ in range(folders.count(8)):
                name, place = folders.string(), folders.one("i")
                full = name if folder == "/" else folder + name
                if place >= 0:
                    self._places[full] = place
                elif -place - 1 < len(plain):
                    self._names[full] = plain[-place - 1]

    def _entry(self, reader: Reader) -> Entry:
        """An entry as older versions list it, and as it stands before each file's data."""
        offset, size, full_size = reader.unpack("QQQ")
        method = reader.one("I" if self.wide_method else "B")
        if self.version == 1:
            reader.one("Q")  # time
        reader.take(20)
        entry = Entry(offset, size, full_size, method)
        if self.version >= 3:
            if method:
                entry.blocks = [reader.unpack("QQ") for _ in range(reader.count(16))]
                if self.version < 5:  # counted from the start of the archive
                    entry.blocks = [(a - offset, b - offset) for a, b in entry.blocks]
            entry.encrypted = bool(reader.one("B") & 1)
            entry.block_size = reader.one("I")
        return entry

    def _decode(self, place: int) -> Entry:
        """An entry of version 10 and later, packed into as few bytes as possible."""
        reader = Reader(self._encoded, place)
        bits = reader.one("I")
        block_size = (bits & 0x3F) << 11
        if bits & 0x3F == 0x3F:
            block_size = reader.one("I")
        offset = reader.one("I" if bits >> 31 & 1 else "Q")
        full_size = reader.one("I" if bits >> 30 & 1 else "Q")
        method, count = bits >> 23 & 0x3F, bits >> 6 & 0xFFFF
        size = reader.one("I" if bits >> 29 & 1 else "Q") if method else full_size
        entry = Entry(offset, size, full_size, method, bool(bits >> 22 & 1), block_size)
        at = self._header(count if method else 0)
        if count == 1 and not entry.encrypted:
            entry.blocks = [(at, at + size)]
        else:
            for _ in range(count):
                length = reader.one("I")
                entry.blocks.append((at, at + length))
                at += _aligned(length) if entry.encrypted else length
        return entry

    def _header(self, blocks: int) -> int:
        """Size of the copy of the entry that stands before the data."""
        return 53 + (4 + 16 * blocks if blocks else 0) - (0 if self.wide_method else 3)

    # What callers need

    def names(self) -> list[str]:
        """Names as they are in the archive, relative to `mount`."""
        return [*self._places, *self._names]

    def full(self, name: str) -> str:
        """The path in the game, such as "MyGame/Content/Localization/Game/en/Game.locres"."""
        return (self.mount + name).removeprefix(ROOT).lstrip("/")

    def read(self, name: str, most: int = 100_000_000) -> bytes:
        try:
            entry = self._decode(self._places[name]) if name in self._places else self._names[name]
            if max(entry.full_size, entry.size) > most:
                raise PakError("unsupported", "too large")
            with self.path.open("rb") as file:
                return self._content(file, entry)
        except (BinaryError, struct.error, zlib.error) as error:
            raise PakError("damaged", str(error))

    def _content(self, file, entry: Entry) -> bytes:
        def take(start: int, size: int) -> bytes:
            file.seek(entry.offset + start)
            data = file.read(_aligned(size) if entry.encrypted else size)
            if entry.encrypted:
                if not self.key:
                    raise PakError("locked")
                data = _decrypt(data, self.key)
            return data[:size]

        if not entry.method:
            data = take(self._header(0), entry.size)
        else:
            if self.version >= 8:
                name = self.methods[entry.method] if entry.method < len(self.methods) else "?"
            else:
                name = _OLD_METHODS.get(entry.method, "?")
            blocks, left = [], entry.full_size
            for start, end in entry.blocks:
                size = min(left, entry.block_size or left) if len(entry.blocks) > 1 else left
                blocks.append((take(start, end - start), size))
                left -= size
            if name.lower() == "oodle":
                data = _oodle(blocks)
            else:
                data = b"".join(_decompress(name, packed, size) for packed, size in blocks)
        if len(data) != entry.full_size:
            raise PakError("damaged", "a file has the wrong length")
        return data


def _decompress(method: str, data: bytes, size: int) -> bytes:
    kind = method.lower()
    try:
        if kind in ("zlib", "gzip"):
            return zlib.decompress(data, 47)
        if kind == "zstd":
            import zstandard

            return zstandard.ZstdDecompressor().decompress(data, max_output_size=size)
        if kind == "lz4":
            return _lz4(data, size)
    except Exception as error:
        raise PakError("damaged", f"{method}: {error}")
    raise PakError("compression", method)


def _oodle(blocks: list[tuple[bytes, int]]) -> bytes:
    """Done by a program of its own: see oodle/unpack.py. Damaged data cannot take the app along."""
    sent = b"".join(struct.pack("<II", len(packed), size) + packed for packed, size in blocks)
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(_OODLE)],
            input=sent, capture_output=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as error:
        raise PakError("compression", f"Oodle: {error}")
    if done.returncode:
        raise PakError("damaged", f"Oodle: {done.stderr.decode(errors='replace')[-200:].strip()}")
    return done.stdout


def _lz4(data: bytes, size: int) -> bytes:
    out, at = bytearray(), 0

    def length(short: int) -> int:
        nonlocal at
        if short == 15:
            while True:
                at += 1
                short += data[at - 1]
                if data[at - 1] != 255:
                    break
        return short

    while at < len(data):
        token = data[at]
        at += 1
        count = length(token >> 4)
        out += data[at : at + count]
        at += count
        if at >= len(data):
            break
        back = data[at] | data[at + 1] << 8
        at += 2
        count = length(token & 15) + 4
        if not 0 < back <= len(out) or len(out) + count > size:
            raise BinaryError("bad LZ4 data")
        for _ in range(count):
            out.append(out[-back])
    return bytes(out)


# Writing


def version_for(pak: Pak) -> int:
    """A version that the engine which made `pak` can read, and that this module writes."""
    if pak.version >= 11:
        return pak.version
    if pak.version >= 8:
        return 8 if pak.wide_method else 7
    if pak.version < 3:
        raise PakError("unsupported", f"version {pak.version}")
    return pak.version


def build(files: dict[str, bytes], version: int) -> bytes:
    """An archive with `files` ({path in the game: content})."""
    out, listed = bytearray(), {}
    for name, data in sorted(files.items()):
        offset, digest = len(out), hashlib.sha1(data).digest()
        rest = struct.pack("<QQI", len(data), len(data), 0) + digest + struct.pack("<BI", 0, 0)
        out += struct.pack("<Q", 0) + rest + data
        listed[name] = (offset, len(data), struct.pack("<Q", offset) + rest)

    start = len(out)
    if version < 10:
        index = string(ROOT) + struct.pack("<I", len(listed))
        index += b"".join(string(name) + entry for name, (_, _, entry) in listed.items())
        out += index
    else:
        index = _new_index(listed, start, out, version)
    footer = struct.pack("<IIQQ", MAGIC, version, start, len(index)) + hashlib.sha1(index).digest()
    if version >= 4:
        footer = b"\0" + footer
    if version >= 7:
        footer = bytes(16) + footer
    if version >= 8:
        footer += bytes(5 * _NAMES)
    return bytes(out + footer)


def _new_index(listed: dict, start: int, out: bytearray, version: int) -> bytes:
    """The index of versions 11 and 12, appended to `out` with its two lookup tables."""
    encoded, places, seed = bytearray(), {}, zlib.crc32("".join(listed).encode())
    for name, (offset, size, _) in listed.items():
        places[name] = len(encoded)
        small = offset < 1 << 32
        encoded += struct.pack("<I", small << 31 | 1 << 30 | 1 << 29)
        encoded += struct.pack("<II" if small else "<QI", offset, size)

    hashes = struct.pack("<I", len(places))
    for name, place in places.items():
        hashes += struct.pack("<Qi", path_hash(name, seed), place)
    hashes += struct.pack("<I", 0)  # no list of folders beside the hashes

    folders: dict[str, dict[str, int]] = {"/": {}}
    for name, place in places.items():
        folder, slash, file = name.rpartition("/")
        for depth in range(1, folder.count("/") + 2 if slash else 1):
            folders.setdefault("/".join(folder.split("/")[:depth]) + "/", {})
        folders[folder + "/"][file] = place
    names = struct.pack("<I", len(folders))
    for folder, held in folders.items():
        names += string(folder) + struct.pack("<I", len(held))
        names += b"".join(_file_name(file, version) + struct.pack("<i", place) for file, place in held.items())

    def index(hashes_at: int, names_at: int) -> bytes:
        return (
            string(ROOT)
            + struct.pack("<IQ", len(listed), seed)
            + struct.pack("<Iqq", 1, hashes_at, len(hashes)) + hashlib.sha1(hashes).digest()
            + struct.pack("<Iqq", 1, names_at, len(names)) + hashlib.sha1(names).digest()
            + struct.pack("<I", len(encoded)) + encoded
            + struct.pack("<I", 0)
        )  # fmt: skip

    after = start + len(index(0, 0))
    data = index(after, after + len(hashes))
    out += data + hashes + names
    return data


def _file_name(name: str, version: int) -> bytes:
    """Since version 12 files, but not folders, are named in UTF-8 without a closing zero."""
    if version < 12:
        return string(name)
    data = name.encode()
    return struct.pack("<i", len(data)) + data


def path_hash(name: str, seed: int) -> int:
    value = (0xCBF29CE484222325 + seed) & 0xFFFFFFFFFFFFFFFF
    for byte in name.lower().encode("utf-16-le"):
        value = (value ^ byte) * 0x100000001B3 & 0xFFFFFFFFFFFFFFFF
    return value

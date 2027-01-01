"""The empty IoStore container that Unreal 5 wants beside an added .pak.

A game that keeps its assets in IoStore (.utoc and .ucas) skips every .pak without a container of the same
name: "IoStore container ... not found" in its log. This one holds no assets, only the list that says so.
The layout is that of the containers of Subnautica 2, field by field.
"""

import struct
from pathlib import Path

MAGIC = b"-==--==--==--==-"
VERSION = 8  # older tables are laid out in other ways, which have not been checked against a game
_ID = b"DhadArab"  # of the container. Any number will do that no other container has.

# What is in the .ucas: no packages, no optional ones, no redirects, and where the (empty) list of
# soft references is.
HEADER = b"nCoI" + struct.pack("<I", 5) + _ID + bytes(7 * 4) + struct.pack("<qqI", 60, 4, 0)
_HASH = bytes.fromhex("dc131e5eb2d347b6b4c0fcf6216d3cd9fe3bc0a1")  # BLAKE3 of HEADER, cut to 20 bytes


def _table() -> bytes:
    size = len(HEADER)
    return b"".join((
        MAGIC,
        struct.pack("<II", VERSION, 144),
        struct.pack("<8I", 1, 1, 12, 0, 32, 65536, 0, 1),  # a chunk, in one block, in one file
        _ID, bytes(16),  # no encryption
        struct.pack("<IIqI", 0, 1, -1, 0), bytes(44),
        _ID, b"\0\0\0\x06",  # the chunk: a container header
        bytes(5), size.to_bytes(5, "big"),  # where it is
        struct.pack("<i", -1),  # lookups end at the first chunk
        bytes(5), size.to_bytes(3, "little"), size.to_bytes(3, "little"), b"\0",  # the block, not compressed
        _HASH, bytes(4),
    ))  # fmt: skip


def beside(archive: Path) -> dict[str, bytes]:
    """{suffix: content} of the files that an archive added to the game of `archive` needs."""
    tables = [archive.with_suffix(".utoc"), *(folder / "global.utoc" for folder in archive.parents[:3])]
    for path in tables:
        try:
            with path.open("rb") as file:
                start = file.read(20)
        except OSError:
            continue
        if start[:16] == MAGIC and len(start) == 20 and start[16] >= VERSION:
            return {".ucas": HEADER, ".utoc": _table()}
    return {}

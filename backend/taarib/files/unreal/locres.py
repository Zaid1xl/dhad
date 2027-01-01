"""Unreal's .locres files as text and back.

The text form has one JSON array per line and holds everything in the file, so the same code that
handles every other format can change it, and the file is rebuilt from the text alone:

    ["locres", version]
    ["namespace", hash, count]
    ["key", hash, hash of the source text, "the text"]
"""

import json
import struct

from .binary import BinaryError, Reader, string

MAGIC = bytes.fromhex("0e147475674a03fc4a15909dc3377f1b")
_LEGACY, _COMPACT, _OPTIMIZED, _CITY_HASH = range(4)


def to_text(data: bytes) -> str:
    version, reader, texts = _LEGACY, Reader(data), []
    if data.startswith(MAGIC):
        reader.at = len(MAGIC)
        version = reader.one("B")
        if version > _CITY_HASH:
            raise BinaryError(f"locres version {version} is not known")
        table = Reader(data, reader.one("q"))
        if not 0 <= table.at <= len(data):
            raise BinaryError("the texts are not where they should be")
        for _ in range(table.count(4)):
            texts.append(table.string())
            if version >= _OPTIMIZED:
                table.one("i")  # how often it is used
    hashed = version >= _OPTIMIZED
    if hashed:
        reader.one("I")  # number of keys

    rows: list[list] = [["locres", version]]
    for _ in range(reader.count(4)):
        name_hash = reader.one("I") if hashed else 0
        name, count = reader.string(), reader.count(8)
        rows.append([name, name_hash, count])
        for _ in range(count):
            key_hash = reader.one("I") if hashed else 0
            key, source_hash = reader.string(), reader.one("I")
            if version == _LEGACY:
                text = reader.string()
            else:
                index = reader.one("i")
                if not 0 <= index < len(texts):
                    raise BinaryError("a key has no text")
                text = texts[index]
            rows.append([key, key_hash, source_hash, text])
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def to_bytes(text: str) -> bytes:
    rows = [json.loads(line) for line in text.split("\n") if line]
    version = rows[0][1]
    hashed = version >= _OPTIMIZED
    names = sum(len(row) == 3 for row in rows[1:])
    body, texts = [struct.pack("<I", names)], {}
    uses: list[int] = []
    for row in rows[1:]:
        if hashed:
            body.append(struct.pack("<I", row[1]))
        body.append(string(row[0]))
        if len(row) == 3:
            body.append(struct.pack("<I", row[2]))
            continue
        body.append(struct.pack("<I", row[2]))
        if version == _LEGACY:
            body.append(string(row[3]))
            continue
        index = texts.setdefault(row[3], len(texts))
        if index == len(uses):
            uses.append(0)
        uses[index] += 1
        body.append(struct.pack("<i", index))
    if version == _LEGACY:
        return b"".join(body)
    if hashed:
        body.insert(0, struct.pack("<I", sum(uses)))
    main = b"".join(body)
    table = [struct.pack("<i", len(texts))]
    for value, used in zip(texts, uses):
        table.append(string(value))
        if hashed:
            table.append(struct.pack("<i", used))
    start = len(MAGIC) + 1 + 8 + len(main)
    return b"".join([MAGIC, struct.pack("<Bq", version, start), main, *table])

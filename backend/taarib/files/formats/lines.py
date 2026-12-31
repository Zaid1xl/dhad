"""One string per line: INI and its relatives, XUnity.AutoTranslator files, Unity text dumps."""

import re

from ..text import is_prose, technical_key
from .base import Entry

_LINE = re.compile(r"[^\r\n]+")
_PAIR = re.compile(r"(\s*)([^=\r\n]+?)(\s*=\s*)(.*?)(\s*)$")
_COLON_PAIR = re.compile(r"(\s*)([^:=\r\n]+?)(\s*:\s*)(.*?)(\s*)$")


def parse_ini(text: str, options: dict) -> list[Entry]:
    entries, section = [], ""
    for line in _LINE.finditer(text):
        plain = line[0].strip()
        if not plain or plain[0] in ";#" or plain.startswith("//"):
            continue
        if plain[0] == "[" and plain[-1] == "]":
            section = plain[1:-1]
            continue
        match = _PAIR.match(line[0]) or _COLON_PAIR.match(line[0])
        if not match or not match[4]:
            continue
        value, start = match[4], line.start() + match.start(4)
        quoted = len(value) > 1 and value[0] == value[-1] == '"'
        if quoted:
            value, start = value[1:-1], start + 1
        if not value.strip():
            continue
        name = match[2]
        include = value[0] not in "({" and not technical_key(name) and is_prose(value)
        entries.append(
            Entry(
                key=f"{section}/{name}" if section else name,
                source=value,
                start=start,
                end=start + len(value),
                write=_one_line_quoted if quoted else _one_line,
                current=value,
                include=include,
            )
        )
    return entries


def _one_line(value: str) -> str:
    return re.sub(r"\r?\n", r"\\n", value.strip())


def _one_line_quoted(value: str) -> str:
    return re.sub(r'(?<!\\)"', "'", _one_line(value))


# XUnity.AutoTranslator: "original=translation". Breaks and equals signs are escaped.

_EQUALS = re.compile(r"(?<!\\)=")


def _xunity_read(raw: str) -> str:
    pairs = {"n": "\n", "r": "\r", "=": "=", "\\": "\\"}
    return re.sub(r"\\([nr=\\])", lambda m: pairs[m[1]], raw)


def _xunity_write(value: str) -> str:
    value = value.replace("\\", "\\\\").replace("=", "\\=")
    return value.replace("\r", "\\r").replace("\n", "\\n")


def parse_xunity(text: str, options: dict) -> list[Entry]:
    entries = []
    for line in _LINE.finditer(text):
        split = _EQUALS.search(line[0])
        # Comments, commands and pattern rules stay as they are.
        if not split or re.match(r"\s*(?://|#|s?r:)", line[0]):
            continue
        source = _xunity_read(line[0][: split.start()])
        if not source.strip():
            continue
        entries.append(
            Entry(
                key=source[:200],
                source=source,
                start=line.start() + split.end(),
                end=line.end(),
                write=_xunity_write,
                current=_xunity_read(line[0][split.end() :]),
                include=any(ch.isalpha() for ch in source),
            )
        )
    return entries


# Text dumps from UABEA and similar: 1 string m_Text = "Hello"

_DUMP = re.compile(r'[ \t]*\d+ string (\w+) = "(.*)"[ \t]*(?=\r?$)', re.MULTILINE)


def _dump_read(raw: str) -> str:
    pairs = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"'}
    return re.sub(r'\\([nrt\\"])', lambda m: pairs[m[1]], raw)


def parse_unity_dump(text: str, options: dict) -> list[Entry]:
    entries = []
    for number, match in enumerate(_DUMP.finditer(text)):
        source = _dump_read(match[2])
        if not source.strip():
            continue
        escaped_quotes = '\\"' in match[2]

        def write(value: str, quotes=escaped_quotes) -> str:
            value = value.replace("\\", "\\\\").replace("\r", "\\r").replace("\n", "\\n")
            return value.replace('"', '\\"') if quotes else value

        entries.append(
            Entry(
                key=f"{match[1]}[{number}]",
                source=source,
                start=match.start(2),
                end=match.end(2),
                write=write,
                current=source,
                include=match[1] != "m_Name" and is_prose(source),
            )
        )
    return entries


def looks_like(text: str) -> str:
    """Which of these a .txt file is."""
    if len(_DUMP.findall(text)) > 0 and re.search(r"^\s*0 \w+ Base", text, re.MULTILINE):
        return "unity_dump"
    lines = [ln[0] for ln in _LINE.finditer(text) if not re.match(r"\s*(?:[;#\[]|//)", ln[0])][:500]
    pairs = [_EQUALS.split(ln, 1) for ln in lines if _EQUALS.search(ln)]
    sentences = sum(is_prose(_xunity_read(left)) and " " in left.strip() for left, _ in pairs)
    return "xunity" if pairs and sentences > len(pairs) * 0.3 else "ini"

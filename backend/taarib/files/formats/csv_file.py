"""CSV and TSV tables: Unity Localization, Unreal string tables, UnrealLocres exports, sheets."""

import re
from dataclasses import dataclass

from ..text import is_prose, language, technical_key
from .base import Entry, ParseError

_SOURCES = ("source", "sourcestring", "sourcetext", "original", "text", "dialogue", "dialog", "string", "value")
_TARGETS = ("target", "translation", "translatedtext", "translated")
_SPEAKERS = ("speaker", "character", "actor", "who")
_KEYS = ("key", "id", "name", "identifier", "label")


@dataclass
class _Cell:
    value: str
    start: int
    end: int


def _rows(text: str, mark: str) -> list[list[_Cell]]:
    cell = re.compile(rf'"((?:[^"]|"")*)"(?=[{re.escape(mark)}\r\n]|$)|([^{re.escape(mark)}\r\n]*)')
    rows, row, at = [], [], 0
    while at <= len(text):
        match = cell.match(text, at)
        quoted = match[1]
        row.append(_Cell(match[2] if quoted is None else quoted.replace('""', '"'), at, match.end()))
        at = match.end()
        if text[at : at + 1] == mark:
            at += 1
            continue
        rows.append(row)
        row = []
        if at >= len(text):
            break
        at += 2 if text.startswith("\r\n", at) else 1
        if at == len(text):
            break
    return rows


def _delimiter(text: str) -> str:
    """The one that splits the first lines into the most equal, widest rows."""

    def score(mark: str) -> tuple[int, int]:
        widths = [len(r) for r in _rows(text[: text.find("\n", 20000) + 1] or text, mark)[:30]]
        common = max(set(widths), key=widths.count)
        return (common > 1) * widths.count(common), common

    return max((",", "\t", ";", "|"), key=score)


def detect(text: str) -> dict:
    """The table's layout. The user can change the columns."""
    mark = _delimiter(text)
    rows = _rows(text, mark)
    width = max(len(r) for r in rows)
    if width < 2:
        raise ParseError("this does not look like a table")
    names = [c.value.strip() for c in rows[0]] + [""] * (width - len(rows[0]))
    plain = [re.sub(r"[\W_]", "", n.lower()) for n in names]
    tongues = [language(n) for n in names]

    def named(options) -> int | None:
        return next((plain.index(o) for o in options if o in plain), None)

    english = tongues.index("en") if "en" in tongues else None
    source = english if english is not None else named(_SOURCES)
    header = source is not None or named((*_KEYS, *_TARGETS)) is not None
    body = rows[1:] if header else rows
    if source is None:  # the column with the most sentences
        counts = [sum(len(r) > n and is_prose(r[n].value) for r in body[:500]) for n in range(width)]
        source = counts.index(max(counts))
    target = tongues.index("ar") if "ar" in tongues else named(_TARGETS)
    return {
        "delimiter": mark,
        "header": header,
        "columns": names if header else [str(n + 1) for n in range(width)],
        "source": source,
        "target": source if target is None else target,
    }


def parse(text: str, options: dict) -> list[Entry]:
    mark, source, target = options["delimiter"], options["source"], options["target"]
    rows = _rows(text, mark)
    names = [re.sub(r"[\W_]", "", c.value.lower()) for c in rows[0]] if options["header"] else []
    label = next((names.index(k) for k in _KEYS if k in names), None)
    speaker = next((names.index(k) for k in _SPEAKERS if k in names), None)
    same = source == target

    def cell(row: list[_Cell], column: int | None) -> str:
        return row[column].value if column is not None and column < len(row) else ""

    entries = []
    for n, row in enumerate(rows):
        if (n == 0 and options["header"]) or not cell(row, source).strip():
            continue
        value = cell(row, source)
        # A short row has no cell for the translation yet, so the missing ones are added.
        missing = max(0, target - len(row) + 1)
        place = row[-1] if missing else row[target]
        entries.append(
            Entry(
                key=cell(row, label).strip() if label not in (None, source) else f"{n + 1}",
                source=value,
                start=place.end if missing else place.start,
                end=place.end,
                write=lambda s, m=missing: mark * m + _quote(s, mark),
                current="" if missing else place.value,
                speaker=cell(row, speaker) if speaker != source else "",
                include=is_prose(value) or (not same and not technical_key(value) and " " in value),
            )
        )
        if not entries[-1].key:
            entries[-1].key = f"{n + 1}"
    return entries


def _quote(value: str, mark: str) -> str:
    if re.search(rf'["\r\n{re.escape(mark)}]', value) or value != value.strip():
        return '"' + value.replace('"', '""') + '"'
    return value

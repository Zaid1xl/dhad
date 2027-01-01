"""File formats. To add one: a module with parse(text, options) -> list[Entry], listed here.

`options` is what `detect` returned, saved with the file, so later reads always agree.
"""

from pathlib import PurePath

from ..text import has_arabic
from . import csv_file, json_file, lines, locres_file, po_file, subtitles, xml_file
from .base import Entry, ParseError, splice, unique_keys

PARSERS = {
    "json": json_file.parse,
    "csv": csv_file.parse,
    "xml": xml_file.parse,
    "ini": lines.parse_ini,
    "xunity": lines.parse_xunity,
    "unity_dump": lines.parse_unity_dump,
    "po": po_file.parse,
    "subtitles": subtitles.parse,
    "locres": locres_file.parse,
}
_BY_SUFFIX = {
    ".json": "json", ".jsonc": "json", ".archive": "json",
    ".csv": "csv", ".tsv": "csv",
    ".xml": "xml", ".resx": "xml",
    ".ini": "ini", ".cfg": "ini", ".properties": "ini", ".lang": "ini",
    ".po": "po", ".pot": "po",
    ".locres": "locres",
    ".srt": "subtitles", ".vtt": "subtitles",
    ".txt": None,  # decided by its content
}  # fmt: skip
SUFFIXES = frozenset(_BY_SUFFIX)


def detect(name: str, text: str) -> dict:
    """{"format": ..., and what that format's parser needs to know}"""
    suffix = PurePath(name).suffix.lower()
    if suffix not in _BY_SUFFIX:
        raise ParseError(f"{suffix or name} files are not supported")
    kind = _BY_SUFFIX[suffix] or lines.looks_like(text)
    return {"format": kind, **(csv_file.detect(text) if kind == "csv" else {})}


def parse(text: str, options: dict, with_arabic: bool = False) -> list[Entry]:
    """The strings to translate. Those already in Arabic are left out unless asked for."""
    try:
        entries = unique_keys(PARSERS[options["format"]](text, options))
    except RecursionError:
        raise ParseError("nested too deeply")
    return [e for e in entries if with_arabic or not has_arabic(e.source)]


def render(text: str, options: dict, arabic: dict[str, str]) -> str:
    """The file with `arabic` ({key: translation}) written in, proven to read back the same."""
    entries = parse(text, options, with_arabic=True)
    written = {e.key: e.write(arabic[e.key]) for e in entries if e.key in arabic}
    changes = [(e.start, e.end, written[e.key]) for e in entries if e.key in written]
    changes.sort()
    if any(a[1] > b[0] for a, b in zip(changes, changes[1:])):
        raise ParseError("overlapping strings")
    result = splice(text, changes)

    after = parse(result, options, with_arabic=True)
    if [e.key for e in after] != [e.key for e in entries]:
        raise ParseError("the strings would no longer be found")
    for old, new in zip(entries, after):
        if old.key in written:
            # A table cell may bring its missing delimiters along, hence the end.
            intact = written[old.key].endswith(result[new.start : new.end])
        else:
            intact = new.current == old.current
        if not intact:
            raise ParseError(f"this string would not read back: {old.key}")
    if options["format"] == "xml" and not xml_file.check(text, result):
        raise ParseError("the result is not valid XML")
    return result


__all__ = ["PARSERS", "SUFFIXES", "Entry", "ParseError", "detect", "parse", "render"]

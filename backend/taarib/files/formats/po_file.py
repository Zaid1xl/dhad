"""Gettext .po and .pot, which Unreal's Localization Dashboard also exports."""

import re

from ..text import is_prose
from .base import Entry, ParseError

_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
_FIELD = re.compile(r"\s*(msgctxt|msgid_plural|msgid|msgstr(?:\[(\d+)\])?)\s*(?=\")")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def _read(raw: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[0]), raw)


def _write(value: str) -> str:
    for char, code in (("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("\t", "\\t"), ("\r", "\\r")):
        value = value.replace(char, code)
    return f'"{value}"'


def parse(text: str, options: dict) -> list[Entry]:
    entries: list[Entry] = []
    block: dict = {}
    current = None  # the field that following quoted lines belong to

    def finish() -> None:
        source, context = block.get("msgid", ("",))[0], block.get("msgctxt", ("",))[0]
        plural = block.get("msgid_plural", (source,))[0]
        for name, (value, start, end) in block.items():
            if not name.startswith("msgstr") or not source:
                continue
            original = source if name in ("msgstr", "msgstr[0]") else plural
            # Some games use a key as msgid and keep the English in msgstr.
            if not is_prose(original) and is_prose(value):
                original = value
            entries.append(
                Entry(
                    key=f"{context[:120]}|{source[:200]}{name[6:]}",
                    source=original,
                    start=start,
                    end=end,
                    write=_write,
                    current=value,
                    context=context if " " in context and "," not in context else "",
                    include=any(ch.isalpha() for ch in original),
                )
            )
        block.clear()

    for line in re.finditer(r"[^\r\n]*(?:\r?\n|\r|$)", text):
        plain = line[0].strip()
        if not plain or plain[0] == "#":
            if "msgstr" in block or "msgstr[0]" in block:
                finish()
            current = None
            continue
        field = _FIELD.match(line[0])
        if field:
            current = field[1]
            if current in ("msgctxt", "msgid") and any(n.startswith("msgstr") for n in block):
                finish()
        quoted = _QUOTED.search(line[0], field.end() if field else 0)
        if not quoted or current is None:
            raise ParseError(f"unexpected line: {plain[:60]}")
        start, end = line.start() + quoted.start(), line.start() + quoted.end()
        old = block.get(current)
        value = _read(quoted[1])
        block[current] = (old[0] + value, old[1], end) if old and not field else (value, start, end)
    finish()
    return entries

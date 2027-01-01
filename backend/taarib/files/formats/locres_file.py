"""Unreal's .locres files, in the text form that unreal/locres.py makes of them."""

import json

from ...protect import protect
from ..text import has_arabic
from .base import Entry, ParseError


def parse(text: str, options: dict) -> list[Entry]:
    entries, at, namespace = [], 0, ""
    for line in text.split("\n"):
        start, at = at, at + len(line) + 1
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError as error:
            raise ParseError(str(error))
        if len(row) == 3:
            namespace = row[0]
        if len(row) != 4 or not row[3].strip() or _broken(row[3]):
            continue
        end = start + len(line) - 1
        entries.append(
            Entry(
                key=f"{namespace}/{row[0]}" if namespace else row[0],
                source=row[3],
                start=end - len(_quoted(row[3])),
                end=end,
                write=_quoted,
                current=row[3],
                include=_shown(row[3]),
            )
        )
    return entries


def _quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _broken(text: str) -> bool:
    return any("\ud800" <= ch <= "\udfff" for ch in text)


def _shown(text: str) -> bool:
    """Everything in these files is meant for the player, apart from a few codes and paths."""
    if has_arabic(text) or not protect(text).translatable:
        return False
    plain = text.strip()
    return " " in plain or not ("_" in plain or "://" in plain or plain.startswith("/"))

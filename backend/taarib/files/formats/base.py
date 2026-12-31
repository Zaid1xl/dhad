"""What a parser returns. Files are changed only inside the recorded spans."""

from collections.abc import Callable
from dataclasses import dataclass


class ParseError(ValueError):
    pass


@dataclass
class Entry:
    key: str  # finds the same string again after the file or its translation changes
    source: str
    start: int  # what `write` replaces in the file's text
    end: int
    write: Callable[[str], str]  # translation -> text for the file, escaped
    current: str = ""  # what the span says now. Differs from source where a file holds both
    speaker: str = ""
    context: str = ""
    include: bool = True  # False: probably an identifier


def unique_keys(entries: list[Entry]) -> list[Entry]:
    seen: dict[str, int] = {}
    for entry in entries:
        seen[entry.key] = count = seen.get(entry.key, 0) + 1
        if count > 1:
            entry.key = f"{entry.key} #{count}"
    return entries


def splice(text: str, changes: list[tuple[int, int, str]]) -> str:
    parts, at = [], 0
    for start, end, new in sorted(changes):
        parts += [text[at:start], new]
        at = end
    return "".join([*parts, text[at:]])


def newline_of(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"

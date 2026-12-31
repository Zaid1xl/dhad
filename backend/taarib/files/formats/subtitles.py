"""SubRip .srt and WebVTT .vtt. Only cue text changes, never the timing."""

import re

from .base import Entry, ParseError, newline_of

_TIMING = re.compile(r"^[^\r\n]*\d[\d:.,]*[ \t]*-->[^\r\n]*(?:\r?\n|$)", re.MULTILINE)
_BLANK = re.compile(r"\r?\n[ \t]*(?:\r?\n|$)|\s*$")


def parse(text: str, options: dict) -> list[Entry]:
    newline = newline_of(text)
    entries, found = [], 0
    for found, timing in enumerate(_TIMING.finditer(text), 1):
        raw = text[timing.end() : _BLANK.search(text, timing.end()).start()]
        source = raw.replace("\r\n", "\n").strip()
        if not source:
            continue
        start = timing.end() + raw.find(raw.strip())
        entries.append(
            Entry(
                key=str(found),
                source=source,
                start=start,
                end=start + len(raw.strip()),
                # An empty line would end the cue.
                write=lambda s: newline.join(p.strip() for p in s.splitlines() if p.strip()),
                current=source,
                include=any(ch.isalpha() for ch in source),
            )
        )
    if not found:
        raise ParseError("no subtitle timings")
    return entries

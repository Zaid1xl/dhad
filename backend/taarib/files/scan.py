"""Finds the files in a game's folder that hold text for the player."""

import os
import re
import time
from pathlib import Path, PurePath

from . import formats
from .text import FileError, decode, language

MAX_BYTES = 30_000_000
_MAX_FILES = 60_000
_MAX_PARSED = 600
_MAX_SECONDS = 25
_SKIP = {".git", ".svn", "node_modules", "__pycache__", "$recycle.bin", "system volume information"}
_NOT_GAME = {"desktop.ini", "package.json", "package-lock.json", "tsconfig.json"}
_LIKELY = re.compile(
    r"locali[sz]|lang|locale|i18n|translat|english|text|string|dialog|subtitle|caption|story|quest|"
    r"item|menu|tutorial|hint|message|(?:^|[\W_])(?:en|ui|gui)(?:[\W_]|$)",
    re.IGNORECASE,
)
_TEXT_FORMATS = ("po", "subtitles", "xunity", "unity_dump")


def read(data: bytes, name: str, options: dict | None = None) -> tuple[str, str, dict, list]:
    """Text, encoding, parser options and strings."""
    if len(data) > MAX_BYTES:
        raise FileError("too_big")
    text, encoding = decode(data)
    try:
        options = options or formats.detect(name, text)
        return text, encoding, options, formats.parse(text, options)
    except formats.ParseError as error:
        raise FileError("parse", str(error))


def _other_language(path: str) -> bool:
    """fr.json, or de/menu.xml"""
    parts = [p for part in PurePath(path).with_suffix("").parts for p in re.split(r"[.\s]", part)]
    tails = [t for p in parts for t in (p, re.split(r"[_\-]", p)[-1])]
    kinds = [language(t) for t in tails if t.lower() not in ("it", "no", "id")]
    return ("other" in kinds or "ar" in kinds) and "en" not in kinds


def scan(root: Path, known: set[str]) -> list[dict]:
    started, seen, candidates = time.monotonic(), 0, []
    for folder, folders, names in os.walk(root):
        folders[:] = [f for f in folders if f.lower() not in _SKIP]
        for name in names:
            seen += 1
            if name.lower() in _NOT_GAME:
                continue
            if PurePath(name).suffix.lower() in formats.SUFFIXES:
                path = (Path(folder) / name).relative_to(root).as_posix()
                if path not in known:
                    candidates.append((not _LIKELY.search(path), path))
        if seen > _MAX_FILES:
            break

    found = []
    for unlikely, path in sorted(candidates)[:_MAX_PARSED]:
        if time.monotonic() - started > _MAX_SECONDS:
            break
        try:
            full = root / path
            if full.stat().st_size > MAX_BYTES:
                continue
            _, _, options, entries = read(full.read_bytes(), path)
        except (FileError, OSError):
            continue  # not text, or not one of the formats after all
        count = sum(e.include for e in entries)
        if count:
            other = _other_language(path)
            likely = not unlikely or options["format"] in _TEXT_FORMATS
            found.append(
                {
                    "path": path,
                    "format": options["format"],
                    "strings": count,
                    "other_language": other,
                    "suggested": likely and not other,
                }
            )
    return sorted(found, key=lambda f: (not f["suggested"], -f["strings"]))

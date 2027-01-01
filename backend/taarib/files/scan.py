"""Finds the files in a game's folder that hold text for the player."""

import os
import re
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePath

from . import formats
from .text import FileError, decode, encode, language
from .unreal import game as unreal
from .unreal import locres
from .unreal.pak import PakError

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
# Left over from an older version or from testing, or for lawyers rather than players.
_JUNK = re.compile(
    r"game[\s_-]?preview|smoke[\s_-]?tests?|privacy[\s_-]?(?:policy|notice)|"
    r"terms[\s_-]?(?:of|and)[\s_-]?(?:service|use|conditions)|third[\s_-]?party|"
    r"(?:^|[\W_])(?:eula|licen[cs]es?|backup|deprecated|obsolete)(?:[\W_]|$)",
    re.IGNORECASE,
)
_TEXT_FORMATS = ("po", "subtitles", "xunity", "unity_dump", "locres")
_UNITY = {"globalgamemanagers", "globalgamemanagers.assets", "data.unity3d", "mainData", "resources.assets"}


def open_text(data: bytes, name: str) -> tuple[str, str]:
    """Text and encoding. Unreal's .locres is not text, so it gets a text form here."""
    if not name.lower().endswith(".locres"):
        return decode(data)
    try:
        return locres.to_text(data), "locres"
    except (ValueError, struct.error, MemoryError) as error:
        raise FileError("parse", str(error))


def close_text(text: str, encoding: str) -> bytes:
    if encoding != "locres":
        return encode(text, encoding)
    data = locres.to_bytes(text)
    if locres.to_text(data) != text:
        raise FileError("parse", "the file would not read back the same")
    return data


def read(data: bytes, name: str, options: dict | None = None) -> tuple[str, str, dict, list]:
    """Text, encoding, parser options and strings."""
    if len(data) > MAX_BYTES:
        raise FileError("too_big")
    text, encoding = open_text(data, name)
    try:
        options = options or formats.detect(name, text)
        return text, encoding, options, formats.parse(text, options)
    except formats.ParseError as error:
        raise FileError("parse", str(error))


def _other_language(path: str) -> bool:
    """fr.json, de/menu.xml, "Serbian (Cyrillic).json" or strings_french.txt"""
    pure = PurePath(path)
    if pure.suffix.lower() == ".locres" and len(pure.parts) > 1:
        folder = pure.parts[-2]  # named after the language, such as en or zh-Hans
        kind = language(folder)
        return kind in ("other", "ar") or (not kind and bool(re.fullmatch(r"[a-z]{2,3}(-\w+)*", folder)))
    parts = [p for part in pure.with_suffix("").parts for p in re.split(r"[.\s]", part)]
    kinds = []
    for part in parts:
        pieces = re.split(r"[_\-]", part)
        # Short codes only where they are usual, since "et" or "hr" may mean something else.
        names = {part, pieces[-1], *(p for p in pieces if len(p) > 4)}
        kinds += [language(n) for n in names if n.lower() not in ("it", "no", "id")]
    return ("other" in kinds or "ar" in kinds) and "en" not in kinds


class _Look:
    """What a walk through the folder turned up."""

    def __init__(self, root: Path, known: set[str]):
        self.candidates: list[tuple[bool, str]] = []
        self.paks: list[str] = []
        self.iostore = self.signed = self.unity = False
        seen = 0
        for folder, folders, names in os.walk(root):
            folders[:] = [f for f in folders if f.lower() not in _SKIP]
            in_paks = "paks" in [p.lower() for p in Path(folder).relative_to(root).parts] + [root.name.lower()]
            self.unity = self.unity or not _UNITY.isdisjoint(names)
            for name in names:
                seen += 1
                suffix = PurePath(name).suffix.lower()
                if in_paks:
                    self.iostore = self.iostore or suffix in (".utoc", ".ucas")
                    self.signed = self.signed or suffix == ".sig"
                if suffix not in formats.SUFFIXES and not (in_paks and suffix == ".pak"):
                    continue
                path = (Path(folder) / name).relative_to(root).as_posix()
                if suffix == ".pak":
                    if not unreal.is_patch(path):
                        self.paks.append(path)
                elif name.lower() not in _NOT_GAME and path not in known:
                    self.candidates.append((bool(_JUNK.search(path)) or not _LIKELY.search(path), path))
            if seen > _MAX_FILES:
                break


def scan(root: Path, known: set[str], key: str = "") -> dict:
    """{"files": [...], "notices": [...]}. A notice says why a game's text may be out of reach:

    encrypted: these archives need a key. key: the given one does not open them.
    packed: the text is in a form only the engine reads. compressed: in archives, in an unknown way.
    signed: the game checks its archives, so it may refuse an added one.
    """
    deadline = time.monotonic() + _MAX_SECONDS
    look = _Look(root, known)
    found = []
    for _, path in sorted(look.candidates)[:_MAX_PARSED]:
        if time.monotonic() > deadline:
            break
        try:
            full = root / path
            if full.stat().st_size > MAX_BYTES:
                continue
            found.append(_describe(path, full.read_bytes()))
        except (FileError, OSError):
            continue  # not text, or not one of the formats after all
    packed, notices = _in_paks(root, look, known, key, deadline)
    found = [f for f in [*found, *packed] if f["strings"]]

    reachable = any(f["suggested"] for f in found) or any(not _junk(p) for p in known)
    locked = any(n["code"] in ("encrypted", "key") for n in notices)
    if not reachable and not locked and (look.unity or look.iostore or look.paks):
        notices.append({"code": "packed", "engine": "unity" if look.unity else "unreal", "files": []})
    if look.signed and any(unreal.SEPARATOR in f["path"] for f in found):
        notices.append({"code": "signed", "files": []})
    return {"files": sorted(found, key=lambda f: (not f["suggested"], -f["strings"])), "notices": notices}


def _junk(path: str) -> bool:
    return bool(_JUNK.search(path))


def _describe(path: str, data: bytes) -> dict:
    _, inner = unreal.split(path)
    name = inner or path
    _, _, options, entries = read(data, name)
    other = _other_language(name)
    likely = bool(_LIKELY.search(name)) or options["format"] in _TEXT_FORMATS
    # Texts of Unreal's own editor and plugins, which no player sees.
    engine = options["format"] == "locres" and re.search(r"(?:^|/)(?:Engine|Plugins)/", name)
    return {
        "path": path,
        "format": options["format"],
        "strings": sum(e.include for e in entries),
        "other_language": other,
        "suggested": likely and not other and not engine and not _junk(name),
    }


def _in_paks(root: Path, look: _Look, known: set[str], key: str, deadline: float) -> tuple[list, list]:
    """The .locres files inside Unreal's archives."""
    texts: dict[str, str] = {}
    problems: dict[str, list[str]] = {}
    for path in sorted(look.paks, key=unreal.order):
        try:
            pak = unreal.open_pak(root / path, key)
        except PakError as error:
            if error.code in ("locked", "bad_key"):
                problems.setdefault("encrypted" if error.code == "locked" else "key", []).append(path)
            continue
        except (FileError, OSError):
            continue
        for name in pak.names():
            if name.lower().endswith(".locres"):
                full = pak.full(name)
                if not (full.startswith("Engine/") and _other_language(full)):
                    texts[full] = path  # a later archive wins

    def describe(item: tuple[str, str]) -> dict | None:
        inner, path = item
        virtual = f"{path}{unreal.SEPARATOR}{inner}"
        if virtual in known or time.monotonic() > deadline:
            return None
        try:
            return _describe(virtual, unreal.read(root / path, inner, key))
        except FileError as error:
            kind = {"pak_locked": "encrypted", "pak_key": "key", "pak_compression": "compressed"}.get(error.code)
            if kind and path not in problems.setdefault(kind, []):
                problems[kind].append(path)
            return None

    with ThreadPoolExecutor(4) as pool:
        # English first, in case the time runs out.
        found = list(pool.map(describe, sorted(texts.items(), key=lambda t: (_other_language(t[0]), t))))
    notices = [{"code": code, "files": sorted(paths)} for code, paths in problems.items()]
    return [f for f in found if f], notices

"""JSON, including comments and trailing commas, and Unreal's .archive files."""

import json
import re
from dataclasses import dataclass

from ..text import is_prose, languages, technical_key
from .base import Entry, ParseError

_SPACE = re.compile(r"(?:\s+|//[^\n]*|/\*.*?\*/)*", re.DOTALL)
_STRING = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"', re.DOTALL)
_SCALAR = re.compile(r"[^\s,\]}:\"\[{]+")
_SPEAKERS = ("speaker", "character", "actor", "who", "speakername")
_MAX_DEPTH = 200


@dataclass
class _Text:
    value: str
    start: int
    end: int


def parse(text: str, options: dict) -> list[Entry]:
    tree, end = _value(text, _SPACE.match(text).end(), 0)
    if _SPACE.match(text, end).end() != len(text):
        raise ParseError(f"unexpected text at {_place(text, end)}")
    # A file that writes Arabic-range letters as \uXXXX may have a reader that needs it so.
    escape = text.isascii() and re.search(r"\\u[0-9a-fA-F]{4}", text) is not None
    entries: list[Entry] = []

    def add(path: str, source: _Text, target: _Text, include: bool, speaker: str = "") -> None:
        entries.append(
            Entry(
                key=path,
                source=source.value,
                start=target.start,
                end=target.end,
                write=lambda s: json.dumps(s, ensure_ascii=escape),
                current=target.value,
                speaker=speaker,
                include=include,
            )
        )

    def walk(node, path: str, name: str) -> None:
        if isinstance(node, _Text):
            add(path, node, node, not technical_key(name) and is_prose(node.value))
        elif isinstance(node, list):
            for n, item in enumerate(node):
                walk(item, f"{path}[{n}]", name)
        elif isinstance(node, dict):
            pair = [node.get(k, {}) for k in ("Source", "Translation")]
            if all(isinstance(p, dict) and isinstance(p.get("Text"), _Text) for p in pair):
                key = node.get("Key")
                label = key.value if isinstance(key, _Text) else path
                source, target = pair[0]["Text"], pair[1]["Text"]
                add(f"{path}:{label}", source, target, bool(source.value.strip()))
                return
            tongues = languages(list(node))
            arabic = next((node[k] for k, v in tongues.items() if v == "ar"), None)
            speaker = next(
                (v.value for k, v in node.items() if k.lower() in _SPEAKERS and isinstance(v, _Text)),
                "",
            )
            for key, child in node.items():
                below = f"{path}.{key}" if path else key
                if key in tongues:
                    if tongues[key] != "en":
                        continue  # other languages stay as they are
                    if isinstance(child, _Text):
                        into = arabic if isinstance(arabic, _Text) else child
                        prose = is_prose(child.value)
                        add(below, child, into, prose, speaker)
                        continue
                before = len(entries)
                walk(child, below, key)
                if isinstance(child, _Text) and key.lower() not in _SPEAKERS:
                    for entry in entries[before:]:
                        entry.speaker = speaker

    walk(tree, "", "")
    return [e for e in entries if e.source.strip()]


def _value(text: str, at: int, depth: int):
    if depth > _MAX_DEPTH:
        raise ParseError("nested too deeply")
    char = text[at : at + 1]
    if char == '"':
        return _string(text, at)
    if char == "{":
        return _items(text, at, "}", depth, {})
    if char == "[":
        return _items(text, at, "]", depth, [])
    if match := _SCALAR.match(text, at):
        return None, match.end()
    raise ParseError(f"expected a value at {_place(text, at)}")


def _items(text: str, at: int, close: str, depth: int, into):
    at = _SPACE.match(text, at + 1).end()
    while text[at : at + 1] != close:
        name = None
        if close == "}":
            if text[at : at + 1] != '"':
                raise ParseError(f"expected a name at {_place(text, at)}")
            name, at = _string(text, at)
            at = _SPACE.match(text, at).end()
            if text[at : at + 1] != ":":
                raise ParseError(f"expected ':' at {_place(text, at)}")
            at = _SPACE.match(text, at + 1).end()
        value, at = _value(text, at, depth + 1)
        if name is None:
            into.append(value)
        else:
            into[name.value] = value  # a repeated name: games read the last one too
        at = _SPACE.match(text, at).end()
        if text[at : at + 1] == ",":
            at = _SPACE.match(text, at + 1).end()
        elif text[at : at + 1] != close:
            raise ParseError(f"expected ',' or '{close}' at {_place(text, at)}")
    return into, at + 1


def _string(text: str, at: int):
    match = _STRING.match(text, at)
    try:
        return _Text(json.loads(match[0], strict=False), at, match.end()), match.end()
    except (TypeError, ValueError):
        raise ParseError(f"broken string at {_place(text, at)}")


def _place(text: str, at: int) -> str:
    return f"line {text.count(chr(10), 0, at) + 1}"

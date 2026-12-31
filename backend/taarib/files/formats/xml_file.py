"""XML: Android and custom string tables, .resx, and text kept in attributes."""

import re
from dataclasses import dataclass, field
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from ..text import is_prose, languages, technical_key
from .base import Entry, ParseError

_TOKEN = re.compile(
    r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<!DOCTYPE[^>\[]*(?:\[.*?\]\s*)?>"
    r"|<(?P<close>/)?(?P<name>[^\s<>/!?]+)(?P<attrs>(?:\"[^\"]*\"|'[^']*'|[^<>\"'])*?)(?P<empty>/)?>",
    re.DOTALL,
)
_ATTRIBUTE = re.compile(r"([^\s=]+)\s*=\s*(\"[^\"]*\"|'[^']*')")
_ENTITY = re.compile(r"&(#[xX][0-9a-fA-F]+|#\d+|lt|gt|amp|quot|apos);")
_NAMED = {"lt": "<", "gt": ">", "amp": "&", "quot": '"', "apos": "'"}
_ID = ("name", "id", "key", "tag", "identifier")
_TEXT_ATTRIBUTES = set(
    "text value title description desc label caption tooltip message content english en string "
    "subtitle dialogue line".split()
)


@dataclass
class _Element:
    name: str
    path: str
    start: int
    attrs: list[tuple[str, str, int, int]] = field(default_factory=list)
    children: list["_Element"] = field(default_factory=list)
    end: int = 0
    outer: tuple[int, int] = (0, 0)  # with its own tags


def _unescape(raw: str) -> str:
    def one(match: re.Match[str]) -> str:
        name = match[1]
        if name[0] != "#":
            return _NAMED[name]
        return chr(int(name[2:], 16) if name[1] in "xX" else int(name[1:]))

    return _ENTITY.sub(one, raw)


def _valid(text: str) -> bool:
    try:
        # Encoded here, so an encoding named in the file's first line does not matter.
        ElementTree.fromstring(re.sub(r"^\s*<\?xml.*?\?>", "", text, flags=re.DOTALL).encode())
        return True
    except (ElementTree.ParseError, ValueError, UnicodeError):
        return False


def _tree(text: str) -> _Element:
    root = _Element("", "", 0)
    stack = [root]
    for match in _TOKEN.finditer(text):
        if not match["name"]:
            continue
        if match["close"]:
            if len(stack) == 1 or stack[-1].name != match["name"]:
                raise ParseError(f"</{match['name']}> closes nothing")
            closed = stack.pop()
            closed.end = match.start()
            closed.outer = (closed.outer[0], match.end())
            continue
        offset = match.start("attrs")
        attrs = [
            (a[1], _unescape(a[2][1:-1]), offset + a.start(2) + 1, offset + a.end(2) - 1)
            for a in _ATTRIBUTE.finditer(match["attrs"])
        ]
        label = next((v for n, v, *_ in attrs if n.lower() in _ID), None)
        parent = stack[-1]
        place = label if label is not None else sum(c.name == match["name"] for c in parent.children)
        path = f"{parent.path}/{match['name']}[{place}]" if parent is not root else match["name"]
        element = _Element(match["name"], path, match.end(), attrs, end=match.end())
        element.outer = match.span()
        parent.children.append(element)
        if not match["empty"]:
            stack.append(element)
    if len(stack) > 1:
        raise ParseError(f"<{stack[-1].name}> is never closed")
    if not root.children:
        raise ParseError("no elements")
    return root


def parse(text: str, options: dict) -> list[Entry]:
    entries: list[Entry] = []

    def attributes(element: _Element) -> None:
        tongues = languages([n for n, *_ in element.attrs])
        arabic = next((a for a in element.attrs if tongues.get(a[0]) == "ar"), None)
        for name, value, start, end in element.attrs:
            wanted = tongues.get(name) == "en" if tongues else name.lower() in _TEXT_ATTRIBUTES
            if not wanted or not value.strip():
                continue
            into = arabic or (name, value, start, end)
            entries.append(
                Entry(
                    key=f"{element.path}@{name}",
                    source=value,
                    start=into[2],
                    end=into[3],
                    write=lambda s: escape(s, {'"': "&quot;", "'": "&apos;", "\n": "&#10;"}),
                    current=into[1],
                    include=is_prose(value),
                )
            )

    def content(element: _Element) -> None:
        raw = text[element.start : element.end]
        inner = raw.strip()
        start = element.start + raw.find(inner)
        if not inner:
            return
        include = not technical_key(element.name)
        if cdata := re.fullmatch(r"<!\[CDATA\[(.*?)\]\]>", inner, re.DOTALL):
            source, write = cdata[1], lambda s: s.replace("]]>", "]] >")
            start, inner = start + 9, cdata[1]
        elif element.children or "<!" in inner:
            # Text with markup inside, such as "Press <b>A</b>", is one string, tags included.
            source = inner
            write = lambda s: re.sub(r"&(?!#?\w+;)", "&amp;", s.strip())  # noqa: E731
        else:
            source, write = _unescape(inner), lambda s: escape(s.strip())
        if source.strip():
            entry = Entry(element.path, source, start, start + len(inner), write, source)
            entry.include = include and is_prose(source)
            entries.append(entry)

    def own_text(element: _Element) -> bool:
        at, parts = element.start, []
        for child in element.children:
            parts.append(text[at : child.outer[0]])
            at = child.outer[1]
        parts.append(text[at : element.end])
        return bool(re.sub(r"<!--.*?-->", "", "".join(parts), flags=re.DOTALL).strip())

    def walk(element: _Element) -> None:
        if element.name.lower() == "resheader":  # .resx bookkeeping
            return
        attributes(element)
        if not element.children or own_text(element):
            content(element)
            return
        tongues = languages([c.name for c in element.children])
        for child in element.children:
            if tongues.get(child.name, "en") == "en":
                walk(child)

    for top in _tree(text).children:
        walk(top)
    return entries


def check(before: str, after: str) -> bool:
    return _valid(after) or not _valid(before)

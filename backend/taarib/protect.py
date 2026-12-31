"""Locks variables and markup before a string reaches the model, and proves they survived.

Every protected span becomes a numbered marker such as ⟦0⟧. The model may move markers
(Arabic word order differs) but may not drop, duplicate or invent any.
"""

import re
from collections import Counter
from dataclasses import dataclass

# Bracketed words that are input prompts or BBCode. Other bracketed prose, such as the
# subtitle cue "[door opens]", must stay translatable.
_BRACKET_WORDS = (
    "space|enter|return|esc|escape|tab|shift|ctrl|control|alt|backspace|delete|insert|home|end|"
    "up|down|left|right|start|select|back|menu|"
    "b|i|u|s|url|img|color|size|font|center|br|hr"
)

_PATTERNS = [
    r"⟦\d+⟧",  # text that already looks like one of our markers
    r"</?[A-Za-z][\w:.\-]*(?:[= ][^<>\n]*)?/?>",  # <b>, </color>, <sprite name="x"/>
    r"</>",  # Unreal rich-text close
    r"<#[0-9A-Fa-f]{3,8}>",  # TextMeshPro short colour
    r"\$?\{\{[^{}]*\}\}",  # {{name}}
    r"\$?\{(?:[^{}]|\{[^{}]*\})*\}",  # {0}, {0:N2}, ${x}, ICU plurals (locked whole)
    r"%[A-Za-z_]\w+%",  # %PLAYER%
    r"%%",
    # printf. After a digit ("50%damage") a letter run is prose, not a specifier.
    r"(?<!\d)%(?:\d+\$)?[-+#0]*(?:\d+|\*)?(?:\.\d+)?(?:hh|h|ll|l|z|j|t|L)?[diouxXeEfFgGaAcsp@]",
    r"(?<=\d)%(?:\.\d+)?[disf](?![A-Za-z])",
    r"\[/[A-Za-z]+\]",  # [/b]
    r"\[(?=[^\[\]\s]*[_\d=:/])[^\[\]\s]+\]",  # [Button_A], [color=#fff], [F1]
    r"\[[A-Z]{1,3}\]",  # [A], [LMB]
    rf"(?i:\[(?:{_BRACKET_WORDS})\])",
    r"\\u[0-9A-Fa-f]{4}",
    r"\\[nrt\"'\\]",  # literal two-character escapes
    r"\r\n|\n|\t",
]

_MARKER = re.compile(r"⟦\s*(\d+)\s*⟧")
_TAG_NAME = re.compile(r"[<\[](/?)([A-Za-z][\w\-]*)?")


@dataclass(frozen=True)
class Protected:
    text: str
    tokens: tuple[str, ...]

    @property
    def translatable(self) -> bool:
        """False for strings with nothing to translate: "{0}/{1}", "100%", "---"."""
        return any(ch.isalpha() for ch in _MARKER.sub("", self.text))


class TagError(ValueError):
    pass


def compile_patterns(extra: list[str] | None = None) -> re.Pattern[str]:
    """`extra` holds a game's own markup patterns. They win over the built-in ones."""
    for pattern in extra or []:
        if re.compile(pattern).search(""):
            raise ValueError(f"pattern matches empty text: {pattern}")
    return re.compile("|".join(f"(?:{p})" for p in [*(extra or []), *_PATTERNS]))


DEFAULT = compile_patterns()


def protect(text: str, pattern: re.Pattern[str] = DEFAULT) -> Protected:
    tokens: list[str] = []

    def lock(match: re.Match[str]) -> str:
        tokens.append(match.group(0))
        return f"⟦{len(tokens) - 1}⟧"

    return Protected(pattern.sub(lock, text), tuple(tokens))


def restore(translated: str, protected: Protected) -> str:
    """Put the original tags back. Raises TagError if the model damaged any marker."""
    found = [int(n) for n in _MARKER.findall(translated)]  # int() also reads ٠١٢
    expected = Counter(range(len(protected.tokens)))
    actual = Counter(found)
    if actual != expected:
        parts = []
        if missing := sorted((expected - actual).elements()):
            parts.append("missing " + ", ".join(f"⟦{n}⟧" for n in missing))
        if extra := sorted((actual - expected).elements()):
            parts.append("unexpected " + ", ".join(f"⟦{n}⟧" for n in extra))
        raise TagError("; ".join(parts))
    if "⟦" in _MARKER.sub("", translated) or "⟧" in _MARKER.sub("", translated):
        raise TagError("a marker is malformed")

    if _nested(protected.tokens) and not _nested([protected.tokens[n] for n in found]):
        raise TagError("opening and closing tags are out of order")
    return _MARKER.sub(lambda m: protected.tokens[int(m.group(1))], translated)


def explain(message: str, protected: Protected) -> str:
    """Rewrites a TagError for a person: markers become the tags they stand for."""
    tokens = protected.tokens
    return _MARKER.sub(lambda m: tokens[int(m[1])] if int(m[1]) < len(tokens) else m[0], message)


def check(source: str, target: str, pattern: re.Pattern[str] = DEFAULT) -> None:
    """Same guarantee for text typed by a person, which has real tags and no markers."""
    want, got = protect(source, pattern).tokens, protect(target, pattern).tokens
    expected, actual = Counter(want), Counter(got)
    if expected != actual:
        parts = []
        if missing := list((expected - actual).elements()):
            parts.append("missing " + " ".join(missing))
        if extra := list((actual - expected).elements()):
            parts.append("unexpected " + " ".join(extra))
        raise TagError("; ".join(parts))
    if _nested(want) and not _nested(got):
        raise TagError("opening and closing tags are out of order")


def _nested(tokens) -> bool:
    """True when every closing tag closes the most recent open tag of that name.

    Tags without a closing partner (<br>, <sprite>) are ignored.
    """
    parsed = []
    for token in tokens:
        if token[0] in "<[" and (m := _TAG_NAME.match(token)) and (m.group(1) or m.group(2)):
            parsed.append((bool(m.group(1)), (m.group(2) or "").lower()))
    closers = {name for closing, name in parsed if closing}
    stack: list[str] = []
    for closing, name in parsed:
        if closing:
            if not stack or (name and stack[-1] != name):
                return False
            stack.pop()
        elif name in closers or "" in closers:
            stack.append(name)
    return not stack

"""The "Legacy Engine Arabic Fix": letters joined and reversed in the file itself.

For engines that draw characters one by one from the left. Engines that support Arabic would show
such text backwards, so this is off unless the user turns it on.
"""

import re
from functools import lru_cache

from arabic_reshaper import ArabicReshaper
from bidi.algorithm import get_display

from ..protect import DEFAULT

_BREAK = re.compile(r"(\r\n|\n|\\r\\n|\\n|(?i:<br\s*/?>))")
_TAG = re.compile(r"[<\[](/?)([A-Za-z#][\w\-]*)?")
# Tags travel as neutral characters, which take the direction of the text around them.
_STAND_INS = [chr(c) for c in range(0x2500, 0x2600)]


@lru_cache(1)
def _reshaper() -> ArabicReshaper:
    return ArabicReshaper(
        {
            "delete_harakat": True,  # these engines draw them beside the letter
            # Many fonts, Cairo and Tajawal among them, lack the separate isolated forms.
            "use_unshaped_instead_of_isolated": True,
            "ARABIC LIGATURE ALLAH": False,
        }
    )


def legacy(text: str, pattern: re.Pattern[str] = DEFAULT, wrap: int = 0) -> str:
    """`wrap`: longest line in letters, 0 for none. The engine cannot wrap reversed text itself: it
    would put the end of the sentence on the first line."""
    parts = _BREAK.split(text)
    newline = parts[1] if len(parts) > 1 else "\n"
    for n in range(0, len(parts), 2):
        lines = _wrap(parts[n], pattern, wrap) if wrap else [parts[n]]
        parts[n] = newline.join(_line(line, pattern) for line in lines)
    return "".join(parts)


def _wrap(text: str, pattern: re.Pattern[str], width: int) -> list[str]:
    tokens = pattern.findall(text) if pattern.groups == 0 else [m[0] for m in pattern.finditer(text)]
    held = pattern.sub("\0", text)  # so that a space inside a tag does not break it
    lines = [""]
    for word in held.split(" "):
        joined = f"{lines[-1]} {word}" if lines[-1] else word
        if lines[-1] and len(joined.replace("\0", "")) > width:
            lines.append(word)
        else:
            lines[-1] = joined
    rest = iter(tokens)
    return [re.sub("\0", lambda _: next(rest), line) for line in lines]


def _line(text: str, pattern: re.Pattern[str]) -> str:
    tokens: list[str] = []

    def lock(match: re.Match[str]) -> str:
        tokens.append(match[0])
        return _STAND_INS[len(tokens) - 1]

    if len(pattern.findall(text)) > len(_STAND_INS) or any(ch in _STAND_INS for ch in text):
        return text
    held = pattern.sub(lock, text)
    shown = get_display(_reshaper().reshape(held), base_dir="R")

    # Reversal puts "</b>" before "<b>". Each pair swaps places so that it opens first again.
    order = [_STAND_INS.index(ch) for ch in shown if ch in _STAND_INS]
    place = {number: at for at, number in enumerate(order)}
    for first, last in _pairs(tokens):
        if place[first] > place[last]:
            place[first], place[last] = place[last], place[first]
    result = {at: tokens[number] for number, at in place.items()}
    turn = iter(range(len(order)))
    return "".join(result[next(turn)] if ch in _STAND_INS else ch for ch in shown)


def _pairs(tokens: list[str]) -> list[tuple[int, int]]:
    pairs, stack = [], []
    for number, token in enumerate(tokens):
        match = _TAG.match(token)
        if not match or not (match[1] or match[2]):
            continue
        if not match[1]:
            stack.append((number, match[2]))
            continue
        for at in range(len(stack) - 1, -1, -1):
            if not match[2] or stack[at][1].lower() == match[2].lower():
                pairs.append((stack[at][0], number))
                del stack[at:]
                break
    return pairs

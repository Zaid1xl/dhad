"""Texts with several paragraphs in parts, for small models. Given a whole article they lose their way, and then one bad
paragraph would spoil nine good ones. The line breaks between the parts are kept here and never sent."""

import re

from .protect import DEFAULT, MARKER, Protected, is_break

SENTENCES = 160  # letters in the longest part, when a paragraph did not work out

_SHORT = 12


def _raw(text: str, tokens: tuple[str, ...]) -> str:
    return MARKER.sub(lambda m: tokens[int(m[1])], text)


def paragraphs(protected: Protected) -> list[str]:
    """Text, what stands between, text, and so on, with the original tags. One entry: nothing to split.

    The number of a heading ("1. ") counts as standing between."""
    breaks = "|".join(f"⟦{n}⟧" for n, token in enumerate(protected.tokens) if is_break(token))
    if not breaks:
        return [_raw(protected.text, protected.tokens)]
    found = re.split(rf"(\s*(?:(?:{breaks})\s*)+(?:\d{{1,2}}[.)]\s+)?)", protected.text)
    found = [_raw(part, protected.tokens) for part in found]
    parts = found[:1]
    for between, text in zip(found[1::2], found[2::2]):
        # A sentence that runs over the end of a line is one text.
        if parts[-1] and DEFAULT.sub("", text).strip()[:1].islower() and len(DEFAULT.findall(between)) == 1:
            parts[-1] += between + text
        else:
            parts += [between, text]
    return parts


def sentences(text: str, longest: int = SENTENCES) -> list[str]:
    """A long text in parts of a few sentences: text, the space between, text, and so on. With `longest` = 0
    every sentence is a part, except very short ones, which may just be a "Mr."."""
    if len(text) <= longest:
        return [text]
    found = re.split(r"(?<=[.!?…])(\s+)(?=[^a-z\s])", text)
    parts = found[:1]
    for space, sentence in zip(found[1::2], found[2::2]):
        if len(parts[-1]) >= _SHORT and len(parts[-1]) + len(sentence) > longest:
            parts += [space, sentence]
        else:
            parts[-1] += space + sentence
    return parts

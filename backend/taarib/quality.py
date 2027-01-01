"""Tells usable Arabic from what small models sometimes write instead."""

import re
import unicodedata

from .protect import DEFAULT

_LETTERS = re.compile(r"[^\W\d_]+")
_NOT_ARABIC = re.compile(r"[^\W\d_\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]+")
_MARKERS = re.compile(r"⟦\d+⟧|\{\d+\}")
_ARABIC_LETTER = re.compile(r"[\u0621-\u063a\u0641-\u064a\u0671-\u06d3]")
_MARK = re.compile(r"[\u064b-\u065f\u0670]")
# No Arabic word has three marks on one letter.
_PILE = re.compile(r"[\u064b-\u065f\u0670]{3}")
_RUN = re.compile(r"([^\W\d_])\1{5,}|\u0640{6,}")
# Signs that no sentence gains by being translated, and the one for a broken letter.
_ODD = re.compile(r"[*#@^~|_=+<>\\\[\]\ufffd]")
# Text with every mark written has nearly one for each letter. Games have a few at most.
_DENSE = 0.4
# A name for the player to keep: HP, O2, PS5, iPhone, GeForce
_ACRONYM = re.compile(r"(?<![^\W_])(?=[A-Za-z0-9]*[A-Z])(?:[A-Z0-9]{2,}s?|[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*|[A-Z]+\d+\w*)(?![^\W_])")
_TECHNICAL = re.compile(
    r"(?:https?://|www\.)\S+"  # an address
    r"|[A-Za-z]:[\\/]\S*|(?:[\w.\-]+[\\/]){2,}[\w\-]*\.\w{2,5}"  # a path
    r"|[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+"  # ITEM_ID
    r"|[vV]?\d+(?:[.,:x×/\-]\d+)*\s?(?:[x×%°]|[kKmM]|ms|fps|FPS|[pP]|Hz|[GMKT]B)?",  # 1920x1080, v1.2, 60 FPS
)


def technical(text: str) -> bool:
    """A number, an address, a path or a code: the same in every language."""
    return _TECHNICAL.fullmatch(text.strip()) is not None


# On a compass, next to each other. In Arabic they would be single letters that no one reads as directions,
# and many games draw them one by one.
_COMPASS = {"N", "NE", "E", "SE", "S", "SW", "W", "NW"}


def compass(text: str) -> bool:
    """N, SW: a direction as a compass shows it, which stays as it is."""
    return text.strip() in _COMPASS


# Words that even a broken message has, if it says anything.
_COMMON = set(
    "the and you your for are not with this that have has was were from they will can all but what who "
    "help here there his her our out get now one is it in on of to we us me my no do be he she if at".split()
)


def _impossible(word: str) -> bool:
    """No vowel, more letters without one than any English word has, or a q before a consonant."""
    word = re.sub(r"(.)\1{2,}", r"\1", word.casefold())  # "Nooooo" and "Hmmmm" are words
    return word.isascii() and len(word) > 3 and bool(
        len(word) > 24 or not re.search(r"[aeiouy]", word) or re.search(r"[^aeiouy]{5}|q[^aeiouyw]", word)
    )


def garbled(text: str) -> bool:
    """Text a game broke on purpose, such as the log of a wrecked ship: ".a,...REC.rffly0zqqgyfcqbaNf".
    There is nothing to translate. When in doubt it is not garbled."""
    words = _LETTERS.findall(_MARKERS.sub(" ", text))
    letters = sum(map(len, words))
    if letters < 40 or sum(word.casefold() in _COMMON and len(word) > 1 for word in words) * 5 > len(words):
        return False
    bad = {word for word in words if _impossible(word)}
    return len(bad) >= 3 and sum(len(word) for word in words if word in bad) >= letters / 2


def acronyms(text: str) -> list[str]:
    """PDA, O2, GPU: words that stay in Latin letters."""
    return list(dict.fromkeys(m[0] for m in _ACRONYM.finditer(_MARKERS.sub(" ", text))))


def _plain(word: str) -> str:
    """Without accents and case, so that "Café" and "cafe" are one word."""
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c)).casefold()


def foreign(text: str, allowed: list[str]) -> list[str]:
    """Letters of other languages that small models slip into the Arabic, such as "sistري" or
    Chinese. Words that `allowed` has are fine: names, abbreviations, units and symbols."""
    known = {_plain(word) for part in allowed for word in _LETTERS.findall(part)}
    known |= {word.removesuffix("s") for word in known if len(word) > 2}  # PDAs, and PDA
    spelled = {word for part in allowed for word in _LETTERS.findall(part)}
    spelled |= {word.removesuffix("s") for word in spelled}
    plain = _MARKERS.sub(" ", text)
    found = {}
    for match in _NOT_ARABIC.finditer(plain):
        # "الـPDA" keeps a name as it was. "وdécor" for "Decor" is a word that was only half translated.
        joined = match.start() > 0 and _ARABIC_LETTER.match(plain[match.start() - 1])
        if _plain(match[0]) not in known or (joined and match[0] not in spelled):
            found[match[0]] = None
    return list(found)


def untranslated(source: str, text: str) -> bool:
    """A sentence given back in its own language."""
    if _ARABIC_LETTER.search(text):
        return False
    words = _LETTERS.findall(_MARKERS.sub(" ", source))
    return sum(len(w) > 2 and w.islower() for w in words) > 1


def _repeats(text: str) -> int:
    """How often the same words follow each other. Variables, tags, numbers and punctuation are no words,
    and what stands between two variables is looked at on its own: "{0} أو {1} أو {2}" is a list."""
    parts = _MARKERS.split(DEFAULT.sub(lambda m: "⟦0⟧" if m[0].strip() else " ", text))
    words = [re.findall(r"\w+", _MARK.sub("", part).casefold()) for part in parts]
    return max(_most_repeats([w for w in found if _LETTERS.search(w)]) for found in words)


def _most_repeats(words: list[str]) -> int:
    """How often the same one to six words follow each other."""
    most = 1
    for size in range(1, 7):
        count = 1
        for at in range(size, len(words) - size + 1):
            # Overlapping positions are compared one by one, so `count` is in words.
            count = count + 1 if words[at : at + size] == words[at - size : at] else 1
            most = max(most, 1 + (count - 1 + size - 1) // size)
    return most


def gibberish(source: str, text: str) -> str:
    """Why `text` cannot be a translation, or "". A model that loses its way repeats itself, or
    piles marks on every letter."""
    if odd := set(_ODD.findall(text)) - set(source):
        return f"it had {' '.join(sorted(odd))}"
    letters, marks = len(_ARABIC_LETTER.findall(text)), len(_MARK.findall(text))
    if _PILE.search(text) or (letters >= 8 and marks > letters * _DENSE):
        return "it was covered in diacritics"
    if _RUN.search(text) and not re.search(r"([^\W\d_])\1{3,}", source):
        return "it repeated a letter"
    if _repeats(text) > max(3, _repeats(source) + 1):
        return "it repeated itself"
    if len(text) > 3 * len(source) + 60:
        return "it was far too long"
    if len(source) > 60 and len(text) < 0.35 * len(source):
        return "part of the text was missing"
    return ""

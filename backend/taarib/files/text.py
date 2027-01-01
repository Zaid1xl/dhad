"""Bytes to text and back, and telling sentences from identifiers."""

import codecs
import re

from ..protect import protect

_BOMS = [
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
]
_ARABIC = re.compile(r"[\u0600-\u06ff\ufb50-\ufdff\ufe70-\ufeff]")

# Names of languages as they appear in keys, columns and file names.
_ENGLISH = {"en", "eng", "english", "enus", "engb", "enuk", "englishus"}
_ARABIC_NAMES = {"ar", "ara", "arabic", "arsa", "arabicar"}
_OTHERS = set(
    "fr fra french frfr de deu ger german dede es spa spanish eses esmx it ita italian itit "
    "pt por portuguese ptbr ptpt pl pol polish plpl ru rus russian ruru ja jpn japanese jajp jp "
    "ko kor korean kokr zh chi zho chinese zhcn zhtw zhhans zhhant schinese tchinese cn tr tur "
    "turkish trtr nl dut dutch nlnl uk ukr ukrainian ukua cs cze czech cscz hu hun hungarian sv "
    "swedish da danish fi finnish no norwegian el greek th thai vi vietnamese id indonesian "
    "latam brazilian koreana ro romanian bg bulgarian he hebrew fa persian farsi "
    "sk slovak slovakian lt lithuanian lv latvian et estonian hr croatian sl slovenian slovene "
    "sr serbian bosnian macedonian montenegrin albanian af afrikaans ca catalan galician basque "
    "euskara ga irish gaelic welsh scottish icelandic faroese maltese luxembourgish belarusian "
    "georgian armenian azerbaijani azeri kazakh uzbek turkmen kyrgyz tajik mongolian hindi bengali "
    "urdu punjabi gujarati marathi tamil telugu kannada malayalam sinhala nepali burmese khmer lao "
    "malay filipino tagalog javanese swahili zulu xhosa amharic hausa yoruba somali latin esperanto "
    "kurdish pashto flemish castilian mandarin cantonese simplifiedchinese traditionalchinese "
    "chinesesimplified chinesetraditional brazilianportuguese portuguesebrazil latinamericanspanish "
    "spanishlatinamerica spanishmexico frenchcanada canadianfrench".split()
)
_WORDS_TOO = {"it", "no", "id"}  # also common key names, so no proof of a language


class FileError(Exception):
    """`code` is translated by the interface."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def decode(data: bytes) -> tuple[str, str]:
    """Returns the text without its byte-order mark, and an encoding name for `encode`."""
    for bom, name in _BOMS:
        if data.startswith(bom):
            try:
                return data[len(bom) :].decode(name), f"{name}+bom"
            except UnicodeDecodeError as error:
                raise FileError("encoding", str(error))
    if b"\0" in data[:4000]:
        # UTF-16 without a mark: every second byte of Latin text is zero.
        for name, zeros in (("utf-16-le", data[1:4000:2]), ("utf-16-be", data[0:4000:2])):
            if zeros.count(0) > len(zeros) * 0.6:
                try:
                    return data.decode(name), name
                except UnicodeDecodeError:
                    pass
        raise FileError("binary")
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", "surrogateescape"), "cp1252"


def encode(text: str, encoding: str) -> bytes:
    name, _, bom = encoding.partition("+")
    if name == "cp1252":  # has no Arabic letters
        # Bytes that were not valid text cannot be kept in UTF-8.
        name, text = "utf-8", text.encode("utf-16", "surrogateescape").decode("utf-16", "replace")
    return (dict((n, b) for b, n in _BOMS)[name] if bom else b"") + text.encode(name)


def has_arabic(text: str) -> bool:
    return bool(_ARABIC.search(text))


def language(name: str) -> str | None:
    """ "en", "ar" or "other" for "English", "ar-SA", "English(en)"; None if it is no language."""
    plain = re.sub(r"\(.*\)$", "", name.strip().lower())
    plain = re.sub(r"[\s_\-]", "", plain)
    if plain in _ENGLISH:
        return "en"
    if plain in _ARABIC_NAMES:
        return "ar"
    return "other" if plain in _OTHERS else None


def languages(names: list[str]) -> dict[str, str]:
    """{name: language} when the names are a set of languages including English, else {}."""
    found = {n: lang for n in names if (lang := language(n))}
    sure = [n for n in found if n.strip().lower() not in _WORDS_TOO]
    return found if "en" in found.values() and len(sure) >= 2 else {}


# Values under these names are read by the game, not by the player.
_TECHNICAL_KEYS = set(
    "id key keys guid uuid type class tag tags icon image img sprite texture path file filename "
    "asset prefab scene font color colour sound audio voice music clip animation anim event script "
    "version lang language locale code url link ref reference target action trigger condition "
    "command cmd function method namespace mname".split()
)


def technical_key(name: str) -> bool:
    return re.sub(r"[\W_]", "", name.lower()) in _TECHNICAL_KEYS


def is_prose(text: str) -> bool:
    """Would a player read this? A guess, which the user can overrule for each string."""
    plain = text.strip()
    if has_arabic(plain):
        return False
    protected = protect(plain)
    if not protected.translatable:
        return False
    words = re.sub(r"⟦\d+⟧", " ", protected.text).split()
    if len(words) > 1:
        return any(len(re.sub(r"[\W\d_]", "", w)) > 1 for w in words) and "://" not in plain
    word = words[0].strip(".,!?:;…\"'()")
    if len(word) < 2 or re.search(r"[\d_/\\@#=|.]|[a-z][A-Z]", word):
        return False
    if word.lower() in ("true", "false", "null", "none", "nan", "undefined"):
        return False
    # "Continue" and "QUIT!" are labels. "sword_01" was excluded above and "npc" is a value.
    return word[0].isupper() or words[0] != word

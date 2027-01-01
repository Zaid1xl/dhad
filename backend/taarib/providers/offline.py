"""Translation on this PC with no internet and no limits. See offline_model.py for the model."""

import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .base import ProviderError
from .machine import MachineProvider

_THREADS = 4  # leaves most of the CPU to the game
_BEAM = 2  # wider beams are slower and read no better on game text
_MAX_PIECES = 400  # of one sentence. The model knows 1024 positions.

# The model was trained on subtitles. Left alone, it drops the second sentence of a line and the
# speaker in front of it, so everything between these separators is translated by itself.
_SEPARATORS = re.compile(
    r"""(
      \s*\n\s*(?:[-–—]\s*)?                       # line breaks, with a dialogue dash
    | ^\s*[-–—]\s*
    | \s*[^\w\s⟦⟧.,!?;:…'"()\[\]\-–—&%/]+\s*      # symbols such as ♪, which it cannot read
    | (?<=[\w⟧]):\s+                              # "Aria: ", "Difficulty: "
    | (?<!\bMr\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bSt\.)(?<!\bLt\.)(?<!\bSgt\.)
      (?<!\bCapt\.)(?<!\bLv\.)(?<!\bNo\.)(?<!\bvs\.)
      (?<=[.!?…])\s+(?=[^\s.!?…])                 # between sentences
    )""",
    re.VERBOSE,
)
# Text inside a pair of tags, as in "the ⟦1⟧Iron Gate⟦2⟧ is shut".
_TAGGED = re.compile(r"⟦(\d+)⟧(\w(?:[^⟦\n]*[\w.!?])?)⟦(\d+)⟧")
_PLAIN = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})
_ENDINGS = {"?": "؟", "!": "!", ".": ".", "…": "…", ",": "،"}


class OfflineProvider(MachineProvider):
    name = "offline"
    model = "opus-mt-tc-big"

    def __init__(self, folder: Path):
        self._folder = folder
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="offline")
        self._loaded = None

    async def warm_up(self, model, system):
        await asyncio.get_running_loop().run_in_executor(self._pool, self._load)

    async def translate(self, text: str) -> str:
        return await asyncio.get_running_loop().run_in_executor(self._pool, self._translate, text)

    def _translate(self, text: str) -> str:
        """Tagged text is translated by itself, or its tags would end up around other words."""
        inside: dict[str, str] = {}

        def lift(match: re.Match[str]) -> str:
            inside[match[1]] = f"⟦{match[1]}⟧{self._plain(match[2])}⟦{match[3]}⟧"
            return f"⟦{match[1]}⟧"

        result = self._plain(_TAGGED.sub(lift, text))
        for number, tagged in inside.items():
            result = result.replace(f"⟦{number}⟧", tagged)
        return result

    def _plain(self, text: str) -> str:
        parts = _SEPARATORS.split(text.translate(_PLAIN))
        # Odd entries are the separators, which are copied.
        spoken = [n for n in range(0, len(parts), 2) if any(ch.isalpha() for ch in parts[n])]
        for n, arabic in zip(spoken, self._run([parts[n] for n in spoken])):
            parts[n] = _tidy(parts[n], arabic)
        return "".join(parts)

    def _run(self, sentences: list[str]) -> list[str]:
        """It takes a capital for a name and may leave the word in English, so those get a retry."""
        results = self._ask(sentences)
        for n, (sentence, result) in enumerate(zip(sentences, results)):
            left = {w for w in re.findall(r"\b[A-Z][a-z]+\b", result) if w in sentence}
            if left:
                lower = re.sub(r"\w+", lambda m: m[0].lower() if m[0] in left else m[0], sentence)
                results[n] = self._ask([lower])[0]
        return results

    def _ask(self, sentences: list[str]) -> list[str]:
        translator, source, target = self._load()
        pieces = [source.encode(_send_markers(s), out_type=str) for s in sentences]
        if any(len(p) > _MAX_PIECES for p in pieces):
            raise ProviderError("bad_output", "A sentence is too long for the offline engine")
        replies = translator.translate_batch(
            [[">>ara<<", *p, "</s>"] for p in pieces],
            beam_size=_BEAM,
            disable_unk=True,
            max_decoding_length=2 * max(map(len, pieces), default=0) + 20,
        )
        results = [target.decode(r.hypotheses[0]).strip() for r in replies]
        if not all(results):
            raise ProviderError("bad_output", "The offline engine returned nothing")
        return [_return_markers(s, r) for s, r in zip(sentences, results)]

    def _load(self):
        if self._loaded is None:
            try:
                import ctranslate2
                import sentencepiece

                self._loaded = (
                    ctranslate2.Translator(
                        str(self._folder), device="cpu", compute_type="int8", intra_threads=_THREADS
                    ),
                    *(
                        sentencepiece.SentencePieceProcessor(model_proto=(self._folder / f).read_bytes())
                        for f in ("source.spm", "target.spm")
                    ),
                )
            except (OSError, RuntimeError, ValueError) as error:
                raise ProviderError("offline_model", str(error))
        return self._loaded


def _send_markers(text: str) -> str:
    """As "Q71", which the model takes for a name and keeps. A word touching one is not translated."""
    text = re.sub(r"(?<=\w)(?=⟦)|(?<=⟧)(?=[\w⟦])", " ", text)
    return re.sub(r"⟦(\d+)⟧", r"Q7\1", text)


def _return_markers(source: str, arabic: str) -> str:
    for number in re.findall(r"⟦(\d+)⟧", source):  # only these: a game may have its own "Q7"
        marker = f"⟦{number}⟧"
        # Close the gaps that _send_markers opened.
        before = r"\s*" if re.search(rf"[\w⟧]{marker}", source) else ""
        after = r"\s*" if re.search(rf"{marker}[\w⟦]", source) else ""
        arabic = re.sub(rf"{before}Q7{number}(?!\d){after}", marker, arabic)
    return arabic


def _tidy(source: str, arabic: str) -> str:
    """Undo subtitle habits: brackets around names, and end marks missing or on the wrong side."""
    arabic = arabic.replace("?", "؟")
    if "(" not in source:
        arabic = arabic.replace("(", "").replace(")", "")
    if source[0] not in ".…!?":
        arabic = arabic.lstrip(".…!؟ ")
    arabic = re.sub(r"\s+(?=[،؛؟.!٪])", "", arabic)
    end = _ENDINGS.get(source.rstrip()[-1])
    if end is None:
        return arabic.rstrip(".") or arabic
    if arabic[-1:] not in ".…!؟،":
        arabic += "..." if source.endswith("...") else end
    return arabic

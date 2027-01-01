"""Shared by engines that translate one text at a time and cannot follow instructions.

Tags and glossary terms still hold: both travel as markers, and a text that loses one is translated
again around its markers.
"""

import asyncio
import json
import re
from abc import abstractmethod
from collections import Counter

from .base import Completion, Provider

_MARKER = re.compile(r"⟦\s*(\d+)\s*⟧")
_FIRST_TERM = 900  # glossary markers, far above the numbers the pipeline uses


class MachineProvider(Provider):
    uses_history = False
    retries = 1  # the answer rarely changes, and a hint means nothing to it
    model: str
    parallel = 4  # lines at once

    @abstractmethod
    async def translate(self, text: str) -> str:
        """English to Arabic, keeping ⟦n⟧ markers where it can."""

    async def complete(self, system, user, schema, model, effort, live=False):
        payload = json.loads(user)
        terms = {t["term"].casefold(): t["arabic"] for t in payload.get("glossary", [])}
        gate = asyncio.Semaphore(self.parallel)

        async def one(line: dict) -> dict:
            async with gate:
                return {"id": line["id"], "text": await self._line(line["text"], terms)}

        done = await asyncio.gather(*map(one, payload["lines"]), return_exceptions=True)
        good = [d for d in done if isinstance(d, dict)]
        # Keep what worked. The pipeline asks again for the rest, and then hears why they failed.
        if not good:
            raise next(d for d in done if isinstance(d, BaseException))
        usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
        return Completion({"translations": good}, self.model, usage)

    async def models(self):
        return [self.model]

    async def _line(self, text: str, terms: dict[str, str]) -> str:
        """Glossary terms travel as markers too, and come back as the agreed Arabic."""
        arabic: list[str] = []

        def lock(match: re.Match[str]) -> str:
            target = terms.get(match[0].casefold())
            if target is None:
                return match[0]  # one of the pipeline's own markers
            arabic.append(target)
            return f"⟦{_FIRST_TERM + len(arabic) - 1}⟧"

        if terms:
            words = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
            text = re.sub(rf"⟦\d+⟧|(?<!\w)(?:{words})(?!\w)", lock, text, flags=re.IGNORECASE)

        result = await self._words(text)
        if _numbers(result) != _numbers(text):
            result = await self._between_markers(text)
        return _MARKER.sub(
            lambda m: arabic[int(m[1]) - _FIRST_TERM] if int(m[1]) >= _FIRST_TERM else m[0], result
        )

    async def _between_markers(self, text: str) -> str:
        """Rougher grammar, but no marker can get lost: they are never sent."""
        parts = re.split(r"(⟦\d+⟧)", text)
        for n in range(0, len(parts), 2):
            words = parts[n].strip()
            if words:
                parts[n] = parts[n].replace(words, await self._words(words))
        return "".join(parts)

    async def _words(self, text: str) -> str:
        has_words = any(ch.isalpha() for ch in _MARKER.sub("", text))
        return await self.translate(text) if has_words else text


def _numbers(text: str) -> Counter:
    return Counter(int(n) for n in _MARKER.findall(text))

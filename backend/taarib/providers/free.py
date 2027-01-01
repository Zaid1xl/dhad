"""Free translation without a key: Google Translate, then MyMemory when Google declines.

Both are public web services with their own limits, and translate from English one line at a time.
They know nothing of the scene, the speaker or the style, so an AI engine reads better.
"""

import asyncio
import functools
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import requests
from deep_translator import GoogleTranslator, MyMemoryTranslator, exceptions, google, mymemory

from .base import ProviderError
from .machine import MachineProvider

_TIMEOUT_SECONDS = 8


class _TimedRequests:
    """deep-translator sets no timeout, so one lost reply would hold a subtitle for ever."""

    # One session keeps its connections open, which saves a handshake for every subtitle.
    get = staticmethod(functools.partial(requests.Session().get, timeout=_TIMEOUT_SECONDS))


google.requests = mymemory.requests = _TimedRequests


class Declined(Exception):
    """The service refuses for now. `rest` is how many seconds to leave it alone."""

    def __init__(self, rest: float):
        super().__init__("declined")
        self.rest = rest


def _google(text: str, email: str) -> str:
    return GoogleTranslator(source="en", target="ar").translate(text) or ""


def _mymemory(text: str, email: str) -> str:
    found = MyMemoryTranslator("en-US", "ar-SA", email=email or None).translate(text, return_all=True)
    best, matches = found[0], [m for m in found[1:] if isinstance(m, dict)]
    # Limits and mistakes arrive as a "translation" in English capitals.
    if re.match(r"MYMEMORY WARNING|QUERY LENGTH|INVALID |PLEASE SELECT|'\w+' IS", best, re.IGNORECASE):
        raise Declined(3600 if "WARNING" in best.upper() else 60)
    # It prefers sentences people translated before, even when they are only similar to ours.
    if not any(m.get("translation") == best and float(m.get("match") or 0) >= 0.99 for m in matches):
        machine = [m["translation"] for m in matches if m.get("created-by") == "MT!"]
        best = machine[0] if machine else best
    return best


class Service:
    def __init__(self, name: str, call: Callable[[str, str], str], max_bytes: int, gap: float, rest: float):
        self.name = name
        self.max_bytes = max_bytes
        self._call = call
        self._gap = gap  # seconds between requests
        self._rest = rest  # after "too many requests"
        self._next = 0.0
        self._closed_until = 0.0

    @property
    def open(self) -> bool:
        return time.monotonic() >= self._closed_until

    async def translate(self, text: str, email: str, pool: ThreadPoolExecutor) -> str:
        now = time.monotonic()
        start = max(now, self._next)
        self._next = start + self._gap
        await asyncio.sleep(start - now)
        if not self.open:  # it closed while this line was waiting its turn
            raise Declined(0)
        try:
            return await asyncio.get_running_loop().run_in_executor(pool, self._call, text, email)
        except exceptions.TooManyRequests:
            self._close(self._rest)
            raise Declined(self._rest)
        except Declined as declined:
            self._close(declined.rest)
            raise
        except exceptions.RequestError:
            self._close(60)
            raise Declined(60)

    def _close(self, seconds: float) -> None:
        self._closed_until = max(self._closed_until, time.monotonic() + seconds)


def services() -> list[Service]:
    # Google allows 5 requests a second. Its robot check lasts longer than a moment.
    return [
        Service("Google Translate", _google, max_bytes=4500, gap=0.21, rest=600),
        Service("MyMemory", _mymemory, max_bytes=480, gap=0.1, rest=3600),
    ]


class FreeProvider(MachineProvider):
    name = "free"
    model = "free"  # there is nothing to choose, but saved lines record a model

    def __init__(self, email: str = "", chain: list[Service] | None = None):
        self._email = email
        self._chain = services() if chain is None else chain
        self._pool = ThreadPoolExecutor(self.parallel, thread_name_prefix="free")

    async def translate(self, text: str) -> str:
        offline: Exception | None = None
        for service in self._chain:
            if not service.open:
                continue
            try:
                pieces = _split(text, service.max_bytes)
                done = [await service.translate(p, self._email, self._pool) for p in pieces]
                if all(d.strip() for d in done):
                    return " ".join(done)
            except (Declined, exceptions.TranslationNotFound):
                pass  # the next service may still answer
            except (requests.RequestException, ValueError) as error:
                offline = error
        if offline and any(service.open for service in self._chain):
            raise ProviderError("connection", str(offline))
        raise ProviderError("free_limit")


def _split(text: str, max_bytes: int) -> list[str]:
    """At sentence ends where possible, else between words."""
    if len(text.encode()) <= max_bytes:
        return [text]
    pieces = [""]
    for part in re.split(r"(?<=[.!?…])\s+", text):
        for chunk in [part] if len(part.encode()) <= max_bytes else part.split():
            joined = f"{pieces[-1]} {chunk}".strip()
            if len(joined.encode()) <= max_bytes:
                pieces[-1] = joined
            else:
                pieces.append(chunk)
    return [p for p in pieces if p]

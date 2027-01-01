"""Models on this PC. They are small, so they get one text at a time and a short brief.

Measured with qwen2.5:7b: given the batches and ⟦0⟧ markers that larger models handle, it dropped
nearly every marker, and sometimes repeated one word until its window was full. With single texts,
{0} markers and a few examples to copy, it keeps them. When an answer is still wrong, the next one is
held to a pattern: Arabic letters, and every marker in its place.
"""

import asyncio
import json
import re

import httpx

from .. import prompts
from .base import Completion, Provider, ProviderError, code_for_status

# The first request loads the model from disk, which can take minutes.
_TIMEOUT = httpx.Timeout(600.0, connect=5.0)
# Ollama's default window is small and it silently drops what does not fit.
_CONTEXT_TOKENS = 8192
_PARALLEL = 2
# Ollama unloads a model after five idle minutes, and loading it again takes many seconds.
_KEEP_LIVE, _KEEP_AFTER = "30m", "5m"

_MARKER = re.compile(r"⟦(\d+)⟧")
_BRACES = re.compile(r"\{\s*(\d+)\s*\}")
_BREAKS = ("\n", "\r\n", "\\n", "\\r")
# Small models mix in the digits and stops of other languages.
_ARABIC = r"[\u0600-\u06ff0-9 .,!?:;%'\"()/+*&-]"
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9]*")
_TIDY = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹。，", "01234567890123456789.،")


class OllamaProvider(Provider):
    name = "ollama"
    short_brief = True

    def __init__(self, base_url: str):
        self.client = httpx.AsyncClient(base_url=base_url, timeout=_TIMEOUT)

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            reply = await self.client.request(method, path, json=body)
            reply.raise_for_status()
            return reply.json()
        except httpx.HTTPStatusError as error:
            detail = error.response.text[:300]
            raise ProviderError(code_for_status(error.response.status_code), detail) from error
        except httpx.HTTPError as error:
            raise ProviderError("connection", str(error)) from error
        except ValueError as error:
            raise ProviderError("provider", "The server at this address is not Ollama.") from error

    async def complete(self, system, user, schema, model, effort, live=False):
        payload = json.loads(user)
        usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
        gate = asyncio.Semaphore(_PARALLEL)

        async def one(line: dict) -> dict:
            pieces = _pieces(line["text"], line.get("markers", {}))
            brief = system + prompts.local_notes(line, payload.get("glossary", []))
            for piece in pieces:
                if any(ch.isalpha() for ch in _MARKER.sub("", piece.text)):
                    async with gate:
                        piece.text = await self._ask(
                            brief, piece.text, payload.get("previous", []), model, "fix" in line, usage, live
                        )
            return {"id": line["id"], "text": "".join(piece.render() for piece in pieces)}

        done = await asyncio.gather(*map(one, payload["lines"]), return_exceptions=True)
        good = [d for d in done if isinstance(d, dict)]
        # Keep what worked. The pipeline asks again for the rest, and then hears why they failed.
        if not good:
            raise next(d for d in done if isinstance(d, BaseException))
        return Completion({"translations": good}, model, usage)

    async def _ask(
        self, brief: str, text: str, previous: list[dict], model: str, again: bool, usage: dict,
        live: bool = False,
    ) -> str:
        examples = [*prompts.LOCAL_EXAMPLES, *((p["text"], p["arabic"]) for p in previous)]
        messages = [{"role": "system", "content": brief}]
        for english, arabic in examples:
            answer = json.dumps({"arabic": arabic}, ensure_ascii=False) if again else arabic
            messages.append({"role": "user", "content": english})
            messages.append({"role": "assistant", "content": answer})
        messages.append({"role": "user", "content": _MARKER.sub(r"{\1}", text)})
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "num_ctx": _CONTEXT_TOKENS,
                "num_predict": (40 if live else 100) + 2 * len(text),  # ends an answer that repeats itself forever
                "temperature": 0.5 if again else 0.2,  # the same question must not get the same answer
            },
            "think": False,  # qwen3 and others would think for seconds before each subtitle
        }
        if live:
            body["keep_alive"] = _KEEP_LIVE
        if again:
            body["format"] = _held_to(text)
        try:
            reply = await self._call("POST", "/api/chat", body)
        except ProviderError as error:
            if "think" in str(error):
                del body["think"]  # this model has no such switch
            elif again and error.code == "provider":
                del body["format"]  # a version of Ollama that does not know patterns
            else:
                raise
            reply = await self._call("POST", "/api/chat", body)
        usage["input_tokens"] += reply.get("prompt_eval_count", 0)
        usage["output_tokens"] += reply.get("eval_count", 0)
        if reply.get("done_reason") == "length":
            raise ProviderError("truncated")
        answer = reply.get("message", {}).get("content") or ""
        if again and answer.lstrip().startswith("{\""):
            try:
                answer = str(json.loads(answer)["arabic"])
            except (ValueError, KeyError) as error:
                raise ProviderError("bad_output", str(error)) from error
        answer = " ".join(answer.split()).translate(_TIDY)
        if answer[:1] in '"“«' and text[:1] not in '"“«':
            answer = answer.strip('"“”«»')
        return _BRACES.sub(r"⟦\1⟧", answer)

    async def warm_up(self, model, system):
        await self._keep(model, _KEEP_LIVE)
        # Ollama remembers the start of a conversation. Reading the brief and the examples now
        # saves the first subtitle that wait.
        await self._ask(system, "Yes.", [], model, False, {"input_tokens": 0, "output_tokens": 0}, True)

    async def cool_down(self, model):
        await self._keep(model, _KEEP_AFTER)  # a game may need the graphics memory

    async def _keep(self, model: str, time: str) -> None:
        """A request without a prompt only loads the model. Another window size would load it twice."""
        options = {"num_ctx": _CONTEXT_TOKENS}
        await self._call("POST", "/api/generate", {"model": model, "keep_alive": time, "options": options})

    async def models(self):
        return [m["name"] for m in (await self._call("GET", "/api/tags")).get("models", [])]


def _held_to(text: str) -> dict:
    """A schema only a usable answer fits: Arabic, Latin words of the original such as HP, and each
    marker exactly once. They keep the order of the original, which Arabic can live with."""
    words = dict.fromkeys(_LATIN.findall(_MARKER.sub(" ", text)))
    names = [w for w in words if len(w) > 1 and (w.isupper() or any(c.isdigit() for c in w))]
    run = f"({'|'.join([_ARABIC, *names])})*"
    held = run + "".join(rf"\{{{n}\}}{run}" for n in _MARKER.findall(text))
    return {
        "type": "object",
        "properties": {"arabic": {"type": "string", "pattern": f"^{held}$"}},
        "required": ["arabic"],
    }


class _Piece:
    """Text to translate in one go. `wraps` are line breaks inside a sentence: (place, marker)."""

    def __init__(self, text: str):
        core = text.strip()
        self.before = text[: len(text) - len(text.lstrip())] if core else text
        self.after = text[len(text.rstrip()) :] if core else ""
        self.text = core
        self.wraps: list[tuple[float, str]] = []

    def join(self, marker: str, text: str) -> None:
        self.wraps.append((len(self.text), marker))
        self.text += " " + text.strip()
        self.after = text[len(text.rstrip()) :]
        self._length = len(self.text)

    def render(self) -> str:
        text = self.text
        for place, marker in reversed(self.wraps):
            # The Arabic wraps at about the same point of the sentence.
            wanted = place / self._length * len(self.text)
            spaces = [m.start() for m in re.finditer(" ", text) if m.start() <= len(self.text)]
            at = min(spaces, key=lambda s: abs(s - wanted), default=len(text))
            text = text[:at] + marker + text[at + 1 :]
        return self.before + text + self.after


def _pieces(text: str, markers: dict[str, str]) -> list[_Piece]:
    """Splits at line breaks, which are never sent, so none can get lost. A sentence that runs over
    a break is translated whole and wrapped again."""
    breaks = [re.escape(m) for m, token in markers.items() if token in _BREAKS]
    if not breaks:
        return [_Piece(text)]
    parts = re.split(f"({'|'.join(breaks)})", text)
    pieces = [_Piece(parts[0])]
    for marker, part in zip(parts[1::2], parts[2::2]):
        words = _MARKER.sub("", part).strip()
        if pieces[-1].text and words[:1].islower():
            pieces[-1].join(marker, part)
        else:
            pieces += [_Literal(marker), _Piece(part)]
    return pieces


class _Literal(_Piece):
    def __init__(self, marker: str):
        super().__init__("")
        self.before = marker

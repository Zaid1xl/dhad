"""Models on this PC. They are small, so they get a short brief, and one text or a short list.

Measured with qwen2.5:7b: given the batches and ⟦0⟧ markers that larger models handle, it dropped
nearly every marker, and sometimes repeated one word until its window was full. With single texts,
{0} markers and a few examples to copy, it keeps them.

One in four answers also had a few Chinese or Russian letters. All but short ones are therefore held to
a pattern: Arabic, the abbreviations of the original, and every marker in its place. A pattern can trap
a model as well, so the last attempt is always free.
"""

import asyncio
import json
import re

import httpx

from .. import prompts
from ..quality import acronyms, gibberish
from .base import Completion, Provider, ProviderError, code_for_status

# The first request loads the model from disk, which can take minutes.
_TIMEOUT = httpx.Timeout(600.0, connect=5.0)
# Ollama's default window is small and it silently drops what does not fit.
# Each text it translates at the same time gets a window of its own, so this one is modest: with four
# of them, a 7B model still fits into 8 GB.
_CONTEXT_TOKENS = 4096
_LARGE_CONTEXT_TOKENS = 16384
# In letters. Above the first, qwen2.5:7b slips into Chinese or Russian so often that the pattern pays
# from the first attempt. Above the second, a retry goes in parts.
_HELD_FIRST = 40
_LONG = 160
# Ollama unloads a model after five idle minutes, and loading it again takes many seconds.
_KEEP_LIVE, _KEEP_AFTER = "30m", "5m"

_MARKER = re.compile(r"⟦(\d+)⟧")
_BRACES = re.compile(r"\{\s*(\d+)\s*\}")
_BREAKS = ("\n", "\r\n", "\\n", "\\r")
# Small models mix in the digits and stops of other languages.
_SIGNS = " .,!?:;%'()/+*&-"
_ARABIC = r"[\u0621-\u063a\u0641-\u064a،؛؟«»0-9 .,!?:;%'()/+*&-]"
_NUMBERED = re.compile(r"(\d+)\s*[|｜]\s*(.+)")
_TIDY = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹。，", "01234567890123456789.،")


class OllamaProvider(Provider):
    name = "ollama"
    short_brief = True
    parallel = 4  # Ollama queues what it is not set up to do at the same time
    together = 6

    def __init__(self, base_url: str):
        self.client = httpx.AsyncClient(base_url=base_url, timeout=_TIMEOUT)
        self.lane: httpx.AsyncClient | None = None  # a faster way for batches: see ollama_fast.py

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        # Live requests say how long the model should stay, and always go to the user's own Ollama.
        lane = self.lane if path == "/api/chat" and "keep_alive" not in (body or {}) else None
        try:
            try:
                reply = await (lane or self.client).request(method, path, json=body)
            except httpx.TransportError:
                if not lane:
                    raise
                if self.lane is lane:
                    self.lane = None  # it was closed, or it broke down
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
        lines, terms, previous = payload["lines"], payload.get("glossary", []), payload.get("previous", [])
        usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
        gate = asyncio.Semaphore(self.parallel)

        async def ask(text: str, notes: str = "", again: bool = False, held: bool = False) -> str:
            async with gate:
                return await self._ask(system, text, previous, model, again, usage, live, notes, held)

        async def one(line: dict) -> dict:
            pieces = _pieces(line["text"], line.get("markers", {}))
            notes = prompts.local_notes(line, terms)
            again = "fix" in line
            held = not live and not line.get("last")
            for piece in pieces:
                # A small model that lost its way in a long text manages it sentence by sentence.
                parts = _sentences(piece.text) if again else [piece.text]
                for n, part in enumerate(parts):
                    if any(ch.isalpha() for ch in _MARKER.sub("", part)):
                        parts[n] = await ask(part, notes, again, held and (again or len(part) > _HELD_FIRST))
                piece.text = " ".join(parts)
            return {"id": line["id"], "text": "".join(piece.render() for piece in pieces)}

        kinds = {n.get("hint", "") for n in lines}
        if not live and 1 < len(lines) <= self.together and all(_plain(n) for n in lines) and len(kinds) == 1:
            notes = f"Each of the next texts is {hint} in the game." if (hint := kinds.pop()) else ""
            try:
                if texts := _split_list(await ask(_as_list(n["text"] for n in lines), notes), len(lines)):
                    good = [{"id": n["id"], "text": text} for n, text in zip(lines, texts)]
                    return Completion({"translations": good}, model, usage)
            except ProviderError as error:
                if error.code not in ("truncated", "bad_output"):
                    raise
            # The list came back incomplete, so nobody knows which line is which. One by one, then.

        done = await asyncio.gather(*map(one, lines), return_exceptions=True)
        good = [d for d in done if isinstance(d, dict)]
        # Keep what worked. The pipeline asks again for the rest, and then hears why they failed.
        if not good:
            raise next(d for d in done if isinstance(d, BaseException))
        return Completion({"translations": good}, model, usage)

    async def _ask(
        self, system: str, text: str, previous: list[dict], model: str, again: bool, usage: dict,
        live: bool = False, notes: str = "", held: bool = False,
    ) -> str:
        # Everything up to the notes is the same in every request, so Ollama reads it only once.
        messages = [{"role": "system", "content": system}]
        for english, arabic in [*prompts.LOCAL_EXAMPLES, *((p["text"], p["arabic"]) for p in previous)]:
            messages.append({"role": "user", "content": english})
            messages.append({"role": "assistant", "content": arabic})
        if notes:
            messages.append({"role": "system", "content": notes})
        messages.append({"role": "user", "content": _MARKER.sub(r"{\1}", text)})
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "num_ctx": _window(messages, text),
                # Ends an answer that repeats itself forever.
                "num_predict": 40 + 2 * len(text) if live else 80 + int(1.2 * len(text)),
                "temperature": 0.5 if again else 0.2,  # the same question must not get the same answer
            },
            "think": False,  # qwen3 and others would think for seconds before each subtitle
        }
        if live:
            body["keep_alive"] = _KEEP_LIVE
        if held:
            # The pattern leaves no room for a missing marker or Chinese letters, but a small model can
            # also lose its way in it. Then a free answer is the better one.
            quoted = _guillemets(body["messages"][-1]["content"])
            shape = {"role": "system", "content": 'Answer the next text as {"arabic": "..."} on one line.'}
            asked = {**body, "messages": [*messages[:-1], shape, {"role": "user", "content": quoted}]}
            answer = _from_json(await self._send({**asked, "format": _held_to(text)}, usage, strict=False))
            if quoted != body["messages"][-1]["content"]:
                answer = answer.replace("«", '"').replace("»", '"')
            if answer and not gibberish(text, answer):
                return _tidy(answer, text)
        return _tidy(await self._send(body, usage), text)

    async def _send(self, body: dict, usage: dict, strict: bool = True) -> str:
        """The model's answer. Not strict: "" when it is unusable or cannot be asked for."""
        try:
            reply = await self._call("POST", "/api/chat", body)
        except ProviderError as error:
            if "think" in str(error) and "think" in body:
                return await self._send({k: v for k, v in body.items() if k != "think"}, usage, strict)
            if "repeat limit" in str(error):
                if strict:
                    raise ProviderError("truncated", str(error)) from error
                return ""
            if not strict and error.code == "provider":
                return ""  # a version of Ollama that does not know patterns
            raise
        usage["input_tokens"] += reply.get("prompt_eval_count", 0)
        usage["output_tokens"] += reply.get("eval_count", 0)
        if reply.get("done_reason") == "length":
            if strict:
                raise ProviderError("truncated")
            return ""
        return reply.get("message", {}).get("content") or ""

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


def _window(messages: list[dict], text: str) -> int:
    """How many tokens Ollama makes room for. The same for nearly all texts, since another size loads
    the model again. Arabic has about two letters for each token, and the answer needs room too."""
    size = sum(len(m["content"]) for m in messages) / 2 + 1.2 * len(text) + 80
    return _CONTEXT_TOKENS if size < _CONTEXT_TOKENS else _LARGE_CONTEXT_TOKENS


def _plain(line: dict) -> bool:
    """Nothing to copy, and nothing to know about it."""
    return set(line) <= {"id", "text", "hint"} and not _MARKER.search(line["text"])


def _as_list(texts) -> str:
    return "\n".join(f"{n}| {text}" for n, text in enumerate(texts, 1))


def _split_list(answer: str, count: int) -> list[str] | None:
    """The lines of "1| ...", or None unless each one is there once and in order."""
    found = [_NUMBERED.fullmatch(line.strip()) for line in answer.strip().splitlines() if line.strip()]
    if len(found) != count or not all(found):
        return None
    if [int(m[1]) for m in found] != list(range(1, count + 1)):
        return None
    return [m[2].strip() for m in found]


def _sentences(text: str) -> list[str]:
    """Long texts in parts of a few sentences."""
    parts = [""]
    for sentence in re.split(r"(?<=[.!?…])\s+(?=[^a-z])", text) if len(text) > _LONG else [text]:
        if parts[-1] and len(parts[-1]) + len(sentence) > _LONG:
            parts.append("")
        parts[-1] = f"{parts[-1]} {sentence}".strip()
    return parts


def _tidy(answer: str, text: str) -> str:
    lines = answer.splitlines() if _NUMBERED.match(text) else [answer]  # a list keeps its lines
    answer = "\n".join(" ".join(line.split()) for line in lines).translate(_TIDY)
    if answer[:1] in '"“«' and text[:1] not in '"“«':
        answer = answer.strip('"“”«»')
    answer = _BRACES.sub(r"⟦\1⟧", answer)
    for spaced in re.findall(r"⟦\d+⟧(?= )", text):  # "<b>Ann</b> joined" keeps its space
        answer = re.sub(rf"({spaced})(?=[^\W\d_])", r"\1 ", answer)
    return answer


def _from_json(answer: str) -> str:
    """The text in {"arabic": "..."}, also when quotes or line breaks inside it broke the JSON."""
    try:
        return str(json.loads(answer, strict=False)["arabic"])
    except (ValueError, KeyError, TypeError):
        broken = re.search(r'"arabic"\s*:\s*"(.*?)"?\s*\}?\s*$', answer, re.DOTALL)
        return broken[1].replace('\\"', '"').replace("\\n", " ") if broken else ""


def _guillemets(text: str) -> str:
    """A model that writes a " would end the JSON in the middle of its answer."""
    return re.sub(r'"([^"]*)"', r"«\1»", text).replace('"', "'")


def _held_to(text: str) -> dict:
    """A schema only a usable answer fits: Arabic, names of the original such as HP, and each marker
    exactly once. They keep the order of the original, which Arabic can live with.

    Left out on purpose: diacritics, which a model held to Arabic piles up without end, and quotes and
    backslashes, which would end the JSON early."""
    plain = _MARKER.sub(" ", text)
    signs = {c for c in plain if not c.isalnum() and not c.isspace() and c not in "\"\\'{}"}
    extra = "".join(f"\\{c}" if c in "]^-[" else c for c in sorted(signs - set(_SIGNS)))
    run = f"({'|'.join([_ARABIC[:-2] + extra + _ARABIC[-2:], *map(re.escape, acronyms(text))])})*"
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

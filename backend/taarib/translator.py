"""The translation pipeline: protect, look up, translate, verify, remember."""

import asyncio
import re
from dataclasses import dataclass, field

from . import prompts
from .protect import Protected, TagError, compile_patterns, explain, protect, restore
from .providers.base import Provider, ProviderError
from .store import Store, digest

CHUNK_LINES = 30
CHUNK_CHARS = 6000
PARALLEL_CALLS = 3
# Replies that are worth another try, line by line. After any other error the engine is not usable.
_UNREADABLE = ("bad_output", "truncated")

_LETTERS = re.compile(r"[^\W\d_]+")
_NOT_ARABIC = re.compile(r"[^\W\d_\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]+")
_MARKERS = re.compile(r"⟦\d+⟧")


@dataclass
class Line:
    text: str
    speaker: str = ""
    context: str = ""


@dataclass
class Job:
    """One distinct line. `slots` are the positions in the request that share it."""

    line: Line
    protected: Protected
    terms: list[dict]
    key: str
    line_key: str
    slots: list[int] = field(default_factory=list)
    code: str = "tags"  # why the last attempt failed, and the detail
    problem: str = ""


def _mentions(term: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE) is not None


def _foreign(job: Job, text: str) -> list[str]:
    """Letters of other languages that small models slip into the Arabic, such as "sistري" or
    Chinese. Latin words that the original or the glossary has, such as "HP", are fine."""
    own = [job.line.text, job.line.speaker, *(t["target"] for t in job.terms)]
    known = {word.casefold() for part in own for word in _LETTERS.findall(part)}
    found = _NOT_ARABIC.findall(_MARKERS.sub(" ", text))
    return [letters for letters in dict.fromkeys(found) if letters.casefold() not in known]


def _hint(job: Job) -> str:
    """Tells the model what was wrong and what the answer needs, word for word."""
    # Not which letters: a small model would only repeat them.
    problem = "it had letters of another language" if job.code == "foreign" else job.problem
    hint = f"The previous attempt was rejected: {problem}."
    if job.protected.tokens:
        needed = ", ".join(f"⟦{n}⟧" for n in range(len(job.protected.tokens)))
        hint += f" The Arabic must contain each of these exactly once, copied verbatim: {needed}."
    if job.code == "foreign":
        hint += " Use Arabic letters only."
    return hint


def chunks_of(jobs: list[Job]) -> list[list[Job]]:
    chunks: list[list[Job]] = []
    size = 0
    for job in jobs:
        length = len(job.protected.text)
        if not chunks or len(chunks[-1]) >= CHUNK_LINES or size + length > CHUNK_CHARS:
            chunks.append([])
            size = 0
        chunks[-1].append(job)
        size += length
    return chunks


def plan(
    store: Store, engine: str, model: str, game: dict, style: str, lines: list[Line], history=None
) -> list[Job | None]:
    """One entry per line, equal lines sharing a Job. None: there is nothing to translate."""
    pattern = compile_patterns(game["tag_patterns"])
    glossary = store.glossary(game["id"])
    jobs: dict[str, Job] = {}
    planned: list[Job | None] = []
    for slot, line in enumerate(lines):
        protected = protect(line.text, pattern)
        if not protected.translatable:
            planned.append(None)
            continue
        terms = [t for t in glossary if _mentions(t["source"], f"{line.speaker}\n{line.text}")]
        line_key = digest(game["id"], style, line.text, line.speaker, line.context)
        # Only the terms this line uses take part in the key, so adding a new character does
        # not throw away the rest of the game's cache.
        used = [[t["source"], t["target"], t["gender"], t["notes"]] for t in terms]
        # Without history the key is what it always was, so older saved lines stay valid.
        before = [[turn["text"] for turn in history]] if history else []
        key = digest(line_key, engine, model, used, *before)
        job = jobs.setdefault(key, Job(line, protected, terms, key, line_key))
        job.slots.append(slot)
        planned.append(job)
    return planned


def request_for(chunk: list[Job], history: list[dict] | None = None) -> str:
    request, terms = [], {}
    for number, job in enumerate(chunk):
        entry: dict = {"id": number, "text": job.protected.text}
        if job.protected.tokens:
            entry["markers"] = {f"⟦{n}⟧": t for n, t in enumerate(job.protected.tokens)}
        if job.line.speaker:
            entry["speaker"] = job.line.speaker
        if job.line.context:
            entry["context"] = job.line.context
        if job.problem:
            entry["fix"] = _hint(job)
        request.append(entry)
        terms.update({t["id"]: t for t in job.terms})
    return prompts.user_prompt(request, list(terms.values()), history)


async def translate(
    store: Store,
    provider: Provider,
    model: str,
    effort: str,
    game: dict,
    style: str,
    lines: list[Line],
    force: bool = False,
    history: list[dict] | None = None,
    keep_edits: bool = False,
    live: bool = False,
    cached_only: bool = False,
) -> list[dict | None]:
    """Returns one result per line, in order.

    history: earlier lines as {"text", "arabic"}, sent for reference only. The same line after a
    different conversation is a separate cache entry, because its pronouns may differ.
    keep_edits: with force, still use a line the user corrected by hand.
    live: be quick. A short brief, a short answer and a single retry.
    cached_only: ask no engine. Lines that are not saved come back as None.

    status: "translated", "cached", "skipped" (nothing to translate) or "error". On error the
    original text is returned, so a caller can never ship a line with broken tags.
    tags: the variables and markup that were locked in the line.
    """
    if not provider.uses_history:
        history = None
    pattern = compile_patterns(game["tag_patterns"])
    results: list[dict | None] = [None] * len(lines)
    jobs: list[Job] = []

    for slot, job in enumerate(plan(store, provider.name, model, game, style, lines, history)):
        if job is None:
            results[slot] = _result(lines[slot].text, "skipped")
            continue
        if job.slots[0] != slot:
            continue  # handled where the line first appeared
        hit = store.find(job.key, job.line_key) if not force or keep_edits else None
        if hit and not hit["edited"] and provider.uses_history and _foreign(job, protect(hit["target"], pattern).text):
            hit = None  # saved before this was checked
        if hit and (not force or hit["edited"]):
            missed = _missed(job.terms, job.line.text, hit["target"])
            for same in job.slots:
                results[same] = _result(hit["target"], "cached", hit["id"], missed)
            continue
        jobs.append(job)

    if cached_only:
        return results

    gate = asyncio.Semaphore(PARALLEL_CALLS)
    options = {"live": True} if live else {}
    system = prompts.system_prompt(style, game["name"], game["notes"], provider.short_brief, live)

    async def ask(chunk: list[Job]) -> list[Job]:
        """Translate a chunk and store the good lines. Returns the lines that came back broken."""
        async with gate:
            reply = await provider.complete(
                system,
                request_for(chunk, history),
                prompts.SCHEMA,
                model,
                effort,
                **options,
            )
        store.add_usage(provider.name, reply.model, reply.usage)
        answers = {a["id"]: a["text"] for a in reply.data["translations"]}

        broken = []
        for number, job in enumerate(chunk):
            text = answers.get(number, "").strip()
            job.problem = ""
            try:
                target = restore(text, job.protected) if text else ""
            except TagError as error:
                job.code, job.problem = "tags", str(error)
            else:
                if not text:
                    job.code, job.problem = "no_reply", "no translation was returned"
                elif provider.uses_history and (letters := _foreign(job, text)):
                    job.code, job.problem = "foreign", " ".join(letters)
            if job.problem:
                broken.append(job)
                continue
            if force:
                store.forget_edits(job.line_key)
            row_id = store.remember(
                {
                    "key": job.key,
                    "line_key": job.line_key,
                    "game_id": game["id"],
                    "source": job.line.text,
                    "target": target,
                    "speaker": job.line.speaker,
                    "context": job.line.context,
                    "style": style,
                    "provider": provider.name,
                    "model": model,
                }
            )
            missed = _missed(job.terms, job.line.text, target)
            for slot in job.slots:
                results[slot] = _result(target, "translated", row_id, missed)
        return broken

    async def attempt(chunk: list[Job]) -> list[Job]:
        """Like ask, but an unreadable reply counts as broken lines. Returns those to try again."""
        try:
            return await ask(chunk)
        except ProviderError as error:
            for job in chunk:
                job.code, job.problem = error.code, str(error)
            return chunk if error.code in _UNREADABLE else []

    async def run(chunk: list[Job]) -> None:
        pending = await attempt(chunk)
        for _ in range(min(1, provider.retries) if live else provider.retries):
            # Alone, so one difficult line cannot spoil the others, and the hint is about it only.
            pending = sum(await asyncio.gather(*(attempt([job]) for job in pending)), [])
        for job in chunk:
            if results[job.slots[0]] is None:
                error = {"code": job.code, "message": explain(job.problem, job.protected)}
                for slot in job.slots:
                    results[slot] = _result(job.line.text, "error") | {"error": error}

    await asyncio.gather(*(run(chunk) for chunk in chunks_of(jobs)))
    return [
        result | {"tags": protect(line.text, pattern).tokens} for result, line in zip(results, lines)
    ]


def _missed(terms: list[dict], source: str, target: str) -> list[str]:
    """Glossary terms whose agreed Arabic is absent. A hint for review, since Arabic inflects."""
    return [
        t["source"] for t in terms if t["target"] not in target and _mentions(t["source"], source)
    ]


def _result(text: str, status: str, row_id: int | None = None, missed: list[str] | None = None) -> dict:
    return {"text": text, "status": status, "id": row_id, "missed_terms": missed or [], "error": None}

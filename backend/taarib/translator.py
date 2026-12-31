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
    problem: str = ""


def _mentions(term: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE) is not None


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
            entry["fix"] = f"The previous attempt was rejected: {job.problem}."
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
) -> list[dict]:
    """Returns one result per line, in order.

    history: earlier lines as {"text", "arabic"}, sent for reference only. The same line after a
    different conversation is a separate cache entry, because its pronouns may differ.
    keep_edits: with force, still use a line the user corrected by hand.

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
        if hit and (not force or hit["edited"]):
            missed = _missed(job.terms, job.line.text, hit["target"])
            for same in job.slots:
                results[same] = _result(hit["target"], "cached", hit["id"], missed)
            continue
        jobs.append(job)

    gate = asyncio.Semaphore(PARALLEL_CALLS)
    system = prompts.system_prompt(style, game["name"], game["notes"])

    async def ask(chunk: list[Job]) -> list[Job]:
        """Translate a chunk and store the good lines. Returns the lines that came back broken."""
        async with gate:
            reply = await provider.complete(
                system,
                request_for(chunk, history),
                prompts.SCHEMA,
                model,
                effort,
            )
        store.add_usage(provider.name, reply.model, reply.usage)
        answers = {a["id"]: a["text"] for a in reply.data["translations"]}

        broken = []
        for number, job in enumerate(chunk):
            try:
                text = answers.get(number, "").strip()
                if not text:
                    raise TagError("no translation was returned")
                target = restore(text, job.protected)
            except TagError as error:
                job.problem = str(error)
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

    async def run(chunk: list[Job]) -> None:
        pending = chunk
        try:
            pending = await ask(chunk)
            if pending:
                pending = await ask(pending)
            code, message = "tags", None
        except ProviderError as error:
            code, message = error.code, str(error)
        for job in pending:
            for slot in job.slots:
                results[slot] = _result(job.line.text, "error") | {
                    "error": {
                        "code": code,
                        "message": message or explain(job.problem, job.protected),
                    }
                }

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

"""The translation pipeline: protect, look up, translate, verify, remember."""

import asyncio
import re
from collections import Counter
from dataclasses import dataclass, field

from . import prompts, quality, ui_terms
from .parts import paragraphs, sentences
from .protect import Protected, TagError, compile_patterns, explain, is_break, protect, restore
from .providers.base import Provider, ProviderError
from .store import GENERAL_GAME, Store, digest

CHUNK_LINES = 30
CHUNK_CHARS = 6000
# For small models: the longest line that is translated together with others, and all of them together.
GROUP_LINE = 60
GROUP_CHARS = 400
# Replies that are worth another try, line by line. After any other error the engine is not usable.
_UNREADABLE = ("bad_output", "truncated")
# Parts of long texts that failed elsewhere, so that the next try does not start over.
_good_parts: dict[str, str] = {}


@dataclass
class Line:
    text: str
    speaker: str = ""
    context: str = ""
    key: str = ""  # its name in the game's file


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
    label: str | None = None  # the Arabic of a menu label, which no engine is asked for
    hint: str = ""  # what kind of label it is
    last: bool = False  # the last attempt, in which a small model answers freely
    common: list[dict] = field(default_factory=list)  # words Dhad itself has the Arabic for
    whole: str = ""  # of a part: the text it comes from
    target: str | None = None  # the Arabic, once it is there
    done: asyncio.Event = field(default_factory=asyncio.Event)


def _mentions(term: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE) is not None


def _foreign(job: Job, text: str) -> list[str]:
    """Latin words that the original or the glossary has, such as "HP", are fine."""
    return quality.foreign(text, [job.line.text, job.whole, job.line.speaker, *(t["target"] for t in job.terms)])


def _fault(job: Job, text: str) -> tuple[str, str] | None:
    """What is wrong with the Arabic itself, as a code and a reason."""
    source = job.protected.text
    if reason := quality.gibberish(source, text):
        return "gibberish", reason
    if letters := _foreign(job, text):
        return "foreign", " ".join(letters)
    if quality.untranslated(source, text):
        return "foreign", "it was not translated"
    return None


def _outdated(job: Job, saved: str, pattern) -> bool:
    """Saved before Dhad checked for this fault, or before it knew that something in the text is a tag."""
    arabic = protect(saved, pattern)
    lost = Counter(t for t in job.protected.tokens if not is_break(t)) - Counter(arabic.tokens)
    # The parts of a long text were checked one by one.
    return bool(lost) or (len(paragraphs(job.protected)) == 1 and _fault(job, arabic.text) is not None)


def _hint(job: Job) -> str:
    """Tells the model what was wrong and what the answer needs, word for word."""
    # Not which letters: a small model would only repeat them.
    problem = "it had letters of another language" if job.code == "foreign" else job.problem
    hint = f"The previous attempt was rejected: {problem}."
    if job.protected.tokens:
        needed = ", ".join(f"⟦{n}⟧" for n in range(len(job.protected.tokens)))
        hint += f" The Arabic must contain each of these exactly once, copied verbatim: {needed}."
    if job.code == "foreign":
        kept = quality.acronyms(job.line.text)
        hint += " Write every word in Arabic letters" + (f", except {', '.join(kept)}." if kept else ".")
    if job.code == "gibberish":
        hint += " Translate it plainly and briefly, without diacritics."
    return hint


def small_groups(jobs: list[Job], together: int) -> list[list[Job]]:
    """For small models: short lines together, also when others stand between them, and all others alone.
    The longest come first, so that no long one is left over when the rest is done."""
    groups: list[list[Job]] = []
    open_: dict[str, list[Job]] = {}  # the one being filled for each kind of label
    for job in jobs:
        alone = job.line.speaker or job.line.context or any(map(is_break, job.protected.tokens))
        if alone or len(job.line.text) > GROUP_LINE:
            groups.append([job])
            continue
        group = open_.get(job.hint)
        if not group or len(group) >= together or _letters(group) + len(job.line.text) > GROUP_CHARS:
            groups.append(group := [])
            open_[job.hint] = group
        group.append(job)
    return sorted(groups, key=_letters, reverse=True)


def _letters(jobs: list[Job]) -> int:
    return sum(len(job.line.text) for job in jobs)


def _part(job: Job, text: str, pattern) -> Job | str:
    """One part of a long text, or the text itself when there is nothing to translate in it."""
    protected = protect(text, pattern)
    if not protected.translatable or stays(text, protected.text, job.terms):
        return text
    terms = [t for t in job.terms if _mentions(t["source"], f"{job.line.speaker}\n{text}")]
    key = digest(job.key, text)
    line = Line(text, job.line.speaker, job.line.context)
    common = ui_terms.common(protected.text, terms) if job.common else []
    return Job(line, protected, terms, key, key, common=common, whole=job.whole or job.line.text)


def in_parts(jobs: list[Job], pattern) -> tuple[list[Job], list[tuple[Job, list[Job | str]]]]:
    """What a small model is asked for, and the long texts to put together from it afterwards. A
    paragraph that several texts share is asked for once."""
    asked: list[Job] = []
    wholes = []
    shared: dict[str, Job] = {}
    for job in jobs:
        texts = paragraphs(job.protected)
        if len(texts) == 1:
            asked.append(job)
            continue
        parts: list[Job | str] = []
        for n, text in enumerate(texts):
            part = text if n % 2 else _part(job, text, pattern)
            if isinstance(part, Job) and not part.line.speaker and not part.line.context:
                known = shared.setdefault(text, part)
                if known is part:
                    asked.append(part)
                part = known
            elif isinstance(part, Job):
                asked.append(part)
            parts.append(part)
        wholes.append((job, parts))
    return asked, wholes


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


def stays(text: str, protected: str, glossary: list[dict]) -> bool:
    """Whether a text is the same in Arabic. The user's own word for a compass direction goes first."""
    if quality.compass(text):
        return all(t["source"].casefold() != text.strip().casefold() for t in glossary)
    return quality.technical(text) or quality.garbled(protected)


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
        if not protected.translatable or stays(line.text, protected.text, glossary):
            planned.append(None)
            continue
        terms = [t for t in glossary if _mentions(t["source"], f"{line.speaker}\n{line.text}")]
        line_key = digest(game["id"], style, line.text, line.speaker, line.context)
        # Only the terms this line uses take part in the key, so adding a new character does
        # not throw away the rest of the game's cache.
        used = [[t["source"], t["target"], t["gender"], t["notes"]] for t in terms]
        # Without history the key is what it always was, so older saved lines stay valid.
        before = [[turn["text"] for turn in history]] if history else []
        # A word that someone speaks is not a label.
        label = None if line.speaker else ui_terms.label(protected.text, protected.tokens, glossary)
        hint = ui_terms.hint(line.key, protected.text)
        if label is not None:
            key = digest(line_key, "label", label)
        else:
            key = digest(line_key, engine, model, used, *before, *([{"hint": hint}] if hint else []))
        # Not in the key either: a saved line is not worth less because Dhad learned a word.
        common = ui_terms.common(protected.text, terms)
        job = jobs.setdefault(key, Job(line, protected, terms, key, line_key, label=label, hint=hint, common=common))
        job.slots.append(slot)
        planned.append(job)
    return planned


def refresh_labels(store: Store) -> int:
    """Gives menu labels in the saved translations the Arabic Dhad has for them now, except those
    that were corrected by hand. Returns how many changed."""
    changes = []
    for game in store.games():
        pattern, glossary = compile_patterns(game["tag_patterns"]), store.glossary(game["id"])
        for row in store.short_lines(game["id"]):
            protected = protect(row["source"], pattern)
            label = ui_terms.label(protected.text, protected.tokens, glossary)
            if label is not None and (target := restore(label, protected)) != row["target"]:
                changes.append((target, row["id"]))
    store.correct(changes)
    return len(changes)


def keep_for_general(store: Store, game_id: int) -> None:
    """Before a game is deleted: its saved translations go to the general one, with the keys they would
    have there, so that the same lines are found again."""
    general = store.game(GENERAL_GAME)
    groups: dict[tuple, list[dict]] = {}
    for row in store.translations(game_id, "", -1, 0)["rows"]:
        groups.setdefault((row["provider"], row["model"], row["style"]), []).append(row)
    moved = []
    for (engine, model, style), rows in groups.items():
        lines = [Line(row["source"], row["speaker"], row["context"]) for row in rows]
        for row, job in zip(rows, plan(store, engine, model, general, style, lines)):
            if job:
                moved.append({"id": row["id"], "edited": row["edited"], "key": job.key, "line_key": job.line_key})
    store.move_translations(moved)


def forget_parts() -> None:
    _good_parts.clear()


def request_for(chunk: list[Job], history: list[dict] | None = None) -> str:
    request, terms = [], {}
    for number, job in enumerate(chunk):
        # Engines take "Furniture&Decor" for one word and leave half of it in English. Not "&amp;".
        text = re.sub(r"(?<=[^\W\d_]{2})&(?=[^\W\d_]{2,}(?![\w;]))", " & ", job.protected.text)
        entry: dict = {"id": number, "text": text}
        if job.protected.tokens:
            entry["markers"] = {f"⟦{n}⟧": t for n, t in enumerate(job.protected.tokens)}
        if job.line.speaker:
            entry["speaker"] = job.line.speaker
        if job.line.context:
            entry["context"] = job.line.context
        if job.hint:
            entry["hint"] = job.hint
        if job.problem:
            entry["fix"] = _hint(job)
            if job.last:
                entry["last"] = True
        request.append(entry)
        terms.update({t["id"]: t for t in [*job.terms, *job.common]})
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
    on_result=None,
) -> list[dict | None]:
    """Returns one result per line, in order.

    history: earlier lines as {"text", "arabic"}, sent for reference only. The same line after a
    different conversation is a separate cache entry, because its pronouns may differ.
    keep_edits: with force, still use a line the user corrected by hand.
    live: be quick. A short brief, a short answer and a single retry.
    on_result: called as soon as some lines are ready, with {position: result}.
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

    def keep(job: Job, target: str) -> None:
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

    for slot, job in enumerate(plan(store, provider.name, model, game, style, lines, history)):
        if job is None:
            results[slot] = _result(lines[slot].text, "skipped")
            continue
        if job.slots[0] != slot:
            continue  # handled where the line first appeared
        if not provider.uses_history:
            job.common = []  # a translation service puts a term in as it is, without the right ending
        hit = store.find(job.key, job.line_key) if not force or keep_edits else None
        if hit and not hit["edited"] and provider.uses_history and _outdated(job, hit["target"], pattern):
            hit = None
        if hit and (not force or hit["edited"]):
            missed = _missed(job.terms, job.line.text, hit["target"])
            for same in job.slots:
                results[same] = _result(hit["target"], "cached", hit["id"], missed)
            continue
        if job.label is not None:
            keep(job, restore(job.label, job.protected))
            continue
        jobs.append(job)

    tokens = [protect(line.text, pattern).tokens for line in lines]

    def report(slots: list[int]) -> None:
        if on_result and slots:
            on_result({slot: results[slot] | {"tags": tokens[slot]} for slot in slots})

    report([slot for slot, result in enumerate(results) if result])
    if cached_only:
        return results

    gate = asyncio.Semaphore(provider.parallel)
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
                elif provider.uses_history and (fault := _fault(job, text)):
                    job.code, job.problem = fault
            if job.problem:
                broken.append(job)
                continue
            finish(job, target)
        return broken

    async def attempt(chunk: list[Job]) -> list[Job]:
        """Like ask, but an unreadable reply counts as broken lines. Returns those to try again."""
        try:
            return await ask(chunk)
        except ProviderError as error:
            for job in chunk:
                job.code, job.problem = error.code, str(error)
            return chunk if error.code in _UNREADABLE else []

    def finish(job: Job, target: str | None) -> None:
        """None: every attempt failed."""
        job.target = target
        job.done.set()
        if job.whole:
            return  # `assemble` or `by_sentence` waits for it
        if target is not None:
            keep(job, target)
        else:
            error = {"code": job.code, "message": explain(job.problem, job.protected)}
            for slot in job.slots:
                results[slot] = _result(job.line.text, "error") | {"error": error}
        report(job.slots)

    def joined(job: Job, parts: list[Job | str]) -> str | None:
        """The text with its parts in place. None, and the reason in `job`, if one of them failed."""
        failed = next((part for part in parts if isinstance(part, Job) and part.target is None), None)
        if failed:
            job.code, job.problem = failed.code, explain(failed.problem, failed.protected)
            return None
        return "".join(part.target if isinstance(part, Job) else part for part in parts)

    async def assemble(job: Job, parts: list[Job | str]) -> None:
        await asyncio.gather(*(part.done.wait() for part in parts if isinstance(part, Job)))
        text = joined(job, parts)
        remember(parts, text is None)
        finish(job, text)

    def remember(parts: list[Job | str], incomplete: bool) -> None:
        """If another part failed, the next batch only asks for that one."""
        if len(_good_parts) > 5000:
            _good_parts.clear()
        for part in parts:
            if isinstance(part, Job) and part.target is not None:
                if incomplete:
                    _good_parts[part.key] = part.target
                else:
                    _good_parts.pop(part.key, None)

    def recall(part: Job) -> bool:
        if force or part.key not in _good_parts:
            return False
        finish(part, _good_parts[part.key])
        return True

    async def by_sentence(job: Job, texts: list[str]) -> None:
        parts = [text if n % 2 else _part(job, text, pattern) for n, text in enumerate(texts)]
        await asyncio.gather(*(run([part]) for part in parts if isinstance(part, Job) and not recall(part)))
        text = joined(job, parts)
        remember(parts, text is None)
        finish(job, text)

    async def smaller(pending: list[Job], split) -> list[Job]:
        """A small model that lost its way in a text manages it in parts: first a few sentences at a time,
        and after another failure one by one. Returns the texts that cannot be split."""
        found = [(job, split(job.line.text)) for job in pending]
        await asyncio.gather(*(by_sentence(job, texts) for job, texts in found if len(texts) > 1))
        return [job for job, texts in found if len(texts) == 1]

    async def run(chunk: list[Job]) -> None:
        pending = await attempt(chunk)
        if small:
            pending = await smaller(pending, sentences)
        retries = min(1, provider.retries) if live else provider.retries
        for attempt_number in range(1, retries + 1):
            for job in pending:
                job.last = provider.short_brief and attempt_number == retries
            # Alone, so one difficult line cannot spoil the others, and the hint is about it only.
            pending = sum(await asyncio.gather(*(attempt([job]) for job in pending)), [])
            if small:
                pending = await smaller(pending, lambda text: sentences(text, 0))
        for job in chunk:
            if not job.done.is_set():
                finish(job, None)

    small = provider.together > 0 and not live
    if not small:
        await asyncio.gather(*(run(chunk) for chunk in chunks_of(jobs)))
    else:
        jobs, wholes = in_parts(jobs, pattern)
        groups = small_groups([job for job in jobs if not (job.whole and recall(job))], provider.together)
        await asyncio.gather(*(run(group) for group in groups), *(assemble(*whole) for whole in wholes))
    return [result | {"tags": tags} for result, tags in zip(results, tokens)]


def _missed(terms: list[dict], source: str, target: str) -> list[str]:
    """Glossary terms whose agreed Arabic is absent. A hint for review, since Arabic inflects."""
    return [
        t["source"] for t in terms if t["target"] not in target and _mentions(t["source"], source)
    ]


def _result(text: str, status: str, row_id: int | None = None, missed: list[str] | None = None) -> dict:
    return {"text": text, "status": status, "id": row_id, "missed_terms": missed or [], "error": None}

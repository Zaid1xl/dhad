"""What a batch would cost, before anything is sent."""

import math

from .. import prompts
from ..protect import compile_patterns
from ..providers.claude import PRICES
from ..store import Store
from ..providers.ollama import OllamaProvider
from ..translator import Job, Line, chunks_of, in_parts, plan, request_for, small_groups

# Current AI models think before they answer, and that is billed as output. How much depends on the
# text, so the estimate is a range until a finished batch shows the real ratio.
_THINKING = {"low": 2.0, "medium": 3.0, "high": 5.0}
FREE = ("free", "offline", "ollama")


def tokens(text: str) -> int:
    """Rough on purpose: every vendor counts differently, and exact counting needs a request."""
    plain = sum(ch.isascii() for ch in text)
    return math.ceil(plain / 3.5 + (len(text) - plain) / 1.8)


def _answer(text: str) -> float:
    """Arabic runs a little shorter than English but takes more tokens per letter."""
    return len(text) * 0.9 / 1.8 + 12  # and the JSON around it


def fresh_jobs(store: Store, engine: str, model: str, game: dict, lines: list[Line]) -> list[Job]:
    """What the engine really has to answer: each distinct line that is not saved yet."""
    planned = plan(store, engine, model, game, game["style"], lines)
    distinct = [job for n, job in enumerate(planned) if job and job.slots[0] == n]
    return [job for job in distinct if _asks(store, job)]


def _asks(store: Store, job: Job) -> bool:
    return job.label is None and not store.find(job.key, job.line_key, count=False)


def estimate(
    store: Store, engine: str, model: str, effort: str, game: dict, lines: list[Line]
) -> dict:
    settings = store.settings()
    planned = plan(store, engine, model, game, game["style"], lines)
    distinct = [job for n, job in enumerate(planned) if job and job.slots[0] == n]
    fresh = [job for job in distinct if _asks(store, job)]
    saved = sum(len(job.slots) for job in distinct) - sum(len(job.slots) for job in fresh)
    result = {
        "engine": engine,
        "model": model,
        "strings": len(lines),
        "words": sum(len(line.text.split()) for line in lines),
        "characters": sum(len(job.line.text) for job in fresh),
        "cached": saved,
        "repeated": sum(len(job.slots) - 1 for job in fresh),
        "to_translate": len(fresh),
        "free": engine in FREE,
        "input_tokens": 0,
        "output_tokens": [0, 0],
        "cost_usd": [0.0, 0.0],
        "price": None,
        "calibrated": False,
    }
    if engine in ("free", "offline"):
        return result

    chunks = chunks_of(fresh)
    local = engine == "ollama"
    brief = tokens(prompts.system_prompt(game["style"], game["name"], game["notes"], local))
    if local:  # a request for each group, with the examples
        brief += sum(tokens(english + arabic) for english, arabic in prompts.LOCAL_EXAMPLES)
        asked, _ = in_parts(fresh, compile_patterns(game["tag_patterns"]))
        sent = brief * len(small_groups(asked, OllamaProvider.together))
        sent += sum(tokens(job.protected.text) for job in fresh)
    else:
        sent = sum(brief + tokens(request_for(chunk)) for chunk in chunks)
    answer = sum(_answer(job.line.text) for job in fresh)
    ratio = settings["calibration"].get(f"{model}|{effort}")
    low, high = (ratio, ratio) if ratio else (1.0, _THINKING[effort])
    result["input_tokens"] = sent
    result["output_tokens"] = [round(answer * low), round(answer * high)]
    result["calibrated"] = bool(ratio)
    if engine != "ollama":
        price = settings["prices"].get(model) or (PRICES[model][:2] if model in PRICES else None)
        result["price"] = price and list(price)
        result["cost_usd"] = price and [
            (sent * price[0] + out * price[1]) / 1_000_000 for out in result["output_tokens"]
        ]
    return result

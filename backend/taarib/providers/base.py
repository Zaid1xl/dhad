"""What the pipeline needs from an LLM vendor. Add one by subclassing Provider."""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass

TIMEOUT_SECONDS = 180.0
MAX_OUTPUT_TOKENS = 16000
# A few lines and, for models that think first, the shortest thinking. Never a runaway answer.
LIVE_OUTPUT_TOKENS = 2000


class ProviderError(Exception):
    """`code` is stable and translated by the UI. The message is the vendor's own detail.

    Codes: no_key, no_model, auth, rate_limit, billing, connection, model, refusal, truncated,
    bad_output, provider, free_limit, ollama_missing, ollama_start, ollama_pull, ollama_no_model.
    """

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass
class Completion:
    data: dict
    model: str  # the model that actually answered
    usage: dict  # input_tokens, output_tokens, cost_usd (None when the price is unknown)


class Provider(ABC):
    name: str
    uses_history = True  # False: earlier lines are neither sent nor part of the cache key
    short_brief = False  # True: small models, which lose track of long instructions
    parallel = 3  # requests at the same time
    together = 0  # small models: how many short, plain lines one request may hold
    retries = 2  # for a line that came back broken, each time alone and with the reason

    @abstractmethod
    async def complete(
        self, system: str, user: str, schema: dict, model: str, effort: str, live: bool = False
    ) -> Completion:
        """live: the text is on screen now, so be quick and stay ready for the next one."""

    async def warm_up(self, model: str, system: str) -> None:
        """Live mode is starting: load what takes long to load. `system` is the brief to come."""

    async def cool_down(self, model: str) -> None:
        """Live mode has ended."""

    @abstractmethod
    async def models(self) -> list[str]:
        """Models this account can use. Free to call, so it doubles as the connection test."""


def parse(text: str | None) -> dict:
    """Vendors promise the schema, but check the shape: it decides what gets cached."""
    try:
        data = json.loads(text or "")
        for item in data["translations"]:
            if type(item["id"]) is not int or not isinstance(item["text"], str):
                raise TypeError("wrong field type")
        return data
    except (ValueError, KeyError, TypeError) as error:
        raise ProviderError("bad_output", f"The reply was not in the expected format: {error}")


def code_for_status(status: int | None) -> str:
    return {401: "auth", 403: "auth", 402: "billing", 404: "model", 429: "rate_limit"}.get(
        status or 0, "provider"
    )

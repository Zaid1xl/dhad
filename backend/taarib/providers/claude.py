import anthropic

from .base import (
    LIVE_OUTPUT_TOKENS,
    MAX_OUTPUT_TOKENS,
    TIMEOUT_SECONDS,
    Completion,
    Provider,
    ProviderError,
    code_for_status,
    parse,
)

# US dollars per million tokens: input, output, cache read. Anthropic list prices, December 2026.
# Haiku's rate is for prompts up to 100K tokens; our requests stay far below that.
PRICES = {
    "claude-opus-5-6": (4.00, 20.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-6": (2.00, 10.00, 0.10),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-fable-5-2": (8.00, 40.00, 0.20),
}
CACHE_WRITE = 1.25

# When a safety filter declines a line (violent dialogue can trigger it), the API retries it on
# another Claude model. Haiku has no such fallback.
_FALLBACK_MODELS = {
    "claude-opus-5-6",
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-6",
    "claude-sonnet-5-5",
    "claude-fable-5-2",
    "claude-fable-5-1",
}
_NO_EFFORT = ("claude-haiku-4", "claude-sonnet-4-5")


class ClaudeProvider(Provider):
    name = "claude"

    def __init__(self, api_key: str, base_url: str | None = None):
        self.client = anthropic.AsyncAnthropic(
            api_key=api_key, base_url=base_url, timeout=TIMEOUT_SECONDS
        )

    async def complete(self, system, user, schema, model, effort, live=False):
        output: dict = {"format": {"type": "json_schema", "schema": schema}}
        if not model.startswith(_NO_EFFORT):
            output["effort"] = effort
        extra: dict = {}
        if model in _FALLBACK_MODELS:
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}

        with _errors():
            reply = await self.client.beta.messages.create(
                model=model,
                max_tokens=LIVE_OUTPUT_TOKENS if live else MAX_OUTPUT_TOKENS,
                # The brief is identical for every chunk of a game, so later chunks read it
                # from the prompt cache.
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config=output,
                **extra,
            )

        if reply.stop_reason == "refusal":
            details = reply.stop_details
            raise ProviderError("refusal", (details and details.explanation) or "")
        if reply.stop_reason == "max_tokens":
            raise ProviderError("truncated")
        if reply.stop_reason != "end_turn":
            raise ProviderError("bad_output", f"stop reason: {reply.stop_reason}")
        text = "".join(block.text for block in reply.content if block.type == "text")
        return Completion(parse(text), reply.model, _usage(reply.model, reply.usage))

    async def models(self):
        with _errors():
            return [model.id async for model in self.client.models.list()]


def _usage(model: str, usage) -> dict:
    written = usage.cache_creation_input_tokens or 0
    read = usage.cache_read_input_tokens or 0
    cost = None
    if price := PRICES.get(model):
        fresh, out, cached = price
        cost = (
            (usage.input_tokens + written * CACHE_WRITE) * fresh
            + read * cached
            + usage.output_tokens * out
        ) / 1_000_000
    return {
        "input_tokens": usage.input_tokens + written + read,
        "output_tokens": usage.output_tokens,
        "cost_usd": cost,
    }


class _errors:
    """Maps SDK exceptions to ProviderError. The SDK has already retried what can be retried."""

    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        if isinstance(error, anthropic.APIConnectionError):
            raise ProviderError("connection", str(error)) from error
        if isinstance(error, anthropic.APIStatusError):
            raise ProviderError(code_for_status(error.status_code), error.message) from error
        if isinstance(error, anthropic.APIError):
            raise ProviderError("provider", error.message) from error

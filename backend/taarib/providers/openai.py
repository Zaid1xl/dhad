import openai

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


class OpenAIProvider(Provider):
    name = "openai"

    def __init__(self, api_key: str, base_url: str | None = None):
        self.client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=TIMEOUT_SECONDS)

    # Effort is not forwarded: only OpenAI's reasoning models accept it, and others reject it.
    async def complete(self, system, user, schema, model, effort, live=False):
        with _errors():
            reply = await self.client.responses.create(
                model=model,
                instructions=system,
                input=user,
                max_output_tokens=LIVE_OUTPUT_TOKENS if live else MAX_OUTPUT_TOKENS,
                store=False,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "translations",
                        "schema": schema,
                        "strict": True,
                    }
                },
            )
        if reply.status == "incomplete":
            reason = reply.incomplete_details and reply.incomplete_details.reason
            raise ProviderError("refusal" if reason == "content_filter" else "truncated", reason or "")
        for item in reply.output:
            for part in getattr(item, "content", None) or []:
                if part.type == "refusal":
                    raise ProviderError("refusal", part.refusal)
        return Completion(
            parse(reply.output_text),
            reply.model,
            {
                "input_tokens": reply.usage.input_tokens if reply.usage else 0,
                "output_tokens": reply.usage.output_tokens if reply.usage else 0,
                "cost_usd": None,
            },
        )

    async def models(self):
        with _errors():
            return sorted([model.id async for model in self.client.models.list()])


class _errors:
    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        if isinstance(error, openai.APIConnectionError):
            raise ProviderError("connection", str(error)) from error
        if isinstance(error, openai.APIStatusError):
            raise ProviderError(code_for_status(error.status_code), error.message) from error
        if isinstance(error, openai.APIError):
            raise ProviderError("provider", error.message) from error

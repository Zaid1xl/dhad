import httpx2  # the HTTP client inside google-genai
from google import genai
from google.genai import errors, types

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


class GeminiProvider(Provider):
    name = "gemini"

    def __init__(self, api_key: str, base_url: str | None = None):
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                base_url=base_url,
                timeout=int(TIMEOUT_SECONDS * 1000),
                # Without this the SDK makes a single attempt.
                retry_options=types.HttpRetryOptions(attempts=3),
            ),
        )

    async def complete(self, system, user, schema, model, effort, live=False):
        with _errors():
            reply = await self.client.aio.models.generate_content(
                model=model,
                contents=user,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_json_schema=schema,
                    max_output_tokens=LIVE_OUTPUT_TOKENS if live else MAX_OUTPUT_TOKENS,
                ),
            )
        if not reply.candidates:
            blocked = reply.prompt_feedback and reply.prompt_feedback.block_reason
            raise ProviderError("refusal", str(blocked or ""))
        reason = reply.candidates[0].finish_reason
        if reason == types.FinishReason.MAX_TOKENS:
            raise ProviderError("truncated")
        if reason not in (None, types.FinishReason.STOP):
            raise ProviderError("refusal", reason.name)
        usage = reply.usage_metadata
        return Completion(
            parse(reply.text),
            model,
            {
                "input_tokens": (usage and usage.prompt_token_count) or 0,
                "output_tokens": usage
                and (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
                or 0,
                "cost_usd": None,
            },
        )

    async def models(self):
        with _errors():
            return [
                model.name.removeprefix("models/")
                async for model in await self.client.aio.models.list()
                if "generateContent" in (model.supported_actions or [])
            ]


class _errors:
    def __enter__(self):
        return self

    def __exit__(self, kind, error, trace):
        if isinstance(error, errors.APIError):
            # Google answers 400, not 401, to a malformed key.
            bad_key = "api key" in (error.message or "").lower()
            code = "auth" if bad_key else code_for_status(error.code)
            raise ProviderError(code, error.message or "") from error
        if isinstance(error, httpx2.HTTPError):
            raise ProviderError("connection", str(error)) from error

import httpx

from .base import Completion, Provider, ProviderError, code_for_status, parse

# The first request loads the model from disk, which can take minutes.
_TIMEOUT = httpx.Timeout(600.0, connect=5.0)
# Ollama's default window is small and it silently drops what does not fit.
_CONTEXT_TOKENS = 16384


class OllamaProvider(Provider):
    name = "ollama"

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

    async def complete(self, system, user, schema, model, effort):
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": schema,
            "stream": False,
            "options": {"num_ctx": _CONTEXT_TOKENS},
            "think": False,  # qwen3 and others would think for seconds before each subtitle
        }
        try:
            reply = await self._call("POST", "/api/chat", body)
        except ProviderError as error:
            if "think" not in str(error):
                raise
            del body["think"]  # this model has no such switch
            reply = await self._call("POST", "/api/chat", body)
        if reply.get("done_reason") == "length":
            raise ProviderError("truncated")
        return Completion(
            parse(reply.get("message", {}).get("content")),
            model,
            {
                "input_tokens": reply.get("prompt_eval_count", 0),
                "output_tokens": reply.get("eval_count", 0),
                "cost_usd": 0.0,
            },
        )

    async def models(self):
        return [m["name"] for m in (await self._call("GET", "/api/tags")).get("models", [])]

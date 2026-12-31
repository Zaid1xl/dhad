"""Runs the real vendor SDKs against a local server that imitates each vendor's wire format."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from taarib import prompts
from taarib.providers.base import ProviderError
from taarib.providers.claude import ClaudeProvider
from taarib.providers.gemini import GeminiProvider
from taarib.providers.ollama import OllamaProvider
from taarib.providers.openai import OpenAIProvider

ANSWER = {"translations": [{"id": 0, "text": "مرحبا"}]}
TEXT = json.dumps(ANSWER, ensure_ascii=False)


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers["Content-Length"])
            state["body"] = json.loads(self.rfile.read(size))
            state["path"] = self.path
            data = json.dumps(state["reply"]).encode()
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state = {"status": 200, "url": f"http://127.0.0.1:{httpd.server_port}"}
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield state
    httpd.shutdown()


def complete(provider, model="m"):
    return asyncio.run(provider.complete("sys", "user", prompts.SCHEMA, model, "low"))


def claude_reply(stop="end_turn"):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": [{"type": "text", "text": TEXT}],
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 100,
            "output_tokens": 50,
            "cache_read_input_tokens": 1000,
            "cache_creation_input_tokens": 0,
        },
    }


def test_claude(server):
    server["reply"] = claude_reply()
    result = complete(ClaudeProvider("k", server["url"]), "claude-opus-5-6")
    assert result.data == ANSWER
    assert result.usage["input_tokens"] == 1100
    assert result.usage["cost_usd"] == pytest.approx((100 * 4 + 1000 * 0.2 + 50 * 20) / 1e6)
    body = server["body"]
    assert body["fallbacks"] == "default" and body["output_config"]["effort"] == "low"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "temperature" not in body and "thinking" not in body


@pytest.mark.parametrize(
    "stop, code",
    [("refusal", "refusal"), ("max_tokens", "truncated"), ("schema_enforcement_failed", "bad_output")],
)
def test_claude_unusable_replies(server, stop, code):
    server["reply"] = claude_reply(stop)
    with pytest.raises(ProviderError) as caught:
        complete(ClaudeProvider("k", server["url"]), "claude-haiku-5-5")
    assert caught.value.code == code
    assert "fallbacks" not in server["body"]


def test_openai(server):
    server["reply"] = {
        "id": "r",
        "object": "response",
        "created_at": 0,
        "model": "m-1",
        "status": "completed",
        "output": [
            {
                "id": "o",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": TEXT, "annotations": []}],
            }
        ],
        "usage": {"input_tokens": 7, "output_tokens": 3, "total_tokens": 10},
    }
    result = complete(OpenAIProvider("k", server["url"]))
    assert result.data == ANSWER and result.usage["input_tokens"] == 7
    assert server["body"]["text"]["format"]["strict"] is True


def test_gemini(server):
    server["reply"] = {
        "candidates": [
            {"content": {"role": "model", "parts": [{"text": TEXT}]}, "finishReason": "STOP"}
        ],
        "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3, "thoughtsTokenCount": 2},
    }
    result = complete(GeminiProvider("k", server["url"]))
    assert result.data == ANSWER and result.usage["output_tokens"] == 5
    assert "translations" in json.dumps(server["body"]["generationConfig"])


def test_ollama(server):
    server["reply"] = {
        "message": {"role": "assistant", "content": TEXT},
        "done_reason": "stop",
        "prompt_eval_count": 7,
        "eval_count": 3,
    }
    result = complete(OllamaProvider(server["url"]))
    assert result.data == ANSWER and server["body"]["format"] == prompts.SCHEMA
    assert server["body"]["think"] is False  # qwen3 would think for seconds before each subtitle


def test_ollama_model_without_a_thinking_switch(server, monkeypatch):
    sent = []

    async def call(self, method, path, body=None):
        sent.append(dict(body))
        if "think" in body:
            raise ProviderError("provider", '"m" does not support thinking')
        return {"message": {"content": TEXT}, "done_reason": "stop"}

    monkeypatch.setattr(OllamaProvider, "_call", call)
    assert complete(OllamaProvider(server["url"])).data == ANSWER
    assert ["think" in body for body in sent] == [True, False]


@pytest.mark.parametrize(
    "make, reply",
    [
        (ClaudeProvider, {"type": "error", "error": {"type": "authentication_error", "message": "x"}}),
        (OpenAIProvider, {"error": {"message": "x", "type": "invalid_request_error"}}),
        (GeminiProvider, {"error": {"code": 401, "message": "x", "status": "UNAUTHENTICATED"}}),
    ],
)
def test_wrong_key(server, make, reply):
    server.update(status=401, reply=reply)
    with pytest.raises(ProviderError) as caught:
        complete(make("k", server["url"]))
    assert caught.value.code == "auth"


@pytest.mark.parametrize(
    "make",
    [
        lambda url: ClaudeProvider("k", url),
        lambda url: OpenAIProvider("k", url),
        lambda url: GeminiProvider("k", url),
        lambda url: OllamaProvider(url),
    ],
)
def test_unreachable(make):
    with pytest.raises(ProviderError) as caught:
        complete(make("http://127.0.0.1:9"))
    assert caught.value.code == "connection"

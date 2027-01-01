"""Runs the real vendor SDKs against a local server that imitates each vendor's wire format."""

import asyncio
import json
import re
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
USER = json.dumps({"lines": [{"id": 0, "text": "Hello"}]})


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
    return asyncio.run(provider.complete("sys", USER, prompts.SCHEMA, model, "low"))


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


def ollama(monkeypatch, answer, lines, **payload):
    """Runs lines through a stand-in for the model. `answer` gets the text and the request."""
    sent = []

    async def call(self, method, path, body=None):
        sent.append(json.loads(json.dumps(body)))
        reply = answer(body["messages"][-1]["content"], body)
        if isinstance(reply, dict):
            return reply
        usage = {"prompt_eval_count": 7, "eval_count": 3}
        return {"message": {"content": reply}, "done_reason": "stop", **usage}

    monkeypatch.setattr(OllamaProvider, "_call", call)
    user = json.dumps({"lines": [{"id": n, **line} for n, line in enumerate(lines)], **payload})
    done = asyncio.run(OllamaProvider("http://x").complete("rules", user, prompts.SCHEMA, "m", "low"))
    return [t["text"] for t in done.data["translations"]], sent, done.usage


def test_ollama_gets_one_text_at_a_time_and_simple_markers(monkeypatch):
    lines = [{"text": "Open ⟦0⟧"}, {"text": "Quit"}]
    texts, sent, usage = ollama(monkeypatch, lambda text, _: text.replace("Open", "افتح"), lines)
    assert texts == ["افتح ⟦0⟧", "Quit"]
    assert sorted(b["messages"][-1]["content"] for b in sent) == ["Open {0}", "Quit"]
    assert all(b["think"] is False and b["options"]["num_predict"] < 200 for b in sent)
    assert usage["input_tokens"] == 14 and usage["output_tokens"] == 6


def test_ollama_never_sees_line_breaks(monkeypatch):
    lines = [
        {"text": "Stay here.⟦0⟧Hide now.", "markers": {"⟦0⟧": "\\n"}},
        {"text": "Ten years ago, the snow⟦0⟧buried our village.", "markers": {"⟦0⟧": "\n"}},
    ]
    answers = {
        "Stay here.": "ابق هنا.",
        "Hide now.": "اختبئ الآن.",
        "Ten years ago, the snow buried our village.": "قبل عشر سنوات دفن الثلج قريتنا.",
    }
    texts, _, _ = ollama(monkeypatch, lambda text, _: answers[text], lines)
    assert texts[0] == "ابق هنا.⟦0⟧اختبئ الآن."
    assert texts[1].replace("⟦0⟧", " ") == answers["Ten years ago, the snow buried our village."]


def test_ollama_retry_is_held_to_arabic_and_the_markers(monkeypatch):
    def answer(text, body):
        pattern = body["format"]["properties"]["arabic"]["pattern"]
        assert re.search(pattern, "اضغط {0} لفتح {1}الباب{2}")
        assert not re.search(pattern, "اضغط {0} لفتح الباب{1}")
        assert not re.search(pattern, "اضغط {0} لفتح {1}الdoor{2}")
        return json.dumps({"arabic": "اضغط {0} لفتح {1}الباب{2}"})

    line = {"text": "Press ⟦0⟧ to open the ⟦1⟧door⟦2⟧", "fix": "Keep ⟦0⟧, ⟦1⟧, ⟦2⟧."}
    texts, [body], _ = ollama(monkeypatch, answer, [line])
    assert texts == ["اضغط ⟦0⟧ لفتح ⟦1⟧الباب⟦2⟧"]
    assert "Keep {0}, {1}, {2}." in body["messages"][0]["content"]


def test_ollama_keeps_good_lines_when_one_runs_away(monkeypatch):
    def answer(text, _):
        return {"message": {"content": "ا ا ا"}, "done_reason": "length"} if text == "Bad" else "جيد"

    assert ollama(monkeypatch, answer, [{"text": "Bad"}, {"text": "Good"}])[0] == ["جيد"]
    with pytest.raises(ProviderError) as caught:
        ollama(monkeypatch, answer, [{"text": "Bad"}])
    assert caught.value.code == "truncated"


def test_ollama_glossary_and_speaker_reach_the_model(monkeypatch):
    terms = [{"term": "Vault", "arabic": "القبو"}, {"term": "Keep", "arabic": "الحصن"}]
    line = {"text": "Open the vault", "speaker": "Kael"}
    _, [body], _ = ollama(monkeypatch, lambda *_: "افتح القبو", [line], glossary=terms)
    brief = body["messages"][0]["content"]
    assert "القبو" in brief and "Kael" in brief and "الحصن" not in brief


def test_ollama_stays_loaded_for_live_mode(monkeypatch):
    sent = []

    async def call(self, method, path, body=None):
        sent.append((path, body))
        return {"message": {"content": "مرحبا"}, "done_reason": "stop"}

    monkeypatch.setattr(OllamaProvider, "_call", call)
    engine = OllamaProvider("http://x")
    user = json.dumps({"lines": [{"id": 0, "text": "Hello"}]})
    asyncio.run(engine.warm_up("m", "rules"))
    asyncio.run(engine.complete("rules", user, prompts.SCHEMA, "m", "low", live=True))
    asyncio.run(engine.complete("rules", user, prompts.SCHEMA, "m", "low"))
    asyncio.run(engine.cool_down("m"))
    (load, first), (_, brief), (_, live), (_, batch), (_, last) = sent
    # The first subtitle finds everything before its own words already read.
    assert brief["messages"][:-1] == live["messages"][:-1]
    assert load == "/api/generate" and "prompt" not in first
    # Another window size would load the model a second time.
    assert first["options"]["num_ctx"] == live["options"]["num_ctx"] == batch["options"]["num_ctx"]
    assert first["keep_alive"] == live["keep_alive"] == "30m" and "keep_alive" not in batch
    assert live["options"]["num_predict"] < batch["options"]["num_predict"]
    assert last["keep_alive"] == "5m"


def test_ollama_model_without_a_thinking_switch(monkeypatch):
    def answer(_, body):
        if "think" in body:
            raise ProviderError("provider", '"m" does not support thinking')
        return "مرحبا"

    texts, sent, _ = ollama(monkeypatch, answer, [{"text": "Hello"}])
    assert texts == ["مرحبا"] and ["think" in body for body in sent] == [True, False]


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

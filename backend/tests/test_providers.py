"""Runs the real vendor SDKs against a local server that imitates each vendor's wire format."""

import asyncio
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from taarib import prompts
from taarib.parts import sentences
from taarib.providers.base import ProviderError
from taarib.providers.claude import ClaudeProvider
from taarib.providers.gemini import GeminiProvider
from taarib.providers import ollama as ollama_module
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
    lines = [{"text": "Open ⟦0⟧", "speaker": "Kael"}, {"text": "Quit"}]
    texts, sent, usage = ollama(monkeypatch, lambda text, _: text.replace("Open", "افتح"), lines)
    assert texts == ["افتح ⟦0⟧", "Quit"]
    assert sorted(b["messages"][-1]["content"] for b in sent) == ["Open {0}", "Quit"]
    assert all(b["think"] is False and b["options"]["num_predict"] < 200 for b in sent)
    assert usage["input_tokens"] == 14 and usage["output_tokens"] == 6


def test_ollama_translates_short_plain_lines_together(monkeypatch):
    lines = [{"text": "Quit"}, {"text": "New game"}, {"text": "Stay close"}]
    answer = '{"1": "خروج", "2": "لعبة جديدة", "3": "ابق قريبا"}'
    texts, sent, _ = ollama(monkeypatch, lambda *_: answer, lines)
    assert texts == ["خروج", "لعبة جديدة", "ابق قريبا"]
    assert [b["messages"][-1]["content"] for b in sent] == ["1| Quit\n2| New game\n3| Stay close"]


def test_each_text_of_a_list_is_held_to_its_own_pattern(monkeypatch):
    lines = [{"text": "Hold ⟦0⟧", "markers": {"⟦0⟧": "[InteractAction]"}}, {"text": 'Say "Vault"'}]

    def answer(text, body):
        assert text == "1| Hold {0}\n2| Say «Vault»"
        assert 'Translate "Vault" as "القبو".' in json.dumps(body["messages"], ensure_ascii=False).replace("\\", "")
        held = body["format"]["properties"]
        assert re.search(held["1"]["pattern"], "اضغط {0}") and not re.search(held["1"]["pattern"], "اضغط")
        assert not re.search(held["2"]["pattern"], "قل 你好") and body["format"]["required"] == ["1", "2"]
        return '{"1": "اضغط {0}", "2": "قل «القبو»"}'

    texts, sent, _ = ollama(monkeypatch, answer, lines, glossary=[{"term": "Vault", "arabic": "القبو"}])
    assert texts == ["اضغط ⟦0⟧", 'قل "القبو"'] and len(sent) == 1


def test_ollama_hears_what_kind_of_label_a_text_is(monkeypatch):
    lines = [{"text": "Sprint", "hint": "a setting in the options menu"}, {"text": "Look up", "hint": "a setting in the options menu"}]
    texts, [body], _ = ollama(monkeypatch, lambda *_: '{"1": "الركض", "2": "النظر لأعلى"}', lines)
    assert texts == ["الركض", "النظر لأعلى"]
    assert body["messages"][-1]["content"] == "1| Sprint\n2| Look up"  # the hint stands before it
    assert "a setting in the options menu" in json.dumps(body["messages"][-3:-1])
    _, sent, _ = ollama(monkeypatch, lambda *_: "الركض", [lines[0], {"text": "Look up"}])
    assert len(sent) == 2  # one note cannot be about both


@pytest.mark.parametrize(
    "answer",
    [
        '{"1": "خروج", "2": "لعبة جديدة"}',  # one is missing
        '{"1": "خروج", "2": "لعبة',
        '["خروج", "لعبة", "ابق"]',
        "خروج\nلعبة جديدة\nابق قريبًا",
        "1| خروج لعبة\n\n2|\n3| ابق",
        {"message": {"content": "1| خروج"}, "done_reason": "length"},
    ],
)
def test_ollama_falls_back_to_single_lines_when_a_list_comes_back_wrong(monkeypatch, answer):
    lines = [{"text": "Quit"}, {"text": "New game"}, {"text": "Stay close"}]
    single = {"Quit": "خروج", "New game": "لعبة جديدة", "Stay close": "ابق قريبًا"}
    texts, sent, _ = ollama(monkeypatch, lambda text, _: single.get(text, answer), lines)
    assert texts == list(single.values()) and len(sent) == 4


def test_ollama_reads_the_same_beginning_in_every_request(monkeypatch):
    """Ollama keeps what it read last, so nothing about one line may stand before the others."""
    lines = [
        {"text": "Open the vault", "speaker": "Kael"},
        {"text": "Hold ⟦0⟧ to run", "fix": "Keep ⟦0⟧."},
        {"text": "A long description of a door. " * 3},
        {"text": "Quit", "context": "Main menu"},
    ]
    _, sent, _ = ollama(monkeypatch, lambda *_: "افتح", lines, glossary=[{"term": "Vault", "arabic": "القبو"}])
    size = 1 + 2 * len(prompts.LOCAL_EXAMPLES)
    starts = {json.dumps(body["messages"][:size]) for body in sent}
    assert len(starts) == 1 and len(sent) >= 4
    assert len({body["options"]["num_ctx"] for body in sent}) == 1


LONG = 'The captain said: "We are not alone", and closed the door/hatch to the PDA room. Check your O2.'
ARABIC = 'قال القبطان: «لسنا وحدنا»، ثم أغلق الباب/الفتحة المؤدية إلى غرفة PDA. افحص O2 لديك.'


def test_ollama_quotes_and_breaks_never_break_the_answer(monkeypatch):
    def answer(text, body):
        assert '"' not in text, "the model would copy it and end the JSON"
        return json.dumps({"arabic": ARABIC}, ensure_ascii=False)

    line = {"text": LONG + "⟦0⟧" + LONG, "markers": {"⟦0⟧": "\n"}}
    texts, sent, _ = ollama(monkeypatch, answer, [line])
    whole = ARABIC.replace("«", '"').replace("»", '"')
    assert texts == [f"{whole}⟦0⟧{whole}"] and len(sent) == 2


@pytest.mark.parametrize(
    "broken",
    [
        '{"arabic": "قال: "لسنا وحدنا" ثم أغلق الباب"}',
        '{"arabic": "قال: \\"لسنا وحدنا\\" ثم\nأغلق الباب"}',
        '{"arabic" : "قال: "لسنا وحدنا" ثم أغلق الباب',
        '{\n  "arabic": "قال: "لسنا وحدنا" ثم أغلق الباب"\n}',
    ],
)
def test_damaged_json_is_repaired(broken):
    """This was: Expecting ',' delimiter"""
    assert " ".join(ollama_module._from_json(broken).split()) == 'قال: "لسنا وحدنا" ثم أغلق الباب'
    assert ollama_module._from_json("nothing of use") == ""


def test_ollama_takes_a_free_answer_when_the_pattern_traps_it(monkeypatch):
    def answer(_, body):
        return json.dumps({"arabic": "نص نص نص نص نص نص نص نص"}) if "format" in body else "قال القبطان شيئا"

    texts, sent, _ = ollama(monkeypatch, answer, [{"text": LONG}])
    assert texts == ["قال القبطان شيئا"] and ["format" in b for b in sent] == [True, False]
    # The last attempt starts without it, and only comes back to it when that did not work out either.
    _, sent, _ = ollama(monkeypatch, lambda *_: ARABIC, [{"text": LONG, "fix": "x", "last": True}])
    assert sent and not any("format" in b for b in sent)

    def lost(_, body):
        return json.dumps({"arabic": ARABIC}) if "format" in body else ARABIC + " 船长"

    texts, sent, _ = ollama(monkeypatch, lost, [{"text": LONG, "fix": "x", "last": True}])
    assert "船长" not in texts[0] and texts[0].startswith("قال القبطان") and ["format" in b for b in sent] == [False, True]


def test_pattern_allows_names_and_signs_but_no_diacritics():
    pattern = ollama_module._held_to("Your PDA/GPU & O2 [RAM] = 50€ ⟦0⟧")["properties"]["arabic"]["pattern"]
    for good in ("جهاز PDA/GPU و O2 [RAM] = 50€ {0}", "«جهاز» {0}"):
        assert re.search(pattern, good), good
    for bad in ("جِهَازٌ {0}", "جهاز", "جهاز сis {0}", 'جهاز "PDA" {0}', "جهاز door {0}"):
        assert not re.search(pattern, bad), bad


def test_long_texts_are_retried_in_parts(monkeypatch):
    text = "The storm is close. Stay inside the base. " * 6
    _, sent, _ = ollama(monkeypatch, lambda *_: '{"arabic": "العاصفة قريبة جدا منا الآن فابق في داخل القاعدة ولا تخرج منها أبدا حتى تهدأ"}', [{"text": text, "fix": "x"}])
    assert len(sent) == 2 and all(b["messages"][-1]["content"].endswith(".") for b in sent)
    assert sentences("Mr. bones. " * 3) == ["Mr. bones. " * 3]


def test_ollama_stopping_a_runaway_answer_is_no_reason_to_give_up(monkeypatch):
    def answer(_, body):
        raise ProviderError("provider", '{"error":"prediction aborted, token repeat limit reached"}')

    with pytest.raises(ProviderError) as caught:
        ollama(monkeypatch, answer, [{"text": "Quit"}])
    assert caught.value.code == "truncated"


def test_space_after_a_tag_is_kept(monkeypatch):
    texts, _, _ = ollama(monkeypatch, lambda *_: "{0}آنا{1}انضمت", [{"text": "⟦0⟧Ann⟦1⟧ joined"}])
    assert texts == ["⟦0⟧آنا⟦1⟧ انضمت"]


def test_very_long_texts_get_more_room():
    assert ollama_module._window([{"content": "x" * 2000}], "y" * 300) == ollama_module._CONTEXT_TOKENS
    assert ollama_module._window([{"content": "x" * 2000}], "y" * 9000) > ollama_module._CONTEXT_TOKENS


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
    assert "Keep {0}, {1}, {2}." in _notes(body)


def _notes(body):
    """What is said about this line only. It stands right before the line."""
    size = 1 + 2 * len(prompts.LOCAL_EXAMPLES)
    return "\n".join(m["content"] for m in body["messages"][size:-1])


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
    brief = _notes(body)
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

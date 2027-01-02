import json
import re

import pytest
from fastapi.testclient import TestClient

from taarib.api import create_app
from taarib.providers.base import Completion, Provider, ProviderError
from taarib.store import Store


def reply(line):
    """Arabic with the line's markers, and about as long as the line if that is long."""
    words = [f"كلمة{n}" for n in range(len(line["text"]) // 10)] if len(line["text"]) > 60 else []
    return " ".join(["ترجمة", *words]) + " " + " ".join(re.findall(r"⟦\d+⟧", line["text"]))


class FakeProvider(Provider):
    name = "claude"

    def __init__(self):
        self.requests = []
        self.reply = reply
        self.error = None

    async def complete(self, system, user, schema, model, effort, live=False):
        payload = json.loads(user)
        self.requests.append({"system": system, "model": model, "live": live, **payload})
        if self.error:
            raise self.error
        data = {"translations": [{"id": n["id"], "text": self.reply(n)} for n in payload["lines"]]}
        return Completion(data, model, {"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.01})

    async def models(self):
        return ["m1"]


class MemorySecrets(dict):
    def set(self, name, key):
        self[name] = key

    def delete(self, name):
        self.pop(name, None)


@pytest.fixture
def fake():
    return FakeProvider()


@pytest.fixture
def api(fake, tmp_path):
    store = Store(tmp_path / "t.db")
    app = create_app(store, MemorySecrets(), "secret", lambda *_: fake)
    with TestClient(app, headers={"Authorization": "Bearer secret"}) as client:
        yield client
    store.close()


def run(api, *texts, **extra):
    lines = [t if isinstance(t, dict) else {"text": t} for t in texts]
    reply = api.post("/api/translate", json={"lines": lines, **extra})
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_token_is_required(api):
    assert api.get("/api/settings", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_tags_are_hidden_from_the_model_and_restored(api, fake):
    [line] = run(api, "Hello {0}")
    assert line["text"] == "ترجمة {0}" and line["status"] == "translated"
    assert fake.requests[0]["lines"][0] == {
        "id": 0,
        "text": "Hello ⟦0⟧",
        "markers": {"⟦0⟧": "{0}"},
    }


def test_repeats_cost_one_call_then_none(api, fake):
    first = run(api, "Carry on", "Carry on", "{0}/{1}")
    assert [r["status"] for r in first] == ["translated", "translated", "skipped"]
    assert len(fake.requests) == 1 and len(fake.requests[0]["lines"]) == 1
    assert run(api, "Carry on")[0]["status"] == "cached"
    assert len(fake.requests) == 1
    assert api.get("/api/stats").json()["hits"] == 1


def test_speaker_and_style_have_their_own_entries(api, fake):
    run(api, {"text": "I am ready", "speaker": "Aria"})
    run(api, {"text": "I am ready", "speaker": "Kael"})
    run(api, {"text": "I am ready", "speaker": "Kael"}, style="modern")
    assert len(fake.requests) == 3


def test_broken_tags_are_retried_twice_then_reported(api, fake):
    fake.reply = lambda line: "مرحبا ⟦0⟧" if "fix" in line else "مرحبا"
    assert run(api, "Hello {0}")[0]["text"] == "مرحبا {0}"
    fake.reply = lambda line: "مرحبا"
    [line] = run(api, "Bye {0}")
    assert line["status"] == "error" and line["error"]["code"] == "tags"
    assert line["text"] == "Bye {0}" and line["error"]["message"] == "missing {0}"
    assert len(fake.requests) == 5  # two for Hello, then one attempt and two retries
    assert api.get("/api/memory").json()["total"] == 1  # the failure was not cached


def test_only_broken_lines_are_retried(api, fake):
    fake.reply = lambda line: "نص" if "fix" not in line else "نص ⟦0⟧"
    assert [r["status"] for r in run(api, "Fine", "Broken {0}")] == ["translated"] * 2
    assert len(fake.requests[1]["lines"]) == 1


def test_each_broken_line_is_retried_alone_with_the_exact_markers(api, fake):
    fake.reply = lambda line: line["text"].replace("Take", "خذ") if "fix" in line else "خذ"
    result = run(api, "Take <b>{0}</b>", "Take {1}", "Take")
    assert [r["text"] for r in result] == ["خذ <b>{0}</b>", "خذ {1}", "خذ"]
    first, *retries = fake.requests
    assert len(first["lines"]) == 3 and [len(r["lines"]) for r in retries] == [1, 1]
    hint = next(r["lines"][0]["fix"] for r in retries if "⟦2⟧" in r["lines"][0]["text"])
    assert "missing ⟦0⟧, ⟦1⟧, ⟦2⟧" in hint and "verbatim: ⟦0⟧, ⟦1⟧, ⟦2⟧" in hint


@pytest.mark.parametrize("code", ["bad_output", "truncated"])
def test_an_unreadable_batch_is_retried_line_by_line(api, fake, code):
    answer = fake.complete

    async def complete(system, user, *rest):
        if len(json.loads(user)["lines"]) > 1:
            raise ProviderError(code)
        return await answer(system, user, *rest)

    fake.complete = complete
    assert [r["status"] for r in run(api, "One", "Two {0}", "Three")] == ["translated"] * 3


def test_other_errors_are_not_retried(api, fake):
    fake.error = ProviderError("auth", "bad key")
    [line] = run(api, "Hello")
    assert line["error"]["code"] == "auth" and len(fake.requests) == 1


def test_letters_of_another_language_are_rejected(api, fake):
    fake.reply = lambda line: "أختي" if "fix" in line else "sistي"
    assert run(api, "My sister")[0]["text"] == "أختي"
    assert "sist" not in fake.requests[1]["lines"][0]["fix"]  # it would only repeat them
    fake.reply = lambda line: "انظر 계단"
    [line] = run(api, "See the stairs")
    assert line["error"] == {"code": "foreign", "message": "계단"}
    fake.reply = lambda line: "استعد 50 HP"
    assert run(api, "Restore 50 HP")[0]["status"] == "translated"  # the original has it too


def test_glossary_reaches_the_model_only_when_used(api, fake):
    game = api.post("/api/games", json={"name": "Saga", "notes": "Desert epic"}).json()["id"]
    path = f"/api/games/{game}/glossary"
    api.post(path, json={"source": "Aria", "target": "آريا", "kind": "character", "gender": "female"})
    assert api.post(path, json={"source": "aria", "target": "x"}).status_code == 409
    [line] = run(api, "aria waits", game_id=game)
    assert line["missed_terms"] == ["Aria"]
    assert fake.requests[0]["glossary"][0]["gender"] == "female"
    assert "Desert epic" in fake.requests[0]["system"]
    run(api, "Malaria spreads", game_id=game)
    assert "glossary" not in fake.requests[1]


def test_new_term_only_invalidates_lines_that_use_it(api, fake):
    run(api, "Open the Vault", "Save game")
    api.post("/api/games/1/glossary", json={"source": "Vault", "target": "القبو"})
    assert [r["status"] for r in run(api, "Open the Vault", "Save game")] == ["translated", "cached"]


def test_manual_edit_wins_over_model_and_glossary_changes(api):
    row = run(api, "Vault {0}")[0]["id"]
    assert api.patch(f"/api/memory/{row}", json={"target": "القبو"}).status_code == 422
    assert api.patch(f"/api/memory/{row}", json={"target": "القبو {0}"}).status_code == 200
    api.patch("/api/settings", json={"models": {"claude": "other"}})
    api.post("/api/games/1/glossary", json={"source": "Vault", "target": "الخزنة"})
    assert run(api, "Vault {0}")[0]["text"] == "القبو {0}"
    assert run(api, "Vault {0}", force=True)[0]["status"] == "translated"
    assert run(api, "Vault {0}")[0]["text"] == "ترجمة {0}"


def test_large_requests_are_split_and_keep_order(api, fake):
    fake.reply = lambda line: "س " + line["text"]
    texts = [f"Line number {n}" for n in range(95)]
    assert [r["text"] for r in run(api, *texts)] == [f"س {t}" for t in texts]
    assert len(fake.requests) == 4


def test_provider_failure_keeps_the_original(api, fake):
    fake.error = ProviderError("rate_limit", "slow down")
    [line] = run(api, "Hello")
    assert line["text"] == "Hello" and line["error"]["code"] == "rate_limit"


def test_keys_are_never_returned(api):
    body = api.put("/api/keys/openai", json={"key": "sk-very-secret"})
    assert body.json()["has_key"] == {"claude": False, "openai": True, "gemini": False}
    assert "sk-very-secret" not in body.text + api.get("/api/settings").text


def test_model_must_be_chosen(api):
    api.patch("/api/settings", json={"provider": "openai"})
    reply = api.post("/api/translate", json={"lines": [{"text": "Hi"}]})
    assert reply.status_code == 502 and reply.json()["detail"]["code"] == "no_model"


def test_games(api):
    assert api.delete("/api/games/1").status_code == 409
    assert api.post("/api/games", json={"name": "X", "tag_patterns": ["("]}).status_code == 422
    game = api.post("/api/games", json={"name": "X"}).json()["id"]
    run(api, "Hello", game_id=game)
    api.delete(f"/api/games/{game}")
    assert api.get("/api/memory").json()["total"] == 0


def test_translations_of_a_deleted_game_can_be_kept(api, fake):
    game = api.post("/api/games", json={"name": "X"}).json()["id"]
    first, mine, _ = run(api, "Hello there", "Mine", "Both", game_id=game)
    api.patch(f"/api/memory/{mine['id']}", json={"target": "لي"})
    run(api, "Both")
    api.delete(f"/api/games/{game}?keep_translations=true")
    page = api.get("/api/memory?game_id=1").json()
    assert sorted(r["source"] for r in page["rows"]) == ["Both", "Hello there", "Mine"]
    asked = len(fake.requests)
    again = run(api, "Hello there", "Mine", "Both")
    assert [r["status"] for r in again] == ["cached"] * 3 and len(fake.requests) == asked
    assert again[0]["text"] == first["text"] and again[1]["text"] == "لي"


def test_a_saved_text_that_lost_a_tag_is_asked_for_again(api, fake, monkeypatch):
    with monkeypatch.context() as before:
        before.setattr("taarib.translator.compile_patterns", lambda _: re.compile(r"\{\d\}"))  # as it was once
        fake.reply = lambda _: "اضغط [زر]"
        run(api, "Press [InteractAction]")
    fake.reply = lambda _: "اضغط ⟦0⟧"
    [line] = run(api, "Press [InteractAction]")
    assert line["text"] == "اضغط [InteractAction]" and len(fake.requests) == 2


# Long texts and small models


@pytest.fixture
def small(fake):
    fake.short_brief, fake.together = True, 12
    return fake


ARTICLE = (
    "*Symphon amphora*. A sponge that makes air.\n\n1. Structure\nIt pumps air, not water. Use {0} to look.\n \n"
    "2. Glow\nIts light is blue.\n\nAssessment: do not\ntouch it."
)


def test_only_the_bad_paragraph_is_asked_for_again(api, small):
    def answer(line):
        good = "ترجمة" + "".join(f" ⟦{n}⟧" for n in range(line["text"].count("⟦")))
        return "光" if line["text"].startswith("Its light") and not small.fixed else good

    small.fixed, small.reply = False, answer
    [line] = run(api, ARTICLE)
    assert line["error"]["code"] == "foreign"
    texts = [n["text"] for r in small.requests for n in r["lines"]]
    assert texts.count("Its light is blue.") == 3 and texts.count("Structure") == 1
    assert "Assessment: do not⟦0⟧touch it." in texts  # one sentence over two lines
    small.fixed, small.requests = True, []
    [line] = run(api, ARTICLE)
    assert line["status"] == "translated" and [n["text"] for r in small.requests for n in r["lines"]] == ["Its light is blue."]
    assert line["text"] == (
        "ترجمة\n\n1. ترجمة\nترجمة {0}\n \n2. ترجمة\nترجمة\n\nترجمة \n"
    )
    assert run(api, ARTICLE)[0]["status"] == "cached"


def test_a_part_that_keeps_failing_is_asked_for_sentence_by_sentence(api, small):
    small.reply = lambda line: "海" if line["text"].count(". ") else "نص."
    [line] = run(api, "*Symphon amphora*. A sponge that makes air. It is blue.")
    assert line["text"] == "نص. نص. نص." and line["status"] == "translated"
    small.reply = lambda line: "海" if "sponge" in line["text"] else "نص"
    assert run(api, "*Symphon minor*. A sponge. It is blue.")[0]["error"]["code"] == "foreign"


def test_a_paragraph_that_texts_share_is_asked_for_once(api, small):
    small.reply = lambda _: "نص"
    run(api, "One thing.\nAwait further updates.", "Another thing.\nAwait further updates.")
    texts = [n["text"] for r in small.requests for n in r["lines"]]
    assert sorted(texts) == ["Another thing.", "Await further updates.", "One thing."]


def test_clear_keeps_manual_edits(api):
    row = run(api, "One", "Two")[0]["id"]
    api.patch(f"/api/memory/{row}", json={"target": "واحد"})
    assert api.delete("/api/memory").json() == {"deleted": 1}
    assert api.delete("/api/memory?keep_edited=false").json() == {"deleted": 1}


def test_search_treats_wildcards_literally(api):
    run(api, "Get 5% off now", "Hello")
    assert api.get("/api/memory", params={"q": "%"}).json()["total"] == 1

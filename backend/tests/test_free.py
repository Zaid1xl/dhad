"""The free engine. Runs the real deep-translator against a local server, never the internet."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest
from deep_translator import google, mymemory
from fastapi.testclient import TestClient
from test_translate import MemorySecrets, run

from taarib import prompts
from taarib.api import create_app
from taarib.providers import free
from taarib.providers.base import ProviderError
from taarib.store import Store


class Web:
    """Pretends to be both services. Set `google` or `memory` to change how one answers."""

    def __init__(self):
        self.asked: list[tuple[str, str]] = []
        self.queries: list[dict] = []
        self.google = lambda q: (200, f"ع {q}")
        self.memory = lambda q: (200, {"responseData": {"translatedText": f"ذ {q}"}, "matches": []})

    def count(self, service):
        return sum(name == service for name, _ in self.asked)


@pytest.fixture
def web(monkeypatch):
    state = Web()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            service = url.path.strip("/")
            state.asked.append((service, query["q"]))
            state.queries.append(query)
            status, body = getattr(state, service)(query["q"])
            if service == "google":
                data = f'<div class="result-container">{body}</div>'.encode()
            else:
                data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setitem(google.BASE_URLS, "GOOGLE_TRANSLATE", f"{base}/google")
    monkeypatch.setitem(mymemory.BASE_URLS, "MYMEMORY", f"{base}/memory")
    yield state
    server.shutdown()


@pytest.fixture
def secrets():
    return MemorySecrets()


@pytest.fixture
def api(web, secrets, tmp_path):
    store = Store(tmp_path / "t.db")
    with TestClient(create_app(store, secrets, "s"), headers={"Authorization": "Bearer s"}) as client:
        yield client
    store.close()


def ask(provider, *texts, glossary=()):
    lines = [{"id": n, "text": t} for n, t in enumerate(texts)]
    user = json.dumps({"lines": lines, "glossary": list(glossary)})
    reply = asyncio.run(provider.complete("", user, prompts.SCHEMA, "free", "low"))
    return [t["text"] for t in reply.data["translations"]]


def test_works_out_of_the_box_and_is_cached(api, web):
    assert api.get("/api/settings").json()["provider"] == "free"
    [line] = run(api, "Take <b>{0}</b> gold")
    assert line["status"] == "translated" and line["text"] == "ع Take <b>{0}</b> gold"
    assert "{0}" not in web.asked[0][1] and "<b>" not in web.asked[0][1]
    assert run(api, "Take <b>{0}</b> gold")[0]["status"] == "cached"
    assert len(web.asked) == 1
    stats = api.get("/api/stats").json()
    assert stats["cost_usd"] == 0 and stats["unpriced"] == 0


def test_a_lost_tag_is_repaired_by_translating_around_it(api, web):
    web.google = lambda q: (200, "ضاع" if "⟦" in q else f"[{q}]")
    [line] = run(api, "Press {0} to jump")
    assert line["status"] == "translated" and line["text"] == "[Press] {0} [to jump]"


def test_glossary_terms_are_kept(api, web):
    web.google = lambda q: (200, q.replace("follows", "تتبع"))
    for source, target in (("Aria", "آريا"), ("Ashen King", "ملك الرماد")):
        api.post("/api/games/1/glossary", json={"source": source, "target": target})
    assert run(api, "Aria follows the ashen king {0}")[0]["text"] == "آريا تتبع the ملك الرماد {0}"
    before = len(web.asked)
    assert run(api, "Aria")[0]["text"] == "آريا"
    assert len(web.asked) == before  # nothing left to translate


def test_mymemory_takes_over_and_google_is_left_alone(web):
    web.google = lambda q: (429, "")
    provider = free.FreeProvider()
    assert ask(provider, "One") == ["ذ One"]
    assert ask(provider, "Two", "Three") == ["ذ Two", "ذ Three"]
    assert web.count("google") == 1


def test_both_limits_reached(api, web):
    web.google = lambda q: (429, "")
    # MyMemory reports its limit as if it were a translation.
    warning = "MYMEMORY WARNING: YOU USED ALL AVAILABLE FREE TRANSLATIONS FOR TODAY."
    web.memory = lambda q: (200, {"responseData": {"translatedText": warning}, "matches": []})
    [line] = run(api, "Hello there")
    assert line["error"]["code"] == "free_limit" and line["text"] == "Hello there"
    assert api.get("/api/memory").json()["total"] == 0
    asked = len(web.asked)
    assert run(api, "Another line")[0]["error"]["code"] == "free_limit"
    assert len(web.asked) == asked  # both rest, so nothing is sent


def test_a_service_opens_again_after_its_rest(web):
    web.google = lambda q: (429, "")
    chain = [free.Service("g", free._google, 4500, gap=0, rest=0.2)]
    provider = free.FreeProvider(chain=chain)
    with pytest.raises(ProviderError) as caught:
        ask(provider, "One")
    assert caught.value.code == "free_limit"
    web.google = lambda q: (200, "واحد")
    asyncio.run(asyncio.sleep(0.25))
    assert ask(provider, "One") == ["واحد"]


def test_lines_that_worked_survive_a_limit(api, web):
    web.google = lambda q: (429, "")
    seen = []

    def memory(q):
        seen.append(q)
        text = "MYMEMORY WARNING: LIMIT" if q == "Bad" else f"ذ {q}"
        return 200, {"responseData": {"translatedText": text}, "matches": []}

    web.memory = memory
    good, bad = run(api, "Good", "Bad")
    assert good["status"] == "translated" and bad["error"]["code"] == "free_limit"


def test_mymemory_prefers_machine_translation_to_a_similar_sentence(web):
    web.google = lambda q: (429, "")

    def memory(match):
        return lambda q: (200, {
            "responseData": {"translatedText": "بشري"},
            "matches": [
                {"translation": "بشري", "match": match, "created-by": "someone"},
                {"translation": "آلي", "match": 0.85, "created-by": "MT!"},
            ],
        })  # fmt: skip

    web.memory = memory(0.86)
    provider = free.FreeProvider()
    assert ask(provider, "One") == ["آلي"]
    web.memory = memory(1)
    assert ask(provider, "Two") == ["بشري"]


def test_email_is_sent_to_mymemory_only_when_given(web):
    web.google = lambda q: (429, "")
    ask(free.FreeProvider(), "One")
    ask(free.FreeProvider("me@example.com"), "Two")
    assert [q["q"] for q in web.queries if q.get("de") == "me@example.com"] == ["Two"]


def test_long_text_is_split_within_the_limit():
    text = "A short sentence here. " * 40 + "word " * 200
    pieces = free._split(text.strip(), 480)
    assert all(len(p.encode()) <= 480 for p in pieces)
    assert " ".join(pieces) == text.strip()


def test_offline(web, monkeypatch):
    monkeypatch.setitem(google.BASE_URLS, "GOOGLE_TRANSLATE", "http://127.0.0.1:9/")
    monkeypatch.setitem(mymemory.BASE_URLS, "MYMEMORY", "http://127.0.0.1:9/")
    with pytest.raises(ProviderError) as caught:
        ask(free.FreeProvider(), "One")
    assert caught.value.code == "connection"


def test_history_does_not_split_the_free_cache(web, tmp_path):
    from taarib.translator import Line, translate

    store, provider = Store(tmp_path / "h.db"), free.FreeProvider()

    def go(history):
        call = translate(store, provider, "free", "low", store.game(1), "novel", [Line("Hi you")], history=history)
        return asyncio.run(call)[0]["status"]

    assert go([]) == "translated"
    assert go([{"text": "Before", "arabic": "قبل"}]) == "cached"
    store.close()


# Which engine is used


def test_a_key_makes_its_engine_the_default_and_deleting_it_goes_back(api):
    assert api.put("/api/keys/claude", json={"key": "k"}).json()["provider"] == "claude"
    assert api.patch("/api/settings", json={"provider": "free"}).json()["provider"] == "free"
    assert api.patch("/api/settings", json={"provider": "claude"}).json()["provider"] == "claude"
    assert api.delete("/api/keys/claude").json()["provider"] == "free"


def test_a_key_without_a_chosen_model_is_not_ready(api):
    assert api.put("/api/keys/openai", json={"key": "k"}).json()["provider"] == "free"


@pytest.mark.parametrize("key, expected", [(None, "free"), ("k", "claude")])
def test_engine_saved_by_an_earlier_version(tmp_path, key, expected):
    store = Store(tmp_path / "t.db")
    store.save_settings({"provider": "claude"})
    secrets = MemorySecrets({"claude": key} if key else {})
    with TestClient(create_app(store, secrets, "s"), headers={"Authorization": "Bearer s"}) as client:
        assert client.get("/api/settings").json()["provider"] == expected
    store.close()

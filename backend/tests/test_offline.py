"""The offline engine. The download comes from a local server; the model itself is a stand-in."""

import hashlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_translate import MemorySecrets, run

from taarib import offline_model
from taarib.api import create_app
from taarib.providers.offline import OfflineProvider
from taarib.store import Store

FILES = {"source.spm": b"s" * 1000, "model.safetensors": b"m" * 3_000_000}


@pytest.fixture
def host(monkeypatch):
    """Serves FILES. `ranges` records where each request started; clear `gate` to hold the reply."""
    state = SimpleNamespace(ranges=[], gate=threading.Event(), files=dict(FILES))
    state.gate.set()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.strip("/")
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            state.ranges.append((name, start))
            data = state.files[name][start:]
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data[: len(data) // 2])
                state.gate.wait(10)
                self.wfile.write(data[len(data) // 2 :])
            except ConnectionError:
                pass  # the download was cancelled

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def convert(source, target):
        target.mkdir()
        (target / "model.bin").write_bytes(b"ready")

    sums = {n: (len(d), hashlib.sha256(d).hexdigest()) for n, d in FILES.items()}
    monkeypatch.setattr(offline_model, "URL", f"http://127.0.0.1:{server.server_port}/")
    monkeypatch.setattr(offline_model, "FILES", sums)
    monkeypatch.setattr(offline_model, "convert", convert)
    yield state
    state.gate.set()
    server.shutdown()


@pytest.fixture
def api(tmp_path):
    store = Store(tmp_path / "t.db")
    with TestClient(create_app(store, MemorySecrets(), "s"), headers={"Authorization": "Bearer s"}) as client:
        yield client
    store.close()


def wait_for(api, status):
    for _ in range(100):
        settings = api.get("/api/settings").json()
        if settings["offline"]["status"] == status:
            return settings
        time.sleep(0.05)
    raise AssertionError(settings["offline"])


def test_download_installs_and_switches(api, host, tmp_path):
    assert api.get("/api/settings").json()["offline"]["status"] == "absent"
    assert api.post("/api/offline").json()["offline"]["status"] == "downloading"
    settings = wait_for(api, "ready")
    assert settings["provider"] == "offline" and settings["offline"]["error"] is None
    assert [p.name for p in tmp_path.glob("offline*")] == ["offline-en-ar"]  # no leftovers
    settings = api.delete("/api/offline").json()
    assert settings["provider"] == "free" and settings["offline"]["status"] == "absent"
    assert not list(tmp_path.glob("offline*"))


def test_cancel_removes_what_was_downloaded(api, host, tmp_path):
    host.gate.clear()
    api.post("/api/offline")
    api.delete("/api/offline")
    host.gate.set()
    settings = wait_for(api, "absent")
    assert settings["provider"] == "free" and settings["offline"]["error"] is None
    assert not list(tmp_path.glob("offline*"))


def test_interrupted_download_continues(api, host, tmp_path):
    partial = tmp_path / "offline-en-ar.download"
    partial.mkdir()
    (partial / "model.safetensors").write_bytes(FILES["model.safetensors"][:1_000_000])
    api.post("/api/offline")
    wait_for(api, "ready")
    assert ("model.safetensors", 1_000_000) in host.ranges


def test_damaged_download_is_refused_and_can_be_retried(api, host):
    host.files["model.safetensors"] = b"x" * 3_000_000
    api.post("/api/offline")
    settings = wait_for(api, "absent")
    assert settings["offline"]["error"]["code"] == "download" and settings["provider"] == "free"
    host.files["model.safetensors"] = FILES["model.safetensors"]
    api.post("/api/offline")
    wait_for(api, "ready")


def test_no_connection(api, host, monkeypatch):
    monkeypatch.setattr(offline_model, "URL", "http://127.0.0.1:9/")
    api.post("/api/offline")
    assert wait_for(api, "absent")["offline"]["error"]["code"] == "connection"


def test_full_disk(api, host, monkeypatch):
    monkeypatch.setattr(offline_model.shutil, "disk_usage", lambda _: SimpleNamespace(free=10))
    api.post("/api/offline")
    assert wait_for(api, "absent")["offline"]["error"]["code"] == "disk_full"


def test_another_engine_can_be_chosen_while_installed(api, host):
    api.post("/api/offline")
    wait_for(api, "ready")
    assert api.patch("/api/settings", json={"provider": "free"}).json()["provider"] == "free"
    assert api.patch("/api/settings", json={"provider": "offline"}).json()["provider"] == "offline"


def test_choosing_it_before_it_is_installed_keeps_the_free_engine(api):
    assert api.patch("/api/settings", json={"provider": "offline"}).json()["provider"] == "free"


def test_damaged_model_is_reported(api, host):
    api.post("/api/offline")
    wait_for(api, "ready")  # its model.bin is not a real model
    assert run(api, "Hello there")[0]["error"]["code"] == "offline_model"


# Preparing text for the model


class Model:
    """Answers with `reply(sentence)`, by default in capitals, and records what it was asked."""

    def __init__(self, reply=str.upper):
        self.asked, self.reply = [], reply

    def encode(self, text, out_type):
        self.asked.append(text)
        return [text]

    def translate_batch(self, batch, **_):
        return [SimpleNamespace(hypotheses=[[self.reply(tokens[1])]]) for tokens in batch]

    def decode(self, tokens):
        return tokens[0]


@pytest.fixture
def engine(tmp_path):
    def make(reply=str.upper):
        provider, model = OfflineProvider(tmp_path), Model(reply)
        provider._loaded = (model, model, model)
        return provider, model

    return make


@pytest.mark.parametrize(
    "text, asked",
    [
        ("Aria: Wake up. Are you hurt?", ["Aria", "Wake up.", "Are you hurt?"]),
        ("- We go.\n- Not yet.", ["We go.", "Not yet."]),
        ("♪ music ♪", ["music"]),
        ("Health +10", ["Health"]),
        ("Mr. Smith is dead", ["Mr. Smith is dead"]),
        ("It’s 3:30 now", ["It's 3:30 now"]),
        ("Open the ⟦1⟧Vault⟦2⟧ with ⟦0⟧", ["Vault", "Open the Q71 with Q70"]),
    ],
)
def test_text_is_split_and_put_back_together(engine, text, asked):
    provider, model = engine()
    assert provider._translate(text) == text.upper().replace("’", "'").replace("?", "؟")
    assert model.asked == asked


def test_end_marks_and_brackets_follow_the_source(engine):
    replies = {"No way...": "...مستحيل", "Kael, run!": "(كيل)، اهرب", "Why?": "لماذا", "Go": "اذهب."}
    provider, _ = engine(replies.get)
    assert [provider._translate(t) for t in replies] == ["مستحيل...", "كيل، اهرب!", "لماذا؟", "اذهب"]


def test_tagged_text_keeps_its_tags(engine):
    replies = {"Iron Gate": "البوابة الحديدية", "The Q70 is shut": "Q70 مغلقة"}
    provider, _ = engine(replies.get)
    assert provider._translate("The ⟦0⟧Iron Gate⟦1⟧ is shut") == "⟦0⟧البوابة الحديدية⟦1⟧ مغلقة"


def test_a_word_left_in_english_is_tried_in_lowercase(engine):
    replies = {"Open the Vault": "افتح Vault", "Open the vault": "افتح القبو"}
    provider, _ = engine(replies.get)
    assert provider._translate("Open the Vault") == "افتح القبو"


def test_the_games_own_q7_is_left_alone(engine):
    provider, _ = engine()
    assert provider._translate("Room Q71") == "ROOM Q71"
    assert provider._translate("Room Q712 of ⟦1⟧") == "ROOM Q712 OF ⟦1⟧"


def test_lost_tags_and_glossary_survive(api, host, monkeypatch):
    model = Model(lambda s: "ضاع" if "Q7" in s else f"[{s.upper()}]")
    monkeypatch.setattr(OfflineProvider, "_load", lambda self: (model, model, model))
    api.post("/api/offline")
    wait_for(api, "ready")
    api.post("/api/games/1/glossary", json={"source": "Aria", "target": "آريا"})
    [line] = run(api, "Give {0} to Aria")
    assert line["status"] == "translated" and line["text"] == "[GIVE] {0} [TO] آريا"
    assert run(api, "Give {0} to Aria")[0]["status"] == "cached"


def test_positions_match_marian():
    table = offline_model._positions()
    assert table.shape == (1024, 1024)
    assert np.allclose(table[0, :512], 0) and np.allclose(table[0, 512:], 1)
    assert np.isclose(table[3, 1], np.sin(3 / 10000 ** (2 / 1024)))

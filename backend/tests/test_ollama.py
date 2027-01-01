"""Setting up Ollama. A stand-in server speaks its protocol; no program is ever started."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_translate import MemorySecrets

from taarib import ollama_setup
from taarib.api import create_app
from taarib.ollama_setup import CATALOG, Progress, find_program, full_name, is_local, list_models
from taarib.store import Store

GONE = "http://127.0.0.1:9"


@pytest.fixture
def ollama():
    """`events` is what a download reports. Clear `gate` to hold it before its last event."""
    state = SimpleNamespace(tags=[], events=[], asked=[], gate=threading.Event())
    state.gate.set()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            data = json.dumps({"models": state.tags}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            state.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            try:
                for event in state.events[:-1]:
                    self.wfile.write(json.dumps(event).encode() + b"\n")
                self.wfile.flush()
                state.gate.wait(10)
                self.wfile.write(json.dumps(state.events[-1]).encode() + b"\n")
            except ConnectionError:
                pass  # the download was cancelled

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    state.gate.set()
    server.shutdown()


@pytest.fixture
def api(tmp_path):
    store = Store(tmp_path / "t.db")
    with TestClient(create_app(store, MemorySecrets(), "s"), headers={"Authorization": "Bearer s"}) as client:
        yield client
    store.close()


@pytest.fixture
def programs(monkeypatch):
    """Records what would have been started."""
    started = []

    class Fake:
        pid, code = 1, None

        def __init__(self, command, **options):
            started.append((command, options))

        def poll(self):
            return self.code

    monkeypatch.setattr(ollama_setup.subprocess, "Popen", Fake)
    monkeypatch.setattr(ollama_setup.subprocess, "run", lambda *a, **k: started.append((a[0], k)))
    monkeypatch.setattr(ollama_setup.asyncio, "sleep", instantly)
    return SimpleNamespace(started=started, Fake=Fake)


async def instantly(_):
    pass


def use(api, url):
    api.patch("/api/settings", json={"ollama_url": url})


def after_pull(api):
    for _ in range(100):
        settings = api.get("/api/settings").json()
        if not (settings["ollama_pull"] or {}).get("active"):
            return settings
        time.sleep(0.05)
    raise AssertionError(settings["ollama_pull"])


# Finding it


def test_found_on_the_path(monkeypatch):
    monkeypatch.setattr(ollama_setup.shutil, "which", lambda _: "C:/x/ollama.exe")
    assert find_program() == Path("C:/x/ollama.exe")


def test_found_in_its_folder_although_the_path_is_old(monkeypatch, tmp_path):
    monkeypatch.setattr(ollama_setup.shutil, "which", lambda _: None)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "none"))
    assert find_program() is None
    program = tmp_path / "Programs/Ollama/ollama.exe"
    program.parent.mkdir(parents=True)
    program.touch()
    assert find_program() == program


def test_states(api, ollama, monkeypatch):
    monkeypatch.setattr(ollama_setup, "find_program", lambda: None)
    use(api, GONE)
    state = api.get("/api/ollama").json()
    assert (state["local"], state["installed"], state["running"]) == (True, False, False)
    monkeypatch.setattr(ollama_setup, "find_program", lambda: Path("ollama.exe"))
    state = api.get("/api/ollama").json()
    assert (state["installed"], state["running"]) == (True, False)
    # A copy somewhere else counts too, as long as it answers.
    monkeypatch.setattr(ollama_setup, "find_program", lambda: None)
    use(api, ollama.url)
    state = api.get("/api/ollama").json()
    assert (state["installed"], state["running"]) == (True, True)


def test_which_addresses_are_this_pc():
    assert is_local("http://localhost:11434") and is_local("http://127.0.0.1:1") and is_local("http://[::1]:1")
    assert not is_local("http://192.168.1.5:11434")


# The list


def test_ranking_and_status():
    models = list_models([{"name": "zephyr:7b", "size": 4_100_000_000}, {"name": "gemma3:4b", "size": 1}])
    assert [m["name"] for m in models] == [name for name, *_ in CATALOG] + ["zephyr:7b"]
    assert [m["name"] for m in models if m["best"]] == ["qwen2.5:7b"]
    tiers = {m["name"]: m["tier"] for m in models}
    assert tiers["qwen2.5:3b"] == tiers["gemma2:2b"] == "light" and tiers["qwen2.5:14b"] == "quality"
    assert [m["name"] for m in models if m["installed"]] == ["gemma3:4b", "zephyr:7b"]
    assert models[-1] == {"name": "zephyr:7b", "gigabytes": 4.1, "installed": True, "tier": "own", "best": False}
    assert next(m for m in models if m["name"] == "gemma3:4b")["gigabytes"] == 3.3


def test_every_ranked_model_is_described_in_both_languages():
    strings = (Path(__file__).parents[2] / "app/renderer/src/strings.ts").read_text(encoding="utf8")
    for name, *_ in CATALOG:
        key = "model_" + name.replace(".", "_").replace(":", "_").replace("-", "_")
        assert strings.count(f"  {key}: ") == 2, key


def test_names_without_a_tag():
    assert full_name(" llama3 ") == "llama3:latest" and full_name("a/b") == "a/b:latest"
    assert full_name("qwen3:8b") == "qwen3:8b" and full_name("host:5000/a") == "host:5000/a:latest"


# Installing and starting


def test_install_opens_one_visible_window(api, programs):
    use(api, GONE)
    assert api.post("/api/ollama/install").json()["installing"] is True
    api.post("/api/ollama/install")
    [(command, options)] = programs.started
    assert command[0] == "cmd.exe" and Path(command[-1]).is_file()
    assert options["creationflags"] == ollama_setup.subprocess.CREATE_NEW_CONSOLE
    programs.Fake.code = 0
    assert api.get("/api/ollama").json()["installing"] is False


def test_install_script():
    script = ollama_setup._INSTALLER.read_bytes()
    assert b"winget install -e --id Ollama.Ollama" in script
    assert b"https://ollama.com/download/windows" in script
    assert script.count(b"\n") == script.count(b"\r\n")  # cmd loses its labels otherwise
    script.decode("ascii")


def test_start_waits_until_it_answers(api, programs, monkeypatch):
    use(api, "http://127.0.0.1:18777")
    monkeypatch.setattr(ollama_setup, "find_program", lambda: Path("C:/o/ollama.exe"))
    answers = iter([None, None, None, []])

    async def tags(self, url):
        return next(answers, [])

    monkeypatch.setattr(ollama_setup.OllamaSetup, "_tags", tags)
    assert api.post("/api/ollama/start").json()["running"] is True
    [(command, options)] = programs.started
    assert command == [str(Path("C:/o/ollama.exe")), "serve"]
    assert options["env"]["OLLAMA_HOST"] == "127.0.0.1:18777"


def test_start_leaves_a_running_one_alone(api, programs, ollama):
    use(api, ollama.url)
    assert api.post("/api/ollama/start").status_code == 200
    assert programs.started == []


def test_start_failures(api, programs, monkeypatch):
    use(api, GONE)
    monkeypatch.setattr(ollama_setup, "find_program", lambda: None)
    assert api.post("/api/ollama/start").json()["detail"]["code"] == "ollama_missing"
    monkeypatch.setattr(ollama_setup, "find_program", lambda: Path("ollama.exe"))
    programs.Fake.code = 1  # it ends at once
    assert api.post("/api/ollama/start").json()["detail"]["code"] == "ollama_start"
    use(api, "http://10.255.255.1:1")
    monkeypatch.setattr(ollama_setup, "_QUICK", 0.1)
    assert api.post("/api/ollama/start").json()["detail"]["code"] == "connection"


# Downloading a model


def test_progress_adds_up_and_never_goes_back():
    progress = Progress()
    seen = []
    for digest, done, total in (("a", 0, 100), ("a", 100, 100), ("b", 0, 900), ("b", 450, 900), ("b", 900, 900)):
        progress.add({"status": "pulling", "digest": digest, "completed": done, "total": total})
        seen.append(progress.value)
    progress.add({"status": "verifying"})
    assert seen == sorted(seen) and progress.value == 1.0


def test_download_reports_and_becomes_the_engine(api, ollama):
    use(api, ollama.url)
    ollama.events = [
        {"status": "pulling manifest"},
        {"status": "pulling x", "digest": "x", "total": 1000, "completed": 250},
        {"status": "success"},
    ]
    ollama.gate.clear()
    pull = api.post("/api/ollama/pull", json={"model": "qwen3:8b"}).json()["ollama_pull"]
    assert pull["active"] and pull["model"] == "qwen3:8b"
    for _ in range(100):
        if api.get("/api/settings").json()["ollama_pull"]["progress"] == 0.25:
            break
        time.sleep(0.02)
    else:
        raise AssertionError("no progress")
    ollama.gate.set()
    settings = after_pull(api)
    assert settings["ollama_pull"] is None
    assert settings["provider"] == "ollama" and settings["models"]["ollama"] == "qwen3:8b"
    assert ollama.asked == [{"model": "qwen3:8b", "stream": True}]


@pytest.mark.parametrize(
    "last, code",
    [
        ({"error": "pull model manifest: file does not exist"}, "ollama_no_model"),  # Ollama 0.40.26
        ({"error": "max retries exceeded"}, "ollama_pull"),
        ({"status": "verifying"}, "ollama_pull"),  # ends without success
    ],
)
def test_failed_download_changes_nothing(api, ollama, last, code):
    use(api, ollama.url)
    before = api.get("/api/settings").json()
    ollama.events = [{"status": "pulling manifest"}, last]
    api.post("/api/ollama/pull", json={"model": "nope"})
    settings = after_pull(api)
    assert settings["ollama_pull"]["error"]["code"] == code
    assert (settings["provider"], settings["models"]) == (before["provider"], before["models"])


def test_cancel(api, ollama):
    use(api, ollama.url)
    ollama.events = [{"status": "pulling manifest"}, {"status": "success"}]
    ollama.gate.clear()
    api.post("/api/ollama/pull", json={"model": "gemma3:4b"})
    settings = api.delete("/api/ollama/pull").json()
    assert settings["ollama_pull"] is None and settings["models"]["ollama"] != "gemma3:4b"


def test_download_while_ollama_is_off(api):
    use(api, GONE)
    api.post("/api/ollama/pull", json={"model": "gemma3:4b"})
    assert after_pull(api)["ollama_pull"]["error"]["code"] == "connection"


def test_strange_names_are_refused(api):
    assert api.post("/api/ollama/pull", json={"model": "a b & calc"}).status_code == 422

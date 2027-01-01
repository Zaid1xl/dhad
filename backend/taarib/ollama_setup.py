"""Finds, installs and starts Ollama, and downloads its models, so the user never needs a terminal."""

import asyncio
import json
import os
import shutil
import subprocess
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .providers.base import ProviderError
from .providers.ollama import OllamaProvider

# Best first in each tier, for translating games into Arabic. The interface describes each one
# (strings.ts). Light models leave a graphics card room for the game, for live translation.
CATALOG = (
    ("qwen2.5:3b", 1.9, "light"),
    ("gemma2:2b", 1.6, "light"),
    ("gemma3:4b", 3.3, "light"),
    ("qwen2.5:7b", 4.7, "quality"),
    ("aya-expanse:8b", 5.1, "quality"),
    ("qwen3:8b", 5.2, "quality"),
    ("gemma3:12b", 8.1, "quality"),
    ("qwen2.5:14b", 9.0, "quality"),
)
BEST = "qwen2.5:7b"
_INSTALLER = Path(__file__).with_name("install_ollama.cmd")
_START_SECONDS = 30
_QUICK = httpx.Timeout(4.0, connect=1.5)
# Ollama says nothing while it checks a large file, so waiting is not a failure.
_PULL = httpx.Timeout(300.0, connect=5.0)


def find_program() -> Path | None:
    """The PATH of a running app is as old as the app, so a fresh install is looked up in its folder."""
    if found := shutil.which("ollama"):
        return Path(found)
    for base in ("LOCALAPPDATA", "ProgramFiles"):
        if folder := os.environ.get(base):
            path = Path(folder, *(["Programs"] if base == "LOCALAPPDATA" else []), "Ollama", "ollama.exe")
            if path.is_file():
                return path
    return None


def is_local(url: str) -> bool:
    return urlsplit(url).hostname in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


def full_name(model: str) -> str:
    """Ollama reads a name without a tag as its "latest" one."""
    model = model.strip()
    return model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"


def list_models(tags: list[dict]) -> list[dict]:
    """The ranked models, then whatever else the user has. `tags` is Ollama's own list."""
    have = {tag["name"]: tag.get("size", 0) for tag in tags}
    ranked = [
        {"name": name, "gigabytes": size, "installed": name in have, "tier": tier, "best": name == BEST}
        for name, size, tier in CATALOG
    ]
    known = {name for name, *_ in CATALOG}
    others = [
        {"name": name, "gigabytes": round(size / 1e9, 1), "installed": True, "tier": "own", "best": False}
        for name, size in sorted(have.items())
        if name not in known
    ]
    return ranked + others


class Progress:
    """Ollama reports each part of a model by itself. This adds them up."""

    def __init__(self):
        self._parts: dict[str, tuple[int, int]] = {}
        self.value = 0.0

    def add(self, event: dict) -> None:
        if not (total := event.get("total")):
            return
        self._parts[event.get("digest", "")] = (event.get("completed", 0), total)
        done, size = (sum(column) for column in zip(*self._parts.values()))
        self.value = max(self.value, done / size)  # a new part must not move the bar back


class OllamaSetup:
    def __init__(self, on_pulled: Callable[[str], None]):
        self._on_pulled = on_pulled
        self._installing: subprocess.Popen | None = None
        self._server: subprocess.Popen | None = None
        self._pull: asyncio.Task | None = None
        self._model = ""
        self._progress = Progress()
        self._error: dict | None = None

    async def state(self, url: str) -> dict:
        tags = await self._tags(url)
        running = tags is not None
        return {
            "local": is_local(url),
            "installed": running or find_program() is not None,
            "installing": self._installing is not None and self._installing.poll() is None,
            "running": running,
            "models": list_models(tags or []),
        }

    async def _tags(self, url: str) -> list[dict] | None:
        """None when nothing that speaks Ollama answers."""
        try:
            async with httpx.AsyncClient(base_url=url, timeout=_QUICK) as client:
                reply = await client.get("/api/tags")
                reply.raise_for_status()
                return reply.json().get("models") or []
        except (httpx.HTTPError, ValueError, AttributeError):
            return None

    def install(self) -> None:
        """Opens a command window, where the user follows the installation."""
        if self._installing and self._installing.poll() is None:
            return
        self._installing = subprocess.Popen(
            ["cmd.exe", "/c", str(_INSTALLER)],
            creationflags=subprocess.CREATE_NEW_CONSOLE,
            cwd=os.environ.get("USERPROFILE"),
        )

    async def start(self, url: str) -> None:
        if await self._tags(url) is not None:
            return
        if not is_local(url):
            raise ProviderError("connection", url)
        if not (program := find_program()):
            raise ProviderError("ollama_missing")
        if not self._server or self._server.poll() is not None:
            self._server = subprocess.Popen(
                [str(program), "serve"],
                env={
                    # By default it answers one request after the other, at half the speed or less.
                    "OLLAMA_NUM_PARALLEL": str(OllamaProvider.parallel),
                    **os.environ,
                    "OLLAMA_HOST": urlsplit(url).netloc,
                },
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        for _ in range(_START_SECONDS * 2):
            await asyncio.sleep(0.5)
            if await self._tags(url) is not None:
                return
            if self._server.poll() is not None:
                break
        raise ProviderError("ollama_start")

    # Downloading a model

    def pull_state(self) -> dict | None:
        """What is downloading, or what went wrong last. None when there is nothing to tell."""
        if not self._pull and not self._error:
            return None
        return {
            "model": self._model,
            "active": self._pull is not None,
            "progress": round(self._progress.value, 3),
            "error": self._error,
        }

    def pull(self, url: str, model: str) -> None:
        if self._pull:
            return
        self._model, self._progress, self._error = full_name(model), Progress(), None
        self._pull = asyncio.create_task(self._run_pull(url, self._model))

    async def stop_pull(self) -> None:
        """Ollama keeps what it has, so the next attempt continues from there."""
        if task := self._pull:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        self._pull = self._error = None

    async def _run_pull(self, url: str, model: str) -> None:
        try:
            await self._download(url, model)
            self._on_pulled(model)
        except ProviderError as error:
            self._error = {"code": error.code, "message": str(error)}
        except httpx.HTTPError as error:
            self._error = {"code": "connection", "message": str(error)}
        finally:
            self._pull = None

    async def _download(self, url: str, model: str) -> None:
        body = {"model": model, "stream": True}
        async with (
            httpx.AsyncClient(base_url=url, timeout=_PULL) as client,
            client.stream("POST", "/api/pull", json=body) as reply,
        ):
            async for line in reply.aiter_lines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if problem := event.get("error"):
                    missing = "does not exist" in problem or "not found" in problem
                    raise ProviderError("ollama_no_model" if missing else "ollama_pull", problem)
                if event.get("status") == "success":
                    return
                self._progress.add(event)
        raise ProviderError("ollama_pull")  # it ended without saying so

    async def close(self) -> None:
        await self.stop_pull()
        # Only the server this app started. It has helpers of its own, which must end with it.
        if self._server and self._server.poll() is None:
            subprocess.run(
                ["taskkill", "/f", "/t", "/pid", str(self._server.pid)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )

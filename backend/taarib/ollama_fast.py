"""A second Ollama for large batches, which translates several texts at the same time.

Ollama answers one request after the other unless a system variable says otherwise, and then a batch
takes two to three times as long. So Dhad starts the installed program once more for the length of a
batch, on a port of its own and with that variable set. The user's own Ollama and its settings stay as
they are, and take over whenever anything here does not work out.
"""

import asyncio
import ctypes
import os
import socket
import subprocess
from contextlib import suppress
from ctypes import wintypes

import httpx

from .ollama_setup import find_program, full_name, is_local
from .providers.ollama import _CONTEXT_TOKENS, OllamaProvider

WORTH_IT = 1500  # letters. Starting takes some seconds, which a small batch would not win back
_START_SECONDS = 15
_LOADING = httpx.Timeout(180.0, connect=2.0)


class FastLane:
    def __init__(self):
        self._server: subprocess.Popen | None = None
        self._job = None
        self._provider: OllamaProvider | None = None

    async def open(self, provider: OllamaProvider, url: str, model: str, letters: int) -> bool:
        """True when batches now go through the second Ollama."""
        program = find_program()
        if letters < WORTH_IT or not is_local(url) or not program or self._server:
            return False
        if os.environ.get("OLLAMA_NUM_PARALLEL", "1") not in ("0", "1"):
            return False  # the user has set theirs up already
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            address = f"127.0.0.1:{free.getsockname()[1]}"
        try:
            self._start(program, address)
            lane = httpx.AsyncClient(base_url=f"http://{address}", timeout=_LOADING)
            if await self._ready(lane, url, model) and self._server:  # live mode may close it
                provider.lane, self._provider = lane, provider
                return True
            await lane.aclose()
        except (OSError, httpx.HTTPError, ValueError, KeyError):
            pass
        except BaseException:  # the batch was stopped meanwhile
            self.close()
            raise
        self.close()
        return False

    def _start(self, program, address: str) -> None:
        self._server = subprocess.Popen(
            [str(program), "serve"],
            env={
                **os.environ,
                "OLLAMA_HOST": address,
                "OLLAMA_NUM_PARALLEL": str(OllamaProvider.parallel),
                "OLLAMA_MAX_LOADED_MODELS": "1",
            },
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._job = _end_together(self._server)

    async def _ready(self, lane: httpx.AsyncClient, url: str, model: str) -> bool:
        for _ in range(_START_SECONDS * 4):
            with suppress(httpx.HTTPError):
                tags = (await lane.get("/api/tags")).json()["models"]
                break
            if not self._server or self._server.poll() is not None:
                return False
            await asyncio.sleep(0.25)
        else:
            return False
        if full_name(model) not in {tag["name"] for tag in tags}:
            return False  # the user keeps the models in a folder that only their Ollama knows
        # Two copies of the model do not fit. Theirs comes back by itself when it is needed.
        async with httpx.AsyncClient(base_url=url, timeout=_LOADING) as own:
            await own.post("/api/generate", json={"model": model, "keep_alive": 0})
        load = {"model": model, "options": {"num_ctx": _CONTEXT_TOKENS}}
        (await lane.post("/api/generate", json=load)).raise_for_status()
        loaded = (await lane.get("/api/ps")).json()["models"]
        # Partly in ordinary memory, it would be slower than one text at a time.
        return any(m["size_vram"] >= m["size"] * 0.98 for m in loaded)

    def close(self) -> None:
        if self._provider:
            self._provider.lane = None
            self._provider = None
        server, self._server = self._server, None
        job, self._job = self._job, None
        if server and server.poll() is None:
            subprocess.run(
                ["taskkill", "/f", "/t", "/pid", str(server.pid)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        if job:
            ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(job))


def _end_together(process: subprocess.Popen):
    """Windows ends `process` and its helpers when Dhad ends, even if Dhad crashes."""

    class Limits(ctypes.Structure):
        _fields_ = [
            ("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("sizes", ctypes.c_size_t * 2),
            ("active", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
            ("scheduling", wintypes.DWORD), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4),
        ]  # fmt: skip

    kernel = ctypes.windll.kernel32
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    if not (job := kernel.CreateJobObjectW(None, None)):
        return None
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    handle = wintypes.HANDLE(job)
    kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    kernel.AssignProcessToJobObject(handle, wintypes.HANDLE(int(getattr(process, "_handle", 0))))
    return job

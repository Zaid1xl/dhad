"""Live mode as the shell sees it: which window, start, stop, and what is happening now."""

import asyncio
import base64

import cv2

from ..store import Store
from . import ocr, windows
from .capture import WHOLE, Capture, CaptureError, grab
from .context import ContextMemory
from .diff import Region
from .screen import ScreenSession
from .session import Session
from .watch import Watch

# The usual place for subtitles, until the user draws a region.
DEFAULT_REGION: Region = (0.1, 0.7, 0.8, 0.25)
HEARTBEAT_SECONDS = 30


class LiveError(Exception):
    """Codes: no_window, minimized, capture."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class LiveService:
    def __init__(self, store: Store, engine, shell_pid: int):
        """`engine` has subtitle, texts, chunk_size, warm_up and cool_down. See LiveEngine in api.py."""
        self._store = store
        self._engine = engine
        self._shell_pid = shell_pid
        self._memory = ContextMemory(store.settings()["live"]["context"])
        self._window: windows.Window | None = None  # last one used
        self._session: Watch | None = None
        self._task: asyncio.Task | None = None
        self._problem: dict | None = None  # why the last run ended
        self._listeners: set[asyncio.Queue] = set()
        self._warming: asyncio.Task | None = None
        self._game = store.settings()["live"]["game_id"]
        self._lock = asyncio.Lock()  # start and stop wait for Windows, so two could overlap

    def list_windows(self) -> list[dict]:
        drawn = self._store.settings()["live"]["regions"]
        return [
            {"hwnd": w.hwnd, "title": w.title, "exe": w.exe, "has_region": w.profile in drawn}
            for w in windows.list_windows(self._shell_pid)
        ]

    def state(self) -> dict:
        session, window = self._session, self._window
        return {
            "type": "state",
            "running": session is not None,
            "paused": bool(session and session.paused),
            "window": window and {"hwnd": window.hwnd, "title": window.title},
            "region": window and self._region(window),
            "mode": self._mode(),
            "context": self._memory.lines(),
            "problem": session.problem if session else self._problem,
        }

    def _mode(self) -> str:
        return self._store.settings()["live"]["mode"]

    def _region(self, window: windows.Window) -> Region:
        return tuple(self._store.settings()["live"]["regions"].get(window.profile, DEFAULT_REGION))

    def _target(self, hwnd: int | None = None, prefer_front: bool = False) -> windows.Window:
        """The named window, else the one in use before, else the one in front."""
        if hwnd:
            window = windows.find(hwnd, self._shell_pid)
        else:
            front = windows.foreground(self._shell_pid)
            last = self._window and windows.find(self._window.hwnd)
            window = (front or last) if prefer_front else (last or front)
        if not window:
            raise LiveError("no_window")
        if windows.minimized(window.hwnd):
            raise LiveError("minimized")
        return window

    # Live subtitles

    async def start(self, hwnd: int | None = None) -> dict:
        async with self._lock:
            return await self._start(hwnd)

    async def stop(self) -> dict:
        async with self._lock:
            return await self._stop()

    async def toggle(self) -> dict:
        async with self._lock:
            return await (self._stop() if self._session else self._start())

    async def _start(self, hwnd: int | None = None) -> dict:
        window = self._target(hwnd)
        await self._stop()
        if self._window and self._window.hwnd != window.hwnd:
            self._memory.clear()  # another game, another conversation
        self._window = window
        full = self._mode() == "full"
        region = WHOLE if full else self._region(window)
        try:
            capture = await asyncio.to_thread(Capture, window.hwnd, region)
        except CaptureError as error:
            raise LiveError("capture", str(error))
        self._problem = None
        engine, emit = self._engine, self._from_session
        if full:
            self._session = ScreenSession(window, capture, engine.texts, engine.chunk_size, emit)
        else:
            self._session = Session(window, region, capture, engine.subtitle, self._memory, emit)
        self._task = asyncio.create_task(self._run(self._session))
        ocr.WORKER.submit(ocr.warm_up)
        self._prepare(self._engine.warm_up)
        self._changed()
        return self.state()

    def _prepare(self, action) -> None:
        """Loads or releases the engine's model while other things go on. If it cannot, the first
        translation says why."""

        async def quietly() -> None:
            try:
                await action()
            except Exception:
                pass

        if self._warming:
            self._warming.cancel()
        self._warming = asyncio.create_task(quietly())

    async def _run(self, session: Watch) -> None:
        try:
            await session.run()
            self._problem = {"code": "window_closed", "message": ""}
        except asyncio.CancelledError:
            return  # _stop does the rest
        except Exception as error:
            self._problem = {"code": "capture", "message": str(error)}
        self._session = None
        self._prepare(self._engine.cool_down)
        self._changed()

    async def _stop(self) -> dict:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if self._session:
            self._prepare(self._engine.cool_down)
        self._session = self._task = self._problem = None
        self._changed()
        return self.state()

    def pause(self) -> dict:
        if self._session:
            self._session.set_paused(not self._session.paused)
            self._changed()
        return self.state()

    def force(self) -> dict:
        if self._session:
            self._session.force()
        return self.state()

    def clear_context(self) -> dict:
        self._memory.clear()
        self._changed()
        return self.state()

    def settings_changed(self) -> None:
        settings = self._store.settings()["live"]
        self._memory.enable(settings["context"])
        if settings["game_id"] != self._game:
            self._memory.clear()
        self._game = settings["game_id"]
        if self._session:
            self._session.settings_changed()
            self._prepare(self._engine.warm_up)
        self._changed()

    async def set_mode(self, mode: str) -> dict:
        """Takes effect at once, also while running."""
        async with self._lock:
            self._store.save_settings({"live": {"mode": mode}})
            if self._session:
                return await self._start(self._session.window.hwnd)
            self._changed()
            return self.state()

    def timing(self) -> dict | None:
        """How long recent translations took, in milliseconds: median and slowest."""
        rows = list(self._session.timings) if self._session else []
        if not rows:
            return None
        found = {"lines": len(rows)}
        for name in rows[0]:
            values = sorted(row[name] for row in rows)
            found[name] = {"median": values[len(values) // 2], "slowest": values[-1]}
        return found

    # Region and snapshot

    async def picture(self, hwnd: int | None = None) -> dict:
        """A still of the window, for drawing the subtitle region on."""
        window, image = await self._grab(hwnd)
        ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ok:
            raise LiveError("capture")
        return {
            "hwnd": window.hwnd,
            "rect": windows.client_rect(window.hwnd),
            "region": self._region(window),
            "image": "data:image/jpeg;base64," + base64.b64encode(data).decode(),
        }

    async def set_region(self, hwnd: int, region: Region) -> dict:
        window = self._target(hwnd)
        self._store.save_settings({"live": {"regions": {window.profile: list(region)}}})
        if self._session and self._session.window.hwnd == hwnd and self._mode() == "region":
            return await self.start(hwnd)
        if not self._session:
            self._window = window
        self._changed()
        return self.state()

    async def snapshot(self) -> dict:
        """Every block of text in the window in front, and where it is."""
        window, image = await self._grab(None)
        loop = asyncio.get_running_loop()
        return {
            "rect": windows.client_rect(window.hwnd),
            "blocks": await loop.run_in_executor(ocr.WORKER, _read_blocks, image),
        }

    async def _grab(self, hwnd: int | None):
        window = self._target(hwnd, prefer_front=True)
        try:
            return window, await asyncio.to_thread(grab, window.hwnd)
        except CaptureError as error:
            raise LiveError("capture", str(error))

    # Events

    def _from_session(self, event: dict) -> None:
        if event["type"] == "changed":
            self._changed()
        else:
            self._send(event)

    def _changed(self) -> None:
        self._send(self.state())

    def _send(self, event: dict) -> None:
        for queue in self._listeners:
            queue.put_nowait(event)

    async def events(self):
        """Everything that happens from now on, starting with the current state."""
        queue: asyncio.Queue = asyncio.Queue()
        self._listeners.add(queue)
        try:
            yield self.state()
            if self._session and self._session.place:
                yield self._session.place
            while True:
                try:
                    yield await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
                except TimeoutError:
                    yield {"type": "ping"}  # the shell drops a stream that stays silent
        finally:
            self._listeners.discard(queue)


def _read_blocks(image) -> list[dict]:
    height, width = image.shape[:2]
    found = []
    for block in ocr.blocks(ocr.read(image)):
        if sum(ch.isalpha() for ch in block.text) < 2:
            continue  # a button prompt such as "E", or a round shape read as "O"
        back, ink = ocr.colours(image, block)
        found.append(
            {
                "text": block.text,
                "box": [
                    block.x0 / width,
                    block.y0 / height,
                    (block.x1 - block.x0) / width,
                    (block.y1 - block.y0) / height,
                ],
                "line_height": block.height / height,
                "back": back,
                "ink": ink,
            }
        )
    return found

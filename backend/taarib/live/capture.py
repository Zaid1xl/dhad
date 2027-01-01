"""Reads a window's picture with Windows Graphics Capture.

It works with GPU-drawn games and covered windows, and never sees our own overlay, because only the
chosen window is captured.
"""

import threading
import time

import numpy as np

from . import windows
from .diff import Region

INTERVAL_MS = 50
WHOLE: Region = (0.0, 0.0, 1.0, 1.0)


class CaptureError(Exception):
    pass


def crop(frame: np.ndarray, frame_rect: windows.Rect, client: windows.Rect, region: Region) -> np.ndarray:
    """Cuts a region of the client area out of a captured window, which includes its title bar."""
    height, width = frame.shape[:2]
    fx, fy, fw, fh = frame_rect
    cx, cy, cw, ch = client
    # A full-screen game may be captured without any frame around it.
    left, top = (0, 0) if (width, height) == (cw, ch) else (max(0, cx - fx), max(0, cy - fy))
    x0 = min(left + round(region[0] * cw), width)
    y0 = min(top + round(region[1] * ch), height)
    x1 = min(left + round((region[0] + region[2]) * cw), width)
    y1 = min(top + round((region[1] + region[3]) * ch), height)
    return frame[y0:y1, x0:x1, :3]


class Capture:
    """Keeps the newest picture of one region. Windows only sends one when the window redraws."""

    def __init__(self, hwnd: int, region: Region = WHOLE):
        from windows_capture import WindowsCapture

        self.hwnd = hwnd
        self.region = region
        self.closed = False
        self.image: np.ndarray | None = None  # BGR
        self.at = 0.0  # when it arrived
        self.ready = threading.Event()

        def start(**border) -> object:
            session = WindowsCapture(
                cursor_capture=False,
                minimum_update_interval=INTERVAL_MS,
                window_hwnd=hwnd,
                **border,
            )
            session.event(self._handler("on_frame_arrived", self._arrived))
            session.event(self._handler("on_closed", self._closed))
            return session.start_free_threaded()

        try:
            try:
                self._control = start(draw_border=False)
            except Exception:  # Windows 10 cannot hide the yellow border
                self._control = start()
        except Exception as error:
            raise CaptureError(str(error)) from error

    @staticmethod
    def _handler(name: str, method):
        # The library picks the event by function name.
        def handler(*args):
            method(*args)

        handler.__name__ = name
        return handler

    def _arrived(self, frame, _control) -> None:
        cut = crop(
            frame.frame_buffer,
            windows.frame_rect(self.hwnd),
            windows.client_rect(self.hwnd),
            self.region,
        )
        if cut.size:
            self.image = cut.copy()  # the buffer is reused after this call
            self.at = time.monotonic()
            self.ready.set()

    def _closed(self) -> None:
        self.closed = True

    def stop(self) -> None:
        try:
            self._control.stop()
        except Exception:
            pass  # it had already ended with its window


def grab(hwnd: int, timeout: float = 3.0) -> np.ndarray:
    """One picture of the whole window. Blocks, so call it from a thread."""
    capture = Capture(hwnd)
    try:
        if not capture.ready.wait(timeout):
            raise CaptureError("The window did not send a picture")
        return capture.image
    finally:
        capture.stop()

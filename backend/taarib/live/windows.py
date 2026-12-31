"""Finds game windows and where they are. All rectangles are (x, y, width, height) in real pixels."""

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass

_user = ctypes.WinDLL("user32", use_last_error=True)
_dwm = ctypes.WinDLL("dwmapi")
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)

_user.GetForegroundWindow.restype = wintypes.HWND
_user.GetWindow.restype = wintypes.HWND
_user.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
_user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_user.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
for _name in ("GetClientRect", "GetWindowRect"):
    getattr(_user, _name).argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
for _name in ("IsWindow", "IsWindowVisible", "IsIconic", "GetWindowTextLengthW"):
    getattr(_user, _name).argtypes = [wintypes.HWND]
for _name in ("GetWindowTextW", "GetClassNameW"):
    getattr(_user, _name).argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_dwm.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
]  # fmt: skip
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel.GetCurrentProcess.restype = wintypes.HANDLE
_kernel.SetProcessInformation.argtypes = [
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
]  # fmt: skip
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]  # fmt: skip
_WndEnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user.EnumWindows.argtypes = [_WndEnumProc, wintypes.LPARAM]

_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x80
_GW_OWNER = 4
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_DWMWA_CLOAKED = 14
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

# The desktop and the taskbar can hold the focus without covering a game.
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
# Store apps, Xbox included, all share this host process, so the title tells them apart.
_STORE_HOST = "applicationframehost.exe"

Rect = tuple[int, int, int, int]


@dataclass(frozen=True)
class Window:
    hwnd: int
    title: str
    exe: str

    @property
    def profile(self) -> str:
        """Names the program, so its subtitle region is remembered between launches."""
        return self.title if self.exe.lower() == _STORE_HOST else self.exe.lower()


def use_real_pixels() -> None:
    """Without this Windows reports scaled coordinates on displays above 100%."""
    _user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


class _PowerThrottling(ctypes.Structure):
    _fields_ = [
        ("Version", wintypes.ULONG),
        ("ControlMask", wintypes.ULONG),
        ("StateMask", wintypes.ULONG),
    ]


def stay_fast() -> None:
    """Windows 11 slows background programs, and ours is always behind a game: measured, reading a
    subtitle went from 0.1 to 0.8 seconds. This asks for normal speed, not for extra priority."""
    process_power_throttling, execution_speed = 4, 1
    wanted = _PowerThrottling(1, execution_speed, 0)
    _kernel.SetProcessInformation(
        _kernel.GetCurrentProcess(),
        process_power_throttling,
        ctypes.byref(wanted),
        ctypes.sizeof(wanted),
    )


def _text(call, hwnd: int, size: int = 512) -> str:
    buffer = ctypes.create_unicode_buffer(size)
    call(hwnd, buffer, size)
    return buffer.value


def _pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    _user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _exe(pid: int) -> str:
    handle = _kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buffer))
        _kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size))
        return os.path.basename(buffer.value)
    finally:
        _kernel.CloseHandle(handle)


def _is_app(hwnd: int) -> bool:
    if not _user.IsWindowVisible(hwnd) or not _user.GetWindowTextLengthW(hwnd):
        return False
    if _user.GetWindow(hwnd, _GW_OWNER) or _text(_user.GetClassNameW, hwnd) in _SHELL_CLASSES:
        return False
    if _user.GetWindowLongW(hwnd, _GWL_EXSTYLE) & _WS_EX_TOOLWINDOW:
        return False
    cloaked = wintypes.DWORD()
    _dwm.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), 4)
    return not cloaked.value


def find(hwnd: int | None, not_pid: int = 0) -> Window | None:
    if not hwnd or not _user.IsWindow(hwnd) or not _is_app(hwnd):
        return None
    pid = _pid(hwnd)
    if pid == not_pid:
        return None
    return Window(hwnd, _text(_user.GetWindowTextW, hwnd), _exe(pid))


def foreground(not_pid: int = 0) -> Window | None:
    return find(_user.GetForegroundWindow(), not_pid)


def list_windows(not_pid: int = 0) -> list[Window]:
    handles: list[int] = []

    @_WndEnumProc
    def visit(hwnd, _):
        handles.append(hwnd)
        return True

    _user.EnumWindows(visit, 0)
    return [window for hwnd in handles if (window := find(hwnd, not_pid))]


def exists(hwnd: int) -> bool:
    return bool(_user.IsWindow(hwnd))


def minimized(hwnd: int) -> bool:
    return bool(_user.IsIconic(hwnd))


def client_rect(hwnd: int) -> Rect:
    """The game picture itself, without title bar and borders."""
    rect, origin = wintypes.RECT(), wintypes.POINT()
    _user.GetClientRect(hwnd, ctypes.byref(rect))
    _user.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, rect.right, rect.bottom


def frame_rect(hwnd: int) -> Rect:
    """What Windows captures: the window with its title bar, without its shadow."""
    r = wintypes.RECT()
    _dwm.DwmGetWindowAttribute(hwnd, _DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def on_screen(hwnd: int) -> bool:
    """False when minimized or behind the window in use, where an overlay would be in the way."""
    if minimized(hwnd):
        return False
    front = _user.GetForegroundWindow()
    if not front or front == hwnd or _pid(front) == _pid(hwnd):
        return True
    if _text(_user.GetClassNameW, front) in _SHELL_CLASSES:
        return True
    x, y, w, h = client_rect(hwnd)
    fx, fy, fw, fh = frame_rect(front)
    return x + w <= fx or fx + fw <= x or y + h <= fy or fy + fh <= y

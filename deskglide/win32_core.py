"""
High-DPI-aware Win32 core utilities via ctypes (zero C++ extension build required).
Provides exact 1:1 physical screen coordinates, window management, smooth cursor glide,
Unicode keyboard input, hotkeys, and background non-intrusive PostMessage clicking.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import time
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def enable_per_monitor_dpi_awareness() -> None:
    """Enables Per-Monitor DPI Awareness V2 so UIA rects, screenshots, and mouse input align 1:1."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


enable_per_monitor_dpi_awareness()


# --- Win32 Structures & Constants ---

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
MK_LBUTTON = 0x0001
MK_RBUTTON = 0x0002

SW_RESTORE = 9

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTunion)]


VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "menu": 0x12,
    "pause": 0x13,
    "capslock": 0x14,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "insert": 0x2D,
    "ins": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "win": 0x5B,
    "lwin": 0x5B,
    "rwin": 0x5C,
    "apps": 0x5D,
    "plus": 0xBB,
    "minus": 0xBD,
    "comma": 0xBC,
    "period": 0xBE,
    "slash": 0xBF,
}
for _i in range(1, 25):
    VK_MAP[f"f{_i}"] = 0x70 + (_i - 1)
for _c in "0123456789":
    VK_MAP[_c] = ord(_c)
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK_MAP[_c] = ord(_c.upper())


def get_virtual_screen_bounds() -> dict[str, int]:
    x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return {"x": x, "y": y, "width": w, "height": h}


def get_cursor_pos() -> tuple[int, int]:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def is_key_pressed(vk_code: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk_code) & 0x8000)


def _to_normalized_virtual_coords(x: int, y: int) -> tuple[int, int]:
    b = get_virtual_screen_bounds()
    vw = max(1, b["width"] - 1)
    vh = max(1, b["height"] - 1)
    nx = int(round(((x - b["x"]) * 65535.0) / vw))
    ny = int(round(((y - b["y"]) * 65535.0) / vh))
    return max(0, min(65535, nx)), max(0, min(65535, ny))


def _send_inputs(inputs: list[INPUT]) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        err = ctypes.get_last_error()
        raise OSError(f"SendInput sent {sent}/{len(inputs)} events (WinError {err})")


def move_cursor_instant(x: int, y: int) -> None:
    nx, ny = _to_normalized_virtual_coords(x, y)
    inp = INPUT(
        type=INPUT_MOUSE,
        union=_INPUTunion(
            mi=MOUSEINPUT(
                dx=nx,
                dy=ny,
                mouseData=0,
                dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                time=0,
                dwExtraInfo=0,
            )
        ),
    )
    _send_inputs([inp])


def glide_cursor(
    target_x: int,
    target_y: int,
    duration_ms: int = 130,
    step_hook: Callable[[int, int], None] | None = None,
) -> None:
    """Smoothly glides cursor to (target_x, target_y), allowing SafetyMonitor to detect physical human override."""
    start_x, start_y = get_cursor_pos()
    dist = math.hypot(target_x - start_x, target_y - start_y)
    if duration_ms <= 0 or dist < 6:
        move_cursor_instant(target_x, target_y)
        if step_hook:
            step_hook(target_x, target_y)
        return

    steps = max(4, min(24, int(duration_ms / 10)))
    sleep_s = (duration_ms / 1000.0) / steps
    for i in range(1, steps + 1):
        t = i / steps
        # Smooth cubic ease-out
        ease = 1.0 - (1.0 - t) ** 3
        cx = int(round(start_x + (target_x - start_x) * ease))
        cy = int(round(start_y + (target_y - start_y) * ease))
        move_cursor_instant(cx, cy)
        if step_hook:
            step_hook(cx, cy)
        if i < steps:
            time.sleep(sleep_s)


def mouse_click(
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    clicks: int = 1,
    glide_ms: int = 120,
    step_hook: Callable[[int, int], None] | None = None,
    restore_cursor: bool = False,
) -> tuple[int, int]:
    orig_pos = get_cursor_pos() if restore_cursor else None
    if x is not None and y is not None:
        if restore_cursor or glide_ms <= 0:
            move_cursor_instant(x, y)
            if step_hook:
                step_hook(x, y)
        else:
            glide_cursor(x, y, duration_ms=glide_ms, step_hook=step_hook)
    cx, cy = get_cursor_pos()

    btn = button.lower()
    if btn == "right":
        down_flag, up_flag = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    elif btn == "middle":
        down_flag, up_flag = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
    else:
        down_flag, up_flag = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP

    try:
        for idx in range(max(1, clicks)):
            _send_inputs(
                [
                    INPUT(type=INPUT_MOUSE, union=_INPUTunion(mi=MOUSEINPUT(0, 0, 0, down_flag, 0, 0))),
                    INPUT(type=INPUT_MOUSE, union=_INPUTunion(mi=MOUSEINPUT(0, 0, 0, up_flag, 0, 0))),
                ]
            )
            if idx + 1 < clicks:
                time.sleep(0.06)
        if restore_cursor:
            time.sleep(0.015)
    finally:
        if orig_pos is not None:
            move_cursor_instant(orig_pos[0], orig_pos[1])
    return cx, cy


def mouse_scroll(
    delta_clicks: int,
    horizontal: bool = False,
    x: int | None = None,
    y: int | None = None,
    restore_cursor: bool = False,
) -> None:
    """Scrolls mouse wheel (`delta_clicks > 0` = up/right, `< 0` = down/left)."""
    orig_pos = get_cursor_pos() if (restore_cursor and x is not None and y is not None) else None
    try:
        if x is not None and y is not None:
            move_cursor_instant(x, y)
        flag = MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL
        wheel_amount = int(delta_clicks * 120)
        # mouseData is DWORD (unsigned 32-bit wrapping signed delta)
        masked = wheel_amount & 0xFFFFFFFF
        _send_inputs([INPUT(type=INPUT_MOUSE, union=_INPUTunion(mi=MOUSEINPUT(0, 0, masked, flag, 0, 0)))])
        if orig_pos is not None:
            time.sleep(0.015)
    finally:
        if orig_pos is not None:
            move_cursor_instant(orig_pos[0], orig_pos[1])


def type_unicode_text(text: str, press_enter: bool = False, interval_ms: int = 4) -> int:
    """Types full Unicode text (including Chinese, symbols, emoji) reliably via KEYEVENTF_UNICODE."""
    utf16_units = text.encode("utf-16-le")
    count = 0
    for i in range(0, len(utf16_units), 2):
        code_unit = int.from_bytes(utf16_units[i : i + 2], "little")
        if code_unit == 0x000A:  # '\n'
            # Skip '\r' if paired; press Enter on '\n'
            press_hotkey("enter")
            count += 1
            continue
        if code_unit == 0x000D:
            continue
        down = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUTunion(ki=KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)),
        )
        up = INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUTunion(
                ki=KEYBDINPUT(
                    wVk=0,
                    wScan=code_unit,
                    dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                    time=0,
                    dwExtraInfo=0,
                )
            ),
        )
        _send_inputs([down, up])
        count += 1
        if interval_ms > 0:
            time.sleep(interval_ms / 1000.0)

    if press_enter:
        time.sleep(0.03)
        press_hotkey("enter")
    return count


def press_hotkey(keys: str) -> list[str]:
    """Presses a key or chord like 'ctrl+s', 'alt+tab', 'ctrl+shift+p', 'enter'."""
    parts = [p.strip().lower() for p in keys.replace("-", "+").split("+") if p.strip()]
    if not parts:
        raise ValueError("Empty hotkey string")

    vks: list[int] = []
    for p in parts:
        if p not in VK_MAP:
            raise ValueError(f"Unsupported key '{p}'. Supported keys include letters, digits, f1-f24, ctrl, alt, shift, win, enter, esc, tab, space, arrows.")
        vks.append(VK_MAP[p])

    downs = [
        INPUT(type=INPUT_KEYBOARD, union=_INPUTunion(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=0)))
        for vk in vks
    ]
    ups = [
        INPUT(
            type=INPUT_KEYBOARD,
            union=_INPUTunion(ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)),
        )
        for vk in reversed(vks)
    ]
    _send_inputs(downs)
    time.sleep(0.025)
    _send_inputs(ups)
    return parts


# --- Window Enumeration & Background Messaging ---


def list_windows(include_minimized: bool = True) -> list[dict]:
    """Enumerates top-level visible application windows."""
    results: list[dict] = []
    fg_hwnd = user32.GetForegroundWindow()

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        cls_name = cls_buf.value

        # Filter out invisible shell host clutter
        if cls_name in ("Progman", "Windows.UI.Core.CoreWindow") and title == "Program Manager":
            return True

        is_min = bool(user32.IsIconic(hwnd))
        if is_min and not include_minimized:
            return True

        rc = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rc))
        w = int(rc.right - rc.left)
        h = int(rc.bottom - rc.top)
        if not is_min and (w <= 4 or h <= 4):
            return True

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

        results.append(
            {
                "hwnd": int(hwnd),
                "title": title,
                "class_name": cls_name,
                "pid": int(pid.value),
                "is_minimized": is_min,
                "is_foreground": int(hwnd) == int(fg_hwnd),
                "rect": {
                    "x": int(rc.left),
                    "y": int(rc.top),
                    "width": w,
                    "height": h,
                },
            }
        )
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    return results


def find_window(hwnd: int | None = None, title_query: str | None = None) -> dict | None:
    wins = list_windows(include_minimized=True)
    if hwnd is not None:
        for w in wins:
            if w["hwnd"] == int(hwnd):
                return w
    if title_query:
        q = title_query.lower()
        for w in wins:
            if q in w["title"].lower():
                return w
    return None


def focus_window(hwnd: int | None = None, title_query: str | None = None) -> dict:
    target = find_window(hwnd=hwnd, title_query=title_query)
    if not target:
        raise ValueError(f"Window not found (hwnd={hwnd}, title_query={title_query!r})")
    h = target["hwnd"]
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    user32.SetForegroundWindow(h)
    time.sleep(0.08)
    return find_window(hwnd=h) or target


def get_window_rect(hwnd: int) -> dict[str, int] | None:
    """Returns the visible bounding rect of a window (DWM extended frame bounds if available)."""
    if not hwnd or not user32.IsWindow(hwnd):
        return None
    rc = RECT()
    try:
        dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
        DWMWA_EXTENDED_FRAME_BOUNDS = 9
        hr = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rc),
            ctypes.sizeof(rc),
        )
        if hr == 0 and (rc.right - rc.left) > 4 and (rc.bottom - rc.top) > 4:
            return {
                "x": int(rc.left),
                "y": int(rc.top),
                "width": int(rc.right - rc.left),
                "height": int(rc.bottom - rc.top),
            }
    except Exception:
        pass
    if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        w = int(rc.right - rc.left)
        h = int(rc.bottom - rc.top)
        if w > 4 and h > 4:
            return {"x": int(rc.left), "y": int(rc.top), "width": w, "height": h}
    return None


def get_window_from_point(x: int, y: int) -> dict | None:
    """Finds the top-level visible window under screen coordinate (x, y)."""
    hwnd = user32.WindowFromPoint(POINT(int(x), int(y)))
    if not hwnd:
        return None
    GA_ROOT = 2
    root_hwnd = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    win = find_window(hwnd=int(root_hwnd))
    if win:
        rect = get_window_rect(int(root_hwnd))
        if rect:
            win["rect"] = rect
        return win
    rect = get_window_rect(int(root_hwnd))
    if not rect:
        return None
    return {"hwnd": int(root_hwnd), "title": "", "rect": rect}


def background_post_click(hwnd: int, screen_x: int, screen_y: int, button: str = "left") -> dict:
    """
    Sends a click directly to a window's message queue via PostMessageW without stealing focus
    or moving the user's physical mouse cursor.
    """
    pt = POINT(screen_x, screen_y)
    if not user32.ScreenToClient(hwnd, ctypes.byref(pt)):
        raise OSError(f"ScreenToClient failed for HWND {hwnd}")
    cx, cy = int(pt.x), int(pt.y)
    lparam = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
    if button.lower() == "right":
        user32.PostMessageW(hwnd, WM_RBUTTONDOWN, MK_RBUTTON, lparam)
        time.sleep(0.02)
        user32.PostMessageW(hwnd, WM_RBUTTONUP, 0, lparam)
    else:
        user32.PostMessageW(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, lparam)
        time.sleep(0.02)
        user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lparam)
    return {"hwnd": hwnd, "client_x": cx, "client_y": cy, "screen_x": screen_x, "screen_y": screen_y}

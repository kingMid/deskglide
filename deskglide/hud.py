"""
Skydive-Style Click-Through Topmost Visual HUD Overlay for Windows.

Spawns a non-blocking, focus-preserving, click-through (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`)
translucent reticle & action banner on screen so the human user always sees where DeskGlide is acting
without losing keyboard focus or blocking mouse clicks!
"""

from __future__ import annotations

import argparse
import ctypes
import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000


def show_hud_preview(
    x: int,
    y: int,
    label: str = "DeskGlide",
    width: int = 56,
    height: int = 56,
    duration_ms: int = 650,
    color: str = "#F5A623",
    wait: bool = False,
) -> None:
    """Spawns a non-blocking transparent topmost target highlight & action label on screen."""
    cmd = [
        sys.executable,
        "-m",
        "deskglide.hud",
        "--x",
        str(int(x)),
        "--y",
        str(int(y)),
        "--width",
        str(int(width)),
        "--height",
        str(int(height)),
        "--label",
        label,
        "--duration-ms",
        str(int(duration_ms)),
        "--color",
        color,
    ]
    proc = subprocess.Popen(
        cmd,
        creationflags=CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if wait:
        proc.wait(timeout=max(2.0, duration_ms / 1000.0 + 2.0))


def _run_hud_window(x: int, y: int, width: int, height: int, label: str, duration_ms: int, color: str) -> None:
    # Enable Per-Monitor DPI awareness before initializing Tk
    try:
        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass

    import tkinter as tk

    key_bg = "#010203"
    pad = 48
    banner_h = 40
    win_w = max(width + pad * 2, 340)
    win_h = height + pad * 2 + banner_h

    # Center reticle over (x, y)
    win_x = int(x - (width // 2) - pad)
    win_y = int(y - (height // 2) - pad)

    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry(f"{win_w}x{win_h}+{win_x}+{win_y}")
    root.config(bg=key_bg)
    root.attributes("-topmost", True)
    root.attributes("-transparentcolor", key_bg)

    # Apply Win32 click-through + no-activate extended window styles
    root.update_idletasks()
    try:
        user32 = ctypes.WinDLL("user32")
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(
            hwnd,
            GWL_EXSTYLE,
            ex_style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        )
    except Exception:
        pass

    canvas = tk.Canvas(root, width=win_w, height=win_h, bg=key_bg, highlightthickness=0)
    canvas.pack(fill="both", expand=True)

    rx1 = pad
    ry1 = pad
    rx2 = pad + width
    ry2 = pad + height
    cx = (rx1 + rx2) // 2
    cy = (ry1 + ry2) // 2

    # Outer target box + corner brackets + center reticle dot
    canvas.create_rectangle(rx1 - 3, ry1 - 3, rx2 + 3, ry2 + 3, outline="#101828", width=5)
    canvas.create_rectangle(rx1, ry1, rx2, ry2, outline=color, width=3)
    canvas.create_oval(cx - 6, cy - 6, cx + 6, cy + 6, fill=color, outline="#101828", width=2)

    # Action preview pill banner beneath target box
    tag_text = f"⚡ {label}"[:44]
    by1 = ry2 + 10
    canvas.create_rectangle(rx1, by1, min(win_w - 8, rx1 + max(180, len(tag_text) * 11 + 24)), by1 + 30, fill="#101828", outline=color, width=2)
    canvas.create_text(rx1 + 12, by1 + 15, anchor="w", text=tag_text, fill="#F8FAFC", font=("Microsoft YaHei UI", 10, "bold"))

    root.after(max(120, duration_ms), root.destroy)
    root.mainloop()


def main() -> int:
    parser = argparse.ArgumentParser(description="DeskGlide click-through HUD overlay worker")
    parser.add_argument("--x", type=int, required=True)
    parser.add_argument("--y", type=int, required=True)
    parser.add_argument("--width", type=int, default=56)
    parser.add_argument("--height", type=int, default=56)
    parser.add_argument("--label", default="DeskGlide")
    parser.add_argument("--duration-ms", type=int, default=650)
    parser.add_argument("--color", default="#F5A623")
    args = parser.parse_args()
    _run_hud_window(args.x, args.y, args.width, args.height, args.label, args.duration_ms, args.color)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

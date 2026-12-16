"""
Interactive Glowing Takeover HUD & Virtual AI Mouse Overlay for Windows.

Architecture (3 lightweight topmost windows, all WS_EX_NOACTIVATE so target app keeps focus):
1. `border_win` (click-through): Glowing neon "AI 正在接管" border framing the active operating region
   plus target element highlight box.
2. `control_win` (clickable, positioned ABOVE the top border): Status pill + "⏹ 打断" button so the
   human user can immediately halt AI takeover with a single click.
3. `cursor_win` (click-through): Distinct glowing AI Virtual Mouse pointer with "AI" badge & click ripple
   that glides smoothly without hijacking the user's physical mouse.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

CREATE_NO_WINDOW = 0x08000000
STATE_DIR = Path.home() / ".deskglide"
HUD_STATE_FILE = STATE_DIR / "hud_state.json"
HUD_PID_FILE = STATE_DIR / "hud.pid"
SAFETY_FILE = STATE_DIR / "safety_state.json"

_hud_proc: subprocess.Popen | None = None


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = wintypes.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                STILL_ACTIVE = 259
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return False


def _read_json_safe(path: Path) -> dict | None:
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


def _write_json_atomic(path: Path, data: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _trip_interrupt_button_halt() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state = {
        "halted": True,
        "reason": "user_interrupt_button",
        "message": "用户点击了 AI 接管边框上方的打断按钮，已立即中止 AI 操作。",
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    _write_json_atomic(SAFETY_FILE, state)


def _glow_palette(accent: str) -> tuple[str, str, str, str]:
    """Returns (outer_glow, mid_glow, inner_glow, bright_core) hex colors."""
    a = accent.upper()
    if a in ("#EF4444", "#DC2626"):
        return ("#450A0A", "#7F1D1D", "#DC2626", "#F87171")
    if a in ("#F5A623", "#F59E0B"):
        return ("#451A03", "#92400E", "#D97706", "#FBBF24")
    # Default: glowing AI cyan
    return ("#083344", "#0E7490", "#06B6D4", "#22D3EE")


def _apply_win32_overlay_styles(root, click_through: bool) -> None:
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
        flags = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if click_through:
            flags |= WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | flags)
    except Exception:
        pass


def show_hud_preview(
    x: int,
    y: int,
    label: str = "DeskGlide",
    width: int = 56,
    height: int = 56,
    duration_ms: int = 1400,
    color: str = "#06B6D4",
    wait: bool = False,
    region: dict[str, int] | None = None,
    from_x: int | None = None,
    from_y: int | None = None,
    glide_ms: int = 160,
    click_ripple: bool = True,
) -> None:
    """
    Updates the glowing AI takeover HUD state and ensures the overlay daemon is running.
    Shows:
    - Glowing neon border around `region` (or fallback padded region around `(x, y)`)
    - Clickable "⏹ 打断" button above the top border
    - Distinct AI Virtual Mouse pointer gliding from `(from_x, from_y)` to `(x, y)`
    """
    global _hud_proc

    prev = _read_json_safe(HUD_STATE_FILE) or {}
    seq = int(prev.get("seq", 0)) + 1

    if region is None:
        rw = max(360, int(width) + 180)
        rh = max(240, int(height) + 160)
        region = {
            "x": int(x - rw // 2),
            "y": int(y - rh // 2),
            "width": rw,
            "height": rh,
        }

    if from_x is None or from_y is None:
        prev_cursor = prev.get("cursor") or {}
        from_x = int(prev_cursor.get("to_x", region["x"] + 28))
        from_y = int(prev_cursor.get("to_y", region["y"] + 28))

    state = {
        "seq": seq,
        "status": "active",
        "label": label,
        "color": color,
        "region": {
            "x": int(region["x"]),
            "y": int(region["y"]),
            "width": max(120, int(region["width"])),
            "height": max(80, int(region["height"])),
        },
        "target": {
            "x": int(x),
            "y": int(y),
            "width": max(24, int(width)),
            "height": max(24, int(height)),
        },
        "cursor": {
            "from_x": int(from_x),
            "from_y": int(from_y),
            "to_x": int(x),
            "to_y": int(y),
            "glide_ms": max(0, int(glide_ms)),
            "click_ripple": bool(click_ripple),
        },
        "updated_at": time.time(),
        "expires_at": time.time() + max(0.4, duration_ms / 1000.0),
    }
    _write_json_atomic(HUD_STATE_FILE, state)

    pid_info = _read_json_safe(HUD_PID_FILE)
    daemon_alive = bool(pid_info and _is_pid_alive(int(pid_info.get("pid", 0))))

    if not daemon_alive:
        cmd = [sys.executable, "-m", "deskglide.hud", "--daemon"]
        _hud_proc = subprocess.Popen(
            cmd,
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if wait:
            _hud_proc.wait(timeout=max(2.0, duration_ms / 1000.0 + 2.0))
    elif wait:
        time.sleep(max(0.1, duration_ms / 1000.0))


def stop_hud() -> None:
    """Signals any active HUD overlay daemon to exit."""
    prev = _read_json_safe(HUD_STATE_FILE) or {}
    prev["status"] = "closed"
    prev["expires_at"] = 0
    _write_json_atomic(HUD_STATE_FILE, prev)


def _run_hud_daemon() -> None:
    try:
        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass

    import tkinter as tk

    _write_json_atomic(HUD_PID_FILE, {"pid": os.getpid(), "started_at": time.time()})

    key_bg = "#010203"
    pad = 14
    bar_w = 340
    bar_h = 36
    cur_size = 110
    cur_tip = 18

    user32 = ctypes.WinDLL("user32")
    vs_x = user32.GetSystemMetrics(76)
    vs_y = user32.GetSystemMetrics(77)
    vs_w = max(800, user32.GetSystemMetrics(78))
    vs_h = max(600, user32.GetSystemMetrics(79))

    # 1. Border + target highlight window (click-through)
    border_win = tk.Tk()
    border_win.overrideredirect(True)
    border_win.config(bg=key_bg)
    border_win.attributes("-topmost", True)
    border_win.attributes("-transparentcolor", key_bg)
    _apply_win32_overlay_styles(border_win, click_through=True)
    border_canvas = tk.Canvas(border_win, bg=key_bg, highlightthickness=0)
    border_canvas.pack(fill="both", expand=True)

    # 2. Control bar window ABOVE the border (clickable!)
    control_win = tk.Toplevel(border_win)
    control_win.overrideredirect(True)
    control_win.config(bg="#0B1120")
    control_win.attributes("-topmost", True)
    _apply_win32_overlay_styles(control_win, click_through=False)

    bar_frame = tk.Frame(control_win, bg="#0B1120", highlightbackground="#22D3EE", highlightthickness=2)
    bar_frame.pack(fill="both", expand=True)

    dot_lbl = tk.Label(bar_frame, text="●", fg="#22D3EE", bg="#0B1120", font=("Microsoft YaHei UI", 10, "bold"))
    dot_lbl.pack(side="left", padx=(8, 2))

    status_lbl = tk.Label(
        bar_frame,
        text="AI 正在接管",
        fg="#E2E8F0",
        bg="#0B1120",
        font=("Microsoft YaHei UI", 9, "bold"),
        anchor="w",
    )
    status_lbl.pack(side="left", padx=(0, 6), fill="x", expand=True)

    halted_flag = {"halted": False}

    def _on_interrupt(_evt=None) -> None:
        if halted_flag["halted"]:
            return
        halted_flag["halted"] = True
        _trip_interrupt_button_halt()
        cur_state = _read_json_safe(HUD_STATE_FILE) or {}
        cur_state["status"] = "halted"
        cur_state["color"] = "#EF4444"
        cur_state["label"] = "已打断 AI 接管"
        cur_state["expires_at"] = time.time() + 0.75
        _write_json_atomic(HUD_STATE_FILE, cur_state)
        bar_frame.config(highlightbackground="#EF4444")
        dot_lbl.config(fg="#EF4444")
        status_lbl.config(text="⛔ 已打断 AI 接管", fg="#FCA5A5")
        btn_interrupt.config(text="已中止", bg="#7F1D1D", state="disabled")
        border_win.after(650, border_win.destroy)

    btn_interrupt = tk.Button(
        bar_frame,
        text="⏹ 打断",
        command=_on_interrupt,
        bg="#DC2626",
        activebackground="#EF4444",
        fg="#FFFFFF",
        activeforeground="#FFFFFF",
        relief="flat",
        bd=0,
        padx=10,
        pady=2,
        cursor="hand2",
        font=("Microsoft YaHei UI", 9, "bold"),
    )
    btn_interrupt.pack(side="right", padx=(4, 6), pady=3)

    # 3. Virtual AI Mouse Pointer window (click-through)
    cursor_win = tk.Toplevel(border_win)
    cursor_win.overrideredirect(True)
    cursor_win.config(bg=key_bg)
    cursor_win.attributes("-topmost", True)
    cursor_win.attributes("-transparentcolor", key_bg)
    _apply_win32_overlay_styles(cursor_win, click_through=True)
    cursor_canvas = tk.Canvas(cursor_win, width=cur_size, height=cur_size, bg=key_bg, highlightthickness=0)
    cursor_canvas.pack(fill="both", expand=True)

    anim_state = {
        "seq": -1,
        "pulse": 0,
        "last_pulse_t": 0.0,
        "glide_start_t": 0.0,
        "glide_ms": 160,
        "from_x": 0,
        "from_y": 0,
        "to_x": 0,
        "to_y": 0,
        "click_ripple": False,
        "ripple_start_t": 0.0,
        "color": "#06B6D4",
        "region": None,
        "target": None,
    }

    def _draw_border_and_target(pulse_on: bool) -> None:
        reg = anim_state["region"]
        tgt = anim_state["target"]
        if not reg:
            return
        rx, ry, rw, rh = reg["x"], reg["y"], reg["width"], reg["height"]
        win_w = rw + pad * 2
        win_h = rh + pad * 2
        border_win.geometry(f"{win_w}x{win_h}+{rx - pad}+{ry - pad}")
        border_canvas.config(width=win_w, height=win_h)
        border_canvas.delete("all")

        c0, c1, c2, c3 = _glow_palette(anim_state["color"])
        # Multi-layer neon glow border
        x1, y1, x2, y2 = pad, pad, pad + rw, pad + rh
        border_canvas.create_rectangle(x1 - 5, y1 - 5, x2 + 5, y2 + 5, outline=c0, width=10)
        border_canvas.create_rectangle(x1 - 3, y1 - 3, x2 + 3, y2 + 3, outline=c1, width=6)
        border_canvas.create_rectangle(x1 - 1, y1 - 1, x2 + 1, y2 + 1, outline=c2 if pulse_on else c1, width=3)
        border_canvas.create_rectangle(x1, y1, x2, y2, outline=c3, width=2)

        # Glowing corner brackets
        bk = min(22, rw // 5, rh // 5)
        for bx, by, sx, sy in (
            (x1, y1, 1, 1),
            (x2, y1, -1, 1),
            (x1, y2, 1, -1),
            (x2, y2, -1, -1),
        ):
            border_canvas.create_line(bx, by, bx + sx * bk, by, fill="#F8FAFC", width=3)
            border_canvas.create_line(bx, by, bx, by + sy * bk, fill="#F8FAFC", width=3)

        # Target element highlight inside the region
        if tgt:
            lx = tgt["x"] - rx + pad
            ly = tgt["y"] - ry + pad
            tw = tgt["width"]
            th = tgt["height"]
            tx1, ty1 = lx - tw // 2, ly - th // 2
            tx2, ty2 = lx + tw // 2, ly + th // 2
            border_canvas.create_rectangle(tx1 - 2, ty1 - 2, tx2 + 2, ty2 + 2, outline="#0B1120", width=4)
            border_canvas.create_rectangle(tx1, ty1, tx2, ty2, outline=c3, width=2)

        # Position control bar right above the top border (or inside top if at screen edge)
        bx = max(vs_x + 8, min(rx + 12, vs_x + vs_w - bar_w - 8))
        by = ry - bar_h - 6 if (ry - bar_h - 6) >= (vs_y + 4) else (ry + 6)
        control_win.geometry(f"{bar_w}x{bar_h}+{bx}+{by}")
        bar_frame.config(highlightbackground=c3)
        dot_lbl.config(fg=c3 if pulse_on else c2)

    def _draw_virtual_cursor(cx: int, cy: int, ripple_r: float | None = None) -> None:
        cursor_win.geometry(f"{cur_size}x{cur_size}+{cx - cur_tip}+{cy - cur_tip}")
        cursor_canvas.delete("all")
        _, _, c2, c3 = _glow_palette(anim_state["color"])

        if ripple_r is not None and 2 <= ripple_r <= 34:
            cursor_canvas.create_oval(
                cur_tip - ripple_r,
                cur_tip - ripple_r,
                cur_tip + ripple_r,
                cur_tip + ripple_r,
                outline=c3,
                width=2,
            )

        # Distinct AI Virtual Pointer Polygon (glowing cyan/amber arrow)
        pts = [
            cur_tip, cur_tip,
            cur_tip, cur_tip + 22,
            cur_tip + 6, cur_tip + 17,
            cur_tip + 11, cur_tip + 26,
            cur_tip + 15, cur_tip + 24,
            cur_tip + 10, cur_tip + 15,
            cur_tip + 17, cur_tip + 14,
        ]
        cursor_canvas.create_polygon(pts, fill=c3, outline="#0B1120", width=2)

        # "AI" badge next to virtual pointer
        bx1, by1 = cur_tip + 18, cur_tip + 14
        cursor_canvas.create_rectangle(bx1, by1, bx1 + 26, by1 + 16, fill="#0B1120", outline=c2, width=1)
        cursor_canvas.create_text(bx1 + 13, by1 + 8, text="AI", fill="#F8FAFC", font=("Segoe UI", 8, "bold"))

    def _tick() -> None:
        now = time.time()
        st = _read_json_safe(HUD_STATE_FILE)
        if not st or st.get("status") == "closed" or now > float(st.get("expires_at", 0)):
            border_win.destroy()
            return

        if st.get("status") == "halted" and not halted_flag["halted"]:
            halted_flag["halted"] = True
            bar_frame.config(highlightbackground="#EF4444")
            status_lbl.config(text="⛔ 已打断 AI 接管", fg="#FCA5A5")
            btn_interrupt.config(text="已中止", bg="#7F1D1D", state="disabled")

        seq = int(st.get("seq", 0))
        if seq != anim_state["seq"]:
            anim_state["seq"] = seq
            anim_state["color"] = st.get("color", "#06B6D4")
            anim_state["region"] = st.get("region")
            anim_state["target"] = st.get("target")
            cur = st.get("cursor") or {}
            anim_state["from_x"] = int(cur.get("from_x", 0))
            anim_state["from_y"] = int(cur.get("from_y", 0))
            anim_state["to_x"] = int(cur.get("to_x", 0))
            anim_state["to_y"] = int(cur.get("to_y", 0))
            anim_state["glide_ms"] = max(0, int(cur.get("glide_ms", 160)))
            anim_state["click_ripple"] = bool(cur.get("click_ripple", True))
            anim_state["glide_start_t"] = time.monotonic()
            anim_state["ripple_start_t"] = 0.0

            short_lbl = str(st.get("label", "操作中"))[:20]
            if not halted_flag["halted"]:
                status_lbl.config(text=f"AI 正在接管 · {short_lbl}", fg="#E2E8F0")
            _draw_border_and_target(pulse_on=True)

        # Pulse border every 420ms
        mnow = time.monotonic()
        if mnow - anim_state["last_pulse_t"] >= 0.42:
            anim_state["last_pulse_t"] = mnow
            anim_state["pulse"] = 1 - anim_state["pulse"]
            _draw_border_and_target(pulse_on=bool(anim_state["pulse"]))

        # Animate virtual AI cursor
        glide_s = anim_state["glide_ms"] / 1000.0
        elapsed = mnow - anim_state["glide_start_t"]
        if glide_s > 0 and elapsed < glide_s:
            t = max(0.0, min(1.0, elapsed / glide_s))
            ease = 1.0 - (1.0 - t) ** 3
            cx = int(round(anim_state["from_x"] + (anim_state["to_x"] - anim_state["from_x"]) * ease))
            cy = int(round(anim_state["from_y"] + (anim_state["to_y"] - anim_state["from_y"]) * ease))
            _draw_virtual_cursor(cx, cy, ripple_r=None)
        else:
            ripple_r = None
            if anim_state["click_ripple"]:
                if anim_state["ripple_start_t"] == 0.0:
                    anim_state["ripple_start_t"] = mnow
                rep_el = mnow - anim_state["ripple_start_t"]
                if rep_el < 0.35:
                    ripple_r = 4.0 + (rep_el / 0.35) * 26.0
            _draw_virtual_cursor(anim_state["to_x"], anim_state["to_y"], ripple_r=ripple_r)

        border_win.after(16, _tick)

    border_win.after(10, _tick)
    try:
        border_win.mainloop()
    finally:
        try:
            HUD_PID_FILE.unlink(missing_ok=True)
        except Exception:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="DeskGlide Takeover HUD & Virtual AI Mouse Overlay")
    parser.add_argument("--daemon", action="store_true", help="Run persistent auto-expiring HUD overlay daemon")
    parser.add_argument("--x", type=int, default=0)
    parser.add_argument("--y", type=int, default=0)
    parser.add_argument("--width", type=int, default=56)
    parser.add_argument("--height", type=int, default=56)
    parser.add_argument("--label", default="DeskGlide")
    parser.add_argument("--duration-ms", type=int, default=1400)
    parser.add_argument("--color", default="#06B6D4")
    args = parser.parse_args()
    if args.daemon:
        _run_hud_daemon()
    else:
        show_hud_preview(
            args.x,
            args.y,
            label=args.label,
            width=args.width,
            height=args.height,
            duration_ms=args.duration_ms,
            color=args.color,
            wait=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

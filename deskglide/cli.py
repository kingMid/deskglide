"""
Command-Line Interface for DeskGlide (`python -m deskglide.cli ...` or `deskglide ...`).

Examples:
  python -m deskglide.cli windows
  python -m deskglide.cli snapshot --title "记事本"
  python -m deskglide.cli ocr --title "记事本"
  python -m deskglide.cli click --id 3
  python -m deskglide.cli click --id 3 --background
  python -m deskglide.cli type "你好，这是 DeskGlide 自动输入！" --id 2
  python -m deskglide.cli hud --x 600 --y 400 --label "点击确认按钮"
  python -m deskglide.cli safety --reset
  python -m deskglide.cli mcp
"""

from __future__ import annotations

import argparse
import json
import sys

from deskglide.controller import DeskGlideController
from deskglide.mcp_server import DeskGlideMCPServer


def _print_json(data: dict) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(prog="deskglide", description="DeskGlide: Interruptible Windows Computer-Use CLI & MCP Server")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # windows
    p_win = sub.add_parser("windows", help="List visible desktop windows")
    p_win.add_argument("--no-minimized", action="store_true", help="Exclude minimized windows")

    # focus
    p_foc = sub.add_parser("focus", help="Bring a window to the foreground")
    p_foc.add_argument("--hwnd", type=int)
    p_foc.add_argument("--title", default="")

    # snapshot
    p_snap = sub.add_parser("snapshot", help="Capture Set-of-Marks screenshot + UIA accessibility controls")
    p_snap.add_argument("--hwnd", type=int)
    p_snap.add_argument("--title", default="")
    p_snap.add_argument("--no-annotate", action="store_true")
    p_snap.add_argument("--max-elements", type=int, default=75)

    # ocr
    p_ocr = sub.add_parser("ocr", help="Run offline Windows Native OCR on a window or image")
    p_ocr.add_argument("--hwnd", type=int)
    p_ocr.add_argument("--title", default="")
    p_ocr.add_argument("--image", default="")

    # click
    p_clk = sub.add_parser("click", help="Click UI element by #id or (x, y)")
    p_clk.add_argument("--id", type=int, dest="element_id")
    p_clk.add_argument("--x", type=int)
    p_clk.add_argument("--y", type=int)
    p_clk.add_argument("--button", default="left", choices=["left", "right", "middle"])
    p_clk.add_argument("--clicks", type=int, default=1)
    p_clk.add_argument("--background", action="store_true", help="Invoke in background without moving cursor or stealing focus")
    p_clk.add_argument("--no-hud", action="store_true")
    p_clk.add_argument("--approve", default=None, help="Approval token for high-risk actions")

    # type
    p_typ = sub.add_parser("type", help="Type Unicode text into focused input or target #id / (x, y)")
    p_typ.add_argument("text")
    p_typ.add_argument("--id", type=int, dest="element_id")
    p_typ.add_argument("--x", type=int)
    p_typ.add_argument("--y", type=int)
    p_typ.add_argument("--enter", action="store_true")
    p_typ.add_argument("--background", action="store_true")
    p_typ.add_argument("--no-hud", action="store_true")
    p_typ.add_argument("--approve", default=None)

    # hotkey
    p_hk = sub.add_parser("hotkey", help="Send keyboard shortcut such as ctrl+s or alt+tab")
    p_hk.add_argument("keys")
    p_hk.add_argument("--approve", default=None)

    # scroll
    p_scr = sub.add_parser("scroll", help="Scroll mouse wheel (+up / -down)")
    p_scr.add_argument("delta", type=int)
    p_scr.add_argument("--horizontal", action="store_true")
    p_scr.add_argument("--x", type=int)
    p_scr.add_argument("--y", type=int)

    # hud
    p_hud = sub.add_parser("hud", help="Show click-through visual HUD highlight on screen")
    p_hud.add_argument("--id", type=int, dest="element_id")
    p_hud.add_argument("--x", type=int)
    p_hud.add_argument("--y", type=int)
    p_hud.add_argument("--label", default="DeskGlide Highlight")
    p_hud.add_argument("--duration-ms", type=int, default=1000)

    # safety
    p_saf = sub.add_parser("safety", help="Inspect or reset emergency takeover halt status")
    p_saf.add_argument("--reset", action="store_true")

    # mcp
    sub.add_parser("mcp", help="Run DeskGlide as a stdio MCP Server")

    args = parser.parse_args()
    if args.cmd == "mcp":
        DeskGlideMCPServer().serve_stdio()
        return 0

    ctrl = DeskGlideController(hud_enabled=True)
    if args.cmd == "windows":
        _print_json(ctrl.windows(include_minimized=not args.no_minimized))
    elif args.cmd == "focus":
        _print_json(ctrl.focus(hwnd=args.hwnd, title_query=args.title or None))
    elif args.cmd == "snapshot":
        _print_json(
            ctrl.snapshot(
                hwnd=args.hwnd,
                title_query=args.title or None,
                annotate=not args.no_annotate,
                max_elements=args.max_elements,
            )
        )
    elif args.cmd == "ocr":
        _print_json(ctrl.ocr(image_path=args.image or None, hwnd=args.hwnd, title_query=args.title or None))
    elif args.cmd == "click":
        _print_json(
            ctrl.click(
                element_id=args.element_id,
                x=args.x,
                y=args.y,
                button=args.button,
                clicks=args.clicks,
                background=args.background,
                show_hud=not args.no_hud,
                approval_token=args.approve,
            )
        )
    elif args.cmd == "type":
        _print_json(
            ctrl.type_text(
                text=args.text,
                element_id=args.element_id,
                x=args.x,
                y=args.y,
                press_enter=args.enter,
                background=args.background,
                show_hud=not args.no_hud,
                approval_token=args.approve,
            )
        )
    elif args.cmd == "hotkey":
        _print_json(ctrl.hotkey(keys=args.keys, approval_token=args.approve))
    elif args.cmd == "scroll":
        _print_json(ctrl.scroll(delta_clicks=args.delta, horizontal=args.horizontal, x=args.x, y=args.y))
    elif args.cmd == "hud":
        _print_json(
            ctrl.hud_highlight(
                element_id=args.element_id,
                x=args.x,
                y=args.y,
                label=args.label,
                duration_ms=args.duration_ms,
            )
        )
    elif args.cmd == "safety":
        _print_json(ctrl.safety_status(reset=args.reset))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

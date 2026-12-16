"""
Model Context Protocol (MCP) Server for DeskGlide (`stdio` JSON-RPC 2.0).

Supports BOTH standard newline-delimited JSON-RPC 2.0 messages (MCP 2024-11-05 / 2025-03-26 stdio spec)
AND `Content-Length:` header framing for broad compatibility across Antigravity, Claude Code, Codex, and Cursor.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
import sys
import traceback

from deskglide import __version__
from deskglide.controller import DeskGlideController


TOOLS_SCHEMA: list[dict] = [
    {
        "name": "deskglide_windows",
        "description": "List visible top-level Windows desktop windows with HWND, title, class, PID, foreground status, and screen coordinates.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_minimized": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "deskglide_focus_window",
        "description": "Restore (if minimized) and bring a target desktop window to the foreground by HWND or partial title match.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer", "description": "Exact Win32 HWND"},
                "title_query": {"type": "string", "description": "Case-insensitive substring of window title"},
            },
        },
    },
    {
        "name": "deskglide_snapshot",
        "description": "Capture a Set-of-Marks (SoM) desktop or window screenshot overlaid with numbered UI element badges (#1, #2, ...) and return the Windows UIA accessibility control list for reliable ID-based clicking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer", "description": "Optional target window HWND"},
                "title_query": {"type": "string", "description": "Optional window title substring"},
                "annotate": {"type": "boolean", "default": True, "description": "Overlay numbered #ID bounding boxes"},
                "max_elements": {"type": "integer", "default": 75},
                "include_image": {"type": "boolean", "default": True, "description": "Include base64 PNG image in MCP tool result"},
            },
        },
    },
    {
        "name": "deskglide_ocr",
        "description": "Run fast 100% offline Windows Native OCR (Chinese + English) on a window or screenshot, returning recognized text lines and exact word screen bounding boxes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {"type": "integer"},
                "title_query": {"type": "string"},
                "image_path": {"type": "string"},
            },
        },
    },
    {
        "name": "deskglide_click",
        "description": "Click a desktop UI element by `#element_id` (from deskglide_snapshot) or screen `(x, y)`. Shows a click-through HUD preview reticle by default. Set `background=true` to invoke via UIA/PostMessage without moving the user's mouse or stealing focus.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "element_id": {"type": "integer", "description": "Element #ID from latest deskglide_snapshot"},
                "x": {"type": "integer", "description": "Screen X coordinate"},
                "y": {"type": "integer", "description": "Screen Y coordinate"},
                "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
                "clicks": {"type": "integer", "default": 1},
                "background": {"type": "boolean", "default": False, "description": "Act in background without moving cursor or stealing focus"},
                "show_hud": {"type": "boolean", "default": True},
                "approval_token": {"type": "string", "description": "Pass token when confirming a high-risk action"},
            },
        },
    },
    {
        "name": "deskglide_type",
        "description": "Type full Unicode text (Chinese, English, symbols) into the focused control or a target `#element_id` / `(x, y)`. Set `background=true` to set value via UIA ValuePattern without stealing focus.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Text to type"},
                "element_id": {"type": "integer"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "press_enter": {"type": "boolean", "default": False},
                "background": {"type": "boolean", "default": False},
                "show_hud": {"type": "boolean", "default": True},
                "approval_token": {"type": "string"},
            },
            "required": ["text"],
        },
    },
    {
        "name": "deskglide_hotkey",
        "description": "Press a keyboard shortcut or key such as 'ctrl+s', 'ctrl+c', 'alt+tab', 'enter', 'esc', 'win+r'.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keys": {"type": "string"},
                "approval_token": {"type": "string"},
            },
            "required": ["keys"],
        },
    },
    {
        "name": "deskglide_scroll",
        "description": "Scroll mouse wheel (`delta_clicks > 0` scrolls up, `< 0` scrolls down).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "delta_clicks": {"type": "integer"},
                "horizontal": {"type": "boolean", "default": False},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
            },
            "required": ["delta_clicks"],
        },
    },
    {
        "name": "deskglide_hud_highlight",
        "description": "Display a non-blocking, click-through visual HUD highlight box & banner on the user's screen over `#element_id` or `(x, y)` to point out or preview UI elements.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "element_id": {"type": "integer"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "label": {"type": "string", "default": "DeskGlide Highlight"},
                "duration_ms": {"type": "integer", "default": 1000},
            },
        },
    },
    {
        "name": "deskglide_safety",
        "description": "Check DeskGlide's interruptible safety status (whether halted by Double-Esc or physical human mouse takeover) or reset the halt state after user confirmation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reset": {"type": "boolean", "default": False},
            },
        },
    },
]


class DeskGlideMCPServer:
    def __init__(self) -> None:
        self.ctrl = DeskGlideController(hud_enabled=True)
        self._use_content_length = False

    def handle_request(self, msg: dict) -> dict | None:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        # Notifications have no id and expect no response
        if req_id is None:
            return None

        try:
            if method == "initialize":
                client_proto = params.get("protocolVersion") or "2024-11-05"
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": client_proto,
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "deskglide", "version": __version__},
                    },
                }
            if method == "ping":
                return {"jsonrpc": "2.0", "id": req_id, "result": {}}
            if method == "tools/list":
                return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SCHEMA}}
            if method == "tools/call":
                tool_name = params.get("name", "")
                args = params.get("arguments") or {}
                content_blocks, is_err = self._dispatch_tool(tool_name, args)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": content_blocks,
                        "isError": is_err,
                    },
                }

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(exc), "data": traceback.format_exc()[-600:]},
            }

    def _dispatch_tool(self, name: str, args: dict) -> tuple[list[dict], bool]:
        try:
            if name == "deskglide_windows":
                res = self.ctrl.windows(include_minimized=bool(args.get("include_minimized", True)))
            elif name == "deskglide_focus_window":
                res = self.ctrl.focus(hwnd=args.get("hwnd"), title_query=args.get("title_query"))
            elif name == "deskglide_snapshot":
                include_img = bool(args.get("include_image", True))
                res = self.ctrl.snapshot(
                    hwnd=args.get("hwnd"),
                    title_query=args.get("title_query"),
                    annotate=bool(args.get("annotate", True)),
                    max_elements=int(args.get("max_elements", 75)),
                )
                blocks: list[dict] = [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}]
                if include_img:
                    img_path = Path(res["annotated_image_path"])
                    if img_path.is_file():
                        from PIL import Image

                        im = Image.open(img_path)
                        if im.width > 1440:
                            ratio = 1440.0 / im.width
                            im = im.resize((1440, int(im.height * ratio)))
                        buf = io.BytesIO()
                        im.save(buf, format="PNG", optimize=True)
                        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                        blocks.append({"type": "image", "data": b64, "mimeType": "image/png"})
                return blocks, False
            elif name == "deskglide_ocr":
                res = self.ctrl.ocr(
                    image_path=args.get("image_path"),
                    hwnd=args.get("hwnd"),
                    title_query=args.get("title_query"),
                )
            elif name == "deskglide_click":
                res = self.ctrl.click(
                    element_id=args.get("element_id"),
                    x=args.get("x"),
                    y=args.get("y"),
                    button=args.get("button", "left"),
                    clicks=int(args.get("clicks", 1)),
                    background=bool(args.get("background", False)),
                    show_hud=args.get("show_hud", True),
                    approval_token=args.get("approval_token"),
                )
            elif name == "deskglide_type":
                res = self.ctrl.type_text(
                    text=str(args["text"]),
                    element_id=args.get("element_id"),
                    x=args.get("x"),
                    y=args.get("y"),
                    press_enter=bool(args.get("press_enter", False)),
                    background=bool(args.get("background", False)),
                    show_hud=args.get("show_hud", True),
                    approval_token=args.get("approval_token"),
                )
            elif name == "deskglide_hotkey":
                res = self.ctrl.hotkey(keys=str(args["keys"]), approval_token=args.get("approval_token"))
            elif name == "deskglide_scroll":
                res = self.ctrl.scroll(
                    delta_clicks=int(args["delta_clicks"]),
                    horizontal=bool(args.get("horizontal", False)),
                    x=args.get("x"),
                    y=args.get("y"),
                )
            elif name == "deskglide_hud_highlight":
                res = self.ctrl.hud_highlight(
                    element_id=args.get("element_id"),
                    x=args.get("x"),
                    y=args.get("y"),
                    label=str(args.get("label", "DeskGlide Highlight")),
                    duration_ms=int(args.get("duration_ms", 1000)),
                )
            elif name == "deskglide_safety":
                res = self.ctrl.safety_status(reset=bool(args.get("reset", False)))
            else:
                return [{"type": "text", "text": f"Unknown tool: {name}"}], True

            return [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}], False
        except Exception as exc:
            err_payload = {"ok": False, "error": str(exc)}
            return [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False, indent=2)}], True

    def serve_stdio(self) -> None:
        stdin_bin = sys.stdin.buffer
        stdout_bin = sys.stdout.buffer

        while True:
            line = stdin_bin.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue

            if stripped.lower().startswith(b"content-length:"):
                self._use_content_length = True
                length = int(stripped.split(b":", 1)[1].strip())
                # Consume remaining headers until blank line
                while True:
                    hdr = stdin_bin.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                body = stdin_bin.read(length)
                msg = json.loads(body.decode("utf-8"))
            else:
                msg = json.loads(stripped.decode("utf-8"))

            resp = self.handle_request(msg)
            if resp is not None:
                out_bytes = json.dumps(resp, ensure_ascii=False).encode("utf-8")
                if self._use_content_length:
                    header = f"Content-Length: {len(out_bytes)}\r\n\r\n".encode("ascii")
                    stdout_bin.write(header + out_bytes)
                else:
                    stdout_bin.write(out_bytes + b"\n")
                stdout_bin.flush()


def main() -> int:
    server = DeskGlideMCPServer()
    server.serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

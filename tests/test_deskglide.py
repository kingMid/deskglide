"""
Automated unit + live Windows GUI integration tests for DeskGlide.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time
import unittest

from deskglide.controller import DeskGlideController
from deskglide.hud import HUD_STATE_FILE, _trip_interrupt_button_halt, stop_hud
from deskglide.mcp_server import DeskGlideMCPServer
from deskglide.safety import HumanTakeoverError, SafetyGuard, assess_action_risk
from deskglide.win32_core import get_cursor_pos, move_cursor_instant


class TestDeskGlideSafetyAndMCP(unittest.TestCase):
    def setUp(self) -> None:
        self.guard = SafetyGuard()
        self.guard.reset_halt()

    def tearDown(self) -> None:
        self.guard.reset_halt()

    def test_risk_assessment_tiers(self) -> None:
        low = assess_action_risk("snapshot")
        self.assertEqual(low.level, "low")

        med = assess_action_risk("click", window_title="Untitled - Notepad", target_label="#1 File")
        self.assertEqual(med.level, "medium")

        high_hk = assess_action_risk("hotkey", hotkey="Alt+F4")
        self.assertEqual(high_hk.level, "high")
        self.assertTrue(high_hk.approval_token and high_hk.approval_token.startswith("approve_"))

        high_cmd = assess_action_risk("type", text_input="rm -rf /important")
        self.assertEqual(high_cmd.level, "high")

        high_win = assess_action_risk("click", window_title="支付宝 支付确认", target_label="确认付款")
        self.assertEqual(high_win.level, "high")

    def test_emergency_halt_blocks_actions_until_reset(self) -> None:
        self.guard.trip_halt("double_esc", "Simulated Double-Esc")
        with self.assertRaises(HumanTakeoverError):
            self.guard.ensure_not_halted()

        self.guard.reset_halt()
        self.guard.ensure_not_halted()  # Should not raise

    def test_mcp_protocol_lifecycle_and_approval_gate(self) -> None:
        srv = DeskGlideMCPServer()
        srv.ctrl.safety_status(reset=True)

        init_resp = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26"},
            }
        )
        self.assertIsNotNone(init_resp)
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "deskglide")

        tools_resp = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertIn("deskglide_snapshot", tool_names)
        self.assertIn("deskglide_click", tool_names)
        self.assertIn("deskglide_ocr", tool_names)

        # High-risk hotkey without token must return requires_approval=True without executing
        call_resp = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "deskglide_hotkey", "arguments": {"keys": "alt+f4"}},
            }
        )
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["requires_approval"])
        self.assertTrue(payload["approval_token"].startswith("approve_"))

    def test_interrupt_button_halts_virtual_glide(self) -> None:
        _trip_interrupt_button_halt()
        st = self.guard.get_status()
        self.assertTrue(st["halted"])
        self.assertEqual(st["reason"], "user_interrupt_button")
        with self.assertRaises(HumanTakeoverError):
            self.guard.wait_and_check_takeover(100)
        self.guard.reset_halt()


class TestDeskGlideLiveWindowsGUI(unittest.TestCase):
    """Spawns a real desktop GUI target window and tests live snapshot, UIA tree, OCR, HUD, and interaction."""

    def test_live_gui_snapshot_ocr_and_interaction(self) -> None:
        state_out = Path(__file__).resolve().parent / "_gui_probe_result.json"
        state_out.unlink(missing_ok=True)

        gui_script = f"""
import ctypes, json, tkinter as tk
try:
    ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

root = tk.Tk()
root.title("DeskGlide Live Target")
root.geometry("460x260+180+180")
root.attributes("-topmost", True)

lbl = tk.Label(root, text="DeskGlide 智能桌面操控测试 2026", font=("Microsoft YaHei UI", 15, "bold"))
lbl.pack(pady=14)

entry = tk.Entry(root, font=("Microsoft YaHei UI", 12), width=30)
entry.pack(pady=8)
entry.focus_set()

clicked = {{"count": 0}}
def on_btn():
    clicked["count"] += 1
    with open(r"{str(state_out)}", "w", encoding="utf-8") as f:
        json.dump({{"clicks": clicked["count"], "text": entry.get()}}, f, ensure_ascii=False)

btn = tk.Button(root, text="确认执行 Execute", font=("Microsoft YaHei UI", 12, "bold"), command=on_btn)
btn.pack(pady=12)

root.after(9500, root.destroy)
root.mainloop()
"""
        proc = subprocess.Popen([sys.executable, "-c", gui_script])
        try:
            ctrl = DeskGlideController(hud_enabled=True)
            ctrl.safety_status(reset=True)

            # Wait for window to appear
            win = None
            for _ in range(25):
                wins = ctrl.windows()["windows"]
                matches = [w for w in wins if "DeskGlide Live Target" in w["title"]]
                if matches:
                    win = matches[0]
                    break
                time.sleep(0.2)

            self.assertIsNotNone(win, "Live target GUI window did not appear in deskglide_windows")
            time.sleep(0.4)

            # 1. Capture Set-of-Marks snapshot
            snap = ctrl.snapshot(hwnd=win["hwnd"], annotate=True)
            self.assertTrue(Path(snap["raw_image_path"]).is_file())
            self.assertTrue(Path(snap["annotated_image_path"]).is_file())

            # 2. Run offline Windows Native OCR on the live window
            ocr_res = ctrl.ocr(image_path=snap["raw_image_path"])
            ocr_text = ocr_res["full_text"].replace(" ", "")
            self.assertTrue(
                "DeskGlide" in ocr_res["full_text"] or "2026" in ocr_text or "Execute" in ocr_res["full_text"],
                f"Unexpected OCR output: {ocr_res['full_text']!r}",
            )

            # 3. Focus window, type Chinese + English into Entry, and click the Execute button via OCR/window coords
            ctrl.focus(hwnd=win["hwnd"])
            wr = win["rect"]
            # Entry is centered horizontally around y + 115; Button around y + 175
            entry_x = wr["x"] + wr["width"] // 2
            entry_y = wr["y"] + 122
            ctrl.type_text("Hello 桌面滑翔!", x=entry_x, y=entry_y, show_hud=True)

            # Locate "Execute" or "确认" button from OCR word coordinates if present, else fallback
            btn_x = wr["x"] + wr["width"] // 2
            btn_y = wr["y"] + 185
            for line in ocr_res.get("lines", []):
                for word in line.get("words", []):
                    if "Execute" in word["text"] or "确认" in word["text"]:
                        sr = word["screen_rect"]
                        btn_x = win["rect"]["x"] + sr["x"] + sr["width"] // 2
                        btn_y = win["rect"]["y"] + sr["y"] + sr["height"] // 2
                        break

            # Place user's physical cursor away from the target window and verify virtual mouse preserves it
            user_orig = (60, 60)
            move_cursor_instant(*user_orig)
            time.sleep(0.05)

            ctrl.click(x=btn_x, y=btn_y, show_hud=True)
            time.sleep(0.35)

            after_pos = get_cursor_pos()
            self.assertLessEqual(abs(after_pos[0] - user_orig[0]), 2)
            self.assertLessEqual(abs(after_pos[1] - user_orig[1]), 2)

            self.assertTrue(HUD_STATE_FILE.is_file(), "HUD takeover state file was not written")
            hud_state = json.loads(HUD_STATE_FILE.read_text(encoding="utf-8"))
            self.assertEqual(hud_state["status"], "active")
            self.assertIn("region", hud_state)
            self.assertGreater(hud_state["region"]["width"], 100)

            self.assertTrue(state_out.is_file(), "Target GUI button click did not trigger callback!")
            recorded = json.loads(state_out.read_text(encoding="utf-8"))
            self.assertGreaterEqual(recorded["clicks"], 1)
            self.assertIn("桌面滑翔", recorded["text"])
        finally:
            stop_hud()
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
            state_out.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()

"""
Interruptible Safety Engine inspired by Skydive & Valen-Team/open-skydive:
1. Double-Esc emergency kill switch (pressing `Esc` twice within 650ms immediately trips halt state).
2. Physical mouse takeover detection (if the human pulls the physical cursor > 55px away during a glide,
   DeskGlide yields control immediately and trips halt state).
3. Risk-tier evaluation & two-step approval token gate for high-risk actions (destructive commands,
   system shutdown, payment/credential window titles, Alt+F4 on unsaved work).
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import threading
import time

from deskglide.win32_core import VK_MAP, get_cursor_pos, is_key_pressed

STATE_DIR = Path.home() / ".deskglide"
SAFETY_FILE = STATE_DIR / "safety_state.json"

HIGH_RISK_TEXT_PATTERNS = [
    r"\brm\s+-rf\b",
    r"\bformat\s+[a-z]:",
    r"\bdel\s+/[fsq]",
    r"\bRemove-Item\b.*-Recurse",
    r"\bshutdown\b",
    r"\breg\s+delete\b",
    r"\bdrop\s+table\b",
    r"\bgit\s+push\s+--force\b",
]

HIGH_RISK_WINDOW_KEYWORDS = [
    "password",
    "密码",
    "支付",
    "付款",
    "checkout",
    "payment",
    "bank",
    "uac",
    "凭据",
    "credential",
]

HIGH_RISK_HOTKEYS = {
    "alt+f4",
    "ctrl+alt+delete",
    "ctrl+alt+del",
    "ctrl+shift+del",
}


class HumanTakeoverError(RuntimeError):
    """Raised when the human user overrides DeskGlide via physical mouse movement or Double-Esc."""


@dataclass
class RiskAssessment:
    level: str  # "low" | "medium" | "high"
    reason: str
    approval_token: str | None = None


class SafetyGuard:
    """Monitors physical user takeover and persists emergency halt state across CLI / MCP calls."""

    def __init__(self, mouse_override_px: int = 60, double_esc_window_s: float = 0.65) -> None:
        self.mouse_override_px = mouse_override_px
        self.double_esc_window_s = double_esc_window_s
        self._lock = threading.Lock()
        self._expected_pos: tuple[int, int] | None = None
        self._esc_timestamps: list[float] = []
        self._was_esc_down = False
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None

    def start_background_watcher(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._watch_loop, name="deskglide-safety", daemon=True)
        self._thread.start()

    def stop_background_watcher(self) -> None:
        self._stop_evt.set()

    def _watch_loop(self) -> None:
        vk_esc = VK_MAP["esc"]
        while not self._stop_evt.is_set():
            try:
                esc_down = is_key_pressed(vk_esc)
                if esc_down and not self._was_esc_down:
                    now = time.monotonic()
                    self._esc_timestamps = [t for t in self._esc_timestamps if now - t <= self.double_esc_window_s]
                    self._esc_timestamps.append(now)
                    if len(self._esc_timestamps) >= 2:
                        self.trip_halt("double_esc", "检测到连续两次按下 Esc，已触发紧急接管停机。")
                        self._esc_timestamps.clear()
                self._was_esc_down = esc_down
            except Exception:
                pass
            time.sleep(0.025)

    def get_status(self) -> dict:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        if not SAFETY_FILE.is_file():
            return {"halted": False, "reason": None, "message": "ok", "updated_at": None}
        try:
            return json.loads(SAFETY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {"halted": False, "reason": None, "message": "ok", "updated_at": None}

    def trip_halt(self, reason: str, message: str) -> dict:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        state = {
            "halted": True,
            "reason": reason,
            "message": message,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        SAFETY_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        return state

    def reset_halt(self) -> dict:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        state = {
            "halted": False,
            "reason": None,
            "message": "Safety halt cleared; DeskGlide is ready.",
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        SAFETY_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        return state

    def ensure_not_halted(self) -> None:
        st = self.get_status()
        if st.get("halted"):
            raise HumanTakeoverError(
                f"DeskGlide 当前处于人工接管停机状态 ({st.get('reason')}): {st.get('message')} "
                "如需恢复操控，请先调用 safety_reset / `deskglide safety --reset`。"
            )

    def make_glide_step_hook(self):
        """
        Returns a callback invoked during cursor glide:
        1) Checks if Esc was double-tapped or safety halted;
        2) Checks if actual cursor position diverged > threshold from previous commanded step
           (meaning the human physically grabbed the mouse!).
        """
        self._expected_pos = None

        def _hook(commanded_x: int, commanded_y: int) -> None:
            self.ensure_not_halted()
            actual_x, actual_y = get_cursor_pos()
            if self._expected_pos is not None:
                # Before we moved to commanded_x/y, check if human yanked cursor far from current trajectory
                dist = ((actual_x - commanded_x) ** 2 + (actual_y - commanded_y) ** 2) ** 0.5
                if dist > self.mouse_override_px:
                    self.trip_halt(
                        "human_mouse_takeover",
                        f"检测到用户物理移动鼠标接管控制权（偏移 {dist:.0f}px），已自动中止自动化操作。",
                    )
                    raise HumanTakeoverError("Human mouse takeover detected; automation aborted immediately.")
            self._expected_pos = (commanded_x, commanded_y)

        return _hook

    def wait_and_check_takeover(
        self,
        duration_ms: int,
        expected_user_pos: tuple[int, int] | None = None,
        step_interval_ms: int = 16,
    ) -> None:
        """
        Waits during a virtual AI cursor glide while checking:
        1) Whether Double-Esc or the HUD interrupt button tripped halt state;
        2) Whether the human moved their physical mouse > threshold away from expected_user_pos.
        """
        self.ensure_not_halted()
        if duration_ms <= 0:
            return
        deadline = time.monotonic() + (duration_ms / 1000.0)
        interval_s = max(0.008, step_interval_ms / 1000.0)
        while True:
            self.ensure_not_halted()
            if expected_user_pos is not None:
                actual_x, actual_y = get_cursor_pos()
                dist = ((actual_x - expected_user_pos[0]) ** 2 + (actual_y - expected_user_pos[1]) ** 2) ** 0.5
                if dist > self.mouse_override_px:
                    self.trip_halt(
                        "human_mouse_takeover",
                        f"检测到用户物理移动鼠标接管控制权（偏移 {dist:.0f}px），已自动中止自动化操作。",
                    )
                    raise HumanTakeoverError("Human mouse takeover detected; automation aborted immediately.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(interval_s, remaining))


def assess_action_risk(
    action_type: str,
    window_title: str = "",
    target_label: str = "",
    text_input: str = "",
    hotkey: str = "",
) -> RiskAssessment:
    """Evaluates risk tier ('low', 'medium', 'high') and generates deterministic approval token when 'high'."""
    act = action_type.lower()
    if act in ("snapshot", "ocr", "windows", "hud", "safety"):
        return RiskAssessment(level="low", reason="Read-only inspection or visual preview")

    norm_hotkey = "+".join(p.strip().lower() for p in hotkey.replace("-", "+").split("+") if p.strip())
    reasons: list[str] = []

    if norm_hotkey in HIGH_RISK_HOTKEYS:
        reasons.append(f"高风险快捷键 ({norm_hotkey})")

    for pat in HIGH_RISK_TEXT_PATTERNS:
        if re.search(pat, text_input, flags=re.IGNORECASE):
            reasons.append(f"输入包含潜在高危指令 ({pat})")
            break

    combined_ctx = f"{window_title} {target_label}".lower()
    for kw in HIGH_RISK_WINDOW_KEYWORDS:
        if kw in combined_ctx:
            reasons.append(f"目标窗口或控件涉及敏感场景 ({kw})")
            break

    if reasons:
        sig_payload = f"{act}|{window_title}|{target_label}|{text_input}|{norm_hotkey}"
        token = "approve_" + hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()[:12]
        return RiskAssessment(level="high", reason="；".join(reasons), approval_token=token)

    return RiskAssessment(level="medium", reason="Standard desktop GUI interaction")

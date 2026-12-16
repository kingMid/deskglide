"""
Unified DeskGlide Controller combining:
- SafetyGuard (Double-Esc & physical mouse override detection)
- RiskAssessment & Approval Token gate
- Visual HUD Preview overlay
- Foreground smooth glide actions & Background non-intrusive UIA / PostMessage actions
"""

from __future__ import annotations

from pathlib import Path

from deskglide.hud import show_hud_preview, stop_hud
from deskglide.perception import (
    capture_set_of_marks_snapshot,
    load_cached_element,
    run_local_windows_ocr,
    uia_background_action,
)
from deskglide.safety import SafetyGuard, assess_action_risk
from deskglide.win32_core import (
    background_post_click,
    find_window,
    focus_window,
    get_cursor_pos,
    get_virtual_screen_bounds,
    get_window_from_point,
    get_window_rect,
    list_windows,
    mouse_click,
    mouse_scroll,
    press_hotkey,
    type_unicode_text,
)


class DeskGlideController:
    def __init__(self, hud_enabled: bool = True) -> None:
        self.hud_enabled = hud_enabled
        self.safety = SafetyGuard()
        self.safety.start_background_watcher()
        self._virtual_cursor_pos: tuple[int, int] | None = None
        self._active_region: dict[str, int] | None = None
        self._active_hwnd: int | None = None

    def windows(self, include_minimized: bool = True) -> dict:
        wins = list_windows(include_minimized=include_minimized)
        return {
            "screen": get_virtual_screen_bounds(),
            "cursor": dict(zip(("x", "y"), get_cursor_pos())),
            "window_count": len(wins),
            "windows": wins,
        }

    def focus(self, hwnd: int | None = None, title_query: str | None = None) -> dict:
        self.safety.ensure_not_halted()
        win = focus_window(hwnd=hwnd, title_query=title_query)
        self._active_hwnd = int(win["hwnd"])
        rect = get_window_rect(self._active_hwnd) or win.get("rect")
        if rect:
            self._active_region = rect
            if self.hud_enabled:
                cx = rect["x"] + rect["width"] // 2
                cy = rect["y"] + rect["height"] // 2
                from_x, from_y = self._virtual_cursor_pos or (rect["x"] + 28, rect["y"] + 28)
                self._virtual_cursor_pos = (cx, cy)
                show_hud_preview(
                    cx,
                    cy,
                    label=f"聚焦窗口: {win.get('title', '')[:24]}",
                    width=40,
                    height=40,
                    region=rect,
                    from_x=from_x,
                    from_y=from_y,
                    glide_ms=120,
                    click_ripple=False,
                )
        return {"ok": True, "window": win}

    def snapshot(
        self,
        hwnd: int | None = None,
        title_query: str | None = None,
        annotate: bool = True,
        max_elements: int = 75,
    ) -> dict:
        return capture_set_of_marks_snapshot(
            hwnd=hwnd,
            title_query=title_query,
            annotate=annotate,
            max_elements=max_elements,
        )

    def ocr(
        self,
        image_path: str | None = None,
        hwnd: int | None = None,
        title_query: str | None = None,
    ) -> dict:
        img_p = Path(image_path) if image_path else None
        return run_local_windows_ocr(image_path=img_p, hwnd=hwnd, title_query=title_query)

    def _resolve_target(
        self,
        element_id: int | None,
        x: int | None,
        y: int | None,
    ) -> tuple[int, int, int, int, str, int | None]:
        """Returns (tx, ty, w, h, label, hwnd)."""
        if element_id is not None:
            el = load_cached_element(element_id)
            tx = int(el["center"]["x"])
            ty = int(el["center"]["y"])
            w = max(32, int(el["rect"]["width"]))
            h = max(32, int(el["rect"]["height"]))
            name = el.get("name") or el.get("automation_id") or el["control_type"]
            return tx, ty, w, h, f"#{element_id} {name}", int(el["hwnd"])
        if x is not None and y is not None:
            return int(x), int(y), 52, 52, f"({x}, {y})", None
        cx, cy = get_cursor_pos()
        return cx, cy, 52, 52, f"Cursor ({cx}, {cy})", None

    def _resolve_region(
        self,
        target_hwnd: int | None,
        tx: int | None,
        ty: int | None,
        w: int = 56,
        h: int = 56,
    ) -> tuple[dict[str, int], str]:
        """Determines the active operating region (window rect or padded area) and its title."""
        win_title = ""
        rect: dict[str, int] | None = None

        if target_hwnd is not None:
            rect = get_window_rect(target_hwnd)
            win = find_window(hwnd=target_hwnd)
            if win:
                win_title = win.get("title", "")
                if rect is None:
                    rect = win.get("rect")
            self._active_hwnd = target_hwnd
        elif tx is not None and ty is not None:
            win = get_window_from_point(tx, ty)
            if win:
                win_title = win.get("title", "")
                rect = win.get("rect")
                if win.get("hwnd"):
                    self._active_hwnd = int(win["hwnd"])
        elif self._active_region is not None:
            rect = dict(self._active_region)

        if rect is None:
            vs = get_virtual_screen_bounds()
            cx = tx if tx is not None else (vs["x"] + vs["width"] // 2)
            cy = ty if ty is not None else (vs["y"] + vs["height"] // 2)
            rw = max(380, w + 180)
            rh = max(260, h + 160)
            rect = {
                "x": max(vs["x"], min(cx - rw // 2, vs["x"] + vs["width"] - rw)),
                "y": max(vs["y"], min(cy - rh // 2, vs["y"] + vs["height"] - rh)),
                "width": rw,
                "height": rh,
            }

        self._active_region = dict(rect)
        return rect, win_title

    def click(
        self,
        element_id: int | None = None,
        x: int | None = None,
        y: int | None = None,
        button: str = "left",
        clicks: int = 1,
        background: bool = False,
        show_hud: bool | None = None,
        approval_token: str | None = None,
    ) -> dict:
        self.safety.ensure_not_halted()
        tx, ty, w, h, label, target_hwnd = self._resolve_target(element_id, x, y)
        region, win_title = self._resolve_region(target_hwnd, tx, ty, w, h)

        from_x, from_y = self._virtual_cursor_pos or (region["x"] + 28, region["y"] + 28)

        risk = assess_action_risk("click", window_title=win_title, target_label=label)
        if risk.level == "high" and approval_token != risk.approval_token:
            if self.hud_enabled if show_hud is None else show_hud:
                show_hud_preview(
                    tx,
                    ty,
                    label=f"待确认点击: {label}",
                    width=w,
                    height=h,
                    color="#EF4444",
                    duration_ms=1500,
                    region=region,
                    from_x=from_x,
                    from_y=from_y,
                    click_ripple=False,
                )
            return {
                "ok": False,
                "requires_approval": True,
                "risk_level": risk.level,
                "reason": risk.reason,
                "approval_token": risk.approval_token,
                "preview": {"action": "click", "target": label, "x": tx, "y": ty, "window": win_title, "region": region},
            }

        use_hud = self.hud_enabled if show_hud is None else show_hud
        glide_ms = 140
        if use_hud:
            show_hud_preview(
                tx,
                ty,
                label=f"{'后台' if background else '点击'} {label}",
                width=w,
                height=h,
                region=region,
                from_x=from_x,
                from_y=from_y,
                glide_ms=glide_ms,
                click_ripple=True,
            )
        self._virtual_cursor_pos = (tx, ty)

        if background:
            # Prefer UIA InvokePattern first; fall back to Win32 PostMessageW
            uia_res = uia_background_action(tx, ty, action="invoke")
            if uia_res.get("ok"):
                return {
                    "ok": True,
                    "mode": "background_uia",
                    "target": label,
                    "x": tx,
                    "y": ty,
                    "region": region,
                    "detail": uia_res,
                }
            if target_hwnd is None:
                raise ValueError("后台 PostMessage 点击需要提供 element_id 或目标窗口 HWND。")
            pm_res = background_post_click(target_hwnd, tx, ty, button=button)
            return {
                "ok": True,
                "mode": "background_postmessage",
                "target": label,
                "region": region,
                "detail": pm_res,
                "uia_fallback_reason": uia_res.get("error"),
            }

        user_pos = get_cursor_pos()
        self.safety.wait_and_check_takeover(glide_ms, expected_user_pos=user_pos)
        ax, ay = mouse_click(x=tx, y=ty, button=button, clicks=clicks, glide_ms=0, restore_cursor=True)
        return {
            "ok": True,
            "mode": "virtual_mouse_click",
            "target": label,
            "x": ax,
            "y": ay,
            "button": button,
            "clicks": clicks,
            "region": region,
            "user_cursor_preserved": True,
        }

    def type_text(
        self,
        text: str,
        element_id: int | None = None,
        x: int | None = None,
        y: int | None = None,
        press_enter: bool = False,
        background: bool = False,
        show_hud: bool | None = None,
        approval_token: str | None = None,
    ) -> dict:
        self.safety.ensure_not_halted()
        win_title = ""
        label = "当前焦点输入框"
        tx, ty, w, h, target_hwnd = None, None, 56, 44, None

        if element_id is not None or (x is not None and y is not None):
            tx, ty, w, h, label, target_hwnd = self._resolve_target(element_id, x, y)
            region, win_title = self._resolve_region(target_hwnd, tx, ty, w, h)
        else:
            region, win_title = self._resolve_region(self._active_hwnd, None, None, w, h)

        risk = assess_action_risk("type", window_title=win_title, target_label=label, text_input=text)
        if risk.level == "high" and approval_token != risk.approval_token:
            return {
                "ok": False,
                "requires_approval": True,
                "risk_level": risk.level,
                "reason": risk.reason,
                "approval_token": risk.approval_token,
                "preview": {"action": "type", "target": label, "text_preview": text[:80]},
            }

        use_hud = self.hud_enabled if show_hud is None else show_hud
        if tx is not None and ty is not None:
            from_x, from_y = self._virtual_cursor_pos or (region["x"] + 28, region["y"] + 28)
            glide_ms = 120
            if use_hud:
                show_hud_preview(
                    tx,
                    ty,
                    label=f"输入: {text[:18]}",
                    width=w,
                    height=h,
                    color="#06B6D4",
                    region=region,
                    from_x=from_x,
                    from_y=from_y,
                    glide_ms=glide_ms,
                    click_ripple=True,
                )
            self._virtual_cursor_pos = (tx, ty)
            if background:
                uia_res = uia_background_action(tx, ty, action="set_value", value_text=text)
                return {"ok": bool(uia_res.get("ok")), "mode": "background_uia_value", "target": label, "region": region, "detail": uia_res}
            user_pos = get_cursor_pos()
            self.safety.wait_and_check_takeover(glide_ms, expected_user_pos=user_pos)
            mouse_click(x=tx, y=ty, button="left", clicks=1, glide_ms=0, restore_cursor=True)
        elif use_hud:
            cx, cy = self._virtual_cursor_pos or (region["x"] + region["width"] // 2, region["y"] + region["height"] // 2)
            show_hud_preview(
                cx,
                cy,
                label=f"输入: {text[:18]}",
                width=w,
                height=h,
                color="#06B6D4",
                region=region,
                from_x=cx,
                from_y=cy,
                glide_ms=0,
                click_ripple=False,
            )

        self.safety.ensure_not_halted()
        typed_units = type_unicode_text(text, press_enter=press_enter)
        return {
            "ok": True,
            "mode": "foreground_unicode",
            "target": label,
            "chars_typed": len(text),
            "utf16_units": typed_units,
            "pressed_enter": press_enter,
            "region": region,
        }

    def hotkey(self, keys: str, approval_token: str | None = None) -> dict:
        self.safety.ensure_not_halted()
        risk = assess_action_risk("hotkey", hotkey=keys)
        if risk.level == "high" and approval_token != risk.approval_token:
            return {
                "ok": False,
                "requires_approval": True,
                "risk_level": risk.level,
                "reason": risk.reason,
                "approval_token": risk.approval_token,
                "preview": {"action": "hotkey", "keys": keys},
            }
        parts = press_hotkey(keys)
        return {"ok": True, "keys": "+".join(parts)}

    def scroll(self, delta_clicks: int, horizontal: bool = False, x: int | None = None, y: int | None = None) -> dict:
        self.safety.ensure_not_halted()
        tx, ty = x, y
        region, _ = self._resolve_region(self._active_hwnd, tx, ty)
        if tx is None or ty is None:
            tx = self._virtual_cursor_pos[0] if self._virtual_cursor_pos else (region["x"] + region["width"] // 2)
            ty = self._virtual_cursor_pos[1] if self._virtual_cursor_pos else (region["y"] + region["height"] // 2)
        from_x, from_y = self._virtual_cursor_pos or (tx, ty)
        if self.hud_enabled:
            show_hud_preview(
                tx,
                ty,
                label=f"滚动 {'水平' if horizontal else '垂直'} {delta_clicks}",
                width=44,
                height=44,
                region=region,
                from_x=from_x,
                from_y=from_y,
                glide_ms=90,
                click_ripple=False,
            )
        self._virtual_cursor_pos = (tx, ty)
        user_pos = get_cursor_pos()
        self.safety.wait_and_check_takeover(90, expected_user_pos=user_pos)
        mouse_scroll(delta_clicks=delta_clicks, horizontal=horizontal, x=tx, y=ty, restore_cursor=True)
        return {"ok": True, "delta_clicks": delta_clicks, "horizontal": horizontal, "x": tx, "y": ty, "region": region}

    def hud_highlight(
        self,
        element_id: int | None = None,
        x: int | None = None,
        y: int | None = None,
        label: str = "DeskGlide Highlight",
        duration_ms: int = 1200,
    ) -> dict:
        tx, ty, w, h, resolved_label, target_hwnd = self._resolve_target(element_id, x, y)
        region, _ = self._resolve_region(target_hwnd, tx, ty, w, h)
        from_x, from_y = self._virtual_cursor_pos or (region["x"] + 28, region["y"] + 28)
        self._virtual_cursor_pos = (tx, ty)
        display = label if label != "DeskGlide Highlight" else resolved_label
        show_hud_preview(
            tx,
            ty,
            label=display,
            width=w,
            height=h,
            duration_ms=duration_ms,
            region=region,
            from_x=from_x,
            from_y=from_y,
        )
        return {"ok": True, "x": tx, "y": ty, "width": w, "height": h, "region": region, "label": display}

    def safety_status(self, reset: bool = False) -> dict:
        if reset:
            stop_hud()
            return self.safety.reset_halt()
        return self.safety.get_status()

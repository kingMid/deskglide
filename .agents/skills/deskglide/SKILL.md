---
name: deskglide
description: >-
  Interruptible Windows Computer-Use desktop GUI controller (inspired by Skydive / Open Skydive).
  Use when controlling native Windows desktop apps, inspecting UIA accessibility trees, capturing
  Set-of-Marks numbered screenshots, running local Windows OCR, showing on-screen click-through HUD
  previews, or clicking/typing into foreground or background windows via MCP (`deskglide_*`) or CLI.
---

# DeskGlide — Windows Computer-Use Guide

Prefer programmatic paths (filesystem, git, HTTP, existing CLIs) whenever they can solve a task directly.
When a native Windows desktop application requires GUI inspection or interaction, use **DeskGlide**:

## 1. MCP Tools (when mounted via `mcp_config.json`)
- `deskglide_windows`: List top-level desktop windows with HWND, title, PID, and coordinates.
- `deskglide_snapshot`: Capture a Set-of-Marks screenshot with `#1`, `#2`, ... badges + UIA controls.
- `deskglide_ocr`: Fast 100% offline Windows Native OCR (Chinese + English) with word bounding boxes.
- `deskglide_click`: Click by `element_id` (`#id` from snapshot) or `(x, y)` with click-through HUD preview, or `background=true` for zero-focus-steal background UIA/PostMessage click.
- `deskglide_type`: Type Unicode text (Chinese/English) into focused input or `element_id` (`background=true` supported via UIA `ValuePattern`).
- `deskglide_hotkey` / `deskglide_scroll` / `deskglide_focus_window` / `deskglide_hud_highlight`
- `deskglide_safety`: Check or reset emergency halt triggered by Double-`Esc` or physical mouse takeover.

## 2. CLI Fallback (works in any shell session immediately)
```powershell
python -m deskglide.cli windows
python -m deskglide.cli snapshot --title "记事本"
python -m deskglide.cli click --id 1 --background
python -m deskglide.cli type "你好 DeskGlide" --id 2
python -m deskglide.cli ocr --title "记事本"
python -m deskglide.cli hud --x 600 --y 400 --label "Target Preview"
python -m deskglide.cli safety --reset
```

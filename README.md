# DeskGlide ⚡

**Interruptible Windows Computer-Use MCP Server & CLI for AI Coding Agents**  
*(Inspired by OpenAI Skydive, `Valen-Team/open-skydive`, and background UIA automation)*

**DeskGlide** gives AI coding agents (**Google Antigravity**, **Claude Code**, **Codex**, **Cursor**) native "hands and eyes" on Windows 10/11 — combining **Windows UI Automation (UIA)**, **Set-of-Marks (`#1`, `#2`, ...) visual snapshots**, **100% offline Windows Native OCR**, **click-through on-screen HUD target previews**, **non-intrusive background clicking**, and **instant human mouse/Esc takeover**.

---

## ✨ Key Capabilities

1. **Dual Agent Interface (`MCP Server` + `CLI`)**
   - Standard JSON-RPC 2.0 `stdio` MCP Server (supports both newline-delimited JSON and `Content-Length` framing) + ergonomic `deskglide` CLI.
2. **Hybrid Zero-Cloud Desktop Perception**
   - **Windows UIA Accessibility Tree**: Extracts real interactive controls (`Button`, `Edit`, `ComboBox`, `MenuItem`, `TabItem`, etc.), exact DPI-aware coordinates, and supported background patterns (`Invoke`, `Value`, `Toggle`).
   - **Set-of-Marks (SoM) Annotated Screenshots**: Overlays crisp color-coded `#ID` tags onto screenshots so vision models click by `#element_id` instead of guessing raw pixels.
   - **100% Offline Windows Native OCR (`Windows.Media.Ocr`)**: Recognizes Chinese & English text + word-level bounding boxes on custom canvases or Electron apps with zero API calls.
3. **Foreground Glide HUD + Background Focus-Free Control**
   - **Click-Through Visual HUD (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE`)**: Highlights target controls and previews actions on screen without stealing focus or blocking clicks.
   - **Background Window Control (`--background` / `background=true`)**: Invokes buttons and sets input values via UIA patterns or Win32 `PostMessageW` without moving your physical mouse cursor!
4. **Skydive-Inspired Interruptible Safety**
   - **Physical Mouse Takeover**: Pull/move your physical mouse during a cursor glide (`> 60px` deviation) and DeskGlide yields control immediately.
   - **Double-`Esc` Kill Switch**: Press `Esc` twice within `650ms` to trip an instant emergency halt across all actions.
   - **Risk-Tier Approval Gate**: Sensitive targets (password/payment dialogs, `alt+f4`, destructive shell strings) automatically pause and return a preview + `approval_token` requiring human confirmation.

---

## 🚀 Quick Start

### Requirements
- Windows 10 / Windows 11
- Python `>= 3.10` + `Pillow` (`pip install Pillow` or `pip install -e .`)

### 1. Mount as an MCP Server (Antigravity / Claude Code / Cursor / Codex)

Add to `~/.gemini/config/mcp_config.json` (or your agent's MCP config):

```json
{
  "mcpServers": {
    "deskglide": {
      "command": "python",
      "args": ["-m", "deskglide.mcp_server"],
      "env": {
        "PYTHONPATH": "C:\\path\\to\\deskglide",
        "PYTHONIOENCODING": "utf-8"
      }
    }
  }
}
```

### 2. CLI Usage

```powershell
# List visible desktop windows with HWND, PID, and coordinates
python -m deskglide.cli windows

# Capture Set-of-Marks (#1, #2, ...) screenshot + UIA controls for a target window
python -m deskglide.cli snapshot --title "Notepad"

# Run 100% offline Windows Native OCR (Chinese + English)
python -m deskglide.cli ocr --title "Notepad"

# Show non-intrusive click-through HUD highlight reticle on screen
python -m deskglide.cli hud --x 640 --y 420 --label "Preview Target"

# Click control #3 (or add --background to invoke without moving your mouse!)
python -m deskglide.cli click --id 3
python -m deskglide.cli click --id 3 --background

# Type full Unicode text (Chinese, English, symbols)
python -m deskglide.cli type "你好，DeskGlide 桌面操控已就绪！" --enter

# Inspect or reset Double-Esc / Mouse-Takeover emergency halt
python -m deskglide.cli safety
python -m deskglide.cli safety --reset
```

---

## 🛠️ Exposed MCP Tools

| Tool Name | Description |
| :--- | :--- |
| `deskglide_windows` | List visible top-level Windows desktop apps with HWND, PID, and bounding boxes |
| `deskglide_focus_window` | Restore and focus a target window by `hwnd` or `title_query` |
| `deskglide_snapshot` | Capture Set-of-Marks numbered screenshot + UIA interactive element table |
| `deskglide_ocr` | Run offline Windows Native OCR returning text lines and word screen rects |
| `deskglide_click` | Click by `element_id` or `(x, y)` (foreground glide with HUD, or `background=true`) |
| `deskglide_type` | Type Unicode text into focused input or `element_id` (`background=true` supported) |
| `deskglide_hotkey` | Send keyboard shortcuts (`ctrl+s`, `alt+tab`, `win+r`, `enter`, etc.) |
| `deskglide_scroll` | Scroll vertical or horizontal mouse wheel |
| `deskglide_hud_highlight` | Display click-through visual HUD reticle & banner on screen |
| `deskglide_safety` | Check or reset emergency halt state (`Double-Esc` / `Human Mouse Takeover`) |

---

## 🧪 Running Tests

```powershell
python -m unittest discover -s tests -v
```

## 📄 License

MIT © kingMid

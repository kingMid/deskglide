"""
Hybrid Desktop Perception Layer:
1. Windows UI Automation (UIA) accessibility tree inspector (extracts real interactive controls,
   bounding boxes, and supported background patterns like Invoke / Value / Toggle).
2. Set-of-Marks (SoM) screenshot annotator (captures full desktop or window and overlays
   color-coded `#1`, `#2`, ... badges so vision-capable AI agents never guess raw coordinates).
3. Local offline Windows Native OCR (`Windows.Media.Ocr`) for custom-drawn / canvas / Electron UIs.
4. Background non-intrusive UIA Pattern execution (`InvokePattern`, `ValuePattern`, `TogglePattern`)
   that drives apps without stealing window focus or moving the user's cursor.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess
import time
from PIL import Image, ImageDraw, ImageFont

from deskglide.win32_core import find_window, get_virtual_screen_bounds, user32


def _run_powershell(ps_script: str, timeout: int = 15) -> subprocess.CompletedProcess[str]:
    """Executes multi-line PowerShell reliably via UTF-16LE -EncodedCommand (avoids Windows quote stripping)."""
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )

STATE_DIR = Path.home() / ".deskglide"
LAST_SNAPSHOT_JSON = STATE_DIR / "last_snapshot.json"
CAPTURES_DIR = STATE_DIR / "captures"


def _load_badge_font(size: int = 15) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in (
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
    ):
        if Path(p).is_file():
            return ImageFont.truetype(p, size=size)
    return ImageFont.load_default()


def extract_uia_elements(hwnd: int | None = None, max_elements: int = 75) -> list[dict]:
    """
    Extracts visible interactive UIA controls from a target window HWND (or foreground window if None).
    Uses Windows built-in .NET UIAutomationClient with DPI awareness enabled.
    """
    if hwnd is None:
        hwnd = int(user32.GetForegroundWindow())
    if not hwnd:
        return []

    ps_code = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
try {{
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class DpiHelper {{
    [DllImport("user32.dll")]
    public static extern IntPtr SetProcessDpiAwarenessContext(IntPtr dpiContext);
}}
"@
[DpiHelper]::SetProcessDpiAwarenessContext([IntPtr](-4)) | Out-Null
}} catch {{}}

Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$hwnd = [IntPtr]{int(hwnd)}
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
if (-not $root) {{ Write-Output "[]"; exit 0 }}

$interactiveTypes = @(
    [System.Windows.Automation.ControlType]::Button,
    [System.Windows.Automation.ControlType]::Edit,
    [System.Windows.Automation.ControlType]::Document,
    [System.Windows.Automation.ControlType]::CheckBox,
    [System.Windows.Automation.ControlType]::RadioButton,
    [System.Windows.Automation.ControlType]::ComboBox,
    [System.Windows.Automation.ControlType]::MenuItem,
    [System.Windows.Automation.ControlType]::TabItem,
    [System.Windows.Automation.ControlType]::Hyperlink,
    [System.Windows.Automation.ControlType]::ListItem,
    [System.Windows.Automation.ControlType]::SplitButton
)
$typeConds = [System.Windows.Automation.Condition[]]($interactiveTypes | ForEach-Object {{
    [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $_)
}})
$orCond = [System.Windows.Automation.OrCondition]::new($typeConds)
$onScreenCond = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::IsOffscreenProperty, $false)
$finalCond = [System.Windows.Automation.AndCondition]::new($orCond, $onScreenCond)

$found = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $finalCond)
$items = New-Object System.Collections.Generic.List[object]
$idx = 1

foreach ($el in $found) {{
    if ($idx -gt {int(max_elements)}) {{ break }}
    try {{
        $cur = $el.Current
        $r = $cur.BoundingRectangle
        if ([double]::IsInfinity($r.Width) -or [double]::IsNaN($r.Width) -or $r.Width -lt 4 -or $r.Height -lt 4) {{
            continue
        }}
        $ctName = $cur.ControlType.ProgrammaticName -replace '^ControlType\\.', ''
        $pats = @()
        foreach ($p in $el.GetSupportedPatterns()) {{
            $pats += ($p.ProgrammaticName -replace 'PatternIdentifiers\\.Pattern$', '')
        }}
        $cx = [int][math]::Round($r.Left + $r.Width / 2.0)
        $cy = [int][math]::Round($r.Top + $r.Height / 2.0)
        $items.Add(@{{
            id = $idx
            hwnd = {int(hwnd)}
            control_type = [string]$ctName
            name = [string]$cur.Name
            automation_id = [string]$cur.AutomationId
            class_name = [string]$cur.ClassName
            is_enabled = [bool]$cur.IsEnabled
            patterns = [string[]]$pats
            rect = @{{
                x = [int][math]::Round($r.Left)
                y = [int][math]::Round($r.Top)
                width = [int][math]::Round($r.Width)
                height = [int][math]::Round($r.Height)
            }}
            center = @{{
                x = [int]$cx
                y = [int]$cy
            }}
        }})
        $idx++
    }} catch {{}}
}}

ConvertTo-Json -InputObject @{{ elements = $items.ToArray() }} -Depth 6 -Compress
"""
    proc = _run_powershell(ps_code, timeout=15)
    raw = (proc.stdout or "").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        els = parsed.get("elements", []) if isinstance(parsed, dict) else parsed
        return els if isinstance(els, list) else [els]
    except json.JSONDecodeError:
        return []


def capture_set_of_marks_snapshot(
    hwnd: int | None = None,
    title_query: str | None = None,
    annotate: bool = True,
    max_elements: int = 75,
    out_dir: Path | None = None,
) -> dict:
    """
    Captures a desktop or window screenshot, extracts UIA interactive controls, overlays numbered
    Set-of-Marks (`#1`, `#2`, ...) bounding boxes, and caches the snapshot for ID-based clicking.
    """
    from PIL import ImageGrab

    target_win = None
    if hwnd is not None or title_query:
        target_win = find_window(hwnd=hwnd, title_query=title_query)
        if not target_win:
            raise ValueError(f"Target window not found (hwnd={hwnd}, title_query={title_query!r})")
        target_hwnd = target_win["hwnd"]
    else:
        target_hwnd = int(user32.GetForegroundWindow())
        target_win = find_window(hwnd=target_hwnd)

    vbounds = get_virtual_screen_bounds()
    full_img = ImageGrab.grab(all_screens=True)

    if target_win and (hwnd is not None or title_query) and not target_win["is_minimized"]:
        wr = target_win["rect"]
        crop_x1 = max(0, wr["x"] - vbounds["x"])
        crop_y1 = max(0, wr["y"] - vbounds["y"])
        crop_x2 = min(full_img.width, crop_x1 + wr["width"])
        crop_y2 = min(full_img.height, crop_y1 + wr["height"])
        base_img = full_img.crop((crop_x1, crop_y1, crop_x2, crop_y2))
        origin_x = vbounds["x"] + crop_x1
        origin_y = vbounds["y"] + crop_y1
    else:
        base_img = full_img
        origin_x = vbounds["x"]
        origin_y = vbounds["y"]

    elements = extract_uia_elements(hwnd=target_hwnd, max_elements=max_elements) if target_hwnd else []

    save_dir = Path(out_dir) if out_dir else CAPTURES_DIR
    save_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    raw_path = save_dir / f"snapshot_{ts}_raw.png"
    base_img.save(raw_path, format="PNG")

    annotated_path = raw_path
    if annotate and elements:
        ann_img = base_img.convert("RGBA")
        overlay = Image.new("RGBA", ann_img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay, "RGBA")
        font = _load_badge_font(14)

        for el in elements:
            r = el["rect"]
            lx1 = r["x"] - origin_x
            ly1 = r["y"] - origin_y
            lx2 = lx1 + r["width"]
            ly2 = ly1 + r["height"]
            if lx2 <= 0 or ly2 <= 0 or lx1 >= ann_img.width or ly1 >= ann_img.height:
                continue

            ctype = el["control_type"]
            if ctype in ("Edit", "Document", "ComboBox"):
                color = (0, 200, 255, 230)  # Cyan for text inputs
            elif ctype in ("MenuItem", "TabItem", "ListItem"):
                color = (46, 213, 115, 230)  # Green for navigation
            else:
                color = (245, 166, 35, 235)  # Amber for buttons/actions

            draw.rectangle((lx1, ly1, lx2, ly2), outline=color, width=2)
            label = f"#{el['id']}"
            tb = draw.textbbox((0, 0), label, font=font)
            tw = (tb[2] - tb[0]) + 10
            th = (tb[3] - tb[1]) + 6
            bx = max(0, min(ann_img.width - tw, lx1))
            by = max(0, ly1 - th if ly1 >= th else ly1)
            draw.rounded_rectangle((bx, by, bx + tw, by + th), radius=5, fill=color)
            draw.text((bx + 5, by + 1), label, font=font, fill=(12, 18, 30, 255))

        ann_img = Image.alpha_composite(ann_img, overlay).convert("RGB")
        annotated_path = save_dir / f"snapshot_{ts}_som.png"
        ann_img.save(annotated_path, format="PNG")

    snapshot_data = {
        "captured_at": ts,
        "target_window": target_win,
        "origin": {"x": origin_x, "y": origin_y},
        "image_size": {"width": base_img.width, "height": base_img.height},
        "raw_image_path": str(raw_path),
        "annotated_image_path": str(annotated_path),
        "element_count": len(elements),
        "elements": elements,
    }
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    LAST_SNAPSHOT_JSON.write_text(json.dumps(snapshot_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return snapshot_data


def load_cached_element(element_id: int) -> dict:
    """Resolves an element `#id` from the most recent `deskglide` snapshot."""
    if not LAST_SNAPSHOT_JSON.is_file():
        raise RuntimeError("尚未拍摄桌面快照，请先运行 snapshot 获取控件编号。")
    data = json.loads(LAST_SNAPSHOT_JSON.read_text(encoding="utf-8"))
    for el in data.get("elements", []):
        if int(el["id"]) == int(element_id):
            return el
    raise ValueError(f"在最新快照中未找到编号为 #{element_id} 的控件（共 {data.get('element_count', 0)} 个控件）。")


def run_local_windows_ocr(image_path: Path | None = None, hwnd: int | None = None, title_query: str | None = None) -> dict:
    """
    Runs 100% offline Windows Native OCR (`Windows.Media.Ocr.OcrEngine`) on a screenshot or window,
    returning recognized lines and word-level screen coordinates.
    """
    origin_x, origin_y = 0, 0
    if image_path is None:
        snap = capture_set_of_marks_snapshot(hwnd=hwnd, title_query=title_query, annotate=False, max_elements=0)
        img_file = Path(snap["raw_image_path"]).resolve()
        origin_x = snap["origin"]["x"]
        origin_y = snap["origin"]["y"]
    else:
        img_file = Path(image_path).resolve()

    ps_ocr = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]

function Await-WinRT($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}}

$file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{str(img_file)}')) ([Windows.Storage.StorageFile])
$stream = Await-WinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) {{
    $lang = New-Object Windows.Globalization.Language("zh-CN")
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}}
$res = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$stream.Dispose()

$linesOut = New-Object System.Collections.Generic.List[object]
foreach ($line in $res.Lines) {{
    $wordsOut = New-Object System.Collections.Generic.List[object]
    foreach ($w in $line.Words) {{
        $r = $w.BoundingRect
        $wordsOut.Add(@{{
            text = $w.Text
            screen_rect = @{{
                x = [int]([math]::Round($r.X) + {int(origin_x)})
                y = [int]([math]::Round($r.Y) + {int(origin_y)})
                width = [int][math]::Round($r.Width)
                height = [int][math]::Round($r.Height)
            }}
        }})
    }}
    $linesOut.Add(@{{
        text = $line.Text
        words = $wordsOut
    }})
}}

ConvertTo-Json -InputObject @{{
    full_text = $res.Text
    image_path = '{str(img_file)}'
    line_count = $linesOut.Count
    lines = $linesOut
}} -Depth 6 -Compress
"""
    proc = _run_powershell(ps_ocr, timeout=20)
    if proc.returncode != 0 or not (proc.stdout or "").strip():
        raise RuntimeError(f"Windows 本地 OCR 执行失败: {proc.stderr[-400:]}")
    return json.loads(proc.stdout.strip())


def uia_background_action(
    screen_x: int,
    screen_y: int,
    action: str = "invoke",
    value_text: str = "",
) -> dict:
    """
    Executes a UIA accessibility pattern (`invoke`, `set_value`, or `toggle`) on the control at
    `(screen_x, screen_y)` IN THE BACKGROUND without moving the user's physical cursor or stealing focus!
    """
    safe_val = value_text.replace("'", "''")
    ps_act = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
try {{
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class DpiHelperBg {{
    [DllImport("user32.dll")]
    public static extern IntPtr SetProcessDpiAwarenessContext(IntPtr dpiContext);
}}
"@
[DpiHelperBg]::SetProcessDpiAwarenessContext([IntPtr](-4)) | Out-Null
}} catch {{}}

Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName WindowsBase

$pt = New-Object System.Windows.Point({int(screen_x)}, {int(screen_y)})
$el = [System.Windows.Automation.AutomationElement]::FromPoint($pt)
if (-not $el) {{
    Write-Output (ConvertTo-Json @{{ ok = $false; error = "No UIA element at point" }} -Compress)
    exit 0
}}

$act = '{action.lower()}'
$doneMethod = ""

try {{
    if ($act -eq 'set_value') {{
        $vp = $null
        if ($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
            $vp.SetValue('{safe_val}')
            $doneMethod = "ValuePattern.SetValue"
        }} else {{
            throw "Element does not support ValuePattern"
        }}
    }} elseif ($act -eq 'toggle') {{
        $tp = $null
        if ($el.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$tp)) {{
            $tp.Toggle()
            $doneMethod = "TogglePattern.Toggle"
        }} else {{
            throw "Element does not support TogglePattern"
        }}
    }} else {{
        $ip = $null
        if ($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) {{
            $ip.Invoke()
            $doneMethod = "InvokePattern.Invoke"
        }} elseif ($el.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$ip)) {{
            $ip.Toggle()
            $doneMethod = "TogglePattern.Toggle"
        }} elseif ($el.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$ip)) {{
            $ip.Select()
            $doneMethod = "SelectionItemPattern.Select"
        }} else {{
            throw "Element does not support Invoke/Toggle/SelectionItem pattern"
        }}
    }}
    Write-Output (ConvertTo-Json @{{
        ok = $true
        method = $doneMethod
        element_name = [string]$el.Current.Name
        control_type = ($el.Current.ControlType.ProgrammaticName -replace '^ControlType\\.', '')
    }} -Compress)
}} catch {{
    Write-Output (ConvertTo-Json @{{
        ok = $false
        error = $_.Exception.Message
        element_name = [string]$el.Current.Name
    }} -Compress)
}}
"""
    proc = _run_powershell(ps_act, timeout=10)
    raw = (proc.stdout or "").strip()
    return json.loads(raw) if raw else {"ok": False, "error": proc.stderr.strip()}

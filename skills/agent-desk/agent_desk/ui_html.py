"""Dark Monitor UI: Initiator/Subagent Trees, Model+Effort Pickers, Flowchart & Sequence Diagram."""

from __future__ import annotations

import json
import struct
import zlib
from typing import Any, Dict

FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect x="3" y="3" width="58" height="58" rx="14" fill="#1e1f22" stroke="#3c414a" stroke-width="3"/>
  <path d="M22 22 L42 42 M42 22 L22 42" stroke="#353942" stroke-width="2.5" stroke-linecap="round"/>
  <path d="M23 21 C34 21, 30 43, 41 43" fill="none" stroke="#8ab4f8" stroke-width="3.6" stroke-linecap="round"/>
  <circle cx="21" cy="21" r="9.5" fill="#d97757" stroke="#1e1f22" stroke-width="2.5"/>
  <circle cx="43" cy="43" r="9.5" fill="#4c9bff" stroke="#1e1f22" stroke-width="2.5"/>
  <circle cx="47" cy="17" r="5.5" fill="#57965c" stroke="#1e1f22" stroke-width="2"/>
</svg>"""


def build_favicon_ico() -> bytes:
    """Build a zero-dependency 32x32 RGBA PNG-embedded .ico matching FAVICON_SVG."""
    w, h = 32, 32
    rows = []
    for y in range(h):
        row = bytearray([0])  # PNG filter type 0
        for x in range(w):
            # Rounded dark tile (rx=7 on 32x32)
            dx = max(0, 7 - x, x - (w - 8))
            dy = max(0, 7 - y, y - (h - 8))
            if dx * dx + dy * dy > 49:
                row += b"\x00\x00\x00\x00"
                continue
            r, g, b, a = 30, 31, 34, 255
            # Border
            if x in (1, w - 2) or y in (1, h - 2) or (dx * dx + dy * dy >= 32):
                r, g, b = 62, 67, 76
            # Diagonal connector band
            if abs(x - y) <= 1 and 9 <= x <= 22:
                r, g, b = 138, 180, 248
            # Top-left Claude coral node (10.5, 10.5, r=5)
            if (x - 10.5) ** 2 + (y - 10.5) ** 2 <= 24:
                r, g, b = 217, 119, 87
            # Bottom-right AGY blue node (21.5, 21.5, r=5)
            if (x - 21.5) ** 2 + (y - 21.5) ** 2 <= 24:
                r, g, b = 76, 155, 255
            # Top-right live green indicator dot (23.5, 8.5, r=2.8)
            if (x - 23.5) ** 2 + (y - 8.5) ** 2 <= 8.2:
                r, g, b = 87, 150, 92
            row += bytes((r, g, b, a))
        rows.append(bytes(row))

    raw_data = b"".join(rows)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw_data, 9))
        + _chunk(b"IEND", b"")
    )
    ico_header = struct.pack("<HHH", 0, 1, 1)
    ico_entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png), 6 + 16)
    return ico_header + ico_entry + png


FAVICON_ICO_BYTES = build_favicon_ico()


def render_dashboard_html(service_meta: Dict[str, Any], ui_secret: str) -> str:
    boot_json = json.dumps(
        {
            "port": service_meta.get("port"),
            "pid": service_meta.get("pid"),
            "home_dir": service_meta.get("home_dir"),
            "ui_secret": ui_secret,
        }
    )
    return _HTML_TEMPLATE.replace("__AGENT_DESK_BOOT__", boot_json)


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Agent Desk — Multi-Agent Session & Review Monitor</title>
<link id="appFavicon" rel="icon" type="image/svg+xml" href="/favicon.svg" />
<link rel="alternate icon" type="image/x-icon" href="/favicon.ico" />
<style>
  :root {
    --bg-canvas: #111214;
    --bg-header: #141619;
    --bg-panel: #181a1e;
    --bg-elevated: #1f2228;
    --bg-hover: #262a32;
    --bg-input: #0d0e10;
    --border: #25282f;
    --border-strong: #343942;
    --fg-main: #b2b2b2;
    --fg-bright: #a09e98;
    --fg-muted: #7d848f;
    --accent: #2f65ca;
    --accent-hover: #3b73de;
    --claude: #d99c7b;
    --agy: #82b2ee;
    --green: #468852;
    --green-bg: rgba(70, 136, 82, 0.13);
    --amber: #b87c34;
    --amber-bg: rgba(184, 124, 52, 0.13);
    --red: #c45151;
    --red-bg: rgba(196, 81, 81, 0.14);
    --purple: #989eae;
    --purple-bg: rgba(255, 255, 255, 0.04);
    --init-accent: #bac3d1;
    --init-bg: rgba(255, 255, 255, 0.05);
    --gold: #bac3d1;
    --gold-bg: rgba(255, 255, 255, 0.05);
    --mono: "Fira Code", "Cascadia Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    --sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0; height: 100%;
    background: var(--bg-canvas); color: var(--fg-main);
    font-family: var(--sans); font-size: 12.5px; overflow: hidden;
  }
  button, input, select, textarea {
    font-family: inherit; font-size: 12px; color: var(--fg-bright);
  }
  .app { display: flex; flex-direction: column; height: 100vh; }

  /* Top IDE Toolbar */
  .topbar {
    display: flex; align-items: center; justify-content: space-between;
    padding: 6px 12px; background: var(--bg-header);
    border-bottom: 1px solid var(--border); gap: 8px; flex-shrink: 0; flex-wrap: wrap;
  }
  .brand {
    display: flex; align-items: center; gap: 8px; font-weight: 600; color: var(--fg-bright);
    letter-spacing: 0.2px; white-space: nowrap;
  }
  .brand-dot {
    width: 9px; height: 9px; border-radius: 50%; background: var(--green);
    box-shadow: 0 0 6px var(--green);
  }
  .brand-sub { font-family: var(--mono); font-size: 11px; color: var(--fg-muted); font-weight: 400; }

  .view-switcher {
    display: inline-flex; background: #0d0e10; border: 1px solid var(--border);
    border-radius: 5px; padding: 2px; gap: 2px;
  }
  .view-btn {
    background: transparent; border: none; color: var(--fg-muted);
    padding: 3px 9px; border-radius: 3px; cursor: pointer; font-weight: 600; font-size: 11.5px;
  }
  .view-btn:hover { color: var(--fg-bright); }
  .view-btn.active { background: #232833; color: var(--fg-bright); border: 1px solid #353d4d; }

  .telemetry-bar { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
  .metric-pill {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 3px 7px; border-radius: 4px;
    background: #14161a; border: 1px solid var(--border);
    font-family: var(--mono); font-size: 11px; color: var(--fg-main);
  }
  .metric-pill b { color: var(--fg-bright); font-weight: 600; }
  .metric-pill.good { border-color: #252b27; background: #141716; color: #a9b6ac; }
  .metric-pill.warn { border-color: rgba(184,124,52,0.42); background: var(--amber-bg); color: #dba056; }
  .metric-pill.bad  { border-color: rgba(196,81,81,0.46); background: var(--red-bg); color: #e07b7b; }

  .toolbar-actions { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
  .select-sm, .input-sm {
    background: var(--bg-input); border: 1px solid var(--border);
    border-radius: 4px; padding: 4px 7px; color: var(--fg-bright); outline: none;
  }
  .select-sm:focus, .input-sm:focus, textarea:focus { border-color: var(--accent); }
  .btn {
    background: var(--bg-elevated); border: 1px solid var(--border-strong);
    color: var(--fg-bright); padding: 4px 10px; border-radius: 4px;
    cursor: pointer; font-weight: 500; transition: background 0.12s;
  }
  .btn:hover { background: var(--bg-hover); }
  .btn-primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  .btn-primary:hover { background: var(--accent-hover); }
  .btn-accent-soft {
    background: #1d2026; border-color: #2f343e; color: #b4b9c4;
  }
  .btn-accent-soft:hover { background: #262a33; border-color: #414857; color: #c6cbd6; }
  .btn-danger { background: var(--red-bg); border-color: rgba(196,81,81,0.45); color: #e58e8e; }
  .btn-xs { padding: 2px 6px; font-size: 10.5px; border-radius: 3px; }

  /* Needs-User Human Gate Banner */
  .gate-banner {
    display: none; flex-direction: column; gap: 6px;
    background: linear-gradient(90deg, rgba(184,124,52,0.16), rgba(20,22,26,0.96));
    border-bottom: 1px solid var(--amber); padding: 8px 12px; flex-shrink: 0;
  }
  .gate-banner.active { display: flex; }
  .gate-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .gate-title { display: flex; align-items: center; gap: 8px; color: var(--fg-bright); font-weight: 600; }

  .badge {
    display: inline-block; padding: 1px 5px; border-radius: 3px;
    font-family: var(--mono); font-size: 10px; font-weight: 500; border: 1px solid transparent;
  }
  .badge-initiator {
    background: rgba(255, 255, 255, 0.04); color: #b2b2b2; border-color: rgba(255, 255, 255, 0.10);
    font-weight: 600; letter-spacing: 0.2px;
  }
  .badge-subagent, .badge-other {
    background: #1d2026; color: #b6bdc9; border-color: #2c3039;
  }
  .badge-claude {
    background: rgba(186, 118, 82, 0.11); color: #dba485; border-color: rgba(186, 118, 82, 0.24);
  }
  .badge-agy {
    background: rgba(88, 142, 212, 0.11); color: #92bff3; border-color: rgba(88, 142, 212, 0.24);
  }
  .badge-count {
    background: #131518; color: #9aa1ae; border-color: #262a32;
  }
  .badge-count-bright {
    background: #232730; color: #d5d9e2; border-color: #363c47; font-weight: 600;
  }
  .badge-neutral-ok {
    background: #15181c; color: #98a69b; border-color: #262c28;
  }
  .badge-blue {
    background: rgba(47, 101, 202, 0.15); color: #7fa7eb; border-color: rgba(47, 101, 202, 0.36); font-weight: 600;
  }
  .badge-amber { background: var(--amber-bg); color: #dba056; border-color: rgba(184,124,52,0.36); font-weight: 600; }
  .badge-green { background: var(--green-bg); color: #7fba88; border-color: rgba(70,136,82,0.36); font-weight: 600; }
  .badge-red { background: var(--red-bg); color: #e07b7b; border-color: rgba(196,81,81,0.38); font-weight: 600; }
  .badge-model {
    background: #131519; color: #a4abb7;
    border-color: #262932; font-weight: 500;
  }
  .badge-ptr {
    background: #14171c; color: #b2bac8; border-color: #282d36;
    cursor: pointer; text-decoration: none;
  }
  .badge-ptr:hover { background: #1d222a; color: #dce0e8; border-color: #3b4352; }

  /* Lease & Conflict Strip (auto-hidden when clean so zero vertical clutter) */
  .radar-strip {
    display: none; align-items: center; gap: 8px; padding: 4px 12px;
    background: #131518; border-bottom: 1px solid var(--border);
    font-family: var(--mono); font-size: 11px; overflow-x: auto; flex-shrink: 0;
  }
  .radar-strip.has-items { display: flex; }

  /* Lightweight Popover Menus (<details class="pop-menu">) for Telemetry, Legend & More Options */
  .pop-menu { position: relative; display: inline-block; }
  .pop-menu > summary { list-style: none; cursor: pointer; user-select: none; }
  .pop-menu > summary::-webkit-details-marker { display: none; }
  .pop-panel {
    position: absolute; top: calc(100% + 5px); right: 0; z-index: 40;
    min-width: 240px; padding: 9px 11px; border-radius: 6px;
    background: #181b21; border: 1px solid var(--border-strong);
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.65);
    display: flex; flex-direction: column; gap: 6px;
    font-family: var(--mono); font-size: 11px; color: var(--fg-main);
  }
  .pop-panel.align-left { right: auto; left: 0; }
  .time-preset-group {
    display: inline-flex; background: #0d0f12; border: 1px solid #2b303a;
    border-radius: 4px; padding: 1px; gap: 1px;
  }
  .time-preset-btn {
    background: transparent; border: none; color: var(--fg-muted);
    padding: 2px 6px; border-radius: 3px; cursor: pointer;
    font-family: var(--mono); font-size: 10.2px; font-weight: 600;
  }
  .time-preset-btn:hover { color: var(--fg-bright); }
  .time-preset-btn.active { background: #232936; color: var(--fg-bright); }
  .lease-chip {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 2px 7px; border-radius: 3px;
    background: var(--bg-panel); border: 1px solid var(--border); white-space: nowrap;
  }
  .conflict-chip {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 2px 8px; border-radius: 3px;
    background: var(--red-bg); border: 1px solid var(--red); color: #ffa3a3;
    font-weight: 600; white-space: nowrap;
  }

  /* Main Stage: Persistent Left Agent List + Resizable Splitters + Dynamic Right View Area */
  .main-stage {
    display: grid;
    grid-template-columns: var(--left-pane-w, 355px) 5px 1fr;
    flex: 1;
    min-height: 0;
  }
  @media (max-width: 1180px) {
    .main-stage { grid-template-columns: var(--left-pane-w, 295px) 5px 1fr; }
  }
  .right-stage {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
  }

  /* Universal Draggable Pane Splitters */
  .v-resizer {
    width: 5px; cursor: ew-resize; background: #121418;
    border-left: 1px solid var(--border); border-right: 1px solid #1c1f26;
    display: flex; align-items: center; justify-content: center; flex-shrink: 0;
    user-select: none; z-index: 6;
  }
  .v-resizer:hover, .v-resizer.dragging { background: rgba(47, 101, 202, 0.38); }
  .v-resizer::after {
    content: ""; width: 1px; height: 28px; border-radius: 1px; background: #3c414b;
  }
  .h-resizer {
    display: none; height: 5px; cursor: ns-resize; background: #121418;
    border-top: 1px solid var(--border); border-bottom: 1px solid var(--border);
    align-items: center; justify-content: center; flex-shrink: 0;
    user-select: none; z-index: 6;
  }
  .h-resizer.visible { display: flex; }
  .h-resizer:hover, .h-resizer.dragging { background: rgba(47, 101, 202, 0.38); }
  .h-resizer::after {
    content: ""; width: 34px; height: 1px; border-radius: 1px; background: #3c414b;
  }

  /* Flowchart Region */
  .flowchart-region {
    display: none; min-height: 0; border-bottom: 1px solid var(--border); background: #0e1013;
  }
  .flowchart-region.visible { display: grid; grid-template-columns: 1fr 5px var(--flow-right-w, 300px); flex: 1; }
  .flowchart-region.split-top { display: grid; grid-template-columns: 1fr 5px var(--flow-right-w, 285px); height: var(--split-flow-h, 46vh); flex: none; }
  .flow-left-col {
    display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden;
  }
  /* Top Time Axis & Dual From/To Range Scrubber */
  .flow-time-bar {
    display: flex; align-items: center; gap: 10px;
    padding: 4px 10px; min-height: 42px; flex-shrink: 0;
    background: #14161a; border-bottom: 1px solid var(--border);
    font-family: var(--mono); font-size: 10.5px; color: var(--fg-muted);
    user-select: none;
  }
  .flow-time-meta {
    display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0; white-space: nowrap;
  }
  .flow-time-readout {
    padding: 2px 6px; border-radius: 3px;
    background: #0f1114; border: 1px solid #252931;
    color: var(--fg-bright); font-size: 10.2px; font-weight: 600;
  }
  .flow-time-readout.is-live {
    border-color: rgba(70, 136, 82, 0.45); color: #8fc198;
  }
  .flow-start-picker {
    position: relative; display: inline-flex; align-items: center; gap: 2px;
  }
  .flow-cal-btn {
    position: relative; overflow: hidden;
    display: inline-flex; align-items: center; justify-content: center;
    padding: 1px 4px; height: 21px; border-radius: 3px;
    background: #13161b; border: 1px solid #2b303a; color: var(--fg-main);
    font-size: 11px; line-height: 1; cursor: pointer;
  }
  .flow-cal-btn:hover { border-color: var(--border-strong); background: #1d222b; color: var(--fg-bright); }
  .flow-cal-input {
    position: absolute; inset: 0; width: 100%; height: 100%;
    opacity: 0; cursor: pointer; color-scheme: dark; border: 0; margin: 0; padding: 0;
  }
  .flow-time-track-wrap {
    flex: 1; min-width: 160px; height: 34px; position: relative;
    cursor: pointer; user-select: none;
  }
  .flow-time-handle { cursor: ew-resize; }
  .flow-time-handle:hover .handle-body { stroke: #9bb8e8; fill: #262c37; }
  .flow-time-window-grab { cursor: grab; }
  .flow-time-window-grab:active { cursor: grabbing; }
  .flow-time-actions {
    display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0;
  }
  .btn-live-active {
    background: rgba(70, 136, 82, 0.16) !important;
    border-color: rgba(70, 136, 82, 0.48) !important;
    color: #93c79c !important;
  }

  /* Sequence Diagram Region */
  .sequence-region {
    display: none; min-height: 0; border-bottom: 1px solid var(--border); background: #0e1013;
    flex-direction: column;
  }
  .sequence-region.visible { display: flex; flex: 1; }

  @media (max-width: 1050px) {
    .flowchart-region.visible, .flowchart-region.split-top { grid-template-columns: 1fr 0px 0px; }
  }
  .flow-canvas-wrap {
    position: relative; overflow: auto; flex: 1; min-width: 0;
    background-image: radial-gradient(#292d37 1px, transparent 1px);
    background-size: 18px 18px;
    cursor: grab;
  }
  .flow-canvas-wrap.is-panning, .flow-canvas-wrap.is-panning * {
    cursor: grabbing !important;
  }
  .flow-canvas-wrap.space-pan-ready, .flow-canvas-wrap.space-pan-ready * {
    cursor: grab !important;
  }
  .flow-legend {
    position: sticky; top: 8px; left: 8px; z-index: 5;
    display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap;
    padding: 4px 10px; margin: 8px; border-radius: 4px;
    background: rgba(19, 21, 25, 0.94); border: 1px solid var(--border);
    font-family: var(--mono); font-size: 10.5px; color: var(--fg-muted);
    cursor: default;
  }
  .flow-detach-btn { cursor: pointer; opacity: 0.0; transition: opacity 0.14s; }
  .flow-cluster-group:hover .flow-detach-btn, .flow-detach-btn:hover { opacity: 1; }
  .flow-detach-btn:hover rect { fill: rgba(219, 92, 92, 0.25); stroke: #db5c5c; }
  .flow-detach-btn:hover text { fill: #ff9c9c; }
  .flow-attach-btn { cursor: pointer; }
  .flow-attach-btn:hover rect { fill: rgba(87, 150, 92, 0.28); stroke: #57965c; }
  .flow-attach-btn:hover text { fill: #9bf0a1; }
  .flow-edge-group, .seq-edge-group { cursor: pointer; }
  .flow-edge-group:hover .edge-vis-line, .seq-edge-group:hover .edge-vis-line { stroke-width: 2.5; filter: brightness(1.22); }
  .flow-edge-group:hover .edge-lbl-rect, .seq-edge-group:hover .edge-lbl-rect { stroke-width: 1.4; fill: #181c23; }
  .flow-draggable-node { cursor: grab; }
  .flow-draggable-node:active { cursor: grabbing; }
  .seq-draggable-actor { cursor: grab; }
  .seq-draggable-actor:active { cursor: grabbing; }
  .seq-move-btn { cursor: pointer; opacity: 0.45; transition: opacity 0.12s; }
  .seq-draggable-actor:hover .seq-move-btn, .seq-move-btn:hover { opacity: 1; }
  .seq-move-btn:hover rect { fill: #252b36; stroke: #4b5568; }
  .seq-move-btn:hover text { fill: #d0d6e2; }
  .flow-cluster-drag { cursor: move; }
  .flow-resize-grip { cursor: nwse-resize; opacity: 0.55; transition: opacity 0.12s; }
  .flow-draggable-node:hover .flow-resize-grip, .flow-resize-grip:hover { opacity: 1; }

  @keyframes dashFlow { to { stroke-dashoffset: -24; } }
  .edge-running { stroke-dasharray: 6 6; animation: dashFlow 0.9s linear infinite; }
  @keyframes pulseNode { 0%, 100% { opacity: 1; } 50% { opacity: 0.45; } }
  .pulse-dot { animation: pulseNode 1.4s ease-in-out infinite; }

  /* Right-Side 2-Column Workbench (Tasks + Resizer + Compact Wire Feed) */
  .workbench {
    display: grid; grid-template-columns: 1fr 5px var(--wb-right-w, 380px); flex: 1; min-height: 0;
  }
  .workbench.hidden-wb { display: none; }
  @media (max-width: 1180px) {
    .workbench { grid-template-columns: 1fr 5px var(--wb-right-w, 320px); }
  }
  .pane {
    display: flex; flex-direction: column; min-height: 0;
    border-right: 1px solid var(--border); background: var(--bg-canvas);
  }
  .pane:last-child { border-right: none; }
  .pane-header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 6px 10px; background: #15171b;
    border-bottom: 1px solid var(--border);
    font-weight: 600; color: var(--fg-bright); font-size: 11.5px;
    text-transform: uppercase; letter-spacing: 0.4px; flex-shrink: 0;
  }
  .pane-subhint { font-size: 10.5px; color: var(--fg-muted); font-weight: 400; text-transform: none; }
  .pane-body {
    flex: 1; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 8px;
  }

  /* Bottom-Left Corner Fold/Unfold Footer Bar */
  .left-corner-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 6px 9px; background: var(--bg-header);
    border-top: 1px solid var(--border-strong); flex-shrink: 0;
  }
  .fold-btn-group { display: inline-flex; align-items: center; gap: 5px; }
  .fold-corner-btn {
    display: inline-flex; align-items: center; justify-content: center;
    min-width: 30px; height: 25px; padding: 0 8px;
    border-radius: 4px; font-family: var(--mono); font-size: 14px; font-weight: 700;
    background: var(--bg-elevated); border: 1px solid var(--border-strong);
    color: var(--fg-bright); cursor: pointer; transition: all 0.12s; line-height: 1;
  }
  .fold-corner-btn:hover { background: var(--accent); border-color: var(--accent); color: #fff; }
  .fold-corner-btn.active-state {
    border-color: #3b4454; color: var(--fg-bright); background: #232833;
  }

  /* Initiator Tree Cluster Boxes on Left List */
  .cluster-box {
    border: 1px solid #2d313a; border-radius: 6px;
    background: #14161a; overflow: hidden; flex-shrink: 0;
  }
  .cluster-box.initiator-cluster {
    border-color: #3a404d;
    box-shadow: inset 2px 0 0 #5c677a;
  }
  .cluster-head {
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    padding: 5px 8px; background: #171a1f; border-bottom: 1px solid var(--border);
    font-family: var(--mono); font-size: 10.5px; color: var(--fg-bright);
  }
  .cluster-items { padding: 6px; display: flex; flex-direction: column; gap: 5px; }
  /* Multi-Level IDE Tree Connectors & Node Toggles */
  .tree-toggle-btn {
    display: inline-flex; align-items: center; justify-content: center;
    width: 17px; height: 17px; padding: 0; border-radius: 3px;
    font-family: var(--mono); font-size: 11.5px; font-weight: 700; line-height: 1;
    background: #111316; border: 1px solid #3c424e;
    color: #bac2ce; cursor: pointer; flex-shrink: 0;
  }
  .tree-toggle-btn:hover { background: #242932; border-color: #414857; color: #fff; }
  .tree-children-container {
    position: relative; margin-left: 11px; padding-left: 13px;
    border-left: 1.5px solid #464e5c;
    display: flex; flex-direction: column; gap: 5px; margin-top: 4px;
  }
  .tree-branch-node { position: relative; }
  .tree-branch-node::before {
    content: ""; position: absolute; left: -13px; top: 12px;
    width: 11px; border-top: 1.5px solid #464e5c;
  }
  .tree-folder-row {
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    padding: 3px 7px; border-radius: 4px; background: #15181c;
    border: 1px solid #333946; font-family: var(--mono); font-size: 10.5px;
    color: var(--fg-main); cursor: pointer; user-select: none;
  }
  .tree-folder-row:hover { border-color: var(--border-strong); background: #1b1f25; color: var(--fg-bright); }

  /* Step Micro-Pills (Calm Monochrome Slate — only ERR carries semantic red) */
  .step-strip { display: flex; align-items: center; gap: 3px; flex-wrap: wrap; margin-top: 4px; }
  .step-pill {
    font-family: var(--mono); font-size: 9.5px; font-weight: 600;
    padding: 1px 4px; border-radius: 2px; letter-spacing: 0.2px;
    background: #14161a; color: #969dab; border: 1px solid #242830;
  }
  .step-RESP { background: #171a1f; color: #b6becc; border-color: #2a2f38; }
  .step-ERR  { background: rgba(196, 81, 81, 0.14); color: #e07b7b; border-color: rgba(196, 81, 81, 0.35); }

  /* Cards & Unified Initiator Tree Rows */
  .card {
    background: #181a1e; border: 1px solid #24272e;
    border-radius: 5px; padding: 6px 8px;
    transition: border-color 0.12s, background 0.12s; user-select: none;
  }
  .card:hover { border-color: var(--border-strong); background: #1c1f25; }
  .card.initiator-card {
    background: #191c22;
    border: none;
    border-radius: 0;
    padding: 7px 9px;
  }
  .card.initiator-card:hover { background: #1e222a; }
  .card.selected-peer, .msg-item.selected-item { border-color: var(--accent) !important; background: rgba(47, 101, 202, 0.12); }
  .cluster-box.active-seq-group { border-color: #4b5d7e; }
  .card-actions {
    display: inline-flex; gap: 3px; align-items: center; flex-shrink: 0;
    opacity: 0; pointer-events: none; transition: opacity 0.12s;
  }
  .card:hover .card-actions,
  .card.selected-peer .card-actions,
  .card-actions.force-vis {
    opacity: 1; pointer-events: auto;
  }
  .vendor-dot {
    width: 6px; height: 6px; border-radius: 2px; display: inline-block; flex-shrink: 0;
  }
  .cross-ref-leaf {
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    padding: 3px 7px; border-radius: 4px;
    background: rgba(25, 29, 36, 0.65); border: 1px dashed #394150;
    font-family: var(--mono); font-size: 10.5px; color: var(--fg-muted);
    cursor: pointer; user-select: none;
  }
  .cross-ref-leaf:hover {
    border-color: var(--agy); color: var(--fg-bright); background: #1b2029;
  }

  /* Docked Resizable Bottom Inspector Panel */
  .bottom-dock {
    display: none; flex-direction: column; flex-shrink: 0;
    height: 280px; min-height: 130px; max-height: 74vh;
    background: #16181c; border-top: 1px solid var(--border-strong);
  }
  .bottom-dock.open { display: flex; }
  .dock-resizer {
    height: 5px; cursor: ns-resize; background: #101114;
    border-bottom: 1px solid var(--border); flex-shrink: 0;
    display: flex; align-items: center; justify-content: center;
  }
  .dock-resizer:hover { background: rgba(47, 101, 202, 0.30); }
  .dock-resizer::after {
    content: ""; width: 36px; height: 2px; border-radius: 1px; background: #3c4049;
  }
  .dock-header {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 5px 12px; background: var(--bg-header); border-bottom: 1px solid var(--border);
    flex-shrink: 0; flex-wrap: wrap;
  }
  .dock-tabs {
    display: flex; align-items: center; gap: 2px; overflow-x: auto;
  }
  .dock-body {
    padding: 10px 12px; overflow-y: auto; flex: 1;
    display: flex; flex-direction: column; gap: 8px; background: #111316;
  }
  .card-head {
    display: flex; align-items: center; justify-content: space-between; gap: 5px; margin-bottom: 3px;
  }
  .card-title {
    font-weight: 600; color: var(--fg-bright); font-size: 12px;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .card-meta {
    display: flex; align-items: center; gap: 5px; flex-wrap: wrap;
    font-family: var(--mono); font-size: 10.5px; color: var(--fg-muted);
  }
  .status-dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; flex-shrink: 0; }
  .dot-active, .dot-running { background: var(--green); box-shadow: 0 0 4px rgba(70, 136, 82, 0.45); }
  .dot-idle, .dot-recent { background: #5b789c; }
  .dot-needs_user, .dot-review { background: var(--amber); }
  .dot-offline, .dot-done { background: #4b4f57; }
  .dot-failed, .dot-blocked { background: var(--red); }

  /* Filter tabs */
  .filter-bar {
    display: flex; align-items: center; gap: 4px; padding: 5px 8px;
    background: #131518; border-bottom: 1px solid var(--border); flex-wrap: wrap;
  }
  .chip-btn {
    background: transparent; border: 1px solid transparent; color: var(--fg-muted);
    padding: 2px 7px; border-radius: 3px; cursor: pointer; font-size: 11px; font-family: var(--mono);
  }
  .chip-btn:hover { color: var(--fg-bright); background: var(--bg-panel); }
  .chip-btn.active {
    background: #212630; color: var(--fg-bright); border-color: #363f50;
  }

  /* Compact Wire Message Item */
  .msg-item {
    background: var(--bg-panel); border: 1px solid var(--border);
    border-left: 2px solid #3c4352; border-radius: 4px; padding: 6px 8px; font-size: 12px;
  }
  .msg-item.kind-VERDICT, .msg-item.kind-DONE, .msg-item.kind-RESPONSE, .msg-item.kind-ANSWER, .msg-item.kind-STATUS_REPLY { border-left-color: var(--green); }
  .msg-item.kind-PROMPT { border-left-color: #e0af68; }
  .msg-item.kind-CONTEXT { border-left-color: #b48ead; }
  .msg-item.kind-STATUS_REQ { border-left-color: #5bc0de; }
  .msg-item.kind-INTERRUPT { border-left-color: #f07178; }
  .msg-item.kind-NEEDS_USER, .msg-item.kind-QUESTION, .msg-item.kind-NEED_DATA { border-left-color: var(--amber); }
  .msg-item.kind-BLOCKED, .msg-item.kind-ERROR { border-left-color: var(--red); }
  .msg-item.kind-DISPATCH { border-left-color: #6292d9; }
  .msg-item.kind-CLAUDE_IPC { border-left-color: #b98462; }
  .badge-claude-ipc { background: rgba(185, 132, 98, 0.14); color: #cfa07e; border: 1px solid rgba(185, 132, 98, 0.32); }
  .badge-live-win {
    background: rgba(91, 192, 222, 0.14); color: #7fd4ec;
    border: 1px solid rgba(91, 192, 222, 0.34); font-size: 9.2px; padding: 0 4px;
  }
  .badge-context {
    background: rgba(180, 142, 173, 0.16); color: #debfe0;
    border: 1px solid rgba(180, 142, 173, 0.36);
  }
  .btn-context-add {
    border-color: rgba(180, 142, 173, 0.45); color: #d8b8da; background: rgba(180, 142, 173, 0.12);
  }
  .btn-context-add:hover { background: rgba(180, 142, 173, 0.25); color: #fff; }
  .btn-status-ask {
    border-color: rgba(91, 192, 222, 0.42); color: #8ad8ef; background: rgba(91, 192, 222, 0.10);
  }
  .btn-status-ask:hover { background: rgba(91, 192, 222, 0.22); color: #fff; }
  .btn-steer {
    border-color: rgba(224, 175, 104, 0.45); color: #e8be7b; background: rgba(224, 175, 104, 0.11);
  }
  .btn-steer:hover { background: rgba(224, 175, 104, 0.24); color: #fff; }
  .btn-stop-danger {
    border-color: rgba(235, 97, 97, 0.45); color: #f08282; background: rgba(235, 97, 97, 0.12);
  }
  .btn-stop-danger:hover { background: rgba(235, 97, 97, 0.26); color: #fff; }
  .msg-wire {
    font-family: var(--mono); font-size: 11px; color: var(--fg-bright);
    word-break: break-word; line-height: 1.45; margin-top: 4px;
  }

  /* Transcript Window Modern Unified Prompt Composer (Claude/Antigravity Card Style) */
  .transcript-prompt-bar {
    display: none; flex-direction: column; gap: 6px; flex-shrink: 0;
    padding: 8px 14px 11px 14px; background: #101114;
    border-top: 1px solid rgba(255, 255, 255, 0.05);
  }
  .transcript-prompt-bar.visible { display: flex; }
  .composer-shell {
    display: flex; flex-direction: column; gap: 9px;
    background: #17171a;
    border: 1px solid rgba(198, 120, 91, 0.48);
    border-radius: 16px;
    padding: 11px 12px 9px 16px;
    box-shadow: 0 4px 18px rgba(0, 0, 0, 0.34);
    transition: border-color 0.16s ease, box-shadow 0.16s ease, background 0.16s ease;
  }
  .composer-shell:focus-within {
    background: #18181c;
    border-color: rgba(220, 137, 105, 0.82);
    box-shadow: 0 0 0 3px rgba(204, 120, 92, 0.11), 0 8px 24px rgba(0, 0, 0, 0.44);
  }
  .composer-editor-wrap {
    position: relative; display: flex; align-items: flex-start; min-height: 24px;
  }
  .prompt-textarea {
    width: 100%; min-height: 24px; max-height: 124px; resize: none;
    background: transparent; border: none; border-radius: 0;
    padding: 1px 4px 1px 0; margin: 0; color: #ededf0; caret-color: #f0a07c; outline: none;
    font-family: var(--sans); font-size: 13.8px; line-height: 1.48; z-index: 2;
  }
  .prompt-textarea:focus { border: none; box-shadow: none; }
  .composer-ghost-overlay {
    position: absolute; left: 0; top: 1px; right: 6px;
    display: flex; align-items: center; gap: 8px;
    pointer-events: none; overflow: hidden; white-space: nowrap; z-index: 3;
  }
  .composer-ghost-overlay.hidden-ghost { display: none; }
  .composer-ghost-text {
    color: #8b8d97; font-style: italic; font-family: var(--sans);
    font-size: 13.6px; line-height: 1.48;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .composer-tab-key {
    pointer-events: auto; cursor: pointer; user-select: none; flex-shrink: 0;
    font-family: var(--sans); font-style: normal; font-size: 10.8px; font-weight: 600;
    color: #aeb0ba; background: #222329;
    border: 1px solid #43454f; border-bottom-width: 1.5px;
    border-radius: 5px; padding: 1px 7px; line-height: 1.35;
    transition: background 0.12s, color 0.12s, border-color 0.12s;
  }
  .composer-tab-key:hover {
    background: #2c2e36; color: #eceef5; border-color: #636675;
  }
  .composer-ptr-tray {
    display: none; align-items: center; gap: 7px; flex-wrap: wrap;
    padding: 4px 8px; border-radius: 8px;
    background: #121316; border: 1px solid #2a2c34;
  }
  .composer-ptr-tray.open { display: flex; }
  .composer-ptr-input {
    flex: 1; min-width: 170px; background: transparent; border: none; outline: none;
    color: #d6d9e2; font-family: var(--mono); font-size: 11.3px; padding: 2px 4px;
  }
  .composer-status-strip {
    display: none; align-items: center; justify-content: space-between; gap: 8px;
    font-family: var(--mono); font-size: 10.8px; color: #9fa3b0;
    padding: 0 2px;
  }
  .composer-status-strip.has-hint { display: flex; }
  .composer-toolbar {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px; flex-wrap: wrap; min-height: 30px;
  }
  .composer-tools-left, .composer-tools-right {
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  }
  .composer-tools-right { margin-left: auto; }
  .composer-icon-btn {
    display: inline-flex; align-items: center; justify-content: center;
    width: 27px; height: 27px; padding: 0; border-radius: 7px;
    background: transparent; border: 1px solid transparent;
    color: #9e9fa9; cursor: pointer; position: relative;
    transition: background 0.12s, color 0.12s, border-color 0.12s;
  }
  .composer-icon-btn:hover {
    background: #23242b; color: #ececf1;
  }
  .composer-icon-btn.is-active {
    color: #d8d9e2; background: transparent; border-color: transparent;
  }
  .composer-icon-btn.is-active:hover {
    background: #23242b; color: #ffffff;
  }
  .composer-icon-btn.is-recording {
    background: rgba(235, 97, 97, 0.18); color: #f28686; border-color: rgba(235, 97, 97, 0.45);
    animation: pulseNode 1.1s ease-in-out infinite;
  }
  .composer-ptr-dot {
    display: none; position: absolute; top: 4px; right: 4px;
    width: 5px; height: 5px; border-radius: 50%; background: #e09575;
  }
  .composer-icon-btn.has-ptr .composer-ptr-dot { display: block; }
  .composer-ring-wrap {
    display: inline-flex; align-items: center; justify-content: center;
    width: 22px; height: 22px; cursor: default; flex-shrink: 0;
  }
  @keyframes spinSlow { to { transform: rotate(360deg); } }
  .composer-ring-spin { animation: spinSlow 2.4s linear infinite; transform-origin: 50% 50%; }
  .composer-agent-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 3px 7px; border-radius: 7px;
    color: #b4b6c1; font-family: var(--sans); font-size: 12.4px; font-weight: 500;
    cursor: pointer; transition: background 0.12s, color 0.12s;
  }
  .composer-agent-pill:hover { background: #22232a; color: #ededf2; }
  .composer-agent-dot {
    width: 6.5px; height: 6.5px; border-radius: 50%; background: #6f727d; flex-shrink: 0;
  }
  .composer-agent-dot.is-live { background: #68b46e; box-shadow: 0 0 5px rgba(104, 180, 110, 0.55); }
  .composer-model-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 3px 7px; border-radius: 7px; background: transparent; border: none;
    font-family: var(--sans); font-size: 12.5px; cursor: pointer;
    transition: background 0.12s;
  }
  .composer-model-pill:hover { background: #22232a; }
  .composer-model-name { color: #d8d9e0; font-weight: 600; }
  .composer-model-effort { color: #848692; font-weight: 400; }
  .composer-quick-actions {
    display: inline-flex; align-items: center; gap: 3px;
    padding-left: 3px; border-left: 1px solid #292a31;
  }
  .composer-quick-actions.collapsed-actions { display: none; }
  .composer-ghost-pill {
    display: inline-flex; align-items: center; gap: 4px;
    height: 24px; padding: 0 7px; border-radius: 6px;
    background: transparent; border: 1px solid transparent;
    font-family: var(--sans); font-size: 11.4px; font-weight: 500;
    color: #989aa6; cursor: pointer; white-space: nowrap;
    transition: background 0.12s, color 0.12s, border-color 0.12s;
  }
  .composer-ghost-pill:hover { background: #23242c; color: #eceef4; border-color: #353742; }
  .composer-ghost-pill.pill-ctx:hover { color: #e2c4e4; border-color: rgba(180, 142, 173, 0.40); }
  .composer-ghost-pill.pill-status:hover { color: #9ee3f7; border-color: rgba(91, 192, 222, 0.40); }
  .composer-ghost-pill.pill-steer:hover { color: #f0ca86; border-color: rgba(224, 175, 104, 0.42); }
  .composer-time-chip {
    display: inline-flex; align-items: center; gap: 4px;
    color: #9294a0; font-family: var(--sans); font-size: 12px;
    padding: 2px 5px; user-select: none; white-space: nowrap;
  }
  .composer-mode-pill {
    display: inline-flex; align-items: center; gap: 5px;
    height: 27px; padding: 0 8px; border-radius: 7px;
    background: transparent; border: none; cursor: pointer; white-space: nowrap;
    color: #c2c4cf; font-family: var(--sans); font-size: 12.4px; font-weight: 500;
    transition: background 0.12s, color 0.12s;
  }
  .composer-mode-pill:hover { background: #23242b; color: #f0f0f5; }
  .composer-send-sq {
    display: inline-flex; align-items: center; justify-content: center;
    width: 31px; height: 31px; padding: 0; border-radius: 9px;
    background: #3a261f; border: 1px solid rgba(208, 125, 95, 0.25);
    color: #c8876f; cursor: pointer; flex-shrink: 0;
    transition: background 0.14s, color 0.14s, transform 0.1s, border-color 0.14s;
  }
  .composer-send-sq.has-text {
    background: #c96a4b; border-color: #dd7f60; color: #ffffff;
  }
  .composer-send-sq:hover:not(:disabled) {
    background: #d67454; border-color: #e68c6e; color: #ffffff;
  }
  .composer-send-sq:disabled { opacity: 0.48; cursor: default; }
  .composer-stop-sq {
    display: none; align-items: center; justify-content: center;
    width: 31px; height: 31px; padding: 0; border-radius: 9px;
    background: rgba(214, 79, 79, 0.20); border: 1px solid rgba(238, 104, 104, 0.52);
    color: #f48c8c; cursor: pointer; flex-shrink: 0;
    transition: background 0.12s, color 0.12s, border-color 0.12s;
  }
  .composer-stop-sq.is-running {
    display: inline-flex;
  }
  .composer-stop-sq:hover:not(:disabled) {
    background: rgba(224, 82, 82, 0.32); border-color: #ef7676; color: #fff;
  }
  .badge-user {
    background: rgba(224, 175, 104, 0.14); color: #e6bd7f; border-color: rgba(224, 175, 104, 0.34); font-weight: 600;
  }
  .turn-row.user-desk { border-left: 2.5px solid #e0af68; background: #16181e; }
  .turn-row.assistant-desk { border-left: 2.5px solid #54a362; background: #141818; }

  /* Composer */
  .composer {
    padding: 8px; background: var(--bg-panel); border-top: 1px solid var(--border);
    display: flex; flex-direction: column; gap: 5px; flex-shrink: 0;
  }
  .composer-row { display: flex; gap: 6px; }

  /* Modals */
  .modal-backdrop {
    display: none; position: fixed; inset: 0;
    background: rgba(6, 7, 9, 0.82); z-index: 100;
    align-items: center; justify-content: center; padding: 20px;
  }
  .modal-backdrop.open { display: flex; }
  .modal {
    background: var(--bg-panel); border: 1px solid var(--border-strong);
    border-radius: 7px; width: min(980px, 95vw); max-height: 90vh;
    display: flex; flex-direction: column; box-shadow: 0 20px 55px rgba(0, 0, 0, 0.75);
  }
  .modal-sm { width: min(610px, 95vw); }
  .modal-header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 10px 14px; background: var(--bg-header);
    border-bottom: 1px solid var(--border); border-radius: 7px 7px 0 0;
  }
  .modal-tabs {
    display: flex; gap: 4px; padding: 6px 14px; background: #131518;
    border-bottom: 1px solid var(--border);
  }
  .tab-btn {
    background: transparent; border: none; border-bottom: 2px solid transparent;
    color: var(--fg-muted); padding: 5px 10px; cursor: pointer; font-weight: 600;
  }
  .tab-btn.active { color: var(--fg-bright); border-bottom-color: var(--accent); }
  .modal-body {
    padding: 14px; overflow-y: auto; flex: 1; display: flex; flex-direction: column; gap: 10px;
  }
  .code-box {
    background: #0c0d0f; border: 1px solid var(--border);
    border-radius: 5px; padding: 10px; font-family: var(--mono); font-size: 11.5px;
    color: var(--fg-main); white-space: pre-wrap; word-break: break-word; line-height: 1.48;
    max-height: 420px; overflow-y: auto;
  }
  .final-answer-box {
    background: #13161b;
    border: 1px solid #2b313c; border-radius: 5px;
    padding: 11px; font-family: var(--mono); font-size: 11.5px;
    color: var(--fg-bright); white-space: pre-wrap; word-break: break-word; line-height: 1.5;
  }
  .error-explain-box {
    background: #151820;
    border: 1px solid #323846;
    border-left: 3px solid #dd953e;
    border-radius: 5px;
    padding: 9px 11px;
    display: flex;
    flex-direction: column;
    gap: 7px;
    margin-top: 5px;
  }
  .error-explain-box.is-stopped {
    background: #191518;
    border-color: rgba(235, 97, 97, 0.36);
    border-left-color: #eb6161;
  }
  .error-explain-box.is-continued {
    background: #15191e;
    border-color: rgba(221, 149, 62, 0.34);
    border-left-color: #dd953e;
  }
  .error-explain-head {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
    font-family: var(--mono); font-size: 11px; font-weight: 700;
  }
  .error-handling-pill {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 2px 8px; border-radius: 3px; font-family: var(--mono); font-size: 10.5px; font-weight: 700;
  }
  .error-handling-pill.continued {
    background: rgba(84, 163, 98, 0.16); color: #90cf9b; border: 1px solid rgba(84, 163, 98, 0.44);
  }
  .error-handling-pill.stopped {
    background: rgba(235, 97, 97, 0.18); color: #f28b8b; border: 1px solid rgba(235, 97, 97, 0.48);
  }
  .error-explain-grid {
    display: grid; grid-template-columns: 150px 1fr; gap: 5px 10px; align-items: baseline;
    font-size: 11.5px; line-height: 1.45;
  }
  @media (max-width: 760px) {
    .error-explain-grid { grid-template-columns: 1fr; }
  }
  .error-explain-lbl {
    font-family: var(--mono); font-size: 10.2px; font-weight: 700; text-transform: uppercase;
    color: var(--fg-muted); letter-spacing: 0.3px;
  }
  .error-explain-val {
    color: var(--fg-main); word-break: break-word;
  }
  .error-reason-code {
    font-family: var(--mono); font-size: 11px; color: #e2b58e;
    background: #0f1115; border: 1px solid #282d37; border-radius: 4px;
    padding: 5px 8px; white-space: pre-wrap; word-break: break-word;
  }
  .error-explain-box.is-stopped .error-reason-code {
    color: #f0a1a1; border-color: rgba(235, 97, 97, 0.28);
  }
  .turn-row { padding: 8px 10px; border-radius: 4px; background: #14161a; border: 1px solid var(--border); }
  .turn-row.user { border-left: 2px solid #8a7356; }
  .turn-row.assistant { border-left: 2px solid #576b85; }
  .kv-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px; }
  .kv-card { background: #14161a; border: 1px solid var(--border); border-radius: 4px; padding: 8px 10px; }
  .kv-label { font-size: 10.5px; color: var(--fg-muted); text-transform: uppercase; }
  .kv-val { font-family: var(--mono); font-size: 14px; font-weight: 600; color: var(--fg-bright); margin-top: 3px; }
  .form-group { display: flex; flex-direction: column; gap: 4px; }
  .form-group label { font-size: 11px; color: var(--fg-muted); font-weight: 600; }
  .empty-hint { color: var(--fg-muted); font-style: italic; text-align: center; padding: 20px 8px; }
</style>
</head>
<body>
<div class="app">
  <!-- TOP TELEMETRY & TOOLBAR (Calm, Scannable Layout) -->
  <header class="topbar">
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
      <div class="brand" id="brandHeader" title="Agent Desk local service">
        <span class="brand-dot" id="liveDot"></span>
        <span>AGENT DESK</span>
        <span class="brand-sub" id="portInfo" style="display:none"></span>
      </div>
      <div class="view-switcher" title="Switch view (W: Workbench, F: Flowchart, S: Sequence)">
        <button class="view-btn active" data-view="workbench" onclick="setViewMode('workbench')">&#8862; Workbench</button>
        <button class="view-btn" data-view="flowchart" onclick="setViewMode('flowchart')">&#9741; Flowchart</button>
        <button class="view-btn" data-view="sequence" onclick="setViewMode('sequence')">&#8645; Sequence</button>
        <button class="view-btn" data-view="split" onclick="setViewMode('split')">&#8863; Split</button>
      </div>
    </div>

    <div class="toolbar-actions">
      <div class="telemetry-bar" id="telemetryBar"></div>
      <select id="wsFilter" class="select-sm" title="Filter by Workspace">
        <option value="">All Workspaces</option>
      </select>
      <button class="btn" id="alertToggleBtn" onclick="toggleBrowserAlerts()" title="Toggle browser &amp; audio alerts">&#128276;</button>
      <button class="btn" onclick="openDefaultsModal()" title="Spawned Agent Default Model &amp; Effort">&#9881;</button>
      <button class="btn btn-primary" onclick="openDelegateModal()">+ Delegate</button>
    </div>
  </header>

  <!-- HUMAN DECISION GATE (needs_user) -->
  <section class="gate-banner" id="gateBanner"></section>

  <!-- FILE LEASE FENCE & GIT CONFLICT RADAR (Visible ONLY when leases or conflicts exist) -->
  <div class="radar-strip" id="radarStrip"></div>

  <!-- MAIN STAGE: PERSISTENT LEFT AGENT RELATIONS LIST + RIGHT ACTIVE VIEW -->
  <div class="main-stage">
    <!-- PERSISTENT LEFT PANEL (VISIBLE IN ALL VIEWS) -->
    <aside class="pane">
      <div class="pane-header">
        <span>Sessions <span id="peerCount" class="pane-subhint"></span></span>
        <button id="leftClearFocusBtn" class="btn btn-xs" style="display:none;text-transform:none" onclick="setFocusPeer('')">Clear Focus &times;</button>
      </div>
      <div class="pane-body" id="sessionsList"></div>
      <!-- BOTTOM-LEFT CORNER +/- FOLD/UNFOLD BAR -->
      <div class="left-corner-bar">
        <div class="fold-btn-group">
          <button type="button" id="btnUnfoldAll" class="fold-corner-btn active-state" onclick="setAllChildrenFolded(false)" title="Unfold all groups (+)">+</button>
          <button type="button" id="btnFoldAll" class="fold-corner-btn" onclick="setAllChildrenFolded(true)" title="Fold all groups (-)">&minus;</button>
        </div>
        <span id="foldStateHint" style="font-family:var(--mono);font-size:10.5px;color:var(--fg-muted)"></span>
      </div>
    </aside>

    <!-- DRAGGABLE VERTICAL SPLITTER: LEFT PANE <-> RIGHT STAGE -->
    <div class="v-resizer" id="leftPaneResizer" title="Drag to resize Sessions panel (double-click to reset)"></div>

    <!-- DYNAMIC RIGHT STAGE -->
    <div class="right-stage">
      <!-- 1. INTERACTIVE SVG FLOWCHART & INTRA-AGENT ACTIVITY REGION -->
      <section class="flowchart-region" id="flowchartRegion">
        <div class="flow-left-col">
          <!-- TOP TIME AXIS WITH EVENT MARKS & DUAL FROM/TO SLIDERS (Default: 3d stripe, 26h window) -->
          <div class="flow-time-bar" id="flowTimeAxisBar">
            <div class="flow-time-meta">
              <div class="time-preset-group" title="Timeline stripe max history span (default: 3 days)">
                <button type="button" class="time-preset-btn" id="axisSpanBtnFull" onclick="setFlowAxisSpan('full')">Full</button>
                <button type="button" class="time-preset-btn" id="axisSpanBtn7d" onclick="setFlowAxisSpan('7d')">7d</button>
                <button type="button" class="time-preset-btn active" id="axisSpanBtn3d" onclick="setFlowAxisSpan('3d')">3d</button>
                <button type="button" class="time-preset-btn" id="axisSpanBtn1d" onclick="setFlowAxisSpan('1d')">1d</button>
              </div>
              <span class="flow-start-picker" title="Start date &amp; time (click to pick from calendar)">
                <span class="flow-time-readout" id="flowTimeFromLbl" style="cursor:pointer" onclick="openFlowStartCalendar()">--:--</span>
                <span class="flow-cal-btn" title="Choose start date &amp; time from calendar">
                  &#128197;
                  <input type="datetime-local" id="flowStartDateInput" class="flow-cal-input" onchange="onFlowStartDateChange(this.value)" />
                </span>
              </span>
              <span>&rarr;</span>
              <span class="flow-time-readout is-live" id="flowTimeToLbl" style="cursor:pointer" onclick="resumeFlowTimeFollow()" title="Selected 'To' end time (click to resume LIVE follow)">LIVE</span>
              <span class="badge badge-count" id="flowTimeCountBadge" title="Events inside selected From..To time span">0/0</span>
            </div>
            <div class="flow-time-track-wrap" id="flowTimeTrackWrap"></div>
            <div class="flow-time-actions">
              <div class="time-preset-group" title="Quick visibility time span presets (default: last 26 hours)">
                <button type="button" class="time-preset-btn" id="presetBtn1h" onclick="setFlowTimePreset('1h')">1h</button>
                <button type="button" class="time-preset-btn active" id="presetBtn26h" onclick="setFlowTimePreset('26h')">26h</button>
                <button type="button" class="time-preset-btn" id="presetBtnAll" onclick="setFlowTimePreset('all')">All</button>
              </div>
              <button type="button" class="btn btn-xs btn-live-active" id="flowTimeLiveBtn" onclick="resumeFlowTimeFollow()" title="Follow live time changes">&#9679; LIVE</button>
              <select id="flowInactiveModeSel" class="select-sm" style="padding:1px 5px;font-size:10.5px;height:21px"
                      onchange="setFlowInactiveMode(this.value)"
                      title="What to do with inactive items outside the selected From..To visibility time span">
                <option value="remove" selected>Inactive: Remove</option>
                <option value="grayout">Inactive: Gray out</option>
              </select>
            </div>
          </div>

          <div class="flow-canvas-wrap" id="flowCanvasWrap">
            <div class="flow-legend">
              <label style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;color:var(--fg-bright)" title="Bundle all messages between the same pair of nodes into one connection line">
                <input type="checkbox" id="aggEdgesChk" checked onchange="setFlowAggregateEdges(this.checked)" />
                Aggregate
              </label>
              <label style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;color:var(--fg-bright)" title="Aggregate each message/request with its response(s) while keeping distinct messages as separate paths">
                <input type="checkbox" id="pairReqRespChk" onchange="setFlowPairReqResp(this.checked)" />
                Pair req+resp
              </label>
              <label style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;color:var(--fg-bright)" title="Show native subagents on diagrams">
                <input type="checkbox" id="showSubagentsChk" checked onchange="setSharedShowSubagents(this.checked)" />
                Subagents
              </label>
              <button type="button" class="btn btn-xs" id="flowZoomLbl" onclick="setFlowZoom(0)" title="Ctrl+Wheel to zoom; click to reset to 100%">100%</button>
              <button id="clearFocusBtn" class="btn btn-xs" style="display:none" onclick="setFocusPeer('')">Clear Focus &times;</button>
              <details class="pop-menu">
                <summary class="btn btn-xs" title="Canvas layout options">&ctdot;</summary>
                <div class="pop-panel align-left" style="min-width:190px">
                  <button type="button" class="btn btn-xs" style="text-align:left" onclick="toggleMaximizeFlowCanvas();this.closest('details').open=false" id="btnMaxFlow">&#10530; Expand / Restore Canvas</button>
                  <button type="button" class="btn btn-xs" style="text-align:left" onclick="setFlowZoom(0.15)">&#65291; Zoom In (+15%)</button>
                  <button type="button" class="btn btn-xs" style="text-align:left" onclick="setFlowZoom(-0.15)">&minus; Zoom Out (-15%)</button>
                  <button type="button" class="btn btn-xs" style="text-align:left" onclick="resetFlowLayout();this.closest('details').open=false">&#8634; Reset Node Positions</button>
                  <button type="button" class="btn btn-xs" style="text-align:left" onclick="attachAllFlowInitiators();this.closest('details').open=false">&#10010; Re-Attach All Groups</button>
                </div>
              </details>
              <details class="pop-menu">
                <summary class="btn btn-xs" title="Color legend &amp; canvas controls">?</summary>
                <div class="pop-panel align-left" style="min-width:255px">
                  <div style="font-weight:700;color:var(--fg-bright)">Edge Colors</div>
                  <div><span style="color:#e0af68">&#9644;&#9656;</span> PROMPT (user input &rarr; agent)</div>
                  <div><span style="color:#6292d9">&#9644;&#9656;</span> DISPATCH (task / request)</div>
                  <div><span style="color:#54a362">&#9644;&#9656;</span> RESPONSE / VERDICT / DONE / ANSWER</div>
                  <div><span style="color:#dd953e">&#9644;&#9656;</span> NEED_DATA / NEEDS_USER / QUESTION</div>
                  <div><span style="color:#eb6161">&#9644;&#9656;</span> ERROR / BLOCKED</div>
                  <div><span style="color:#7d8697">&#9644;&#9656;</span> CONTRACT / HANDOFF / SUBAGENT</div>
                  <div style="border-top:1px solid var(--border);padding-top:5px;color:var(--fg-muted)">
                    Drag canvas (or Space+Drag) to pan &middot; Ctrl+Wheel to zoom &middot; Drag node/frame to move &middot; &#9698; corner to resize
                  </div>
                </div>
              </details>
            </div>
            <div id="flowSvgContainer" style="padding: 4px 14px 16px 14px;"></div>
          </div>
        </div>

        <!-- DRAGGABLE VERTICAL SPLITTER: FLOWCHART CANVAS <-> RIGHT STEPS PANE -->
        <div class="v-resizer" id="flowRightResizer" title="Drag to resize Intra-Agent Work panel (double-click to toggle)"></div>

        <div class="pane" id="flowRightPane" style="border-left:none;border-right:none;overflow:hidden">
          <div class="pane-header">
            <span>Live Tool Steps</span>
            <span class="pane-subhint" id="seqSubhint"></span>
          </div>
          <div class="pane-body" id="sequenceTimeline"></div>
        </div>
      </section>

      <!-- DRAGGABLE HORIZONTAL SPLITTER IN SPLIT VIEW: FLOWCHART <-> WORKBENCH -->
      <div class="h-resizer" id="splitMidResizer" title="Drag to resize Flowchart height in Split view"></div>

      <!-- 2. INTERACTIVE SVG SEQUENCE DIAGRAM REGION (Scoped to Single Related Agent Group) -->
      <section class="sequence-region" id="sequenceRegion">
        <div class="flow-canvas-wrap" id="seqCanvasWrap">
          <div class="flow-legend">
            <span style="color:var(--fg-bright);font-weight:600">Group:</span>
            <select id="seqGroupSelect" class="select-sm" style="padding:2px 6px;font-size:11px" onchange="onSeqGroupChange()"></select>
            <label style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;color:var(--fg-bright)">
              <input type="checkbox" id="seqShowSubsChk" checked onchange="setSharedShowSubagents(this.checked)" />
              Subagents
            </label>
            <label style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;color:var(--fg-bright)">
              <input type="checkbox" id="seqNewestFirstChk" onchange="if(STATE)renderSequenceDiagram(STATE)" />
              Newest top
            </label>
            <button type="button" class="btn btn-xs" id="seqZoomLbl" onclick="setSeqZoom(0)" title="Ctrl+Wheel to zoom; click to reset 100%">100%</button>
            <button type="button" class="btn btn-xs" onclick="resetSeqActorOrder()" title="Reset actor column order">&#8634; Reset Order</button>
            <details class="pop-menu">
              <summary class="btn btn-xs" title="Sequence controls &amp; legend">?</summary>
              <div class="pop-panel align-left" style="min-width:250px">
                <div style="font-weight:700;color:var(--fg-bright)">Sequence Lifelines</div>
                <div><span style="color:#e0af68">&#9000;</span> User Input (@user) on far left</div>
                <div><span style="color:var(--gold)">&#9733;</span> Group Initiator next on left</div>
                <div><span>&#8599;</span> Dashed actor on right = external cross-group peer</div>
                <div style="border-top:1px solid var(--border);padding-top:5px;color:var(--fg-muted)">
                  Select any group or item in Left Pane to switch group &middot; Drag actor header left/right to reorder &middot; Ctrl+Wheel to zoom
                </div>
              </div>
            </details>
          </div>
          <div id="seqDiagramSvgContainer" style="padding: 4px 18px 24px 18px;"></div>
        </div>
      </section>

      <!-- 3. TASK BOARD + COMPACT WIRE FEED -->
      <main class="workbench" id="workbenchRegion">
        <!-- CENTER: CROSS-MODEL TASK & REVIEW BOARD -->
        <section class="pane">
          <div class="pane-header">
            <span>Task &amp; Cross-Review Board <span id="taskCount" class="pane-subhint"></span></span>
            <span class="pane-subhint">3-Sync-Point &middot; Contract-First</span>
          </div>
          <div class="filter-bar" id="taskFilters">
            <button class="chip-btn active" data-filter="all" onclick="setTaskFilter('all')">All</button>
            <button class="chip-btn" data-filter="hole_hunt" onclick="setTaskFilter('hole_hunt')">hole_hunt</button>
            <button class="chip-btn" data-filter="critique" onclick="setTaskFilter('critique')">critique</button>
            <button class="chip-btn" data-filter="code_review" onclick="setTaskFilter('code_review')">code_review</button>
            <button class="chip-btn" data-filter="research" onclick="setTaskFilter('research')">research</button>
            <button class="chip-btn" data-filter="ideate" onclick="setTaskFilter('ideate')">ideate</button>
            <button class="chip-btn" data-filter="implement" onclick="setTaskFilter('implement')">implement</button>
            <button class="chip-btn" data-filter="needs_user" onclick="setTaskFilter('needs_user')">needs_user</button>
          </div>
          <div class="pane-body" id="tasksList"></div>
        </section>

        <!-- DRAGGABLE VERTICAL SPLITTER: TASK BOARD <-> WIRE FEED -->
        <div class="v-resizer" id="wbRightResizer" title="Drag to resize Compact Wire Feed panel (double-click to reset)"></div>

        <!-- RIGHT: COMPACT WIRE PROTOCOL STREAM -->
        <section class="pane">
          <div class="pane-header">
            <span>Compact Wire Feed (&le;40 tok)</span>
            <span class="pane-subhint" id="msgStatsHint"></span>
          </div>
          <div class="pane-body" id="messagesList"></div>
          <form class="composer" onsubmit="sendQuickMsg(event)">
            <div class="composer-row">
              <input id="cmpTo" class="input-sm" placeholder="@peer or @all" value="@all" style="width:115px" required />
              <select id="cmpKind" class="select-sm">
                <option value="DISPATCH">DISPATCH</option>
                <option value="CONTEXT">CONTEXT</option>
                <option value="STATUS_REQ">STATUS_REQ</option>
                <option value="STATUS_REPLY">STATUS_REPLY</option>
                <option value="INTERRUPT">INTERRUPT</option>
                <option value="HANDOFF">HANDOFF</option>
                <option value="CONTRACT">CONTRACT</option>
                <option value="VERDICT">VERDICT</option>
                <option value="QUESTION">QUESTION</option>
                <option value="ANSWER">ANSWER</option>
              </select>
              <input id="cmpPtr" class="input-sm" placeholder="PTR: file.py#L1-30" style="flex:1" />
            </div>
            <div class="composer-row">
              <input id="cmpMsg" class="input-sm" placeholder="1-line message (<=140 chars, zero prose)" style="flex:1" required />
              <button type="submit" class="btn btn-primary">Send</button>
            </div>
          </form>
        </section>
      </main>

      <!-- DOCKED BOTTOM INSPECTOR PANEL (Replaces Popup Modals for All Selected Items) -->
      <section class="bottom-dock" id="bottomDock">
        <div class="dock-resizer" id="dockResizer" title="Drag to resize inspector panel"></div>
        <div class="dock-header">
          <div style="display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap">
            <strong id="smTitle" style="color:var(--fg-bright);font-size:12.5px;font-family:var(--mono)">Inspector</strong>
            <span id="smBadges"></span>
          </div>
          <div style="display:flex;align-items:center;gap:8px">
            <div class="dock-tabs" id="dockTabsBar">
              <button class="tab-btn" data-tab="edgecomm" id="edgeCommTabBtn" style="display:none" onclick="switchSessionTab('edgecomm')">Communications</button>
              <button class="tab-btn active" data-tab="transcript" onclick="switchSessionTab('transcript')">Final Response &amp; Transcript</button>
              <button class="tab-btn" data-tab="commands" onclick="switchSessionTab('commands')">Commands &amp; Tools</button>
              <button class="tab-btn" data-tab="bgtasks" onclick="switchSessionTab('bgtasks')">Background &amp; Stream Log</button>
              <button class="tab-btn" data-tab="resources" onclick="switchSessionTab('resources')">Resources &amp; Files</button>
              <button class="tab-btn" data-tab="pointer" id="ptrTabBtn" style="display:none" onclick="switchSessionTab('pointer')">Pointer / Artifact</button>
            </div>
            <div style="display:flex;gap:3px;align-items:center">
              <button class="btn btn-xs" onclick="setDockHeight(190)" title="Compact height">S</button>
              <button class="btn btn-xs" onclick="setDockHeight(295)" title="Medium height">M</button>
              <button class="btn btn-xs" onclick="setDockHeight(460)" title="Large height">L</button>
              <button class="btn btn-xs" onclick="closeBottomDock()" title="Hide bottom panel (Esc)">&#9662; Hide</button>
            </div>
          </div>
        </div>
        <div class="dock-body" id="smBody"></div>
        <form class="transcript-prompt-bar" id="smPromptBar" onsubmit="submitTranscriptPrompt(event)">
          <div class="composer-shell" id="smComposerShell">
            <!-- Top seamless text area + ghost suggestion + Tab keycap -->
            <div class="composer-editor-wrap" onclick="focusComposerInput(event)">
              <textarea id="smPromptInput" class="prompt-textarea" rows="1"
                        placeholder=""
                        onkeydown="onTranscriptPromptKeydown(event)"
                        oninput="onTranscriptPromptInput(this)"></textarea>
              <div class="composer-ghost-overlay" id="smGhostOverlay">
                <span class="composer-ghost-text" id="smGhostText">Summarize current progress and next concrete step</span>
                <kbd class="composer-tab-key" id="smGhostTabBtn" onclick="acceptPromptGhostSuggestion(event)" title="Press Tab (or click) to insert suggestion">Tab</kbd>
              </div>
            </div>

            <!-- Collapsible + PTR & advanced delivery/policy tray -->
            <div class="composer-ptr-tray" id="smPtrTray">
              <span style="font-family:var(--mono);font-size:10.5px;color:#d69072;font-weight:600">PTR</span>
              <input id="smPromptPtr" class="composer-ptr-input" placeholder="Attach file#L1-40 pointer(s), comma-separated..." oninput="onPromptPtrInput()" title="Optional comma-separated file#L1-40 pointer(s) to include" />
              <select id="smPromptMode" class="select-sm" style="padding:2px 6px;font-size:11px" onchange="syncTranscriptPromptControls()" title="Delivery mode">
                <option value="auto" id="smPromptAutoOpt">Auto</option>
                <option value="inbox">Live Hook</option>
                <option value="cli">CLI Turn</option>
              </select>
              <select id="smPromptPerm" class="select-sm" style="padding:2px 6px;font-size:11px" onchange="syncTranscriptPromptControls()" title="CLI permission policy">
                <option value="default">Policy: Default</option>
                <option value="readonly">Read-only</option>
                <option value="commands">Allow Cmds</option>
                <option value="full">Full (Edits+Cmds)</option>
              </select>
              <button type="button" class="btn btn-xs" onclick="toggleComposerPtrTray(false)" title="Close tray">&times;</button>
            </div>

            <!-- Subtle status / feedback toast line when active -->
            <div class="composer-status-strip" id="smStatusStrip">
              <span id="smPromptStatusHint"></span>
            </div>

            <!-- Bottom unified toolbar matching reference image -->
            <div class="composer-toolbar">
              <div class="composer-tools-left">
                <!-- 1. [ + ] Attach File Pointer / Context -->
                <button type="button" class="composer-icon-btn" id="smAttachPtrBtn" onclick="toggleComposerPtrTray()" title="Attach file#L1-40 pointer(s) (+)">
                  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round">
                    <line x1="8" y1="3" x2="8" y2="13"></line>
                    <line x1="3" y1="8" x2="13" y2="8"></line>
                  </svg>
                  <span class="composer-ptr-dot"></span>
                </button>

                <!-- 2. [ [/] ] Slash / Mid-Turn Actions Toggle -->
                <button type="button" class="composer-icon-btn is-active" id="smSlashMenuBtn" onclick="toggleComposerQuickActions()" title="Toggle mid-turn quick actions (+ Context, ? Status, Steer)">
                  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round">
                    <rect x="2.2" y="2.2" width="11.6" height="11.6" rx="3.2"></rect>
                    <line x1="9.6" y1="4.8" x2="6.4" y2="11.2"></line>
                  </svg>
                </button>

                <!-- 3. Circular Context / Cache Ring Gauge -->
                <span class="composer-ring-wrap" id="smCtxRingWrap" title="Session token load &amp; prompt cache hit %">
                  <svg id="smCtxRingSvg" width="18" height="18" viewBox="0 0 20 20" fill="none">
                    <circle cx="10" cy="10" r="7.2" stroke="#2d2e36" stroke-width="2.1"></circle>
                    <circle id="smCtxRingArc" cx="10" cy="10" r="7.2" stroke="#d47b5a" stroke-width="2.1"
                            stroke-linecap="round" stroke-dasharray="31 45.2" transform="rotate(-90 10 10)"></circle>
                  </svg>
                </span>

                <!-- 4. ● @agent Target Pill -->
                <span class="composer-agent-pill" id="smAgentPill" onclick="if(CURRENT_SESSION_TARGET&&CURRENT_SESSION_TARGET.peerId)setFocusPeer(CURRENT_SESSION_TARGET.peerId)" title="Target agent handle (click to toggle graph/board focus)">
                  <span class="composer-agent-dot" id="smAgentLiveDot"></span>
                  <span id="smPromptTargetLbl">@agent</span>
                </span>

                <!-- 5. Model + Effort Inline Label -->
                <button type="button" class="composer-model-pill" id="smModelEffortBtn" onclick="openDefaultsModal()" title="Active agent model &amp; reasoning effort (click to configure spawn defaults)">
                  <span class="composer-model-name" id="smComposerModelName">Model</span>
                  <span class="composer-model-effort" id="smComposerModelEffort">High</span>
                </button>

                <!-- Sleek Mid-Turn Quick Action Ghost Pills (+ Context, ? Status, Steer) -->
                <div class="composer-quick-actions" id="smQuickActionsWrap">
                  <button type="button" id="smAddContextBtn" class="composer-ghost-pill pill-ctx" onclick="addContextFromTranscript()" title="Add supplementary context or PTR to previous message / active task without interrupting tools">+ Context</button>
                  <button type="button" id="smAskStatusBtn" class="composer-ghost-pill pill-status" onclick="askAgentStatusFromTranscript()" title="Instant live telemetry snapshot + mid-turn STATUS_REQ (non-disruptive)">? Status</button>
                  <button type="button" id="smSteerBtn" class="composer-ghost-pill pill-steer" onclick="interruptAgentFromTranscript('steer')" title="Mid-turn Steer Interrupt: cancel in-flight tool &amp; pivot agent to instructions in box">&#9889; Steer</button>
                </div>
              </div>

              <div class="composer-tools-right">
                <!-- 1. Clock + Elapsed / Quiet Time -->
                <span class="composer-time-chip" id="smElapsedChip" title="Time since last session activity">
                  <svg width="13.5" height="13.5" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round">
                    <circle cx="8" cy="8" r="5.8"></circle>
                    <polyline points="8,4.7 8,8.1 10.4,9.6"></polyline>
                  </svg>
                  <span id="smElapsedLbl">now</span>
                </span>

                <!-- 2. Voice Dictation Mic -->
                <button type="button" class="composer-icon-btn" id="smVoiceMicBtn" onclick="toggleComposerVoiceDictation()" title="Voice dictation into prompt (Web Speech)">
                  <svg width="14.5" height="14.5" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round">
                    <rect x="5.6" y="2.1" width="4.8" height="7.4" rx="2.4"></rect>
                    <path d="M3.5 7.6a4.5 4.5 0 0 0 9 0"></path>
                    <line x1="8" y1="12.2" x2="8" y2="14.2"></line>
                  </svg>
                </button>

                <!-- 3. Waveform Live Activity Pulse / Instant Status -->
                <button type="button" class="composer-icon-btn" id="smWaveformBtn" onclick="askAgentStatusFromTranscript()" title="Check live agent pulse &amp; mid-turn status">
                  <svg width="14.5" height="14.5" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round">
                    <line x1="2.8" y1="6.8" x2="2.8" y2="9.2"></line>
                    <line x1="5.4" y1="4.2" x2="5.4" y2="11.8"></line>
                    <line x1="8.0" y1="2.5" x2="8.0" y2="13.5"></line>
                    <line x1="10.6" y1="4.8" x2="10.6" y2="11.2"></line>
                    <line x1="13.2" y1="6.5" x2="13.2" y2="9.5"></line>
                  </svg>
                </button>

                <!-- 4. (A) Auto Mode Pill (clean single-line pill matching reference image; click to cycle mode) -->
                <button type="button" class="composer-mode-pill" id="smModeCycleBtn" onclick="cycleComposerDeliveryMode()" title="Delivery mode (click to cycle Auto / Live Hook / CLI · Full, or click + for full options)">
                  <svg width="14.5" height="14.5" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.35">
                    <circle cx="8" cy="8" r="6"></circle>
                    <path d="M5.7 10.8L8 4.8l2.3 6M6.4 9.1h3.2" stroke-linecap="round" stroke-linejoin="round"></path>
                  </svg>
                  <span id="smComposerModeLbl">Auto</span>
                </button>

                <!-- 5. Stop (■) & Send (↑) Rounded-Square Action Buttons -->
                <button type="button" id="smAbortBtn" class="composer-stop-sq" onclick="interruptAgentFromTranscript('abort')" title="Immediate Stop / Abort Interrupt (■)">
                  <svg width="11" height="11" viewBox="0 0 12 12" fill="currentColor">
                    <rect x="2" y="2" width="8" height="8" rx="1.4"></rect>
                  </svg>
                </button>
                <button type="submit" id="smPromptSendBtn" class="composer-send-sq" title="Send message (Enter)">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
                    <line x1="8" y1="12.8" x2="8" y2="3.4"></line>
                    <polyline points="4.1,7.1 8,3.2 11.9,7.1"></polyline>
                  </svg>
                </button>
              </div>
            </div>
          </div>
        </form>
      </section>
    </div>
  </div>
</div>

<!-- CROSS-MODEL DELEGATE MODAL (With Model & Effort Dropdowns + Proposed Defaults) -->
<div class="modal-backdrop" id="delegateModal">
  <div class="modal modal-sm">
    <div class="modal-header">
      <strong id="dlModalHeading" style="color:var(--fg-bright)">Delegate Cross-Model Task / Critique / Review</strong>
      <button class="btn btn-xs" onclick="closeModal('delegateModal')">Esc &times;</button>
    </div>
    <form class="modal-body" onsubmit="submitDelegate(event)">
      <div class="composer-row">
        <div class="form-group" style="flex:1">
          <label>Source / Initiating Session (From @session)</label>
          <select id="dlCaller" class="select-sm" onchange="onDelegateCallerChange()"></select>
        </div>
        <div class="form-group" style="flex:1">
          <label>Delegation Direction / Target CLI</label>
          <select id="dlVendor" class="select-sm" onchange="onDelegateVendorOrKindChange()">
            <option value="agy">Spawn Antigravity (agy -p)</option>
            <option value="claude">Spawn Claude Code (claude -p)</option>
            <option value="peer">Send to Live Peer Inbox (@peer)</option>
            <option value="codex">Spawn Codex CLI</option>
          </select>
        </div>
      </div>

      <div id="dlPeerTargetRow" class="form-group" style="display:none">
        <label>Target Live Peer Handle</label>
        <input id="dlTargetPeer" class="input-sm" placeholder="e.g. cl-lead or cl-api or agy-review" />
      </div>

      <div class="composer-row" id="dlModelEffortRow">
        <div class="form-group" style="flex:1.4">
          <label>Spawned Agent Model (<span style="color:var(--gold)">&#9733; Proposed Default</span>)</label>
          <select id="dlModelSelect" class="select-sm" onchange="onDelegateModelChange()"></select>
        </div>
        <div class="form-group" style="flex:1">
          <label>Reasoning Effort</label>
          <select id="dlEffortSelect" class="select-sm"></select>
        </div>
      </div>

      <div class="composer-row">
        <div class="form-group" style="flex:1">
          <label>Task Type</label>
          <select id="dlKind" class="select-sm" onchange="onDelegateVendorOrKindChange()">
            <option value="critique">critique (Evaluate research / algorithm)</option>
            <option value="hole_hunt">hole_hunt (Find flaws, races &amp; edge cases)</option>
            <option value="code_review">code_review (Bug &amp; contract audit)</option>
            <option value="research">research (Fast technical investigation)</option>
            <option value="ideate">ideate (3 creative alternatives + trade-offs)</option>
            <option value="implement">implement (Write changes within lease)</option>
          </select>
        </div>
        <div class="form-group" style="flex:1.25">
          <label>Warm Subagent / Context Reuse (0 warmup &amp; cached tokens)</label>
          <select id="dlReuseSelect" class="select-sm" onchange="onDelegateReuseChange()">
            <option value="">+ Spawn fresh worker (clean context)</option>
          </select>
          <input id="dlResume" class="input-sm" style="display:none;margin-top:4px" placeholder="Paste custom session/conversation ID..." />
        </div>
      </div>

      <div class="composer-row" id="dlPermRow">
        <div class="form-group" style="flex:1.2">
          <label>Command &amp; Permission Policy</label>
          <select id="dlPermMode" class="select-sm">
            <option value="readonly">readonly (Sandbox + git/rg/ls + deny writes)</option>
            <option value="auto">auto (--mode auto + curl/python3 + browser)</option>
            <option value="commands">commands (Allow all command(*) + browser + /tmp)</option>
            <option value="full">full (--dangerously-skip-permissions / unrestricted)</option>
          </select>
        </div>
        <div class="form-group" style="flex:1.4">
          <label>Extra Allowed Commands / Rules (optional)</label>
          <input id="dlAllowCmds" class="input-sm" placeholder="e.g. curl, python3, execute_url(*), write_file(/tmp)" />
        </div>
      </div>

      <div class="form-group">
        <label>Concise Objective</label>
        <input id="dlTitle" class="input-sm" placeholder="e.g. Critique architecture & concurrency edge cases" required />
      </div>
      <div class="form-group">
        <label>Target Pointers (comma-separated file#L1-50, zero pasted code)</label>
        <input id="dlPtrs" class="input-sm" placeholder="e.g. docs/proposal.md, src/engine.py#L1-140" />
      </div>
      <div class="composer-row">
        <div class="form-group" style="flex:1">
          <label>Contract / Spec Pointer (optional)</label>
          <input id="dlContract" class="input-sm" placeholder="e.g. specs/spec.md" />
        </div>
        <div class="form-group" style="flex:1">
          <label>Workspace Directory</label>
          <input id="dlWorkspace" class="input-sm" placeholder="Repo root path" />
        </div>
      </div>
      <div class="form-group">
        <label>Focus Notes (optional)</label>
        <input id="dlNotes" class="input-sm" placeholder="Specific invariants, commits, or external paths to verify" />
      </div>

      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:6px">
        <label style="display:inline-flex;align-items:center;gap:5px;font-size:11px;color:var(--fg-muted);cursor:pointer">
          <input type="checkbox" id="dlSaveAsDefault" />
          Save chosen Model &amp; Effort as new default for this CLI
        </label>
        <div style="display:flex;gap:8px">
          <button type="button" class="btn" onclick="closeModal('delegateModal')">Cancel</button>
          <button type="submit" class="btn btn-primary">Dispatch Task</button>
        </div>
      </div>
    </form>
  </div>
</div>

<!-- SPAWN DEFAULTS SETTINGS MODAL (Change Default Model & Effort in UI) -->
<div class="modal-backdrop" id="defaultsModal">
  <div class="modal modal-sm">
    <div class="modal-header">
      <strong style="color:var(--fg-bright)">&#9881; Spawned Agent Default Model &amp; Effort</strong>
      <button class="btn btn-xs" onclick="closeModal('defaultsModal')">Esc &times;</button>
    </div>
    <form class="modal-body" onsubmit="saveDefaultsForm(event)">
      <div style="font-size:11.5px;color:var(--fg-muted);line-height:1.45">
        Configure the proposed default <b>Model</b> and <b>Reasoning Effort</b> used when spawning cross-model workers from the UI or via <code>desk delegate</code> (and proposed first by the <code>agent-desk</code> skill).
      </div>
      <div class="kv-card">
        <div style="font-weight:700;color:var(--agy);margin-bottom:8px">Antigravity Worker (agy -p)</div>
        <div class="composer-row">
          <div class="form-group" style="flex:1.4">
            <label>Default AGY Model</label>
            <select id="defAgyModel" class="select-sm" onchange="syncDefEfforts('agy')"></select>
          </div>
          <div class="form-group" style="flex:1">
            <label>Default AGY Effort</label>
            <select id="defAgyEffort" class="select-sm"></select>
          </div>
        </div>
        <div class="composer-row" style="margin-top:6px">
          <div class="form-group" style="flex:1.1">
            <label>Default AGY Command Policy</label>
            <select id="defAgyPermMode" class="select-sm">
              <option value="readonly">readonly (Sandbox + git/rg/ls)</option>
              <option value="auto">auto (Auto + curl/python3 + browser)</option>
              <option value="commands">commands (Allow all command(*) + browser)</option>
              <option value="full">full (--dangerously-skip-permissions)</option>
            </select>
          </div>
          <div class="form-group" style="flex:1.3">
            <label>Default Extra Allowed Cmds</label>
            <input id="defAgyAllowCmds" class="input-sm" placeholder="e.g. curl, python3, execute_url(*)" />
          </div>
        </div>
      </div>
      <div class="kv-card">
        <div style="font-weight:700;color:var(--claude);margin-bottom:8px">Claude Code Worker (claude -p)</div>
        <div class="composer-row">
          <div class="form-group" style="flex:1.4">
            <label>Default Claude Model</label>
            <select id="defClaudeModel" class="select-sm" onchange="syncDefEfforts('claude')"></select>
          </div>
          <div class="form-group" style="flex:1">
            <label>Default Claude Effort</label>
            <select id="defClaudeEffort" class="select-sm"></select>
          </div>
        </div>
        <div class="composer-row" style="margin-top:6px">
          <div class="form-group" style="flex:1.1">
            <label>Default Claude Command Policy</label>
            <select id="defClaudePermMode" class="select-sm">
              <option value="readonly">readonly (Read/Grep/Bash defaults)</option>
              <option value="auto">auto (--permission-mode auto)</option>
              <option value="commands">commands (Allow Bash + Web tools)</option>
              <option value="full">full (--dangerously-skip-permissions)</option>
            </select>
          </div>
          <div class="form-group" style="flex:1.3">
            <label>Default Extra Allowed Cmds</label>
            <input id="defClaudeAllowCmds" class="input-sm" placeholder="e.g. curl, pytest, python3" />
          </div>
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px">
        <button type="button" class="btn" onclick="closeModal('defaultsModal')">Cancel</button>
        <button type="submit" class="btn btn-primary">Save Proposed Defaults</button>
      </div>
    </form>
  </div>
</div>

<script>
const BOOT = __AGENT_DESK_BOOT__;
let STATE = null;
let VIEW_MODE = 'workbench'; // 'workbench' | 'flowchart' | 'sequence' | 'split'
let FOCUS_PEER = '';
let TASK_FILTER = 'all';
let CURRENT_MODAL_DETAIL = null;
let CURRENT_MODAL_TAB = 'transcript';
let ALERTS_ENABLED = true;
let SEEN_GATE_IDS = new Set();
let COLLAPSED_UNATTACHED = true;
let COLLAPSED_CHILDREN = {};   // peer_id -> bool (single unified fold state per tree node!)
let EXPANDED_SUBS = {};        // peer_id -> bool (show all >6 subagents when clicked)
let COLLAPSED_FOLDERS = {};    // unattached folder -> bool
let ALL_CHILDREN_FOLDED = false;
let SHOW_SUBAGENTS = true;     // shared across Flowchart and Sequence views
let ACTIVE_SEQ_GROUP_INITIATOR = '';
let DETACHED_FLOW_INITIATORS = new Set();
let FLOW_NODE_POS = {};   // nodeKey -> {x, y}
let FLOW_NODE_SIZE = {};  // nodeKey -> {w, h}
let FLOW_ZOOM = 1.0;
let SEQ_ZOOM = 1.0;
let FLOW_PAN = {x: 0, y: 0};
let SEQ_PAN = {x: 0, y: 0};
let LAST_FLOW_VB = {x: 0, y: 0, w: 0, h: 0, initialized: false};
let CANVAS_PAN = null;
const DEFAULT_FLOW_SPAN_SECONDS = 26 * 3600; // Default Flowchart visibility time span: last 26 hours
const DEFAULT_AXIS_SPAN_MODE = '3d';         // Default timeline stripe max history: 3 days
const AXIS_SPAN_SECONDS = { full: null, '7d': 7 * 86400, '3d': 3 * 86400, '1d': 1 * 86400 };
let FLOW_TIME_FILTER = {
  preset: '26h',             // '1h' | '26h' (default) | 'all' | 'custom'
  axisSpanMode: DEFAULT_AXIS_SPAN_MODE, // 'full' | '7d' | '3d' (default) | '1d'
  fromRelS: 26 * 3600,       // rolling relative lookback in seconds when non-null (default: 26h)
  fromTs: null,              // explicit start timestamp when preset === 'custom'
  toTs: null,                // null when followTo === true => follows live time automatically
  followTo: true,
  inactiveMode: 'remove',    // 'remove' (default) | 'grayout'
  axisMinTs: 0,
  axisMaxTs: 0,
  trackPadL: 12,
  trackUsableW: 500
};
let FLOW_TIME_DRAG = null;
let LAST_CANVAS_PAN_END_MS = 0;
let SPACE_PAN_HELD = false;
let FLOW_AGGREGATE_EDGES = true;
let FLOW_PAIR_REQ_RESP = false;
let FLOW_MAXIMIZED = false;
let FLOW_PREV_PANE_SIZES = null;
let FLOW_DRAG = null;
let LAST_FLOW_DRAG_END_MS = 0;
let LAST_FLOW_NODE_MAP = new Map();
let LAST_FLOW_CLUSTER_MEMBERS = new Map();
let LAST_FLOW_EDGE_MAP = new Map();
let CURRENT_EDGE_AGG_DATA = null;
let EDGE_COMM_NEWEST_FIRST = true;
let EDGE_COMM_TASK_FILTER = '';
let INLINE_EDGE_PTR_OPEN = {};   // commKey -> bool
let INLINE_EDGE_PTR_CACHE = {};  // ptrKey -> {header, text, loading}
let SEQ_ACTOR_ORDER = {};        // groupInitiator -> [actorId, ...]
let SEQ_DRAG = null;
let LAST_SEQ_DRAG_END_MS = 0;
let LAST_SEQ_RENDER_META = {groupKey: '', orderedActors: [], actorX: new Map(), colW: 228, leftPad: 96};

(function loadPersistedFlowLayout() {
  try {
    if (typeof localStorage !== 'undefined') {
      const saved = JSON.parse(localStorage.getItem('agent_desk_flow_layout_v1') || '{}');
      if (saved && typeof saved === 'object') {
        if (saved.pos && typeof saved.pos === 'object') FLOW_NODE_POS = saved.pos;
        if (saved.size && typeof saved.size === 'object') FLOW_NODE_SIZE = saved.size;
        if (typeof saved.zoom === 'number' && saved.zoom >= 0.45 && saved.zoom <= 2.4) FLOW_ZOOM = saved.zoom;
        if (typeof saved.seqZoom === 'number' && saved.seqZoom >= 0.45 && saved.seqZoom <= 2.4) SEQ_ZOOM = saved.seqZoom;
        if (typeof saved.aggEdges === 'boolean') FLOW_AGGREGATE_EDGES = saved.aggEdges;
        if (typeof saved.pairReqResp === 'boolean') FLOW_PAIR_REQ_RESP = saved.pairReqResp;
        if (FLOW_PAIR_REQ_RESP && FLOW_AGGREGATE_EDGES) FLOW_AGGREGATE_EDGES = false;
      }
      const seqSaved = JSON.parse(localStorage.getItem('agent_desk_seq_order_v1') || '{}');
      if (seqSaved && typeof seqSaved === 'object') {
        SEQ_ACTOR_ORDER = seqSaved;
      }
      const savedInactiveMode = localStorage.getItem('agent_desk_inactive_mode');
      if (savedInactiveMode === 'remove' || savedInactiveMode === 'grayout') {
        FLOW_TIME_FILTER.inactiveMode = savedInactiveMode;
      }
      const savedAxisSpan = localStorage.getItem('agent_desk_axis_span_v1');
      if (savedAxisSpan && Object.prototype.hasOwnProperty.call(AXIS_SPAN_SECONDS, savedAxisSpan)) {
        FLOW_TIME_FILTER.axisSpanMode = savedAxisSpan;
      }
      const panes = JSON.parse(localStorage.getItem('agent_desk_pane_sizes_v1') || '{}');
      if (panes && typeof panes === 'object' && document.documentElement && document.documentElement.style) {
        if (panes.leftW) document.documentElement.style.setProperty('--left-pane-w', panes.leftW + 'px');
        if (panes.flowRightW != null) document.documentElement.style.setProperty('--flow-right-w', panes.flowRightW + 'px');
        if (panes.wbRightW) document.documentElement.style.setProperty('--wb-right-w', panes.wbRightW + 'px');
        if (panes.splitFlowH) document.documentElement.style.setProperty('--split-flow-h', panes.splitFlowH + 'px');
      }
    }
  } catch (e) {}
})();

function saveFlowLayout() {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem('agent_desk_flow_layout_v1', JSON.stringify({
        pos: FLOW_NODE_POS,
        size: FLOW_NODE_SIZE,
        zoom: FLOW_ZOOM,
        seqZoom: SEQ_ZOOM,
        aggEdges: FLOW_AGGREGATE_EDGES,
        pairReqResp: FLOW_PAIR_REQ_RESP
      }));
    }
  } catch (e) {}
}

function saveSeqActorOrder() {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem('agent_desk_seq_order_v1', JSON.stringify(SEQ_ACTOR_ORDER));
    }
  } catch (e) {}
}

function resetSeqActorOrder() {
  const gk = ACTIVE_SEQ_GROUP_INITIATOR || LAST_SEQ_RENDER_META.groupKey;
  if (gk && SEQ_ACTOR_ORDER[gk]) {
    delete SEQ_ACTOR_ORDER[gk];
  } else {
    SEQ_ACTOR_ORDER = {};
  }
  resetCanvasPan('seqCanvasWrap', 'seqDiagramSvgContainer', SEQ_PAN);
  saveSeqActorOrder();
  if (STATE) renderSequenceDiagram(STATE);
}

function moveSeqActor(actorId, delta) {
  const gk = LAST_SEQ_RENDER_META.groupKey;
  const cur = (LAST_SEQ_RENDER_META.orderedActors || []).slice();
  const idx = cur.indexOf(actorId);
  if (!gk || idx < 0) return;
  const nextIdx = Math.max(0, Math.min(cur.length - 1, idx + delta));
  if (nextIdx === idx) return;
  cur.splice(idx, 1);
  cur.splice(nextIdx, 0, actorId);
  SEQ_ACTOR_ORDER[gk] = cur;
  saveSeqActorOrder();
  if (STATE) renderSequenceDiagram(STATE);
}

function wasRecentSeqDrag() {
  return (Date.now() - LAST_SEQ_DRAG_END_MS) < 200;
}

function startSeqActorDrag(ev, actorId) {
  if (ev.button !== 0) return;
  const meta = LAST_SEQ_RENDER_META;
  if (!meta || !meta.groupKey || !meta.actorX.has(actorId) || (meta.orderedActors || []).length < 2) return;
  ev.stopPropagation();
  const cx = meta.actorX.get(actorId);
  SEQ_DRAG = {
    groupKey: meta.groupKey,
    actorId,
    origOrder: meta.orderedActors.slice(),
    startClientX: ev.clientX,
    origCenterX: cx,
    dragCenterX: cx,
    colW: meta.colW || 228,
    leftPad: meta.leftPad || 96,
    moved: false,
    rafPending: false
  };
  document.body.style.cursor = 'grabbing';
}

function setFlowAggregateEdges(checked) {
  FLOW_AGGREGATE_EDGES = Boolean(checked);
  if (FLOW_AGGREGATE_EDGES) FLOW_PAIR_REQ_RESP = false;
  const chk = document.getElementById('aggEdgesChk');
  if (chk && chk.checked !== FLOW_AGGREGATE_EDGES) chk.checked = FLOW_AGGREGATE_EDGES;
  const pchk = document.getElementById('pairReqRespChk');
  if (pchk && pchk.checked !== FLOW_PAIR_REQ_RESP) pchk.checked = FLOW_PAIR_REQ_RESP;
  saveFlowLayout();
  if (STATE && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) {
    renderFlowchartAndSequence(STATE);
  }
}

function setFlowPairReqResp(checked) {
  FLOW_PAIR_REQ_RESP = Boolean(checked);
  if (FLOW_PAIR_REQ_RESP) FLOW_AGGREGATE_EDGES = false;
  const chk = document.getElementById('aggEdgesChk');
  if (chk && chk.checked !== FLOW_AGGREGATE_EDGES) chk.checked = FLOW_AGGREGATE_EDGES;
  const pchk = document.getElementById('pairReqRespChk');
  if (pchk && pchk.checked !== FLOW_PAIR_REQ_RESP) pchk.checked = FLOW_PAIR_REQ_RESP;
  saveFlowLayout();
  if (STATE && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) {
    renderFlowchartAndSequence(STATE);
  }
}

function fmtTimelineStamp(ts, multiDay, withSec) {
  if (!ts) return '--:--';
  const dt = new Date(ts * 1000);
  const pad2 = n => String(n).padStart(2, '0');
  const hms = `${pad2(dt.getHours())}:${pad2(dt.getMinutes())}${withSec ? ':' + pad2(dt.getSeconds()) : ''}`;
  if (!multiDay) return hms;
  return `${pad2(dt.getDate())}.${pad2(dt.getMonth() + 1)} ${hms}`;
}

function setSharedShowSubagents(checked) {
  SHOW_SUBAGENTS = Boolean(checked);
  ['showSubagentsChk', 'seqShowSubsChk'].forEach(id => {
    const el = document.getElementById(id);
    if (el && el.checked !== SHOW_SUBAGENTS) el.checked = SHOW_SUBAGENTS;
  });
  if (STATE) {
    if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
    if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
  }
}

function setFlowTimePreset(preset) {
  if (preset === '1h') {
    FLOW_TIME_FILTER.preset = '1h';
    FLOW_TIME_FILTER.fromRelS = 3600;
    FLOW_TIME_FILTER.fromTs = null;
    FLOW_TIME_FILTER.toTs = null;
    FLOW_TIME_FILTER.followTo = true;
  } else if (preset === 'all') {
    FLOW_TIME_FILTER.preset = 'all';
    FLOW_TIME_FILTER.fromRelS = null;
    FLOW_TIME_FILTER.fromTs = null;
    FLOW_TIME_FILTER.toTs = null;
    FLOW_TIME_FILTER.followTo = true;
  } else {
    FLOW_TIME_FILTER.preset = '26h';
    FLOW_TIME_FILTER.fromRelS = DEFAULT_FLOW_SPAN_SECONDS;
    FLOW_TIME_FILTER.fromTs = null;
    FLOW_TIME_FILTER.toTs = null;
    FLOW_TIME_FILTER.followTo = true;
  }
  syncTimePresetButtons();
  if (STATE) {
    if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
    if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
    renderSessions(STATE);
  }
}

function syncTimePresetButtons() {
  const p = FLOW_TIME_FILTER.preset;
  const map = {'1h': 'presetBtn1h', '26h': 'presetBtn26h', 'all': 'presetBtnAll'};
  Object.entries(map).forEach(([k, id]) => {
    const btn = document.getElementById(id);
    if (btn) btn.classList.toggle('active', p === k);
  });
  syncAxisSpanButtons();
}

function syncAxisSpanButtons() {
  const m = FLOW_TIME_FILTER.axisSpanMode || DEFAULT_AXIS_SPAN_MODE;
  const map = {full: 'axisSpanBtnFull', '7d': 'axisSpanBtn7d', '3d': 'axisSpanBtn3d', '1d': 'axisSpanBtn1d'};
  Object.entries(map).forEach(([k, id]) => {
    const btn = document.getElementById(id);
    if (btn) btn.classList.toggle('active', m === k);
  });
}

function setFlowAxisSpan(mode) {
  const eff = Object.prototype.hasOwnProperty.call(AXIS_SPAN_SECONDS, mode) ? mode : DEFAULT_AXIS_SPAN_MODE;
  FLOW_TIME_FILTER.axisSpanMode = eff;
  const spanSec = AXIS_SPAN_SECONDS[eff];
  if (spanSec != null && FLOW_TIME_FILTER.fromTs != null) {
    const nowSec = Date.now() / 1000;
    const minAllowed = nowSec - spanSec;
    if (FLOW_TIME_FILTER.fromTs < minAllowed) {
      FLOW_TIME_FILTER.fromTs = minAllowed;
    }
  }
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem('agent_desk_axis_span_v1', eff);
    }
  } catch (e) {}
  syncAxisSpanButtons();
  if (STATE) {
    if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
    if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
    renderSessions(STATE);
  }
}

function fmtLocalDatetimeInput(ts) {
  if (!ts) return '';
  const dt = new Date(ts * 1000);
  const pad2 = n => String(n).padStart(2, '0');
  return `${dt.getFullYear()}-${pad2(dt.getMonth() + 1)}-${pad2(dt.getDate())}T${pad2(dt.getHours())}:${pad2(dt.getMinutes())}`;
}

function openFlowStartCalendar() {
  const inp = document.getElementById('flowStartDateInput');
  if (!inp) return;
  try {
    if (typeof inp.showPicker === 'function') {
      inp.showPicker();
      return;
    }
  } catch (e) {}
  if (typeof inp.focus === 'function') inp.focus();
  if (typeof inp.click === 'function') inp.click();
}

function onFlowStartDateChange(val) {
  if (!val) return;
  const ms = Date.parse(val);
  if (!Number.isFinite(ms)) return;
  const pickedTs = ms / 1000;
  FLOW_TIME_FILTER.fromRelS = null;
  FLOW_TIME_FILTER.fromTs = pickedTs;
  FLOW_TIME_FILTER.preset = 'custom';
  if (!FLOW_TIME_FILTER.followTo && FLOW_TIME_FILTER.toTs != null && FLOW_TIME_FILTER.toTs < pickedTs) {
    FLOW_TIME_FILTER.followTo = true;
    FLOW_TIME_FILTER.toTs = null;
  }
  syncTimePresetButtons();
  if (STATE) {
    if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
    if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
    renderSessions(STATE);
  }
}

function computeTimeBoundsAndWindow(data, explicitTsList) {
  const nowSec = Date.now() / 1000;
  let axisMinTs, axisMaxTs;
  if (FLOW_TIME_DRAG) {
    axisMinTs = FLOW_TIME_DRAG.axisMin;
    axisMaxTs = FLOW_TIME_DRAG.axisMax;
  } else {
    const tsArr = Array.isArray(explicitTsList) ? explicitTsList.filter(ts => ts > 0) : [];
    if (!tsArr.length && data) {
      (data.messages || []).forEach(m => { if (m.created_at > 0) tsArr.push(m.created_at); });
      (data.tasks || []).forEach(t => {
        if (t.created_at > 0) tsArr.push(t.created_at);
        if (t.updated_at > 0) tsArr.push(t.updated_at);
      });
      Object.values((data && data.agent_activities) || {}).forEach(a => {
        (a.subagents || []).forEach(sb => { if (sb.updated_at > 0) tsArr.push(sb.updated_at); });
      });
    }
    axisMaxTs = tsArr.length ? Math.max(Math.max(...tsArr), nowSec) : nowSec;
    const spanMode = FLOW_TIME_FILTER.axisSpanMode || DEFAULT_AXIS_SPAN_MODE;
    const maxSpanSec = Object.prototype.hasOwnProperty.call(AXIS_SPAN_SECONDS, spanMode)
      ? AXIS_SPAN_SECONDS[spanMode]
      : (3 * 86400);
    if (maxSpanSec != null) {
      axisMinTs = axisMaxTs - maxSpanSec;
    } else if (tsArr.length) {
      axisMinTs = Math.min(...tsArr);
    } else {
      axisMinTs = axisMaxTs - 3 * 86400;
    }
    if (FLOW_TIME_FILTER.fromTs != null && FLOW_TIME_FILTER.fromTs < axisMinTs) {
      axisMinTs = FLOW_TIME_FILTER.fromTs;
    }
    if (axisMaxTs - axisMinTs < 15) axisMinTs = axisMaxTs - 60;
  }

  const effTo = (FLOW_TIME_FILTER.followTo || FLOW_TIME_FILTER.toTs == null)
    ? axisMaxTs
    : Math.max(axisMinTs, Math.min(axisMaxTs, FLOW_TIME_FILTER.toTs));

  let rawCutoffFrom;
  if (FLOW_TIME_FILTER.fromRelS != null) {
    rawCutoffFrom = effTo - FLOW_TIME_FILTER.fromRelS;
  } else if (FLOW_TIME_FILTER.fromTs != null) {
    rawCutoffFrom = FLOW_TIME_FILTER.fromTs;
  } else {
    rawCutoffFrom = axisMinTs;
  }
  const effFrom = Math.max(axisMinTs, Math.min(effTo, rawCutoffFrom));
  // Filtered whenever a relative window (like 26h), custom From slider, or non-live To trims items!
  const isTimeFiltered = Boolean(
    FLOW_TIME_FILTER.fromRelS != null
    || (effFrom > axisMinTs + 1.0)
    || !FLOW_TIME_FILTER.followTo
  );
  return {nowSec, axisMinTs, axisMaxTs, effFrom, effTo, rawCutoffFrom, isTimeFiltered};
}

function setFlowInactiveMode(mode) {
  FLOW_TIME_FILTER.inactiveMode = (mode === 'grayout') ? 'grayout' : 'remove';
  const sel = document.getElementById('flowInactiveModeSel');
  if (sel && sel.value !== FLOW_TIME_FILTER.inactiveMode) sel.value = FLOW_TIME_FILTER.inactiveMode;
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem('agent_desk_inactive_mode', FLOW_TIME_FILTER.inactiveMode);
    }
  } catch (e) {}
  if (STATE) {
    renderSessions(STATE);
    if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
    if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
  }
}

function getActiveSpanInfo(data, precomputedWin) {
  const win = precomputedWin || computeTimeBoundsAndWindow(data);
  const {nowSec, axisMinTs, axisMaxTs, effFrom, effTo, rawCutoffFrom, isTimeFiltered} = win;
  const filterFloorTs = FLOW_TIME_FILTER.fromRelS != null ? rawCutoffFrom : effFrom;
  const inactiveMode = (FLOW_TIME_FILTER.inactiveMode === 'grayout') ? 'grayout' : 'remove';
  const aliases = (data && data.initiator_aliases) || {};
  const messages = (data && data.messages) || [];
  const tasks = (data && data.tasks) || [];
  const peers = (data && data.peers) || [];
  const activities = (data && data.agent_activities) || {};

  const activePeers = new Set();
  const everCommPeers = new Set();

  messages.forEach(m => {
    const fRaw = canonicalPeer(m.from_peer, aliases);
    const tRaw = canonicalPeer(m.to_peer, aliases);
    const f = ['user', 'human', 'desk-ui'].includes(fRaw) ? 'user' : fRaw;
    const t = ['user', 'human', 'desk-ui'].includes(tRaw) ? 'user' : tRaw;
    if (f) everCommPeers.add(f);
    if (t && t !== '@all' && t !== 'all') everCommPeers.add(t);
    const ts = m.created_at || 0;
    if (!ts || (ts >= filterFloorTs - 0.5 && ts <= effTo + 0.5)) {
      if (f) activePeers.add(f);
      if (t && t !== '@all' && t !== 'all') activePeers.add(t);
    }
  });

  tasks.forEach(t => {
    const cRaw = canonicalPeer(t.creator_peer, aliases);
    const c = ['user', 'human', 'desk-ui'].includes(cRaw) ? 'user' : cRaw;
    const a = canonicalPeer(t.assignee_peer, aliases);
    if (c) everCommPeers.add(c);
    if (a) everCommPeers.add(a);
    const tStart = t.created_at || t.updated_at || 0;
    const tEnd = t.status === 'running' ? Math.max(nowSec, tStart) : (t.updated_at || tStart);
    if (!tStart || (tStart <= effTo + 0.5 && tEnd >= filterFloorTs - 0.5)) {
      if (c) activePeers.add(c);
      if (a) activePeers.add(a);
    }
  });

  Object.entries(activities).forEach(([pid, act]) => {
    (act.subagents || []).forEach(sb => {
      const ts = sb.updated_at || 0;
      if (!ts || (ts >= filterFloorTs - 0.5 && ts <= effTo + 0.5) || (!sb.finished && FLOW_TIME_FILTER.followTo)) {
        activePeers.add('sub:' + sb.subagent_id);
        activePeers.add(sb.subagent_id);
        activePeers.add(pid);
      }
    });
  });

  peers.forEach(p => {
    if (!everCommPeers.has(p.peer_id)) {
      const ts = p.last_seen_at || p.created_at || 0;
      if (ts >= filterFloorTs - 0.5 && ts <= effTo + 0.5) {
        activePeers.add(p.peer_id);
      }
    }
  });

  return {
    isTimeFiltered,
    inactiveMode,
    removeInactive: isTimeFiltered && inactiveMode !== 'grayout',
    grayoutInactive: isTimeFiltered && inactiveMode === 'grayout',
    effFrom,
    effTo,
    filterFloorTs,
    axisMinTs,
    axisMaxTs,
    activePeers
  };
}

function resumeFlowTimeFollow() {
  FLOW_TIME_FILTER.followTo = true;
  FLOW_TIME_FILTER.toTs = null;
  if (STATE) {
    if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
    if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
    renderSessions(STATE);
  }
}

function resetFlowTimeSpan() {
  setFlowTimePreset('all');
}

function startFlowTimeDrag(ev, mode) {
  if (ev.button !== 0) return;
  const wrap = document.getElementById('flowTimeTrackWrap');
  if (!wrap || typeof wrap.getBoundingClientRect !== 'function') return;
  ev.stopPropagation();
  ev.preventDefault();
  const rect = wrap.getBoundingClientRect();
  const axisMin = FLOW_TIME_FILTER.axisMinTs || (Date.now() / 1000 - 300);
  const axisMax = Math.max(axisMin + 1, FLOW_TIME_FILTER.axisMaxTs || (Date.now() / 1000));
  const padL = FLOW_TIME_FILTER.trackPadL || 12;
  const usableW = Math.max(80, (rect.width || wrap.clientWidth || 520) - padL * 2);
  const curTo = FLOW_TIME_FILTER.followTo || FLOW_TIME_FILTER.toTs == null
    ? axisMax
    : Math.max(axisMin, Math.min(axisMax, FLOW_TIME_FILTER.toTs));
  const curFrom = FLOW_TIME_FILTER.fromRelS != null
    ? Math.max(axisMin, Math.min(curTo, curTo - FLOW_TIME_FILTER.fromRelS))
    : (FLOW_TIME_FILTER.fromTs == null ? axisMin : Math.max(axisMin, Math.min(curTo, FLOW_TIME_FILTER.fromTs)));

  let activeMode = mode;
  if (mode === 'track') {
    const clickLocalX = ev.clientX - rect.left;
    const fromX = padL + ((curFrom - axisMin) / (axisMax - axisMin)) * usableW;
    const toX = padL + ((curTo - axisMin) / (axisMax - axisMin)) * usableW;
    activeMode = Math.abs(clickLocalX - fromX) <= Math.abs(clickLocalX - toX) ? 'from' : 'to';
  }

  FLOW_TIME_DRAG = {
    mode: activeMode,
    rectLeft: rect.left,
    padL,
    usableW,
    axisMin,
    axisMax,
    startClientX: ev.clientX,
    origFrom: curFrom,
    origTo: curTo,
    rafPending: false
  };
  document.body.style.cursor = activeMode === 'window' ? 'grabbing' : 'ew-resize';
  if (mode === 'track') {
    updateFlowTimeDragAt(ev.clientX);
    if (STATE) {
      renderFlowchartAndSequence(STATE);
      renderSessions(STATE);
    }
  }
}

function updateFlowTimeDragAt(clientX) {
  if (!FLOW_TIME_DRAG) return;
  const d = FLOW_TIME_DRAG;
  const span = Math.max(1, d.axisMax - d.axisMin);
  const END_SNAP_PX = 7;
  const START_SNAP_PX = 5;
  const localX = clientX - d.rectLeft;
  const clampedRatio = Math.max(0, Math.min(1, (localX - d.padL) / d.usableW));
  const ptrTs = d.axisMin + clampedRatio * span;

  if (d.mode === 'from') {
    FLOW_TIME_FILTER.fromRelS = null;
    FLOW_TIME_FILTER.preset = 'custom';
    const curTo = FLOW_TIME_FILTER.followTo || FLOW_TIME_FILTER.toTs == null ? d.axisMax : FLOW_TIME_FILTER.toTs;
    if (localX <= d.padL + START_SNAP_PX) {
      FLOW_TIME_FILTER.fromTs = null;
      if (FLOW_TIME_FILTER.followTo) FLOW_TIME_FILTER.preset = 'all';
    } else {
      FLOW_TIME_FILTER.fromTs = Math.max(d.axisMin, Math.min(curTo, ptrTs));
    }
  } else if (d.mode === 'to') {
    if (FLOW_TIME_FILTER.fromRelS != null) {
      FLOW_TIME_FILTER.fromTs = Math.max(d.axisMin, d.origFrom);
      FLOW_TIME_FILTER.fromRelS = null;
    }
    FLOW_TIME_FILTER.preset = 'custom';
    const curFrom = FLOW_TIME_FILTER.fromTs == null ? d.axisMin : FLOW_TIME_FILTER.fromTs;
    if (localX >= d.padL + d.usableW - END_SNAP_PX) {
      // Positioned at the right end -> automatically resume following live time changes!
      FLOW_TIME_FILTER.followTo = true;
      FLOW_TIME_FILTER.toTs = null;
      if (FLOW_TIME_FILTER.fromTs == null) FLOW_TIME_FILTER.preset = 'all';
    } else {
      FLOW_TIME_FILTER.followTo = false;
      FLOW_TIME_FILTER.toTs = Math.max(curFrom, Math.min(d.axisMax, ptrTs));
    }
  } else if (d.mode === 'window') {
    FLOW_TIME_FILTER.fromRelS = null;
    FLOW_TIME_FILTER.preset = 'custom';
    const dxRatio = (clientX - d.startClientX) / d.usableW;
    const winDur = Math.max(0, d.origTo - d.origFrom);
    let nextFrom = d.origFrom + dxRatio * span;
    let nextTo = nextFrom + winDur;
    if (nextFrom <= d.axisMin) {
      nextFrom = d.axisMin;
      nextTo = Math.min(d.axisMax, nextFrom + winDur);
    }
    const endSnapTs = (END_SNAP_PX / d.usableW) * span;
    if (nextTo >= d.axisMax - endSnapTs) {
      nextTo = d.axisMax;
      nextFrom = Math.max(d.axisMin, d.axisMax - winDur);
      FLOW_TIME_FILTER.followTo = true;
      FLOW_TIME_FILTER.toTs = null;
    } else {
      FLOW_TIME_FILTER.followTo = false;
      FLOW_TIME_FILTER.toTs = nextTo;
    }
    FLOW_TIME_FILTER.fromTs = (nextFrom <= d.axisMin + (START_SNAP_PX / d.usableW) * span) ? null : nextFrom;
  }
  syncTimePresetButtons();
}

function renderFlowTimelineAxis(allEvents, effFrom, effTo, axisMinTs, axisMaxTs, kindColors) {
  const wrap = document.getElementById('flowTimeTrackWrap');
  const fromLbl = document.getElementById('flowTimeFromLbl');
  const toLbl = document.getElementById('flowTimeToLbl');
  const cntBadge = document.getElementById('flowTimeCountBadge');
  const liveBtn = document.getElementById('flowTimeLiveBtn');
  if (!wrap) return;

  const span = Math.max(1, axisMaxTs - axisMinTs);
  const dMin = new Date(axisMinTs * 1000);
  const dMax = new Date(axisMaxTs * 1000);
  const multiDay = dMin.toDateString() !== dMax.toDateString();
  const isLive = Boolean(FLOW_TIME_FILTER.followTo);
  const isNarrowed = (FLOW_TIME_FILTER.fromRelS != null) || (FLOW_TIME_FILTER.fromTs != null) || !isLive;
  syncTimePresetButtons();

  if (fromLbl) {
    fromLbl.textContent = fmtTimelineStamp(effFrom, multiDay, true);
  }
  const startInp = document.getElementById('flowStartDateInput');
  if (startInp && document.activeElement !== startInp) {
    const wantVal = fmtLocalDatetimeInput(effFrom);
    if (startInp.value !== wantVal) startInp.value = wantVal;
  }
  if (toLbl) {
    toLbl.textContent = isLive
      ? `LIVE · ${fmtTimelineStamp(effTo, false, true)}`
      : fmtTimelineStamp(effTo, multiDay, true);
    toLbl.classList.toggle('is-live', isLive);
  }
  const activeCount = allEvents.filter(ev => !ev.ts || (ev.ts >= effFrom - 0.5 && ev.ts <= effTo + 0.5)).length;
  if (cntBadge) {
    cntBadge.textContent = isNarrowed ? `${activeCount}/${allEvents.length}` : `${allEvents.length} ev`;
  }
  if (liveBtn) {
    liveBtn.textContent = isLive ? '● LIVE' : '▶ Follow';
    liveBtn.classList.toggle('btn-live-active', isLive);
  }
  const modeSel = document.getElementById('flowInactiveModeSel');
  if (modeSel && modeSel.value !== FLOW_TIME_FILTER.inactiveMode) {
    modeSel.value = FLOW_TIME_FILTER.inactiveMode;
  }

  const trackW = Math.max(220, wrap.clientWidth || 620);
  const trackH = 34;
  const PAD_L = 12;
  const usableW = Math.max(80, trackW - PAD_L * 2);
  FLOW_TIME_FILTER.trackPadL = PAD_L;
  FLOW_TIME_FILTER.trackUsableW = usableW;

  const tsToX = ts => PAD_L + Math.max(0, Math.min(1, (ts - axisMinTs) / span)) * usableW;
  const fromX = Math.round(tsToX(effFrom) * 10) / 10;
  const toX = Math.round(tsToX(effTo) * 10) / 10;
  const winW = Math.max(2, toX - fromX);

  // Nice axis scale ticks (5 to 7 ticks)
  const tickCount = Math.max(3, Math.min(7, Math.floor(usableW / 115)));
  const ticksSvg = [];
  for (let i = 0; i <= tickCount; i++) {
    const ratio = i / tickCount;
    const tVal = axisMinTs + ratio * span;
    const tx = Math.round((PAD_L + ratio * usableW) * 10) / 10;
    const anchor = i === 0 ? 'start' : (i === tickCount ? 'end' : 'middle');
    const lbl = fmtTimelineStamp(tVal, multiDay, span <= 900);
    ticksSvg.push(`
      <line x1="${tx}" y1="12" x2="${tx}" y2="15" stroke="#414856" stroke-width="1" />
      <text x="${tx}" y="9.5" text-anchor="${anchor}" fill="#858d9b" font-family="monospace" font-size="8.8">${esc(lbl)}</text>
    `);
  }

  // Event marks along the time axis (colored by event kind, bright inside From..To, dimmed outside)
  const marksSvg = allEvents.filter(ev => ev.ts > 0).map(ev => {
    const mx = Math.round(tsToX(ev.ts) * 10) / 10;
    const inSpan = ev.ts >= (effFrom - 0.5) && ev.ts <= (effTo + 0.5);
    const col = kindColors[ev.kind] || '#6292d9';
    const tip = `${fmtTimelineStamp(ev.ts, multiDay, true)} · ${ev.kind}${ev.task_id ? ' ' + ev.task_id : ''} (@${ev.from} → @${ev.to})`;
    return `
      <g>
        <title>${esc(tip)}</title>
        <line x1="${mx}" y1="${inSpan ? '13.5' : '16.5'}" x2="${mx}" y2="${inSpan ? '28.5' : '25.5'}"
              stroke="${col}" stroke-width="${inSpan ? '1.85' : '1.25'}" opacity="${inSpan ? '0.96' : '0.24'}" />
        ${inSpan ? `<circle cx="${mx}" cy="13.5" r="1.7" fill="${col}" />` : ''}
      </g>
    `;
  }).join('');

  const toStroke = isLive ? '#68b46e' : '#91bee8';
  const toFill = isLive ? '#19261d' : '#1b222e';
  const windowDragAttr = isNarrowed
    ? `class="flow-time-window-grab" onmousedown="startFlowTimeDrag(event,'window')"`
    : '';

  wrap.innerHTML = `
    <svg width="${trackW}" height="${trackH}" viewBox="0 0 ${trackW} ${trackH}" xmlns="http://www.w3.org/2000/svg"
         onmousedown="startFlowTimeDrag(event,'track')" style="display:block;user-select:none">
      ${ticksSvg.join('')}
      <!-- Base timeline rail -->
      <rect x="${PAD_L}" y="15" width="${usableW}" height="13" rx="3" fill="#0d0f12" stroke="#313744" stroke-width="1" />
      <!-- Active From..To selected time window -->
      <rect ${windowDragAttr} x="${fromX}" y="14" width="${winW}" height="15" rx="2"
            fill="rgba(98, 146, 217, 0.18)" stroke="${isLive ? '#476e55' : '#4a6ba0'}" stroke-width="1" />
      <!-- Event marks -->
      ${marksSvg}
      <!-- FROM left bracket slider handle (extends left of fromX so FROM & TO never collide even at 0s span) -->
      <g class="flow-time-handle" onmousedown="startFlowTimeDrag(event,'from')">
        <title>From: ${esc(fmtTimelineStamp(effFrom, multiDay, true))} (drag to filter start time)</title>
        <rect x="${fromX - 13}" y="10" width="18" height="23" fill="transparent" />
        <line x1="${fromX}" y1="12" x2="${fromX}" y2="31" stroke="#91bee8" stroke-width="1.6" />
        <rect class="handle-body" x="${fromX - 9}" y="12.5" width="9" height="18" rx="2.5" fill="#1b212b" stroke="#80b0eb" stroke-width="1.1" />
        <line x1="${fromX - 5.5}" y1="17" x2="${fromX - 5.5}" y2="26" stroke="#acc9f5" stroke-width="1" />
        <line x1="${fromX - 3}" y1="17" x2="${fromX - 3}" y2="26" stroke="#acc9f5" stroke-width="1" />
      </g>
      <!-- TO right bracket slider handle (extends right of toX; position at right end to follow live time) -->
      <g class="flow-time-handle" onmousedown="startFlowTimeDrag(event,'to')">
        <title>To: ${isLive ? 'LIVE (following time changes)' : esc(fmtTimelineStamp(effTo, multiDay, true) + ' — drag to right end to follow time again')}</title>
        <rect x="${toX - 5}" y="10" width="18" height="23" fill="transparent" />
        <line x1="${toX}" y1="12" x2="${toX}" y2="31" stroke="${toStroke}" stroke-width="1.6" />
        <rect class="handle-body" x="${toX}" y="12.5" width="9" height="18" rx="2.5" fill="${toFill}" stroke="${toStroke}" stroke-width="1.15" />
        ${isLive
          ? `<circle cx="${toX + 4.5}" cy="21.5" r="2.2" fill="#68b46e" class="pulse-dot" />`
          : `<line x1="${toX + 3}" y1="17" x2="${toX + 3}" y2="26" stroke="#acc9f5" stroke-width="1" />
             <line x1="${toX + 5.5}" y1="17" x2="${toX + 5.5}" y2="26" stroke="#acc9f5" stroke-width="1" />`}
      </g>
    </svg>
  `;
}

function wasRecentCanvasPan() {
  return (Date.now() - LAST_CANVAS_PAN_END_MS) < 220;
}

function measureNaturalMaxScroll(wrap, cont, panObj) {
  if (!wrap) return {maxX: 0, maxY: 0};
  const svgEl = (cont && typeof cont.querySelector === 'function') ? cont.querySelector('svg') : null;
  const svgW = svgEl ? (parseFloat(svgEl.getAttribute('width')) || svgEl.clientWidth || 0) : 0;
  const svgH = svgEl ? (parseFloat(svgEl.getAttribute('height')) || svgEl.clientHeight || 0) : 0;
  const rawMaxX = Math.max(0, (wrap.scrollWidth || 0) - Math.max(0, panObj.x) - (wrap.clientWidth || 0));
  const rawMaxY = Math.max(0, (wrap.scrollHeight || 0) - Math.max(0, panObj.y) - (wrap.clientHeight || 0));
  return {
    maxX: Math.max(0, svgW ? (svgW + 32 - (wrap.clientWidth || 0)) : 0, rawMaxX),
    maxY: Math.max(0, svgH ? (svgH + 58 - (wrap.clientHeight || 0)) : 0, rawMaxY)
  };
}

function applyCanvasVisualOffset(wrap, cont, panObj, targetVisX, targetVisY, maxScrollX, maxScrollY) {
  if (!wrap) return;
  // Unlimited 2D canvas panning — zero artificial overscroll bounds
  const vx = Math.round(targetVisX);
  const vy = Math.round(targetVisY);

  let desiredSL = 0;
  if (vx < 0) desiredSL = Math.min(maxScrollX, -vx);
  let desiredST = 0;
  if (vy < 0) desiredST = Math.min(maxScrollY, -vy);

  if (cont && cont.style) cont.style.transform = '';
  wrap.scrollLeft = desiredSL;
  wrap.scrollTop = desiredST;
  const actualSL = wrap.scrollLeft || 0;
  const actualST = wrap.scrollTop || 0;
  panObj.x = vx + actualSL;
  panObj.y = vy + actualST;
  if (cont && cont.style) {
    cont.style.transform = (panObj.x || panObj.y) ? `translate(${panObj.x}px, ${panObj.y}px)` : '';
  }
  if (wrap.style) {
    const gx = ((vx % 18) + 18) % 18;
    const gy = ((vy % 18) + 18) % 18;
    wrap.style.backgroundPosition = `${gx}px ${gy}px`;
  }
}

function resetCanvasPan(wrapId, contId, panObj) {
  panObj.x = 0;
  panObj.y = 0;
  const cont = document.getElementById(contId);
  if (cont && cont.style) cont.style.transform = '';
  const wrap = document.getElementById(wrapId);
  if (wrap) {
    wrap.scrollLeft = 0;
    wrap.scrollTop = 0;
    if (wrap.style) wrap.style.backgroundPosition = '';
  }
}

function resetFlowLayout() {
  FLOW_NODE_POS = {};
  FLOW_NODE_SIZE = {};
  FLOW_ZOOM = 1.0;
  LAST_FLOW_VB = {x: 0, y: 0, w: 0, h: 0, initialized: false};
  resetCanvasPan('flowCanvasWrap', 'flowSvgContainer', FLOW_PAN);
  saveFlowLayout();
  const zLbl = document.getElementById('flowZoomLbl');
  if (zLbl) zLbl.textContent = '100%';
  if (STATE) renderFlowchartAndSequence(STATE);
}

function setFlowZoom(delta, focalEvent) {
  const oldZ = FLOW_ZOOM;
  const oldVbX = LAST_FLOW_VB.initialized ? LAST_FLOW_VB.x : 0;
  const oldVbY = LAST_FLOW_VB.initialized ? LAST_FLOW_VB.y : 0;
  if (delta === 0) {
    FLOW_ZOOM = 1.0;
    LAST_FLOW_VB = {x: 0, y: 0, w: 0, h: 0, initialized: false};
    resetCanvasPan('flowCanvasWrap', 'flowSvgContainer', FLOW_PAN);
  } else {
    FLOW_ZOOM = Math.max(0.25, Math.min(3.0, Math.round((FLOW_ZOOM + delta) * 100) / 100));
  }
  const zLbl = document.getElementById('flowZoomLbl');
  if (zLbl) zLbl.textContent = Math.round(FLOW_ZOOM * 100) + '%';
  saveFlowLayout();

  const wrap = document.getElementById('flowCanvasWrap');
  const cont = document.getElementById('flowSvgContainer');
  let focal = null;
  if (delta !== 0 && focalEvent && wrap && typeof wrap.getBoundingClientRect === 'function' && oldZ !== FLOW_ZOOM) {
    const r = wrap.getBoundingClientRect();
    const curVx = focalEvent.clientX - r.left;
    const curVy = focalEvent.clientY - r.top;
    const oldVisX = FLOW_PAN.x - (wrap.scrollLeft || 0);
    const oldVisY = FLOW_PAN.y - (wrap.scrollTop || 0);
    focal = {
      curVx,
      curVy,
      worldX: oldVbX + (curVx - oldVisX) / oldZ,
      worldY: oldVbY + (curVy - oldVisY) / oldZ
    };
  }
  if (STATE) renderFlowchartAndSequence(STATE);
  if (focal && wrap) {
    const newVbX = LAST_FLOW_VB.initialized ? LAST_FLOW_VB.x : 0;
    const newVbY = LAST_FLOW_VB.initialized ? LAST_FLOW_VB.y : 0;
    const ms = measureNaturalMaxScroll(wrap, cont, FLOW_PAN);
    applyCanvasVisualOffset(
      wrap,
      cont,
      FLOW_PAN,
      focal.curVx - (focal.worldX - newVbX) * FLOW_ZOOM,
      focal.curVy - (focal.worldY - newVbY) * FLOW_ZOOM,
      ms.maxX,
      ms.maxY
    );
  }
}

function setSeqZoom(delta, focalEvent) {
  const oldZ = SEQ_ZOOM;
  if (delta === 0) {
    SEQ_ZOOM = 1.0;
    resetCanvasPan('seqCanvasWrap', 'seqDiagramSvgContainer', SEQ_PAN);
  } else {
    SEQ_ZOOM = Math.max(0.45, Math.min(2.3, Math.round((SEQ_ZOOM + delta) * 100) / 100));
  }
  const zLbl = document.getElementById('seqZoomLbl');
  if (zLbl) zLbl.textContent = Math.round(SEQ_ZOOM * 100) + '%';
  saveFlowLayout();

  const wrap = document.getElementById('seqCanvasWrap');
  const cont = document.getElementById('seqDiagramSvgContainer');
  let focal = null;
  if (delta !== 0 && focalEvent && wrap && typeof wrap.getBoundingClientRect === 'function' && oldZ !== SEQ_ZOOM) {
    const r = wrap.getBoundingClientRect();
    const curVx = focalEvent.clientX - r.left;
    const curVy = focalEvent.clientY - r.top;
    const oldVisX = SEQ_PAN.x - (wrap.scrollLeft || 0);
    const oldVisY = SEQ_PAN.y - (wrap.scrollTop || 0);
    focal = {curVx, curVy, diagX: (curVx - oldVisX) / oldZ, diagY: (curVy - oldVisY) / oldZ};
  }
  if (STATE) renderSequenceDiagram(STATE);
  if (focal && wrap) {
    const ms = measureNaturalMaxScroll(wrap, cont, SEQ_PAN);
    applyCanvasVisualOffset(wrap, cont, SEQ_PAN, focal.curVx - focal.diagX * SEQ_ZOOM, focal.curVy - focal.diagY * SEQ_ZOOM, ms.maxX, ms.maxY);
  }
}

function toggleMaximizeFlowCanvas() {
  const rootStyle = document.documentElement.style;
  const btn = document.getElementById('btnMaxFlow');
  if (!FLOW_MAXIMIZED) {
    FLOW_PREV_PANE_SIZES = {
      left: rootStyle.getPropertyValue('--left-pane-w') || '355px',
      right: rootStyle.getPropertyValue('--flow-right-w') || '300px'
    };
    rootStyle.setProperty('--left-pane-w', '210px');
    rootStyle.setProperty('--flow-right-w', '0px');
    FLOW_MAXIMIZED = true;
    if (btn) btn.textContent = '⤡ Restore';
  } else {
    rootStyle.setProperty('--left-pane-w', (FLOW_PREV_PANE_SIZES && FLOW_PREV_PANE_SIZES.left) || '355px');
    rootStyle.setProperty('--flow-right-w', (FLOW_PREV_PANE_SIZES && FLOW_PREV_PANE_SIZES.right) || '300px');
    FLOW_MAXIMIZED = false;
    if (btn) btn.textContent = '⤢ Expand';
  }
  if (STATE) renderFlowchartAndSequence(STATE);
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function shortPath(p) {
  if (!p) return 'global';
  const parts = String(p).replace(/\/+$/, '').split('/').filter(Boolean);
  return parts.slice(-1)[0] || p;
}

function fmtAgo(ts) {
  if (!ts) return '-';
  const d = Math.max(0, Math.round(Date.now()/1000 - ts));
  if (d < 60) return d + 's ago';
  if (d < 3600) return Math.floor(d/60) + 'm ago';
  return Math.floor(d/3600) + 'h ago';
}

function fmtClock(ts) {
  if (!ts) return '';
  const dt = new Date(ts * 1000);
  return dt.toTimeString().slice(0, 8);
}

function vendorColor(v) {
  const lv = String(v || '').toLowerCase();
  if (lv.includes('claude')) return '#d99c7b';
  if (lv.includes('agy') || lv.includes('antigravity')) return '#82b2ee';
  if (lv.includes('human') || lv.includes('user')) return '#e0af68';
  return '#8e96a5';
}

function vendorBadge(v) {
  const lv = String(v || '').toLowerCase();
  if (lv.includes('claude')) return '<span class="badge badge-claude">CLAUDE</span>';
  if (lv.includes('agy') || lv.includes('antigravity')) return '<span class="badge badge-agy">AGY</span>';
  if (lv.includes('human') || lv.includes('user')) return '<span class="badge badge-user">USER</span>';
  return '<span class="badge badge-other">' + esc((v || 'PEER').toUpperCase()) + '</span>';
}

function canonicalPeer(rawId, aliases) {
  if (!rawId) return '';
  return (aliases && aliases[rawId]) ? aliases[rawId] : rawId;
}

function renderPtrChips(ptrStr, ws) {
  if (!ptrStr || ptrStr === '-') return '';
  return String(ptrStr).split(',').filter(Boolean).map(p => {
    const clean = p.trim();
    const shortLabel = clean.split('/').slice(-2).join('/');
    return `<span class="badge badge-ptr" onclick="event.stopPropagation();previewPointer('${esc(clean)}','${esc(ws||'')}')">PTR:${esc(shortLabel)}</span>`;
  }).join(' ');
}

function setViewMode(mode) {
  VIEW_MODE = mode;
  document.querySelectorAll('.view-switcher .view-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.view === mode);
  });
  const fc = document.getElementById('flowchartRegion');
  const sq = document.getElementById('sequenceRegion');
  const wb = document.getElementById('workbenchRegion');
  const splitRes = document.getElementById('splitMidResizer');
  fc.className = 'flowchart-region';
  sq.className = 'sequence-region';
  wb.className = 'workbench';
  if (splitRes) splitRes.className = 'h-resizer';

  if (mode === 'flowchart') {
    fc.className = 'flowchart-region visible';
    wb.className = 'workbench hidden-wb';
    if (STATE) renderFlowchartAndSequence(STATE);
  } else if (mode === 'sequence') {
    sq.className = 'sequence-region visible';
    wb.className = 'workbench hidden-wb';
    if (STATE) renderSequenceDiagram(STATE);
  } else if (mode === 'split') {
    fc.className = 'flowchart-region split-top';
    if (splitRes) splitRes.className = 'h-resizer visible';
    wb.className = 'workbench';
    if (STATE) renderFlowchartAndSequence(STATE);
  }
  if (STATE) renderSessions(STATE);
}

function setFocusPeer(peerId) {
  FOCUS_PEER = (FOCUS_PEER === peerId) ? '' : peerId;
  ['clearFocusBtn', 'leftClearFocusBtn'].forEach(id => {
    const btn = document.getElementById(id);
    if (btn) btn.style.display = FOCUS_PEER ? 'inline-block' : 'none';
  });
  if (FOCUS_PEER && STATE) {
    const tr = findTreeForPeer(buildInitiatorTrees(STATE), FOCUS_PEER);
    if (tr) ACTIVE_SEQ_GROUP_INITIATOR = tr.initiator;
  }
  if (STATE) {
    renderSessions(STATE);
    renderTasks(STATE.tasks || [], STATE.workers || []);
    renderMessages(STATE.messages || []);
    if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
    if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
  }
}

function playAlertChime() {
  if (!ALERTS_ENABLED) return;
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [587.33, 880].forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.07, ctx.currentTime + idx * 0.11);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + idx * 0.11 + 0.18);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(ctx.currentTime + idx * 0.11);
      osc.stop(ctx.currentTime + idx * 0.11 + 0.19);
    });
  } catch (e) {}
}

function toggleBrowserAlerts() {
  ALERTS_ENABLED = !ALERTS_ENABLED;
  const btn = document.getElementById('alertToggleBtn');
  if (btn) {
    btn.innerHTML = ALERTS_ENABLED ? '&#128276;' : '&#128277;';
    btn.style.opacity = ALERTS_ENABLED ? '1' : '0.55';
    btn.title = 'Browser & audio alerts: ' + (ALERTS_ENABLED ? 'ON' : 'OFF');
  }
  if (ALERTS_ENABLED && 'Notification' in window && Notification.permission === 'default') {
    Notification.requestPermission();
  }
}

function shortModelLabel(raw) {
  if (!raw) return '';
  return String(raw)
    .replace(/^claude-/i, '')
    .replace(/^gemini-4-/i, 'g4-')
    .slice(0, 22);
}

/* ---------------- 1-INITIATOR-PER-GROUP HIERARCHY ENGINE (NO UNION-FIND MERGING) ---------------- */

function buildInitiatorTrees(data) {
  const wsEl = document.getElementById('wsFilter');
  const wsFilter = wsEl ? wsEl.value : '';

  // Prefer precomputed server-side 1-initiator-per-group hierarchy when available
  if (data && Array.isArray(data.initiator_groups)) {
    return data.initiator_groups.filter(g => !wsFilter || !g.workspace || g.workspace === wsFilter);
  }

  // Deterministic client fallback (identical 1-initiator-per-group + min(created_at) ownership + crossRefs)
  const aliases = (data && data.initiator_aliases) || {};
  const activities = (data && data.agent_activities) || {};
  const reserved = new Set(['', 'user', 'queue', 'desk-ui', 'human', 'system', 'all', '@all']);
  const peersMap = new Map();

  ((data && data.peers) || []).forEach(p => {
    if (!p.peer_id || reserved.has(p.peer_id)) return;
    peersMap.set(p.peer_id, {
      ...p,
      is_initiator: false,
      is_delegated_worker: p.transport === 'headless',
      parent_peer: '',
      parent_rel: '',
      owned_tasks: [],
      children: [],
      subagents: ((activities[p.peer_id] || {}).subagents || [])
    });
  });

  const tasksAsc = (((data && data.tasks) || []).slice()).sort((a, b) =>
    ((a.created_at || 0) - (b.created_at || 0)) || String(a.task_id || '').localeCompare(String(b.task_id || ''))
  );
  const createdAny = new Set();
  const participatedAny = new Set();

  tasksAsc.forEach(t => {
    const c = canonicalPeer(t.creator_peer, aliases);
    const a = canonicalPeer(t.assignee_peer, aliases);
    if (c && !reserved.has(c)) { createdAny.add(c); participatedAny.add(c); }
    if (a && !reserved.has(a)) participatedAny.add(a);
    [c, a].forEach(pid => {
      if (pid && !reserved.has(pid) && !peersMap.has(pid)) {
        const vGuess = pid.includes('claude') ? 'claude' : (pid.includes('agy') ? 'agy' : 'cli');
        peersMap.set(pid, {
          peer_id: pid, vendor: vGuess, role: pid === c ? 'lead' : 'worker',
          transport: pid === c ? 'cli' : 'headless',
          session_id: '', pid: 0, cwd: t.workspace || '',
          status: 'idle', last_seen_at: t.updated_at || t.created_at, unread_count: 0,
          is_initiator: false, is_delegated_worker: pid !== c,
          parent_peer: '', parent_rel: '', owned_tasks: [], children: [], subagents: []
        });
      }
    });
  });

  ((data && data.messages) || []).forEach(m => {
    const f = canonicalPeer(m.from_peer, aliases);
    const to = canonicalPeer(m.to_peer, aliases);
    if (f && !reserved.has(f)) participatedAny.add(f);
    if (to && !reserved.has(to)) participatedAny.add(to);
  });

  peersMap.forEach((p, pid) => {
    if (!p.is_delegated_worker && (createdAny.has(pid) || p.role === 'lead' || (p.subagents && p.subagents.length > 0) || participatedAny.has(pid))) {
      p.is_initiator = true;
    }
  });

  tasksAsc.forEach(t => {
    const c = canonicalPeer(t.creator_peer, aliases);
    const a = canonicalPeer(t.assignee_peer, aliases);
    if (!a || reserved.has(a) || !peersMap.has(a)) return;
    const child = peersMap.get(a);
    if (child.is_initiator) return;
    if (c && !reserved.has(c) && c !== a && peersMap.has(c)) {
      if (!child.parent_peer) {
        child.parent_peer = c;
        child.parent_rel = `${t.task_id} · ${t.kind}`;
      }
      if (child.parent_peer === c) {
        if (t.task_id && !child.owned_tasks.includes(t.task_id)) child.owned_tasks.push(t.task_id);
        child.parent_rel = `${t.task_id} · ${t.kind}`;
      }
    }
  });

  const ownerGroup = new Map();
  peersMap.forEach((p, pid) => {
    if (p.is_initiator) {
      ownerGroup.set(pid, pid);
      return;
    }
    let cur = pid;
    const seen = new Set([pid]);
    let rootCand = '';
    for (let hop = 0; hop < 10; hop++) {
      const node = peersMap.get(cur);
      const par = node ? node.parent_peer : '';
      if (!par || seen.has(par) || !peersMap.has(par)) break;
      seen.add(par);
      cur = par;
      if (peersMap.get(cur).is_initiator) { rootCand = cur; break; }
    }
    if (rootCand) ownerGroup.set(pid, rootCand);
    else if (cur !== pid && peersMap.has(cur)) ownerGroup.set(pid, cur);
    else if (participatedAny.has(pid)) ownerGroup.set(pid, pid);
  });

  const membersByGroup = new Map();
  ownerGroup.forEach((gid, pid) => {
    if (!membersByGroup.has(gid)) membersByGroup.set(gid, []);
    membersByGroup.get(gid).push(peersMap.get(pid));
  });

  const refsByGroup = new Map();
  membersByGroup.forEach((_, gid) => refsByGroup.set(gid, new Map()));

  function recordRef(srcG, targetPeer, targetG, dir, tid, ts) {
    if (!refsByGroup.has(srcG) || !peersMap.has(targetPeer)) return;
    const gMap = refsByGroup.get(srcG);
    const tp = peersMap.get(targetPeer);
    let rec = gMap.get(targetPeer);
    if (!rec) {
      rec = {
        peer_id: targetPeer,
        target_group: targetG,
        is_initiator: Boolean(tp.is_initiator),
        vendor: tp.vendor || '',
        dir,
        task_ids: [],
        msg_count: 0,
        last_ts: ts || 0
      };
      gMap.set(targetPeer, rec);
    } else {
      if (rec.dir !== dir) rec.dir = 'both';
      if ((ts || 0) > rec.last_ts) rec.last_ts = ts || 0;
    }
    if (tid && tid !== '-' && !rec.task_ids.includes(tid)) rec.task_ids.push(tid);
    else rec.msg_count += 1;
  }

  tasksAsc.forEach(t => {
    const c = canonicalPeer(t.creator_peer, aliases);
    const a = canonicalPeer(t.assignee_peer, aliases);
    const gc = ownerGroup.get(c) || '';
    const ga = ownerGroup.get(a) || '';
    if (gc && ga && gc !== ga) {
      const ts = t.updated_at || t.created_at || 0;
      recordRef(gc, a, ga, 'out', t.task_id, ts);
      recordRef(ga, c, gc, 'in', t.task_id, ts);
    }
  });

  ((data && data.messages) || []).forEach(m => {
    const f = canonicalPeer(m.from_peer, aliases);
    const to = canonicalPeer(m.to_peer, aliases);
    if (!f || !to || reserved.has(to)) return;
    const gf = ownerGroup.get(f) || '';
    const gt = ownerGroup.get(to) || '';
    if (gf && gt && gf !== gt) {
      const tid = (m.task_id && m.task_id !== '-') ? m.task_id : '';
      recordRef(gf, to, gt, 'out', tid, m.created_at || 0);
      recordRef(gt, f, gf, 'in', tid, m.created_at || 0);
    }
  });

  const groups = [];
  let idx = 0;
  membersByGroup.forEach((rawMembers, gid) => {
    const byId = new Map(rawMembers.map(m => [m.peer_id, {...m, owner_group: gid, children: []}]));
    const roots = [];
    byId.forEach(m => {
      if (m.parent_peer && m.parent_peer !== m.peer_id && byId.has(m.parent_peer)) {
        byId.get(m.parent_peer).children.push(m);
      } else {
        roots.push(m);
      }
    });
    roots.sort((a, b) =>
      (Number(b.peer_id === gid) - Number(a.peer_id === gid)) ||
      (Number(b.is_initiator) - Number(a.is_initiator)) ||
      (b.children.length - a.children.length)
    );
    const leadRoot = roots[0];
    const ws = (leadRoot && leadRoot.cwd) || (rawMembers.find(m => m.cwd) || {}).cwd || '';
    const memberSet = new Set(Array.from(byId.keys()));
    const relTasks = ((data && data.tasks) || []).filter(t =>
      memberSet.has(canonicalPeer(t.creator_peer, aliases)) || memberSet.has(canonicalPeer(t.assignee_peer, aliases))
    );
    const totalSubagents = rawMembers.reduce((acc, m) => acc + ((m.subagents || []).length), 0);
    const crossRefs = Array.from((refsByGroup.get(gid) || new Map()).values()).sort((a, b) =>
      (Number(b.is_initiator) - Number(a.is_initiator)) || ((b.last_ts || 0) - (a.last_ts || 0))
    );
    groups.push({
      id: 'tree-' + (idx++),
      initiator: leadRoot ? leadRoot.peer_id : gid,
      isInitiatorTree: Boolean(leadRoot && leadRoot.is_initiator),
      workspace: ws,
      wsShort: ws ? shortPath(ws) : 'global',
      members: Array.from(byId.values()),
      roots,
      tasks: relTasks,
      totalSubagents,
      crossRefs
    });
  });

  groups.sort((a, b) =>
    (b.tasks.length - a.tasks.length) ||
    (Number(b.isInitiatorTree) - Number(a.isInitiatorTree)) ||
    (b.totalSubagents - a.totalSubagents)
  );
  return groups.filter(g => !wsFilter || !g.workspace || g.workspace === wsFilter);
}

/* ---------------- REFRESH & TELEMETRY ---------------- */

async function refreshState() {
  try {
    const r = await fetch('/api/state?msg_limit=200');
    const data = await r.json();
    if (!data.ok) return;
    STATE = data;
    document.getElementById('liveDot').style.background = 'var(--green)';
    const portEl = document.getElementById('portInfo');
    if (portEl) portEl.textContent = `127.0.0.1:${BOOT.port} · pid ${BOOT.pid}`;
    const brandEl = document.getElementById('brandHeader');
    if (brandEl) brandEl.title = `Agent Desk · 127.0.0.1:${BOOT.port} (pid ${BOOT.pid})`;
    updateWorkspaceOptions(data);
    renderTelemetry(data.telemetry);
    renderGates(data.gates || []);
    renderRadar(data.leases || [], data.git_radar || {});
    if (!FLOW_DRAG && !CANVAS_PAN && !FLOW_TIME_DRAG && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) renderFlowchartAndSequence(data);
    if (!SEQ_DRAG && !CANVAS_PAN && VIEW_MODE === 'sequence') renderSequenceDiagram(data);
    renderSessions(data);
    renderTasks(data.tasks || [], data.workers || []);
    renderMessages(data.messages || []);
    refreshOpenSessionDetail(false);
  } catch (e) {
    document.getElementById('liveDot').style.background = 'var(--red)';
  }
}

function updateWorkspaceOptions(data) {
  const sel = document.getElementById('wsFilter');
  const prev = sel.value;
  const set = new Set();
  (data.peers || []).forEach(p => p.cwd && set.add(p.cwd));
  (data.tasks || []).forEach(t => t.workspace && set.add(t.workspace));
  (data.discovered_sessions || []).forEach(s => s.cwd && set.add(s.cwd));
  const opts = ['<option value="">All Workspaces</option>'];
  Array.from(set).sort().forEach(w => {
    const shortW = w.split('/').slice(-2).join('/');
    opts.push(`<option value="${esc(w)}" ${w === prev ? 'selected' : ''}>${esc(shortW)} (${esc(w)})</option>`);
  });
  sel.innerHTML = opts.join('');
}

document.getElementById('wsFilter').addEventListener('change', () => {
  if (!STATE) return;
  renderRadar(STATE.leases || [], STATE.git_radar || {});
  renderSessions(STATE);
  renderTasks(STATE.tasks || [], STATE.workers || []);
  if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
  if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
});

function renderTelemetry(t) {
  if (!t) return;
  const ovClass = t.comm_overhead_pct < 1.5 ? 'good' : (t.comm_overhead_pct < 4.0 ? 'warn' : 'bad');
  const avgClass = t.avg_msg_tokens <= 40 ? 'good' : 'warn';
  const sigPct = Math.round((t.signal_ratio || 1) * 100);
  const sigClass = t.chatty_warning ? 'bad' : (sigPct >= 75 ? 'good' : 'warn');
  const rank = {good: 0, warn: 1, bad: 2};
  const worstClass = [ovClass, avgClass, sigClass].sort((a, b) => rank[b] - rank[a])[0];

  document.getElementById('telemetryBar').innerHTML = `
    <details class="pop-menu">
      <summary class="metric-pill ${worstClass}" title="Wire protocol efficiency (click for full telemetry breakdown)">
        Wire <b>${t.comm_overhead_pct}%</b> &middot; <b>${t.avg_msg_tokens}</b>t avg &#9662;
      </summary>
      <div class="pop-panel" style="min-width:250px">
        <div style="font-weight:700;color:var(--fg-bright)">Wire Efficiency Telemetry</div>
        <div>Overhead: <b>${t.comm_overhead_pct}%</b> (${t.wire_tokens} wire tok)</div>
        <div>Avg Message: <b>${t.avg_msg_tokens}</b> / 40 tok target</div>
        <div>Signal Ratio: <b>${sigPct}%</b> state transitions</div>
        <div>Auto-Spill Saved: <b>${t.saved_tokens_by_spill}</b> tok</div>
        <div>0-Token Hook Checks: <b>${t.zero_token_hook_checks}</b></div>
      </div>
    </details>
  `;
}

function renderGates(gates) {
  const openGates = gates.filter(g => g.status === 'open');
  const conflictCnt = ((STATE && STATE.git_radar && STATE.git_radar.conflicts) || []).length;
  const actionCount = openGates.length + conflictCnt;
  document.title = actionCount > 0
    ? `[! ${actionCount} ACTION NEEDED] Agent Desk`
    : 'Agent Desk — Multi-Agent Session & Review Monitor';
  const favEl = document.getElementById('appFavicon');
  if (favEl) {
    const dotCol = actionCount > 0 ? '%23e5a93b' : '%2357965c';
    const nextHref = actionCount > 0
      ? `data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'><rect x='3' y='3' width='58' height='58' rx='14' fill='%231e1f22' stroke='%23e5a93b' stroke-width='3.5'/><path d='M23 21 C34 21, 30 43, 41 43' fill='none' stroke='%238ab4f8' stroke-width='3.6' stroke-linecap='round'/><circle cx='21' cy='21' r='9.5' fill='%23d97757'/><circle cx='43' cy='43' r='9.5' fill='%234c9bff'/><circle cx='47' cy='17' r='6.5' fill='${dotCol}'/></svg>`
      : '/favicon.svg';
    if (favEl.getAttribute('href') !== nextHref) favEl.setAttribute('href', nextHref);
  }

  openGates.forEach(g => {
    if (!SEEN_GATE_IDS.has(g.gate_id)) {
      SEEN_GATE_IDS.add(g.gate_id);
      playAlertChime();
      if (ALERTS_ENABLED && 'Notification' in window && Notification.permission === 'granted') {
        new Notification(`Agent Desk · Decision Needed (G-${g.gate_id})`, {
          body: `@${g.peer_id}: ${g.question}`
        });
      }
    }
  });

  const el = document.getElementById('gateBanner');
  if (!openGates.length) {
    el.className = 'gate-banner';
    el.innerHTML = '';
    return;
  }
  el.className = 'gate-banner active';
  el.innerHTML = openGates.map(g => {
    let opts = [];
    try { opts = JSON.parse(g.options_json || '[]'); } catch(e) {}
    const remS = g.expires_at ? Math.max(0, Math.round(g.expires_at - Date.now()/1000)) : 0;
    const optBtns = (opts.length ? opts : ['Approve', 'Deny']).map(o =>
      `<button class="btn btn-xs btn-primary" onclick="resolveGate(${g.gate_id}, '${esc(o)}')">${esc(o)}</button>`
    ).join(' ');
    return `
      <div class="gate-row">
        <div class="gate-title">
          <span class="badge badge-amber">NEEDS USER &middot; G-${g.gate_id}</span>
          <span>@${esc(g.peer_id)} (${esc(g.task_id)}):</span>
          <span>${esc(g.question)}</span>
          ${renderPtrChips(g.context_ptr, '')}
          <span style="font-family:var(--mono);font-size:11px;color:var(--fg-muted)">(fail-closed in ${remS}s)</span>
        </div>
        <div style="display:flex;align-items:center;gap:5px">
          ${optBtns}
          <input id="gateInp_${g.gate_id}" class="input-sm" placeholder="Custom decision..." style="width:190px" />
          <button class="btn btn-xs" onclick="resolveGateInput(${g.gate_id})">Send</button>
        </div>
      </div>
    `;
  }).join('');
}

async function resolveGate(gateId, decision) {
  if (!decision) return;
  await fetch('/api/gates/resolve', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Desk-Human-Token': BOOT.ui_secret},
    body: JSON.stringify({gate_id: gateId, decision, decided_by: 'human'})
  });
  refreshState();
}

function resolveGateInput(gateId) {
  const el = document.getElementById('gateInp_' + gateId);
  if (el && el.value.trim()) resolveGate(gateId, el.value.trim());
}

function renderRadar(leases, radar) {
  const ws = document.getElementById('wsFilter').value;
  const fLeases = ws ? leases.filter(l => l.workspace === ws) : leases;
  const conflicts = (radar.conflicts || []).filter(c => !ws || c.workspace === ws);
  const parts = [];

  conflicts.forEach(c => {
    parts.push(`<span class="conflict-chip">CONFLICT: ${esc(c.file)} (${esc((c.peers||[]).join(' vs '))})</span>`);
  });

  fLeases.forEach(l => {
    const rem = Math.max(0, Math.round(l.expires_at - Date.now()/1000));
    parts.push(`
      <span class="lease-chip">
        <span style="color:var(--amber)">#${l.fence}</span>
        <b>${esc(l.path_pattern)}</b>
        <span style="color:var(--agy)">@${esc(l.owner_peer)}</span>
        <span style="color:var(--fg-muted)">${rem}s</span>
        <button class="btn btn-xs" style="padding:0 4px" onclick="releaseLease(${l.lease_id})">&times;</button>
      </span>
    `);
  });

  const stripEl = document.getElementById('radarStrip');
  if (stripEl) {
    stripEl.classList.toggle('has-items', parts.length > 0);
    stripEl.innerHTML = parts.join('');
  }
}

async function releaseLease(id) {
  await fetch('/api/leases/release', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({lease_id: id})
  });
  refreshState();
}

/* ---------------- LEFT PANE: UNIFIED 1-INITIATOR-PER-GROUP TREES & CROSS-GROUP LEAVES ---------------- */

function renderPeerCardHtml(p, workers, activities, opts) {
  const options = opts || {};
  const groupInitiator = options.groupInitiator || p.peer_id;
  const isRootHeader = Boolean(options.isRootHeader);
  const hasTreeKids = Boolean(options.hasTreeKids);
  const isTreeFolded = Boolean(options.isTreeFolded);
  const isChildNode = Boolean(options.isChildNode);
  const isDimmed = Boolean(options.isDimmed);
  const wsShort = options.wsShort || '';
  const foldedSummary = options.foldedSummary || '';

  const wMatch = workers.find(w => w.peer_id === p.peer_id);
  const wid = wMatch ? wMatch.worker_id : '';
  const act = (activities || {})[p.peer_id] || {};
  const mainModel = shortModelLabel(p.model || act.main_model || '');
  const unreadBadge = p.unread_count > 0
    ? `<span class="badge badge-count-bright" title="${p.unread_count} unread">${p.unread_count}</span>`
    : '';
  const isSelected = FOCUS_PEER === p.peer_id || SELECTED_ITEM_KEY === ('peer:' + p.peer_id);
  const selCls = isSelected ? 'selected-peer' : '';
  const initCls = isRootHeader ? 'initiator-card' : '';
  const vCol = vendorColor(p.vendor);
  const vTitle = (p.vendor || 'peer').toUpperCase();

  const treeToggleHtml = hasTreeKids
    ? `<button type="button" class="tree-toggle-btn" title="${isTreeFolded ? 'Unfold (+)' : 'Fold (-)'}"
               onclick="event.stopPropagation();toggleNodeChildren('${esc(p.peer_id)}')">${isTreeFolded ? '+' : '&minus;'}</button>`
    : '';

  // For child workers, show compact task ID pill (without duplicating role/vendor text)
  const taskIdOnly = (isChildNode && p.parent_rel) ? String(p.parent_rel).split('·')[0].trim() : '';
  const relInline = taskIdOnly
    ? `<span class="badge badge-other" title="${esc(p.parent_rel)}">${esc(taskIdOnly)}</span>`
    : '';

  const isRunning = p.status === 'running' || act.worker_status === 'running';
  const isLiveWin = !p.is_delegated_worker && (act.window_kind === 'live_window' || p.transport === 'live-hook');
  const liveWinBadge = isLiveWin
    ? `<span class="badge badge-live-win" title="Auto-connected live interactive window (mid-turn status &amp; interrupt hooks active)">LIVE</span>`
    : '';
  const liveAction = (act.current_action && act.current_action !== 'idle' && act.current_action !== 'waiting / idle')
    ? act.current_action
    : '';

  // At rest, child cards stay crisp 1-line rows; expand subtle meta line only when selected, running, or root initiator!
  const showMetaRow = isRootHeader || isSelected || isRunning;
  const metaBits = [];
  if (isRootHeader && wsShort && wsShort !== 'global') metaBits.push(`<span>${esc(wsShort)}</span>`);
  if (mainModel) metaBits.push(`<span class="badge badge-model">${esc(mainModel)}</span>`);
  if (isSelected && act.total_tokens) metaBits.push(`<span>${(act.total_tokens / 1000).toFixed(1)}k tok</span>`);
  if (isSelected && p.last_seen_at) metaBits.push(`<span>${fmtAgo(p.last_seen_at)}</span>`);

  const cardStyleParts = [];
  if (!showMetaRow) cardStyleParts.push('padding:4px 7px');
  if (isDimmed) cardStyleParts.push('opacity:0.38');
  if (isRootHeader && hasTreeKids && !isTreeFolded) cardStyleParts.push('border-bottom:1px solid var(--border)');

  return `
    <div id="peer-card-${esc(groupInitiator)}-${esc(p.peer_id)}"
         class="card ${initCls} ${selCls}" style="${cardStyleParts.join(';')}"
         onclick="selectPeerItem('${esc(p.peer_id)}','${esc(p.session_id||'')}','${esc(p.vendor||'')}',${p.pid||0},'${esc(wid)}','@${esc(p.peer_id)}','${esc(groupInitiator)}')">
      <div class="card-head" style="${showMetaRow ? '' : 'margin-bottom:0'}">
        <div style="display:flex;align-items:center;gap:5px;min-width:0;flex-wrap:wrap">
          ${treeToggleHtml}
          <span class="status-dot dot-${esc(p.status)}"></span>
          ${isRootHeader
            ? `<span style="color:${p.is_initiator ? 'var(--gold)' : 'var(--agy)'};font-size:11px" title="${p.is_initiator ? 'Initiator session' : 'Session group'}">${p.is_initiator ? '&#9733;' : '&#9670;'}</span>`
            : `<span style="color:var(--fg-muted);font-family:var(--mono);font-size:10.5px" title="Delegated worker">&#8644;</span>`}
          <span class="card-title">@${esc(p.peer_id)}</span>
          <span class="vendor-dot" style="background:${vCol}" title="${esc(vTitle)}"></span>
          ${liveWinBadge}
          ${relInline}
        </div>
        <div style="display:flex;gap:4px;align-items:center;flex-shrink:0">
          ${unreadBadge}
          ${(isRootHeader && isTreeFolded && foldedSummary) ? `<span class="badge badge-count">${esc(foldedSummary)}</span>` : ''}
          <span class="card-actions ${FOCUS_PEER === p.peer_id ? 'force-vis' : ''}">
            <button class="btn btn-xs btn-status-ask" title="Ask mid-turn status of @${esc(p.peer_id)}"
                    onclick="event.stopPropagation();quickAskPeerStatus('${esc(p.peer_id)}')">? Status</button>
            <button class="btn btn-xs btn-accent-soft" title="Delegate task from/to @${esc(p.peer_id)}"
                    onclick="event.stopPropagation();openDelegateForPeer('${esc(p.peer_id)}','${esc(p.vendor)}','${esc(p.session_id||'')}','${esc(p.cwd||'')}',${Boolean(p.is_delegated_worker)},'${esc(p.parent_peer||'')}')">Delegate</button>
            <button class="btn btn-xs" title="Filter focus on @${esc(p.peer_id)}"
                    onclick="event.stopPropagation();setFocusPeer('${esc(p.peer_id)}')">${FOCUS_PEER === p.peer_id ? 'Focused' : 'Focus'}</button>
          </span>
        </div>
      </div>
      ${showMetaRow && (metaBits.length || liveAction) ? `
        <div class="card-meta">
          ${metaBits.join('<span>&middot;</span>')}
        </div>
        ${(isRunning || isSelected) && liveAction
          ? `<div class="card-meta" style="margin-top:2px;color:var(--fg-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">&gt; ${esc(liveAction)}</div>`
          : ''}
      ` : ''}
    </div>
  `;
}

function setAllChildrenFolded(folded) {
  ALL_CHILDREN_FOLDED = Boolean(folded);
  if (!ALL_CHILDREN_FOLDED) {
    COLLAPSED_CHILDREN = {};
  } else if (STATE) {
    buildInitiatorTrees(STATE).forEach(tr => {
      tr.members.forEach(m => { COLLAPSED_CHILDREN[m.peer_id] = true; });
    });
  }
  document.getElementById('btnUnfoldAll').classList.toggle('active-state', !ALL_CHILDREN_FOLDED);
  document.getElementById('btnFoldAll').classList.toggle('active-state', ALL_CHILDREN_FOLDED);
  if (STATE) {
    renderSessions(STATE);
  }
}

function toggleNodeChildren(peerId) {
  const cur = (peerId in COLLAPSED_CHILDREN) ? COLLAPSED_CHILDREN[peerId] : ALL_CHILDREN_FOLDED;
  COLLAPSED_CHILDREN[peerId] = !cur;
  if (STATE) renderSessions(STATE);
}

function toggleExpandAllSubs(peerId) {
  EXPANDED_SUBS[peerId] = !EXPANDED_SUBS[peerId];
  if (STATE) renderSessions(STATE);
}

function toggleUnattachedFolder(folderKey) {
  COLLAPSED_FOLDERS[folderKey] = !COLLAPSED_FOLDERS[folderKey];
  if (STATE) renderSessions(STATE);
}

function activateSequenceGroup(groupInitiator) {
  if (!groupInitiator) return;
  const changed = ACTIVE_SEQ_GROUP_INITIATOR !== groupInitiator;
  ACTIVE_SEQ_GROUP_INITIATOR = groupInitiator;
  if (FOCUS_PEER && STATE) {
    const trees = buildInitiatorTrees(STATE);
    const focusTr = findTreeForPeer(trees, FOCUS_PEER);
    if (focusTr && focusTr.initiator !== groupInitiator) {
      FOCUS_PEER = '';
      ['clearFocusBtn', 'leftClearFocusBtn'].forEach(id => {
        const btn = document.getElementById(id);
        if (btn) btn.style.display = 'none';
      });
    }
  }
  const grpSel = document.getElementById('seqGroupSelect');
  if (grpSel && grpSel.value !== groupInitiator) {
    grpSel.value = groupInitiator;
  }
  if (STATE && VIEW_MODE === 'sequence' && changed) {
    renderSequenceDiagram(STATE);
  }
}

function selectSubagentItem(groupInitiator, subagentId, description) {
  SELECTED_ITEM_KEY = 'sub:' + subagentId;
  CURRENT_EDGE_AGG_DATA = null;
  CURRENT_ERROR_CTX = null;
  activateSequenceGroup(groupInitiator);
  if (STATE) renderSessions(STATE);
  openSessionModal(subagentId, 'claude', 0, '', `Subagent · ${description}`);
}

function selectCrossRefLeaf(targetGroup, targetPeerId) {
  if (!STATE) return;
  COLLAPSED_CHILDREN[targetGroup] = false;
  activateSequenceGroup(targetGroup);
  const p = (STATE.peers || []).find(x => x.peer_id === targetPeerId) || {peer_id: targetPeerId, vendor: '', session_id: '', pid: 0};
  const w = (STATE.workers || []).find(x => x.peer_id === targetPeerId);
  selectPeerItem(targetPeerId, p.session_id || '', p.vendor || '', p.pid || 0, w ? w.worker_id : '', '@' + targetPeerId, targetGroup);
  setTimeout(() => {
    const el = document.getElementById(`peer-card-${targetGroup}-${targetPeerId}`);
    if (el && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({behavior: 'smooth', block: 'nearest'});
    }
  }, 30);
}

function renderSessions(data) {
  const peers = data.peers || [];
  const discovered = data.discovered_sessions || [];
  const workers = data.workers || [];
  const activities = data.agent_activities || {};
  const ws = document.getElementById('wsFilter').value;

  const rawTrees = buildInitiatorTrees(data);
  const seenSessions = new Set(peers.map(p => p.session_id).filter(Boolean));
  const timeBarVisible = (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split');
  const spanInfo = timeBarVisible
    ? getActiveSpanInfo(data)
    : {isTimeFiltered: false, removeInactive: false, grayoutInactive: false, effFrom: 0, filterFloorTs: 0, effTo: Infinity, activePeers: new Set()};

  function filterNodeForSpan(node) {
    const kids = (node.children || []).map(filterNodeForSpan).filter(Boolean);
    const subs = (node.subagents || []).filter(sb => spanInfo.activePeers.has('sub:' + sb.subagent_id));
    const selfActive = spanInfo.activePeers.has(node.peer_id);
    if (!selfActive && kids.length === 0 && subs.length === 0) return null;
    return {...node, children: kids, subagents: subs};
  }

  const trees = spanInfo.removeInactive
    ? rawTrees.map(tr => {
        const nextRoots = tr.roots.map(filterNodeForSpan).filter(Boolean);
        const nextRefs = (tr.crossRefs || []).filter(r => spanInfo.activePeers.has(r.peer_id) || spanInfo.activePeers.has(tr.initiator));
        if (!nextRoots.length) return null;
        return {...tr, roots: nextRoots, crossRefs: nextRefs};
      }).filter(Boolean)
    : rawTrees;

  const sections = [];
  let hiddenChildCount = 0;
  let totalChildCount = 0;

  trees.forEach(tr => {
    const leadRoot = tr.roots[0];
    if (!leadRoot) return;
    const crossRefs = tr.crossRefs || [];
    const groupHasActive = !spanInfo.grayoutInactive || tr.members.some(m =>
      spanInfo.activePeers.has(m.peer_id) ||
      (m.subagents || []).some(sb => spanInfo.activePeers.has('sub:' + sb.subagent_id))
    );

    function renderNodeSubtreeHtml(node, depth) {
      const isRoot = (depth === 0);
      const childWorkers = node.children || [];
      const subs = node.subagents || [];
      const extraRefs = isRoot ? crossRefs : [];
      const childTotal = childWorkers.length + subs.length + extraRefs.length;
      if (isRoot) totalChildCount += childTotal;

      const isNodeFolded = (node.peer_id in COLLAPSED_CHILDREN) ? COLLAPSED_CHILDREN[node.peer_id] : ALL_CHILDREN_FOLDED;
      const nodeDimmed = spanInfo.grayoutInactive && !spanInfo.activePeers.has(node.peer_id);

      const summaryParts = [];
      if (childWorkers.length) summaryParts.push(`${childWorkers.length}w`);
      if (subs.length) summaryParts.push(`${subs.length}s`);
      if (extraRefs.length) summaryParts.push(`${extraRefs.length}↗`);

      const cardHtml = renderPeerCardHtml(node, workers, activities, {
        groupInitiator: tr.initiator,
        isRootHeader: isRoot,
        wsShort: tr.wsShort,
        foldedSummary: summaryParts.join(' · '),
        hasTreeKids: childTotal > 0,
        isTreeFolded: isNodeFolded,
        isChildNode: !isRoot,
        isDimmed: nodeDimmed
      });

      if (childTotal === 0) {
        return isRoot ? cardHtml : `<div class="tree-branch-node">${cardHtml}</div>`;
      }

      if (isNodeFolded) {
        hiddenChildCount += childTotal;
        return isRoot ? cardHtml : `<div class="tree-branch-node">${cardHtml}</div>`;
      }

      const itemsHtml = [];

      // 1. Owned Delegated Workers (flat under initiator — no redundant wrapper folder!)
      childWorkers.forEach(ch => {
        itemsHtml.push(renderNodeSubtreeHtml(ch, depth + 1));
      });

      // 2. Native Subagents (compact 1-line rows + explicit "+N more" expander)
      if (subs.length > 0) {
        const showAllSubs = Boolean(EXPANDED_SUBS[node.peer_id]);
        const visSubs = showAllSubs ? subs : subs.slice(0, 6);
        visSubs.forEach(sb => {
          const sbKey = 'sub:' + sb.subagent_id;
          const sbSel = SELECTED_ITEM_KEY === sbKey ? 'selected-peer' : '';
          const sbDimmed = spanInfo.grayoutInactive && !spanInfo.activePeers.has(sbKey);
          itemsHtml.push(`
            <div class="tree-branch-node">
              <div class="card ${sbSel}" style="padding:4px 7px;background:#14161a;cursor:pointer${sbDimmed ? ';opacity:0.38' : ''}"
                   onclick="event.stopPropagation();selectSubagentItem('${esc(tr.initiator)}','${esc(sb.subagent_id)}','${esc(sb.description)}')">
                <div style="display:flex;align-items:center;gap:5px;min-width:0">
                  <span class="status-dot dot-${sb.finished ? 'done' : 'running'}"></span>
                  <span style="color:var(--fg-muted);font-family:var(--mono);font-size:10px" title="Native subagent">&#9881;</span>
                  <span class="badge badge-subagent">${esc(sb.agent_type)}</span>
                  <span class="card-title" style="font-size:11.2px;font-weight:500">${esc(sb.description)}</span>
                </div>
              </div>
            </div>
          `);
        });
        if (subs.length > 6) {
          const remCnt = subs.length - 6;
          itemsHtml.push(`
            <div class="tree-branch-node">
              <div class="tree-folder-row" style="padding:2px 7px;color:var(--fg-muted)" onclick="event.stopPropagation();toggleExpandAllSubs('${esc(node.peer_id)}')">
                <span>${showAllSubs ? '&#9652; Show fewer subagents' : `+${remCnt} more subagent${remCnt > 1 ? 's' : ''}`}</span>
              </div>
            </div>
          `);
        }
      }

      // 3. Cross-Group Reference Leaves (when initiator/worker from another group participates — NO group merging!)
      extraRefs.forEach(ref => {
        const arrowSym = ref.dir === 'in' ? '&#8601;' : (ref.dir === 'both' ? '&#8644;' : '&#8599;');
        const targetLabel = ref.is_initiator
          ? `&#9733; @${esc(ref.peer_id)}`
          : `@${esc(ref.peer_id)} <span style="opacity:0.75">(in @${esc(ref.target_group)})</span>`;
        const refMeta = ref.task_ids && ref.task_ids.length
          ? (ref.task_ids.length === 1 ? ref.task_ids[0] : `${ref.task_ids.length} tasks`)
          : `${ref.msg_count || 1} msg`;
        itemsHtml.push(`
          <div class="tree-branch-node">
            <div class="cross-ref-leaf"
                 title="Cross-group link with @${esc(ref.peer_id)} in group @${esc(ref.target_group)} — click to jump to @${esc(ref.target_group)}"
                 onclick="event.stopPropagation();selectCrossRefLeaf('${esc(ref.target_group)}','${esc(ref.peer_id)}')">
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${arrowSym} ${targetLabel}</span>
              <span class="badge badge-count" style="flex-shrink:0">${esc(refMeta)}</span>
            </div>
          </div>
        `);
      });

      if (isRoot) {
        return `${cardHtml}<div class="cluster-items"><div class="tree-children-container" style="margin-top:0">${itemsHtml.join('')}</div></div>`;
      }
      return `<div class="tree-branch-node">${cardHtml}<div class="tree-children-container">${itemsHtml.join('')}</div></div>`;
    }

    const activeSeqCls = (ACTIVE_SEQ_GROUP_INITIATOR === tr.initiator) ? 'active-seq-group' : '';
    const treeHtml = tr.roots.map(r => renderNodeSubtreeHtml(r, 0)).join('');
    sections.push(`
      <div class="cluster-box ${tr.isInitiatorTree ? 'initiator-cluster' : ''} ${activeSeqCls}" style="${!groupHasActive ? 'opacity:0.38' : ''}">
        ${treeHtml}
      </div>
    `);
  });

  const foldHint = document.getElementById('foldStateHint');
  if (foldHint) {
    foldHint.textContent = hiddenChildCount > 0 ? `${hiddenChildCount} folded` : '';
  }

  // Unattached local sessions
  const rawUnattached = discovered.filter(s => !seenSessions.has(s.session_id) && (!ws || !s.cwd || s.cwd === ws));
  const floorTs = spanInfo.filterFloorTs != null ? spanInfo.filterFloorTs : spanInfo.effFrom;
  const isDiscoveredInSpan = s => !s.updated_at || (s.updated_at >= floorTs - 0.5 && s.updated_at <= spanInfo.effTo + 0.5);
  const unattached = spanInfo.removeInactive ? rawUnattached.filter(isDiscoveredInSpan) : rawUnattached;
  if (unattached.length) {
    const byFolder = {};
    unattached.forEach(s => {
      const key = s.cwd ? shortPath(s.cwd) : 'antigravity-local';
      byFolder[key] = byFolder[key] || [];
      byFolder[key].push(s);
    });

    const folderBlocks = Object.keys(byFolder).map(folder => {
      const fFolded = Boolean(COLLAPSED_FOLDERS[folder]);
      const items = fFolded ? '' : `<div class="tree-children-container">${byFolder[folder].map(s => {
        const sModel = shortModelLabel(s.main_model || s.model || '');
        const sOp = (spanInfo.grayoutInactive && !isDiscoveredInSpan(s)) ? '0.36' : (s.alive ? '0.95' : '0.72');
        const vCol = vendorColor(s.vendor);
        return `
          <div class="tree-branch-node">
            <div class="card" style="padding:5px 7px;opacity:${sOp};cursor:pointer" onclick="openSessionModal('${esc(s.session_id)}','${esc(s.vendor)}',${s.pid||0},'','${esc(s.name)}','${esc(s.name)}','${esc(s.cwd||'')}')">
              <div class="card-head" style="margin-bottom:0">
                <div style="display:flex;align-items:center;gap:5px;min-width:0">
                  <span class="status-dot dot-${esc(s.status)}"></span>
                  <span class="card-title">${esc(s.name)}</span>
                  <span class="vendor-dot" style="background:${vCol}" title="${esc(s.vendor)}"></span>
                  ${sModel ? `<span class="badge badge-model">${esc(sModel)}</span>` : ''}
                </div>
                <span class="card-actions">
                  <button class="btn btn-xs btn-accent-soft" onclick="event.stopPropagation();openDelegateForPeer('${esc(s.name)}','${esc(s.vendor)}','${esc(s.session_id)}','${esc(s.cwd||'')}',false,'')">Delegate</button>
                  <button class="btn btn-xs" onclick="event.stopPropagation();adoptDiscovered('${esc(s.name)}','${esc(s.vendor)}','${esc(s.session_id)}',${s.pid||0},'${esc(s.cwd||'')}')">Adopt</button>
                </span>
              </div>
            </div>
          </div>
        `;
      }).join('')}</div>`;
      return `
        <div style="margin-top:4px">
          <div class="tree-folder-row" onclick="toggleUnattachedFolder('${esc(folder)}')">
            <span style="display:flex;align-items:center;gap:6px">
              <span class="tree-toggle-btn" style="width:15px;height:15px;font-size:10.5px">${fFolded ? '+' : '&minus;'}</span>
              <span>${esc(folder)} (${byFolder[folder].length})</span>
            </span>
          </div>
          ${items}
        </div>
      `;
    }).join('');

    sections.push(`
      <div class="cluster-box" style="opacity:0.9">
        <div class="cluster-head" style="cursor:pointer;border-bottom:${COLLAPSED_UNATTACHED ? 'none' : '1px solid var(--border)'}" onclick="COLLAPSED_UNATTACHED=!COLLAPSED_UNATTACHED;renderSessions(STATE)">
          <span>Other Local Sessions (${unattached.length})</span>
          <span style="color:var(--fg-muted)">${COLLAPSED_UNATTACHED ? 'Show &#9662;' : 'Hide &#9652;'}</span>
        </div>
        ${COLLAPSED_UNATTACHED ? '' : `<div class="cluster-items">${folderBlocks}</div>`}
      </div>
    `);
  }

  document.getElementById('peerCount').textContent = `(${trees.length})`;
  document.getElementById('sessionsList').innerHTML = sections.length
    ? sections.join('')
    : (spanInfo.removeInactive
        ? '<div class="empty-hint">No active sessions in selected time span. <button type="button" class="btn btn-xs" style="margin-left:6px" onclick="setFlowTimePreset(\'all\')">Show All</button></div>'
        : '<div class="empty-hint">No sessions yet. Click + Delegate to start.</div>');
}

async function adoptDiscovered(name, vendor, sessionId, pid, cwd) {
  await fetch('/api/peers/register', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({peer_id: name, vendor, role: 'lead', transport: 'cli', session_id: sessionId, pid, cwd, status: 'active'})
  });
  refreshState();
}

/* ---------------- 1. SVG FLOWCHART & INTRA-AGENT ACTIVITY VIEW ---------------- */

function detachFlowInitiator(initiatorId) {
  if (!initiatorId) return;
  DETACHED_FLOW_INITIATORS.add(initiatorId);
  if (STATE && FOCUS_PEER) {
    const allTrees = buildInitiatorTrees(STATE);
    const detachedTr = allTrees.find(tr => tr.initiator === initiatorId);
    if (detachedTr && (detachedTr.initiator === FOCUS_PEER || detachedTr.members.some(m => m.peer_id === FOCUS_PEER))) {
      FOCUS_PEER = '';
      const clearBtn = document.getElementById('clearFocusBtn');
      if (clearBtn) clearBtn.style.display = 'none';
    }
  }
  if (STATE) renderFlowchartAndSequence(STATE);
}

function attachFlowInitiator(initiatorId) {
  if (!initiatorId) return;
  DETACHED_FLOW_INITIATORS.delete(initiatorId);
  if (STATE) renderFlowchartAndSequence(STATE);
}

function attachAllFlowInitiators() {
  DETACHED_FLOW_INITIATORS.clear();
  if (STATE) renderFlowchartAndSequence(STATE);
}

function renderFlowchartAndSequence(data) {
  const allTrees = buildInitiatorTrees(data);
  const trees = allTrees.filter(tr => !DETACHED_FLOW_INITIATORS.has(tr.initiator));
  const detachedTrees = allTrees.filter(tr => DETACHED_FLOW_INITIATORS.has(tr.initiator));
  const aliases = data.initiator_aliases || {};
  const activities = data.agent_activities || {};
  const leases = data.leases || [];
  const workers = data.workers || [];
  const messages = (data.messages || []).slice().reverse();
  const tasks = data.tasks || [];
  const showSubsEl = document.getElementById('showSubagentsChk');
  if (showSubsEl && showSubsEl.checked !== SHOW_SUBAGENTS) showSubsEl.checked = SHOW_SUBAGENTS;
  const showSubs = SHOW_SUBAGENTS;

  const NODE_W = 266, NODE_H = 96;
  const SUB_H = 56;
  const COL_GAP = 186, ROW_GAP = 22;
  const PAD_X = 28, PAD_Y = 36;

  function sizeForKey(key, defW, defH, minW, minH) {
    const custom = FLOW_NODE_SIZE[key];
    return {
      w: custom && custom.w ? Math.max(minW, Math.round(custom.w)) : defW,
      h: custom && custom.h ? Math.max(minH, Math.round(custom.h)) : defH
    };
  }

  const nodePos = new Map();
  const subEdges = [];
  const clusterBoxes = [];
  LAST_FLOW_CLUSTER_MEMBERS = new Map();
  let curY = PAD_Y;
  let maxX = 480;

  const attachedMemberIds = new Set();
  trees.forEach(tr => tr.members.forEach(m => attachedMemberIds.add(m.peer_id)));
  const isHumanHandle = h => ['user', 'human', 'desk-ui'].includes(h);
  const hasVisibleHumanTraffic = trees.length > 0 && (
    (data.gates || []).some(g => attachedMemberIds.has(canonicalPeer(g.peer_id, aliases))) ||
    tasks.some(t => isHumanHandle(canonicalPeer(t.creator_peer, aliases)) && attachedMemberIds.has(canonicalPeer(t.assignee_peer, aliases))) ||
    messages.some(m => {
      const f = canonicalPeer(m.from_peer, aliases);
      const t = canonicalPeer(m.to_peer, aliases);
      return (isHumanHandle(f) && attachedMemberIds.has(t)) || (isHumanHandle(t) && attachedMemberIds.has(f));
    })
  );

  // Pre-collect candidate graph nodes recursively (supports worker->worker grandchildren!) & subagent edges BEFORE 2D layout!
  const candidateNodeIds = new Set();
  const nodeOwnerGroup = new Map();
  function registerCandidateSubtree(node, groupId) {
    candidateNodeIds.add(node.peer_id);
    nodeOwnerGroup.set(node.peer_id, groupId);
    (node.children || []).forEach(ch => registerCandidateSubtree(ch, groupId));
    const subs = showSubs ? (node.subagents || []).slice(0, 6) : [];
    subs.forEach(sb => {
      const sbKey = `sub:${sb.subagent_id}`;
      candidateNodeIds.add(sbKey);
      nodeOwnerGroup.set(sbKey, groupId);
      subEdges.push({from: node.peer_id, to: sbKey, label: `subagent: ${sb.agent_type}`, ts: sb.updated_at || 0});
    });
  }
  trees.forEach(tr => {
    tr.roots.forEach(rootNode => registerCandidateSubtree(rootNode, tr.initiator));
  });
  if (hasVisibleHumanTraffic) candidateNodeIds.add('user');

  const aggChkEl = document.getElementById('aggEdgesChk');
  if (aggChkEl && aggChkEl.checked !== FLOW_AGGREGATE_EDGES) {
    aggChkEl.checked = FLOW_AGGREGATE_EDGES;
  }
  const pairChkEl = document.getElementById('pairReqRespChk');
  if (pairChkEl && pairChkEl.checked !== FLOW_PAIR_REQ_RESP) {
    pairChkEl.checked = FLOW_PAIR_REQ_RESP;
  }

  const tasksById = new Map(tasks.map(t => [t.task_id, t]));
  const msgDispatchTasks = new Set();
  const msgAnyTasks = new Set();
  const allRawCommEdges = [];

  messages.forEach(m => {
    const rawFrom = canonicalPeer(m.from_peer, aliases);
    const rawTo = canonicalPeer(m.to_peer, aliases);
    const fromId = isHumanHandle(rawFrom) && candidateNodeIds.has('user') ? 'user' : rawFrom;
    const targets = (rawTo === '@all' || rawTo === 'all')
      ? Array.from(candidateNodeIds).filter(k => k !== fromId && k !== 'user' && !k.startsWith('sub:'))
      : [isHumanHandle(rawTo) && candidateNodeIds.has('user') ? 'user' : rawTo];

    targets.forEach(toId => {
      if (!candidateNodeIds.has(fromId) || !candidateNodeIds.has(toId) || fromId === toId) return;
      const tid = (m.task_id && m.task_id !== '-') ? m.task_id : '';
      if (tid) {
        msgAnyTasks.add(tid);
        if (m.kind === 'DISPATCH' || m.kind === 'PROMPT') msgDispatchTasks.add(tid);
      }
      const tObj = tid ? tasksById.get(tid) : null;
      const ptrSet = new Set();
      if (m.ptr && m.ptr !== '-') {
        String(m.ptr).split(',').map(x => x.trim()).filter(Boolean).forEach(p => ptrSet.add(p));
      }
      if (tObj) {
        if (m.kind === 'DISPATCH' || m.kind === 'PROMPT') {
          if (tObj.contract_ptr) ptrSet.add(tObj.contract_ptr);
          try { (JSON.parse(tObj.input_ptrs_json || '[]') || []).filter(Boolean).forEach(p => ptrSet.add(p)); } catch (e) {}
        } else if (['VERDICT', 'DONE', 'RESPONSE', 'ANSWER', 'BLOCKED', 'ERROR', 'NEED_DATA'].includes(m.kind)) {
          if (tObj.result_ptr) ptrSet.add(tObj.result_ptr);
        }
      }
      const allPtrList = Array.from(ptrSet);
      const primaryPtr = (m.ptr && m.ptr !== '-') ? String(m.ptr).split(',')[0].trim() : (allPtrList[0] || '');
      const eKey = `msg:${m.msg_id}:${toId}`;
      const isUserReturn = (toId === 'user' && ['RESPONSE', 'ANSWER', 'VERDICT', 'DONE', 'STATUS_REPLY'].includes(m.kind));
      allRawCommEdges.push({
        key: eKey,
        msg_id: m.msg_id || 0,
        ts: m.created_at || 0,
        from: fromId,
        to: toId,
        isBroadcastTarget: (rawTo === '@all' || rawTo === 'all'),
        task_id: tid,
        task_kind: tObj ? (tObj.kind || '') : '',
        task_status: tObj ? (tObj.status || '') : '',
        task_title: tObj ? (tObj.title || '') : '',
        task_verdict: tObj ? (tObj.verdict || '') : '',
        check_status: tObj ? (tObj.check_status || '') : '',
        roundtrip_s: tObj ? (tObj.roundtrip_s || 0) : 0,
        kind: m.kind,
        check_badge: m.check_badge || '',
        raw_summary: m.summary || '',
        est_tokens: m.est_tokens || 0,
        saved_tokens: m.saved_tokens || 0,
        delivery_ms: m.delivery_ms || 0,
        label: `${m.kind}${tid ? ' ' + tid : ''} (${m.est_tokens || 0}t)`,
        wire_text: m.wire_text || m.summary || '',
        summary: m.wire_text || m.summary || '',
        running: Boolean(tObj && tObj.status === 'running' && (m.kind === 'DISPATCH' || m.kind === 'PROMPT')),
        dashed: isUserReturn,
        ptr: primaryPtr,
        all_ptrs: allPtrList.join(','),
        ws: tObj ? (tObj.workspace || '') : ''
      });
    });
  });

  // Backfill task dispatch/prompt entries for tasks without an explicit DISPATCH/PROMPT message in window
  tasks.forEach(t => {
    const cRaw = canonicalPeer(t.creator_peer, aliases);
    const c = isHumanHandle(cRaw) && candidateNodeIds.has('user') ? 'user' : cRaw;
    const a = canonicalPeer(t.assignee_peer, aliases);
    if (!candidateNodeIds.has(c) || !candidateNodeIds.has(a) || c === a) return;
    if (msgDispatchTasks.has(t.task_id)) return;
    let inPtrs = [];
    try { inPtrs = (JSON.parse(t.input_ptrs_json || '[]') || []).filter(Boolean); } catch (e) {}
    const ptrSet = new Set();
    if (t.contract_ptr) ptrSet.add(t.contract_ptr);
    inPtrs.forEach(p => ptrSet.add(p));
    if (!msgAnyTasks.has(t.task_id) && t.result_ptr) ptrSet.add(t.result_ptr);
    const allPtrList = Array.from(ptrSet);
    const hasReturn = msgAnyTasks.has(t.task_id);
    const bkKind = (!hasReturn && (t.status === 'failed' || t.status === 'blocked'))
      ? 'BLOCKED'
      : (c === 'user' ? 'PROMPT' : 'DISPATCH');
    const eKey = `task:${t.task_id}`;
    allRawCommEdges.push({
      key: eKey,
      msg_id: 0,
      ts: t.created_at || 0,
      from: c,
      to: a,
      task_id: t.task_id,
      task_kind: t.kind || '',
      task_status: t.status || '',
      task_title: t.title || '',
      task_verdict: t.verdict || '',
      check_status: t.check_status || '',
      roundtrip_s: t.roundtrip_s || 0,
      kind: bkKind,
      check_badge: t.check_status || '',
      raw_summary: t.verdict || t.title || '',
      est_tokens: 0,
      saved_tokens: 0,
      delivery_ms: 0,
      label: `${t.task_id} · ${t.kind}`,
      wire_text: `[${t.kind} · ${t.status}] ${t.title}${!hasReturn && t.verdict ? '\nVERDICT: ' + t.verdict : ''}`,
      summary: `[${t.kind} · ${t.status}] ${t.title}${!hasReturn && t.verdict ? '\nVERDICT: ' + t.verdict : ''}`,
      running: t.status === 'running',
      dashed: false,
      ptr: allPtrList[0] || '',
      all_ptrs: allPtrList.join(','),
      ws: t.workspace || ''
    });
  });

  allRawCommEdges.sort((a, b) => (a.ts - b.ts) || ((a.msg_id || 0) - (b.msg_id || 0)));

  const kindColors = {
    DISPATCH: '#6292d9', PROMPT: '#e0af68', CONTEXT: '#b48ead', STATUS_REQ: '#5bc0de', STATUS_REPLY: '#54a362', INTERRUPT: '#f07178',
    VERDICT: '#54a362', DONE: '#54a362', RESPONSE: '#54a362',
    CONTRACT: '#7d8697', HANDOFF: '#7d8697', SUBAGENT: '#7d8697',
    CLAUDE_IPC: '#b98462',
    NEEDS_USER: '#dd953e', QUESTION: '#dd953e', NEED_DATA: '#dd953e',
    ANSWER: '#54a362', BLOCKED: '#eb6161', ERROR: '#eb6161'
  };

  // Compute Timeline Axis bounds & filter events by [From .. To] time span!
  const detachedTimelineEvents = [];
  if (detachedTrees.length) {
    const detIds = new Set();
    detachedTrees.forEach(tr => tr.members.forEach(m => detIds.add(m.peer_id)));
    messages.forEach(m => {
      const f = canonicalPeer(m.from_peer, aliases);
      const t = canonicalPeer(m.to_peer, aliases);
      if ((detIds.has(f) || detIds.has(t)) && m.created_at > 0) {
        detachedTimelineEvents.push({key: `det:m:${m.msg_id}`, ts: m.created_at, from: f, to: t, kind: m.kind, task_id: m.task_id || ''});
      }
    });
    tasks.forEach(t => {
      const c = canonicalPeer(t.creator_peer, aliases);
      const a = canonicalPeer(t.assignee_peer, aliases);
      if ((detIds.has(c) || detIds.has(a)) && t.created_at > 0 && !msgDispatchTasks.has(t.task_id)) {
        detachedTimelineEvents.push({key: `det:t:${t.task_id}`, ts: t.created_at, from: c, to: a, kind: 'DISPATCH', task_id: t.task_id});
      }
    });
  }
  const allTimelineEvents = [
    ...allRawCommEdges,
    ...subEdges.map(se => ({key: `${se.from}->${se.to}`, ts: se.ts || 0, from: se.from, to: se.to.replace(/^sub:/, ''), kind: 'SUBAGENT', task_id: ''})),
    ...detachedTimelineEvents
  ];
  const posTsList = allTimelineEvents.map(e => e.ts).filter(ts => ts > 0);
  const timeWin = computeTimeBoundsAndWindow(data, posTsList);
  const {axisMinTs, axisMaxTs, effFrom, effTo, rawCutoffFrom, isTimeFiltered} = timeWin;
  const filterFloorTs = FLOW_TIME_FILTER.fromRelS != null ? rawCutoffFrom : effFrom;
  FLOW_TIME_FILTER.axisMinTs = axisMinTs;
  FLOW_TIME_FILTER.axisMaxTs = axisMaxTs;

  const removeInactive = isTimeFiltered && FLOW_TIME_FILTER.inactiveMode !== 'grayout';
  const grayoutInactive = isTimeFiltered && FLOW_TIME_FILTER.inactiveMode === 'grayout';

  renderFlowTimelineAxis(allTimelineEvents, effFrom, effTo, axisMinTs, axisMaxTs, kindColors);

  const rawCommEdges = isTimeFiltered
    ? allRawCommEdges
        .filter(ce => !ce.ts || (ce.ts >= filterFloorTs - 0.5 && ce.ts <= effTo + 0.5))
        .map(ce => {
          if (!FLOW_TIME_FILTER.followTo && (ce.kind === 'DISPATCH' || ce.kind === 'PROMPT') && ce.task_id) {
            const hasFinishInWindow = allRawCommEdges.some(r =>
              r.task_id === ce.task_id &&
              r.ts > ce.ts &&
              r.ts <= effTo + 0.5 &&
              ['VERDICT', 'DONE', 'RESPONSE', 'ANSWER', 'BLOCKED'].includes(r.kind)
            );
            return {...ce, running: !hasFinishInWindow};
          }
          return ce;
        })
    : allRawCommEdges;

  const filteredSubEdges = isTimeFiltered
    ? subEdges.filter(se => !se.ts || (se.ts >= filterFloorTs - 0.5 && se.ts <= effTo + 0.5))
    : subEdges;

  const spanCtx = getActiveSpanInfo(data, timeWin);
  const activePeersInSpan = new Set(spanCtx.activePeers);
  rawCommEdges.forEach(ce => {
    activePeersInSpan.add(ce.from);
    if (!ce.isBroadcastTarget) activePeersInSpan.add(ce.to);
  });
  filteredSubEdges.forEach(se => { activePeersInSpan.add(se.from); activePeersInSpan.add(se.to); });

  const showHumanNode = hasVisibleHumanTraffic && (!removeInactive || activePeersInSpan.has('user'));
  const baseCol = showHumanNode ? 1 : 0;

  // Lay out attached 1-initiator-per-group trees recursively (supports grandchildren & removes inactive items cleanly!)
  trees.forEach((tr) => {
    const startY = curY;
    const colCursors = {};
    const treeNodeKeys = [];

    function subtreeHasActive(node) {
      if (activePeersInSpan.has(node.peer_id)) return true;
      const allSubs = showSubs ? (node.subagents || []).slice(0, 6) : [];
      if (allSubs.some(sb => activePeersInSpan.has(`sub:${sb.subagent_id}`))) return true;
      return (node.children || []).some(subtreeHasActive);
    }

    function layoutSubtree(node, colIdx, minY) {
      const visChildren = removeInactive
        ? (node.children || []).filter(subtreeHasActive)
        : (node.children || []);
      const allSubs = showSubs ? (node.subagents || []).slice(0, 6) : [];
      const visSubs = removeInactive
        ? allSubs.filter(sb => activePeersInSpan.has(`sub:${sb.subagent_id}`))
        : allSubs;
      if (removeInactive && !activePeersInSpan.has(node.peer_id) && visChildren.length === 0 && visSubs.length === 0) {
        return minY;
      }

      const nSz = sizeForKey(node.peer_id, NODE_W, NODE_H, 210, 84);
      const colX = PAD_X + (baseCol + colIdx) * (NODE_W + COL_GAP);
      const childColIdx = colIdx + 1;
      const childColX = PAD_X + (baseCol + childColIdx) * (NODE_W + COL_GAP);
      let childCursorY = Math.max(minY, colCursors[childColIdx] || curY);
      const childStartY = childCursorY;

      visChildren.forEach(ch => {
        childCursorY = layoutSubtree(ch, childColIdx, childCursorY);
      });

      visSubs.forEach(sb => {
        const sbKey = `sub:${sb.subagent_id}`;
        const sSz = sizeForKey(sbKey, NODE_W, SUB_H, 190, 46);
        const sPos = FLOW_NODE_POS[sbKey];
        const fx = sPos ? sPos.x : childColX;
        const fy = sPos ? sPos.y : childCursorY;
        nodePos.set(sbKey, {x: fx, y: fy, w: sSz.w, h: sSz.h, minW: 190, minH: 46, node: sb, isSub: true, parentId: node.peer_id, groupInitiator: tr.initiator});
        treeNodeKeys.push(sbKey);
        maxX = Math.max(maxX, fx + sSz.w + 45);
        childCursorY += sSz.h + 14;
      });

      colCursors[childColIdx] = childCursorY;
      const ownStartY = Math.max(minY, colCursors[colIdx] || curY);
      const kidsSpanH = childCursorY > childStartY ? (childCursorY - childStartY - ROW_GAP) : 0;
      const defY = kidsSpanH > nSz.h ? (childStartY + (kidsSpanH - nSz.h) / 2) : ownStartY;
      const customPos = FLOW_NODE_POS[node.peer_id];
      const fx = customPos ? customPos.x : colX;
      const fy = customPos ? customPos.y : defY;
      nodePos.set(node.peer_id, {x: fx, y: fy, w: nSz.w, h: nSz.h, minW: 210, minH: 84, node, isSub: false, groupInitiator: tr.initiator});
      treeNodeKeys.push(node.peer_id);
      maxX = Math.max(maxX, fx + nSz.w + 45);
      const nextOwnY = Math.max(defY + nSz.h + ROW_GAP, childCursorY);
      colCursors[colIdx] = nextOwnY;
      return nextOwnY;
    }

    let nextY = curY;
    tr.roots.forEach((rootNode) => {
      nextY = layoutSubtree(rootNode, 0, nextY);
    });

    if (removeInactive && treeNodeKeys.length === 0) {
      return;
    }

    LAST_FLOW_CLUSTER_MEMBERS.set(tr.initiator, treeNodeKeys);

    let cMinX = Infinity, cMinY = Infinity, cMaxX = -Infinity, cMaxY = -Infinity;
    treeNodeKeys.forEach(k => {
      const p = nodePos.get(k);
      if (!p) return;
      cMinX = Math.min(cMinX, p.x);
      cMinY = Math.min(cMinY, p.y);
      cMaxX = Math.max(cMaxX, p.x + p.w);
      cMaxY = Math.max(cMaxY, p.y + p.h);
    });
    const clusterActive = !grayoutInactive || treeNodeKeys.some(k => activePeersInSpan.has(k));
    if (cMinX < Infinity) {
      clusterBoxes.push({
        x: cMinX - 16,
        y: cMinY - 26,
        w: (cMaxX - cMinX) + 32,
        h: (cMaxY - cMinY) + 38,
        initiator: tr.initiator,
        isInit: tr.isInitiatorTree,
        dimmed: !clusterActive,
        label: tr.wsShort && tr.wsShort !== 'global' ? tr.wsShort : `@${tr.initiator}`
      });
      maxX = Math.max(maxX, cMaxX + 45);
      curY = Math.max(curY, cMaxY + 40);
    } else if (!removeInactive) {
      curY = startY + NODE_H + 58;
    }
  });

  const visiblePeerIds = new Set(Array.from(nodePos.keys()));

  if (showHumanNode) {
    const uSz = sizeForKey('user', NODE_W, NODE_H, 210, 84);
    const uPos = FLOW_NODE_POS['user'];
    nodePos.set('user', {
      x: uPos ? uPos.x : PAD_X,
      y: uPos ? uPos.y : Math.max(PAD_Y, (curY - uSz.h) / 2),
      w: uSz.w,
      h: uSz.h,
      minW: 210,
      minH: 84,
      node: {peer_id: 'user', vendor: 'human', role: 'operator', transport: 'ui', status: 'active'},
      isSub: false
    });
  }

  const isDetachedTreeActive = tr =>
    tr.members.some(m =>
      activePeersInSpan.has(m.peer_id) ||
      (m.subagents || []).some(sb => activePeersInSpan.has('sub:' + sb.subagent_id))
    );
  const visibleDetachedTrees = removeInactive
    ? detachedTrees.filter(isDetachedTreeActive)
    : detachedTrees;

  const DET_W = 218, DET_H = 70, DET_GAP = 12;
  let sceneMinX = 0, sceneMinY = 0, sceneMaxX = maxX, sceneMaxY = curY + 24;
  nodePos.forEach(p => {
    sceneMinX = Math.min(sceneMinX, p.x - 44);
    sceneMinY = Math.min(sceneMinY, p.y - 44);
    sceneMaxX = Math.max(sceneMaxX, p.x + p.w + 52);
    sceneMaxY = Math.max(sceneMaxY, p.y + p.h + 48);
  });
  clusterBoxes.forEach(cb => {
    sceneMinX = Math.min(sceneMinX, cb.x - 36);
    sceneMinY = Math.min(sceneMinY, cb.y - 36);
    sceneMaxX = Math.max(sceneMaxX, cb.x + cb.w + 48);
    sceneMaxY = Math.max(sceneMaxY, cb.y + cb.h + 44);
  });
  visibleDetachedTrees.forEach(tr => {
    const detKey = 'detached:' + tr.initiator;
    const dPos = FLOW_NODE_POS[detKey];
    const dSz = sizeForKey(detKey, DET_W, DET_H, 185, 62);
    if (dPos) {
      sceneMinX = Math.min(sceneMinX, dPos.x - 36);
      sceneMinY = Math.min(sceneMinY, dPos.y - 36);
      sceneMaxX = Math.max(sceneMaxX, dPos.x + dSz.w + 48);
      sceneMaxY = Math.max(sceneMaxY, dPos.y + dSz.h + 44);
    }
  });

  const wrapEl = document.getElementById('flowCanvasWrap');
  const rawAvailW = (wrapEl && wrapEl.clientWidth) ? Math.max(640, wrapEl.clientWidth - 30) : 940;
  const availW = Math.round(rawAvailW / FLOW_ZOOM);
  const vbX = Math.min(0, Math.floor(sceneMinX));
  const vbY = Math.min(0, Math.floor(sceneMinY));
  const hasUnmovedDetached = visibleDetachedTrees.some(tr => !FLOW_NODE_POS['detached:' + tr.initiator]);
  const neededMaxX = hasUnmovedDetached
    ? ((nodePos.size ? sceneMaxX : 60) + DET_W + 34)
    : Math.max(680, sceneMaxX);
  const vbMaxX = Math.max(availW, Math.ceil(neededMaxX));
  const detTotalH = visibleDetachedTrees.length ? (PAD_Y + visibleDetachedTrees.length * (DET_H + DET_GAP) + 22) : 0;
  const vbMaxY = Math.max(340, Math.ceil(sceneMaxY), detTotalH);
  const svgW = Math.max(320, vbMaxX - vbX);
  const svgH = Math.max(240, vbMaxY - vbY);

  const visibleRawCommEdges = rawCommEdges.filter(ce => nodePos.has(ce.from) && nodePos.has(ce.to));

  const renderedEdges = [];

  function buildAggregatedEdgeObj(grp, pairKey, aggKey, explicitCaller, explicitCallee) {
    if (grp.length === 1) {
      const ce = grp[0];
      const singleObj = {
        ...ce,
        pairKey,
        isAggregated: false,
        bidirectional: false,
        fwdCount: 1,
        revCount: 0,
        count: 1,
        taskIds: ce.task_id ? [ce.task_id] : [],
        totalTokens: ce.est_tokens || 0,
        errCount: (ce.kind === 'ERROR' || ce.kind === 'BLOCKED') ? 1 : 0,
        comms: [ce]
      };
      if (SELECTED_ITEM_KEY === ('edge:' + aggKey)) {
        SELECTED_ITEM_KEY = 'edge:' + ce.key;
      }
      return singleObj;
    }

    // Determine caller -> callee direction so the single arrowhead ALWAYS points from caller to callee!
    const [idA, idB] = pairKey.split('<->');
    const pA = nodePos.get(idA);
    const pB = nodePos.get(idB);
    const aInit = Boolean(pA && pA.node && pA.node.is_initiator);
    const bInit = Boolean(pB && pB.node && pB.node.is_initiator);
    const firstDispatch = grp.find(x => x.kind === 'DISPATCH');
    let primaryFrom = explicitCaller || (firstDispatch ? firstDispatch.from : grp[0].from);
    let primaryTo = explicitCallee || (firstDispatch ? firstDispatch.to : grp[0].to);
    if (!explicitCaller && !firstDispatch) {
      if (aInit && !bInit) { primaryFrom = idA; primaryTo = idB; }
      else if (bInit && !aInit) { primaryFrom = idB; primaryTo = idA; }
    }

    let fwdList = grp.filter(x => x.from === primaryFrom && x.to === primaryTo);
    let revList = grp.filter(x => x.from === primaryTo && x.to === primaryFrom);
    if (fwdList.length === 0 && revList.length > 0) {
      const tmp = primaryFrom; primaryFrom = primaryTo; primaryTo = tmp;
      fwdList = revList; revList = [];
    }
    const bidirectional = fwdList.length > 0 && revList.length > 0;
    const taskIds = Array.from(new Set(grp.map(x => x.task_id).filter(Boolean)));
    const totalTokens = grp.reduce((acc, x) => acc + (x.est_tokens || 0), 0);
    const anyRunning = grp.some(x => x.running) || (FLOW_TIME_FILTER.followTo && taskIds.some(tid => (tasksById.get(tid) || {}).status === 'running'));
    const errCount = grp.filter(x => x.kind === 'ERROR' || x.kind === 'BLOCKED').length;
    const needCount = grp.filter(x => ['NEED_DATA', 'NEEDS_USER', 'QUESTION'].includes(x.kind)).length;
    const latest = grp[grp.length - 1];
    const domKind = anyRunning ? 'DISPATCH' : latest.kind;
    const fwdLast = fwdList[fwdList.length - 1];
    const endMarkerKind = anyRunning ? 'DISPATCH' : (fwdLast ? fwdLast.kind : domKind);

    const dirSym = bidirectional ? '⇄' : '→';
    const taskPart = taskIds.length === 1 ? taskIds[0] : (taskIds.length > 1 ? `${taskIds.length} tasks` : `${totalTokens}t`);
    const stateSuffix = anyRunning
      ? ' · run'
      : (errCount > 0 && domKind !== 'ERROR' && domKind !== 'BLOCKED' ? ` · ${errCount}!` : '');
    if (grp.some(c => SELECTED_ITEM_KEY === ('edge:' + c.key))) {
      SELECTED_ITEM_KEY = 'edge:' + aggKey;
    }
    const latestWithPtr = grp.slice().reverse().find(x => x.ptr) || latest;
    const reqSnippet = (fwdList[0] && (fwdList[0].raw_summary || fwdList[0].summary))
      ? String(fwdList[0].raw_summary || fwdList[0].summary).slice(0, 22)
      : '';
    const isUserDirected = pairKey.startsWith('userdir:');
    const nounWord = primaryFrom === 'user' ? 'prompts' : (primaryTo === 'user' ? 'responses' : 'msgs');
    const isPaired = aggKey.startsWith('pair:');
    const labelPrefix = isPaired ? `${dirSym} ${grp.length}m` : `${dirSym} ${grp.length} ${nounWord}`;
    const labelRest = isPaired && !taskIds.length && reqSnippet
      ? ` · ${reqSnippet}${stateSuffix}`
      : ` · ${taskPart}${stateSuffix}`;
    return {
      key: aggKey,
      pairKey,
      from: primaryFrom,
      to: primaryTo,
      isAggregated: true,
      bidirectional,
      fwdCount: fwdList.length,
      revCount: revList.length,
      count: grp.length,
      taskIds,
      totalTokens,
      errCount,
      needCount,
      comms: grp,
      kind: anyRunning ? (primaryFrom === 'user' ? 'PROMPT' : 'DISPATCH') : domKind,
      endMarkerKind,
      labelPrefix,
      labelRest,
      label: `${labelPrefix}${labelRest}`,
      summary: `@${primaryFrom} ${dirSym} @${primaryTo}: ${grp.length} ${nounWord} (${totalTokens} tok)`,
      running: anyRunning,
      dashed: Boolean(primaryTo === 'user' && !anyRunning),
      ptr: latestWithPtr ? (latestWithPtr.ptr || '') : '',
      ws: latestWithPtr ? (latestWithPtr.ws || '') : ''
    };
  }

  function splitPairIntoExchanges(grp, pairKey) {
    const exchanges = [];
    const taskExMap = new Map();
    let openFreeEx = null;
    const RESP_KINDS = new Set(['ANSWER', 'VERDICT', 'DONE', 'RESPONSE', 'STATUS_REPLY']);
    const INIT_KINDS = new Set(['DISPATCH', 'QUESTION', 'CONTRACT', 'PROMPT', 'STATUS_REQ', 'CONTEXT', 'INTERRUPT']);
    grp.forEach(ce => {
      if (ce.task_id && ce.task_id !== '-') {
        let ex = taskExMap.get(ce.task_id);
        if (!ex) {
          const isRespOnly = RESP_KINDS.has(ce.kind);
          ex = {
            id: `pair:${pairKey}:task:${ce.task_id}`,
            caller: isRespOnly ? ce.to : ce.from,
            callee: isRespOnly ? ce.from : ce.to,
            comms: []
          };
          taskExMap.set(ce.task_id, ex);
          exchanges.push(ex);
        } else if (ce.kind === 'DISPATCH') {
          ex.caller = ce.from;
          ex.callee = ce.to;
        }
        ex.comms.push(ce);
        return;
      }
      // Non-task message (e.g. CLAUDE_IPC, QUESTION/ANSWER, HANDOFF):
      // A reverse-direction message attaches as response to the open exchange unless it is a new initiation
      // (explicit DISPATCH/QUESTION, or arriving >60s after an already-answered exchange).
      const isReverseOfOpen = Boolean(openFreeEx && ce.from === openFreeEx.callee && ce.to === openFreeEx.caller);
      const isNewIncomingInit = isReverseOfOpen && (
        INIT_KINDS.has(ce.kind)
        || (openFreeEx.hasResp && ((ce.ts || 0) - (openFreeEx.lastTs || 0)) > 60)
      );
      if (isReverseOfOpen && !isNewIncomingInit) {
        openFreeEx.comms.push(ce);
        openFreeEx.hasResp = true;
        openFreeEx.lastTs = ce.ts || openFreeEx.lastTs || 0;
      } else {
        openFreeEx = {
          id: `pair:${pairKey}:ex:${exchanges.length}`,
          caller: ce.from,
          callee: ce.to,
          hasResp: false,
          lastTs: ce.ts || 0,
          comms: [ce]
        };
        exchanges.push(openFreeEx);
      }
    });
    return exchanges;
  }

  if (!FLOW_AGGREGATE_EDGES && !FLOW_PAIR_REQ_RESP) {
    visibleRawCommEdges.forEach(ce => {
      renderedEdges.push({
        ...ce,
        isAggregated: false,
        bidirectional: false,
        fwdCount: 1,
        revCount: 0,
        count: 1,
        taskIds: ce.task_id ? [ce.task_id] : [],
        totalTokens: ce.est_tokens || 0,
        errCount: (ce.kind === 'ERROR' || ce.kind === 'BLOCKED') ? 1 : 0,
        comms: [ce]
      });
    });
  } else if (FLOW_PAIR_REQ_RESP) {
    // Pair each request/message with its response(s), keeping distinct messages/tasks as separate paths!
    const pairBuckets = new Map();
    visibleRawCommEdges.forEach(ce => {
      const pairKey = [ce.from, ce.to].sort().join('<->');
      if (!pairBuckets.has(pairKey)) pairBuckets.set(pairKey, []);
      pairBuckets.get(pairKey).push(ce);
    });
    pairBuckets.forEach((grp, pairKey) => {
      if (pairKey.startsWith('userdir:')) {
        renderedEdges.push(buildAggregatedEdgeObj(grp, pairKey, `agg:${pairKey}`, grp[0].from, grp[0].to));
        return;
      }
      const exchanges = splitPairIntoExchanges(grp, pairKey);
      exchanges.forEach(ex => {
        renderedEdges.push(buildAggregatedEdgeObj(ex.comms, pairKey, ex.id, ex.caller, ex.callee));
      });
    });
  } else {
    // Full Aggregate: aggregate all outgoing initiations (+ their responses) and all incoming initiations (+ their responses) as SEPARATE directed aggregates!
    const pairBuckets = new Map();
    visibleRawCommEdges.forEach(ce => {
      // Keep User Input -> Agent (Message) and Agent -> User Input (Response) as distinct directed edges!
      const isUserEdge = (ce.from === 'user' || ce.to === 'user');
      const pairKey = isUserEdge ? `userdir:${ce.from}->${ce.to}` : [ce.from, ce.to].sort().join('<->');
      if (!pairBuckets.has(pairKey)) pairBuckets.set(pairKey, []);
      pairBuckets.get(pairKey).push(ce);
    });

    pairBuckets.forEach((grp, pairKey) => {
      if (pairKey.startsWith('userdir:')) {
        renderedEdges.push(buildAggregatedEdgeObj(grp, pairKey, `agg:${pairKey}`, grp[0].from, grp[0].to));
        return;
      }
      const exchanges = splitPairIntoExchanges(grp, pairKey);
      const dirBuckets = new Map();
      exchanges.forEach(ex => {
        const dirKey = `${ex.caller}->${ex.callee}`;
        if (!dirBuckets.has(dirKey)) {
          dirBuckets.set(dirKey, {caller: ex.caller, callee: ex.callee, comms: []});
        }
        dirBuckets.get(dirKey).comms.push(...ex.comms);
      });
      dirBuckets.forEach((bucket, dirKey) => {
        bucket.comms.sort((a, b) => (a.ts - b.ts) || ((a.msg_id || 0) - (b.msg_id || 0)));
        renderedEdges.push(
          buildAggregatedEdgeObj(bucket.comms, pairKey, `agg:${dirKey}`, bucket.caller, bucket.callee)
        );
      });
    });
  }

  filteredSubEdges.forEach(se => {
    const eKey = `${se.from}->${se.to}`;
    renderedEdges.push({
      key: eKey,
      from: se.from, to: se.to,
      task_id: '',
      kind: 'SUBAGENT',
      label: se.label,
      summary: `Native subagent spawned by @${se.from}`,
      isAggregated: false,
      bidirectional: false,
      count: 1,
      comms: [],
      running: false,
      dashed: true,
      ptr: '',
      ws: ''
    });
  });

  LAST_FLOW_EDGE_MAP = new Map();
  renderedEdges.forEach(e => LAST_FLOW_EDGE_MAP.set(e.key, e));

  // If the user currently has an edge selected in the bottom dock, live-sync its aggregated communications!
  if (SELECTED_ITEM_KEY && SELECTED_ITEM_KEY.startsWith('edge:')) {
    let selEdge = LAST_FLOW_EDGE_MAP.get(SELECTED_ITEM_KEY.slice(5));
    if (!selEdge && CURRENT_EDGE_AGG_DATA && CURRENT_EDGE_AGG_DATA.pairKey) {
      selEdge = renderedEdges.find(re => re.pairKey === CURRENT_EDGE_AGG_DATA.pairKey) || null;
      if (selEdge) SELECTED_ITEM_KEY = 'edge:' + selEdge.key;
    }
    if (selEdge && CURRENT_EDGE_AGG_DATA) {
      const prevLast = (CURRENT_EDGE_AGG_DATA.comms || [])[CURRENT_EDGE_AGG_DATA.comms.length - 1] || {};
      const nextLast = (selEdge.comms || [])[selEdge.comms.length - 1] || {};
      const changed = (CURRENT_EDGE_AGG_DATA.count !== selEdge.count)
        || (prevLast.key !== nextLast.key)
        || (CURRENT_EDGE_AGG_DATA.running !== selEdge.running);
      CURRENT_EDGE_AGG_DATA = selEdge;
      const ecBtn = document.getElementById('edgeCommTabBtn');
      if (ecBtn) ecBtn.textContent = `Communications (${(selEdge.comms || []).length})`;
      if (changed && CURRENT_MODAL_TAB === 'edgecomm') {
        updateEdgeDockHeader(selEdge);
        renderSessionModalTab();
      }
    } else if (!selEdge && CURRENT_EDGE_AGG_DATA && CURRENT_EDGE_AGG_DATA.count !== 0) {
      CURRENT_EDGE_AGG_DATA = {...CURRENT_EDGE_AGG_DATA, count: 0, fwdCount: 0, revCount: 0, totalTokens: 0, comms: []};
      const ecBtn = document.getElementById('edgeCommTabBtn');
      if (ecBtn) ecBtn.textContent = 'Communications (0)';
      if (CURRENT_MODAL_TAB === 'edgecomm') {
        updateEdgeDockHeader(CURRENT_EDGE_AGG_DATA);
        renderSessionModalTab();
      }
    }
  }

  const clusterRectsSvg = clusterBoxes.map(cb => {
    const maxChars = Math.max(18, Math.floor((cb.w - 92) / 6.7));
    const displayLabel = cb.label.length > maxChars ? (cb.label.slice(0, maxChars - 1) + '…') : cb.label;
    const btnW = 68;
    const btnX = cb.x + cb.w - btnW - 8;
    const btnY = cb.y + 4;
    return `
      <g class="flow-cluster-group" ${cb.dimmed ? 'opacity="0.38"' : ''}>
        <rect x="${cb.x}" y="${cb.y}" width="${cb.w}" height="${cb.h}" rx="8"
              fill="rgba(20, 22, 26, 0.55)" stroke="${cb.isInit ? '#495262' : '#353b47'}" stroke-dasharray="4 3" />
        <rect class="flow-cluster-drag" x="${cb.x}" y="${cb.y}" width="${Math.max(40, cb.w - btnW - 14)}" height="22" rx="6"
              fill="transparent" onmousedown="startFlowClusterDrag(event,'${esc(cb.initiator)}')" />
        <text class="flow-cluster-drag" x="${cb.x + 10}" y="${cb.y + 15}" fill="#8e96a5" font-family="monospace" font-size="10.2" font-weight="600"
              onmousedown="startFlowClusterDrag(event,'${esc(cb.initiator)}')">
          <title>Group @${esc(cb.initiator)} · ${esc(cb.label)} (drag header to move group)</title>${esc(displayLabel)}
        </text>
        <g class="flow-detach-btn" onclick="event.stopPropagation();detachFlowInitiator('${esc(cb.initiator)}')">
          <title>Detach @${esc(cb.initiator)} group to right rail</title>
          <rect x="${btnX}" y="${btnY}" width="${btnW}" height="16" rx="3.5" fill="#16181d" stroke="#3c4250" stroke-width="1" />
          <text x="${btnX + btnW / 2}" y="${btnY + 11.5}" text-anchor="middle" fill="#b4bac5" font-family="monospace" font-size="9.4" font-weight="600">&times; Detach</text>
        </g>
      </g>
    `;
  }).join('');

  // Distribute BOTH outgoing anchors AND incoming arrowheads cleanly along node heights (scales with resized nodes!)
  const allEdges = renderedEdges.filter(e => nodePos.has(e.from) && nodePos.has(e.to));
  const incomingGroups = new Map();
  const outgoingGroups = new Map();
  allEdges.forEach(e => {
    const p1 = nodePos.get(e.from);
    const p2 = nodePos.get(e.to);
    const g1 = nodeOwnerGroup.get(e.from) || '';
    const g2 = nodeOwnerGroup.get(e.to) || '';
    e.isCrossGroup = Boolean(g1 && g2 && g1 !== g2);
    const cx1 = p1.x + p1.w / 2;
    const cx2 = p2.x + p2.w / 2;
    const sameColumn = Math.abs(cx1 - cx2) < Math.min(p1.w, p2.w) * 0.72;
    let outSide, inSide;
    if (sameColumn) {
      // Same horizontal column (e.g. Initiator -> another Group's Initiator stacked below): bow cleanly outside boxes!
      const bowLeft = cx1 <= (PAD_X + NODE_W + 40);
      outSide = bowLeft ? 'L' : 'R';
      inSide = bowLeft ? 'L' : 'R';
      e._sameColSide = outSide;
    } else {
      const leftToRight = cx1 <= cx2;
      outSide = leftToRight ? 'R' : 'L';
      inSide = leftToRight ? 'L' : 'R';
      e._sameColSide = '';
    }
    const inKey = `${e.to}:${inSide}`;
    const outKey = `${e.from}:${outSide}`;
    if (!incomingGroups.has(inKey)) incomingGroups.set(inKey, []);
    incomingGroups.get(inKey).push(e);
    if (!outgoingGroups.has(outKey)) outgoingGroups.set(outKey, []);
    outgoingGroups.get(outKey).push(e);
  });

  const edgeTargetY = new Map();
  incomingGroups.forEach((grp, gKey) => {
    const p2 = nodePos.get(grp[0].to);
    const isLeftSide = gKey.endsWith(':L');
    const alsoHasOutOnSide = (outgoingGroups.get(gKey) || []).length > 1;
    grp.sort((a, b) => (nodePos.get(a.from).y - nodePos.get(b.from).y) || a.label.localeCompare(b.label));
    if (grp.length === 1) {
      const isUserDir = (grp[0].from === 'user' || grp[0].to === 'user');
      const ratio = (grp[0].isAggregated && !isUserDir) ? 0.50 : (isLeftSide ? 0.36 : 0.66);
      edgeTargetY.set(grp[0].key, p2.y + p2.h * ratio);
    } else {
      const padTop = alsoHasOutOnSide ? 22 : 16;
      const padBot = alsoHasOutOnSide ? 11 : 14;
      const usableH = Math.max(18, p2.h - padTop - padBot);
      grp.forEach((e, i) => {
        edgeTargetY.set(e.key, p2.y + padTop + (usableH * i) / (grp.length - 1));
      });
    }
  });

  const edgeSourceY = new Map();
  outgoingGroups.forEach((grp, gKey) => {
    const p1 = nodePos.get(grp[0].from);
    const isRightSide = gKey.endsWith(':R');
    const alsoHasInOnSide = (incomingGroups.get(gKey) || []).length > 1;
    grp.sort((a, b) => (nodePos.get(a.to).y - nodePos.get(b.to).y) || a.label.localeCompare(b.label));
    if (grp.length === 1) {
      const isUserDir = (grp[0].from === 'user' || grp[0].to === 'user');
      const ratio = (grp[0].isAggregated && !isUserDir) ? 0.50 : (isRightSide ? 0.36 : 0.66);
      edgeSourceY.set(grp[0].key, p1.y + p1.h * ratio);
    } else {
      const padTop = alsoHasInOnSide ? 13 : 16;
      const padBot = alsoHasInOnSide ? 21 : 14;
      const usableH = Math.max(18, p1.h - padTop - padBot);
      grp.forEach((e, i) => {
        edgeSourceY.set(e.key, p1.y + padTop + (usableH * i) / (grp.length - 1));
      });
    }
  });

  const edgesSvg = allEdges.map(e => {
    const p1 = nodePos.get(e.from);
    const p2 = nodePos.get(e.to);
    const dimmed = FOCUS_PEER && e.from !== FOCUS_PEER && e.to !== FOCUS_PEER;
    const isSel = SELECTED_ITEM_KEY === ('edge:' + e.key);
    const color = kindColors[e.kind] || '#6292d9';
    const y1 = edgeSourceY.get(e.key) || (p1.y + p1.h * 0.5);
    const y2 = edgeTargetY.get(e.key) || (p2.y + p2.h * 0.5);
    let x1, x2, d, lblX;
    const crossTag = e.isCrossGroup ? '↗ ' : '';
    const effLabel = crossTag + e.label;
    const lblW = Math.min(194, Math.max(76, effLabel.length * 6.2 + 14));

    if (e._sameColSide === 'L') {
      x1 = p1.x;
      x2 = p2.x;
      const bow = Math.min(110, Math.max(54, Math.abs(y2 - y1) * 0.28));
      const ctrlX = Math.min(x1, x2) - bow;
      d = `M ${x1} ${y1} C ${ctrlX} ${y1}, ${ctrlX} ${y2}, ${x2} ${y2}`;
      lblX = x2 - 12 - lblW;
    } else if (e._sameColSide === 'R') {
      x1 = p1.x + p1.w;
      x2 = p2.x + p2.w;
      const bow = Math.min(110, Math.max(54, Math.abs(y2 - y1) * 0.28));
      const ctrlX = Math.max(x1, x2) + bow;
      d = `M ${x1} ${y1} C ${ctrlX} ${y1}, ${ctrlX} ${y2}, ${x2} ${y2}`;
      lblX = x2 + 12;
    } else {
      const leftToRight = (p1.x + p1.w / 2) <= (p2.x + p2.w / 2);
      x1 = leftToRight ? (p1.x + p1.w) : p1.x;
      x2 = leftToRight ? p2.x : (p2.x + p2.w);
      const dx = Math.max(58, Math.abs(x2 - x1) * 0.45);
      d = `M ${x1} ${y1} C ${leftToRight ? x1+dx : x1-dx} ${y1}, ${leftToRight ? x2-dx : x2+dx} ${y2}, ${x2} ${y2}`;
      lblX = leftToRight ? (x2 - 12 - lblW) : (x2 + 12);
    }
    const lblCx = lblX + lblW / 2;
    const lblY = y2 - 8;

    const strokeW = isSel ? (e.isAggregated ? '2.9' : '2.6') : (e.running ? '2.25' : (e.isAggregated ? '2.0' : '1.5'));
    const dashAttr = (!e.running && e.dashed)
      ? 'stroke-dasharray="3 3"'
      : ((!e.running && e.isCrossGroup) ? 'stroke-dasharray="7 3"' : '');
    const endMk = isSel ? 'SELECTED' : (e.endMarkerKind || e.kind);
    // Always keep only ONE arrowhead pointing from caller (from) to callee (to), even when aggregated!
    const startMkAttr = '';
    const lblTextInner = e.isAggregated && e.labelPrefix
      ? `<tspan fill="${isSel ? '#a3c3ff' : '#b7beca'}" font-weight="700">${esc(crossTag + e.labelPrefix)}</tspan>${esc(e.labelRest || '')}`
      : esc(effLabel);
    const crossNote = e.isCrossGroup ? ' [Cross-Group Connection]' : '';
    const tipTxt = e.isAggregated
      ? `${e.summary}${crossNote} — click line or label to view all ${e.count} communications`
      : `@${e.from} → @${e.to}: ${e.label}${crossNote}`;

    const clickHandler = `onclick="selectFlowEdge('${esc(e.key)}')"`;

    return `
      <g class="flow-edge-group" opacity="${dimmed ? '0.18' : '0.98'}" ${clickHandler}>
        <title>${esc(tipTxt)}</title>
        <path d="${d}" fill="none" stroke="transparent" stroke-width="16" style="pointer-events:stroke" />
        <path class="edge-vis-line ${e.running ? 'edge-running' : ''}" d="${d}" fill="none" stroke="${isSel ? '#98c8ff' : color}" stroke-width="${strokeW}"
              ${dashAttr}
              ${startMkAttr}
              marker-end="url(#arrow-${esc(endMk)})" />
        <rect class="edge-lbl-rect" x="${lblX}" y="${lblY}" width="${lblW}" height="16" rx="4"
              fill="${isSel ? '#1a202c' : (e.isAggregated ? '#13171e' : '#111316')}" stroke="${isSel ? '#98c8ff' : color}" stroke-width="${isSel ? '1.5' : (e.isAggregated ? '1.05' : '0.85')}" />
        <text x="${lblCx}" y="${lblY + 11}" text-anchor="middle" fill="#b2b2b2" font-family="monospace" font-size="9.5">${lblTextInner}</text>
      </g>
    `;
  }).join('');

  function renderResizeGripSvg(key, x, y, w, h) {
    const gx = x + w;
    const gy = y + h;
    return `
      <g class="flow-resize-grip" onmousedown="startFlowNodeResize(event,'${esc(key)}')" onclick="event.stopPropagation()">
        <title>Drag corner to resize box (expand to spread connections)</title>
        <polygon points="${gx - 16},${gy} ${gx},${gy} ${gx},${gy - 16}" fill="transparent" />
        <line x1="${gx - 11}" y1="${gy - 3}" x2="${gx - 3}" y2="${gy - 11}" stroke="#6e788a" stroke-width="1.4" stroke-linecap="round" />
        <line x1="${gx - 6}" y1="${gy - 3}" x2="${gx - 3}" y2="${gy - 6}" stroke="#97a2b8" stroke-width="1.4" stroke-linecap="round" />
      </g>
    `;
  }

  const nodesSvg = Array.from(nodePos.entries()).map(([pid, info]) => {
    const nw = info.w || NODE_W;
    const nh = info.h || (info.isSub ? SUB_H : NODE_H);
    const maxChars = Math.max(20, Math.floor((nw - 28) / 6.1));
    const dimOutsideTime = grayoutInactive && !activePeersInSpan.has(pid);
    const nodeOpacityAttr = dimOutsideTime ? 'opacity="0.38"' : '';

    if (info.isSub) {
      const sb = info.node;
      return `
        <g class="flow-draggable-node" ${nodeOpacityAttr}
           onmousedown="startFlowNodeDrag(event,'${esc(pid)}')"
           onclick="if(!wasRecentFlowDrag())selectSubagentItem('${esc(info.groupInitiator || info.parentId)}','${esc(sb.subagent_id)}','${esc(sb.description)}')">
          <rect x="${info.x}" y="${info.y}" width="${nw}" height="${nh}" rx="5" fill="#14161a" stroke="#3c4250" stroke-dasharray="3 2" />
          <text x="${info.x + 10}" y="${info.y + 17}" fill="#b6becc" font-family="monospace" font-size="10" font-weight="600">[${esc(sb.agent_type)}] ${esc(shortModelLabel(sb.main_model||''))}</text>
          <text x="${info.x + 10}" y="${info.y + 35}" fill="#a09e98" font-family="monospace" font-size="10.2">${esc(sb.description.slice(0, maxChars))}</text>
          ${renderResizeGripSvg(pid, info.x, info.y, nw, nh)}
        </g>
      `;
    }

    if (pid === 'user') {
      const userPrompts = visibleRawCommEdges.filter(e => e.from === 'user');
      const userResps = visibleRawCommEdges.filter(e => e.to === 'user');
      const latestPromptObj = userPrompts.length ? userPrompts[userPrompts.length - 1] : null;
      const latestSnippet = latestPromptObj
        ? String(latestPromptObj.raw_summary || latestPromptObj.summary || '').replace(/\s+/g, ' ').trim()
        : 'Send prompt from Transcript Window';
      const waitingReply = FLOW_TIME_FILTER.followTo && userPrompts.some(e => e.running);
      const isUserSel = SELECTED_ITEM_KEY === 'peer:user';
      const uCol = '#e0af68';
      const actionBoxH = Math.max(21, nh - 75);
      return `
        <g class="flow-draggable-node" ${nodeOpacityAttr}
           onmousedown="startFlowNodeDrag(event,'user')"
           onclick="if(!wasRecentFlowDrag())openUserInputInspector()">
          <title>User Input Node (@user) — ${userPrompts.length} message(s) sent, ${userResps.length} response(s) received. Click to inspect all prompts &amp; responses.</title>
          <rect x="${info.x}" y="${info.y}" width="${nw}" height="${nh}" rx="6"
                fill="#1b1b1f" stroke="${isUserSel ? '#3b7bfa' : (waitingReply ? '#54a362' : '#6c5a3e')}"
                stroke-width="${isUserSel ? '2.1' : '1.4'}" />
          <rect x="${info.x}" y="${info.y}" width="${nw}" height="3" rx="2" fill="${isUserSel ? '#3b7bfa' : uCol}" fill-opacity="0.86" />
          <circle cx="${info.x + 13}" cy="${info.y + 18}" r="3.8"
                  fill="${waitingReply ? '#54a362' : uCol}"
                  class="${waitingReply ? 'pulse-dot' : ''}" />
          <text x="${info.x + 22}" y="${info.y + 22}" fill="#e6bd7f" font-family="monospace" font-size="11.5" font-weight="700">&#9000; USER INPUT</text>
          <text x="${info.x + nw - 10}" y="${info.y + 21}" text-anchor="end" fill="${uCol}" font-family="monospace" font-size="9.5" font-weight="600">@USER</text>

          <rect x="${info.x + 8}" y="${info.y + 28}" width="${nw - 16}" height="16" rx="3" fill="#131519" stroke="#332e26" />
          <text x="${info.x + 14}" y="${info.y + 39}" fill="#c8c2b6" font-family="monospace" font-size="9.5">sent: ${userPrompts.length} msg${userPrompts.length === 1 ? '' : 's'} &middot; recv: ${userResps.length} resp</text>

          <rect x="${info.x + 8}" y="${info.y + 48}" width="${nw - 16}" height="${actionBoxH}" rx="3" fill="#101215" stroke="#282c35" />
          <text x="${info.x + 14}" y="${info.y + 62}" fill="#b2b2b2" font-family="monospace" font-size="9.8">&gt; ${esc(latestSnippet.slice(0, maxChars))}</text>

          <text x="${info.x + 10}" y="${info.y + nh - 10}" fill="#8c92a0" font-family="monospace" font-size="9.8">${esc((waitingReply ? 'awaiting agent response...' : 'transcript prompt · click to view').slice(0, maxChars))}</text>
          ${renderResizeGripSvg('user', info.x, info.y, nw, nh)}
        </g>
      `;
    }

    const n = info.node;
    const act = activities[pid] || {};
    const peerLeases = leases.filter(l => l.owner_peer === pid);
    const wMatch = workers.find(w => w.peer_id === pid);
    const wid = wMatch ? wMatch.worker_id : '';
    const vCol = vendorColor(n.vendor);
    const isRunning = FLOW_TIME_FILTER.followTo && (n.status === 'running' || act.worker_status === 'running');
    const isSelected = FOCUS_PEER === pid || SELECTED_ITEM_KEY === ('peer:' + pid);
    const isInit = Boolean(n.is_initiator);

    const actionLine = (act.current_action || n.role || 'idle').slice(0, maxChars);
    const nodeModel = shortModelLabel(n.model || act.main_model || (n.vendor === 'human' ? 'operator' : 'auto'));
    const vendorTag = esc((n.vendor === 'antigravity' ? 'AGY' : (n.vendor || 'PEER')).toUpperCase().slice(0, 8));
    const leaseLine = peerLeases.length
      ? `lock #${peerLeases[0].fence}: ${shortPath(peerLeases[0].path_pattern)}`
      : (act.total_tokens ? `${(act.total_tokens/1000).toFixed(1)}k tok (${act.cache_hit_pct||0}% cache)` : (n.transport || 'session'));
    const actionBoxH = Math.max(21, nh - 75);

    return `
      <g class="flow-draggable-node" ${nodeOpacityAttr}
         onmousedown="startFlowNodeDrag(event,'${esc(pid)}')"
         onclick="if(!wasRecentFlowDrag())selectPeerItem('${esc(pid)}','${esc(n.session_id||'')}', '${esc(n.vendor||'')}', ${n.pid||0}, '${esc(wid)}', '@${esc(pid)}', '${esc(info.groupInitiator || '')}')">
        <rect x="${info.x}" y="${info.y}" width="${nw}" height="${nh}" rx="6"
              fill="${isInit ? '#1b1e24' : '#181a1e'}" stroke="${isSelected ? '#3b7bfa' : (isRunning ? '#54a362' : (isInit ? '#4a5262' : '#3a404d'))}"
              stroke-width="${isSelected ? '2.0' : '1.2'}" />
        <rect x="${info.x}" y="${info.y}" width="${nw}" height="3" rx="2" fill="${isSelected ? '#3b7bfa' : vCol}" fill-opacity="0.72" />
        <circle cx="${info.x + 13}" cy="${info.y + 18}" r="3.8"
                fill="${isRunning ? '#54a362' : (n.status === 'failed' || n.status === 'blocked' ? '#eb6161' : vCol)}"
                class="${isRunning ? 'pulse-dot' : ''}" />
        <text x="${info.x + 22}" y="${info.y + 22}" fill="#a09e98" font-family="monospace" font-size="11.5" font-weight="700">${isInit ? '★ ' : ''}@${esc(pid.slice(0, Math.max(16, maxChars - 10)))}</text>
        <text x="${info.x + nw - 10}" y="${info.y + 21}" text-anchor="end" fill="${vCol}" font-family="monospace" font-size="9.5" font-weight="600">${vendorTag}</text>

        <rect x="${info.x + 8}" y="${info.y + 28}" width="${nw - 16}" height="16" rx="3" fill="#131519" stroke="#2d323c" />
        <text x="${info.x + 14}" y="${info.y + 39}" fill="#b3bac9" font-family="monospace" font-size="9.5">model: ${esc(nodeModel)}</text>

        <rect x="${info.x + 8}" y="${info.y + 48}" width="${nw - 16}" height="${actionBoxH}" rx="3" fill="#101215" stroke="#282c35" />
        <text x="${info.x + 14}" y="${info.y + 62}" fill="#b2b2b2" font-family="monospace" font-size="9.8">&gt; ${esc(actionLine)}</text>

        <text x="${info.x + 10}" y="${info.y + nh - 10}" fill="#8c92a0" font-family="monospace" font-size="9.8">${esc(leaseLine.slice(0, maxChars))}</text>
        ${renderResizeGripSvg(pid, info.x, info.y, nw, nh)}
      </g>
    `;
  }).join('');

  const markerDefs = Object.entries({...kindColors, SELECTED: '#98c8ff'}).map(([k, col]) => `
    <marker id="arrow-${k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="${col}" />
    </marker>
  `).join('');

  // Render detached initiator items directly ON the diagram area, moved flush to the right border (or wherever dragged)!
  const detX = vbMaxX - DET_W - 10;
  const detachedRightSvg = visibleDetachedTrees.length ? (`
    <g>
      <line x1="${detX - 12}" y1="${PAD_Y - 18}" x2="${detX - 12}" y2="${Math.max(PAD_Y + visibleDetachedTrees.length * (DET_H + DET_GAP) - 4, 120)}"
            stroke="#474c57" stroke-width="1" stroke-dasharray="3 4" />
      <text x="${detX}" y="${PAD_Y - 8}" fill="#9399a1" font-family="monospace" font-size="9.5" font-weight="700">DETACHED (${visibleDetachedTrees.length})</text>
      ${visibleDetachedTrees.map((tr, idx) => {
        const detKey = 'detached:' + tr.initiator;
        const dSz = sizeForKey(detKey, DET_W, DET_H, 185, 62);
        const dPos = FLOW_NODE_POS[detKey];
        const dx = dPos ? dPos.x : detX;
        const dy = dPos ? dPos.y : (PAD_Y + idx * (DET_H + DET_GAP));
        nodePos.set(detKey, {x: dx, y: dy, w: dSz.w, h: dSz.h, minW: 185, minH: 62, isDetached: true});
        const lead = tr.roots[0] || tr.members[0] || {};
        const lpid = lead.peer_id || tr.initiator;
        const lact = activities[lpid] || {};
        const lmodel = (lead.model || lact.main_model || lead.vendor || 'session').slice(0, 27);
        const wMatch = workers.find(w => w.peer_id === lpid);
        const wid = wMatch ? wMatch.worker_id : '';
        const btnW = 58;
        const btnX = dx + dSz.w - btnW - 7;
        const detOp = (grayoutInactive && !isDetachedTreeActive(tr)) ? '0.35' : '0.88';
        return `
          <g class="flow-draggable-node" opacity="${detOp}"
             onmousedown="startFlowNodeDrag(event,'${esc(detKey)}')"
             onclick="if(!wasRecentFlowDrag())selectPeerItem('${esc(lpid)}','${esc(lead.session_id||'')}','${esc(lead.vendor||'')}',${lead.pid||0},'${esc(wid)}','@${esc(lpid)}')">
            <title>Detached @${esc(tr.initiator)} (${esc(tr.wsShort)}) — drag to move, drag corner to resize, or click + Attach</title>
            <rect x="${dx}" y="${dy}" width="${dSz.w}" height="${dSz.h}" rx="6"
                  fill="#14161a" stroke="#3c4250" stroke-width="1.2" stroke-dasharray="4 3" />
            <rect x="${dx}" y="${dy}" width="3" height="${dSz.h}" rx="2" fill="#48505f" opacity="0.85" />
            <circle cx="${dx + 13}" cy="${dy + 16}" r="3.5" fill="#6d90bc" />
            <text x="${dx + 21}" y="${dy + 20}" fill="#a09e98" font-family="monospace" font-size="10.8" font-weight="700">${tr.isInitiatorTree ? '★ ' : ''}@${esc(tr.initiator.slice(0, 14))}</text>
            <g class="flow-attach-btn" onmousedown="event.stopPropagation()" onclick="event.stopPropagation();attachFlowInitiator('${esc(tr.initiator)}')">
              <title>Reconnect @${esc(tr.initiator)} to Flowchart</title>
              <rect x="${btnX}" y="${dy + 6}" width="${btnW}" height="17" rx="3.5" fill="#1a1d23" stroke="#3e4656" stroke-width="1" />
              <text x="${btnX + btnW / 2}" y="${dy + 18}" text-anchor="middle" fill="#b4bac5" font-family="monospace" font-size="9.4" font-weight="600">+ Attach</text>
            </g>
            <text x="${dx + 11}" y="${dy + 40}" fill="#a8b0bd" font-family="monospace" font-size="9.3">${esc(lmodel)}</text>
            <text x="${dx + 11}" y="${dy + 57}" fill="#7d848f" font-family="monospace" font-size="9.2">${esc(tr.wsShort.slice(0, 18))} &middot; ${tr.members.length}p${tr.tasks.length ? ' · '+tr.tasks.length+'t' : ''}</text>
            ${renderResizeGripSvg(detKey, dx, dy, dSz.w, dSz.h)}
          </g>
        `;
      }).join('')}
    </g>
  `) : '';

  // Keep sceneMinX wide enough when left-side cross-group C-curve bows extend past PAD_X!
  if (allEdges.some(e => e._sameColSide === 'L')) {
    sceneMinX = Math.min(sceneMinX, PAD_X - 125);
  }
  const adjVbX = Math.min(0, Math.floor(sceneMinX));
  const adjSvgW = Math.max(320, vbMaxX - adjVbX);

  LAST_FLOW_NODE_MAP = nodePos;
  const prevVbX = LAST_FLOW_VB.initialized ? LAST_FLOW_VB.x : adjVbX;
  const prevVbY = LAST_FLOW_VB.initialized ? LAST_FLOW_VB.y : vbY;
  const dVbX = adjVbX - prevVbX;
  const dVbY = vbY - prevVbY;
  LAST_FLOW_VB = {x: adjVbX, y: vbY, w: adjSvgW, h: svgH, initialized: true};

  const scaledW = Math.round(adjSvgW * FLOW_ZOOM);
  const scaledH = Math.round(svgH * FLOW_ZOOM);
  const zLbl = document.getElementById('flowZoomLbl');
  if (zLbl) zLbl.textContent = Math.round(FLOW_ZOOM * 100) + '%';

  const flowContEl = document.getElementById('flowSvgContainer');
  const curVisX = FLOW_PAN.x - ((wrapEl && wrapEl.scrollLeft) || 0);
  const curVisY = FLOW_PAN.y - ((wrapEl && wrapEl.scrollTop) || 0);
  if (flowContEl && flowContEl.style) {
    flowContEl.style.transform = (FLOW_PAN.x || FLOW_PAN.y) ? `translate(${FLOW_PAN.x}px, ${FLOW_PAN.y}px)` : '';
  }
  flowContEl.innerHTML = (nodePos.size || visibleDetachedTrees.length)
    ? `<svg width="${scaledW}" height="${scaledH}" viewBox="${adjVbX} ${vbY} ${adjSvgW} ${svgH}" xmlns="http://www.w3.org/2000/svg" style="user-select:none">
         <defs>${markerDefs}</defs>
         ${clusterRectsSvg}
         ${edgesSvg}
         ${nodesSvg}
         ${detachedRightSvg}
       </svg>`
    : (removeInactive
        ? '<div class="empty-hint">No active items in the selected time span. <button type="button" class="btn btn-xs" style="margin-left:6px" onclick="setFlowTimePreset(\'all\')">Show All History</button></div>'
        : '<div class="empty-hint">No connected agents yet.</div>');

  // Keep world origin stationary on screen when viewBox expands left/up into negative coordinates!
  if ((dVbX !== 0 || dVbY !== 0) && wrapEl) {
    const ms = measureNaturalMaxScroll(wrapEl, flowContEl, FLOW_PAN);
    applyCanvasVisualOffset(
      wrapEl,
      flowContEl,
      FLOW_PAN,
      curVisX + dVbX * FLOW_ZOOM,
      curVisY + dVbY * FLOW_ZOOM,
      ms.maxX,
      ms.maxY
    );
  }

  // Right companion step timeline (filtered to attached chart peers and selected From..To time span)
  const seqItems = [];
  Object.values(activities).forEach(a => {
    if (FOCUS_PEER && a.peer_id !== FOCUS_PEER) return;
    if (!FOCUS_PEER && !visiblePeerIds.has(a.peer_id)) return;
    if (isTimeFiltered && !activePeersInSpan.has(a.peer_id)) return;
    (a.steps || []).slice(-4).reverse().forEach(st => {
      seqItems.push(`
        <div class="card" style="padding:5px 7px;background:#14161a">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:5px">
            <span style="font-family:var(--mono);font-size:10.5px;color:var(--fg-bright)"><b>@${esc(a.peer_id)}</b></span>
            <span class="step-pill step-${esc(st.kind)}">${esc(st.kind)} &middot; ${esc(st.tool)}</span>
          </div>
          <div style="font-family:var(--mono);font-size:10.5px;color:var(--fg-muted);margin-top:3px;word-break:break-all">${esc(st.detail)}</div>
        </div>
      `);
    });
  });
  document.getElementById('seqSubhint').textContent = FOCUS_PEER
    ? `@${FOCUS_PEER}`
    : (isTimeFiltered ? `Filtered (${rawCommEdges.length} ev)` : 'Internal tool steps');
  document.getElementById('sequenceTimeline').innerHTML = seqItems.length
    ? seqItems.join('')
    : '<div class="empty-hint">No intra-agent tool steps recorded yet.</div>';
}

/* ---------------- 2. DEDICATED SVG SEQUENCE DIAGRAM (SINGLE RELATED AGENT GROUP) ---------------- */

function onSeqGroupChange() {
  ACTIVE_SEQ_GROUP_INITIATOR = document.getElementById('seqGroupSelect').value || '';
  if (STATE) {
    renderSequenceDiagram(STATE);
    renderSessions(STATE);
  }
}

function findTreeForPeer(trees, peerId) {
  if (!peerId) return null;
  return trees.find(tr =>
    tr.initiator === peerId ||
    tr.members.some(m => m.peer_id === peerId) ||
    tr.members.some(m => (m.subagents || []).some(sb => sb.subagent_id === peerId))
  ) || null;
}

function renderSequenceDiagram(data) {
  const aliases = data.initiator_aliases || {};
  const activities = data.agent_activities || {};
  const peers = data.peers || [];
  const tasks = data.tasks || [];
  const newestFirst = document.getElementById('seqNewestFirstChk').checked;
  const seqSubsEl = document.getElementById('seqShowSubsChk');
  if (seqSubsEl && seqSubsEl.checked !== SHOW_SUBAGENTS) seqSubsEl.checked = SHOW_SUBAGENTS;
  const includeSubs = SHOW_SUBAGENTS;

  const trees = buildInitiatorTrees(data);
  if (!trees.length) {
    document.getElementById('seqGroupSelect').innerHTML = '<option value="">No groups</option>';
    document.getElementById('seqDiagramSvgContainer').innerHTML = '<div class="empty-hint">No agent groups available yet.</div>';
    return;
  }

  // ALWAYS prioritize ACTIVE_SEQ_GROUP_INITIATOR (set by Left Pane group/item click or dropdown) over FOCUS_PEER!
  let selectedTree = (ACTIVE_SEQ_GROUP_INITIATOR && trees.find(tr => tr.initiator === ACTIVE_SEQ_GROUP_INITIATOR))
    || (FOCUS_PEER && findTreeForPeer(trees, FOCUS_PEER))
    || trees[0];
  ACTIVE_SEQ_GROUP_INITIATOR = selectedTree.initiator;

  // Populate group selector dropdown
  const grpSel = document.getElementById('seqGroupSelect');
  grpSel.innerHTML = trees.map(tr => {
    const lbl = `${tr.isInitiatorTree ? '★ ' : ''}@${tr.initiator} · ${tr.wsShort} (${tr.members.length}p, ${tr.tasks.length}t)`;
    return `<option value="${esc(tr.initiator)}" ${tr.initiator === selectedTree.initiator ? 'selected' : ''}>${esc(lbl)}</option>`;
  }).join('');

  // Collect all owned participants of THIS group + external cross-group peers (`isExternal: true`)!
  const candidateActors = new Set();
  const actorMeta = new Map();
  const groupMemberSet = new Set();

  peers.forEach(p => {
    const act = activities[p.peer_id] || {};
    actorMeta.set(p.peer_id, {
      id: p.peer_id,
      vendor: p.vendor,
      model: shortModelLabel(p.model || act.main_model || ''),
      session_id: p.session_id || '',
      pid: p.pid || 0,
      fallbackTs: p.created_at || p.last_seen_at || 0,
      isInit: false,
      isSub: false,
      isExternal: false
    });
  });

  function registerSeqSubtree(node) {
    candidateActors.add(node.peer_id);
    groupMemberSet.add(node.peer_id);
    const am = actorMeta.get(node.peer_id) || {
      id: node.peer_id,
      vendor: node.vendor,
      model: shortModelLabel(node.model || (activities[node.peer_id] || {}).main_model || ''),
      session_id: node.session_id || '',
      pid: node.pid || 0,
      fallbackTs: node.created_at || node.last_seen_at || 0,
      isInit: false,
      isSub: false,
      isExternal: false
    };
    if (node.is_initiator) am.isInit = true;
    actorMeta.set(node.peer_id, am);
    (node.children || []).forEach(registerSeqSubtree);
    if (includeSubs) {
      (node.subagents || []).slice(0, 6).forEach(sb => {
        const sbActorId = sb.subagent_id;
        candidateActors.add(sbActorId);
        groupMemberSet.add(sbActorId);
        actorMeta.set(sbActorId, {
          id: sbActorId,
          displayLabel: `⚙ ${sb.agent_type}: ${sb.description.slice(0, 15)}`,
          vendor: 'claude',
          model: shortModelLabel(sb.main_model || ''),
          session_id: sb.subagent_id,
          pid: 0,
          fallbackTs: sb.updated_at || 0,
          isInit: false,
          isSub: true,
          isExternal: false
        });
      });
    }
  }

  (selectedTree.members || []).forEach(m => {
    candidateActors.add(m.peer_id);
    groupMemberSet.add(m.peer_id);
  });
  selectedTree.roots.forEach(registerSeqSubtree);

  // Register cross-group external peers as dashed right-side lifelines so cross-group calls render without merging groups!
  (selectedTree.crossRefs || []).forEach(ref => {
    const extId = ref.peer_id;
    if (groupMemberSet.has(extId)) return;
    candidateActors.add(extId);
    const existing = actorMeta.get(extId) || {id: extId, vendor: ref.vendor || 'peer', model: '', session_id: '', pid: 0, fallbackTs: ref.last_ts || 0};
    actorMeta.set(extId, {
      ...existing,
      isInit: false,
      isSub: false,
      isExternal: true,
      externalGroup: ref.target_group,
      displayLabel: `↗ @${extId.slice(0, 15)}`
    });
  });

  // Guarantee any task creator inside this group is marked as Initiator (`isInit = true`)
  tasks.forEach(t => {
    const c = canonicalPeer(t.creator_peer, aliases);
    if (c && groupMemberSet.has(c) && !['user', 'queue', 'desk-ui', 'human'].includes(c)) {
      const am = actorMeta.get(c);
      if (am) am.isInit = true;
    }
  });

  // Build deduplicated chronological events strictly for THIS single related group
  const events = [];
  const msgDispatchTasks = new Set();

  (data.messages || []).forEach(m => {
    const fRaw = canonicalPeer(m.from_peer, aliases);
    const toRaw = canonicalPeer(m.to_peer, aliases);
    const isHuman = h => ['user', 'human', 'desk-ui'].includes(h);
    const f = isHuman(fRaw) ? 'user' : fRaw;
    const isBroadcast = (toRaw === '@all' || toRaw === 'all');
    const to = (!isBroadcast && isHuman(toRaw)) ? 'user' : toRaw;
    const inGroup = groupMemberSet.has(f) || groupMemberSet.has(to) || (isBroadcast && groupMemberSet.has(f));
    if (!inGroup) return;
    if ((m.kind === 'DISPATCH' || m.kind === 'PROMPT') && m.task_id && m.task_id !== '-') {
      msgDispatchTasks.add(m.task_id);
    }
    if ((f === 'user' || to === 'user') && !candidateActors.has('user')) {
      candidateActors.add('user');
      actorMeta.set('user', {
        id: 'user',
        displayLabel: '⌨ USER INPUT (@user)',
        vendor: 'human',
        model: 'transcript prompt',
        fallbackTs: m.created_at || 0,
        isUser: true,
        isInit: false,
        isSub: false,
        isExternal: false
      });
    }
    if (!candidateActors.has(f)) return;
    if (!isBroadcast && !candidateActors.has(to)) return;

    events.push({
      ts: m.created_at || 0,
      msg_id: m.msg_id || 0,
      from: f,
      to: isBroadcast ? '@all' : to,
      is_broadcast: isBroadcast,
      kind: m.kind,
      check_badge: m.check_badge || '',
      task_id: m.task_id,
      summary: m.summary || m.wire_text,
      wire_text: m.wire_text || '',
      tokens: m.est_tokens || 0,
      ptr: m.ptr || '',
      ws: selectedTree.workspace || '',
      is_return: ['VERDICT', 'DONE', 'ANSWER', 'RESPONSE', 'STATUS_REPLY'].includes(m.kind)
    });
  });

  // Backfill DISPATCH / PROMPT / running status for tasks in this group that predated explicit messages
  tasks.forEach(t => {
    const cRaw = canonicalPeer(t.creator_peer, aliases);
    const c = ['user', 'human', 'desk-ui'].includes(cRaw) ? 'user' : cRaw;
    const a = canonicalPeer(t.assignee_peer, aliases);
    if (!groupMemberSet.has(c) && !groupMemberSet.has(a)) return;
    if (c === 'user' && groupMemberSet.has(a) && !candidateActors.has('user')) {
      candidateActors.add('user');
      actorMeta.set('user', {
        id: 'user',
        displayLabel: '⌨ USER INPUT (@user)',
        vendor: 'human',
        model: 'transcript prompt',
        fallbackTs: t.created_at || 0,
        isUser: true,
        isInit: false,
        isSub: false,
        isExternal: false
      });
    }
    if (c && a && candidateActors.has(c) && candidateActors.has(a) && !msgDispatchTasks.has(t.task_id)) {
      let inPtr = '';
      try { inPtr = (JSON.parse(t.input_ptrs_json || '[]')[0] || ''); } catch (e) {}
      events.push({
        ts: t.created_at || 0,
        msg_id: 0,
        from: c,
        to: a,
        kind: c === 'user' ? 'PROMPT' : 'DISPATCH',
        task_id: t.task_id,
        summary: `[${t.kind}] ${t.title}`,
        tokens: 0,
        ptr: t.contract_ptr || inPtr || t.result_ptr || '',
        ws: t.workspace || '',
        is_return: false
      });
    }
  });

  // Optionally include subagent spawn/completion events when Include Subagents is checked
  if (includeSubs) {
    function emitSubtreeSubagentEvents(node) {
      (node.subagents || []).slice(0, 6).forEach(sb => {
        if (!candidateActors.has(sb.subagent_id)) return;
        events.push({
          ts: sb.updated_at || 0,
          msg_id: 0,
          from: node.peer_id,
          to: sb.subagent_id,
          kind: sb.finished ? 'DONE' : 'DISPATCH',
          task_id: sb.agent_type,
          summary: sb.description,
          tokens: 0,
          ptr: sb.transcript_path || '',
          ws: selectedTree.workspace || '',
          is_return: Boolean(sb.finished)
        });
      });
      (node.children || []).forEach(emitSubtreeSubagentEvents);
    }
    selectedTree.roots.forEach(emitSubtreeSubagentEvents);
  }

  // Compute earliest message timestamp per actor so default order places ALL Initiators on the left sorted by first message time!
  const firstMsgTs = new Map();
  events.forEach(ev => {
    if (!ev.ts) return;
    if (ev.from && ev.ts < (firstMsgTs.has(ev.from) ? firstMsgTs.get(ev.from) : Infinity)) {
      firstMsgTs.set(ev.from, ev.ts);
    }
    if (!ev.is_broadcast && ev.to && ev.ts < (firstMsgTs.has(ev.to) ? firstMsgTs.get(ev.to) : Infinity)) {
      firstMsgTs.set(ev.to, ev.ts);
    }
  });
  tasks.forEach(t => {
    const ts = t.created_at || t.updated_at || 0;
    if (!ts) return;
    const c = canonicalPeer(t.creator_peer, aliases);
    const a = canonicalPeer(t.assignee_peer, aliases);
    [c, a].forEach(pid => {
      if (pid && candidateActors.has(pid) && !firstMsgTs.has(pid)) {
        firstMsgTs.set(pid, ts);
      }
    });
  });

  const defaultActors = Array.from(candidateActors).sort((a, b) => {
    const ma = actorMeta.get(a) || {};
    const mb = actorMeta.get(b) || {};
    // 0. User Input node (@user) on far left (column 0)!
    const ua = ma.isUser ? 1 : 0;
    const ub = mb.isUser ? 1 : 0;
    if (ua !== ub) return ub - ua;
    // 1. Owned group Initiator next on left; external cross-group actors on far right!
    const ia = ma.isInit ? 1 : 0;
    const ib = mb.isInit ? 1 : 0;
    if (ia !== ib) return ib - ia;
    const ea = ma.isExternal ? 1 : 0;
    const eb = mb.isExternal ? 1 : 0;
    if (ea !== eb) return ea - eb;
    // 2. Sort ascending by first message time
    const ta = firstMsgTs.has(a) ? firstMsgTs.get(a) : (ma.fallbackTs || Infinity);
    const tb = firstMsgTs.has(b) ? firstMsgTs.get(b) : (mb.fallbackTs || Infinity);
    if (ta !== tb) return ta - tb;
    // 3. Tie-break: workers/peers before native subagents, then alphabetical
    const sa = ma.isSub ? 1 : 0;
    const sb = mb.isSub ? 1 : 0;
    if (sa !== sb) return sa - sb;
    return String(a).localeCompare(String(b));
  });

  // Apply user's custom actor positions for this group (if moved via drag or ‹/› buttons)
  const groupKey = selectedTree.initiator;
  const savedOrder = Array.isArray(SEQ_ACTOR_ORDER[groupKey]) ? SEQ_ACTOR_ORDER[groupKey] : null;
  let orderedActors;
  if (!savedOrder || !savedOrder.length) {
    orderedActors = defaultActors.slice();
  } else {
    const validSet = new Set(defaultActors);
    const kept = savedOrder.filter(id => validSet.has(id));
    const keptSet = new Set(kept);
    const newlyAdded = defaultActors.filter(id => !keptSet.has(id));
    const newUsers = newlyAdded.filter(id => (actorMeta.get(id) || {}).isUser);
    const newInits = newlyAdded.filter(id => !(actorMeta.get(id) || {}).isUser && (actorMeta.get(id) || {}).isInit);
    const newOthers = newlyAdded.filter(id => !(actorMeta.get(id) || {}).isUser && !(actorMeta.get(id) || {}).isInit);
    let lastInitIdx = -1;
    kept.forEach((id, idx) => {
      const km = actorMeta.get(id) || {};
      if (km.isUser || km.isInit) lastInitIdx = idx;
    });
    orderedActors = [
      ...newUsers,
      ...kept.slice(0, lastInitIdx + 1),
      ...newInits,
      ...kept.slice(lastInitIdx + 1),
      ...newOthers
    ];
  }

  // Resolve broadcast `@all` visual target & apply [From..To] inactive item behavior when time filter applies
  const seqSpan = getActiveSpanInfo(data);
  const timeFilterInSeq = (VIEW_MODE !== 'sequence' && seqSpan.isTimeFiltered);
  const seqFloorTs = seqSpan.filterFloorTs != null ? seqSpan.filterFloorTs : seqSpan.effFrom;
  const visibleEvents = timeFilterInSeq
    ? events.filter(ev => !ev.ts || (ev.ts >= seqFloorTs - 0.5 && ev.ts <= seqSpan.effTo + 0.5))
    : events.slice();
  const activeSeqActors = new Set();
  visibleEvents.forEach(ev => {
    if (ev.from) activeSeqActors.add(ev.from);
    if (!ev.is_broadcast && ev.to) activeSeqActors.add(ev.to);
  });
  if (timeFilterInSeq) {
    seqSpan.activePeers.forEach(pid => {
      if (candidateActors.has(pid)) activeSeqActors.add(pid);
    });
    if (seqSpan.removeInactive) {
      const filteredActors = orderedActors.filter(id => activeSeqActors.has(id));
      orderedActors = filteredActors.length ? filteredActors : [selectedTree.initiator];
    }
  }

  const orderedActorSet = new Set(orderedActors);
  const renderedEvents = [];
  visibleEvents.forEach(ev => {
    const resolvedTo = ev.is_broadcast ? (orderedActors[orderedActors.length - 1] || ev.from) : ev.to;
    if (orderedActorSet.has(ev.from) && orderedActorSet.has(resolvedTo)) {
      renderedEvents.push(ev.is_broadcast ? {...ev, to: resolvedTo} : ev);
    }
  });
  events.splice(0, events.length, ...renderedEvents);

  events.sort((a, b) => newestFirst
    ? ((b.ts - a.ts) || ((b.msg_id || 0) - (a.msg_id || 0)))
    : ((a.ts - b.ts) || ((a.msg_id || 0) - (b.msg_id || 0)))
  );

  const COL_W = 228;
  const LEFT_PAD = 96;
  const HEADER_H = 68;
  const ROW_H = 58;
  const svgW = Math.max(680, LEFT_PAD + orderedActors.length * COL_W + 50);
  const svgH = Math.max(300, HEADER_H + Math.max(1, events.length) * ROW_H + 64);

  const actorX = new Map();
  const actorSlotX = new Map();
  orderedActors.forEach((id, idx) => {
    const slotCx = LEFT_PAD + idx * COL_W + COL_W / 2;
    actorSlotX.set(id, slotCx);
    if (SEQ_DRAG && SEQ_DRAG.moved && SEQ_DRAG.groupKey === groupKey && SEQ_DRAG.actorId === id) {
      actorX.set(id, SEQ_DRAG.dragCenterX);
    } else {
      actorX.set(id, slotCx);
    }
  });
  LAST_SEQ_RENDER_META = {
    groupKey,
    orderedActors: orderedActors.slice(),
    actorX: new Map(actorSlotX),
    colW: COL_W,
    leftPad: LEFT_PAD
  };

  // Compute vertical row indices per task for shaded Worker Activation Bars along lifelines!
  const taskSpanRows = new Map();
  events.forEach((ev, idx) => {
    if (!ev.task_id || ev.task_id === '-') return;
    const cur = taskSpanRows.get(ev.task_id) || {worker: '', startIdx: idx, endIdx: idx, running: false};
    if (ev.kind === 'DISPATCH' || ev.kind === 'PROMPT') cur.worker = ev.to;
    if (ev.is_return && !cur.worker) cur.worker = ev.from;
    cur.startIdx = Math.min(cur.startIdx, idx);
    cur.endIdx = Math.max(cur.endIdx, idx);
    taskSpanRows.set(ev.task_id, cur);
  });
  tasks.forEach(t => {
    if (t.status === 'running' && taskSpanRows.has(t.task_id)) {
      const sp = taskSpanRows.get(t.task_id);
      sp.running = true;
      sp.endIdx = newestFirst ? 0 : Math.max(sp.endIdx, events.length - 1);
    }
  });

  const kindColors = {
    DISPATCH: '#6292d9', PROMPT: '#e0af68', CONTEXT: '#b48ead', STATUS_REQ: '#5bc0de', STATUS_REPLY: '#54a362', INTERRUPT: '#f07178',
    VERDICT: '#54a362', DONE: '#54a362', RESPONSE: '#54a362',
    CONTRACT: '#7d8697', HANDOFF: '#7d8697', CLAUDE_IPC: '#b98462',
    NEEDS_USER: '#dd953e', QUESTION: '#dd953e', NEED_DATA: '#dd953e',
    ANSWER: '#54a362', BLOCKED: '#eb6161', ERROR: '#eb6161'
  };

  function renderActorLifelineSvg(id, idx) {
    const cx = actorX.get(id);
    const slotCx = actorSlotX.get(id);
    const isDraggingThis = Boolean(SEQ_DRAG && SEQ_DRAG.moved && SEQ_DRAG.groupKey === groupKey && SEQ_DRAG.actorId === id);
    const m = actorMeta.get(id) || {id, vendor: 'peer', model: ''};
    const vCol = isDraggingThis ? '#3b7bfa' : (m.isUser ? '#6c5a3e' : (m.isInit ? '#5b6579' : '#3f4654'));
    const topAccent = vendorColor(m.vendor);
    const titleTxt = m.displayLabel || (`${m.isInit ? '★ ' : ''}@${id.slice(0, 17)}`);
    const act = activities[id] || {};
    const stepCount = (act.steps || []).length;
    const fTs = firstMsgTs.get(id);
    const subTxt = m.isExternal && m.externalGroup
      ? `in @${m.externalGroup.slice(0, 14)}${fTs ? ' · ' + fmtClock(fTs) : ''}`
      : `${(m.model || m.vendor || '').slice(0, 17)}${fTs ? ' · ' + fmtClock(fTs) : (stepCount ? ' · ' + stepCount + 'st' : '')}`;

    const dropGhost = isDraggingThis
      ? `<rect x="${slotCx - 98}" y="10" width="196" height="50" rx="5" fill="rgba(59, 123, 250, 0.08)" stroke="#3b7bfa" stroke-width="1.2" stroke-dasharray="4 3" />`
      : '';
    const leftBtn = idx > 0 ? `
      <g class="seq-move-btn" onmousedown="event.stopPropagation()" onclick="event.stopPropagation();moveSeqActor('${esc(id)}', -1)">
        <title>Move @${esc(id)} left</title>
        <rect x="${cx - 93}" y="16" width="15" height="17" rx="3" fill="#14161a" stroke="#383f4c" stroke-width="0.9" />
        <text x="${cx - 85.5}" y="28" text-anchor="middle" fill="#b3bac9" font-family="monospace" font-size="11" font-weight="700">&#8249;</text>
      </g>` : '';
    const rightBtn = idx < (orderedActors.length - 1) ? `
      <g class="seq-move-btn" onmousedown="event.stopPropagation()" onclick="event.stopPropagation();moveSeqActor('${esc(id)}', 1)">
        <title>Move @${esc(id)} right</title>
        <rect x="${cx + 78}" y="16" width="15" height="17" rx="3" fill="#14161a" stroke="#383f4c" stroke-width="0.9" />
        <text x="${cx + 85.5}" y="28" text-anchor="middle" fill="#b3bac9" font-family="monospace" font-size="11" font-weight="700">&#8250;</text>
      </g>` : '';

    const actorDimAttr = (timeFilterInSeq && seqSpan.grayoutInactive && !activeSeqActors.has(id)) ? 'opacity="0.38"' : '';
    const actorClickAction = m.isUser
      ? `if(!wasRecentSeqDrag())openUserInputInspector()`
      : `if(!wasRecentSeqDrag())selectPeerItem('${esc(id)}','${esc(m.session_id||'')}','${esc(m.vendor||'')}',${m.pid||0},'','@${esc(id)}')`;
    return `
      <g ${actorDimAttr}>
        ${dropGhost}
        <line x1="${cx}" y1="${HEADER_H}" x2="${cx}" y2="${svgH - 22}" stroke="${isDraggingThis ? '#477ee0' : (m.isUser ? '#5b4d38' : '#3b4250')}" stroke-width="${isDraggingThis ? '1.8' : '1.4'}" stroke-dasharray="5 4" />
        <g class="seq-draggable-actor"
           onmousedown="startSeqActorDrag(event,'${esc(id)}')"
           onclick="${actorClickAction}">
          <title>Drag left/right to move @${esc(id)} position (click to inspect ${m.isUser ? 'user prompts & responses' : 'session'})</title>
          <rect x="${cx - 98}" y="10" width="196" height="50" rx="5" fill="${isDraggingThis ? '#1d222c' : (m.isUser ? '#1b1b1f' : (m.isInit ? '#1b1e24' : '#181a1e'))}" stroke="${vCol}" stroke-width="${isDraggingThis ? '2.0' : ((m.isInit || m.isUser) ? '1.6' : '1.1')}" ${m.isExternal ? 'stroke-dasharray="4 3"' : ''} />
          <rect x="${cx - 98}" y="10" width="196" height="2.6" rx="2" fill="${isDraggingThis ? '#3b7bfa' : topAccent}" fill-opacity="0.82" />
          <text x="${cx}" y="28" text-anchor="middle" fill="${m.isUser ? '#e6bd7f' : '#a09e98'}" font-family="monospace" font-size="11.0" font-weight="700">${esc(titleTxt)}</text>
          <text x="${cx}" y="46" text-anchor="middle" fill="#a8b0bd" font-family="monospace" font-size="9.2">${esc(subTxt)}</text>
          ${leftBtn}
          ${rightBtn}
        </g>
      </g>
    `;
  }

  // Render non-dragged lifelines first and actively dragged lifeline last so it floats cleanly on top
  const lifelinesSvg = orderedActors
    .map((id, idx) => ({id, idx, dragging: Boolean(SEQ_DRAG && SEQ_DRAG.moved && SEQ_DRAG.actorId === id)}))
    .sort((a, b) => Number(a.dragging) - Number(b.dragging))
    .map(item => renderActorLifelineSvg(item.id, item.idx))
    .join('');

  const activationBarsSvg = Array.from(taskSpanRows.entries()).map(([tid, sp]) => {
    if (!sp.worker || !actorX.has(sp.worker)) return '';
    const cx = actorX.get(sp.worker);
    const yTop = HEADER_H + 34 + Math.min(sp.startIdx, sp.endIdx) * ROW_H;
    const yBot = HEADER_H + 34 + Math.max(sp.startIdx, sp.endIdx) * ROW_H + (sp.running ? 24 : 0);
    const h = Math.max(14, yBot - yTop);
    const col = sp.running ? '#54a362' : '#6292d9';
    return `<rect x="${cx - 5}" y="${yTop}" width="10" height="${h}" rx="3" fill="${col}" fill-opacity="0.24" stroke="${col}" stroke-width="1" />`;
  }).join('');

  const arrowsSvg = events.map((ev, idx) => {
    const y = HEADER_H + 34 + idx * ROW_H;
    const isSel = SELECTED_ITEM_KEY === ('seq:' + idx);
    const col = kindColors[ev.kind] || '#6292d9';
    const strokeCol = isSel ? '#98c8ff' : col;
    const x1 = actorX.get(ev.from) || LEFT_PAD;
    const x2 = actorX.get(ev.to) || x1;
    const badgeTxt = `${ev.kind}${ev.task_id && ev.task_id !== '-' ? ' '+ev.task_id : ''}${ev.tokens ? ' ('+ev.tokens+'t)' : ''}`;
    const msgSnippet = String(ev.summary || '').slice(0, 44);
    const pillW = Math.min(320, Math.max(162, (badgeTxt.length + msgSnippet.length) * 6.0 + 20));

    // Anchor label pill close to target arrowhead (x2) instead of middle
    let pillX;
    if (x1 === x2) {
      pillX = x1 + 12;
    } else if (x2 > x1) {
      pillX = Math.max(x1 + 8, x2 - 12 - pillW);
    } else {
      pillX = Math.min(x1 - 8 - pillW, x2 + 12);
    }
    pillX = Math.max(LEFT_PAD - 44, Math.min(svgW - pillW - 10, pillX));
    const pillCx = pillX + pillW / 2;

    const clickAttr = `class="seq-edge-group" onclick="selectSequenceEvent(${idx}, '${esc(ev.ptr||'')}', '${esc(ev.ws||'')}', '${esc(ev.from)}', '${esc(ev.to)}', '${esc(ev.kind)}', '${esc(ev.task_id||'')}', '${esc(msgSnippet)}', ${ev.msg_id||0}, '${esc(ev.check_badge||'')}')"` ;

    const hitLineSvg = x1 === x2
      ? `<path d="M ${x1} ${y - 5} L ${x1 + 48} ${y - 5} L ${x1 + 48} ${y + 9} L ${x1 + 6} ${y + 9}" fill="none" stroke="transparent" stroke-width="16" style="pointer-events:stroke" />`
      : `<line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" stroke="transparent" stroke-width="16" style="pointer-events:stroke" />`;

    const lineSvg = x1 === x2
      ? `<path class="edge-vis-line" d="M ${x1} ${y - 5} L ${x1 + 48} ${y - 5} L ${x1 + 48} ${y + 9} L ${x1 + 6} ${y + 9}" fill="none" stroke="${strokeCol}" stroke-width="${isSel ? '2.5' : '1.7'}" marker-end="url(#seq-arrow-${esc(ev.kind)})" />`
      : `<line class="edge-vis-line" x1="${x1}" y1="${y}" x2="${x2 > x1 ? x2 - 6 : x2 + 6}" y2="${y}" stroke="${strokeCol}" stroke-width="${isSel ? '2.6' : '1.9'}" ${ev.is_return ? 'stroke-dasharray="5 3"' : ''} marker-end="url(#seq-arrow-${esc(ev.kind)})" />`;

    return `
      <g ${clickAttr}>
        <text x="12" y="${y + 4}" fill="#9399a1" font-family="monospace" font-size="10">${esc(fmtClock(ev.ts))}</text>
        ${hitLineSvg}
        <circle cx="${x1}" cy="${y}" r="3.5" fill="${strokeCol}" />
        ${lineSvg}
        <rect class="edge-lbl-rect" x="${pillX}" y="${y - 23}" width="${pillW}" height="17" rx="3.5"
              fill="${isSel ? '#1a202c' : 'rgba(17,19,22,0.95)'}" stroke="${strokeCol}" stroke-width="${isSel ? '1.5' : '1'}" stroke-opacity="${isSel ? '1' : '0.78'}" />
        <text x="${pillCx}" y="${y - 11}" text-anchor="middle" fill="#b2b2b2" font-family="monospace" font-size="9.8">
          <tspan fill="${strokeCol}" font-weight="700">${esc(badgeTxt)}</tspan>: ${esc(msgSnippet)}
        </text>
      </g>
    `;
  }).join('');

  const emptyOverlay = !events.length
    ? `<text x="${svgW/2}" y="${HEADER_H + 55}" text-anchor="middle" fill="#9399a1" font-family="monospace" font-size="11.5">No inter-agent messages in group @${esc(selectedTree.initiator)} yet (toggle "Include Subagents" or delegate a task).</text>`
    : '';

  const markerDefs = Object.entries(kindColors).map(([k, col]) => `
    <marker id="seq-arrow-${k}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="${col}" />
    </marker>
  `).join('');

  const seqScaledW = Math.round(svgW * SEQ_ZOOM);
  const seqScaledH = Math.round(svgH * SEQ_ZOOM);
  const szLbl = document.getElementById('seqZoomLbl');
  if (szLbl) szLbl.textContent = Math.round(SEQ_ZOOM * 100) + '%';
  const seqContEl = document.getElementById('seqDiagramSvgContainer');
  if (seqContEl && seqContEl.style) {
    seqContEl.style.transform = (SEQ_PAN.x || SEQ_PAN.y) ? `translate(${SEQ_PAN.x}px, ${SEQ_PAN.y}px)` : '';
  }
  seqContEl.innerHTML = `
    <svg width="${seqScaledW}" height="${seqScaledH}" viewBox="0 0 ${svgW} ${svgH}" xmlns="http://www.w3.org/2000/svg" style="user-select:none">
      <defs>${markerDefs}</defs>
      ${lifelinesSvg}
      ${activationBarsSvg}
      ${arrowsSvg}
      ${emptyOverlay}
    </svg>
  `;
}

/* ---------------- TASKS & WIRE FEED ---------------- */

function setTaskFilter(f) {
  TASK_FILTER = f;
  document.querySelectorAll('#taskFilters .chip-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.filter === f);
  });
  if (STATE) renderTasks(STATE.tasks || [], STATE.workers || []);
}

function renderTasks(tasks, workers) {
  const ws = document.getElementById('wsFilter').value;
  const aliases = (STATE && STATE.initiator_aliases) || {};
  const filtered = tasks.filter(t => {
    if (ws && t.workspace && t.workspace !== ws) return false;
    const c = canonicalPeer(t.creator_peer, aliases);
    const a = canonicalPeer(t.assignee_peer, aliases);
    if (FOCUS_PEER && c !== FOCUS_PEER && a !== FOCUS_PEER) return false;
    if (TASK_FILTER === 'all') return true;
    if (TASK_FILTER === 'needs_user') return t.status === 'needs_user';
    return t.kind === TASK_FILTER;
  });
  document.getElementById('taskCount').textContent = `(${filtered.length}/${tasks.length})`;
  const el = document.getElementById('tasksList');
  if (!filtered.length) {
    el.innerHTML = '<div class="empty-hint">No matching tasks. Click "Delegate" on any agent or "+ Delegate" in toolbar.</div>';
    return;
  }

  el.innerHTML = filtered.map(t => {
    const w = workers.find(x => x.task_id === t.task_id);
    const wid = w ? w.worker_id : '';
    const sid = w ? (w.session_ref || '') : '';
    const vnd = w ? w.vendor : '';
    const creator = canonicalPeer(t.creator_peer, aliases);
    let inPtrs = [];
    try { inPtrs = JSON.parse(t.input_ptrs_json || '[]'); } catch(e) {}
    const statusBadge = t.status === 'done' ? 'badge-green'
      : (t.status === 'needs_user' || t.status === 'review' ? 'badge-amber'
      : (t.status === 'failed' || t.status === 'blocked' ? 'badge-red' : 'badge-blue'));
    const verdictLooksBlocked = /^(blocked|error|headless permission denied)/i.test(String(t.verdict || '').trim());
    const verdictStripe = (t.status === 'failed' || t.status === 'blocked' || verdictLooksBlocked)
      ? 'var(--red)'
      : (t.status === 'review' || t.status === 'needs_user' ? 'var(--amber)' : (t.status === 'done' ? 'var(--green)' : '#3a3f48'));

    const selTaskCls = SELECTED_ITEM_KEY === ('task:' + t.task_id) ? 'selected-peer' : '';
    return `
      <div class="card ${selTaskCls}" style="cursor:pointer" onclick="selectTaskItem('${esc(t.task_id)}','${esc(t.result_ptr)}','${esc(t.contract_ptr)}','${esc(t.workspace)}','${esc(sid)}','${esc(vnd)}','${esc(wid)}')">
        <div class="card-head">
          <div style="display:flex;align-items:center;gap:6px;min-width:0">
            <span style="font-family:var(--mono);font-weight:700;color:var(--fg-bright)">${esc(t.task_id)}</span>
            <span class="badge badge-other">${esc(t.kind)}</span>
            <span class="badge ${statusBadge}">${esc(t.status)}</span>
            <span class="card-title">${esc(t.title)}</span>
          </div>
          <div style="display:flex;gap:4px;flex-shrink:0">
            ${w && w.status === 'running'
              ? `<button class="btn btn-xs btn-danger" onclick="event.stopPropagation();stopWorker('${esc(w.worker_id)}')">Stop</button>`
              : `${(t.status === 'failed' || t.status === 'blocked')
                  ? `<button class="btn btn-xs btn-primary" title="Retry with full command &amp; browser permissions (--dangerously-skip-permissions)" onclick="event.stopPropagation();retryTask('${esc(t.task_id)}','full')">&#8635; Retry +Cmds</button>`
                  : ''}
                 <button class="btn btn-xs" onclick="event.stopPropagation();retryTask('${esc(t.task_id)}','')">&#8635; Retry</button>`}
            ${wid || sid ? `<button class="btn btn-xs" onclick="event.stopPropagation();openSessionModal('${esc(sid)}','${esc(vnd)}',${w?w.pid||0:0},'${esc(wid)}','${esc(t.task_id)}')">Session</button>` : ''}
          </div>
        </div>
        ${t.verdict ? `<div style="margin:5px 0;padding:5px 7px;background:#131518;border:1px solid #22252b;border-left:2px solid ${verdictStripe};font-family:var(--mono);font-size:11.5px;color:var(--fg-main)">VERDICT: ${esc(t.verdict)}</div>` : ''}
        <div class="card-meta" style="margin-top:4px">
          <span><b style="color:var(--gold)">&#9733; @${esc(creator)}</b> &rarr; @${esc(t.assignee_peer || 'queue')}</span>
          ${t.check_status && t.check_status !== 'na'
            ? `<span class="badge ${t.check_status.startsWith('pass') || t.check_status==='ok'
                ? 'badge-neutral-ok'
                : (t.check_status==='needs-data' || t.check_status==='ok+err' ? 'badge-amber' : 'badge-red')}">chk:${esc(t.check_status)}</span>`
            : ''}
          ${t.diff_stat ? `<span>&middot; ${esc(t.diff_stat)}</span>` : ''}
          ${t.roundtrip_s > 0 ? `<span>&middot; RT ${t.roundtrip_s}s</span>` : `<span>&middot; ${fmtAgo(t.updated_at)}</span>`}
          ${t.contract_ptr ? renderPtrChips(t.contract_ptr, t.workspace) : ''}
          ${inPtrs.length ? renderPtrChips(inPtrs.join(','), t.workspace) : ''}
          ${t.result_ptr ? renderPtrChips(t.result_ptr, t.workspace) : ''}
        </div>
      </div>
    `;
  }).join('');
}

function onTaskDoubleClick(taskId, resultPtr, ws, sid, vnd, wid) {
  if (wid || sid) {
    openSessionModal(sid, vnd, 0, wid, taskId);
  } else if (resultPtr) {
    previewPointer(resultPtr, ws);
  }
}

async function stopWorker(workerId) {
  await fetch('/api/workers/stop', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({worker_id: workerId})
  });
  refreshState();
}

async function retryTask(taskId, permModeOverride) {
  const payload = {task_id: taskId};
  if (permModeOverride) payload.perm_mode = permModeOverride;
  const r = await fetch('/api/tasks/retry', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  const res = await r.json();
  if (!res.ok) alert(res.error || 'Retry failed');
  refreshState();
}

function renderMessages(messages) {
  const aliases = (STATE && STATE.initiator_aliases) || {};
  const filtered = FOCUS_PEER
    ? messages.filter(m => canonicalPeer(m.from_peer, aliases) === FOCUS_PEER || canonicalPeer(m.to_peer, aliases) === FOCUS_PEER)
    : messages;
  const el = document.getElementById('messagesList');
  document.getElementById('msgStatsHint').textContent = `${filtered.length} events`;
  if (!filtered.length) {
    el.innerHTML = '<div class="empty-hint">Zero chat noise. Messages appear only on the 3 sync points.</div>';
    return;
  }
  el.innerHTML = filtered.map(m => {
    const tokBadge = m.est_tokens <= 40 ? 'badge-neutral-ok' : 'badge-amber';
    const savedHtml = m.saved_tokens > 0 ? `<span class="badge badge-count">-${m.saved_tokens}t</span>` : '';
    const fDisp = canonicalPeer(m.from_peer, aliases);
    const tDisp = canonicalPeer(m.to_peer, aliases);
    const selMsgCls = SELECTED_ITEM_KEY === ('msg:' + m.msg_id) ? 'selected-item' : '';
    return `
      <div class="msg-item kind-${esc(m.kind)} ${selMsgCls}" style="cursor:pointer" onclick="selectMessageItem(${m.msg_id}, '${esc(fDisp)}', '${esc(tDisp)}', '${esc(m.kind)}', '${esc(m.task_id)}', '${esc(m.ptr)}', '${esc(m.wire_text)}')">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:5px">
          <div style="font-family:var(--mono);font-size:11px">
            <b style="color:var(--fg-bright)">@${esc(fDisp)}</b>
            <span style="color:var(--fg-muted)">&rarr;</span>
            <span style="color:var(--fg-main)">@${esc(tDisp)}</span>
          </div>
          <div style="display:flex;align-items:center;gap:4px">
            ${(m.kind === 'CLAUDE_IPC' || m.source === 'claude_ipc') ? '<span class="badge badge-claude-ipc">CLAUDE IPC</span>' : ''}
            ${savedHtml}
            <span class="badge ${tokBadge}">${m.est_tokens} tok</span>
            ${m.delivery_ms > 0 ? `<span style="font-family:var(--mono);font-size:10px;color:var(--fg-muted)">${m.delivery_ms}ms</span>` : ''}
          </div>
        </div>
        <div class="msg-wire">${esc(m.wire_text)}</div>
        ${m.ptr && m.ptr !== '-' ? `<div style="margin-top:4px">${renderPtrChips(m.ptr, '')}</div>` : ''}
      </div>
    `;
  }).join('');
}

function onMsgDoubleClick(fromPeer, ptr) {
  if (ptr && ptr !== '-') {
    previewPointer(ptr, '');
    return;
  }
  if (!STATE) return;
  const p = (STATE.peers || []).find(x => x.peer_id === fromPeer);
  if (p) openSessionModal(p.session_id, p.vendor, p.pid || 0, '', '@' + fromPeer);
}

async function sendQuickMsg(ev) {
  ev.preventDefault();
  const to = document.getElementById('cmpTo').value.trim();
  const kind = document.getElementById('cmpKind').value;
  const ptr = document.getElementById('cmpPtr').value.trim() || '-';
  const summary = document.getElementById('cmpMsg').value.trim();
  if (!summary) return;
  const r = await fetch('/api/messages/send', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Desk-Human-Token': BOOT.ui_secret},
    body: JSON.stringify({from_peer: 'desk-ui', to_peer: to, kind, ptr, summary})
  });
  const res = await r.json();
  if (!res.ok) {
    alert(res.error || 'Failed to send');
    return;
  }
  document.getElementById('cmpMsg').value = '';
  document.getElementById('cmpPtr').value = '';
  refreshState();
}

/* ---------------- MODEL & EFFORT CATALOG + DELEGATE / DEFAULTS MODALS ---------------- */

function getCatalogForVendor(v) {
  const cat = (STATE && STATE.model_catalog) || {};
  const vendors = cat.vendors || {};
  return vendors[v] || {models: [], proposed_by_kind: {}};
}

function getProposedDefault(vendor, kind) {
  const cat = (STATE && STATE.model_catalog) || {};
  const defs = (cat.defaults || {})[vendor] || {};
  const vInfo = getCatalogForVendor(vendor);
  const byKind = (vInfo.proposed_by_kind || {})[kind] || {};
  return {
    model: defs.model || byKind.model || ((vInfo.models || [])[0] || {}).id || '',
    effort: defs.effort || byKind.effort || ((vInfo.models || [])[0] || {}).default_effort || 'high',
    perm_mode: defs.perm_mode || 'readonly',
    allow_cmds: defs.allow_cmds || ''
  };
}

function populateModelSelect(selectEl, effortEl, vendor, proposedModel, proposedEffort) {
  const vInfo = getCatalogForVendor(vendor);
  const models = vInfo.models || [];
  selectEl.innerHTML = models.map(m => {
    const isDef = m.id === proposedModel;
    const star = isDef ? '★ Default · ' : '';
    return `<option value="${esc(m.id)}" ${isDef ? 'selected' : ''}>${esc(star + m.label + (m.id ? ' ['+m.id+']' : ''))}</option>`;
  }).join('');
  populateEffortSelect(selectEl, effortEl, vendor, proposedEffort);
}

function populateEffortSelect(selectEl, effortEl, vendor, preferredEffort) {
  const vInfo = getCatalogForVendor(vendor);
  const chosenId = selectEl.value;
  const mObj = (vInfo.models || []).find(m => m.id === chosenId) || (vInfo.models || [])[0] || {efforts: ['low', 'medium', 'high'], default_effort: 'high'};
  const efforts = (mObj.efforts && mObj.efforts.length) ? mObj.efforts : [''];
  const targetEff = efforts.includes(preferredEffort) ? preferredEffort : (mObj.default_effort || efforts[0]);

  effortEl.innerHTML = efforts.map(e => {
    const isDef = e === targetEff;
    const lbl = e ? (isDef ? `★ ${e} (Proposed)` : e) : 'model-built-in';
    return `<option value="${esc(e)}" ${isDef ? 'selected' : ''}>${esc(lbl)}</option>`;
  }).join('');
}

function populateReuseWorkerSelect(vendor, workspace, preferredRef) {
  const sel = document.getElementById('dlReuseSelect');
  const inp = document.getElementById('dlResume');
  if (!sel) return;
  const allReusable = ((STATE && STATE.reusable_workers) || []).filter(w => !vendor || vendor === 'peer' || w.vendor === vendor);
  const sorted = allReusable.slice().sort((a, b) => {
    const aSame = workspace && a.workspace === workspace ? 1 : 0;
    const bSame = workspace && b.workspace === workspace ? 1 : 0;
    return (bSame - aSame) || ((b.updated_at || 0) - (a.updated_at || 0));
  });
  const opts = ['<option value="">+ Spawn fresh worker (clean context)</option>'];
  let matched = '';
  sorted.forEach(w => {
    const isMatch = preferredRef && (w.peer_id === preferredRef || w.session_ref === preferredRef || w.last_task_id === preferredRef);
    if (isMatch) matched = w.peer_id;
    const wsTag = w.workspace ? shortPath(w.workspace) : '';
    const titleShort = (w.last_title || '').slice(0, 42);
    const lbl = `♻ @${w.peer_id} (${w.last_task_id}${wsTag ? ' · '+wsTag : ''}): ${titleShort}`;
    opts.push(`<option value="${esc(w.peer_id)}" data-sref="${esc(w.session_ref)}" ${isMatch ? 'selected' : ''}>${esc(lbl)}</option>`);
  });
  const isCustom = Boolean(preferredRef && !matched);
  opts.push(`<option value="__custom__" ${isCustom ? 'selected' : ''}>Custom session / conversation ID...</option>`);
  sel.innerHTML = opts.join('');
  if (inp) {
    inp.style.display = isCustom ? 'block' : 'none';
    if (isCustom) inp.value = preferredRef;
    else if (!matched) inp.value = '';
  }
}

function onDelegateReuseChange() {
  const sel = document.getElementById('dlReuseSelect');
  const inp = document.getElementById('dlResume');
  if (!sel || !inp) return;
  if (sel.value === '__custom__') {
    inp.style.display = 'block';
    inp.focus();
  } else {
    inp.style.display = 'none';
    const opt = sel.options[sel.selectedIndex];
    inp.value = opt ? (opt.getAttribute('data-sref') || '') : '';
  }
}

function onDelegateVendorOrKindChange(preferredReuseRef) {
  const v = document.getElementById('dlVendor').value;
  const k = document.getElementById('dlKind').value;
  const isPeer = (v === 'peer');
  document.getElementById('dlPeerTargetRow').style.display = isPeer ? 'flex' : 'none';
  document.getElementById('dlModelEffortRow').style.display = isPeer ? 'none' : 'flex';
  document.getElementById('dlPermRow').style.display = isPeer ? 'none' : 'flex';
  if (!isPeer) {
    const prop = getProposedDefault(v, k);
    populateModelSelect(
      document.getElementById('dlModelSelect'),
      document.getElementById('dlEffortSelect'),
      v,
      prop.model,
      prop.effort
    );
    document.getElementById('dlPermMode').value = prop.perm_mode || 'readonly';
    document.getElementById('dlAllowCmds').value = prop.allow_cmds || '';
    const curWs = document.getElementById('dlWorkspace').value || document.getElementById('wsFilter').value || '';
    populateReuseWorkerSelect(v, curWs, typeof preferredReuseRef === 'string' ? preferredReuseRef : '');
  }
}

function onDelegateModelChange() {
  const v = document.getElementById('dlVendor').value;
  const k = document.getElementById('dlKind').value;
  const prop = getProposedDefault(v, k);
  populateEffortSelect(
    document.getElementById('dlModelSelect'),
    document.getElementById('dlEffortSelect'),
    v,
    prop.effort
  );
}

function populateCallerSelect(preferredPeerId) {
  const sel = document.getElementById('dlCaller');
  const ws = document.getElementById('wsFilter').value;
  const options = [];
  const seen = new Set();

  if (STATE) {
    // 1. Registered interactive / lead peers first
    (STATE.peers || []).filter(p => p.transport !== 'headless').forEach(p => {
      seen.add(p.peer_id);
      options.push({
        id: p.peer_id,
        vendor: p.vendor || '',
        cwd: p.cwd || '',
        label: `@${p.peer_id} [${(p.vendor||'peer').toUpperCase()}]${p.cwd ? ' · '+shortPath(p.cwd) : ''}`
      });
    });
    // 2. Discovered live local sessions not yet adopted
    const seenSids = new Set((STATE.peers || []).map(p => p.session_id).filter(Boolean));
    (STATE.discovered_sessions || []).forEach(s => {
      if (seenSids.has(s.session_id)) return;
      const cleanName = String(s.name || s.session_id.slice(0,8)).replace(/[^a-zA-Z0-9_.-]+/g, '-').replace(/^-|-$/g, '');
      if (seen.has(cleanName)) return;
      seen.add(cleanName);
      options.push({
        id: cleanName,
        vendor: s.vendor || '',
        cwd: s.cwd || '',
        session_id: s.session_id || '',
        pid: s.pid || 0,
        unadopted: true,
        label: `@${cleanName} [${(s.vendor||'local').toUpperCase()} · local]${s.cwd ? ' · '+shortPath(s.cwd) : ''}`
      });
    });
  }

  if (preferredPeerId && !seen.has(preferredPeerId)) {
    options.unshift({id: preferredPeerId, vendor: '', cwd: ws, label: `@${preferredPeerId}`});
  }
  if (!options.length) {
    options.push({id: 'user', vendor: '', cwd: ws, label: '@user (manual)'});
  }

  let pick = preferredPeerId;
  if (!pick) {
    const focusOpt = FOCUS_PEER ? options.find(o => o.id === FOCUS_PEER) : null;
    const wsOpt = ws ? options.find(o => o.cwd === ws) : null;
    pick = (focusOpt || wsOpt || options[0]).id;
  }

  sel.innerHTML = options.map(o =>
    `<option value="${esc(o.id)}" data-vendor="${esc(o.vendor)}" data-cwd="${esc(o.cwd)}" data-sid="${esc(o.session_id||'')}" data-pid="${o.pid||0}" data-unadopted="${o.unadopted?'1':'0'}" ${o.id === pick ? 'selected' : ''}>${esc(o.label)}</option>`
  ).join('');
}

function onDelegateCallerChange() {
  const sel = document.getElementById('dlCaller');
  const opt = sel.options[sel.selectedIndex];
  if (!opt) return;
  const cwd = opt.getAttribute('data-cwd') || '';
  const v = (opt.getAttribute('data-vendor') || '').toLowerCase();
  if (cwd && !document.getElementById('dlWorkspace').value) {
    document.getElementById('dlWorkspace').value = cwd;
  }
  if (v) {
    document.getElementById('dlVendor').value = v.includes('claude') ? 'agy' : 'claude';
    onDelegateVendorOrKindChange();
  }
}

function openDelegateModal() {
  const ws = document.getElementById('wsFilter').value;
  document.getElementById('dlModalHeading').textContent = 'Delegate Cross-Model Task / Critique / Review';
  populateCallerSelect('');
  const sel = document.getElementById('dlCaller');
  const opt = sel.options[sel.selectedIndex];
  const srcVendor = opt ? (opt.getAttribute('data-vendor') || '').toLowerCase() : '';
  const srcCwd = opt ? (opt.getAttribute('data-cwd') || '') : '';
  document.getElementById('dlVendor').value = srcVendor.includes('claude') ? 'agy' : (srcVendor.includes('agy') || srcVendor.includes('antigravity') ? 'claude' : 'agy');
  document.getElementById('dlResume').value = '';
  document.getElementById('dlWorkspace').value = ws || srcCwd || '';
  onDelegateVendorOrKindChange();
  document.getElementById('delegateModal').classList.add('open');
}

function openDelegateForPeer(peerId, peerVendor, sessionId, cwd, isDelegatedWorker, parentPeer) {
  const cleanId = String(peerId || '').replace(/[^a-zA-Z0-9_.-]+/g, '-').replace(/^-|-$/g, '');
  const lv = String(peerVendor || '').toLowerCase();
  let preferredReuse = '';
  if (isDelegatedWorker) {
    document.getElementById('dlModalHeading').textContent = `Follow-Up Delegation to Warm Worker @${cleanId}`;
    populateCallerSelect(parentPeer || '');
    document.getElementById('dlVendor').value = lv.includes('claude') ? 'claude' : 'agy';
    document.getElementById('dlResume').value = sessionId || '';
    preferredReuse = cleanId || sessionId || '';
  } else {
    const oppositeVendor = lv.includes('claude') ? 'agy' : 'claude';
    document.getElementById('dlModalHeading').textContent = `Delegate Cross-Model Task from ★ @${cleanId}`;
    populateCallerSelect(cleanId);
    document.getElementById('dlVendor').value = oppositeVendor;
    document.getElementById('dlTargetPeer').value = cleanId;
    document.getElementById('dlResume').value = '';
  }
  if (cwd) document.getElementById('dlWorkspace').value = cwd;
  onDelegateVendorOrKindChange(preferredReuse);
  document.getElementById('delegateModal').classList.add('open');
}

async function submitDelegate(ev) {
  ev.preventDefault();
  const vendor = document.getElementById('dlVendor').value;
  const model = vendor === 'peer' ? '' : document.getElementById('dlModelSelect').value;
  const effort = vendor === 'peer' ? '' : document.getElementById('dlEffortSelect').value;
  const perm_mode = vendor === 'peer' ? '' : document.getElementById('dlPermMode').value;
  const allow_cmds = vendor === 'peer' ? '' : document.getElementById('dlAllowCmds').value.trim();

  if (vendor !== 'peer' && document.getElementById('dlSaveAsDefault').checked) {
    await fetch('/api/defaults', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({[vendor]: {model, effort, perm_mode, allow_cmds}})
    });
  }

  const callerSel = document.getElementById('dlCaller');
  const callerOpt = callerSel.options[callerSel.selectedIndex];
  const callerId = callerSel.value || 'user';
  // If user selected an unadopted local session as source, auto-adopt it so its session_id/model link cleanly!
  if (callerOpt && callerOpt.getAttribute('data-unadopted') === '1') {
    await fetch('/api/peers/register', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        peer_id: callerId,
        vendor: callerOpt.getAttribute('data-vendor') || 'claude',
        role: 'lead',
        transport: 'cli',
        session_id: callerOpt.getAttribute('data-sid') || '',
        pid: Number(callerOpt.getAttribute('data-pid') || 0),
        cwd: callerOpt.getAttribute('data-cwd') || ''
      })
    });
  }

  const reuseSelEl = document.getElementById('dlReuseSelect');
  const chosenReuse = (reuseSelEl && reuseSelEl.value && reuseSelEl.value !== '__custom__') ? reuseSelEl.value : '';
  const manualResume = document.getElementById('dlResume').value.trim();
  const ptrs = document.getElementById('dlPtrs').value.split(',').map(s => s.trim()).filter(Boolean);
  const payload = {
    caller_peer: callerId,
    via_ui: true,
    to_vendor: vendor,
    target_peer: document.getElementById('dlTargetPeer').value.trim(),
    kind: document.getElementById('dlKind').value,
    title: document.getElementById('dlTitle').value.trim(),
    input_ptrs: ptrs,
    contract_ptr: document.getElementById('dlContract').value.trim(),
    workspace: document.getElementById('dlWorkspace').value.trim(),
    notes: document.getElementById('dlNotes').value.trim(),
    model,
    effort,
    perm_mode,
    allow_cmds,
    reuse_ref: chosenReuse,
    resume_session: chosenReuse ? '' : manualResume
  };
  const r = await fetch('/api/delegate', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  const res = await r.json();
  if (!res.ok) {
    alert(res.error || 'Delegation failed');
    return;
  }
  closeModal('delegateModal');
  document.getElementById('dlTitle').value = '';
  document.getElementById('dlSaveAsDefault').checked = false;
  refreshState();
}

function openDefaultsModal() {
  const agyDef = getProposedDefault('agy', 'critique');
  const clDef = getProposedDefault('claude', 'critique');
  populateModelSelect(document.getElementById('defAgyModel'), document.getElementById('defAgyEffort'), 'agy', agyDef.model, agyDef.effort);
  populateModelSelect(document.getElementById('defClaudeModel'), document.getElementById('defClaudeEffort'), 'claude', clDef.model, clDef.effort);
  document.getElementById('defAgyPermMode').value = agyDef.perm_mode || 'readonly';
  document.getElementById('defAgyAllowCmds').value = agyDef.allow_cmds || '';
  document.getElementById('defClaudePermMode').value = clDef.perm_mode || 'readonly';
  document.getElementById('defClaudeAllowCmds').value = clDef.allow_cmds || '';
  document.getElementById('defaultsModal').classList.add('open');
}

function syncDefEfforts(v) {
  if (v === 'agy') {
    populateEffortSelect(document.getElementById('defAgyModel'), document.getElementById('defAgyEffort'), 'agy', 'high');
  } else {
    populateEffortSelect(document.getElementById('defClaudeModel'), document.getElementById('defClaudeEffort'), 'claude', 'high');
  }
}

async function saveDefaultsForm(ev) {
  ev.preventDefault();
  const payload = {
    agy: {
      model: document.getElementById('defAgyModel').value,
      effort: document.getElementById('defAgyEffort').value,
      perm_mode: document.getElementById('defAgyPermMode').value,
      allow_cmds: document.getElementById('defAgyAllowCmds').value.trim()
    },
    claude: {
      model: document.getElementById('defClaudeModel').value,
      effort: document.getElementById('defClaudeEffort').value,
      perm_mode: document.getElementById('defClaudePermMode').value,
      allow_cmds: document.getElementById('defClaudeAllowCmds').value.trim()
    }
  };
  await fetch('/api/defaults', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  });
  closeModal('defaultsModal');
  refreshState();
}

/* ---------------- DOCKED BOTTOM INSPECTOR PANEL ---------------- */

let SELECTED_ITEM_KEY = '';
let CURRENT_PTR_DATA = null;
let CURRENT_ERROR_CTX = null;
let CURRENT_SESSION_TARGET = null;
let LAST_SESSION_DETAIL_SIG = '';
let PROMPT_SENDING = false;
let PROMPT_FEEDBACK_MSG = '';

function stripPtrLineNumbers(rawText) {
  if (!rawText) return '';
  return String(rawText)
    .split('\n')
    .map(ln => ln.replace(/^\s*\d+\s*\|\s?/, ''))
    .join('\n');
}

function parseArtifactErrorReport(rawText) {
  const res = {
    exitCode: null,
    verdict: '',
    workerErrors: [],
    toolErrors: [],
    needData: '',
    warmCmd: ''
  };
  if (!rawText || rawText === 'Reading pointer slice...' || rawText === 'Loading file/artifact slice...') {
    return res;
  }
  const clean = stripPtrLineNumbers(rawText);
  let inToolDiagSection = false;
  clean.split('\n').forEach(line => {
    const t = line.trim();
    if (!t) return;
    if (/^###\s+Tool\s*\/\s*Permission Error Diagnostics/i.test(t)) {
      inToolDiagSection = true;
      return;
    }
    if (/^#{1,3}\s+/.test(t) || t === '---') {
      inToolDiagSection = false;
    }
    const mExit = t.match(/^-\s*\*\*Exit Code\*\*\s*:\s*`?(-?\d+)`?/i);
    if (mExit) {
      res.exitCode = parseInt(mExit[1], 10);
      return;
    }
    const mVerdHdr = t.match(/^-\s*\*\*Verdict\*\*\s*:\s*(.+)$/i);
    if (mVerdHdr && !res.verdict) {
      res.verdict = mVerdHdr[1].trim();
      return;
    }
    const mVerdBody = t.match(/^VERDICT\s*:\s*(.+)$/i);
    if (mVerdBody && !res.verdict) {
      res.verdict = mVerdBody[1].trim();
      return;
    }
    const mWerr = t.match(/^-\s*\*\*Worker Error Report\*\*\s*:\s*(.+)$/i)
      || t.match(/^ERRORS?_(?:REPORT|ENCOUNTERED)\s*:\s*(.+)$/i);
    if (mWerr) {
      const val = mWerr[1].trim().replace(/^`+|`+$/g, '');
      if (val && !res.workerErrors.includes(val)) res.workerErrors.push(val);
      return;
    }
    const mTerr = t.match(/^-\s*\*\*Tool Error\*\*\s*:\s*(.+)$/i);
    if (mTerr) {
      const val = mTerr[1].trim().replace(/^`+|`+$/g, '');
      if (val && !res.toolErrors.includes(val)) res.toolErrors.push(val);
      return;
    }
    if (inToolDiagSection && /^-\s+/.test(t)) {
      const val = t.replace(/^-\s+/, '').trim().replace(/^`+|`+$/g, '');
      if (val && !res.toolErrors.includes(val)) res.toolErrors.push(val);
      return;
    }
    const mNeed = t.match(/^-\s*\*\*Data \/ Action Needed[^*]*\*\*\s*:\s*(.+)$/i)
      || t.match(/^NEED(?:S)?_DATA\s*:\s*(.+)$/i);
    if (mNeed && !res.needData) {
      res.needData = mNeed[1].trim();
      return;
    }
    const mWarm = t.match(/^-\s*\*\*Warm Follow-Up Command\*\*\s*:\s*(.+)$/i);
    if (mWarm && !res.warmCmd) {
      res.warmCmd = mWarm[1].trim().replace(/^`+|`+$/g, '');
    }
  });
  return res;
}

function extractWireMsgField(wireText, fieldName) {
  if (!wireText) return '';
  const parts = String(wireText).split(' | ');
  const prefix = fieldName.toUpperCase() + ':';
  for (let i = 0; i < parts.length; i++) {
    const p = parts[i].trim();
    if (p.toUpperCase().startsWith(prefix)) {
      if (fieldName.toUpperCase() === 'MSG') {
        return parts.slice(i).join(' | ').slice(prefix.length).trim();
      }
      return p.slice(prefix.length).trim();
    }
  }
  return '';
}

function ensureArtifactCachedForError(ptrStr, ws) {
  const cleanPtr = String(ptrStr || '').split(',')[0].trim();
  if (!cleanPtr || cleanPtr === '-') return null;
  const effWs = ws || (document.getElementById('wsFilter') ? document.getElementById('wsFilter').value : '') || '';
  const cacheKey = `${effWs}::${cleanPtr}`;
  const existing = INLINE_EDGE_PTR_CACHE[cacheKey];
  if (existing) return existing;
  INLINE_EDGE_PTR_CACHE[cacheKey] = {header: cleanPtr, text: 'Loading file/artifact slice...', loading: true};
  const qs = new URLSearchParams({ptr: cleanPtr, workspace: effWs});
  fetch('/api/pointer?' + qs.toString())
    .then(r => r.json())
    .then(d => {
      INLINE_EDGE_PTR_CACHE[cacheKey] = {
        header: d.ok ? `${d.path} (Lines ${d.start_line}-${d.end_line} of ${d.total_lines})` : cleanPtr,
        text: d.ok ? d.content : `Error reading pointer: ${d.error} (${d.path || cleanPtr})`,
        loading: false
      };
      const dock = document.getElementById('bottomDock');
      if (dock && dock.classList.contains('open')) {
        renderSessionModalTab();
      }
    })
    .catch(() => {
      INLINE_EDGE_PTR_CACHE[cacheKey] = {header: cleanPtr, text: '', loading: false};
    });
  return INLINE_EDGE_PTR_CACHE[cacheKey];
}

function buildErrorExplanation(rawCtx, artifactText) {
  if (!rawCtx) return null;
  const aliases = (STATE && STATE.initiator_aliases) || {};
  const tasks = (STATE && STATE.tasks) || [];
  const workers = (STATE && STATE.workers) || [];
  const messages = (STATE && STATE.messages) || [];

  const msgObj = rawCtx.msg_id ? (messages.find(m => m.msg_id === rawCtx.msg_id) || null) : null;
  const tidRaw = rawCtx.task_id || (msgObj && msgObj.task_id) || '';
  const tid = (tidRaw && tidRaw !== '-') ? tidRaw : '';
  const taskObj = tid ? (tasks.find(t => t.task_id === tid) || null) : null;
  const workerObj = rawCtx.worker
    || (rawCtx.worker_id ? workers.find(w => w.worker_id === rawCtx.worker_id) : null)
    || (tid ? workers.find(w => w.task_id === tid) : null)
    || null;

  const kind = String(rawCtx.kind || (msgObj && msgObj.kind) || '').toUpperCase();
  const wireText = rawCtx.wire_text || (msgObj && msgObj.wire_text) || '';
  const checkBadge = String(
    rawCtx.check_badge
    || (msgObj && msgObj.check_badge)
    || extractWireMsgField(wireText, 'CHECK')
    || ''
  ).trim();
  const taskStatus = String(rawCtx.task_status || (taskObj && taskObj.status) || '').trim();
  const taskCheck = String(rawCtx.check_status || (taskObj && taskObj.check_status) || '').trim();
  const workerStatus = String((workerObj && workerObj.status) || '').trim();
  const parsedArt = parseArtifactErrorReport(artifactText || '');
  const exitCode = (workerObj && workerObj.exit_code != null)
    ? workerObj.exit_code
    : parsedArt.exitCode;
  const verdict = String(
    rawCtx.verdict
    || (taskObj && taskObj.verdict)
    || parsedArt.verdict
    || ''
  ).trim();

  const verdictLooksErr = /^(blocked\b|error\b|failed\b|headless permission denied|jetski:\s*no output produced)/i.test(verdict);
  const badgeLooksErr = ['keep-going', 'perm-denied', 'blocked', 'needs-data', 'ok+err'].includes(checkBadge)
    || /^(rc=|fail:|timeout)/i.test(checkBadge);
  const taskCheckLooksErr = ['ok+err', 'needs-data', 'perm-denied', 'blocked'].includes(taskCheck)
    || /^(rc=|fail:|timeout)/i.test(taskCheck)
    || (taskStatus === 'blocked' && Boolean(taskCheck));
  const hasArtErrors = Boolean(
    parsedArt.workerErrors.length
    || parsedArt.toolErrors.length
    || parsedArt.needData
    || (parsedArt.exitCode != null && parsedArt.exitCode !== 0)
  );

  const isErr = ['ERROR', 'BLOCKED', 'NEED_DATA'].includes(kind)
    || badgeLooksErr
    || ['failed', 'blocked'].includes(taskStatus)
    || workerStatus === 'interrupted'
    || taskCheckLooksErr
    || (exitCode != null && exitCode !== 0)
    || verdictLooksErr
    || hasArtErrors;

  if (!isErr) return null;

  const fromPeer = canonicalPeer(
    rawCtx.from || (msgObj && msgObj.from_peer) || (taskObj && taskObj.assignee_peer) || (workerObj && workerObj.peer_id) || 'worker',
    aliases
  );
  const toPeer = canonicalPeer(
    rawCtx.to || (msgObj && msgObj.to_peer) || (taskObj && taskObj.creator_peer) || 'initiator',
    aliases
  );

  // Check whether a VERDICT or DONE was also delivered for this task
  const hasVerdictDelivered = Boolean(
    ['VERDICT', 'DONE'].includes(kind)
    || (tid && messages.some(m => m.task_id === tid && ['VERDICT', 'DONE'].includes(m.kind)))
    || (['review', 'done'].includes(taskStatus) && verdict && !verdictLooksErr)
  );

  // 1. Assemble full, untruncated Error Reason(s)
  const reasons = [];
  parsedArt.workerErrors.forEach(e => { if (!reasons.includes(e)) reasons.push(e); });
  parsedArt.toolErrors.forEach(e => { if (!reasons.includes(e)) reasons.push(e); });

  const rawMsgSummary = String(
    (msgObj && msgObj.summary)
    || rawCtx.raw_summary
    || extractWireMsgField(wireText, 'MSG')
    || rawCtx.summary
    || ''
  ).trim();
  const strippedMsgSummary = rawMsgSummary.replace(/^Kept going;\s*/i, '').trim();

  const combinedDiagText = [verdict, strippedMsgSummary, ...reasons].join(' ');
  const isPermDenied = taskCheck === 'perm-denied'
    || checkBadge === 'perm-denied'
    || /headless permission denied|jetski:\s*no output produced|permission check failed|auto-denied/i.test(combinedDiagText);

  if (!reasons.length) {
    if (workerStatus === 'interrupted' || /^error:\s*interrupted$/i.test(verdict)) {
      reasons.push(`Worker process was interrupted / terminated before completion${exitCode != null ? ' (exit code ' + exitCode + ')' : ''}.`);
    } else if (verdictLooksErr && verdict) {
      reasons.push(verdict);
    } else if (strippedMsgSummary && !['VERDICT', 'DONE', 'DISPATCH'].includes(kind)) {
      reasons.push(strippedMsgSummary);
    } else if (taskCheck && taskCheck !== 'ok' && taskCheck !== 'na') {
      reasons.push(`Task check status reported "${taskCheck}"${exitCode != null ? ' (exit code ' + exitCode + ')' : ''}.`);
    }
  }
  if (isPermDenied && reasons.length && !/headless|non-interactive|auto-denied/i.test(reasons.join(' ')) ) {
    reasons.push('Headless worker mode cannot prompt interactively for unapproved tool/command permissions, so the action was auto-denied.');
  }
  if (!reasons.length) {
    reasons.push(verdict || strippedMsgSummary || 'Error reported (inspect artifact / worker stream log below).');
  }

  // 2. Determine How It Was Handled: Continued with error info vs Stopped process
  const isStoppedTask = ['failed', 'blocked'].includes(taskStatus)
    || workerStatus === 'interrupted'
    || (!['review', 'done'].includes(taskStatus) && exitCode != null && exitCode !== 0)
    || (kind === 'BLOCKED' && !['review', 'done'].includes(taskStatus))
    || checkBadge === 'blocked'
    || checkBadge === 'perm-denied';

  const isContinued = !isStoppedTask && (
    checkBadge === 'keep-going'
    || ['ok+err', 'needs-data'].includes(taskCheck)
    || ['review', 'done'].includes(taskStatus)
    || hasVerdictDelivered
    || kind === 'NEED_DATA'
    || (kind === 'ERROR' && checkBadge !== 'blocked')
  );

  let handlingPill = '';
  let handlingTitle = '';
  let handlingDetail = '';

  if (isContinued) {
    handlingPill = '&#9654; CONTINUED WITH ERROR INFO';
    if (taskStatus === 'running') {
      handlingTitle = 'Process continued running — non-fatal error reported mid-run';
      handlingDetail = `Worker @${fromPeer} did NOT stop; it reported this error via CHECK:keep-going to @${toPeer} while continuing execution.`;
    } else {
      handlingTitle = `Process did NOT stop — continued to completion and delivered verdict${exitCode != null ? ' (exit code ' + exitCode + ')' : ''}`;
      handlingDetail = `Worker @${fromPeer} caught this error, kept analyzing all accessible inputs, finished${tid ? ' ' + tid : ''} cleanly, delivered its VERDICT to @${toPeer}, and attached this error report so missing files/data can be supplied if needed.`;
    }
  } else if (isPermDenied || taskStatus === 'blocked' || kind === 'BLOCKED' || checkBadge === 'blocked') {
    handlingPill = '&#9632; PROCESS STOPPED &middot; BLOCKED';
    handlingTitle = 'Process STOPPED — execution blocked before producing a final result';
    handlingDetail = isPermDenied
      ? `Worker @${fromPeer} stopped execution because a required tool/command permission was denied in headless sandbox mode (task status: blocked${exitCode != null ? ', rc=' + exitCode : ''}). Retry with "↻ Retry +Cmds" (--perm-mode commands/full) or provide command output via --ptr.`
      : `Worker @${fromPeer} stopped execution and marked${tid ? ' ' + tid : ' the task'} BLOCKED because required inputs or preconditions were inaccessible, notifying @${toPeer}.`;
  } else {
    handlingPill = `&#9632; PROCESS STOPPED &middot; FAILED${exitCode != null ? ' (rc=' + exitCode + ')' : ''}`;
    handlingTitle = `Process STOPPED — worker terminated abnormally${exitCode != null ? ' (exit code ' + exitCode + ')' : ''}`;
    handlingDetail = `Worker @${fromPeer} stopped before completing${tid ? ' ' + tid : ' the task'} (status: ${workerStatus === 'interrupted' ? 'interrupted' : (taskStatus || 'failed')}${taskCheck ? ', check: ' + taskCheck : ''}) and sent a failure alert to @${toPeer}.`;
  }

  const deliveredVerdict = (isContinued && verdict && !verdictLooksErr) ? verdict : '';
  const needData = parsedArt.needData || (kind === 'NEED_DATA' ? strippedMsgSummary : '');

  return {
    tid,
    fromPeer,
    toPeer,
    isContinued,
    isPermDenied,
    isLoadingPtr: Boolean(rawCtx.isLoadingPtr),
    reasons,
    handlingPill,
    handlingTitle,
    handlingDetail,
    deliveredVerdict,
    needData,
    warmCmd: parsedArt.warmCmd || '',
    canRetryCmds: Boolean(tid && !isContinued && (isPermDenied || ['failed', 'blocked'].includes(taskStatus)))
  };
}

function renderErrorExplanationHtml(rawCtx, artifactText) {
  const info = buildErrorExplanation(rawCtx, artifactText);
  if (!info) return '';
  const stateCls = info.isContinued ? 'is-continued' : 'is-stopped';
  const pillCls = info.isContinued ? 'continued' : 'stopped';
  const headTitle = info.isContinued
    ? `NON-FATAL ERROR REPORT${info.tid ? ' · ' + esc(info.tid) : ''}`
    : `ERROR / STOPPED DIAGNOSTICS${info.tid ? ' · ' + esc(info.tid) : ''}`;
  const reasonLines = info.reasons.map(r => (info.reasons.length > 1 ? `• ${r}` : r)).join('\n');

  return `
    <div class="error-explain-box ${stateCls}">
      <div class="error-explain-head">
        <span style="color:${info.isContinued ? '#ebb26b' : '#f28b8b'}">&#9888; ${headTitle}</span>
        <span class="error-handling-pill ${pillCls}">${info.handlingPill}</span>
      </div>
      <div class="error-explain-grid">
        <div class="error-explain-lbl">Error Reason</div>
        <div class="error-explain-val">
          <div class="error-reason-code">${esc(reasonLines)}${info.isLoadingPtr ? '\n(loading full artifact error details...)' : ''}</div>
        </div>
        <div class="error-explain-lbl">How Handled</div>
        <div class="error-explain-val">
          <div style="font-weight:700;color:${info.isContinued ? '#98d4a3' : '#f29b9b'}">${esc(info.handlingTitle)}</div>
          <div style="color:var(--fg-main);margin-top:2px">${esc(info.handlingDetail)}</div>
        </div>
        ${info.deliveredVerdict ? `
          <div class="error-explain-lbl">Delivered Result</div>
          <div class="error-explain-val" style="font-family:var(--mono);font-size:11px;color:var(--fg-bright)">VERDICT: ${esc(info.deliveredVerdict)}</div>
        ` : ''}
        ${(info.needData || info.warmCmd || info.canRetryCmds) ? `
          <div class="error-explain-lbl">Action / Recovery</div>
          <div class="error-explain-val" style="display:flex;flex-direction:column;gap:4px">
            ${info.needData ? `<div>${esc(info.needData)}</div>` : ''}
            ${info.warmCmd ? `<div style="font-family:var(--mono);font-size:10.5px;color:var(--agy)">${esc(info.warmCmd)}</div>` : ''}
            ${info.canRetryCmds ? `<div><button type="button" class="btn btn-xs btn-primary" onclick="event.stopPropagation();retryTask('${esc(info.tid)}','full')">&#8635; Retry ${esc(info.tid)} with Full Commands (--perm-mode full)</button></div>` : ''}
          </div>
        ` : ''}
      </div>
    </div>
  `;
}

function openBottomDock() {
  document.getElementById('bottomDock').classList.add('open');
}

function closeBottomDock() {
  document.getElementById('bottomDock').classList.remove('open');
  syncTranscriptPromptBar();
}

function setDockHeight(px) {
  const dock = document.getElementById('bottomDock');
  openBottomDock();
  dock.style.height = Math.max(130, Math.min(window.innerHeight * 0.74, px)) + 'px';
}

// Drag-to-resize bottom inspector splitter + all layout pane splitters + Flowchart node drag/resize!
function wasRecentFlowDrag() {
  return (Date.now() - LAST_FLOW_DRAG_END_MS) < 200;
}

function startFlowNodeDrag(ev, nodeKey) {
  if (ev.button !== 0) return;
  const info = LAST_FLOW_NODE_MAP.get(nodeKey);
  if (!info) return;
  ev.stopPropagation();
  FLOW_DRAG = {
    mode: 'node',
    keys: [nodeKey],
    startX: ev.clientX,
    startY: ev.clientY,
    lastClientX: ev.clientX,
    lastClientY: ev.clientY,
    panShiftX: 0,
    panShiftY: 0,
    orig: {[nodeKey]: {x: info.x, y: info.y}},
    moved: false,
    rafPending: false,
    autoEdgeTimer: null
  };
  document.body.style.cursor = 'grabbing';
}

function startFlowClusterDrag(ev, initiatorId) {
  if (ev.button !== 0) return;
  const keys = LAST_FLOW_CLUSTER_MEMBERS.get(initiatorId) || [];
  if (!keys.length) return;
  ev.stopPropagation();
  const orig = {};
  keys.forEach(k => {
    const info = LAST_FLOW_NODE_MAP.get(k);
    if (info) orig[k] = {x: info.x, y: info.y};
  });
  FLOW_DRAG = {
    mode: 'cluster',
    keys,
    startX: ev.clientX,
    startY: ev.clientY,
    lastClientX: ev.clientX,
    lastClientY: ev.clientY,
    panShiftX: 0,
    panShiftY: 0,
    orig,
    moved: false,
    rafPending: false,
    autoEdgeTimer: null
  };
  document.body.style.cursor = 'move';
}

function startFlowNodeResize(ev, nodeKey) {
  if (ev.button !== 0) return;
  const info = LAST_FLOW_NODE_MAP.get(nodeKey);
  if (!info) return;
  ev.stopPropagation();
  ev.preventDefault();
  FLOW_DRAG = {
    mode: 'resize',
    key: nodeKey,
    startX: ev.clientX,
    startY: ev.clientY,
    lastClientX: ev.clientX,
    lastClientY: ev.clientY,
    panShiftX: 0,
    panShiftY: 0,
    origW: info.w || 266,
    origH: info.h || 96,
    minW: info.minW || 200,
    minH: info.minH || 60,
    moved: false,
    rafPending: false,
    autoEdgeTimer: null
  };
  document.body.style.cursor = 'nwse-resize';
}

function applyFlowDragFromPointer() {
  if (!FLOW_DRAG || !FLOW_DRAG.moved) return;
  const dxSvg = (FLOW_DRAG.lastClientX - FLOW_DRAG.startX - (FLOW_DRAG.panShiftX || 0)) / FLOW_ZOOM;
  const dySvg = (FLOW_DRAG.lastClientY - FLOW_DRAG.startY - (FLOW_DRAG.panShiftY || 0)) / FLOW_ZOOM;
  if (FLOW_DRAG.mode === 'resize') {
    FLOW_NODE_SIZE[FLOW_DRAG.key] = {
      w: Math.max(FLOW_DRAG.minW, Math.round(FLOW_DRAG.origW + dxSvg)),
      h: Math.max(FLOW_DRAG.minH, Math.round(FLOW_DRAG.origH + dySvg))
    };
  } else {
    FLOW_DRAG.keys.forEach(k => {
      const o = FLOW_DRAG.orig[k];
      if (!o) return;
      // Unbounded 2D coordinates — items can be dragged anywhere (negative or positive, behind any border)
      FLOW_NODE_POS[k] = {
        x: Math.round(o.x + dxSvg),
        y: Math.round(o.y + dySvg)
      };
    });
  }
}

function stepFlowDragAutoEdgePan() {
  if (!FLOW_DRAG || !FLOW_DRAG.moved || !STATE) {
    if (FLOW_DRAG) FLOW_DRAG.autoEdgeTimer = null;
    return;
  }
  const wrap = document.getElementById('flowCanvasWrap');
  const cont = document.getElementById('flowSvgContainer');
  if (!wrap || typeof wrap.getBoundingClientRect !== 'function') {
    FLOW_DRAG.autoEdgeTimer = null;
    return;
  }
  const r = wrap.getBoundingClientRect();
  const EDGE_ZONE = 28;
  let stepVisX = 0, stepVisY = 0;
  if (FLOW_DRAG.lastClientX < r.left + EDGE_ZONE) {
    stepVisX = Math.min(24, Math.max(3, Math.round(((r.left + EDGE_ZONE) - FLOW_DRAG.lastClientX) * 0.28)));
  } else if (FLOW_DRAG.lastClientX > r.right - EDGE_ZONE) {
    stepVisX = -Math.min(24, Math.max(3, Math.round((FLOW_DRAG.lastClientX - (r.right - EDGE_ZONE)) * 0.28)));
  }
  if (FLOW_DRAG.lastClientY < r.top + EDGE_ZONE) {
    stepVisY = Math.min(24, Math.max(3, Math.round(((r.top + EDGE_ZONE) - FLOW_DRAG.lastClientY) * 0.28)));
  } else if (FLOW_DRAG.lastClientY > r.bottom - EDGE_ZONE) {
    stepVisY = -Math.min(24, Math.max(3, Math.round((FLOW_DRAG.lastClientY - (r.bottom - EDGE_ZONE)) * 0.28)));
  }
  if (!stepVisX && !stepVisY) {
    FLOW_DRAG.autoEdgeTimer = null;
    return;
  }
  const curVisX = FLOW_PAN.x - (wrap.scrollLeft || 0);
  const curVisY = FLOW_PAN.y - (wrap.scrollTop || 0);
  const ms = measureNaturalMaxScroll(wrap, cont, FLOW_PAN);
  applyCanvasVisualOffset(wrap, cont, FLOW_PAN, curVisX + stepVisX, curVisY + stepVisY, ms.maxX, ms.maxY);
  FLOW_DRAG.panShiftX = (FLOW_DRAG.panShiftX || 0) + stepVisX;
  FLOW_DRAG.panShiftY = (FLOW_DRAG.panShiftY || 0) + stepVisY;
  applyFlowDragFromPointer();
  renderFlowchartAndSequence(STATE);
  FLOW_DRAG.autoEdgeTimer = setTimeout(stepFlowDragAutoEdgePan, 20);
}

(function initAllResizersAndFlowDrag() {
  let activePaneDrag = null;

  function savePaneSizes() {
    try {
      if (typeof localStorage === 'undefined') return;
      const rs = document.documentElement.style;
      localStorage.setItem('agent_desk_pane_sizes_v1', JSON.stringify({
        leftW: parseInt(rs.getPropertyValue('--left-pane-w'), 10) || undefined,
        flowRightW: rs.getPropertyValue('--flow-right-w') !== '' ? parseInt(rs.getPropertyValue('--flow-right-w'), 10) : undefined,
        wbRightW: parseInt(rs.getPropertyValue('--wb-right-w'), 10) || undefined,
        splitFlowH: parseInt(rs.getPropertyValue('--split-flow-h'), 10) || undefined
      }));
    } catch (e) {}
  }

  window.addEventListener('DOMContentLoaded', () => {
    const dockHandle = document.getElementById('dockResizer');
    if (dockHandle) {
      dockHandle.addEventListener('mousedown', (e) => {
        activePaneDrag = {kind: 'dock'};
        document.body.style.cursor = 'ns-resize';
        e.preventDefault();
      });
    }

    const leftHandle = document.getElementById('leftPaneResizer');
    if (leftHandle) {
      leftHandle.addEventListener('mousedown', (e) => {
        activePaneDrag = {kind: 'left', el: leftHandle};
        leftHandle.classList.add('dragging');
        document.body.style.cursor = 'ew-resize';
        e.preventDefault();
      });
      leftHandle.addEventListener('dblclick', () => {
        document.documentElement.style.setProperty('--left-pane-w', '355px');
        savePaneSizes();
        if (STATE && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) renderFlowchartAndSequence(STATE);
      });
    }

    const flowRightHandle = document.getElementById('flowRightResizer');
    if (flowRightHandle) {
      flowRightHandle.addEventListener('mousedown', (e) => {
        const fc = document.getElementById('flowchartRegion');
        activePaneDrag = {kind: 'flowRight', el: flowRightHandle, rect: fc ? fc.getBoundingClientRect() : null};
        flowRightHandle.classList.add('dragging');
        document.body.style.cursor = 'ew-resize';
        e.preventDefault();
      });
      flowRightHandle.addEventListener('dblclick', () => {
        const cur = parseInt(document.documentElement.style.getPropertyValue('--flow-right-w'), 10);
        document.documentElement.style.setProperty('--flow-right-w', (cur === 0 ? 300 : 0) + 'px');
        savePaneSizes();
        if (STATE && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) renderFlowchartAndSequence(STATE);
      });
    }

    const wbRightHandle = document.getElementById('wbRightResizer');
    if (wbRightHandle) {
      wbRightHandle.addEventListener('mousedown', (e) => {
        const wb = document.getElementById('workbenchRegion');
        activePaneDrag = {kind: 'wbRight', el: wbRightHandle, rect: wb ? wb.getBoundingClientRect() : null};
        wbRightHandle.classList.add('dragging');
        document.body.style.cursor = 'ew-resize';
        e.preventDefault();
      });
      wbRightHandle.addEventListener('dblclick', () => {
        document.documentElement.style.setProperty('--wb-right-w', '380px');
        savePaneSizes();
      });
    }

    const splitMidHandle = document.getElementById('splitMidResizer');
    if (splitMidHandle) {
      splitMidHandle.addEventListener('mousedown', (e) => {
        const fc = document.getElementById('flowchartRegion');
        activePaneDrag = {kind: 'splitMid', el: splitMidHandle, topY: fc ? fc.getBoundingClientRect().top : 90};
        splitMidHandle.classList.add('dragging');
        document.body.style.cursor = 'ns-resize';
        e.preventDefault();
      });
    }

    function wireDiagramPanAndZoom(wrapEl, contEl, panObj, zoomFn) {
      if (!wrapEl) return;
      wrapEl.addEventListener('wheel', (e) => {
        if (e.ctrlKey || e.metaKey) {
          e.preventDefault();
          zoomFn(e.deltaY < 0 ? 0.1 : -0.1, e);
        }
      }, {passive: false});

      function beginPan(e, isForced) {
        const ms = measureNaturalMaxScroll(wrapEl, contEl, panObj);
        CANVAS_PAN = {
          wrap: wrapEl,
          cont: contEl,
          panObj,
          startX: e.clientX,
          startY: e.clientY,
          startVisX: panObj.x - (wrapEl.scrollLeft || 0),
          startVisY: panObj.y - (wrapEl.scrollTop || 0),
          maxScrollX: ms.maxX,
          maxScrollY: ms.maxY,
          moved: Boolean(isForced)
        };
        if (isForced) {
          wrapEl.classList.add('is-panning');
          document.body.style.cursor = 'grabbing';
        }
      }

      // Middle-mouse drag OR Space + Left-mouse drag pans anywhere on the diagram (even over nodes/actors)
      wrapEl.addEventListener('mousedown', (e) => {
        const inToolbar = e.target && typeof e.target.closest === 'function' && e.target.closest('.flow-legend');
        if (inToolbar) return;
        if (e.button === 1 || (e.button === 0 && SPACE_PAN_HELD)) {
          e.preventDefault();
          e.stopPropagation();
          beginPan(e, true);
        }
      }, true);

      // Left-mouse drag on diagram canvas / empty space / cluster background / over lines pans smoothly
      wrapEl.addEventListener('mousedown', (e) => {
        if (e.button !== 0 || FLOW_DRAG || SEQ_DRAG || CANVAS_PAN) return;
        if (e.target && typeof e.target.closest === 'function') {
          if (e.target.closest('.flow-legend, .flow-draggable-node, .flow-cluster-drag, .flow-resize-grip, .flow-detach-btn, .flow-attach-btn, .seq-draggable-actor, .seq-move-btn, button, input, select, textarea, label, a')) {
            return;
          }
        }
        e.preventDefault();
        beginPan(e, false);
      });

      // Suppress accidental click selection on lines right after a mouse-drag pan gesture
      wrapEl.addEventListener('click', (e) => {
        if (wasRecentCanvasPan()) {
          e.stopPropagation();
          e.preventDefault();
        }
      }, true);
    }

    wireDiagramPanAndZoom(
      document.getElementById('flowCanvasWrap'),
      document.getElementById('flowSvgContainer'),
      FLOW_PAN,
      setFlowZoom
    );
    wireDiagramPanAndZoom(
      document.getElementById('seqCanvasWrap'),
      document.getElementById('seqDiagramSvgContainer'),
      SEQ_PAN,
      setSeqZoom
    );

    window.addEventListener('keydown', (e) => {
      if (e.code === 'Space' && !SPACE_PAN_HELD && document.activeElement && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) {
        SPACE_PAN_HELD = true;
        ['flowCanvasWrap', 'seqCanvasWrap'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.classList.add('space-pan-ready');
        });
      }
    });
    window.addEventListener('keyup', (e) => {
      if (e.code === 'Space' && SPACE_PAN_HELD) {
        SPACE_PAN_HELD = false;
        ['flowCanvasWrap', 'seqCanvasWrap'].forEach(id => {
          const el = document.getElementById(id);
          if (el) el.classList.remove('space-pan-ready');
        });
      }
    });
  });

  window.addEventListener('mousemove', (e) => {
    if (FLOW_TIME_DRAG) {
      updateFlowTimeDragAt(e.clientX);
      if (!FLOW_TIME_DRAG.rafPending && STATE) {
        FLOW_TIME_DRAG.rafPending = true;
        const sched = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn => setTimeout(fn, 16));
        sched(() => {
          if (FLOW_TIME_DRAG) FLOW_TIME_DRAG.rafPending = false;
          if (STATE && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) {
            renderFlowchartAndSequence(STATE);
            renderSessions(STATE);
          }
        });
      }
      return;
    }

    if (CANVAS_PAN) {
      const dxPx = e.clientX - CANVAS_PAN.startX;
      const dyPx = e.clientY - CANVAS_PAN.startY;
      if (!CANVAS_PAN.moved && Math.hypot(dxPx, dyPx) >= 4) {
        CANVAS_PAN.moved = true;
        CANVAS_PAN.wrap.classList.add('is-panning');
        document.body.style.cursor = 'grabbing';
      }
      if (!CANVAS_PAN.moved) return;
      applyCanvasVisualOffset(
        CANVAS_PAN.wrap,
        CANVAS_PAN.cont,
        CANVAS_PAN.panObj,
        CANVAS_PAN.startVisX + dxPx,
        CANVAS_PAN.startVisY + dyPx,
        CANVAS_PAN.maxScrollX,
        CANVAS_PAN.maxScrollY
      );
      return;
    }

    if (SEQ_DRAG) {
      const dxPx = (e.clientX - SEQ_DRAG.startClientX) / (SEQ_ZOOM || 1);
      if (!SEQ_DRAG.moved && Math.abs(dxPx) >= 4) {
        SEQ_DRAG.moved = true;
      }
      if (!SEQ_DRAG.moved) return;
      const count = SEQ_DRAG.origOrder.length;
      const minCx = SEQ_DRAG.leftPad + SEQ_DRAG.colW * 0.35;
      const maxCx = SEQ_DRAG.leftPad + (count - 0.35) * SEQ_DRAG.colW;
      SEQ_DRAG.dragCenterX = Math.max(minCx, Math.min(maxCx, Math.round(SEQ_DRAG.origCenterX + dxPx)));
      const targetSlot = Math.max(0, Math.min(count - 1, Math.round((SEQ_DRAG.dragCenterX - SEQ_DRAG.leftPad - SEQ_DRAG.colW / 2) / SEQ_DRAG.colW)));
      const nextOrder = SEQ_DRAG.origOrder.filter(id => id !== SEQ_DRAG.actorId);
      nextOrder.splice(targetSlot, 0, SEQ_DRAG.actorId);
      SEQ_ACTOR_ORDER[SEQ_DRAG.groupKey] = nextOrder;
      if (!SEQ_DRAG.rafPending && STATE) {
        SEQ_DRAG.rafPending = true;
        const sched = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn => setTimeout(fn, 16));
        sched(() => {
          if (SEQ_DRAG) SEQ_DRAG.rafPending = false;
          if (STATE && VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
        });
      }
      return;
    }

    if (FLOW_DRAG) {
      FLOW_DRAG.lastClientX = e.clientX;
      FLOW_DRAG.lastClientY = e.clientY;
      const dxPx = e.clientX - FLOW_DRAG.startX;
      const dyPx = e.clientY - FLOW_DRAG.startY;
      if (!FLOW_DRAG.moved && Math.hypot(dxPx, dyPx) >= 4) {
        FLOW_DRAG.moved = true;
      }
      if (!FLOW_DRAG.moved) return;
      applyFlowDragFromPointer();
      if (!FLOW_DRAG.rafPending && STATE) {
        FLOW_DRAG.rafPending = true;
        const sched = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn => setTimeout(fn, 16));
        sched(() => {
          if (FLOW_DRAG) FLOW_DRAG.rafPending = false;
          if (STATE) renderFlowchartAndSequence(STATE);
        });
      }
      if (!FLOW_DRAG.autoEdgeTimer) {
        FLOW_DRAG.autoEdgeTimer = setTimeout(stepFlowDragAutoEdgePan, 20);
      }
      return;
    }

    if (!activePaneDrag) return;
    if (activePaneDrag.kind === 'dock') {
      setDockHeight(window.innerHeight - e.clientY);
    } else if (activePaneDrag.kind === 'left') {
      const w = Math.max(150, Math.min(680, Math.round(e.clientX)));
      document.documentElement.style.setProperty('--left-pane-w', w + 'px');
    } else if (activePaneDrag.kind === 'flowRight' && activePaneDrag.rect) {
      const rawW = Math.round(activePaneDrag.rect.right - e.clientX);
      const w = rawW < 45 ? 0 : Math.min(620, rawW);
      document.documentElement.style.setProperty('--flow-right-w', w + 'px');
    } else if (activePaneDrag.kind === 'wbRight' && activePaneDrag.rect) {
      const w = Math.max(180, Math.min(680, Math.round(activePaneDrag.rect.right - e.clientX)));
      document.documentElement.style.setProperty('--wb-right-w', w + 'px');
    } else if (activePaneDrag.kind === 'splitMid') {
      const h = Math.max(150, Math.min(Math.round(window.innerHeight * 0.82), Math.round(e.clientY - activePaneDrag.topY)));
      document.documentElement.style.setProperty('--split-flow-h', h + 'px');
    }
  });

  window.addEventListener('mouseup', () => {
    if (FLOW_TIME_DRAG) {
      FLOW_TIME_DRAG = null;
      document.body.style.cursor = '';
      if (STATE && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) {
        renderFlowchartAndSequence(STATE);
        renderSessions(STATE);
      }
    }
    if (CANVAS_PAN) {
      const didMove = CANVAS_PAN.moved;
      CANVAS_PAN.wrap.classList.remove('is-panning');
      CANVAS_PAN = null;
      document.body.style.cursor = '';
      if (didMove) {
        LAST_CANVAS_PAN_END_MS = Date.now();
      }
    }
    if (SEQ_DRAG) {
      const didMove = SEQ_DRAG.moved;
      SEQ_DRAG = null;
      document.body.style.cursor = '';
      if (didMove) {
        LAST_SEQ_DRAG_END_MS = Date.now();
        saveSeqActorOrder();
        if (STATE && VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);
      }
    }
    if (FLOW_DRAG) {
      if (FLOW_DRAG.autoEdgeTimer) {
        clearTimeout(FLOW_DRAG.autoEdgeTimer);
        FLOW_DRAG.autoEdgeTimer = null;
      }
      const didMove = FLOW_DRAG.moved;
      FLOW_DRAG = null;
      document.body.style.cursor = '';
      if (didMove) {
        LAST_FLOW_DRAG_END_MS = Date.now();
        saveFlowLayout();
        if (STATE) renderFlowchartAndSequence(STATE);
      }
    }
    if (activePaneDrag) {
      if (activePaneDrag.el) activePaneDrag.el.classList.remove('dragging');
      const kind = activePaneDrag.kind;
      activePaneDrag = null;
      document.body.style.cursor = '';
      savePaneSizes();
      if (STATE && (kind === 'left' || kind === 'flowRight') && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) {
        renderFlowchartAndSequence(STATE);
      }
    }
  });
})();

function selectPeerItem(peerId, sessionId, vendor, pid, workerId, label, explicitGroupInitiator) {
  if (peerId === 'user' || peerId === 'human') {
    openUserInputInspector();
    return;
  }
  SELECTED_ITEM_KEY = 'peer:' + peerId;
  CURRENT_EDGE_AGG_DATA = null;
  CURRENT_ERROR_CTX = {peer_id: peerId, worker_id: workerId || ''};
  let peerCwd = '';
  if (STATE) {
    const pRec = (STATE.peers || []).find(x => x.peer_id === peerId);
    if (pRec && pRec.cwd) peerCwd = pRec.cwd;
    const trees = buildInitiatorTrees(STATE);
    const targetGroup = explicitGroupInitiator
      || ((findTreeForPeer(trees, peerId) || {}).initiator)
      || '';
    if (targetGroup) {
      activateSequenceGroup(targetGroup);
    }
    renderSessions(STATE);
  }
  openSessionModal(sessionId, vendor, pid, workerId, label, peerId, peerCwd);
}

async function selectTaskItem(taskId, resultPtr, contractPtr, ws, sid, vnd, wid) {
  SELECTED_ITEM_KEY = 'task:' + taskId;
  CURRENT_EDGE_AGG_DATA = null;
  const tObj = ((STATE && STATE.tasks) || []).find(x => x.task_id === taskId) || {};
  CURRENT_ERROR_CTX = {
    task_id: taskId,
    worker_id: wid || '',
    task_status: tObj.status || '',
    check_status: tObj.check_status || '',
    verdict: tObj.verdict || '',
    from: tObj.assignee_peer || '',
    to: tObj.creator_peer || ''
  };
  if (STATE) renderTasks(STATE.tasks || [], STATE.workers || []);
  const targetPtr = resultPtr || contractPtr || '';
  const assigneePeer = (tObj.assignee_peer && tObj.assignee_peer !== 'user') ? tObj.assignee_peer : '';
  if (targetPtr && targetPtr !== '-') {
    // Load both the artifact/pointer content AND worker session tabs in the bottom dock!
    if (wid || sid || assigneePeer) {
      await openSessionModal(sid, vnd, 0, wid, `${taskId} · Session & Result`, assigneePeer, ws || tObj.workspace || '');
    }
    await previewPointer(targetPtr, ws, Boolean(wid || sid || assigneePeer), `${taskId} · ${shortPath(targetPtr)}`, undefined, true);
  } else if (wid || sid || assigneePeer) {
    await openSessionModal(sid, vnd, 0, wid, `${taskId} · Worker Session`, assigneePeer, ws || tObj.workspace || '');
  } else {
    CURRENT_SESSION_TARGET = null;
    openBottomDock();
    setSessionTabsVisible(false, false, false);
    const t = tObj;
    document.getElementById('smTitle').textContent = `${taskId} · ${t.title || ''}`;
    document.getElementById('smBadges').innerHTML = `<span class="badge badge-other">${esc(t.kind||'task')}</span> <span class="badge badge-agy">${esc(t.status||'')}</span>`;
    const errHtml = renderErrorExplanationHtml(CURRENT_ERROR_CTX, '');
    document.getElementById('smBody').innerHTML = `${errHtml}<div class="final-answer-box">${esc(t.verdict || t.title || 'Task queued')}</div>`;
    syncTranscriptPromptBar();
  }
}

async function selectMessageItem(msgId, fromPeer, toPeer, kind, taskId, ptr, wireText) {
  SELECTED_ITEM_KEY = 'msg:' + msgId;
  CURRENT_EDGE_AGG_DATA = null;
  CURRENT_SESSION_TARGET = null;
  const msgObj = ((STATE && STATE.messages) || []).find(m => m.msg_id === msgId) || null;
  CURRENT_ERROR_CTX = {
    msg_id: msgId,
    from: fromPeer,
    to: toPeer,
    kind,
    task_id: taskId,
    check_badge: msgObj ? (msgObj.check_badge || '') : '',
    raw_summary: msgObj ? (msgObj.summary || '') : '',
    wire_text: wireText
  };
  if (STATE) renderMessages(STATE.messages || []);
  if (msgObj && msgObj.full_body) {
    openBottomDock();
    setSessionTabsVisible(false, true, false);
    document.getElementById('smTitle').textContent = `Claude IPC · @${fromPeer} → @${toPeer}`;
    document.getElementById('smBadges').innerHTML = `<span class="badge badge-claude-ipc">CLAUDE IPC</span>`;
    CURRENT_PTR_DATA = {header: `@${fromPeer} → @${toPeer} (${shortPath(ptr || '')})`, text: msgObj.full_body};
    CURRENT_MODAL_TAB = 'pointer';
    updateModalTabButtons();
    renderSessionModalTab();
  } else if (ptr && ptr !== '-') {
    await previewPointer(ptr, '', false, `Msg #${msgId} (@${fromPeer} → @${toPeer}) · ${shortPath(ptr)}`, undefined, true);
  } else {
    openBottomDock();
    setSessionTabsVisible(false, true, false);
    document.getElementById('smTitle').textContent = `Message #${msgId} · @${fromPeer} → @${toPeer}`;
    document.getElementById('smBadges').innerHTML = `<span class="badge badge-agy">${esc(kind)}</span>`;
    CURRENT_PTR_DATA = {header: `@${fromPeer} → @${toPeer} (${taskId})`, text: wireText};
    CURRENT_MODAL_TAB = 'pointer';
    updateModalTabButtons();
    renderSessionModalTab();
    syncTranscriptPromptBar();
  }
}

function updateEdgeDockHeader(e) {
  if (!e) return;
  const dirSym = (e.isAggregated && e.bidirectional) ? '↔' : '→';
  document.getElementById('smTitle').textContent = e.isAggregated
    ? `@${e.from} ${dirSym} @${e.to} · Aggregated Communications (${(e.comms || []).length})`
    : `${e.kind} ${e.task_id || ''} · @${e.from} → @${e.to}`;
  const badges = [];
  if (e.isAggregated) {
    badges.push(`<span class="badge badge-count-bright">${(e.comms || []).length} msgs</span>`);
    if ((e.taskIds || []).length) badges.push(`<span class="badge badge-other">${e.taskIds.length} ${e.taskIds.length === 1 ? 'task' : 'tasks'}</span>`);
    if (e.totalTokens) badges.push(`<span class="badge badge-neutral-ok">${e.totalTokens} tok</span>`);
    if (e.running) badges.push(`<span class="badge badge-blue">running</span>`);
    if (e.errCount) badges.push(`<span class="badge badge-red">${e.errCount} err/blocked</span>`);
  } else {
    badges.push(`<span class="badge badge-other">${esc(e.kind)}</span>`);
    if (e.task_id) badges.push(`<span class="badge badge-model">${esc(e.task_id)}</span>`);
  }
  document.getElementById('smBadges').innerHTML = badges.join(' ');
}

async function selectFlowEdge(edgeKey) {
  if (wasRecentCanvasPan()) return;
  SELECTED_ITEM_KEY = 'edge:' + edgeKey;
  EDGE_COMM_TASK_FILTER = '';
  const e = LAST_FLOW_EDGE_MAP.get(edgeKey);
  if (STATE && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) {
    renderFlowchartAndSequence(STATE);
  }
  if (!e) return;
  if (e.kind === 'SUBAGENT' && e.to.startsWith('sub:')) {
    CURRENT_EDGE_AGG_DATA = null;
    await openSessionModal(e.to.slice(4), 'claude', 0, '', `Subagent (${e.summary || e.label})`);
    return;
  }

  CURRENT_SESSION_TARGET = null;
  CURRENT_EDGE_AGG_DATA = e;
  const commCount = (e.comms || []).length;
  const ecBtn = document.getElementById('edgeCommTabBtn');
  if (ecBtn) ecBtn.textContent = `Communications (${commCount})`;

  const hasAnyPtr = Boolean(e.ptr && e.ptr !== '-') || (e.comms || []).some(c => c.ptr && c.ptr !== '-');

  // If aggregated (multiple communications between nodes) OR no file pointer, open the Communications List view directly!
  if (e.isAggregated || commCount > 1 || !e.ptr || e.ptr === '-') {
    openBottomDock();
    setSessionTabsVisible(false, Boolean(hasAnyPtr && CURRENT_PTR_DATA), true);
    updateEdgeDockHeader(e);
    CURRENT_MODAL_TAB = 'edgecomm';
    updateModalTabButtons();
    renderSessionModalTab();
    syncTranscriptPromptBar();
    // Preload latest pointer silently so the Pointer / Artifact tab is also ready in 1 click
    if (e.ptr && e.ptr !== '-') {
      loadPointerDataSilently(e.ptr, e.ws || '');
    }
    return;
  }

  // Single communication with a file/artifact pointer: load pointer & keep Communications (1) tab alongside it
  const singleComm = (e.comms && e.comms[0]) || e;
  const ipcMsgObj = singleComm.msg_id ? (((STATE && STATE.messages) || []).find(m => m.msg_id === singleComm.msg_id) || null) : null;
  if (ipcMsgObj && ipcMsgObj.full_body) {
    openBottomDock();
    setSessionTabsVisible(false, true, true);
    updateEdgeDockHeader(e);
    CURRENT_PTR_DATA = {header: `Claude IPC · @${e.from} → @${e.to} (${shortPath(e.ptr || '')})`, text: ipcMsgObj.full_body};
    CURRENT_MODAL_TAB = 'pointer';
    updateModalTabButtons();
    renderSessionModalTab();
    return;
  }
  CURRENT_ERROR_CTX = {
    msg_id: singleComm.msg_id || 0,
    from: singleComm.from || e.from,
    to: singleComm.to || e.to,
    kind: singleComm.kind || e.kind,
    task_id: singleComm.task_id || e.task_id || '',
    task_status: singleComm.task_status || '',
    check_status: singleComm.check_status || '',
    check_badge: singleComm.check_badge || '',
    raw_summary: singleComm.raw_summary || singleComm.summary || '',
    wire_text: singleComm.wire_text || ''
  };
  await previewPointer(e.ptr, e.ws || '', false, `${e.kind} ${e.task_id || ''} (@${e.from} → @${e.to})`, true, true);
}

async function loadPointerDataSilently(ptr, ws) {
  try {
    const cleanPtr = String(ptr).split(',')[0].trim();
    if (!cleanPtr || cleanPtr === '-') return;
    const qs = new URLSearchParams({ptr: cleanPtr, workspace: ws || document.getElementById('wsFilter').value || ''});
    const r = await fetch('/api/pointer?' + qs.toString());
    const d = await r.json();
    CURRENT_PTR_DATA = {
      header: d.ok ? `${d.path} (Lines ${d.start_line}-${d.end_line} of ${d.total_lines})` : cleanPtr,
      text: d.ok ? d.content : `Error reading pointer: ${d.error} (${d.path || cleanPtr})`
    };
    if (CURRENT_EDGE_AGG_DATA) {
      const ptrBtn = document.getElementById('ptrTabBtn');
      if (ptrBtn) ptrBtn.style.display = 'inline-block';
    }
  } catch (err) {}
}

function toggleEdgeCommSort() {
  EDGE_COMM_NEWEST_FIRST = !EDGE_COMM_NEWEST_FIRST;
  renderSessionModalTab();
}

function setEdgeCommTaskFilter(tid) {
  EDGE_COMM_TASK_FILTER = (EDGE_COMM_TASK_FILTER === tid) ? '' : tid;
  renderSessionModalTab();
}

function jumpToTaskFromEdge(taskId) {
  if (!STATE || !taskId) return;
  const t = (STATE.tasks || []).find(x => x.task_id === taskId);
  if (!t) return;
  const w = (STATE.workers || []).find(x => x.task_id === taskId);
  selectTaskItem(
    t.task_id,
    t.result_ptr || '',
    t.contract_ptr || '',
    t.workspace || '',
    w ? (w.session_ref || '') : '',
    w ? (w.vendor || '') : '',
    w ? (w.worker_id || '') : ''
  );
}

async function toggleInlineEdgePtr(commKey, ptrStr, ws) {
  const cleanPtr = String(ptrStr || '').split(',')[0].trim();
  if (!cleanPtr || cleanPtr === '-') return;
  const isOpen = Boolean(INLINE_EDGE_PTR_OPEN[commKey]);
  if (isOpen) {
    INLINE_EDGE_PTR_OPEN[commKey] = false;
    renderSessionModalTab();
    return;
  }
  INLINE_EDGE_PTR_OPEN[commKey] = true;
  const cacheKey = `${ws || ''}::${cleanPtr}`;
  if (!INLINE_EDGE_PTR_CACHE[cacheKey]) {
    INLINE_EDGE_PTR_CACHE[cacheKey] = {header: cleanPtr, text: 'Loading file/artifact slice...', loading: true};
    renderSessionModalTab();
    try {
      const qs = new URLSearchParams({ptr: cleanPtr, workspace: ws || document.getElementById('wsFilter').value || ''});
      const r = await fetch('/api/pointer?' + qs.toString());
      const d = await r.json();
      INLINE_EDGE_PTR_CACHE[cacheKey] = {
        header: d.ok ? `${d.path} (Lines ${d.start_line}-${d.end_line} of ${d.total_lines})` : cleanPtr,
        text: d.ok ? d.content : `Error reading pointer: ${d.error} (${d.path || cleanPtr})`,
        loading: false
      };
    } catch (e) {
      INLINE_EDGE_PTR_CACHE[cacheKey] = {header: cleanPtr, text: 'Failed to load pointer.', loading: false};
    }
  }
  if (CURRENT_MODAL_TAB === 'edgecomm') renderSessionModalTab();
}

async function selectSequenceEvent(idx, ptr, ws, fromPeer, toPeer, kind, taskId, summary, msgId, checkBadge) {
  if (wasRecentCanvasPan()) return;
  SELECTED_ITEM_KEY = 'seq:' + idx;
  CURRENT_EDGE_AGG_DATA = null;
  CURRENT_SESSION_TARGET = null;
  const msgObj = msgId ? (((STATE && STATE.messages) || []).find(m => m.msg_id === msgId) || null) : null;
  CURRENT_ERROR_CTX = {
    msg_id: msgId || 0,
    from: fromPeer,
    to: toPeer,
    kind,
    task_id: taskId,
    check_badge: checkBadge || (msgObj && msgObj.check_badge) || '',
    raw_summary: (msgObj && msgObj.summary) || summary || '',
    wire_text: (msgObj && msgObj.wire_text) || ''
  };
  if (STATE && VIEW_MODE === 'sequence') {
    renderSequenceDiagram(STATE);
  }
  if (msgObj && msgObj.full_body) {
    openBottomDock();
    setSessionTabsVisible(false, true, false);
    document.getElementById('smTitle').textContent = `Claude IPC · @${fromPeer} → @${toPeer}`;
    document.getElementById('smBadges').innerHTML = `<span class="badge badge-claude-ipc">CLAUDE IPC</span>`;
    CURRENT_PTR_DATA = {header: `@${fromPeer} → @${toPeer} (${shortPath(ptr || '')})`, text: msgObj.full_body};
    CURRENT_MODAL_TAB = 'pointer';
    updateModalTabButtons();
    renderSessionModalTab();
  } else if (ptr && ptr !== '-') {
    await previewPointer(ptr, ws, false, `${kind} ${taskId || ''} (@${fromPeer} → @${toPeer})`, undefined, true);
  } else {
    openBottomDock();
    setSessionTabsVisible(false, true, false);
    document.getElementById('smTitle').textContent = `${kind} ${taskId || ''} · @${fromPeer} → @${toPeer}`;
    document.getElementById('smBadges').innerHTML = `<span class="badge badge-other">${esc(kind)}</span>`;
    CURRENT_PTR_DATA = {header: `@${fromPeer} → @${toPeer}`, text: summary};
    CURRENT_MODAL_TAB = 'pointer';
    updateModalTabButtons();
    renderSessionModalTab();
    syncTranscriptPromptBar();
  }
}

function setSessionTabsVisible(showSessionTabs, showPtrTab, showEdgeCommTab) {
  const keepEdgeTab = showEdgeCommTab != null ? Boolean(showEdgeCommTab) : Boolean(CURRENT_EDGE_AGG_DATA);
  document.querySelectorAll('#dockTabsBar .tab-btn').forEach(b => {
    if (b.dataset.tab === 'pointer') {
      b.style.display = showPtrTab ? 'inline-block' : 'none';
    } else if (b.dataset.tab === 'edgecomm') {
      b.style.display = keepEdgeTab ? 'inline-block' : 'none';
    } else {
      b.style.display = showSessionTabs ? 'inline-block' : 'none';
    }
  });
}

function resolveSessionTargetMeta(sessionId, vendor, pid, workerId, label, explicitPeerId, explicitWs) {
  let peerId = String(explicitPeerId || '').replace(/^@/, '').trim();
  let sid = sessionId || '';
  let vnd = vendor || '';
  let effPid = pid || 0;
  let wid = workerId || '';
  let ws = explicitWs || '';
  const isSubagent = Boolean(String(sid).startsWith('agent-') || String(label || '').startsWith('Subagent'));

  if (STATE) {
    const peers = STATE.peers || [];
    const workers = STATE.workers || [];
    let pMatch = peerId ? peers.find(p => p.peer_id === peerId) : null;
    if (!pMatch && sid) pMatch = peers.find(p => p.session_id === sid);
    if (!pMatch && label && String(label).startsWith('@')) {
      pMatch = peers.find(p => p.peer_id === String(label).slice(1).trim());
    }
    let wMatch = wid ? workers.find(w => w.worker_id === wid) : null;
    if (!wMatch && (peerId || (pMatch && pMatch.peer_id))) {
      const pidLook = peerId || pMatch.peer_id;
      wMatch = workers.find(w => w.peer_id === pidLook);
    }
    if (!wMatch && sid) wMatch = workers.find(w => w.session_ref === sid);

    if (pMatch) {
      peerId = peerId || pMatch.peer_id;
      sid = sid || pMatch.session_id || '';
      vnd = vnd || pMatch.vendor || '';
      effPid = effPid || pMatch.pid || 0;
      ws = ws || pMatch.cwd || '';
    }
    if (wMatch) {
      peerId = peerId || wMatch.peer_id || '';
      sid = sid || wMatch.session_ref || '';
      vnd = vnd || wMatch.vendor || '';
      wid = wid || wMatch.worker_id || '';
      ws = ws || wMatch.cwd || '';
    }
  }
  if (!peerId && label && String(label).startsWith('@')) {
    peerId = String(label).slice(1).trim();
  }
  if (!peerId && sid && !isSubagent) {
    const pref = String(vnd).toLowerCase().includes('agy') || String(vnd).toLowerCase().includes('antigravity') ? 'agy' : 'claude';
    peerId = `${pref}-${String(sid).slice(0, 8)}`;
  }
  return {
    peerId,
    sessionId: sid,
    vendor: vnd,
    pid: effPid,
    workerId: wid,
    workspace: ws,
    label: label || peerId || sid || wid,
    isSubagent,
    recommendedDelivery: 'cli',
    isRunning: false
  };
}

let COMPOSER_PTR_OPEN = false;
let COMPOSER_QUICK_ACTIONS_OPEN = true;
let CURRENT_PROMPT_GHOST = 'Summarize current progress and next concrete step';
let COMPOSER_VOICE_REC = null;

function formatComposerModelAndEffort(rawModel, vendor) {
  const m = String(rawModel || '').trim();
  if (!m) {
    const vLow = String(vendor || '').toLowerCase();
    if (vLow.includes('claude')) return {name: 'Opus 5.5', effort: 'High'};
    if (vLow.includes('agy') || vLow.includes('antigravity')) return {name: 'Gemini 4', effort: 'High'};
    return {name: 'Auto', effort: 'Default'};
  }
  let effort = '';
  let base = m;
  const parenMatch = base.match(/^(.*?)\s*\((low|medium|high|xhigh|extra\s*high|max)\)\s*$/i);
  if (parenMatch) {
    base = parenMatch[1].trim();
    effort = parenMatch[2].trim();
  } else {
    const suffixMatch = base.match(/^(.*?)-(low|medium|high|xhigh|max)$/i);
    if (suffixMatch) {
      base = suffixMatch[1].trim();
      effort = suffixMatch[2].trim();
    }
  }
  const effMap = {low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra high', max: 'Max'};
  const effPretty = effMap[effort.toLowerCase()] || (effort ? effort : 'High');

  let pretty = base
    .replace(/^claude-/i, '')
    .replace(/^gemini-4-/i, 'Gemini 4 ')
    .replace(/^gemini-/i, 'Gemini ')
    .replace(/-tiered$/i, '');
  if (/^opus-5-5$/i.test(pretty) || /^opus$/i.test(pretty)) pretty = 'Opus 5.5';
  else if (/^sonnet-5-5$/i.test(pretty) || /^sonnet$/i.test(pretty)) pretty = 'Sonnet 5.5';
  else if (/^fable-5-2$/i.test(pretty)) pretty = 'Fable 5.2';
  else if (/^haiku$/i.test(pretty)) pretty = 'Haiku';
  else {
    pretty = pretty.replace(/-/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
  }
  return {name: pretty.slice(0, 22), effort: effPretty};
}

function formatCompactDuration(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  if (s < 5) return 'now';
  if (s < 60) return s + 's';
  if (s < 3600) return Math.floor(s / 60) + 'm';
  if (s < 86400) return Math.floor(s / 3600) + 'h';
  return Math.floor(s / 86400) + 'd';
}

function computePromptGhostSuggestion(target, detail) {
  const handle = (target && target.peerId) || 'agent';
  const d = detail || {};
  const finalTxt = String(d.final_response || '').trim();
  if (target && target.isRunning) {
    return 'Report current progress, active file, and any blockers';
  }
  if (finalTxt) {
    if (/would you like me to commit|commit and push/i.test(finalTxt)) {
      return 'Yes, run tests, commit, and push to origin/main';
    }
    if (/blocked|permission|denied|error/i.test(finalTxt)) {
      return 'Retry with updated command permissions and report the verdict';
    }
    const lines = finalTxt.split('\n').map(x => x.trim()).filter(Boolean);
    const lastQ = lines.slice(-3).find(ln => ln.endsWith('?') && ln.length <= 95);
    if (lastQ) {
      return 'Yes, proceed with the recommended option and verify tests';
    }
  }
  if (STATE && target && target.peerId) {
    const peerTask = (STATE.tasks || []).find(t => t.assignee_peer === target.peerId || t.creator_peer === target.peerId);
    if (peerTask && peerTask.status === 'running') {
      return `Share a 1-line status update on ${peerTask.task_id}`;
    }
    if (peerTask && peerTask.title) {
      return `Verify edge cases and summarize findings for ${peerTask.task_id}`;
    }
  }
  return `Summarize current progress and next concrete step for @${handle}`;
}

function focusComposerInput(ev) {
  if (ev && ev.target && ev.target.id === 'smGhostTabBtn') return;
  const inp = document.getElementById('smPromptInput');
  if (inp && typeof inp.focus === 'function') inp.focus();
}

function syncComposerGhostAndSendState() {
  const inp = document.getElementById('smPromptInput');
  const ptrInp = document.getElementById('smPromptPtr');
  const ghostEl = document.getElementById('smGhostOverlay');
  const ghostTxtEl = document.getElementById('smGhostText');
  const sendBtn = document.getElementById('smPromptSendBtn');
  const attachBtn = document.getElementById('smAttachPtrBtn');
  const hasVal = Boolean(inp && String(inp.value || '').length > 0);
  const hasTrim = Boolean(inp && String(inp.value || '').trim().length > 0);
  const hasPtr = Boolean(ptrInp && String(ptrInp.value || '').trim().length > 0);

  if (ghostTxtEl) ghostTxtEl.textContent = CURRENT_PROMPT_GHOST;
  if (ghostEl) ghostEl.classList.toggle('hidden-ghost', hasVal);
  if (sendBtn) sendBtn.classList.toggle('has-text', hasTrim);
  if (attachBtn) attachBtn.classList.toggle('has-ptr', hasPtr);
}

function acceptPromptGhostSuggestion(ev) {
  if (ev) {
    if (typeof ev.preventDefault === 'function') ev.preventDefault();
    if (typeof ev.stopPropagation === 'function') ev.stopPropagation();
  }
  const inp = document.getElementById('smPromptInput');
  if (!inp || !CURRENT_PROMPT_GHOST) return;
  inp.value = CURRENT_PROMPT_GHOST;
  autoGrowPromptTextarea(inp);
  syncComposerGhostAndSendState();
  if (typeof inp.focus === 'function') inp.focus();
  if (typeof inp.setSelectionRange === 'function') {
    const len = inp.value.length;
    inp.setSelectionRange(len, len);
  }
}

function toggleComposerPtrTray(forceState) {
  COMPOSER_PTR_OPEN = (typeof forceState === 'boolean') ? forceState : !COMPOSER_PTR_OPEN;
  const tray = document.getElementById('smPtrTray');
  const btn = document.getElementById('smAttachPtrBtn');
  if (tray) tray.classList.toggle('open', COMPOSER_PTR_OPEN);
  if (btn) btn.classList.toggle('is-active', COMPOSER_PTR_OPEN);
  if (COMPOSER_PTR_OPEN) {
    const ptrInp = document.getElementById('smPromptPtr');
    if (ptrInp && typeof ptrInp.focus === 'function') ptrInp.focus();
  }
}

function onPromptPtrInput() {
  syncComposerGhostAndSendState();
}

function toggleComposerQuickActions() {
  COMPOSER_QUICK_ACTIONS_OPEN = !COMPOSER_QUICK_ACTIONS_OPEN;
  const wrap = document.getElementById('smQuickActionsWrap');
  const btn = document.getElementById('smSlashMenuBtn');
  if (wrap) wrap.classList.toggle('collapsed-actions', !COMPOSER_QUICK_ACTIONS_OPEN);
  if (btn) btn.classList.toggle('is-active', COMPOSER_QUICK_ACTIONS_OPEN);
}

function toggleComposerVoiceDictation() {
  const micBtn = document.getElementById('smVoiceMicBtn');
  const SpeechCls = (typeof window !== 'undefined') && (window.SpeechRecognition || window.webkitSpeechRecognition);
  if (!SpeechCls) {
    PROMPT_FEEDBACK_MSG = 'Voice dictation is not supported in this browser view';
    syncTranscriptPromptBar();
    return;
  }
  if (COMPOSER_VOICE_REC) {
    try { COMPOSER_VOICE_REC.stop(); } catch (e) {}
    COMPOSER_VOICE_REC = null;
    if (micBtn) micBtn.classList.remove('is-recording');
    return;
  }
  try {
    const rec = new SpeechCls();
    rec.continuous = false;
    rec.interimResults = false;
    rec.onresult = (event) => {
      const transcript = Array.from(event.results || []).map(r => (r[0] && r[0].transcript) || '').join(' ').trim();
      const inp = document.getElementById('smPromptInput');
      if (inp && transcript) {
        inp.value = inp.value ? (inp.value.trimEnd() + ' ' + transcript) : transcript;
        autoGrowPromptTextarea(inp);
        syncComposerGhostAndSendState();
      }
    };
    rec.onend = () => {
      COMPOSER_VOICE_REC = null;
      if (micBtn) micBtn.classList.remove('is-recording');
    };
    rec.onerror = () => {
      COMPOSER_VOICE_REC = null;
      if (micBtn) micBtn.classList.remove('is-recording');
    };
    COMPOSER_VOICE_REC = rec;
    if (micBtn) micBtn.classList.add('is-recording');
    rec.start();
  } catch (err) {
    COMPOSER_VOICE_REC = null;
    if (micBtn) micBtn.classList.remove('is-recording');
  }
}

function cycleComposerDeliveryMode() {
  const modeSel = document.getElementById('smPromptMode');
  const permSel = document.getElementById('smPromptPerm');
  if (!modeSel || !permSel) return;
  const cur = `${modeSel.value}:${permSel.value}`;
  if (cur.startsWith('auto:')) {
    modeSel.value = 'inbox';
    permSel.value = 'default';
  } else if (cur.startsWith('inbox:')) {
    modeSel.value = 'cli';
    permSel.value = 'default';
  } else if (cur === 'cli:default') {
    modeSel.value = 'cli';
    permSel.value = 'full';
  } else {
    modeSel.value = 'auto';
    permSel.value = 'default';
  }
  syncTranscriptPromptControls();
}

function syncTranscriptPromptControls() {
  const modeSel = document.getElementById('smPromptMode');
  const permSel = document.getElementById('smPromptPerm');
  if (!modeSel || !permSel) return;
  const rec = (CURRENT_SESSION_TARGET && CURRENT_SESSION_TARGET.recommendedDelivery) || 'cli';
  const effMode = modeSel.value === 'auto' ? rec : modeSel.value;
  permSel.style.display = effMode === 'inbox' ? 'none' : 'inline-block';
  const modeLbl = document.getElementById('smComposerModeLbl');
  if (modeLbl) {
    if (modeSel.value === 'auto') modeLbl.textContent = 'Auto';
    else if (modeSel.value === 'inbox') modeLbl.textContent = 'Live';
    else if (permSel.value === 'full') modeLbl.textContent = 'CLI · Full';
    else if (permSel.value === 'readonly') modeLbl.textContent = 'CLI · RO';
    else if (permSel.value === 'commands') modeLbl.textContent = 'CLI · Cmds';
    else modeLbl.textContent = 'CLI';
  }
}

function syncTranscriptPromptBar() {
  const bar = document.getElementById('smPromptBar');
  if (!bar) return;
  const dock = document.getElementById('bottomDock');
  const dockOpen = Boolean(dock && dock.classList.contains('open'));
  const target = CURRENT_SESSION_TARGET;
  const canPrompt = Boolean(
    dockOpen
    && CURRENT_MODAL_TAB === 'transcript'
    && target
    && !target.isSubagent
    && target.peerId !== 'user'
    && (target.peerId || target.sessionId || target.workerId)
  );
  bar.classList.toggle('visible', canPrompt);
  if (!canPrompt) return;

  const dispHandle = target.peerId || target.label || 'agent';
  const tgtLbl = document.getElementById('smPromptTargetLbl');
  if (tgtLbl) tgtLbl.textContent = `@${dispHandle}`;

  const det = CURRENT_MODAL_DETAIL || {};
  const peerRec = (STATE && (STATE.peers || []).find(p => p.peer_id === dispHandle)) || {};
  const actRec = (STATE && STATE.agent_activities && STATE.agent_activities[dispHandle]) || {};
  const isLiveOrRunning = Boolean(target.isRunning || peerRec.status === 'running' || peerRec.status === 'active');

  const liveDot = document.getElementById('smAgentLiveDot');
  if (liveDot) liveDot.classList.toggle('is-live', isLiveOrRunning);

  // Model + Effort readout (e.g., "Opus 5.5" + "Extra high")
  const rawModel = det.main_model || det.model || actRec.main_model || peerRec.model || '';
  const me = formatComposerModelAndEffort(rawModel, det.vendor || target.vendor || peerRec.vendor);
  const mNameEl = document.getElementById('smComposerModelName');
  const mEffEl = document.getElementById('smComposerModelEffort');
  if (mNameEl) mNameEl.textContent = me.name;
  if (mEffEl) mEffEl.textContent = me.effort;

  // Circular Context / Cache Ring Gauge
  const totalTok = Number(det.total_tokens || det.canonical_input_tokens || actRec.total_tokens || 0);
  const cachePct = Number(det.cache_hit_pct != null ? det.cache_hit_pct : (actRec.cache_hit_pct || 0));
  const circ = 45.24; // 2 * pi * 7.2
  const fillRatio = totalTok > 0
    ? Math.min(0.94, Math.max(0.16, cachePct > 0 ? (cachePct / 100) * 0.88 : (totalTok / 200000)))
    : 0.34;
  const arcEl = document.getElementById('smCtxRingArc');
  const ringSvg = document.getElementById('smCtxRingSvg');
  const ringWrap = document.getElementById('smCtxRingWrap');
  if (arcEl) {
    const dashLen = Math.round(circ * fillRatio * 10) / 10;
    arcEl.setAttribute('stroke-dasharray', `${dashLen} ${circ}`);
  }
  if (ringSvg) {
    ringSvg.classList.toggle('composer-ring-spin', Boolean(PROMPT_SENDING || target.isRunning));
  }
  if (ringWrap) {
    const tokStr = totalTok > 0 ? `${(totalTok / 1000).toFixed(1)}k tok` : 'ready';
    ringWrap.setAttribute('title', `Context telemetry: ${tokStr}${cachePct ? ' · ' + cachePct + '% cache hit' : ''}`);
  }

  // Elapsed / Quiet clock chip (e.g., "51m", "4m", "12s")
  const nowS = Date.now() / 1000;
  let ageS = 0;
  if (det.quiet_for_s != null) ageS = Number(det.quiet_for_s);
  else if (det.updated_at) ageS = Math.max(0, nowS - Number(det.updated_at));
  else if (peerRec.last_seen_at) ageS = Math.max(0, nowS - Number(peerRec.last_seen_at));
  const elLbl = document.getElementById('smElapsedLbl');
  if (elLbl) elLbl.textContent = formatCompactDuration(ageS);

  const autoOpt = document.getElementById('smPromptAutoOpt');
  if (autoOpt) {
    autoOpt.textContent = 'Auto';
    autoOpt.setAttribute('title', target.recommendedDelivery === 'inbox' ? 'Auto (Live Hook Inbox)' : 'Auto (CLI Turn)');
  }

  // Contextual ghost suggestion + Tab keycap
  CURRENT_PROMPT_GHOST = computePromptGhostSuggestion(target, det);
  const ptrInp = document.getElementById('smPromptPtr');
  if (ptrInp && String(ptrInp.value || '').trim() && !COMPOSER_PTR_OPEN) {
    toggleComposerPtrTray(true);
  }
  syncComposerGhostAndSendState();

  const abortBtn = document.getElementById('smAbortBtn');
  if (abortBtn) abortBtn.classList.toggle('is-running', Boolean(target.isRunning || peerRec.status === 'running'));

  const hintEl = document.getElementById('smPromptStatusHint');
  const stripEl = document.getElementById('smStatusStrip');
  let hintText = '';
  if (hintEl) {
    if (PROMPT_SENDING) {
      hintText = 'Sending to @' + dispHandle + '...';
      hintEl.style.color = '#e6bd7f';
    } else if (target.isRunning) {
      hintText = '⏳ @' + dispHandle + ' is actively processing turn...';
      hintEl.style.color = '#8fc198';
    } else if (PROMPT_FEEDBACK_MSG) {
      hintText = PROMPT_FEEDBACK_MSG;
      hintEl.style.color = '#a8acb8';
    }
    hintEl.textContent = hintText;
  }
  if (stripEl) stripEl.classList.toggle('has-hint', Boolean(hintText));

  ['smPromptSendBtn', 'smAddContextBtn', 'smAskStatusBtn', 'smSteerBtn', 'smAbortBtn'].forEach(btnId => {
    const b = document.getElementById(btnId);
    if (b) b.disabled = PROMPT_SENDING;
  });
  syncTranscriptPromptControls();
}

function autoGrowPromptTextarea(el) {
  if (!el || !el.style) return;
  el.style.height = 'auto';
  el.style.height = Math.min(124, Math.max(24, el.scrollHeight || 24)) + 'px';
}

function onTranscriptPromptInput(el) {
  autoGrowPromptTextarea(el);
  syncComposerGhostAndSendState();
}

function onTranscriptPromptKeydown(ev) {
  if (ev.key === 'Tab' && !ev.shiftKey && !ev.ctrlKey && !ev.altKey && !ev.metaKey) {
    const inp = document.getElementById('smPromptInput');
    if (inp && String(inp.value || '') === '' && CURRENT_PROMPT_GHOST) {
      acceptPromptGhostSuggestion(ev);
      return;
    }
  }
  if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) {
    ev.preventDefault();
    submitTranscriptPrompt(ev);
  }
}

async function submitTranscriptPrompt(ev) {
  if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
  if (PROMPT_SENDING || !CURRENT_SESSION_TARGET) return;
  const inp = document.getElementById('smPromptInput');
  const ptrInp = document.getElementById('smPromptPtr');
  const modeSel = document.getElementById('smPromptMode');
  const permSel = document.getElementById('smPromptPerm');
  if (!inp) return;
  const promptText = String(inp.value || '').trim();
  if (!promptText) return;

  const target = CURRENT_SESSION_TARGET;
  PROMPT_SENDING = true;
  PROMPT_FEEDBACK_MSG = '';
  syncTranscriptPromptBar();

  try {
    const payload = {
      peer_id: target.peerId || '',
      session_id: target.sessionId || '',
      vendor: target.vendor || '',
      pid: target.pid || 0,
      worker_id: target.workerId || '',
      workspace: target.workspace || (document.getElementById('wsFilter') ? document.getElementById('wsFilter').value : '') || '',
      prompt: promptText,
      ptr: ptrInp ? String(ptrInp.value || '').trim() : '',
      delivery_mode: modeSel ? modeSel.value : 'auto',
      perm_mode: permSel ? permSel.value : 'default'
    };
    const r = await fetch('/api/session/prompt', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Desk-Human-Token': BOOT.ui_secret},
      body: JSON.stringify(payload)
    });
    const res = await r.json();
    if (!res.ok) {
      alert(res.error || 'Failed to send user prompt');
      PROMPT_SENDING = false;
      syncTranscriptPromptBar();
      return;
    }
    inp.value = '';
    autoGrowPromptTextarea(inp);
    if (ptrInp) ptrInp.value = '';
    toggleComposerPtrTray(false);
    syncComposerGhostAndSendState();
    if (res.peer_id && CURRENT_SESSION_TARGET) {
      CURRENT_SESSION_TARGET.peerId = res.peer_id;
    }
    if (res.worker && res.worker.worker_id && CURRENT_SESSION_TARGET) {
      CURRENT_SESSION_TARGET.workerId = res.worker.worker_id;
    }
    PROMPT_FEEDBACK_MSG = res.delivery === 'inbox'
      ? `Queued ${res.task ? res.task.task_id : 'prompt'} in @${res.peer_id} live inbox`
      : `Dispatched ${res.task ? res.task.task_id : 'prompt'} to @${res.peer_id}`;
    if (CURRENT_SESSION_TARGET) {
      CURRENT_SESSION_TARGET.isRunning = true;
    }
  } catch (err) {
    alert('Error sending prompt: ' + err);
  } finally {
    PROMPT_SENDING = false;
    syncTranscriptPromptBar();
  }
  await refreshState();
  await refreshOpenSessionDetail(true);
}

let LAST_STATUS_SNAPSHOT_BY_PEER = {};

async function addContextFromTranscript() {
  if (PROMPT_SENDING || !CURRENT_SESSION_TARGET) return;
  const target = CURRENT_SESSION_TARGET;
  const inp = document.getElementById('smPromptInput');
  const ptrInp = document.getElementById('smPromptPtr');
  const rawText = inp ? String(inp.value || '').trim() : '';
  const rawPtr = ptrInp ? String(ptrInp.value || '').trim() : '';

  if (!rawText && !rawPtr) {
    PROMPT_FEEDBACK_MSG = 'Type additional context or PTR in the box, then click + Context';
    syncTranscriptPromptBar();
    if (inp && typeof inp.focus === 'function') inp.focus();
    return;
  }

  PROMPT_SENDING = true;
  PROMPT_FEEDBACK_MSG = 'Attaching additional context to previous message...';
  syncTranscriptPromptBar();
  try {
    const wakeIdle = Boolean(target.recommendedDelivery === 'cli' && !target.isRunning);
    const r = await fetch('/api/session/add-context', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Desk-Human-Token': BOOT.ui_secret},
      body: JSON.stringify({
        from_peer: 'user',
        peer_id: target.peerId || '',
        session_id: target.sessionId || '',
        worker_id: target.workerId || '',
        context: rawText,
        ptr: rawPtr || '-',
        wake_if_idle: wakeIdle
      })
    });
    const res = await r.json();
    if (!res.ok) {
      alert(res.error || 'Failed to add context');
      return;
    }
    if (inp) {
      inp.value = '';
      autoGrowPromptTextarea(inp);
    }
    if (ptrInp) ptrInp.value = '';
    toggleComposerPtrTray(false);
    syncComposerGhostAndSendState();
    const refPart = res.prev_msg_id ? ` (amends msg #${res.prev_msg_id})` : '';
    const taskPart = (res.task_id && res.task_id !== '-') ? ` on ${res.task_id}` : '';
    PROMPT_FEEDBACK_MSG = `Added context${taskPart}${refPart} -> @${res.peer_id} (${res.delivery})`;
    if (res.delivery === 'cli_followup' && CURRENT_SESSION_TARGET) {
      CURRENT_SESSION_TARGET.isRunning = true;
    }
  } catch (err) {
    alert('Error adding context: ' + err);
  } finally {
    PROMPT_SENDING = false;
    syncTranscriptPromptBar();
  }
  await refreshState();
  await refreshOpenSessionDetail(true);
}

async function askAgentStatusFromTranscript() {
  if (PROMPT_SENDING || !CURRENT_SESSION_TARGET) return;
  const target = CURRENT_SESSION_TARGET;
  const inp = document.getElementById('smPromptInput');
  const ptrInp = document.getElementById('smPromptPtr');
  const customQ = inp ? String(inp.value || '').trim() : '';
  const question = customQ || 'Report current progress, active step, and any blockers.';

  PROMPT_SENDING = true;
  PROMPT_FEEDBACK_MSG = 'Checking live status...';
  syncTranscriptPromptBar();
  try {
    const r = await fetch('/api/session/ask-status', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Desk-Human-Token': BOOT.ui_secret},
      body: JSON.stringify({
        from_peer: 'user',
        peer_id: target.peerId || '',
        session_id: target.sessionId || '',
        worker_id: target.workerId || '',
        question,
        ptr: ptrInp ? (String(ptrInp.value || '').trim() || '-') : '-'
      })
    });
    const res = await r.json();
    if (!res.ok) {
      alert(res.error || 'Failed to ask agent status');
      return;
    }
    if (customQ && inp) {
      inp.value = '';
      autoGrowPromptTextarea(inp);
    }
    const snap = res.snapshot || {};
    LAST_STATUS_SNAPSHOT_BY_PEER[res.peer_id] = {...snap, asked_at: Date.now() / 1000, question};
    PROMPT_FEEDBACK_MSG = `Status [${snap.window_kind || 'peer'}/${snap.status || 'idle'}]: ${snap.current_action || 'idle'} · queued STATUS_REQ #${(res.message || {}).msg_id || ''}`;
  } catch (err) {
    alert('Error asking status: ' + err);
  } finally {
    PROMPT_SENDING = false;
    syncTranscriptPromptBar();
  }
  await refreshState();
  await refreshOpenSessionDetail(true);
}

async function quickAskPeerStatus(peerId) {
  const cleanId = String(peerId || '').replace(/^@/, '').trim();
  if (!cleanId) return;
  const p = (STATE && (STATE.peers || []).find(x => x.peer_id === cleanId)) || {peer_id: cleanId, vendor: '', session_id: '', pid: 0};
  const w = STATE && (STATE.workers || []).find(x => x.peer_id === cleanId);
  await openSessionModal(p.session_id || '', p.vendor || '', p.pid || 0, w ? w.worker_id : '', '@' + cleanId, cleanId, p.cwd || '');
  await askAgentStatusFromTranscript();
}

async function interruptAgentFromTranscript(mode) {
  if (PROMPT_SENDING || !CURRENT_SESSION_TARGET) return;
  const effMode = mode === 'abort' ? 'abort' : 'steer';
  const target = CURRENT_SESSION_TARGET;
  const inp = document.getElementById('smPromptInput');
  const ptrInp = document.getElementById('smPromptPtr');
  const rawText = inp ? String(inp.value || '').trim() : '';

  if (effMode === 'steer' && !rawText) {
    PROMPT_FEEDBACK_MSG = 'Type your new steer instructions in the box, then click ⚡ Steer';
    syncTranscriptPromptBar();
    if (inp && typeof inp.focus === 'function') inp.focus();
    return;
  }
  const reason = rawText || 'Stop current turn immediately (requested from Agent Desk Transcript UI)';

  PROMPT_SENDING = true;
  PROMPT_FEEDBACK_MSG = effMode === 'abort' ? 'Sending Stop/Abort interrupt...' : 'Sending mid-turn Steer interrupt...';
  syncTranscriptPromptBar();
  try {
    const r = await fetch('/api/session/interrupt', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Desk-Human-Token': BOOT.ui_secret},
      body: JSON.stringify({
        from_peer: 'user',
        peer_id: target.peerId || '',
        session_id: target.sessionId || '',
        worker_id: target.workerId || '',
        mode: effMode,
        reason,
        ptr: ptrInp ? (String(ptrInp.value || '').trim() || '-') : '-'
      })
    });
    const res = await r.json();
    if (!res.ok) {
      alert(res.error || 'Failed to interrupt agent');
      return;
    }
    if (rawText && inp) {
      inp.value = '';
      autoGrowPromptTextarea(inp);
    }
    const stoppedCnt = (res.stopped_workers || []).length;
    PROMPT_FEEDBACK_MSG = effMode === 'abort'
      ? `Stopped @${res.peer_id} (${stoppedCnt ? 'killed ' + stoppedCnt + ' worker' : 'mid-turn abort hook queued'})`
      : `Steer interrupt queued for @${res.peer_id} (${res.delivery || 'mid-turn hook'})`;
    if (effMode === 'abort' && CURRENT_SESSION_TARGET) {
      CURRENT_SESSION_TARGET.isRunning = false;
    }
  } catch (err) {
    alert('Error interrupting agent: ' + err);
  } finally {
    PROMPT_SENDING = false;
    syncTranscriptPromptBar();
  }
  await refreshState();
  await refreshOpenSessionDetail(true);
}

function computeSessionDetailSignature(d) {
  if (!d) return '';
  const turns = d.recent_turns || [];
  const lastTurn = turns.length ? turns[turns.length - 1] : {};
  const actPrompts = (d.active_user_prompts || []).map(t => `${t.task_id}:${t.status}`).join(',');
  return JSON.stringify([
    d.peer_id || '',
    d.is_running || false,
    actPrompts,
    (d.worker || {}).worker_id || '',
    (d.worker || {}).status || '',
    (d.worker_log || '').length,
    turns.length,
    lastTurn.role || '',
    String(lastTurn.text || '').slice(0, 120),
    String(d.final_response || '').slice(0, 180)
  ]);
}

async function refreshOpenSessionDetail(force) {
  const dock = document.getElementById('bottomDock');
  if (!dock || !dock.classList.contains('open') || !CURRENT_SESSION_TARGET) return;
  const target = CURRENT_SESSION_TARGET;
  if (target.peerId === 'user') return;
  try {
    const qs = new URLSearchParams({
      peer_id: target.peerId || '',
      session_id: target.sessionId || '',
      vendor: target.vendor || '',
      pid: String(target.pid || 0),
      worker_id: target.workerId || ''
    });
    const r = await fetch('/api/session/inspect?' + qs.toString());
    const data = await r.json();
    if (!data || !data.ok || !CURRENT_SESSION_TARGET) return;
    const d = data.detail || {};
    if (d.peer_id && !target.isSubagent) target.peerId = d.peer_id;
    if (d.workspace) target.workspace = d.workspace;
    target.recommendedDelivery = d.recommended_delivery || 'cli';
    target.isRunning = Boolean(d.is_running);
    syncTranscriptPromptBar();

    const nextSig = computeSessionDetailSignature(d);
    if (force || nextSig !== LAST_SESSION_DETAIL_SIG) {
      LAST_SESSION_DETAIL_SIG = nextSig;
      CURRENT_MODAL_DETAIL = d;
      const mm = d.main_model || d.model || '';
      if (CURRENT_MODAL_TAB !== 'edgecomm' && CURRENT_MODAL_TAB !== 'pointer') {
        document.getElementById('smBadges').innerHTML = vendorBadge(d.vendor || target.vendor)
          + (mm ? ` <span class="badge badge-model">${esc(mm)}</span>` : '');
      }
      const bodyEl = document.getElementById('smBody');
      const prevScroll = bodyEl ? bodyEl.scrollTop : 0;
      renderSessionModalTab();
      if (bodyEl && !force) bodyEl.scrollTop = prevScroll;
    }
  } catch (e) {}
}

function promptAgentFromInspector(peerId) {
  const cleanId = String(peerId || '').replace(/^@/, '').trim();
  if (!cleanId || cleanId === 'user') return;
  const p = (STATE && (STATE.peers || []).find(x => x.peer_id === cleanId)) || {peer_id: cleanId, vendor: '', session_id: '', pid: 0, cwd: ''};
  const w = STATE && (STATE.workers || []).find(x => x.peer_id === cleanId);
  selectPeerItem(cleanId, p.session_id || '', p.vendor || '', p.pid || 0, w ? w.worker_id : '', '@' + cleanId);
  setTimeout(() => {
    const inp = document.getElementById('smPromptInput');
    if (inp && typeof inp.focus === 'function') inp.focus();
  }, 40);
}

function openUserInputInspector() {
  if (!STATE) return;
  SELECTED_ITEM_KEY = 'peer:user';
  CURRENT_SESSION_TARGET = null;
  EDGE_COMM_TASK_FILTER = '';
  const aliases = STATE.initiator_aliases || {};
  const tasksById = new Map((STATE.tasks || []).map(t => [t.task_id, t]));
  const isHuman = h => ['user', 'human', 'desk-ui'].includes(h);
  const rawMsgs = (STATE.messages || []).slice().reverse();
  const comms = [];
  const agentsInvolved = new Set();

  rawMsgs.forEach(m => {
    const fRaw = canonicalPeer(m.from_peer, aliases);
    const tRaw = canonicalPeer(m.to_peer, aliases);
    const f = isHuman(fRaw) ? 'user' : fRaw;
    const to = (tRaw !== '@all' && tRaw !== 'all' && isHuman(tRaw)) ? 'user' : tRaw;
    if (f !== 'user' && to !== 'user') return;
    if (f !== 'user') agentsInvolved.add(f);
    if (to !== 'user' && to !== '@all' && to !== 'all') agentsInvolved.add(to);
    const tid = (m.task_id && m.task_id !== '-') ? m.task_id : '';
    const tObj = tid ? tasksById.get(tid) : null;
    const ptrStr = (m.ptr && m.ptr !== '-') ? m.ptr : (tObj ? (tObj.result_ptr || '') : '');
    comms.push({
      key: `usermsg:${m.msg_id}`,
      msg_id: m.msg_id || 0,
      ts: m.created_at || 0,
      from: f,
      to,
      task_id: tid,
      task_kind: tObj ? (tObj.kind || '') : '',
      task_status: tObj ? (tObj.status || '') : '',
      task_title: tObj ? (tObj.title || '') : '',
      check_status: tObj ? (tObj.check_status || '') : '',
      roundtrip_s: tObj ? (tObj.roundtrip_s || 0) : 0,
      kind: m.kind,
      check_badge: m.check_badge || '',
      raw_summary: m.summary || '',
      est_tokens: m.est_tokens || 0,
      saved_tokens: m.saved_tokens || 0,
      delivery_ms: m.delivery_ms || 0,
      wire_text: m.wire_text || m.summary || '',
      summary: m.wire_text || m.summary || '',
      running: Boolean(tObj && tObj.status === 'running' && (m.kind === 'PROMPT' || m.kind === 'DISPATCH')),
      ptr: ptrStr ? String(ptrStr).split(',')[0].trim() : '',
      all_ptrs: ptrStr || '',
      ws: tObj ? (tObj.workspace || '') : ''
    });
  });

  const agentList = Array.from(agentsInvolved);
  const fwdCount = comms.filter(c => c.from === 'user').length;
  const revCount = comms.filter(c => c.to === 'user').length;
  const taskIds = Array.from(new Set(comms.map(c => c.task_id).filter(Boolean)));
  const totalTokens = comms.reduce((acc, c) => acc + (c.est_tokens || 0), 0);

  CURRENT_EDGE_AGG_DATA = {
    key: 'user:all',
    isUserInspector: true,
    agentTargets: agentList,
    from: 'user',
    to: agentList.length === 1 ? agentList[0] : `${agentList.length || 0} agents`,
    isAggregated: true,
    bidirectional: revCount > 0,
    fwdCount,
    revCount,
    count: comms.length,
    taskIds,
    totalTokens,
    errCount: comms.filter(c => c.kind === 'ERROR' || c.kind === 'BLOCKED').length,
    running: comms.some(c => c.running),
    comms
  };

  if (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split') renderFlowchartAndSequence(STATE);
  if (VIEW_MODE === 'sequence') renderSequenceDiagram(STATE);

  openBottomDock();
  setSessionTabsVisible(false, false, true);
  const ecBtn = document.getElementById('edgeCommTabBtn');
  if (ecBtn) ecBtn.textContent = `User Prompts & Responses (${comms.length})`;
  document.getElementById('smTitle').textContent = `⌨ User Input (@user) · Prompts (${fwdCount}) & Responses (${revCount})`;
  document.getElementById('smBadges').innerHTML = `<span class="badge badge-user">${fwdCount} prompts</span> <span class="badge badge-green">${revCount} responses</span>`;
  CURRENT_MODAL_TAB = 'edgecomm';
  updateModalTabButtons();
  renderSessionModalTab();
  syncTranscriptPromptBar();
}

async function openSessionModal(sessionId, vendor, pid, workerId, label, explicitPeerId, explicitWs) {
  if (explicitPeerId === 'user' || label === '@user') {
    openUserInputInspector();
    return;
  }
  PROMPT_FEEDBACK_MSG = '';
  CURRENT_SESSION_TARGET = resolveSessionTargetMeta(sessionId, vendor, pid, workerId, label, explicitPeerId, explicitWs);
  openBottomDock();
  setSessionTabsVisible(true, Boolean(CURRENT_PTR_DATA));
  document.getElementById('smTitle').textContent = `${label || CURRENT_SESSION_TARGET.peerId || sessionId || workerId}`;
  document.getElementById('smBadges').innerHTML = vendorBadge(CURRENT_SESSION_TARGET.vendor || vendor);
  document.getElementById('smBody').innerHTML = '<div class="empty-hint">Loading live transcript & process telemetry...</div>';
  CURRENT_MODAL_TAB = 'transcript';
  updateModalTabButtons();
  syncTranscriptPromptBar();

  const qs = new URLSearchParams({
    peer_id: CURRENT_SESSION_TARGET.peerId || '',
    session_id: CURRENT_SESSION_TARGET.sessionId || '',
    vendor: CURRENT_SESSION_TARGET.vendor || '',
    pid: String(CURRENT_SESSION_TARGET.pid || 0),
    worker_id: CURRENT_SESSION_TARGET.workerId || ''
  });
  const r = await fetch('/api/session/inspect?' + qs.toString());
  const data = await r.json();
  CURRENT_MODAL_DETAIL = data.detail || {};
  LAST_SESSION_DETAIL_SIG = computeSessionDetailSignature(CURRENT_MODAL_DETAIL);
  if (CURRENT_SESSION_TARGET) {
    if (CURRENT_MODAL_DETAIL.peer_id && !CURRENT_SESSION_TARGET.isSubagent) {
      CURRENT_SESSION_TARGET.peerId = CURRENT_MODAL_DETAIL.peer_id;
    }
    if (CURRENT_MODAL_DETAIL.workspace) {
      CURRENT_SESSION_TARGET.workspace = CURRENT_MODAL_DETAIL.workspace;
    }
    CURRENT_SESSION_TARGET.recommendedDelivery = CURRENT_MODAL_DETAIL.recommended_delivery || 'cli';
    CURRENT_SESSION_TARGET.isRunning = Boolean(CURRENT_MODAL_DETAIL.is_running);
  }
  const mm = CURRENT_MODAL_DETAIL.main_model || CURRENT_MODAL_DETAIL.model || '';
  document.getElementById('smBadges').innerHTML = vendorBadge(CURRENT_MODAL_DETAIL.vendor || vendor)
    + (mm ? ` <span class="badge badge-model">${esc(mm)}</span>` : '');
  renderSessionModalTab();
  syncTranscriptPromptBar();
}

function switchSessionTab(tab) {
  CURRENT_MODAL_TAB = tab;
  updateModalTabButtons();
  renderSessionModalTab();
  syncTranscriptPromptBar();
}

function updateModalTabButtons() {
  document.querySelectorAll('#dockTabsBar .tab-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.tab === CURRENT_MODAL_TAB);
  });
}

function renderSessionModalTab() {
  const d = CURRENT_MODAL_DETAIL || {};
  const body = document.getElementById('smBody');

  if (CURRENT_MODAL_TAB === 'edgecomm') {
    const agg = CURRENT_EDGE_AGG_DATA;
    if (!agg || !(agg.comms || []).length) {
      body.innerHTML = '<div class="empty-hint">Select a connection line on Flowchart to inspect communications.</div>';
      return;
    }
    const numbered = (agg.comms || []).map((c, idx) => ({...c, _seqNum: idx + 1}));
    const filtered = EDGE_COMM_TASK_FILTER
      ? numbered.filter(c => c.task_id === EDGE_COMM_TASK_FILTER)
      : numbered;
    const ordered = EDGE_COMM_NEWEST_FIRST ? filtered.slice().reverse() : filtered;
    const dirSym = (agg.isAggregated && agg.bidirectional) ? '&harr;' : '&rarr;';
    const taskFilterChips = (agg.taskIds || []).length > 1
      ? `<div style="display:inline-flex;align-items:center;gap:3px;flex-wrap:wrap">
           <button type="button" class="chip-btn ${!EDGE_COMM_TASK_FILTER ? 'active' : ''}" onclick="setEdgeCommTaskFilter('')">All (${numbered.length})</button>
           ${(agg.taskIds || []).map(tid =>
             `<button type="button" class="chip-btn ${EDGE_COMM_TASK_FILTER === tid ? 'active' : ''}" onclick="setEdgeCommTaskFilter('${esc(tid)}')">${esc(tid)}</button>`
           ).join('')}
         </div>`
      : '';

    const tasksWithDedicatedErrRow = new Set(
      ordered
        .filter(c => ['ERROR', 'BLOCKED', 'NEED_DATA'].includes(c.kind))
        .map(c => c.task_id)
        .filter(Boolean)
    );

    const rowsHtml = ordered.map(c => {
      const kindBadge = ['VERDICT', 'DONE', 'ANSWER', 'RESPONSE', 'STATUS_REPLY'].includes(c.kind) ? 'badge-green'
        : (c.kind === 'PROMPT' ? 'badge-user'
        : (c.kind === 'CONTEXT' ? 'badge-context'
        : (c.kind === 'CLAUDE_IPC' ? 'badge-claude-ipc'
        : (['ERROR', 'BLOCKED', 'INTERRUPT'].includes(c.kind) ? 'badge-red'
        : (['NEED_DATA', 'NEEDS_USER', 'QUESTION'].includes(c.kind) ? 'badge-amber' : 'badge-blue')))));
      const tokCls = (c.est_tokens || 0) <= 40 ? 'badge-neutral-ok' : 'badge-amber';
      const savedHtml = c.saved_tokens > 0 ? `<span class="badge badge-count">-${c.saved_tokens}t</span>` : '';
      const chkHtml = (c.check_status && c.check_status !== 'na')
        ? `<span class="badge ${c.check_status.startsWith('pass') || c.check_status === 'ok' ? 'badge-neutral-ok' : (c.check_status === 'needs-data' || c.check_status === 'ok+err' ? 'badge-amber' : 'badge-red')}">chk:${esc(c.check_status)}</span>`
        : '';
      const rtHtml = (c.roundtrip_s > 0 && ['VERDICT', 'DONE', 'RESPONSE', 'ANSWER', 'BLOCKED'].includes(c.kind))
        ? `<span style="font-family:var(--mono);font-size:10.5px;color:var(--fg-muted)">RT ${c.roundtrip_s}s</span>`
        : '';
      const ptrStr = c.all_ptrs || c.ptr || '';
      const primaryPtr = c.ptr || (ptrStr ? ptrStr.split(',')[0].trim() : '');
      const isInlineOpen = Boolean(INLINE_EDGE_PTR_OPEN[c.key]);
      const cacheKey = `${c.ws || ''}::${primaryPtr}`;
      let cachedPtr = INLINE_EDGE_PTR_CACHE[cacheKey];
      const showTaskSubtitle = c.task_title && !String(c.wire_text || '').includes(c.task_title);

      const shouldExplainError = ['ERROR', 'BLOCKED', 'NEED_DATA'].includes(c.kind)
        || (
          !['DISPATCH', 'PROMPT', 'CONTRACT', 'HANDOFF'].includes(c.kind)
          && !(c.task_id && tasksWithDedicatedErrRow.has(c.task_id))
          && (
            ['ok+err', 'needs-data', 'perm-denied', 'blocked'].includes(c.check_status)
            || ['failed', 'blocked'].includes(c.task_status)
            || /^(rc=|fail:|timeout)/i.test(c.check_status || '')
          )
        );

      if (shouldExplainError && primaryPtr && !cachedPtr) {
        cachedPtr = ensureArtifactCachedForError(primaryPtr, c.ws || '');
      }
      const errExplainHtml = shouldExplainError
        ? renderErrorExplanationHtml(
            {
              ...c,
              isLoadingPtr: Boolean(cachedPtr && cachedPtr.loading)
            },
            cachedPtr && !cachedPtr.loading ? cachedPtr.text : ''
          )
        : '';

      return `
        <div class="msg-item kind-${esc(c.kind)}" style="padding:7px 10px">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-family:var(--mono);font-size:11px">
              <span style="color:var(--fg-muted)">#${c._seqNum}</span>
              <span class="badge ${kindBadge}">${esc(c.kind)}</span>
              <span>
                <b style="color:var(--fg-bright)">@${esc(c.from)}</b>
                <span style="color:var(--fg-muted)">&rarr;</span>
                <b style="color:var(--fg-main)">@${esc(c.to)}</b>
              </span>
              ${c.task_id ? `<span class="badge badge-other" style="cursor:pointer" title="Open task ${esc(c.task_id)}" onclick="jumpToTaskFromEdge('${esc(c.task_id)}')">${esc(c.task_id)}${c.task_kind ? ' · ' + esc(c.task_kind) : ''}</span>` : ''}
              ${c.running ? '<span class="badge badge-blue">running</span>' : ''}
              ${chkHtml}
            </div>
            <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap">
              ${savedHtml}
              ${c.est_tokens ? `<span class="badge ${tokCls}">${c.est_tokens} tok</span>` : ''}
              ${c.delivery_ms > 0 ? `<span style="font-family:var(--mono);font-size:10px;color:var(--fg-muted)">${c.delivery_ms}ms</span>` : ''}
              ${rtHtml}
              ${c.ts ? `<span style="font-family:var(--mono);font-size:10.5px;color:var(--fg-muted)">${esc(fmtClock(c.ts))} (${esc(fmtAgo(c.ts))})</span>` : ''}
            </div>
          </div>
          ${showTaskSubtitle ? `<div style="font-size:11px;color:var(--fg-muted);margin-top:3px">Task: <span style="color:var(--fg-main)">${esc(c.task_title)}</span></div>` : ''}
          <div class="msg-wire">${esc(c.wire_text || c.summary)}</div>
          ${errExplainHtml}
          ${(ptrStr && ptrStr !== '-') ? `
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:5px">
              ${renderPtrChips(ptrStr, c.ws || '')}
              ${primaryPtr ? `<button type="button" class="btn btn-xs" onclick="toggleInlineEdgePtr('${esc(c.key)}','${esc(primaryPtr)}','${esc(c.ws||'')}')">${isInlineOpen ? '&#9652; Hide Preview' : '&#9662; Preview Artifact'}</button>` : ''}
            </div>
          ` : ''}
          ${(isInlineOpen && cachedPtr) ? `
            <div style="margin-top:6px">
              <div style="font-family:var(--mono);font-size:10.5px;color:var(--agy);margin-bottom:3px">${esc(cachedPtr.header)}</div>
              <div class="code-box" style="max-height:260px">${esc(cachedPtr.text)}</div>
            </div>
          ` : ''}
        </div>
      `;
    }).join('');

    const promptJumpPeers = agg.isUserInspector
      ? (agg.agentTargets || []).slice(0, 4)
      : (agg.from === 'user' && agg.to !== 'user' ? [agg.to] : (agg.to === 'user' && agg.from !== 'user' ? [agg.from] : []));
    const promptJumpBtnsHtml = promptJumpPeers.map(pid =>
      `<button type="button" class="btn btn-xs btn-primary" onclick="promptAgentFromInspector('${esc(pid)}')" title="Open @${esc(pid)} Transcript &amp; Prompt Input">&#9000; Prompt @${esc(pid)}</button>`
    ).join(' ');

    body.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 9px;background:#15181d;border:1px solid var(--border);border-radius:5px">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-family:var(--mono);font-size:11px">
          <span style="color:var(--fg-bright);font-weight:700">@${esc(agg.from)} ${dirSym} @${esc(agg.to)}</span>
          <span class="badge badge-other">${agg.fwdCount || 0} &rarr; &middot; ${agg.revCount || 0} &larr;</span>
          ${agg.totalTokens ? `<span class="badge badge-neutral-ok">${agg.totalTokens} total wire tok</span>` : ''}
          ${taskFilterChips}
        </div>
        <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap">
          ${promptJumpBtnsHtml}
          <button type="button" class="btn btn-xs" onclick="toggleEdgeCommSort()" title="Toggle chronological vs newest-first order">
            ${EDGE_COMM_NEWEST_FIRST ? '&darr; Newest first' : '&uarr; Chronological'}
          </button>
        </div>
      </div>
      <div style="display:flex;flex-direction:column;gap:6px">${rowsHtml}</div>
    `;
    return;
  }

  if (CURRENT_MODAL_TAB === 'pointer') {
    const p = CURRENT_PTR_DATA || {};
    const ptrLoading = p.text === 'Reading pointer slice...';
    const errExplainHtml = CURRENT_ERROR_CTX
      ? renderErrorExplanationHtml({...CURRENT_ERROR_CTX, isLoadingPtr: ptrLoading}, ptrLoading ? '' : (p.text || ''))
      : '';
    body.innerHTML = `
      ${errExplainHtml}
      ${p.header ? `<div style="font-family:var(--mono);font-size:11px;color:var(--agy);font-weight:600">${esc(p.header)}</div>` : ''}
      <div class="code-box" style="max-height:none;flex:1">${esc(p.text || 'No pointer content.')}</div>
    `;
    return;
  }

  if (CURRENT_MODAL_TAB === 'transcript') {
    const turns = d.recent_turns || [];
    const finalAns = d.final_response || '';
    const w = d.worker || null;
    let sessionErrCtx = null;
    if (w) {
      sessionErrCtx = {
        worker: w,
        worker_id: w.worker_id || '',
        task_id: w.task_id || '',
        from: w.peer_id || ''
      };
    } else if (CURRENT_ERROR_CTX && (CURRENT_ERROR_CTX.task_id || CURRENT_ERROR_CTX.worker_id)) {
      sessionErrCtx = CURRENT_ERROR_CTX;
    } else if (CURRENT_ERROR_CTX && CURRENT_ERROR_CTX.peer_id && STATE) {
      const latestPeerTask = (STATE.tasks || []).find(t => t.assignee_peer === CURRENT_ERROR_CTX.peer_id);
      if (latestPeerTask) {
        sessionErrCtx = {
          task_id: latestPeerTask.task_id,
          task_status: latestPeerTask.status,
          check_status: latestPeerTask.check_status,
          verdict: latestPeerTask.verdict,
          from: latestPeerTask.assignee_peer,
          to: latestPeerTask.creator_peer
        };
      }
    }
    const transcriptErrHtml = sessionErrCtx ? renderErrorExplanationHtml(sessionErrCtx, finalAns) : '';
    const activePrompts = d.active_user_prompts || [];
    const peerHandle = d.peer_id || (CURRENT_SESSION_TARGET && CURRENT_SESSION_TARGET.peerId) || '';
    const liveAct = (peerHandle && STATE && STATE.agent_activities && STATE.agent_activities[peerHandle]) || {};
    const snapCard = peerHandle ? LAST_STATUS_SNAPSHOT_BY_PEER[peerHandle] : null;
    const snapBannerHtml = snapCard
      ? `<div class="turn-row" style="border-left:2.5px solid #5bc0de;background:rgba(91,192,222,0.09);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
           <div style="font-family:var(--mono);font-size:11px;color:#a8e5f7">
             <b>? LIVE STATUS @${esc(peerHandle)}</b> [${esc(snapCard.window_kind || 'peer')}/${esc(snapCard.status || 'idle')}] &middot; action: <b>${esc(snapCard.current_action || 'idle')}</b> &middot; ${(snapCard.total_tokens || 0).toLocaleString()} tok (${snapCard.cache_hit_pct || 0}% cache)
           </div>
           <span class="badge badge-other">awaiting mid-turn STATUS_REPLY</span>
         </div>`
      : '';
    const pendingBannerHtml = activePrompts.length
      ? `<div class="turn-row" style="border-left:2.5px solid #54a362;background:rgba(70,136,82,0.10);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
           <div style="font-family:var(--mono);font-size:11px;color:#98d4a3">
             <b>&#9203; @${esc(peerHandle || 'agent')}</b> is processing prompt <b>${esc(activePrompts[0].task_id)}</b>: &ldquo;${esc(String(activePrompts[0].title || '').slice(0, 90))}&rdquo;
           </div>
           ${liveAct.current_action ? `<span class="badge badge-other">&gt; ${esc(String(liveAct.current_action).slice(0, 65))}</span>` : ''}
         </div>`
      : '';
    const turnsHtml = turns.length
      ? turns.slice().reverse().map(t => {
          const isDeskPrompt = Boolean(t.via_desk && t.role === 'user');
          const isDeskResp = Boolean(t.via_desk && t.role === 'assistant');
          const rowCls = isDeskPrompt ? 'user user-desk' : (isDeskResp ? 'assistant assistant-desk' : esc(t.role));
          const extraBadges = [];
          if (t.kind === 'INTERRUPT') extraBadges.push('<span class="badge badge-red">INTERRUPT</span>');
          else if (t.kind === 'CONTEXT') extraBadges.push('<span class="badge badge-context">+ CONTEXT</span>');
          else if (t.kind === 'STATUS_REQ') extraBadges.push('<span class="badge badge-blue">STATUS QUESTION</span>');
          else if (isDeskPrompt) extraBadges.push('<span class="badge badge-user">USER PROMPT</span>');
          if (t.kind === 'STATUS_REPLY') extraBadges.push('<span class="badge badge-green">STATUS REPLY</span>');
          else if (isDeskResp) extraBadges.push(`<span class="badge badge-green">${esc(t.kind || 'RESPONSE')}</span>`);
          if (t.task_id && t.task_id !== '-') extraBadges.push(`<span class="badge badge-other">${esc(t.task_id)}</span>`);
          if (t.ptr && t.ptr !== '-') extraBadges.push(renderPtrChips(t.ptr, d.workspace || ''));
          return `
          <div class="turn-row ${rowCls}">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-family:var(--mono);font-size:10.5px;color:var(--fg-muted);margin-bottom:3px">
              <b>${esc(t.role.toUpperCase())}</b> ${t.step != null ? '#'+t.step : ''} &middot; ${esc(t.timestamp || '')}
              ${extraBadges.join(' ')}
            </div>
            <div style="white-space:pre-wrap;word-break:break-word;font-family:var(--mono);font-size:11.5px;line-height:1.45">${esc(t.text)}</div>
          </div>
        `;
        }).join('')
      : '<div class="empty-hint">No transcript turns recorded for this handle yet. Use the prompt box below to send a message!</div>';

    body.innerHTML = `
      ${transcriptErrHtml}
      ${snapBannerHtml}
      ${pendingBannerHtml}
      <div>
        <div style="font-size:11px;font-weight:700;color:var(--agy);text-transform:uppercase;margin-bottom:5px">Final Response / Latest Verdict</div>
        <div class="final-answer-box">${esc(finalAns || '(No final assistant response yet — send a prompt below or check Background & Stream Log tab if running)')}</div>
      </div>
      <div>
        <div style="font-size:11px;font-weight:700;color:var(--fg-muted);text-transform:uppercase;margin:6px 0">Recent Transcript Slice (newest first)</div>
        <div style="display:flex;flex-direction:column;gap:6px">${turnsHtml}</div>
      </div>
    `;
    return;
  }

  if (CURRENT_MODAL_TAB === 'commands') {
    const cmds = (d.recent_commands || []).slice().reverse();
    body.innerHTML = cmds.length
      ? cmds.map(c => `
          <div class="turn-row">
            <span class="badge badge-agy">${esc(c.tool)}</span>
            <span style="font-family:var(--mono);font-size:11.5px;margin-left:6px;color:var(--fg-bright)">${esc(c.detail)}</span>
            <div style="font-family:var(--mono);font-size:10px;color:var(--fg-muted);margin-top:3px">${esc(c.timestamp || '')}</div>
          </div>
        `).join('')
      : '<div class="empty-hint">No tool/command executions found in transcript slice.</div>';
    return;
  }

  if (CURRENT_MODAL_TAB === 'bgtasks') {
    const bgs = d.background_tasks || [];
    const wlog = d.worker_log || '';
    const w = d.worker;
    body.innerHTML = `
      ${w ? `<div class="kv-card"><div class="kv-label">Delegated Worker ${esc(w.worker_id)}</div><div class="kv-val">${esc(w.vendor)} &middot; status=${esc(w.status)} &middot; pid=${w.pid || '-'} &middot; rc=${w.exit_code != null ? w.exit_code : 'running'}</div></div>` : ''}
      ${wlog ? `<div style="font-size:11px;color:var(--fg-muted);font-weight:600">LIVE WORKER STREAM LOG</div><div class="code-box">${esc(wlog)}</div>` : ''}
      <div style="font-size:11px;color:var(--fg-muted);font-weight:600">BACKGROUND TASKS &amp; SUBAGENTS (${bgs.length})</div>
      ${bgs.length ? bgs.map(b => `<div class="turn-row"><span class="badge badge-other">${esc(b.kind)}</span> <span style="font-family:var(--mono)">${esc(b.detail)}</span></div>`).join('') : '<div class="empty-hint">No background tasks spawned inside transcript.</div>'}
    `;
    return;
  }

  if (CURRENT_MODAL_TAB === 'resources') {
    const res = d.resources || {};
    const files = d.touched_files || [];
    body.innerHTML = `
      <div class="kv-grid">
        <div class="kv-card"><div class="kv-label">Process Status</div><div class="kv-val">${res.alive ? 'LIVE (PID '+res.pid+')' : 'IDLE / OFFLINE'}</div></div>
        <div class="kv-card"><div class="kv-label">RSS Memory / CPU</div><div class="kv-val">${res.rss_mb || 0} MB &middot; ${res.cpu_s || 0}s</div></div>
        <div class="kv-card"><div class="kv-label">Canonical Input Tokens</div><div class="kv-val">${(d.canonical_input_tokens || 0).toLocaleString()} (${d.cache_hit_pct || 0}% cache)</div></div>
        <div class="kv-card"><div class="kv-label">Output Tokens / Main Model</div><div class="kv-val">${(d.output_tokens || 0).toLocaleString()} &middot; ${esc(d.main_model || d.model || '-')}</div></div>
      </div>
      <div style="font-size:11px;color:var(--fg-muted);font-weight:600;margin-top:6px">TOUCHED FILES (${files.length})</div>
      ${files.length ? files.map(f => `<div class="turn-row" style="cursor:pointer" onclick="previewPointer('${esc(f)}#L1-80','',true)"><span class="badge badge-ptr">PTR</span> <span style="font-family:var(--mono)">${esc(f)}</span></div>`).join('') : '<div class="empty-hint">Read-only session (0 files modified).</div>'}
    `;
  }
}

async function previewPointer(ptr, ws, keepSessionTabs, customLabel, keepEdgeCommTab, keepErrorCtx) {
  if (!keepErrorCtx) CURRENT_ERROR_CTX = null;
  if (!keepSessionTabs) CURRENT_SESSION_TARGET = null;
  openBottomDock();
  const preserveEdge = keepEdgeCommTab != null ? Boolean(keepEdgeCommTab) : Boolean(CURRENT_EDGE_AGG_DATA && !keepSessionTabs);
  setSessionTabsVisible(Boolean(keepSessionTabs), true, preserveEdge);
  if (!keepSessionTabs && !preserveEdge) {
    document.getElementById('smTitle').textContent = customLabel || ptr;
    document.getElementById('smBadges').innerHTML = '<span class="badge badge-ptr">PTR</span>';
  } else if (customLabel) {
    document.getElementById('smTitle').textContent = customLabel;
  }
  CURRENT_PTR_DATA = {header: ptr, text: 'Reading pointer slice...'};
  CURRENT_MODAL_TAB = 'pointer';
  updateModalTabButtons();
  renderSessionModalTab();
  syncTranscriptPromptBar();

  const qs = new URLSearchParams({ptr, workspace: ws || document.getElementById('wsFilter').value || ''});
  const r = await fetch('/api/pointer?' + qs.toString());
  const d = await r.json();
  CURRENT_PTR_DATA = {
    header: d.ok ? `${d.path} (Lines ${d.start_line}-${d.end_line} of ${d.total_lines})` : ptr,
    text: d.ok ? d.content : `Error reading pointer: ${d.error} (${d.path || ptr})`
  };
  if (CURRENT_MODAL_TAB === 'pointer') renderSessionModalTab();
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove('open');
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    ['delegateModal', 'defaultsModal'].forEach(closeModal);
    closeBottomDock();
  } else if (!['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) {
    if (e.key === 'r' || e.key === 'R') refreshState();
    if (e.key === 'f' || e.key === 'F') setViewMode(VIEW_MODE === 'flowchart' ? 'workbench' : 'flowchart');
    if (e.key === 's' || e.key === 'S') setViewMode(VIEW_MODE === 'sequence' ? 'workbench' : 'sequence');
    if (e.key === 'w' || e.key === 'W') setViewMode('workbench');
  }
});

window.addEventListener('resize', () => {
  if (STATE && (VIEW_MODE === 'flowchart' || VIEW_MODE === 'split')) {
    renderFlowchartAndSequence(STATE);
  }
});

refreshState();
setInterval(refreshState, 2500);
</script>
</body>
</html>
"""

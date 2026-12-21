"""Zero-dependency OS desktop notifier (`notify-send` / webhook) with anti-spam deduplication."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from typing import Dict, Tuple

_RECENT_ALERTS: Dict[str, float] = {}
_DEDUPE_WINDOW_S = 15.0


def notifications_enabled() -> bool:
    val = os.environ.get("AGENT_DESK_NOTIFY", "1").strip().lower()
    if val in ("0", "false", "no", "off"):
        return False
    # Suppress OS popups during automated unit tests in /tmp unless explicitly forced
    home = os.environ.get("AGENT_DESK_HOME", "")
    if home.startswith("/tmp/agent_desk_test_") and val != "force":
        return False
    return True


def notify_action_needed(
    *,
    title: str,
    body: str,
    urgency: str = "normal",
    dedupe_key: str = "",
    dashboard_url: str = "",
    event: str = "action_needed",
) -> Tuple[bool, str]:
    """Send a non-blocking OS desktop notification (and optional webhook) for agent events."""
    if not notifications_enabled():
        return False, "disabled"

    now = time.time()
    key = dedupe_key or f"{event}:{title}:{body}"
    last = _RECENT_ALERTS.get(key, 0.0)
    if (now - last) < _DEDUPE_WINDOW_S:
        return False, "deduped"
    _RECENT_ALERTS[key] = now
    if len(_RECENT_ALERTS) > 128:
        _RECENT_ALERTS.clear()

    full_body = f"{body}\n{dashboard_url}".strip() if dashboard_url else body
    sent_via = []

    notify_bin = shutil.which("notify-send")
    if notify_bin and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DBUS_SESSION_BUS_ADDRESS")):
        urg = urgency if urgency in ("low", "normal", "critical") else "normal"
        try:
            subprocess.Popen(
                [
                    notify_bin,
                    "-a",
                    "Agent Desk",
                    "-u",
                    urg,
                    "-t",
                    "12000" if urg == "critical" else "7000",
                    f"Agent Desk · {title}",
                    full_body[:260],
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            ).returncode = 0
            sent_via.append("notify-send")
        except Exception:
            pass
    elif platform.system() == "Darwin":
        osascript_bin = shutil.which("osascript")
        if osascript_bin:
            safe_title = f"Agent Desk · {title}".replace("\\", "\\\\").replace('"', '\\"')
            safe_body = full_body[:260].replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
            try:
                subprocess.Popen(
                    [osascript_bin, "-e", f'display notification "{safe_body}" with title "{safe_title}"'],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                ).returncode = 0
                sent_via.append("osascript")
            except Exception:
                pass

    webhook = os.environ.get("AGENT_DESK_WEBHOOK_URL", "").strip()
    if webhook:
        try:
            payload = json.dumps(
                {
                    "event": event,
                    "title": f"Agent Desk · {title}",
                    "text": full_body,
                    "urgency": urgency,
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                webhook,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            host = (urllib.parse.urlparse(webhook).hostname or "").lower()
            if host in ("127.0.0.1", "localhost", "::1"):
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                opener.open(req, timeout=2.5).close()
            else:
                urllib.request.urlopen(req, timeout=2.5).close()
            sent_via.append("webhook")
        except Exception:
            pass

    return (len(sent_via) > 0), (",".join(sent_via) or "no-display")


def notify_agent_event(
    *,
    event: str,
    peer_id: str,
    summary: str,
    task_id: str = "-",
    ptr: str = "-",
    dashboard_url: str = "",
    urgency: str = "",
) -> Tuple[bool, str]:
    """Send a standardized notification when any agent reports work done or input required."""
    norm = (event or "done").strip().lower()
    is_input = norm in ("input", "needs_input", "needs_user", "question")
    eff_event = "input" if is_input else "done"
    eff_urg = urgency if urgency in ("low", "normal", "critical") else ("critical" if is_input else "normal")
    tid_tag = f" ({task_id})" if task_id and task_id != "-" else ""
    title = f"{'Input Required' if is_input else 'Work Done'}{tid_tag} · @{peer_id}"
    body_parts = [f"@{peer_id}: {summary.strip()}"]
    if ptr and ptr != "-":
        body_parts.append(f"PTR: {ptr}")
    body = " | ".join(body_parts)
    dedupe_key = f"agent:{eff_event}:{peer_id}:{task_id}:{summary.strip()[:80]}"
    return notify_action_needed(
        title=title,
        body=body,
        urgency=eff_urg,
        dedupe_key=dedupe_key,
        dashboard_url=dashboard_url,
        event=eff_event,
    )

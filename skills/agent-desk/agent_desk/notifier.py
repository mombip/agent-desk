"""Zero-dependency OS desktop notifier (`notify-send` / webhook) with anti-spam deduplication."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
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
) -> Tuple[bool, str]:
    """Send a non-blocking Linux desktop notification (and optional webhook) when human action is needed."""
    if not notifications_enabled():
        return False, "disabled"

    now = time.time()
    key = dedupe_key or f"{title}:{body}"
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

    webhook = os.environ.get("AGENT_DESK_WEBHOOK_URL", "").strip()
    if webhook:
        try:
            payload = json.dumps(
                {"title": f"Agent Desk · {title}", "text": full_body, "urgency": urgency}
            ).encode("utf-8")
            req = urllib.request.Request(
                webhook,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=2.5).close()
            sent_via.append("webhook")
        except Exception:
            pass

    return (len(sent_via) > 0), (",".join(sent_via) or "no-display")

"""Compact <=40-token / <=300-char wire protocol with pleasantry stripping & pointer auto-spill."""

from __future__ import annotations

import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

MAX_WIRE_CHARS = 160
MAX_INLINE_MSG_CHARS = 140
TARGET_MAX_TOKENS = 40

VALID_KINDS = {
    "DISPATCH",      # Sync point 1: assign task / review / research
    "PROMPT",        # Human user prompt sent directly to an agent
    "CONTEXT",       # Non-disruptive additional context amending a previous message or active task
    "STATUS_REQ",    # Mid-turn or live status check question to an agent
    "STATUS_REPLY",  # Concise 1-line live status reply from a working agent
    "INTERRUPT",     # Urgent mid-turn steer/redirect or abort signal
    "CONTRACT",      # Sync point 2a: pin or update shared contract/spec
    "NEEDS_USER",    # Sync point 2b: human decision gate
    "BLOCKED",       # Sync point 2c: hard block on lease/conflict/zero-progress dependency
    "ERROR",         # Sync point 2d: worker error report to initiator (worker keeps going if possible)
    "NEED_DATA",     # Sync point 2e: worker asks initiator to prepare extra files/diffs/context
    "VERDICT",       # Sync point 3a: critique / review / hole-hunt conclusion
    "DONE",          # Sync point 3b: task finished with pointer + diff/test stat
    "RESPONSE",      # Agent response back to a human user prompt
    "QUESTION",      # Batched numbered question(s)
    "ANSWER",        # Direct answer to QUESTION, NEED_DATA, or NEEDS_USER
    "HANDOFF",       # Explicit artifact pointer handoff
}

STATE_CHANGE_KINDS = {
    "DISPATCH",
    "PROMPT",
    "CONTEXT",
    "STATUS_REQ",
    "STATUS_REPLY",
    "INTERRUPT",
    "CONTRACT",
    "NEEDS_USER",
    "BLOCKED",
    "ERROR",
    "NEED_DATA",
    "VERDICT",
    "DONE",
    "RESPONSE",
    "HANDOFF",
}

VALID_TASK_KINDS = {
    "research",
    "critique",
    "hole_hunt",
    "ideate",
    "code_review",
    "implement",
}

EMPTY_ACK_PATTERNS = re.compile(
    r"^\s*((ok|okay|ack|acknowledged|got it|will do|thanks|thank you|thx|roger|copy|understood|sounds good|on it|sure|yes|yep)[,!?.:\s]*)+$",
    re.IGNORECASE,
)

PLEASANTRY_PREFIXES = [
    re.compile(r"^(hi|hello|hey|dear)\s+[@\w-]+[!,.:;\s]+", re.IGNORECASE),
    re.compile(
        r"^(sure|certainly|of course|great|awesome|thanks[^,.!]*|thank you[^,.!]*)[!,.:;\s]+",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(i will now|i'll now|i am going to|let me|i have just|i just wanted to let you know that)\s+",
        re.IGNORECASE,
    ),
]


def _compact_ptr(ptr: str) -> str:
    if not ptr or ptr == "-":
        return "-"
    home = os.path.expanduser("~").rstrip("/\\")
    home_posix = home.replace("\\", "/")
    parts = []
    for item in ptr.split(","):
        s = item.strip()
        s_posix = s.replace("\\", "/")
        if home_posix and s_posix.startswith(home_posix + "/"):
            s = "~" + s_posix[len(home_posix) :]
        parts.append(s)
    return ",".join(parts)


def est_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4.0))


def strip_pleasantries(text: str) -> str:
    cleaned = " ".join((text or "").strip().split())
    for rx in PLEASANTRY_PREFIXES:
        cleaned = rx.sub("", cleaned).strip()
    return cleaned


@dataclass
class PackedMessage:
    kind: str
    task_id: str
    ptr: str
    check_badge: str
    summary: str
    wire_text: str
    raw_chars: int
    wire_chars: int
    tokens: int
    saved_tokens: int
    spilled_path: Optional[str]
    is_state_change: bool


class ProtocolError(ValueError):
    """Raised when a message violates zero-ack or protocol rules."""


def pack_message(
    *,
    kind: str,
    summary: str,
    task_id: str = "-",
    ptr: str = "-",
    check_badge: str = "-",
    artifacts_dir: Optional[Path] = None,
    sender: str = "peer",
    allow_spill: bool = True,
) -> PackedMessage:
    norm_kind = (kind or "HANDOFF").strip().upper()
    if norm_kind not in VALID_KINDS:
        raise ProtocolError(
            f"Invalid KIND '{kind}'. Allowed: {', '.join(sorted(VALID_KINDS))}"
        )

    raw_text = (summary or "").strip()
    raw_chars = len(raw_text)
    is_human_turn = (
        norm_kind in ("PROMPT", "CONTEXT", "RESPONSE", "STATUS_REQ", "STATUS_REPLY", "INTERRUPT")
        or sender.lstrip("@") in ("user", "human")
    )

    if not is_human_turn and EMPTY_ACK_PATTERNS.match(raw_text) and ptr in ("", "-"):
        raise ProtocolError(
            "ERR_EMPTY_ACK: Empty acknowledgements waste tokens. Only emit messages on state changes."
        )

    cleaned = " ".join(raw_text.split()) if is_human_turn else strip_pleasantries(raw_text)
    if not cleaned and ptr not in ("", "-"):
        cleaned = "see ptr"
    elif not cleaned:
        raise ProtocolError("ERR_EMPTY_MSG: Message summary cannot be empty.")

    spilled_path: Optional[str] = None
    final_ptr = (ptr or "-").strip() or "-"
    task_ref = (task_id or "-").strip() or "-"
    chk_ref = (check_badge or "-").strip() or "-"

    # Detect multi-line code/diff blocks or over-budget prose -> auto-spill to artifact file
    needs_spill = (
        len(cleaned) > MAX_INLINE_MSG_CHARS
        or "```" in raw_text
        or raw_text.count("\n") >= 4
    )

    if needs_spill and allow_spill and artifacts_dir is not None:
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        safe_sender = re.sub(r"[^a-zA-Z0-9_.-]", "_", sender)[:24]
        safe_task = re.sub(r"[^a-zA-Z0-9_.-]", "_", task_ref)[:24]
        fname = f"{stamp}-{safe_task}-{safe_sender}-{os.getpid()}.md"
        fpath = artifacts_dir / fname
        fpath.write_text(
            f"# {norm_kind} ({task_ref}) from @{sender}\n\n"
            f"- Timestamp: {time.strftime('%Y-%m-%dT%H:%M:%S%z')}\n"
            f"- Original Pointer: `{final_ptr}`\n"
            f"- Check: `{chk_ref}`\n\n"
            f"## Full Payload\n\n{raw_text}\n",
            encoding="utf-8",
        )
        spilled_path = str(fpath)
        if final_ptr == "-":
            final_ptr = spilled_path
        else:
            final_ptr = f"{final_ptr},{spilled_path}"

    final_ptr = _compact_ptr(final_ptr)
    # Fit wire envelope strictly within MAX_WIRE_CHARS (<=160 chars = <=40 tokens)
    prefix = f"KIND:{norm_kind} | TASK:{task_ref} | PTR:{final_ptr} | CHECK:{chk_ref} | MSG:"
    budget = max(20, MAX_WIRE_CHARS - len(prefix))
    short_msg = cleaned.replace("|", "/")
    if len(short_msg) > budget:
        short_msg = short_msg[: budget - 3].rstrip() + "..."

    wire = f"{prefix}{short_msg}"
    if len(wire) > MAX_WIRE_CHARS:
        wire = wire[: MAX_WIRE_CHARS - 3] + "..."

    wire_toks = est_tokens(wire)
    raw_toks = est_tokens(raw_text) + 10
    saved = max(0, raw_toks - wire_toks) if spilled_path or raw_chars > len(short_msg) else 0

    return PackedMessage(
        kind=norm_kind,
        task_id=task_ref,
        ptr=final_ptr,
        check_badge=chk_ref,
        summary=cleaned[:MAX_INLINE_MSG_CHARS],
        wire_text=wire,
        raw_chars=raw_chars,
        wire_chars=len(wire),
        tokens=wire_toks,
        saved_tokens=saved,
        spilled_path=spilled_path,
        is_state_change=(norm_kind in STATE_CHANGE_KINDS),
    )


def parse_wire(wire_text: str) -> Dict[str, str]:
    """Parse a compact wire line back into structured fields."""
    out: Dict[str, str] = {}
    for part in (wire_text or "").split(" | "):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().upper()] = v.strip()
    return out


def parse_pointer(ptr: str) -> Tuple[str, Optional[int], Optional[int]]:
    """Parse `path/to/file.py#L10-40` or `path/to/file.py:10-40` into `(path, start, end)`."""
    clean = (ptr or "").strip()
    if "," in clean:
        clean = clean.split(",")[0].strip()
    m = re.match(r"^(.+?)(?:#L?|:)(\d+)(?:-L?(\d+))?$", clean)
    if not m:
        return clean, None, None
    path = m.group(1)
    start = int(m.group(2))
    end = int(m.group(3)) if m.group(3) else start + 40
    return path, start, end

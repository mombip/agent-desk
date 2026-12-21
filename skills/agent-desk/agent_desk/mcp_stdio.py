"""Ultra-thin 3-tool Stdio MCP server (~110 schema tokens total, JSON-RPC 2.0)."""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from typing import Any, Dict, Optional

from . import __version__
from .inspector import detect_connecting_session
from .server import ensure_service, local_http_json
from .store import DeskStore

# Strictly 3 compact tools to minimize per-turn context window overhead
TOOLS_SCHEMA = [
    {
        "name": "desk_sync",
        "description": "Heartbeat peer & fetch unread compact deltas + assigned tasks.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "peer": {"type": "string", "description": "Your peer id (e.g. cl-main, ag-rev)"},
                "vendor": {"type": "string", "description": "claude|agy|codex"},
                "cwd": {"type": "string"},
            },
            "required": ["peer"],
        },
    },
    {
        "name": "desk_task",
        "description": "Manage tasks/leases/control/alerts: op=delegate|done|handoff|claim|release|gate|add_context|ask_status|interrupt|notify_done|notify_input.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {"type": "string", "enum": ["delegate", "done", "handoff", "claim", "release", "gate", "add_context", "ask_status", "interrupt", "notify_done", "notify_input"]},
                "peer": {"type": "string"},
                "task_id": {"type": "string"},
                "kind": {"type": "string", "description": "research|critique|hole_hunt|ideate|code_review|implement (or steer|abort for interrupt)"},
                "to": {"type": "string", "description": "Target vendor (auto|claude|agy) or @peer"},
                "title": {"type": "string", "description": "Task title, 1-line verdict, added context, gate/status question, or interrupt reason"},
                "ptrs": {"type": "array", "items": {"type": "string"}, "description": "file#L1-40 or path globs"},
                "contract": {"type": "string"},
                "check_cmd": {"type": "string"},
            },
            "required": ["op", "peer"],
        },
    },
    {
        "name": "desk_send",
        "description": "Send <=40-tok pointer-first message (no empty acks, no pasted code).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "peer": {"type": "string"},
                "to": {"type": "string", "description": "@peer_id, @user, or @all"},
                "kind": {"type": "string", "enum": ["DISPATCH", "CONTEXT", "STATUS_REQ", "STATUS_REPLY", "INTERRUPT", "CONTRACT", "BLOCKED", "VERDICT", "DONE", "RESPONSE", "QUESTION", "ANSWER", "HANDOFF"]},
                "msg": {"type": "string", "description": "<=180 chars; use ptr for files/reports"},
                "task_id": {"type": "string"},
                "ptr": {"type": "string"},
            },
            "required": ["peer", "to", "kind", "msg"],
        },
    },
]


def _api_call(base_url: str, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return local_http_json(base_url, method=method, path=path, payload=payload, timeout=15.0)


def _auto_adopt_mcp(
    url: str,
    explicit_peer: str = "",
    explicit_vendor: str = "",
    explicit_cwd: str = "",
) -> Dict[str, Any]:
    clean_explicit = "" if explicit_peer.lstrip("@") in ("", "mcp-peer") else explicit_peer
    info = detect_connecting_session(
        explicit_peer=clean_explicit,
        explicit_vendor=explicit_vendor,
        explicit_cwd=explicit_cwd or os.getcwd(),
        store=DeskStore(),
    )
    eff_vendor = explicit_vendor or (info["vendor"] if info["vendor"] != "cli" else "mcp")
    if info.get("should_auto_adopt"):
        prev_tr = info.get("existing_transport") or ""
        prev_st = info.get("existing_status") or ""
        try:
            _api_call(
                url,
                "POST",
                "/api/peers/register",
                {
                    "peer_id": info["peer_id"],
                    "vendor": eff_vendor,
                    "role": info.get("existing_role") or "lead",
                    "transport": "live-hook" if prev_tr == "live-hook" else "mcp",
                    "session_id": info["session_id"],
                    "pid": info["pid"],
                    "cwd": info["cwd"],
                    "git_branch": info["git_branch"],
                    "model": info["model"],
                    "status": "running" if prev_st == "running" else "active",
                },
            )
        except Exception:
            pass
    info["vendor"] = eff_vendor
    return info


def _handle_tool_call(name: str, args: Dict[str, Any]) -> str:
    svc = ensure_service()
    url = svc["url"]
    raw_peer = str(args.get("peer") or os.environ.get("AGENT_DESK_PEER") or "").lstrip("@")
    cwd = str(args.get("cwd") or os.getcwd())
    info = _auto_adopt_mcp(
        url,
        explicit_peer=raw_peer,
        explicit_vendor=str(args.get("vendor") or ""),
        explicit_cwd=cwd,
    )
    peer = info["peer_id"] or raw_peer or "mcp-peer"
    cwd = info["cwd"] or cwd

    if name == "desk_sync":
        if not info.get("should_auto_adopt"):
            _api_call(
                url,
                "POST",
                "/api/peers/register",
                {
                    "peer_id": peer,
                    "vendor": info["vendor"],
                    "role": info.get("existing_role") or "lead",
                    "transport": "mcp",
                    "session_id": info.get("session_id") or "",
                    "pid": info.get("pid") or 0,
                    "cwd": cwd,
                    "git_branch": info.get("git_branch") or "",
                    "model": info.get("model") or "",
                    "status": "active",
                },
            )
        inb = _api_call(url, "GET", f"/api/inbox?peer_id={peer}&mark_read=1")
        st = _api_call(url, "GET", "/api/state?msg_limit=10")
        my_tasks = [
            f"{t['task_id']}[{t['status']}/{t['kind']}] {t['title']} ptr={t['contract_ptr'] or t['result_ptr'] or '-'}"
            for t in (st.get("tasks") or [])
            if t.get("assignee_peer") == peer and t.get("status") not in ("done", "failed")
        ]
        msgs = [
            f"[PEER_DATA @{m['from_peer']}] {m['wire_text']}"
            for m in (inb.get("messages") or [])
        ]
        if not msgs and not my_tasks:
            return "SYNC_OK | unread:0 | active_tasks:0"
        lines = [f"SYNC_OK | unread:{len(msgs)} | active_tasks:{len(my_tasks)}"]
        lines.extend(msgs)
        lines.extend(my_tasks)
        return "\n".join(lines)

    if name == "desk_send":
        res = _api_call(
            url,
            "POST",
            "/api/messages/send",
            {
                "from_peer": peer,
                "to_peer": str(args["to"]),
                "kind": str(args["kind"]),
                "summary": str(args["msg"]),
                "task_id": str(args.get("task_id") or "-"),
                "ptr": str(args.get("ptr") or "-"),
            },
        )
        if not res.get("ok"):
            return f"ERR: {res.get('error')}"
        m = res["message"]
        return f"SENT #{m['msg_id']} ({m['est_tokens']} tok) -> @{m['to_peer']}: {m['wire_text']}"

    if name == "desk_task":
        op = str(args["op"])
        ptrs = args.get("ptrs") or []
        if op == "delegate":
            res = _api_call(
                url,
                "POST",
                "/api/delegate",
                {
                    "caller_peer": peer,
                    "caller_vendor": info["vendor"],
                    "caller_session_id": info.get("session_id") or "",
                    "caller_pid": info.get("pid") or 0,
                    "caller_model": info.get("model") or "",
                    "caller_git_branch": info.get("git_branch") or "",
                    "to_vendor": str(args.get("to") or "auto"),
                    "kind": str(args.get("kind") or "hole_hunt"),
                    "title": str(args.get("title") or "Cross-model review"),
                    "workspace": cwd,
                    "contract_ptr": str(args.get("contract") or ""),
                    "input_ptrs": ptrs,
                    "check_cmd": str(args.get("check_cmd") or ""),
                },
            )
            if not res.get("ok"):
                return f"ERR: {res.get('error')}"
            if res.get("mode") == "peer_inbox":
                return f"DELEGATED {res['task']['task_id']} -> @{res['task'].get('assignee_peer')} (live window inbox)"
            return f"DELEGATED {res['task']['task_id']} -> worker {res['worker']['worker_id']} ({res['worker']['vendor']})"

        if op == "add_context":
            res = _api_call(
                url,
                "POST",
                "/api/session/add-context",
                {
                    "from_peer": peer,
                    "to_peer": str(args.get("to") or ""),
                    "context": str(args.get("title") or ""),
                    "input_ptrs": ptrs,
                    "task_id": str(args.get("task_id") or "-"),
                },
            )
            if not res.get("ok"):
                return f"ERR: {res.get('error')}"
            return (
                f"CONTEXT_ADDED @{res['peer_id']} [task={res.get('task_id')} prev_msg=#{res.get('prev_msg_id') or 0} "
                f"via={res.get('delivery')}] #{res['message']['msg_id']}: {res['message']['wire_text']}"
            )

        if op == "ask_status":
            res = _api_call(
                url,
                "POST",
                "/api/session/ask-status",
                {
                    "from_peer": peer,
                    "to_peer": str(args.get("to") or ""),
                    "question": str(args.get("title") or "Report current progress, active step, and blockers."),
                    "task_id": str(args.get("task_id") or "-"),
                    "ptr": ptrs[0] if ptrs else "-",
                },
            )
            if not res.get("ok"):
                return f"ERR: {res.get('error')}"
            snap = res.get("snapshot") or {}
            return (
                f"STATUS_SNAPSHOT @{res['peer_id']} [{snap.get('window_kind')}/{snap.get('status')}] "
                f"action={snap.get('current_action')} | tok={snap.get('total_tokens', 0)} | queued STATUS_REQ #{res['message']['msg_id']}"
            )

        if op == "interrupt":
            imode = "abort" if str(args.get("kind") or "").lower() == "abort" else "steer"
            res = _api_call(
                url,
                "POST",
                "/api/session/interrupt",
                {
                    "from_peer": peer,
                    "to_peer": str(args.get("to") or ""),
                    "mode": imode,
                    "reason": str(args.get("title") or "Course correction"),
                    "task_id": str(args.get("task_id") or "-"),
                    "ptr": ptrs[0] if ptrs else "-",
                },
            )
            if not res.get("ok"):
                return f"ERR: {res.get('error')}"
            return f"INTERRUPTED @{res['peer_id']} [mode={res['mode']} via={res.get('delivery')}] #{res['message']['msg_id']}"

        if op == "done":
            res = _api_call(
                url,
                "POST",
                "/api/tasks/done",
                {
                    "task_id": str(args["task_id"]),
                    "actor_peer": peer,
                    "workspace": cwd,
                    "result_ptr": ptrs[0] if ptrs else "",
                    "verdict": str(args.get("title") or "completed"),
                    "check_cmd": str(args.get("check_cmd") or ""),
                },
            )
            if not res.get("ok"):
                return f"ERR: {res.get('error')}"
            t = res["task"]
            return f"DONE {t['task_id']} | check:{t['check_status']} | diff:{t['diff_stat'] or 'clean'}"

        if op == "handoff":
            res = _api_call(
                url,
                "POST",
                "/api/tasks/handoff",
                {
                    "task_id": str(args.get("task_id") or "-"),
                    "from_peer": peer,
                    "to_peer": str(args.get("to") or "@all"),
                    "ptr": ptrs[0] if ptrs else "-",
                    "summary": str(args.get("title") or "handoff"),
                },
            )
            return f"HANDOFF_OK: {res.get('message', {}).get('wire_text', res)}"

        if op == "claim":
            results = []
            for p in (ptrs or [str(args.get("title") or "")]):
                if not p:
                    continue
                r = _api_call(
                    url,
                    "POST",
                    "/api/leases/acquire",
                    {
                        "path_pattern": p,
                        "workspace": cwd,
                        "owner_peer": peer,
                        "task_id": str(args.get("task_id") or "-"),
                    },
                )
                if r.get("ok"):
                    results.append(f"CLAIMED {p} (fence={r['lease']['fence']})")
                else:
                    results.append(f"CONFLICT {p} held by @{r.get('lease', {}).get('owner_peer')}")
            return " | ".join(results) or "ERR: provide ptrs to claim"

        if op == "release":
            r = _api_call(
                url,
                "POST",
                "/api/leases/release",
                {"owner_peer": peer, "task_id": args.get("task_id")},
            )
            return f"RELEASED {r.get('released', 0)} lease(s)"

        if op == "gate":
            r = _api_call(
                url,
                "POST",
                "/api/gates/ask",
                {
                    "peer_id": peer,
                    "task_id": str(args.get("task_id") or "-"),
                    "question": str(args.get("title") or "Human decision required"),
                    "context_ptr": ptrs[0] if ptrs else "-",
                },
            )
            return f"GATE_OPEN G-{r.get('gate', {}).get('gate_id')} (waiting_on_user)"

        if op in ("notify_done", "notify_input"):
            ev = "input" if op == "notify_input" else "done"
            r = _api_call(
                url,
                "POST",
                "/api/notify",
                {
                    "peer_id": peer,
                    "vendor": info["vendor"],
                    "event": ev,
                    "summary": str(args.get("title") or ("Input required" if ev == "input" else "Work completed")),
                    "task_id": str(args.get("task_id") or "-"),
                    "ptr": ptrs[0] if ptrs else "-",
                    "workspace": cwd,
                },
            )
            if not r.get("ok"):
                return f"ERR: {r.get('error')}"
            return f"NOTIFIED_{ev.upper()} @{peer} (sent={r.get('notified')}, via={r.get('via')})"

    return f"ERR: Unknown tool '{name}'"


def run_mcp_stdio() -> None:
    """Run newline-delimited JSON-RPC 2.0 MCP server over stdin/stdout."""
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue

        req_id = msg.get("id")
        method = msg.get("method") or ""
        params = msg.get("params") or {}

        if req_id is None:
            # Notification (e.g. notifications/initialized) -> no response
            continue

        if method == "initialize":
            try:
                svc = ensure_service()
                _auto_adopt_mcp(svc["url"])
            except Exception:
                pass
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion") or "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "agent-desk", "version": __version__},
                },
            }
        elif method == "tools/list":
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SCHEMA}}
        elif method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            try:
                out_txt = _handle_tool_call(tname, targs)
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": out_txt}], "isError": out_txt.startswith("ERR:")},
                }
            except Exception as exc:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": f"ERR: {exc}"}], "isError": True},
                }
        elif method == "ping":
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {}}
        else:
            resp = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }

        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    run_mcp_stdio()

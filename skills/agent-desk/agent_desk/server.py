"""Local HTTP/JSON daemon with atomic directory lock, dynamic port discovery, and human-only gate secret."""

from __future__ import annotations

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]
import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import __version__
from .inspector import (
    auto_adopt_connected_peers,
    build_initiator_groups,
    collect_agent_activities,
    detect_git_dirty_and_conflicts,
    discover_claude_ipc_messages,
    discover_local_sessions,
    extract_artifact_section,
    find_antigravity_transcript_with_surface,
    find_vendor_cli,
    get_model_catalog,
    inspect_session_detail,
    pid_alive,
    read_pointer_preview,
    resolve_initiator_aliases,
    sanitize_peer_handle,
    save_spawn_defaults,
)
from .notifier import notify_agent_event
from .protocol import ProtocolError
from .runner import (
    collect_script_summary,
    launch_detached_supervisor,
    list_reusable_workers,
    pick_opposite_vendor,
    prepare_user_prompt_spec,
    prepare_worker_spec,
    resolve_reusable_worker,
    spawn_delegated_worker,
    stop_worker,
)
from .store import DeskStore, get_home_dir

DEFAULT_BASE_PORT = 8795


class AtomicDirLock:
    """Cross-process atomic directory lock (`startup.lockdir`) with stale-PID recovery."""

    def __init__(self, lock_dir: Path, stale_after_s: float = 12.0) -> None:
        self.lock_dir = lock_dir
        self.owner_file = lock_dir / "owner.json"
        self.stale_after_s = stale_after_s
        self.acquired = False

    def try_acquire(self) -> bool:
        try:
            os.mkdir(self.lock_dir)
            self.owner_file.write_text(
                json.dumps({"pid": os.getpid(), "ts": time.time()}),
                encoding="utf-8",
            )
            self.acquired = True
            return True
        except FileExistsError:
            # Check if stale holder crashed
            try:
                meta = json.loads(self.owner_file.read_text(encoding="utf-8"))
                holder_pid = int(meta.get("pid") or 0)
                ts = float(meta.get("ts") or 0.0)
                if (not pid_alive(holder_pid)) or (time.time() - ts > self.stale_after_s):
                    self._force_break()
                    return self.try_acquire()
            except Exception:
                try:
                    st = self.lock_dir.stat()
                    if time.time() - st.st_mtime > self.stale_after_s:
                        self._force_break()
                        return self.try_acquire()
                except OSError:
                    pass
            return False

    def _force_break(self) -> None:
        try:
            if self.owner_file.exists():
                self.owner_file.unlink()
            os.rmdir(self.lock_dir)
        except OSError:
            pass

    def release(self) -> None:
        if not self.acquired:
            return
        self._force_break()
        self.acquired = False


def read_service_info(home_dir: Path) -> Optional[Dict[str, Any]]:
    sf = home_dir / "service.json"
    if not sf.exists():
        return None
    try:
        return json.loads(sf.read_text(encoding="utf-8"))
    except Exception:
        return None


_INPROC_START_LOCK = threading.Lock()


def local_http_json(
    url: str,
    method: str = "GET",
    path: str = "/",
    payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    """Direct 127.0.0.1 HTTP JSON helper (never routes localhost traffic to external HTTP proxies)."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = int(parsed.port or DEFAULT_BASE_PORT)
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        hdrs = dict(headers or {})
        if body is not None:
            hdrs["Content-Type"] = "application/json"
            hdrs["Content-Length"] = str(len(body))
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw) if raw.strip() else {"ok": resp.status < 400}
        except Exception:
            return {"ok": False, "error": f"HTTP {resp.status}: {raw[:300]}"}
    finally:
        conn.close()


def probe_health(url: str, timeout: float = 0.45) -> Optional[Dict[str, Any]]:
    try:
        data = local_http_json(url, "GET", "/api/health", timeout=timeout)
        if data.get("service") == "agent-desk":
            return data
    except Exception:
        pass
    return None


def ensure_service(home_dir: Optional[Path] = None, preferred_port: Optional[int] = None) -> Dict[str, Any]:
    """Return live service metadata, starting the background daemon once under an atomic dir lock if needed."""
    hdir = home_dir or get_home_dir()
    with _INPROC_START_LOCK:
        info = read_service_info(hdir)
        if info and info.get("url") and probe_health(info["url"]):
            return info

        lock = AtomicDirLock(hdir / "startup.lockdir")
        deadline = time.time() + 6.0
        while time.time() < deadline:
            info = read_service_info(hdir)
            if info and info.get("url") and probe_health(info["url"]):
                return info

            if lock.try_acquire():
                try:
                    info = read_service_info(hdir)
                    if info and info.get("url") and probe_health(info["url"]):
                        return info

                    pkg_root = str(Path(__file__).resolve().parent.parent)
                    port_arg = str(preferred_port or os.environ.get("AGENT_DESK_PORT") or DEFAULT_BASE_PORT)
                    log_file = hdir / "daemon.log"
                    env = os.environ.copy()
                    env["AGENT_DESK_HOME"] = str(hdir)
                    env["PYTHONPATH"] = pkg_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
                    with open(log_file, "a", encoding="utf-8") as lf:
                        popen_kw: Dict[str, Any] = {
                            "cwd": pkg_root,
                            "stdout": lf,
                            "stderr": subprocess.STDOUT,
                            "env": env,
                        }
                        if os.name == "nt":
                            base_flags = (
                                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                            )
                            breakaway_flag = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
                            try:
                                popen_kw["creationflags"] = base_flags | breakaway_flag
                                proc = subprocess.Popen(
                                    [sys.executable, "-m", "agent_desk.server", "--port", port_arg],
                                    **popen_kw,
                                )
                            except OSError:
                                popen_kw["creationflags"] = base_flags
                                proc = subprocess.Popen(
                                    [sys.executable, "-m", "agent_desk.server", "--port", port_arg],
                                    **popen_kw,
                                )
                        else:
                            popen_kw["start_new_session"] = True
                            proc = subprocess.Popen(
                                [sys.executable, "-m", "agent_desk.server", "--port", port_arg],
                                **popen_kw,
                            )
                        proc.returncode = 0  # Intentionally detached daemon; suppress Popen.__del__ warning

                    boot_deadline = time.time() + 4.5
                    while time.time() < boot_deadline:
                        info = read_service_info(hdir)
                        if info and info.get("url") and probe_health(info["url"], timeout=0.35):
                            return info
                        time.sleep(0.05)
                    raise RuntimeError(f"Agent Desk daemon did not become healthy; check {log_file}")
                finally:
                    lock.release()
            time.sleep(0.06)

    raise RuntimeError("Timed out waiting for Agent Desk startup lock")


def _bind_available_server(host: str, base_port: int, handler_cls) -> Tuple[ThreadingHTTPServer, int]:
    """Bind preferred base_port, scanning +30 ports, then falling back to OS ephemeral port 0."""
    candidates = list(range(base_port, base_port + 30)) + [0] if base_port > 0 else [0]
    last_err: Optional[Exception] = None
    for port in candidates:
        try:
            httpd = ThreadingHTTPServer((host, port), handler_cls)
            httpd.daemon_threads = True
            actual_port = int(httpd.server_address[1])
            return httpd, actual_port
        except OSError as exc:
            last_err = exc
            continue
    raise RuntimeError(f"Unable to bind localhost port: {last_err}")


def _get_or_create_ui_secret(home_dir: Path) -> str:
    sec_path = home_dir / "ui.secret"
    if sec_path.exists():
        try:
            val = sec_path.read_text(encoding="utf-8").strip()
            if len(val) >= 16:
                return val
        except Exception:
            pass
    val = secrets.token_urlsafe(24)
    fd = os.open(str(sec_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(val)
    return val


def build_handler(store: DeskStore, service_meta: Dict[str, Any], ui_secret: str):
    from .ui_html import FAVICON_ICO_BYTES, FAVICON_SVG, render_dashboard_html

    class DeskRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            return  # Quiet local daemon logs

        def _send_json(self, payload: Any, status: int = 200) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html: str, status: int = 200) -> None:
            raw = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(self, raw: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            body = self.rfile.read(length).decode("utf-8", errors="replace")
            return json.loads(body) if body.strip() else {}

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                html = render_dashboard_html(service_meta=service_meta, ui_secret=ui_secret)
                return self._send_html(html)

            if path == "/favicon.svg":
                return self._send_bytes(FAVICON_SVG.encode("utf-8"), "image/svg+xml; charset=utf-8")

            if path == "/favicon.ico":
                return self._send_bytes(FAVICON_ICO_BYTES, "image/x-icon")

            if path == "/api/health":
                return self._send_json(
                    {
                        "ok": True,
                        "service": "agent-desk",
                        "version": __version__,
                        **service_meta,
                    }
                )

            if path == "/api/state":
                store.expire_stale_gates()
                peers = store.list_peers()
                tasks = store.list_tasks()
                messages = store.list_messages(limit=int((qs.get("msg_limit") or ["80"])[0]))
                leases = store.list_leases()
                gates = store.list_gates()
                workers = store.list_workers(limit=25)
                discovered = discover_local_sessions(max_recent=16)
                peers = auto_adopt_connected_peers(store, peers, tasks, messages, discovered)
                claude_ipc_msgs, claude_ipc_peers = discover_claude_ipc_messages(peers, discovered)
                existing_pids = {p["peer_id"] for p in peers}
                view_peers = list(peers) + [p for p in claude_ipc_peers if p["peer_id"] not in existing_pids]
                msg_lim = int((qs.get("msg_limit") or ["80"])[0])
                view_messages = sorted(
                    list(messages) + list(claude_ipc_msgs),
                    key=lambda m: float(m.get("created_at") or 0.0),
                    reverse=True,
                )[: max(msg_lim, len(messages))]

                total_sess_tokens = sum(
                    int((s.get("tokens") or {}).get("total") or 0) for s in discovered
                )
                workspaces = (
                    [p.get("cwd", "") for p in view_peers]
                    + [t.get("workspace", "") for t in tasks]
                    + [s.get("cwd", "") for s in discovered]
                )
                git_radar = detect_git_dirty_and_conflicts(workspaces, leases)
                telemetry = store.compute_telemetry(session_tokens_total=total_sess_tokens)
                activities = collect_agent_activities(view_peers, workers, discovered)
                initiator_aliases = resolve_initiator_aliases(view_peers, tasks, discovered)
                initiator_groups = build_initiator_groups(
                    view_peers, tasks, view_messages, activities=activities, aliases=initiator_aliases
                )
                model_catalog = get_model_catalog(store.home_dir)
                reusable_workers = list_reusable_workers(store)

                return self._send_json(
                    {
                        "ok": True,
                        "service": service_meta,
                        "telemetry": telemetry,
                        "model_catalog": model_catalog,
                        "reusable_workers": reusable_workers,
                        "peers": view_peers,
                        "discovered_sessions": discovered,
                        "agent_activities": activities,
                        "initiator_aliases": initiator_aliases,
                        "initiator_groups": initiator_groups,
                        "tasks": tasks,
                        "messages": view_messages,
                        "claude_ipc_count": len(claude_ipc_msgs),
                        "leases": leases,
                        "gates": gates,
                        "workers": workers,
                        "git_radar": git_radar,
                    }
                )

            if path == "/api/session/inspect":
                sid = (qs.get("session_id") or [""])[0]
                vendor = (qs.get("vendor") or [""])[0]
                pid = int((qs.get("pid") or ["0"])[0] or 0)
                worker_id = (qs.get("worker_id") or [""])[0]
                peer_id = (qs.get("peer_id") or [""])[0].lstrip("@")

                all_peers = store.list_peers()
                all_workers = store.list_workers(limit=80)
                peer_rec = None
                if peer_id:
                    peer_rec = next((p for p in all_peers if p["peer_id"] == peer_id), None)
                if peer_rec is None and sid:
                    peer_rec = next((p for p in all_peers if p.get("session_id") == sid), None)
                if peer_rec is not None:
                    peer_id = peer_id or str(peer_rec["peer_id"])
                    sid = sid or str(peer_rec.get("session_id") or "")
                    vendor = vendor or str(peer_rec.get("vendor") or "")
                    pid = pid or int(peer_rec.get("pid") or 0)

                w = None
                if worker_id:
                    w = next((wk for wk in all_workers if wk["worker_id"] == worker_id), None)
                if w is None and peer_id:
                    w = next((wk for wk in all_workers if wk.get("peer_id") == peer_id), None)
                if w is None and sid:
                    w = next((wk for wk in all_workers if wk.get("session_ref") == sid), None)
                if w is not None and not peer_id:
                    peer_id = str(w.get("peer_id") or "")
                if w is not None and not sid and w.get("session_ref"):
                    sid = str(w["session_ref"])
                if w is not None and not vendor and w.get("vendor"):
                    vendor = str(w["vendor"])

                detail = inspect_session_detail(sid, vendor=vendor, pid=pid) if (sid or pid or vendor) else {}
                if w is not None:
                    detail["worker"] = w
                    lp = Path(w["log_path"]) if w.get("log_path") else None
                    ap = Path(w["artifact_path"]) if w.get("artifact_path") else None
                    if lp and lp.exists():
                        detail["worker_log"] = lp.read_text(encoding="utf-8", errors="replace")[-6000:]
                    if ap and ap.exists():
                        art_txt = ap.read_text(encoding="utf-8", errors="replace")
                        if "## Agent Response" in art_txt:
                            detail["final_response"] = art_txt.split("## Agent Response", 1)[1].strip()[:5000]
                        else:
                            detail["final_response"] = art_txt[:5000]
                    if w.get("pid"):
                        from .inspector import read_proc_resources
                        detail["resources"] = read_proc_resources(int(w["pid"]))

                ws_ctx = str((peer_rec or {}).get("cwd") or (w or {}).get("cwd") or detail.get("cwd") or "")
                detail["peer_id"] = peer_id
                detail["workspace"] = ws_ctx

                # Merge direct User <-> Agent prompt/response turns from Agent Desk board
                user_interactions = []
                active_prompts = []
                if peer_id:
                    all_tasks = store.list_tasks()
                    active_prompts = [
                        t for t in all_tasks
                        if t.get("assignee_peer") == peer_id
                        and t.get("creator_peer") in ("user", "human", "desk-ui")
                        and t.get("status") in ("running", "queued")
                    ]
                    raw_msgs = list(reversed(store.list_messages(limit=140)))
                    existing_turns = list(detail.get("recent_turns") or [])
                    for m in raw_msgs:
                        fp = str(m.get("from_peer") or "").lstrip("@")
                        tp_peer = str(m.get("to_peer") or "").lstrip("@")
                        if fp in ("user", "human", "desk-ui") and tp_peer == peer_id:
                            t_role = "user"
                            sec_name = "User Prompt"
                        elif fp == peer_id and tp_peer in ("user", "human", "desk-ui"):
                            t_role = "assistant"
                            sec_name = "Agent Response"
                        elif m.get("kind") in ("STATUS_REQ", "INTERRUPT", "CONTEXT") and tp_peer == peer_id:
                            t_role = "user"
                            sec_name = "Full Payload"
                        elif m.get("kind") == "STATUS_REPLY" and fp == peer_id:
                            t_role = "assistant"
                            sec_name = "Full Payload"
                        else:
                            continue
                        full_txt = extract_artifact_section(str(m.get("ptr") or ""), sec_name, workspace=ws_ctx)
                        if not full_txt:
                            full_txt = str(m.get("summary") or "").strip()
                        if not full_txt:
                            continue
                        ts_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(float(m.get("created_at") or time.time())))
                        ui_item = {
                            "role": t_role,
                            "timestamp": ts_iso,
                            "created_at": m.get("created_at") or 0,
                            "text": full_txt[:2400],
                            "kind": m.get("kind") or "",
                            "task_id": m.get("task_id") or "",
                            "msg_id": m.get("msg_id") or 0,
                            "ptr": m.get("ptr") or "-",
                            "via_desk": True,
                        }
                        user_interactions.append(ui_item)
                        probe = " ".join(full_txt.split())[:72]
                        already_in = any(
                            trn.get("role") == t_role and probe and probe in " ".join(str(trn.get("text") or "").split())
                            for trn in existing_turns
                        )
                        if not already_in:
                            existing_turns.append(ui_item)
                        if t_role == "assistant" and (
                            not detail.get("final_response")
                            or float(m.get("created_at") or 0) >= float(detail.get("updated_at") or 0) - 1.0
                        ):
                            detail["final_response"] = full_txt[:3200]
                    detail["recent_turns"] = existing_turns[-18:]

                worker_running = bool(
                    peer_id
                    and any(
                        wk.get("peer_id") == peer_id and wk.get("status") in ("running", "starting")
                        for wk in all_workers
                    )
                )
                eff_v = str(detail.get("vendor") or vendor or "").lower()
                surface = str(detail.get("surface") or "")
                has_custom = bool(w and w.get("vendor") == "custom")
                v_bin_key = "agy" if eff_v in ("antigravity", "agy", "gemini") else ("claude" if "claude" in eff_v else eff_v)
                if worker_running:
                    rec_delivery = "inbox"
                elif eff_v in ("antigravity", "agy") and sid and surface in ("antigravity", "antigravity-ide"):
                    rec_delivery = "inbox"
                elif has_custom or (v_bin_key and find_vendor_cli(v_bin_key)):
                    rec_delivery = "cli"
                else:
                    rec_delivery = "inbox"

                detail["user_interactions"] = user_interactions
                detail["active_user_prompts"] = active_prompts
                detail["is_running"] = bool(worker_running or active_prompts)
                detail["recommended_delivery"] = rec_delivery
                return self._send_json({"ok": True, "detail": detail})

            if path == "/api/pointer":
                ptr = (qs.get("ptr") or [""])[0]
                ws = (qs.get("workspace") or [""])[0]
                return self._send_json(read_pointer_preview(ptr, workspace=ws))

            if path == "/api/models":
                return self._send_json({"ok": True, **get_model_catalog(store.home_dir)})

            if path == "/api/workers/reusable":
                ws_q = (qs.get("workspace") or [""])[0]
                v_q = (qs.get("vendor") or [""])[0]
                return self._send_json(
                    {"ok": True, "workers": list_reusable_workers(store, workspace=ws_q, vendor=v_q)}
                )

            if path == "/api/inbox":
                peer_id = (qs.get("peer_id") or [""])[0]
                mark = (qs.get("mark_read") or ["1"])[0] != "0"
                if not peer_id:
                    return self._send_json({"ok": False, "error": "peer_id required"}, 400)
                store.renew_peer_leases(peer_id.lstrip("@"))
                msgs = store.recv_unread(peer_id, mark_read=mark)
                return self._send_json({"ok": True, "messages": msgs})

            return self._send_json({"ok": False, "error": f"Unknown endpoint {path}"}, 404)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json()
            except Exception as exc:
                return self._send_json({"ok": False, "error": f"Invalid JSON: {exc}"}, 400)

            try:
                if path == "/api/defaults":
                    updated_defs = save_spawn_defaults(store.home_dir, body)
                    return self._send_json({"ok": True, "defaults": updated_defs})

                if path == "/api/peers/register":
                    import re as _re
                    clean_pid = _re.sub(r"[^a-zA-Z0-9_.-]+", "-", str(body["peer_id"]).lstrip("@")).strip("-") or "peer"
                    peer = store.upsert_peer(
                        peer_id=clean_pid,
                        vendor=str(body.get("vendor") or "custom"),
                        role=str(body.get("role") or "worker"),
                        transport=str(body.get("transport") or "cli"),
                        session_id=str(body.get("session_id") or ""),
                        pid=int(body.get("pid") or 0),
                        cwd=str(body.get("cwd") or ""),
                        git_branch=str(body.get("git_branch") or ""),
                        model=str(body.get("model") or ""),
                        status=str(body.get("status") or "idle"),
                        meta=body.get("meta") if isinstance(body.get("meta"), dict) else None,
                    )
                    return self._send_json({"ok": True, "peer": peer})

                if path == "/api/messages/send":
                    sender_id = str(body.get("from_peer") or "peer").lstrip("@")
                    target_raw = str(body["to_peer"])
                    msg_kind = str(body.get("kind") or "HANDOFF").strip().upper()
                    if sender_id in ("user", "human") or msg_kind == "PROMPT":
                        provided_sec = self.headers.get("X-Desk-Human-Token") or str(body.get("ui_secret") or "")
                        if not secrets.compare_digest(provided_sec, ui_secret):
                            return self._send_json(
                                {
                                    "ok": False,
                                    "error": "ERR_HUMAN_ONLY: Only the human operator can send user PROMPT messages.",
                                },
                                403,
                            )
                    msg_task_id = str(body.get("task_id") or "-")
                    msg_ptr = str(body.get("ptr") or "-")
                    msg_summary = str(body.get("summary") or "")
                    if target_raw.lstrip("@") in ("user", "human", "desk-ui") and msg_kind in (
                        "RESPONSE",
                        "ANSWER",
                        "VERDICT",
                        "DONE",
                    ):
                        completed_t = store.complete_user_prompt_task_on_reply(
                            actor_peer=sender_id,
                            summary=msg_summary,
                            ptr=msg_ptr,
                            task_id=msg_task_id,
                        )
                        if completed_t and msg_task_id in ("", "-"):
                            msg_task_id = completed_t["task_id"]
                    msg = store.send_message(
                        from_peer=sender_id,
                        to_peer=target_raw,
                        kind=msg_kind,
                        summary=msg_summary,
                        task_id=msg_task_id,
                        ptr=msg_ptr,
                        check_badge=str(body.get("check_badge") or "-"),
                    )
                    return self._send_json({"ok": True, "message": msg})

                if path == "/api/session/add-context":
                    provided_sec = self.headers.get("X-Desk-Human-Token") or str(body.get("ui_secret") or "")
                    raw_sender = str(body.get("from_peer") or "").strip().lstrip("@")
                    is_human_auth = bool(provided_sec and secrets.compare_digest(provided_sec, ui_secret))
                    if not raw_sender:
                        sender_id = "user" if is_human_auth else "peer"
                    else:
                        sender_id = raw_sender
                    if sender_id in ("user", "human", "desk-ui") and not is_human_auth:
                        return self._send_json(
                            {
                                "ok": False,
                                "error": "ERR_HUMAN_ONLY: Adding context as @user requires UI auth or `desk add-context --human`.",
                            },
                            403,
                        )

                    raw_ctx = str(body.get("context") or body.get("msg") or body.get("prompt") or "").strip()
                    raw_ptrs = body.get("input_ptrs")
                    if isinstance(raw_ptrs, list):
                        in_ptrs = [str(x).strip() for x in raw_ptrs if str(x).strip() and str(x).strip() != "-"]
                    elif body.get("ptr") and str(body.get("ptr")).strip() != "-":
                        in_ptrs = [s.strip() for s in str(body["ptr"]).split(",") if s.strip() and s.strip() != "-"]
                    else:
                        in_ptrs = []

                    if not raw_ctx and not in_ptrs:
                        return self._send_json(
                            {"ok": False, "error": "Additional context text or --ptr is required."},
                            400,
                        )

                    req_peer = sanitize_peer_handle(str(body.get("peer_id") or body.get("to_peer") or ""))
                    req_sid = str(body.get("session_id") or "").strip()
                    req_wid = str(body.get("worker_id") or "").strip()
                    if not req_peer and not req_sid and not req_wid:
                        return self._send_json(
                            {"ok": False, "error": "Target peer_id, session_id, or worker_id required."},
                            400,
                        )

                    all_peers = store.list_peers()
                    all_workers = store.list_workers(limit=80)
                    all_tasks = store.list_tasks()

                    peer_rec = None
                    if req_peer:
                        peer_rec = next((p for p in all_peers if p["peer_id"] == req_peer), None)
                    if peer_rec is None and req_sid:
                        peer_rec = next((p for p in all_peers if p.get("session_id") == req_sid), None)

                    matched_w = None
                    if req_wid:
                        matched_w = next((wk for wk in all_workers if wk["worker_id"] == req_wid), None)
                    if matched_w is None and (req_peer or (peer_rec or {}).get("peer_id")):
                        pid_lookup = (peer_rec or {}).get("peer_id") or req_peer
                        matched_w = next((wk for wk in all_workers if wk.get("peer_id") == pid_lookup), None)
                    if matched_w is None and req_sid:
                        matched_w = next((wk for wk in all_workers if wk.get("session_ref") == req_sid), None)

                    eff_peer_id = (
                        (peer_rec or {}).get("peer_id")
                        or (matched_w or {}).get("peer_id")
                        or req_peer
                        or (f"agy-{req_sid[:8]}" if req_sid else "peer")
                    )
                    req_task_id = str(body.get("task_id") or "-").strip() or "-"
                    amended = store.append_task_context(
                        to_peer=eff_peer_id,
                        from_peer=sender_id,
                        context_text=raw_ctx or "See attached pointer(s)",
                        task_id=req_task_id,
                        ptrs=in_ptrs,
                    )
                    updated_task = amended.get("task")
                    prev_msg = amended.get("prev_message")
                    eff_task_id = (
                        updated_task["task_id"]
                        if updated_task
                        else (req_task_id if req_task_id != "-" else "-")
                    )
                    prev_mid = int(prev_msg["msg_id"]) if prev_msg else 0
                    badge = f"ctx:+msg#{prev_mid}" if prev_mid else "add-context"

                    ctx_msg = store.send_message(
                        from_peer=sender_id,
                        to_peer=eff_peer_id,
                        kind="CONTEXT",
                        task_id=eff_task_id,
                        ptr=",".join(in_ptrs) if in_ptrs else "-",
                        check_badge=badge,
                        summary=raw_ctx or "Additional pointer context attached",
                    )

                    worker_running = any(
                        wk.get("peer_id") == eff_peer_id and wk.get("status") in ("running", "starting")
                        for wk in all_workers
                    )
                    is_live_win = bool(
                        peer_rec
                        and (
                            peer_rec.get("transport") == "live-hook"
                            or (json.loads(peer_rec.get("meta_json") or "{}").get("window_kind") == "live_window")
                        )
                    )
                    wake_if_idle = bool(body.get("wake_if_idle"))
                    if wake_if_idle and (not worker_running) and (not is_live_win):
                        eff_sid = req_sid or str(
                            (peer_rec or {}).get("session_id") or (matched_w or {}).get("session_ref") or ""
                        )
                        eff_vendor = str(
                            (peer_rec or {}).get("vendor") or (matched_w or {}).get("vendor") or "claude"
                        )
                        custom_cmd = ""
                        if matched_w and matched_w.get("vendor") == "custom":
                            prev_t = updated_task or next(
                                (t for t in all_tasks if t["task_id"] == matched_w.get("task_id")), None
                            )
                            if prev_t:
                                try:
                                    custom_cmd = str(json.loads(prev_t.get("meta_json") or "{}").get("custom_cmd") or "")
                                except Exception:
                                    pass
                        v_low = eff_vendor.lower().strip()
                        _, agy_surface = (
                            find_antigravity_transcript_with_surface(eff_sid)
                            if ("agy" in v_low or "antigravity" in v_low) and eff_sid
                            else (None, "")
                        )
                        cli_resumable = not (
                            ("agy" in v_low or "antigravity" in v_low)
                            and eff_sid
                            and agy_surface in ("antigravity", "antigravity-ide")
                        )
                        v_bin_key = (
                            "agy"
                            if v_low in ("antigravity", "agy", "gemini")
                            else ("claude" if "claude" in v_low else v_low)
                        )
                        cli_available = bool(custom_cmd or (v_bin_key and find_vendor_cli(v_bin_key)))
                        if cli_available and updated_task:
                            store.recv_unread_for_candidates(
                                [eff_peer_id], mark_read=True, only_kinds=["CONTEXT"], limit=5
                            )
                            followup_prompt = (
                                f"[ADDITIONAL CONTEXT for previous message / Task {eff_task_id}]:\n"
                                f"{raw_ctx or 'Incorporate the newly attached pointer(s).'}\n"
                                f"{('Added PTR: ' + ', '.join(in_ptrs)) if in_ptrs else ''}"
                            ).strip()
                            if sender_id in ("user", "human", "desk-ui"):
                                worker, spec_path = prepare_user_prompt_spec(
                                    store,
                                    task=updated_task,
                                    peer_id=eff_peer_id,
                                    vendor="custom" if custom_cmd else eff_vendor,
                                    user_prompt=followup_prompt,
                                    resume_session=eff_sid,
                                    cli_resumable=cli_resumable,
                                    model=str((peer_rec or {}).get("model") or ""),
                                    custom_cmd=custom_cmd,
                                    peer_transport=str((peer_rec or {}).get("transport") or "headless"),
                                    peer_role=str((peer_rec or {}).get("role") or "worker"),
                                )
                            else:
                                worker, spec_path = prepare_worker_spec(
                                    store,
                                    task=updated_task,
                                    vendor="custom" if custom_cmd else eff_vendor,
                                    caller_peer=sender_id,
                                    resume_session=eff_sid if cli_resumable else "",
                                    reuse_ref=f"@{eff_peer_id}",
                                    extra_instructions=followup_prompt,
                                    custom_cmd=custom_cmd,
                                )
                            if not body.get("defer_launch"):
                                launch_detached_supervisor(spec_path, store.home_dir, eff_peer_id)
                            return self._send_json(
                                {
                                    "ok": True,
                                    "peer_id": eff_peer_id,
                                    "task_id": eff_task_id,
                                    "prev_msg_id": prev_mid,
                                    "delivery": "cli_followup",
                                    "task": updated_task,
                                    "worker": worker,
                                    "message": ctx_msg,
                                    "spec_path": str(spec_path),
                                }
                            )

                    return self._send_json(
                        {
                            "ok": True,
                            "peer_id": eff_peer_id,
                            "task_id": eff_task_id,
                            "prev_msg_id": prev_mid,
                            "delivery": "mid_turn_hook",
                            "task": updated_task,
                            "message": ctx_msg,
                        }
                    )

                if path == "/api/session/ask-status":
                    provided_sec = self.headers.get("X-Desk-Human-Token") or str(body.get("ui_secret") or "")
                    raw_sender = str(body.get("from_peer") or "").strip().lstrip("@")
                    is_human_auth = bool(provided_sec and secrets.compare_digest(provided_sec, ui_secret))
                    if not raw_sender:
                        sender_id = "user" if is_human_auth else "peer"
                    else:
                        sender_id = raw_sender
                    if sender_id in ("user", "human", "desk-ui") and not is_human_auth:
                        return self._send_json(
                            {
                                "ok": False,
                                "error": "ERR_HUMAN_ONLY: Asking status as @user requires UI auth or `desk ask-status --human`.",
                            },
                            403,
                        )

                    req_peer = sanitize_peer_handle(str(body.get("peer_id") or body.get("to_peer") or ""))
                    req_sid = str(body.get("session_id") or "").strip()
                    req_wid = str(body.get("worker_id") or "").strip()
                    if not req_peer and not req_sid and not req_wid:
                        return self._send_json({"ok": False, "error": "Target peer_id, session_id, or worker_id required."}, 400)

                    all_peers = store.list_peers()
                    all_workers = store.list_workers(limit=80)
                    all_tasks = store.list_tasks()
                    discovered = discover_local_sessions(max_recent=16)

                    peer_rec = None
                    if req_peer:
                        peer_rec = next((p for p in all_peers if p["peer_id"] == req_peer), None)
                    if peer_rec is None and req_sid:
                        peer_rec = next((p for p in all_peers if p.get("session_id") == req_sid), None)

                    matched_w = None
                    if req_wid:
                        matched_w = next((wk for wk in all_workers if wk["worker_id"] == req_wid), None)
                    if matched_w is None and (req_peer or (peer_rec or {}).get("peer_id")):
                        pid_lookup = (peer_rec or {}).get("peer_id") or req_peer
                        matched_w = next((wk for wk in all_workers if wk.get("peer_id") == pid_lookup), None)
                    if matched_w is None and req_sid:
                        matched_w = next((wk for wk in all_workers if wk.get("session_ref") == req_sid), None)

                    disc_rec = None
                    if peer_rec is None and matched_w is None:
                        for ds in discovered:
                            ds_sid = str(ds.get("session_id") or "")
                            ds_name = sanitize_peer_handle(str(ds.get("name") or ""))
                            if (req_sid and ds_sid == req_sid) or (
                                req_peer and req_peer in (ds_name, f"agy-{ds_sid[:8]}", f"claude-{ds_sid[:8]}")
                            ):
                                disc_rec = ds
                                break

                    eff_peer_id = (
                        (peer_rec or {}).get("peer_id")
                        or (matched_w or {}).get("peer_id")
                        or (sanitize_peer_handle(str(disc_rec.get("name") or "")) if disc_rec else "")
                        or req_peer
                        or (f"agy-{req_sid[:8]}" if req_sid else "peer")
                    )
                    if peer_rec is None and disc_rec is not None:
                        peer_rec = store.upsert_peer(
                            peer_id=eff_peer_id,
                            vendor=str(disc_rec.get("vendor") or "antigravity"),
                            role="lead",
                            transport="live-hook",
                            session_id=str(disc_rec.get("session_id") or ""),
                            pid=int(disc_rec.get("pid") or 0),
                            cwd=str(disc_rec.get("cwd") or ""),
                            model=str(disc_rec.get("main_model") or disc_rec.get("model") or ""),
                            status="active" if disc_rec.get("alive") else "idle",
                            meta={
                                "window_kind": str(disc_rec.get("window_kind") or "live_window"),
                                "surface": str(disc_rec.get("surface") or ""),
                            },
                        )
                        all_peers = store.list_peers()

                    activities = collect_agent_activities(all_peers, all_workers, discovered)
                    act = activities.get(eff_peer_id) or {}
                    active_for_peer = [
                        {
                            "task_id": t["task_id"],
                            "kind": t["kind"],
                            "title": t["title"],
                            "status": t["status"],
                        }
                        for t in all_tasks
                        if t.get("assignee_peer") == eff_peer_id and t.get("status") in ("running", "queued", "needs_user")
                    ]
                    req_task_id = str(body.get("task_id") or "-").strip() or "-"
                    eff_task_id = req_task_id if req_task_id != "-" else (active_for_peer[0]["task_id"] if active_for_peer else "-")
                    question = str(
                        body.get("question")
                        or body.get("msg")
                        or "Report current progress, active step, and any blockers."
                    ).strip()

                    unread_before = len(store.recv_unread(eff_peer_id, mark_read=False, limit=50))
                    now_ts = time.time()
                    last_seen_s = (
                        round(max(0.0, now_ts - float(peer_rec.get("last_seen_at") or now_ts)), 1)
                        if peer_rec
                        else None
                    )
                    snapshot = {
                        "peer_id": eff_peer_id,
                        "vendor": (peer_rec or {}).get("vendor") or (matched_w or {}).get("vendor") or "",
                        "status": (peer_rec or {}).get("status") or (matched_w or {}).get("status") or "unknown",
                        "transport": (peer_rec or {}).get("transport") or ("headless" if matched_w else "live-hook"),
                        "window_kind": act.get("window_kind") or ("headless_worker" if matched_w else "live_window"),
                        "surface": act.get("surface") or "",
                        "model": act.get("main_model") or (peer_rec or {}).get("model") or "",
                        "session_id": (peer_rec or {}).get("session_id") or (matched_w or {}).get("session_ref") or "",
                        "cwd": (peer_rec or {}).get("cwd") or (matched_w or {}).get("cwd") or "",
                        "current_tool": act.get("current_tool") or "",
                        "current_action": act.get("current_action") or "idle",
                        "recent_steps": act.get("steps") or [],
                        "total_tokens": act.get("total_tokens") or 0,
                        "cache_hit_pct": act.get("cache_hit_pct") or 0.0,
                        "worker_id": act.get("worker_id") or (matched_w or {}).get("worker_id") or "",
                        "worker_status": act.get("worker_status") or (matched_w or {}).get("status") or None,
                        "active_tasks": active_for_peer,
                        "unread_inbox": unread_before,
                        "last_seen_ago_s": last_seen_s,
                    }
                    msg = store.send_message(
                        from_peer=sender_id,
                        to_peer=eff_peer_id,
                        kind="STATUS_REQ",
                        task_id=eff_task_id,
                        ptr=str(body.get("ptr") or "-"),
                        check_badge="status-check",
                        summary=question,
                    )
                    return self._send_json(
                        {
                            "ok": True,
                            "peer_id": eff_peer_id,
                            "task_id": eff_task_id,
                            "snapshot": snapshot,
                            "message": msg,
                        }
                    )

                if path == "/api/session/interrupt":
                    provided_sec = self.headers.get("X-Desk-Human-Token") or str(body.get("ui_secret") or "")
                    raw_sender = str(body.get("from_peer") or "").strip().lstrip("@")
                    is_human_auth = bool(provided_sec and secrets.compare_digest(provided_sec, ui_secret))
                    if not raw_sender:
                        sender_id = "user" if is_human_auth else "peer"
                    else:
                        sender_id = raw_sender
                    if sender_id in ("user", "human", "desk-ui") and not is_human_auth:
                        return self._send_json(
                            {
                                "ok": False,
                                "error": "ERR_HUMAN_ONLY: Interrupting as @user requires UI auth or `desk interrupt --human`.",
                            },
                            403,
                        )

                    mode = str(body.get("mode") or "steer").strip().lower()
                    if mode not in ("steer", "abort"):
                        mode = "steer"
                    reason = str(
                        body.get("reason")
                        or body.get("msg")
                        or body.get("prompt")
                        or ("Stop current turn immediately" if mode == "abort" else "Pivot current approach immediately")
                    ).strip()

                    req_peer = sanitize_peer_handle(str(body.get("peer_id") or body.get("to_peer") or ""))
                    req_sid = str(body.get("session_id") or "").strip()
                    req_wid = str(body.get("worker_id") or "").strip()
                    if not req_peer and not req_sid and not req_wid:
                        return self._send_json({"ok": False, "error": "Target peer_id, session_id, or worker_id required."}, 400)

                    all_peers = store.list_peers()
                    all_workers = store.list_workers(limit=80)
                    all_tasks = store.list_tasks()

                    peer_rec = None
                    if req_peer:
                        peer_rec = next((p for p in all_peers if p["peer_id"] == req_peer), None)
                    if peer_rec is None and req_sid:
                        peer_rec = next((p for p in all_peers if p.get("session_id") == req_sid), None)

                    running_workers = [
                        wk for wk in all_workers
                        if wk.get("status") in ("running", "starting")
                        and (
                            (req_wid and wk["worker_id"] == req_wid)
                            or (req_peer and wk.get("peer_id") == req_peer)
                            or (peer_rec and wk.get("peer_id") == peer_rec["peer_id"])
                            or (req_sid and wk.get("session_ref") == req_sid)
                        )
                    ]
                    any_matched_w = running_workers[0] if running_workers else next(
                        (
                            wk for wk in all_workers
                            if (req_wid and wk["worker_id"] == req_wid)
                            or (req_peer and wk.get("peer_id") == req_peer)
                        ),
                        None,
                    )

                    eff_peer_id = (
                        (peer_rec or {}).get("peer_id")
                        or (any_matched_w or {}).get("peer_id")
                        or req_peer
                        or (f"agy-{req_sid[:8]}" if req_sid else "peer")
                    )
                    req_task_id = str(body.get("task_id") or "-").strip() or "-"
                    if req_task_id == "-":
                        active_t = next(
                            (
                                t["task_id"]
                                for t in all_tasks
                                if t.get("assignee_peer") == eff_peer_id and t.get("status") in ("running", "queued")
                            ),
                            "-",
                        )
                        eff_task_id = active_t
                    else:
                        eff_task_id = req_task_id

                    int_msg = store.send_message(
                        from_peer=sender_id,
                        to_peer=eff_peer_id,
                        kind="INTERRUPT",
                        task_id=eff_task_id,
                        ptr=str(body.get("ptr") or "-"),
                        check_badge=f"interrupt:{mode}",
                        summary=reason,
                    )

                    stopped_workers = []
                    if running_workers and (mode == "abort" or bool(body.get("force_kill"))):
                        for wk in running_workers:
                            stopped_workers.append(stop_worker(store, wk["worker_id"], reason=reason))
                        # Consume the abort interrupt for hard-stopped headless workers so future --reuse runs start clean
                        store.recv_unread_for_candidates(
                            [eff_peer_id], mark_read=True, only_kinds=["INTERRUPT"], limit=10
                        )

                    delivery = (
                        "killed_worker"
                        if stopped_workers
                        else ("mid_turn_hook" if (peer_rec or not running_workers) else "worker_hook")
                    )
                    return self._send_json(
                        {
                            "ok": True,
                            "peer_id": eff_peer_id,
                            "task_id": eff_task_id,
                            "mode": mode,
                            "delivery": delivery,
                            "stopped_workers": stopped_workers,
                            "message": int_msg,
                        }
                    )

                if path == "/api/session/prompt":
                    provided_sec = self.headers.get("X-Desk-Human-Token") or str(body.get("ui_secret") or "")
                    if not secrets.compare_digest(provided_sec, ui_secret):
                        return self._send_json(
                            {
                                "ok": False,
                                "error": "ERR_HUMAN_ONLY: User prompts require human UI authentication (or `desk prompt --human`).",
                            },
                            403,
                        )
                    raw_prompt = str(body.get("prompt") or "").strip()
                    if not raw_prompt:
                        return self._send_json({"ok": False, "error": "Prompt text cannot be empty."}, 400)

                    req_peer = sanitize_peer_handle(str(body.get("peer_id") or ""))
                    req_sid = str(body.get("session_id") or "").strip()
                    req_vendor = str(body.get("vendor") or "").strip()
                    req_wid = str(body.get("worker_id") or "").strip()
                    req_ws = str(body.get("workspace") or "").strip()
                    req_pid = int(body.get("pid") or 0)
                    req_mode = str(body.get("delivery_mode") or "auto").strip().lower()
                    if req_mode not in ("auto", "cli", "inbox"):
                        req_mode = "auto"

                    all_peers = store.list_peers()
                    all_workers = store.list_workers(limit=80)
                    all_tasks = store.list_tasks()

                    existing_peer = None
                    if req_peer and req_peer not in ("user", "human", "desk-ui"):
                        existing_peer = next((p for p in all_peers if p["peer_id"] == req_peer), None)
                    if existing_peer is None and req_sid:
                        existing_peer = next((p for p in all_peers if p.get("session_id") == req_sid), None)

                    matched_w = None
                    if req_wid:
                        matched_w = next((wk for wk in all_workers if wk["worker_id"] == req_wid), None)
                    if matched_w is None and (req_peer or (existing_peer or {}).get("peer_id")):
                        pid_lookup = req_peer or str((existing_peer or {}).get("peer_id") or "")
                        matched_w = next((wk for wk in all_workers if wk.get("peer_id") == pid_lookup), None)
                    if matched_w is None and req_sid:
                        matched_w = next((wk for wk in all_workers if wk.get("session_ref") == req_sid), None)

                    eff_sid = req_sid or str((existing_peer or {}).get("session_id") or (matched_w or {}).get("session_ref") or "")
                    eff_vendor = (
                        req_vendor
                        or str((existing_peer or {}).get("vendor") or "")
                        or str((matched_w or {}).get("vendor") or "")
                        or "claude"
                    )
                    eff_peer_id = (
                        (existing_peer or {}).get("peer_id")
                        or req_peer
                        or (matched_w or {}).get("peer_id")
                        or (f"{'agy' if 'agy' in eff_vendor.lower() or 'antigravity' in eff_vendor.lower() else 'claude'}-{eff_sid[:8]}" if eff_sid else f"{sanitize_peer_handle(eff_vendor) or 'agent'}-session")
                    )
                    eff_ws = (
                        req_ws
                        or str((existing_peer or {}).get("cwd") or "")
                        or str((matched_w or {}).get("cwd") or "")
                        or os.getcwd()
                    )
                    eff_model = str(body.get("model") or (existing_peer or {}).get("model") or "")
                    eff_effort = str(body.get("effort") or "")
                    eff_perm = str(body.get("perm_mode") or "")
                    if eff_perm == "default":
                        eff_perm = ""

                    peer_transport = str((existing_peer or {}).get("transport") or ("headless" if matched_w else "cli"))
                    peer_role = str((existing_peer or {}).get("role") or ("worker" if matched_w else "lead"))

                    # Recover custom_cmd if prompting an existing custom worker
                    custom_cmd = str(body.get("custom_cmd") or "").strip()
                    if not custom_cmd and matched_w and matched_w.get("vendor") == "custom":
                        prev_t = next((t for t in all_tasks if t["task_id"] == matched_w.get("task_id")), None)
                        if prev_t:
                            try:
                                custom_cmd = str(json.loads(prev_t.get("meta_json") or "{}").get("custom_cmd") or "")
                            except Exception:
                                pass
                        if not custom_cmd and matched_w.get("cmd_json"):
                            try:
                                prev_argv = json.loads(matched_w["cmd_json"])
                                if len(prev_argv) >= 3 and prev_argv[1] == "-c":
                                    custom_cmd = f"@python {prev_argv[2]}"
                                elif len(prev_argv) >= 3 and prev_argv[1] == "-lc":
                                    custom_cmd = str(prev_argv[2])
                            except Exception:
                                pass
                        if custom_cmd:
                            eff_vendor = "custom"

                    worker_running = any(
                        wk.get("peer_id") == eff_peer_id and wk.get("status") in ("running", "starting")
                        for wk in all_workers
                    )
                    v_low = eff_vendor.lower().strip()
                    _, agy_surface = find_antigravity_transcript_with_surface(eff_sid) if ("agy" in v_low or "antigravity" in v_low) and eff_sid else (None, "")
                    cli_resumable = True
                    if ("agy" in v_low or "antigravity" in v_low) and eff_sid and agy_surface in ("antigravity", "antigravity-ide"):
                        cli_resumable = False

                    v_bin_key = "agy" if v_low in ("antigravity", "agy", "gemini") else ("claude" if "claude" in v_low else v_low)
                    cli_available = bool(custom_cmd or (v_bin_key and find_vendor_cli(v_bin_key)))

                    if req_mode == "auto":
                        if worker_running or (not cli_resumable) or (not cli_available):
                            eff_delivery = "inbox"
                        else:
                            eff_delivery = "cli"
                    else:
                        eff_delivery = req_mode
                        if eff_delivery == "cli" and not cli_available:
                            return self._send_json(
                                {
                                    "ok": False,
                                    "error": f"CLI binary for '{eff_vendor}' was not found on PATH; switch delivery to 'Live Inbox' or install '{v_bin_key}'.",
                                },
                                422,
                            )

                    raw_ptrs = body.get("input_ptrs")
                    if isinstance(raw_ptrs, list):
                        in_ptrs = [str(x).strip() for x in raw_ptrs if str(x).strip() and str(x).strip() != "-"]
                    elif body.get("ptr") and str(body.get("ptr")).strip() != "-":
                        in_ptrs = [s.strip() for s in str(body["ptr"]).split(",") if s.strip()]
                    else:
                        in_ptrs = []

                    # Always register/adopt target peer so it appears immediately on board & graphs
                    store.upsert_peer(
                        peer_id=eff_peer_id,
                        vendor=eff_vendor,
                        role=peer_role,
                        transport=peer_transport,
                        session_id=eff_sid,
                        pid=req_pid or int((existing_peer or {}).get("pid") or 0),
                        cwd=eff_ws,
                        model=eff_model,
                        status="running" if eff_delivery == "cli" else (str((existing_peer or {}).get("status") or "active")),
                    )

                    one_line_title = " ".join(raw_prompt.split())[:120]
                    task = store.create_task(
                        kind=str(body.get("kind") or ("implement" if eff_perm == "full" else "research")),
                        title=one_line_title,
                        creator_peer="user",
                        assignee_peer=eff_peer_id,
                        workspace=eff_ws,
                        input_ptrs=in_ptrs,
                        emit_dispatch_msg=False,
                        meta={
                            "user_prompt": True,
                            "delivery": eff_delivery,
                            "raw_prompt": raw_prompt,
                            "to_vendor": eff_vendor,
                            "perm_mode": eff_perm,
                            "custom_cmd": custom_cmd,
                        },
                    )
                    prompt_msg = store.send_message(
                        from_peer="user",
                        to_peer=eff_peer_id,
                        kind="PROMPT",
                        task_id=task["task_id"],
                        ptr=",".join(in_ptrs) if in_ptrs else "-",
                        check_badge=f"prompt:{eff_delivery}",
                        summary=raw_prompt,
                    )

                    if eff_delivery == "inbox":
                        return self._send_json(
                            {
                                "ok": True,
                                "delivery": "inbox",
                                "peer_id": eff_peer_id,
                                "task": task,
                                "message": prompt_msg,
                            }
                        )

                    prior_turns = []
                    if not cli_resumable and eff_sid:
                        prior_turns = list(inspect_session_detail(eff_sid, vendor=eff_vendor).get("recent_turns") or [])[-6:]

                    worker, spec_path = prepare_user_prompt_spec(
                        store,
                        task=task,
                        peer_id=eff_peer_id,
                        vendor="custom" if custom_cmd else eff_vendor,
                        user_prompt=raw_prompt,
                        resume_session=eff_sid,
                        cli_resumable=cli_resumable,
                        prior_turns=prior_turns,
                        model=eff_model,
                        effort=eff_effort,
                        readonly=body.get("readonly"),
                        custom_cmd=custom_cmd,
                        perm_mode=eff_perm,
                        allow_cmds=body.get("allow_cmds") or "",
                        peer_transport=peer_transport,
                        peer_role=peer_role,
                        keep_peer_session_id=eff_sid if not cli_resumable else "",
                    )
                    if not body.get("defer_launch"):
                        launch_detached_supervisor(spec_path, store.home_dir, eff_peer_id)
                    return self._send_json(
                        {
                            "ok": True,
                            "delivery": "cli",
                            "peer_id": eff_peer_id,
                            "task": task,
                            "worker": worker,
                            "message": prompt_msg,
                            "spec_path": str(spec_path),
                        }
                    )

                if path == "/api/tasks/create":
                    task = store.create_task(
                        kind=str(body.get("kind") or "research"),
                        title=str(body["title"]),
                        creator_peer=str(body.get("creator_peer") or "user"),
                        assignee_peer=str(body.get("assignee_peer") or "").lstrip("@"),
                        workspace=str(body.get("workspace") or ""),
                        contract_ptr=str(body.get("contract_ptr") or ""),
                        input_ptrs=body.get("input_ptrs") or [],
                        check_cmd=str(body.get("check_cmd") or ""),
                        priority=int(body.get("priority") or 2),
                        leases=body.get("leases") or [],
                    )
                    return self._send_json({"ok": True, "task": task})

                if path == "/api/tasks/done":
                    tid = str(body["task_id"])
                    t_cur = store.get_task(tid)
                    if not t_cur:
                        return self._send_json({"ok": False, "error": f"Task {tid} not found"}, 404)
                    ws = str(body.get("workspace") or t_cur.get("workspace") or "")
                    chk_cmd = str(body.get("check_cmd") or t_cur.get("check_cmd") or "")
                    script_stats = collect_script_summary(ws, check_cmd=chk_cmd)
                    updated = store.update_task(
                        tid,
                        status=str(body.get("status") or "done"),
                        result_ptr=str(body.get("result_ptr") or t_cur.get("result_ptr") or ""),
                        verdict=str(body.get("verdict") or ""),
                        check_status=script_stats["check_status"] if chk_cmd else str(body.get("check_status") or "ok"),
                        diff_stat=script_stats["diff_stat"],
                        actor_peer=str(body.get("actor_peer") or t_cur.get("assignee_peer") or "peer"),
                    )
                    return self._send_json({"ok": True, "task": updated, "script_summary": script_stats})

                if path == "/api/tasks/handoff":
                    msg = store.handoff_task(
                        task_id=str(body.get("task_id") or "-"),
                        from_peer=str(body["from_peer"]).lstrip("@"),
                        to_peer=str(body["to_peer"]),
                        ptr=str(body.get("ptr") or "-"),
                        summary=str(body.get("summary") or "handoff ready"),
                        transfer_leases=bool(body.get("transfer_leases", True)),
                    )
                    return self._send_json({"ok": True, "message": msg})

                if path == "/api/delegate":
                    raw_caller = str(body.get("caller_peer") or "").lstrip("@")
                    ws_req = str(body.get("workspace") or "")
                    via_ui = bool(body.get("via_ui"))

                    # Resolve source session even when delegation is triggered from the UI
                    caller_peer = raw_caller
                    if caller_peer in ("", "desk-ui", "user"):
                        existing_peers = store.list_peers()
                        ws_match = [
                            p for p in existing_peers
                            if p.get("transport") != "headless" and ws_req and p.get("cwd") == ws_req
                        ]
                        non_headless = [p for p in existing_peers if p.get("transport") != "headless"]
                        if ws_match:
                            caller_peer = ws_match[0]["peer_id"]
                        elif non_headless:
                            caller_peer = non_headless[0]["peer_id"]
                        else:
                            caller_peer = raw_caller or "user"

                    caller_vendor = str(body.get("caller_vendor") or "")
                    existing_caller = next(
                        (p for p in store.list_peers() if p["peer_id"] == caller_peer),
                        None,
                    )
                    if not caller_vendor and existing_caller:
                        caller_vendor = existing_caller.get("vendor") or ""

                    if (
                        not via_ui
                        and caller_peer not in ("", "user", "human", "desk-ui")
                        and (existing_caller is None or existing_caller.get("transport") != "headless")
                        and (body.get("caller_session_id") or existing_caller is None)
                    ):
                        store.upsert_peer(
                            peer_id=caller_peer,
                            vendor=caller_vendor or (existing_caller or {}).get("vendor") or "cli",
                            role=str((existing_caller or {}).get("role") or "lead"),
                            transport=str((existing_caller or {}).get("transport") or "cli"),
                            session_id=str(
                                body.get("caller_session_id")
                                or (existing_caller or {}).get("session_id")
                                or ""
                            ),
                            pid=int(body.get("caller_pid") or (existing_caller or {}).get("pid") or 0),
                            cwd=ws_req or str((existing_caller or {}).get("cwd") or ""),
                            git_branch=str(
                                body.get("caller_git_branch")
                                or (existing_caller or {}).get("git_branch")
                                or ""
                            ),
                            model=str(
                                body.get("caller_model")
                                or (existing_caller or {}).get("model")
                                or ""
                            ),
                            status="active",
                        )

                    reuse_ref = str(body.get("reuse_ref") or "").strip()
                    reused_w = resolve_reusable_worker(store, reuse_ref or str(body.get("resume_session") or ""))
                    target_vendor = str(body.get("to_vendor") or "auto").strip()
                    if target_vendor in ("auto", ""):
                        target_vendor = reused_w["vendor"] if reused_w else pick_opposite_vendor(caller_vendor)
                    target_peer_assign = str(body.get("target_peer") or "").lstrip("@")
                    if target_vendor.startswith("@"):
                        target_peer_assign = target_vendor.lstrip("@")
                        target_vendor = "peer"
                    elif target_vendor not in ("auto", "claude", "agy", "antigravity", "codex", "custom", "peer"):
                        known_live = next(
                            (
                                p
                                for p in store.list_peers()
                                if p["peer_id"] == target_vendor and p.get("transport") != "headless"
                            ),
                            None,
                        )
                        if known_live is not None:
                            target_peer_assign = known_live["peer_id"]
                            target_vendor = "peer"

                    # Mode B: Assign task directly to an existing live window / peer inbox without spawning headless CLI
                    if target_vendor == "peer" and target_peer_assign:
                        task = store.create_task(
                            kind=str(body.get("kind") or "code_review"),
                            title=str(body["title"]),
                            creator_peer=caller_peer,
                            assignee_peer=target_peer_assign,
                            workspace=ws_req,
                            contract_ptr=str(body.get("contract_ptr") or ""),
                            input_ptrs=body.get("input_ptrs") or [],
                            check_cmd=str(body.get("check_cmd") or ""),
                            leases=body.get("leases") or [],
                            emit_dispatch_msg=True,
                        )
                        return self._send_json({"ok": True, "task": task, "mode": "peer_inbox"})

                    del_meta = {
                        "to_vendor": target_vendor,
                        "model": str(body.get("model") or ""),
                        "effort": str(body.get("effort") or ""),
                        "resume_session": str(body.get("resume_session") or ""),
                        "reuse_ref": reuse_ref,
                        "readonly": body.get("readonly"),
                        "perm_mode": str(body.get("perm_mode") or ""),
                        "allow_cmds": body.get("allow_cmds") or "",
                        "notes": str(body.get("notes") or ""),
                        "custom_cmd": str(body.get("custom_cmd") or ""),
                    }
                    task = store.create_task(
                        kind=str(body.get("kind") or "hole_hunt"),
                        title=str(body["title"]),
                        creator_peer=caller_peer,
                        assignee_peer="",
                        workspace=str(body.get("workspace") or ""),
                        contract_ptr=str(body.get("contract_ptr") or ""),
                        input_ptrs=body.get("input_ptrs") or [],
                        check_cmd=str(body.get("check_cmd") or ""),
                        leases=body.get("leases") or [],
                        emit_dispatch_msg=False,
                        meta=del_meta,
                    )
                    worker, spec_path = prepare_worker_spec(
                        store,
                        task=task,
                        vendor=target_vendor,
                        caller_peer=caller_peer,
                        model=del_meta["model"],
                        effort=del_meta["effort"],
                        resume_session=del_meta["resume_session"],
                        reuse_ref=reuse_ref,
                        readonly=del_meta["readonly"],
                        extra_instructions=del_meta["notes"],
                        custom_cmd=del_meta["custom_cmd"],
                        perm_mode=del_meta["perm_mode"],
                        allow_cmds=del_meta["allow_cmds"],
                    )
                    # Emit explicit DISPATCH creation event attributed to the source session!
                    in_ptrs = body.get("input_ptrs") or []
                    first_ptr = str(body.get("contract_ptr") or (in_ptrs[0] if in_ptrs else "-")) or "-"
                    chk_tag = f"{task['kind']}:reuse" if reused_w else (f"{task['kind']}:ui" if via_ui else task["kind"])
                    dispatch_verb = f"Reused @{worker['peer_id']}" if reused_w else f"Spawned {worker['vendor']}"
                    store.send_message(
                        from_peer=caller_peer,
                        to_peer=worker["peer_id"],
                        kind="DISPATCH",
                        task_id=task["task_id"],
                        ptr=first_ptr,
                        check_badge=chk_tag,
                        summary=f"{dispatch_verb} ({del_meta['model'] or 'default'}): {task['title']}",
                    )
                    if not body.get("defer_launch"):
                        launch_detached_supervisor(spec_path, store.home_dir, worker["peer_id"])
                    return self._send_json(
                        {"ok": True, "task": task, "worker": worker, "spec_path": str(spec_path)}
                    )

                if path == "/api/tasks/retry":
                    tid = str(body["task_id"])
                    task = store.get_task(tid)
                    if not task:
                        return self._send_json({"ok": False, "error": f"Task {tid} not found"}, 404)
                    tmeta = json.loads(task.get("meta_json") or "{}")
                    prev_workers = [w for w in store.list_workers(limit=80) if w["task_id"] == tid]
                    prev_w = prev_workers[0] if prev_workers else {}
                    vendor = str(body.get("to_vendor") or tmeta.get("to_vendor") or prev_w.get("vendor") or "agy")
                    notes = str(body.get("notes") or tmeta.get("notes") or "")
                    if not notes and prev_w.get("cmd_json"):
                        # Recover Focus notes from legacy task worker prompt if present
                        for arg in json.loads(prev_w["cmd_json"]):
                            if "Focus notes: " in str(arg):
                                notes = str(arg).split("Focus notes: ", 1)[1].split("\nOutput format rules:", 1)[0].strip()
                                break
                    # Do not reuse a session_ref from a failed/denied turn unless explicitly requested
                    was_bad = task.get("status") in ("failed", "blocked") or "jetski: no output" in str(task.get("verdict") or "")
                    resume_sid = str(
                        body.get("resume_session")
                        or tmeta.get("resume_session")
                        or ("" if was_bad else prev_w.get("session_ref") or "")
                    )
                    retry_caller = str(body.get("caller_peer") or task.get("creator_peer") or "user").lstrip("@")
                    aliases = resolve_initiator_aliases(
                        store.list_peers(), [task], discover_local_sessions(max_recent=12)
                    )
                    retry_caller = aliases.get(retry_caller, retry_caller)
                    retry_perm_mode = str(body.get("perm_mode") or tmeta.get("perm_mode") or "")
                    retry_allow_cmds = body.get("allow_cmds") if body.get("allow_cmds") is not None else (tmeta.get("allow_cmds") or "")
                    worker, spec_path = prepare_worker_spec(
                        store,
                        task=task,
                        vendor=vendor,
                        caller_peer=retry_caller,
                        model=str(body.get("model") or tmeta.get("model") or ""),
                        effort=str(body.get("effort") or tmeta.get("effort") or ""),
                        resume_session=resume_sid,
                        readonly=tmeta.get("readonly"),
                        extra_instructions=notes,
                        custom_cmd=str(tmeta.get("custom_cmd") or ""),
                        perm_mode=retry_perm_mode,
                        allow_cmds=retry_allow_cmds,
                    )
                    t_ptrs = json.loads(task.get("input_ptrs_json") or "[]")
                    store.send_message(
                        from_peer=retry_caller,
                        to_peer=worker["peer_id"],
                        kind="DISPATCH",
                        task_id=tid,
                        ptr=str(task.get("contract_ptr") or (t_ptrs[0] if t_ptrs else "-")) or "-",
                        check_badge="retry",
                        summary=f"Retried {tid} on {worker['vendor']}: {task['title']}",
                    )
                    if not body.get("defer_launch"):
                        launch_detached_supervisor(spec_path, store.home_dir, worker["peer_id"])
                    return self._send_json(
                        {"ok": True, "task": task, "worker": worker, "spec_path": str(spec_path)}
                    )

                if path == "/api/workers/stop":
                    w = stop_worker(store, str(body["worker_id"]))
                    return self._send_json({"ok": True, "worker": w})

                if path == "/api/leases/acquire":
                    ok, rec = store.acquire_lease(
                        path_pattern=str(body["path_pattern"]),
                        workspace=str(body.get("workspace") or ""),
                        owner_peer=str(body["owner_peer"]).lstrip("@"),
                        task_id=str(body.get("task_id") or "-"),
                        mode=str(body.get("mode") or "exclusive"),
                        ttl_s=int(body.get("ttl_s") or 300),
                    )
                    return self._send_json({"ok": ok, "lease": rec}, 200 if ok else 409)

                if path == "/api/leases/release":
                    n = store.release_leases(
                        owner_peer=body.get("owner_peer"),
                        task_id=body.get("task_id"),
                        lease_id=int(body["lease_id"]) if body.get("lease_id") is not None else None,
                    )
                    return self._send_json({"ok": True, "released": n})

                if path == "/api/notify":
                    peer_id = str(body.get("peer_id") or "peer").lstrip("@") or "peer"
                    raw_ev = str(body.get("event") or "done").strip().lower()
                    if raw_ev in ("input", "needs_input", "needs_user", "question"):
                        event = "input"
                    elif raw_ev in ("done", "finished", "complete", "completed"):
                        event = "done"
                    else:
                        return self._send_json(
                            {"ok": False, "error": f"Invalid event '{raw_ev}'. Use 'done' or 'input'."},
                            400,
                        )
                    summary = str(body.get("summary") or "").strip()
                    if not summary:
                        summary = "Input required from user" if event == "input" else "Work completed"
                    task_id = str(body.get("task_id") or "-").strip() or "-"
                    ptr = str(body.get("ptr") or "-").strip() or "-"
                    options = body.get("options") if isinstance(body.get("options"), list) else []
                    open_gate = bool(body.get("open_gate")) or (event == "input" and len(options) > 0)
                    urgency = str(body.get("urgency") or "").strip().lower()

                    existing_p = next((p for p in store.list_peers() if p["peer_id"] == peer_id), None)
                    store.upsert_peer(
                        peer_id=peer_id,
                        vendor=str(body.get("vendor") or (existing_p or {}).get("vendor") or "cli"),
                        role=str((existing_p or {}).get("role") or "lead"),
                        transport=str((existing_p or {}).get("transport") or "cli"),
                        session_id=str((existing_p or {}).get("session_id") or ""),
                        pid=int((existing_p or {}).get("pid") or 0),
                        cwd=str(body.get("workspace") or (existing_p or {}).get("cwd") or ""),
                        git_branch=str((existing_p or {}).get("git_branch") or ""),
                        model=str((existing_p or {}).get("model") or ""),
                        status="waiting" if event == "input" else "idle",
                    )

                    gate = None
                    msg = None
                    if event == "input" and open_gate:
                        gate = store.create_gate(
                            peer_id=peer_id,
                            question=summary,
                            task_id=task_id,
                            options=[str(x).strip() for x in options if str(x).strip()],
                            context_ptr=ptr,
                            timeout_s=int(body.get("timeout_s") or 600),
                        )
                        notified, via = True, "gate"
                    else:
                        msg = store.send_message(
                            from_peer=peer_id,
                            to_peer="user",
                            kind="NEEDS_USER" if event == "input" else "DONE",
                            task_id=task_id,
                            ptr=ptr,
                            check_badge="input" if event == "input" else "done",
                            summary=summary,
                        )
                        notified, via = notify_agent_event(
                            event=event,
                            peer_id=peer_id,
                            summary=summary,
                            task_id=task_id,
                            ptr=ptr,
                            dashboard_url=str(service_meta.get("url") or ""),
                            urgency=urgency,
                        )
                    return self._send_json(
                        {
                            "ok": True,
                            "event": event,
                            "peer_id": peer_id,
                            "notified": notified,
                            "via": via,
                            "message": msg,
                            "gate": gate,
                        }
                    )

                if path == "/api/gates/ask":
                    gate = store.create_gate(
                        peer_id=str(body["peer_id"]).lstrip("@"),
                        question=str(body["question"]),
                        task_id=str(body.get("task_id") or "-"),
                        options=body.get("options") or [],
                        context_ptr=str(body.get("context_ptr") or "-"),
                        timeout_s=int(body.get("timeout_s") or 600),
                    )
                    return self._send_json({"ok": True, "gate": gate})

                if path == "/api/gates/resolve":
                    # Enforce ModStage rule: agents cannot self-approve human gates without ui_secret!
                    provided_sec = self.headers.get("X-Desk-Human-Token") or str(body.get("ui_secret") or "")
                    if not secrets.compare_digest(provided_sec, ui_secret):
                        return self._send_json(
                            {
                                "ok": False,
                                "error": "ERR_HUMAN_ONLY: Agents cannot self-approve needs_user gates. Resolve from the Agent Desk UI or `desk gate-resolve --human`.",
                            },
                            403,
                        )
                    gate = store.resolve_gate(
                        gate_id=int(body["gate_id"]),
                        decision=str(body["decision"]),
                        decided_by=str(body.get("decided_by") or "human"),
                    )
                    return self._send_json({"ok": True, "gate": gate})

                return self._send_json({"ok": False, "error": f"Unknown POST {path}"}, 404)
            except ProtocolError as pexc:
                return self._send_json({"ok": False, "error": str(pexc)}, 422)
            except KeyError as kexc:
                return self._send_json({"ok": False, "error": f"Missing or unknown key: {kexc}"}, 400)
            except Exception as exc:
                return self._send_json({"ok": False, "error": str(exc)}, 500)

    return DeskRequestHandler


def run_daemon(home_dir: Optional[Path] = None, preferred_port: int = DEFAULT_BASE_PORT) -> None:
    hdir = home_dir or get_home_dir()
    flock_path = hdir / "daemon.flock"
    flock_fd = os.open(str(flock_path), os.O_CREAT | os.O_RDWR, 0o600)
    if fcntl is not None:
        try:
            fcntl.flock(flock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # Another daemon instance already holds the live flock
            return
    elif msvcrt is not None:
        try:
            os.write(flock_fd, b"1")
            os.lseek(flock_fd, 0, os.SEEK_SET)
            msvcrt.locking(flock_fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return

    store = DeskStore(hdir)
    ui_secret = _get_or_create_ui_secret(hdir)
    service_meta: Dict[str, Any] = {
        "pid": os.getpid(),
        "host": "127.0.0.1",
        "port": 0,
        "url": "",
        "started_at": time.time(),
        "home_dir": str(hdir),
    }
    handler_cls = build_handler(store, service_meta, ui_secret)
    httpd, actual_port = _bind_available_server("127.0.0.1", preferred_port, handler_cls)
    service_meta["port"] = actual_port
    service_meta["url"] = f"http://127.0.0.1:{actual_port}"

    tmp_sf = hdir / "service.json.tmp"
    fin_sf = hdir / "service.json"
    tmp_sf.write_text(json.dumps(service_meta, indent=2), encoding="utf-8")
    os.replace(str(tmp_sf), str(fin_sf))

    # Background fail-closed gate sweeper
    def _sweeper() -> None:
        while True:
            time.sleep(15.0)
            try:
                store.expire_stale_gates()
            except Exception:
                pass

    threading.Thread(target=_sweeper, name="desk-sweeper", daemon=True).start()

    try:
        httpd.serve_forever()
    finally:
        try:
            if fin_sf.exists():
                fin_sf.unlink()
        except OSError:
            pass


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Agent Desk local service daemon")
    ap.add_argument("--port", type=int, default=int(os.environ.get("AGENT_DESK_PORT") or DEFAULT_BASE_PORT))
    ap.add_argument("--home", default="")
    args = ap.parse_args()
    run_daemon(home_dir=get_home_dir(args.home) if args.home else None, preferred_port=args.port)


if __name__ == "__main__":
    main()

"""SQLite WAL state store for Agent Desk (<1 ms local concurrency, zero external deps)."""

from __future__ import annotations

import fnmatch
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .notifier import notify_action_needed
from .protocol import VALID_TASK_KINDS, pack_message


def get_home_dir(override: Optional[str] = None) -> Path:
    raw = override or os.environ.get("AGENT_DESK_HOME") or os.path.expanduser("~/.agent-desk")
    p = Path(raw).expanduser().resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


class DeskStore:
    """Thread-safe / multiprocess-safe SQLite WAL store."""

    def __init__(self, home_dir: Optional[Path] = None) -> None:
        self.home_dir = home_dir or get_home_dir()
        self.home_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir = self.home_dir / "artifacts"
        self.workers_dir = self.home_dir / "workers"
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.workers_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.home_dir / "desk.db"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS peers (
                    peer_id TEXT PRIMARY KEY,
                    vendor TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'worker',
                    transport TEXT NOT NULL DEFAULT 'cli',
                    session_id TEXT NOT NULL DEFAULT '',
                    pid INTEGER NOT NULL DEFAULT 0,
                    cwd TEXT NOT NULL DEFAULT '',
                    git_branch TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'idle',
                    registered_at REAL NOT NULL,
                    last_seen_at REAL NOT NULL,
                    meta_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    creator_peer TEXT NOT NULL DEFAULT 'user',
                    assignee_peer TEXT NOT NULL DEFAULT '',
                    workspace TEXT NOT NULL DEFAULT '',
                    contract_ptr TEXT NOT NULL DEFAULT '',
                    input_ptrs_json TEXT NOT NULL DEFAULT '[]',
                    result_ptr TEXT NOT NULL DEFAULT '',
                    verdict TEXT NOT NULL DEFAULT '',
                    check_cmd TEXT NOT NULL DEFAULT '',
                    check_status TEXT NOT NULL DEFAULT 'na',
                    diff_stat TEXT NOT NULL DEFAULT '',
                    priority INTEGER NOT NULL DEFAULT 2,
                    created_at REAL NOT NULL,
                    started_at REAL NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL,
                    done_at REAL NOT NULL DEFAULT 0,
                    roundtrip_s REAL NOT NULL DEFAULT 0,
                    meta_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS messages (
                    msg_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL DEFAULT '-',
                    from_peer TEXT NOT NULL,
                    to_peer TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    wire_text TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    ptr TEXT NOT NULL DEFAULT '-',
                    check_badge TEXT NOT NULL DEFAULT '-',
                    raw_chars INTEGER NOT NULL DEFAULT 0,
                    wire_chars INTEGER NOT NULL DEFAULT 0,
                    est_tokens INTEGER NOT NULL DEFAULT 0,
                    saved_tokens INTEGER NOT NULL DEFAULT 0,
                    is_state_change INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    first_read_at REAL NOT NULL DEFAULT 0,
                    delivery_ms REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS message_reads (
                    msg_id INTEGER NOT NULL,
                    peer_id TEXT NOT NULL,
                    read_at REAL NOT NULL,
                    PRIMARY KEY (msg_id, peer_id)
                );

                CREATE TABLE IF NOT EXISTS leases (
                    lease_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fence INTEGER NOT NULL DEFAULT 1,
                    path_pattern TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    owner_peer TEXT NOT NULL,
                    task_id TEXT NOT NULL DEFAULT '-',
                    mode TEXT NOT NULL DEFAULT 'exclusive',
                    created_at REAL NOT NULL,
                    renewed_at REAL NOT NULL DEFAULT 0,
                    expires_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS gates (
                    gate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL DEFAULT '-',
                    peer_id TEXT NOT NULL,
                    question TEXT NOT NULL,
                    options_json TEXT NOT NULL DEFAULT '[]',
                    context_ptr TEXT NOT NULL DEFAULT '-',
                    status TEXT NOT NULL DEFAULT 'open',
                    decision TEXT NOT NULL DEFAULT '',
                    decided_by TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL DEFAULT 0,
                    resolved_at REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS workers (
                    worker_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL DEFAULT '-',
                    vendor TEXT NOT NULL,
                    peer_id TEXT NOT NULL,
                    session_ref TEXT NOT NULL DEFAULT '',
                    cmd_json TEXT NOT NULL DEFAULT '[]',
                    cwd TEXT NOT NULL DEFAULT '',
                    pid INTEGER NOT NULL DEFAULT 0,
                    log_path TEXT NOT NULL DEFAULT '',
                    artifact_path TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'running',
                    exit_code INTEGER,
                    started_at REAL NOT NULL,
                    finished_at REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS hook_metrics (
                    metric_key TEXT PRIMARY KEY,
                    metric_val INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_messages_to ON messages(to_peer, msg_id);
                CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, updated_at);
                CREATE INDEX IF NOT EXISTS idx_leases_ws ON leases(workspace, expires_at);
                CREATE INDEX IF NOT EXISTS idx_gates_status ON gates(status, created_at);
                """
            )
        finally:
            conn.close()

    def bump_metric(self, key: str, delta: int = 1) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO hook_metrics(metric_key, metric_val) VALUES (?, ?)
                ON CONFLICT(metric_key) DO UPDATE SET metric_val = metric_val + excluded.metric_val
                """,
                (key, delta),
            )
        finally:
            conn.close()

    # -------------------- PEERS --------------------

    def upsert_peer(
        self,
        *,
        peer_id: str,
        vendor: str,
        role: str = "worker",
        transport: str = "cli",
        session_id: str = "",
        pid: int = 0,
        cwd: str = "",
        git_branch: str = "",
        model: str = "",
        status: str = "idle",
        meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        conn = self._connect()
        try:
            existing = conn.execute(
                "SELECT registered_at, meta_json FROM peers WHERE peer_id = ?", (peer_id,)
            ).fetchone()
            reg_at = existing["registered_at"] if existing else now
            merged_meta = json.loads(existing["meta_json"]) if existing else {}
            if meta:
                merged_meta.update(meta)
            conn.execute(
                """
                INSERT INTO peers(
                    peer_id, vendor, role, transport, session_id, pid, cwd, git_branch,
                    model, status, registered_at, last_seen_at, meta_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(peer_id) DO UPDATE SET
                    vendor = excluded.vendor,
                    role = CASE WHEN excluded.role != '' THEN excluded.role ELSE peers.role END,
                    transport = CASE WHEN excluded.transport != '' THEN excluded.transport ELSE peers.transport END,
                    session_id = CASE WHEN excluded.session_id != '' THEN excluded.session_id ELSE peers.session_id END,
                    pid = CASE WHEN excluded.pid > 0 THEN excluded.pid ELSE peers.pid END,
                    cwd = CASE WHEN excluded.cwd != '' THEN excluded.cwd ELSE peers.cwd END,
                    git_branch = CASE WHEN excluded.git_branch != '' THEN excluded.git_branch ELSE peers.git_branch END,
                    model = CASE WHEN excluded.model != '' THEN excluded.model ELSE peers.model END,
                    status = excluded.status,
                    last_seen_at = excluded.last_seen_at,
                    meta_json = excluded.meta_json
                """,
                (
                    peer_id,
                    vendor,
                    role,
                    transport,
                    session_id,
                    pid,
                    cwd,
                    git_branch,
                    model,
                    status,
                    reg_at,
                    now,
                    json.dumps(merged_meta),
                ),
            )
            row = conn.execute("SELECT * FROM peers WHERE peer_id = ?", (peer_id,)).fetchone()
            return dict(row)
        finally:
            conn.close()

    def list_peers(self) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM peers ORDER BY last_seen_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                unread = conn.execute(
                    """
                    SELECT COUNT(*) AS c FROM messages m
                    WHERE (m.to_peer = ? OR m.to_peer = '@all' OR m.to_peer = 'all')
                      AND m.from_peer != ?
                      AND NOT EXISTS (
                          SELECT 1 FROM message_reads mr WHERE mr.msg_id = m.msg_id AND mr.peer_id = ?
                      )
                    """,
                    (d["peer_id"], d["peer_id"], d["peer_id"]),
                ).fetchone()["c"]
                d["unread_count"] = unread
                out.append(d)
            return out
        finally:
            conn.close()

    # -------------------- TASKS --------------------

    def _next_task_id(self, conn: sqlite3.Connection) -> str:
        row = conn.execute("SELECT COUNT(*) AS c FROM tasks").fetchone()
        idx = (row["c"] if row else 0) + 1
        while True:
            tid = f"T-{idx:03d}"
            exists = conn.execute("SELECT 1 FROM tasks WHERE task_id = ?", (tid,)).fetchone()
            if not exists:
                return tid
            idx += 1

    def create_task(
        self,
        *,
        kind: str,
        title: str,
        creator_peer: str = "user",
        assignee_peer: str = "",
        workspace: str = "",
        contract_ptr: str = "",
        input_ptrs: Optional[List[str]] = None,
        check_cmd: str = "",
        priority: int = 2,
        leases: Optional[List[str]] = None,
        lease_ttl_s: int = 1800,
        emit_dispatch_msg: bool = True,
        meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        norm_kind = (kind or "research").strip().lower()
        if norm_kind not in VALID_TASK_KINDS:
            norm_kind = "research"
        now = time.time()
        ws = str(Path(workspace).resolve()) if workspace else os.getcwd()
        ptrs = [p for p in (input_ptrs or []) if p]

        conn = self._connect()
        try:
            task_id = self._next_task_id(conn)
            status = "running" if assignee_peer else "queued"
            started_at = now if assignee_peer else 0.0
            conn.execute(
                """
                INSERT INTO tasks(
                    task_id, kind, title, status, creator_peer, assignee_peer,
                    workspace, contract_ptr, input_ptrs_json, check_cmd, priority,
                    created_at, started_at, updated_at, meta_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    norm_kind,
                    title.strip(),
                    status,
                    creator_peer,
                    assignee_peer,
                    ws,
                    contract_ptr.strip(),
                    json.dumps(ptrs),
                    check_cmd.strip(),
                    priority,
                    now,
                    started_at,
                    now,
                    json.dumps(meta or {}),
                ),
            )
            row = dict(conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone())
        finally:
            conn.close()

        if leases and assignee_peer:
            for pat in leases:
                self.acquire_lease(
                    path_pattern=pat,
                    workspace=ws,
                    owner_peer=assignee_peer,
                    task_id=task_id,
                    ttl_s=lease_ttl_s,
                )

        if emit_dispatch_msg and assignee_peer:
            ptr_str = ",".join(([contract_ptr] if contract_ptr else []) + ptrs)[:90] or "-"
            self.send_message(
                from_peer=creator_peer,
                to_peer=assignee_peer,
                kind="DISPATCH",
                task_id=task_id,
                ptr=ptr_str,
                check_badge=norm_kind,
                summary=title.strip(),
            )
        return row

    def update_task(
        self,
        task_id: str,
        *,
        status: Optional[str] = None,
        assignee_peer: Optional[str] = None,
        contract_ptr: Optional[str] = None,
        result_ptr: Optional[str] = None,
        verdict: Optional[str] = None,
        check_status: Optional[str] = None,
        diff_stat: Optional[str] = None,
        actor_peer: str = "peer",
        notify_peer: Optional[str] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        conn = self._connect()
        try:
            cur = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if not cur:
                raise KeyError(f"Task {task_id} not found")
            cur_d = dict(cur)
            new_status = status or cur_d["status"]
            started_at = cur_d["started_at"] or (now if new_status == "running" else 0.0)
            done_at = cur_d["done_at"]
            roundtrip_s = cur_d["roundtrip_s"]
            if new_status in ("done", "review") and not done_at:
                done_at = now
                roundtrip_s = round(max(0.0, now - cur_d["created_at"]), 3)

            conn.execute(
                """
                UPDATE tasks SET
                    status = ?,
                    assignee_peer = ?,
                    contract_ptr = ?,
                    result_ptr = ?,
                    verdict = ?,
                    check_status = ?,
                    diff_stat = ?,
                    started_at = ?,
                    updated_at = ?,
                    done_at = ?,
                    roundtrip_s = ?
                WHERE task_id = ?
                """,
                (
                    new_status,
                    assignee_peer if assignee_peer is not None else cur_d["assignee_peer"],
                    contract_ptr if contract_ptr is not None else cur_d["contract_ptr"],
                    result_ptr if result_ptr is not None else cur_d["result_ptr"],
                    verdict if verdict is not None else cur_d["verdict"],
                    check_status if check_status is not None else cur_d["check_status"],
                    diff_stat if diff_stat is not None else cur_d["diff_stat"],
                    started_at,
                    now,
                    done_at,
                    roundtrip_s,
                    task_id,
                ),
            )
            updated = dict(conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone())
        finally:
            conn.close()

        if new_status in ("done", "failed"):
            self.release_leases(owner_peer=actor_peer, task_id=task_id)

        target = notify_peer or updated["creator_peer"]
        if target and target != actor_peer and status in ("done", "review", "blocked", "failed"):
            tmeta: Dict[str, Any] = {}
            try:
                tmeta = json.loads(updated.get("meta_json") or "{}")
            except Exception:
                tmeta = {}
            is_user_prompt = bool(tmeta.get("user_prompt"))
            if is_user_prompt and status in ("done", "review"):
                msg_kind = "RESPONSE"
            else:
                msg_kind = (
                    "VERDICT"
                    if updated["kind"] in ("critique", "hole_hunt", "code_review", "research", "ideate") and status in ("done", "review")
                    else ("DONE" if status == "done" else "BLOCKED")
                )
            self.send_message(
                from_peer=actor_peer,
                to_peer=target,
                kind=msg_kind,
                task_id=task_id,
                ptr=updated["result_ptr"] or updated["contract_ptr"] or "-",
                check_badge=updated["check_status"] or "-",
                summary=updated["verdict"] or updated["title"],
            )
        if status in ("done", "review", "blocked", "failed"):
            if status in ("blocked", "failed"):
                ntitle = f"Task {status.upper()} ({task_id})"
                nevent = status
            elif status == "review":
                ntitle = f"Review Ready ({task_id})"
                nevent = "done"
            else:
                ntitle = f"Work Done ({task_id})"
                nevent = "done"
            notify_action_needed(
                title=ntitle,
                body=f"@{actor_peer}: {updated['verdict'] or updated['title']}",
                urgency="normal",
                dedupe_key=f"task:{task_id}:{status}",
                event=nevent,
            )
        return updated

    def list_tasks(self, status: Optional[str] = None, assignee: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            q = "SELECT * FROM tasks WHERE 1=1"
            params: List[Any] = []
            if status:
                q += " AND status = ?"
                params.append(status)
            if assignee:
                q += " AND assignee_peer = ?"
                params.append(assignee)
            q += " ORDER BY updated_at DESC"
            return [dict(r) for r in conn.execute(q, params).fetchall()]
        finally:
            conn.close()

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        conn = self._connect()
        try:
            r = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            return dict(r) if r else None
        finally:
            conn.close()

    def complete_user_prompt_task_on_reply(
        self,
        *,
        actor_peer: str,
        summary: str,
        ptr: str = "-",
        task_id: str = "-",
    ) -> Optional[Dict[str, Any]]:
        """Mark an open user_prompt task done when a live session replies directly to @user."""
        clean_actor = actor_peer.lstrip("@")
        now = time.time()
        conn = self._connect()
        try:
            row = None
            if task_id and task_id != "-":
                cand = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
                if cand and cand["status"] in ("running", "queued", "needs_user"):
                    row = cand
            if row is None:
                cands = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE assignee_peer = ? AND creator_peer IN ('user', 'human', 'desk-ui')
                      AND status IN ('running', 'queued', 'needs_user')
                    ORDER BY created_at DESC LIMIT 5
                    """,
                    (clean_actor,),
                ).fetchall()
                for c in cands:
                    try:
                        md = json.loads(c["meta_json"] or "{}")
                    except Exception:
                        md = {}
                    if md.get("user_prompt") or c["creator_peer"] == "user":
                        row = c
                        break
            if row is None:
                return None
            tid = row["task_id"]
            roundtrip_s = round(max(0.0, now - float(row["created_at"] or now)), 3)
            res_ptr = ptr if (ptr and ptr != "-") else (row["result_ptr"] or "")
            conn.execute(
                """
                UPDATE tasks SET
                    status = 'done',
                    result_ptr = ?,
                    verdict = ?,
                    check_status = 'ok',
                    updated_at = ?,
                    done_at = ?,
                    roundtrip_s = ?
                WHERE task_id = ?
                """,
                (res_ptr, (summary or "").strip()[:240], now, now, roundtrip_s, tid),
            )
            return dict(conn.execute("SELECT * FROM tasks WHERE task_id = ?", (tid,)).fetchone())
        finally:
            conn.close()

    def append_task_context(
        self,
        *,
        to_peer: str,
        from_peer: str,
        context_text: str,
        task_id: str = "-",
        ptrs: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Amend the previous message or active/latest task sent to `to_peer` with supplementary context & pointers."""
        clean_to = to_peer.lstrip("@")
        clean_from = from_peer.lstrip("@")
        in_ptrs = [p.strip() for p in (ptrs or []) if p and p.strip() and p.strip() != "-"]
        now = time.time()
        conn = self._connect()
        try:
            prev_msg_row = None
            if task_id and task_id != "-":
                prev_msg_row = conn.execute(
                    "SELECT * FROM messages WHERE to_peer = ? AND task_id = ? ORDER BY msg_id DESC LIMIT 1",
                    (clean_to, task_id),
                ).fetchone()
            if prev_msg_row is None and clean_from:
                sender_set = (
                    ("user", "human", "desk-ui")
                    if clean_from in ("user", "human", "desk-ui")
                    else (clean_from,)
                )
                ph = ",".join("?" for _ in sender_set)
                prev_msg_row = conn.execute(
                    f"SELECT * FROM messages WHERE to_peer = ? AND from_peer IN ({ph}) ORDER BY msg_id DESC LIMIT 1",
                    (clean_to, *sender_set),
                ).fetchone()
            if prev_msg_row is None:
                prev_msg_row = conn.execute(
                    "SELECT * FROM messages WHERE to_peer = ? ORDER BY msg_id DESC LIMIT 1",
                    (clean_to,),
                ).fetchone()
            prev_msg = dict(prev_msg_row) if prev_msg_row else None

            task_row = None
            eff_tid = (
                task_id
                if (task_id and task_id != "-")
                else (
                    str(prev_msg["task_id"])
                    if (prev_msg and prev_msg.get("task_id") not in (None, "", "-"))
                    else ""
                )
            )
            if eff_tid:
                task_row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (eff_tid,)).fetchone()
            if task_row is None:
                task_row = conn.execute(
                    """
                    SELECT * FROM tasks
                    WHERE assignee_peer = ? AND status IN ('running', 'queued', 'needs_user')
                    ORDER BY updated_at DESC LIMIT 1
                    """,
                    (clean_to,),
                ).fetchone()
            if task_row is None:
                task_row = conn.execute(
                    "SELECT * FROM tasks WHERE assignee_peer = ? ORDER BY updated_at DESC LIMIT 1",
                    (clean_to,),
                ).fetchone()

            updated_task = None
            if task_row is not None:
                tid = task_row["task_id"]
                try:
                    cur_ptrs = json.loads(task_row["input_ptrs_json"] or "[]")
                except Exception:
                    cur_ptrs = []
                for p in in_ptrs:
                    if p not in cur_ptrs:
                        cur_ptrs.append(p)
                try:
                    cur_meta = json.loads(task_row["meta_json"] or "{}")
                except Exception:
                    cur_meta = {}
                addenda = list(cur_meta.get("added_context") or [])
                addenda.append(
                    {
                        "from_peer": clean_from,
                        "text": context_text,
                        "ptrs": in_ptrs,
                        "prev_msg_id": prev_msg["msg_id"] if prev_msg else 0,
                        "ts": now,
                    }
                )
                cur_meta["added_context"] = addenda
                conn.execute(
                    "UPDATE tasks SET input_ptrs_json = ?, meta_json = ?, updated_at = ? WHERE task_id = ?",
                    (json.dumps(cur_ptrs), json.dumps(cur_meta), now, tid),
                )
                updated_task = dict(conn.execute("SELECT * FROM tasks WHERE task_id = ?", (tid,)).fetchone())

            return {"task": updated_task, "prev_message": prev_msg}
        finally:
            conn.close()

    # -------------------- MESSAGES --------------------

    def send_message(
        self,
        *,
        from_peer: str,
        to_peer: str,
        kind: str,
        summary: str,
        task_id: str = "-",
        ptr: str = "-",
        check_badge: str = "-",
    ) -> Dict[str, Any]:
        norm_to = to_peer.lstrip("@") if to_peer not in ("@all", "all") else "@all"
        packed = pack_message(
            kind=kind,
            summary=summary,
            task_id=task_id,
            ptr=ptr,
            check_badge=check_badge,
            artifacts_dir=self.artifacts_dir,
            sender=from_peer,
        )
        now = time.time()
        conn = self._connect()
        try:
            cur = conn.execute(
                """
                INSERT INTO messages(
                    task_id, from_peer, to_peer, kind, wire_text, summary, ptr, check_badge,
                    raw_chars, wire_chars, est_tokens, saved_tokens, is_state_change, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    packed.task_id,
                    from_peer,
                    norm_to,
                    packed.kind,
                    packed.wire_text,
                    packed.summary,
                    packed.ptr,
                    packed.check_badge,
                    packed.raw_chars,
                    packed.wire_chars,
                    packed.tokens,
                    packed.saved_tokens,
                    1 if packed.is_state_change else 0,
                    now,
                ),
            )
            row = dict(conn.execute("SELECT * FROM messages WHERE msg_id = ?", (cur.lastrowid,)).fetchone())
            row["spilled_path"] = packed.spilled_path
            return row
        finally:
            conn.close()

    def recv_unread_for_candidates(
        self,
        candidate_peers: List[str],
        *,
        mark_read: bool = True,
        only_kinds: Optional[List[str]] = None,
        limit: int = 12,
    ) -> List[Dict[str, Any]]:
        """Fetch unread messages across one or more peer aliases (e.g. adopted alias + session handle)."""
        cleaned = []
        for p in candidate_peers:
            cp = (p or "").strip().lstrip("@")
            if cp and cp not in cleaned:
                cleaned.append(cp)
        if not cleaned:
            return []
        now = time.time()
        conn = self._connect()
        try:
            placeholders = ",".join("?" for _ in cleaned)
            kind_clause = ""
            params: List[Any] = list(cleaned) + list(cleaned) + list(cleaned)
            if only_kinds:
                k_ph = ",".join("?" for _ in only_kinds)
                kind_clause = f" AND m.kind IN ({k_ph})"
                params.extend(only_kinds)
            params.append(limit)
            rows = conn.execute(
                f"""
                SELECT m.* FROM messages m
                WHERE (m.to_peer IN ({placeholders}) OR m.to_peer = '@all')
                  AND m.from_peer NOT IN ({placeholders})
                  AND NOT EXISTS (
                      SELECT 1 FROM message_reads mr
                      WHERE mr.msg_id = m.msg_id AND mr.peer_id IN ({placeholders})
                  )
                  {kind_clause}
                ORDER BY m.msg_id ASC
                LIMIT ?
                """,
                params,
            ).fetchall()
            out = [dict(r) for r in rows]
            if mark_read and out:
                for m in out:
                    for cp in cleaned:
                        conn.execute(
                            "INSERT OR IGNORE INTO message_reads(msg_id, peer_id, read_at) VALUES (?, ?, ?)",
                            (m["msg_id"], cp, now),
                        )
                    if m["first_read_at"] == 0:
                        dms = round(max(0.1, (now - m["created_at"]) * 1000.0), 2)
                        conn.execute(
                            "UPDATE messages SET first_read_at = ?, delivery_ms = ? WHERE msg_id = ?",
                            (now, dms, m["msg_id"]),
                        )
                        m["delivery_ms"] = dms
            return out
        finally:
            conn.close()

    def recv_unread(self, peer_id: str, mark_read: bool = True, limit: int = 20) -> List[Dict[str, Any]]:
        clean_peer = peer_id.lstrip("@")
        now = time.time()
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT m.* FROM messages m
                WHERE (m.to_peer = ? OR m.to_peer = '@all')
                  AND m.from_peer != ?
                  AND NOT EXISTS (
                      SELECT 1 FROM message_reads mr WHERE mr.msg_id = m.msg_id AND mr.peer_id = ?
                  )
                ORDER BY m.msg_id ASC
                LIMIT ?
                """,
                (clean_peer, clean_peer, clean_peer, limit),
            ).fetchall()
            out = [dict(r) for r in rows]
            if mark_read and out:
                for m in out:
                    conn.execute(
                        "INSERT OR IGNORE INTO message_reads(msg_id, peer_id, read_at) VALUES (?, ?, ?)",
                        (m["msg_id"], clean_peer, now),
                    )
                    if m["first_read_at"] == 0:
                        dms = round(max(0.1, (now - m["created_at"]) * 1000.0), 2)
                        conn.execute(
                            "UPDATE messages SET first_read_at = ?, delivery_ms = ? WHERE msg_id = ?",
                            (now, dms, m["msg_id"]),
                        )
                        m["delivery_ms"] = dms
            return out
        finally:
            conn.close()

    def list_messages(self, limit: int = 100, task_id: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM messages WHERE task_id = ? ORDER BY msg_id DESC LIMIT ?",
                    (task_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM messages ORDER BY msg_id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # -------------------- FILE LEASES & CONFLICT GUARD --------------------

    def acquire_lease(
        self,
        *,
        path_pattern: str,
        workspace: str,
        owner_peer: str,
        task_id: str = "-",
        mode: str = "exclusive",
        ttl_s: int = 300,
    ) -> Tuple[bool, Dict[str, Any]]:
        now = time.time()
        ttl_s = max(30, min(ttl_s, 3600))
        ws = str(Path(workspace).resolve()) if workspace else os.getcwd()
        norm_pat = self._normalize_rel_path(path_pattern, ws)
        conn = self._connect()
        try:
            conn.execute("DELETE FROM leases WHERE expires_at <= ?", (now,))
            active = conn.execute(
                "SELECT * FROM leases WHERE workspace = ? AND expires_at > ?",
                (ws, now),
            ).fetchall()
            for row in active:
                if row["owner_peer"] == owner_peer and row["path_pattern"] == norm_pat:
                    # Renew existing lease in place, keeping its fence
                    conn.execute(
                        "UPDATE leases SET renewed_at = ?, expires_at = ?, mode = ? WHERE lease_id = ?",
                        (now, now + ttl_s, mode, row["lease_id"]),
                    )
                    updated = dict(
                        conn.execute("SELECT * FROM leases WHERE lease_id = ?", (row["lease_id"],)).fetchone()
                    )
                    return True, updated
                if row["owner_peer"] == owner_peer:
                    continue
                if self._patterns_overlap(norm_pat, row["path_pattern"]):
                    if mode == "exclusive" or row["mode"] == "exclusive":
                        return False, dict(row)

            # Monotonic write-time fence counter (ModStage pattern)
            conn.execute(
                """
                INSERT INTO hook_metrics(metric_key, metric_val) VALUES ('fence_seq', 1)
                ON CONFLICT(metric_key) DO UPDATE SET metric_val = metric_val + 1
                """
            )
            fence = int(
                conn.execute("SELECT metric_val FROM hook_metrics WHERE metric_key = 'fence_seq'").fetchone()["metric_val"]
            )
            cur = conn.execute(
                """
                INSERT INTO leases(fence, path_pattern, workspace, owner_peer, task_id, mode, created_at, renewed_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (fence, norm_pat, ws, owner_peer, task_id, mode, now, now, now + ttl_s),
            )
            created = dict(conn.execute("SELECT * FROM leases WHERE lease_id = ?", (cur.lastrowid,)).fetchone())
            return True, created
        finally:
            conn.close()

    def renew_peer_leases(self, owner_peer: str, ttl_s: int = 300) -> int:
        now = time.time()
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE leases SET renewed_at = ?, expires_at = ? WHERE owner_peer = ? AND expires_at > ?",
                (now, now + ttl_s, owner_peer, now),
            )
            return cur.rowcount
        finally:
            conn.close()

    def check_write_conflict(
        self, file_path: str, workspace: str, actor_peer: str, expected_fence: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        now = time.time()
        ws = str(Path(workspace).resolve()) if workspace else os.getcwd()
        rel = self._normalize_rel_path(file_path, ws)
        conn = self._connect()
        try:
            active = conn.execute(
                "SELECT * FROM leases WHERE workspace = ? AND expires_at > ?",
                (ws, now),
            ).fetchall()
            own_newest_fence = 0
            for row in active:
                if self._patterns_overlap(rel, row["path_pattern"]):
                    if row["owner_peer"] != actor_peer and row["mode"] == "exclusive":
                        return dict(row)
                    if row["owner_peer"] == actor_peer:
                        own_newest_fence = max(own_newest_fence, int(row["fence"]))
            if expected_fence is not None and own_newest_fence > 0 and expected_fence < own_newest_fence:
                return {"reason": "stale_fence", "expected_fence": expected_fence, "current_fence": own_newest_fence}
            return None
        finally:
            conn.close()

    def handoff_task(
        self,
        *,
        task_id: str,
        from_peer: str,
        to_peer: str,
        ptr: str,
        summary: str,
        transfer_leases: bool = True,
    ) -> Dict[str, Any]:
        """Atomic 1-step handoff: transfer or release leases + assign task + send HANDOFF pointer."""
        now = time.time()
        conn = self._connect()
        try:
            if transfer_leases and to_peer and to_peer not in ("@all", "user"):
                conn.execute(
                    "UPDATE leases SET owner_peer = ?, renewed_at = ?, expires_at = ? WHERE owner_peer = ? AND task_id = ?",
                    (to_peer.lstrip("@"), now, now + 600, from_peer, task_id),
                )
            else:
                conn.execute("DELETE FROM leases WHERE owner_peer = ? AND task_id = ?", (from_peer, task_id))
            if task_id and task_id != "-":
                conn.execute(
                    "UPDATE tasks SET assignee_peer = ?, result_ptr = CASE WHEN ? != '-' THEN ? ELSE result_ptr END, updated_at = ? WHERE task_id = ?",
                    (to_peer.lstrip("@"), ptr, ptr, now, task_id),
                )
        finally:
            conn.close()
        return self.send_message(
            from_peer=from_peer,
            to_peer=to_peer,
            kind="HANDOFF",
            task_id=task_id,
            ptr=ptr,
            check_badge="lease-xfer" if transfer_leases else "lease-rel",
            summary=summary,
        )

    def release_leases(self, owner_peer: Optional[str] = None, task_id: Optional[str] = None, lease_id: Optional[int] = None) -> int:
        conn = self._connect()
        try:
            if lease_id is not None:
                cur = conn.execute("DELETE FROM leases WHERE lease_id = ?", (lease_id,))
            elif owner_peer and task_id:
                cur = conn.execute("DELETE FROM leases WHERE owner_peer = ? AND task_id = ?", (owner_peer, task_id))
            elif owner_peer:
                cur = conn.execute("DELETE FROM leases WHERE owner_peer = ?", (owner_peer,))
            elif task_id:
                cur = conn.execute("DELETE FROM leases WHERE task_id = ?", (task_id,))
            else:
                return 0
            return cur.rowcount
        finally:
            conn.close()

    def list_leases(self) -> List[Dict[str, Any]]:
        now = time.time()
        conn = self._connect()
        try:
            conn.execute("DELETE FROM leases WHERE expires_at <= ?", (now,))
            rows = conn.execute("SELECT * FROM leases ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    @staticmethod
    def _normalize_rel_path(path_or_pat: str, workspace: str) -> str:
        p = path_or_pat.strip()
        try:
            abs_ws = Path(workspace).resolve()
            cand = Path(p)
            if cand.is_absolute():
                return str(cand.resolve().relative_to(abs_ws))
        except Exception:
            pass
        return p.lstrip("./")

    @staticmethod
    def _patterns_overlap(a: str, b: str) -> bool:
        if a == b:
            return True
        if fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a):
            return True
        # Directory prefix check
        a_dir = a.rstrip("/") + "/"
        b_dir = b.rstrip("/") + "/"
        return a.startswith(b_dir) or b.startswith(a_dir)

    # -------------------- HUMAN DECISION GATES (needs_user) --------------------

    def create_gate(
        self,
        *,
        peer_id: str,
        question: str,
        task_id: str = "-",
        options: Optional[List[str]] = None,
        context_ptr: str = "-",
        timeout_s: int = 600,
    ) -> Dict[str, Any]:
        now = time.time()
        exp = now + max(60, timeout_s)
        conn = self._connect()
        try:
            cur = conn.execute(
                """
                INSERT INTO gates(task_id, peer_id, question, options_json, context_ptr, status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, 'open', ?, ?)
                """,
                (task_id, peer_id, question.strip(), json.dumps(options or []), context_ptr, now, exp),
            )
            gate = dict(conn.execute("SELECT * FROM gates WHERE gate_id = ?", (cur.lastrowid,)).fetchone())
            if task_id and task_id != "-":
                conn.execute(
                    "UPDATE tasks SET status = 'needs_user', updated_at = ? WHERE task_id = ?",
                    (now, task_id),
                )
        finally:
            conn.close()

        self.send_message(
            from_peer=peer_id,
            to_peer="user",
            kind="NEEDS_USER",
            task_id=task_id,
            ptr=context_ptr,
            check_badge=f"G-{gate['gate_id']}",
            summary=question.strip(),
        )
        notify_action_needed(
            title=f"Decision Needed (G-{gate['gate_id']})",
            body=f"@{peer_id} [{task_id}]: {question.strip()}",
            urgency="critical",
            dedupe_key=f"gate:{gate['gate_id']}",
        )
        return gate

    def expire_stale_gates(self) -> List[Dict[str, Any]]:
        """Fail-closed expiry for unanswered human gates (ModStage pattern)."""
        now = time.time()
        expired: List[Dict[str, Any]] = []
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM gates WHERE status = 'open' AND expires_at > 0 AND expires_at <= ?",
                (now,),
            ).fetchall()
            for r in rows:
                conn.execute(
                    """
                    UPDATE gates SET status = 'denied_timeout', decision = 'DENIED (fail-closed timeout)',
                    decided_by = 'timeout', resolved_at = ? WHERE gate_id = ?
                    """,
                    (now, r["gate_id"]),
                )
                if r["task_id"] and r["task_id"] != "-":
                    conn.execute(
                        "UPDATE tasks SET status = 'blocked', updated_at = ? WHERE task_id = ? AND status = 'needs_user'",
                        (now, r["task_id"]),
                    )
                expired.append(dict(r))
        finally:
            conn.close()
        for g in expired:
            self.send_message(
                from_peer="system",
                to_peer=g["peer_id"],
                kind="ANSWER",
                task_id=g["task_id"],
                ptr=g["context_ptr"],
                check_badge=f"G-{g['gate_id']}:timeout",
                summary="DENIED (fail-closed timeout waiting for human)",
            )
        return expired

    def resolve_gate(self, gate_id: int, decision: str, decided_by: str = "human") -> Dict[str, Any]:
        now = time.time()
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM gates WHERE gate_id = ?", (gate_id,)).fetchone()
            if not row:
                raise KeyError(f"Gate {gate_id} not found")
            conn.execute(
                """
                UPDATE gates SET status = 'resolved', decision = ?, decided_by = ?, resolved_at = ?
                WHERE gate_id = ?
                """,
                (decision.strip(), decided_by, now, gate_id),
            )
            gate = dict(conn.execute("SELECT * FROM gates WHERE gate_id = ?", (gate_id,)).fetchone())
            if gate["task_id"] and gate["task_id"] != "-":
                conn.execute(
                    "UPDATE tasks SET status = 'running', updated_at = ? WHERE task_id = ? AND status = 'needs_user'",
                    (now, gate["task_id"]),
                )
        finally:
            conn.close()

        self.send_message(
            from_peer=decided_by,
            to_peer=gate["peer_id"],
            kind="ANSWER",
            task_id=gate["task_id"],
            ptr=gate["context_ptr"],
            check_badge=f"G-{gate_id}:resolved",
            summary=decision.strip(),
        )
        return gate

    def list_gates(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            if status:
                rows = conn.execute(
                    "SELECT * FROM gates WHERE status = ? ORDER BY created_at DESC", (status,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM gates ORDER BY created_at DESC LIMIT 50").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # -------------------- WORKERS --------------------

    def upsert_worker(
        self,
        *,
        worker_id: str,
        task_id: str,
        vendor: str,
        peer_id: str,
        session_ref: str = "",
        cmd: Optional[List[str]] = None,
        cwd: str = "",
        pid: int = 0,
        log_path: str = "",
        artifact_path: str = "",
        status: str = "running",
        exit_code: Optional[int] = None,
        finished_at: float = 0.0,
    ) -> Dict[str, Any]:
        now = time.time()
        conn = self._connect()
        try:
            existing = conn.execute("SELECT started_at FROM workers WHERE worker_id = ?", (worker_id,)).fetchone()
            st_at = existing["started_at"] if existing else now
            conn.execute(
                """
                INSERT INTO workers(
                    worker_id, task_id, vendor, peer_id, session_ref, cmd_json, cwd,
                    pid, log_path, artifact_path, status, exit_code, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(worker_id) DO UPDATE SET
                    pid = CASE WHEN excluded.pid > 0 THEN excluded.pid ELSE workers.pid END,
                    session_ref = CASE WHEN excluded.session_ref != '' THEN excluded.session_ref ELSE workers.session_ref END,
                    status = excluded.status,
                    exit_code = COALESCE(excluded.exit_code, workers.exit_code),
                    finished_at = CASE WHEN excluded.finished_at > 0 THEN excluded.finished_at ELSE workers.finished_at END
                """,
                (
                    worker_id,
                    task_id,
                    vendor,
                    peer_id,
                    session_ref,
                    json.dumps(cmd or []),
                    cwd,
                    pid,
                    log_path,
                    artifact_path,
                    status,
                    exit_code,
                    st_at,
                    finished_at,
                ),
            )
            return dict(conn.execute("SELECT * FROM workers WHERE worker_id = ?", (worker_id,)).fetchone())
        finally:
            conn.close()

    def list_workers(self, limit: int = 40) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM workers ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    # -------------------- TELEMETRY --------------------

    def compute_telemetry(self, session_tokens_total: int = 0) -> Dict[str, Any]:
        conn = self._connect()
        try:
            m = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_msgs,
                    COALESCE(SUM(est_tokens), 0) AS wire_tokens,
                    COALESCE(SUM(saved_tokens), 0) AS saved_tokens,
                    COALESCE(AVG(est_tokens), 0) AS avg_msg_tokens,
                    COALESCE(SUM(is_state_change), 0) AS state_change_msgs,
                    COALESCE(AVG(CASE WHEN delivery_ms > 0 THEN delivery_ms END), 0) AS avg_delivery_ms
                FROM messages
                """
            ).fetchone()
            t = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_tasks,
                    COALESCE(SUM(CASE WHEN status IN ('running', 'queued') THEN 1 ELSE 0 END), 0) AS active_tasks,
                    COALESCE(SUM(CASE WHEN status = 'needs_user' THEN 1 ELSE 0 END), 0) AS needs_user_tasks,
                    COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done_tasks,
                    COALESCE(AVG(CASE WHEN roundtrip_s > 0 THEN roundtrip_s END), 0) AS avg_roundtrip_s
                FROM tasks
                """
            ).fetchone()
            hm = {
                r["metric_key"]: r["metric_val"]
                for r in conn.execute("SELECT * FROM hook_metrics").fetchall()
            }
            total_msgs = int(m["total_msgs"] or 0)
            wire_tokens = int(m["wire_tokens"] or 0)
            state_changes = int(m["state_change_msgs"] or 0)
            signal_ratio = round((state_changes / total_msgs), 3) if total_msgs > 0 else 1.0
            denom = max(1, session_tokens_total + wire_tokens) if session_tokens_total > 0 else 0
            comm_overhead_pct = round((wire_tokens / denom) * 100.0, 3) if denom > 0 else 0.0

            return {
                "total_messages": total_msgs,
                "wire_tokens": wire_tokens,
                "saved_tokens_by_spill": int(m["saved_tokens"] or 0),
                "avg_msg_tokens": round(float(m["avg_msg_tokens"] or 0.0), 1),
                "target_max_msg_tokens": 40,
                "signal_ratio": signal_ratio,
                "chatty_warning": (total_msgs >= 4 and signal_ratio < 0.65),
                "avg_delivery_ms": round(float(m["avg_delivery_ms"] or 0.0), 2),
                "avg_roundtrip_s": round(float(t["avg_roundtrip_s"] or 0.0), 2),
                "session_tokens_observed": session_tokens_total,
                "comm_overhead_pct": comm_overhead_pct,
                "zero_token_hook_checks": hm.get("empty_hook_checks", 0),
                "blocked_conflict_writes": hm.get("blocked_conflict_writes", 0),
                "total_tasks": int(t["total_tasks"] or 0),
                "active_tasks": int(t["active_tasks"] or 0),
                "needs_user_tasks": int(t["needs_user_tasks"] or 0),
                "done_tasks": int(t["done_tasks"] or 0),
            }
        finally:
            conn.close()

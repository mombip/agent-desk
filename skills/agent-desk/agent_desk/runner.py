"""Async cross-vendor worker runner, detached supervisor, & zero-token script diff/test summarizer."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from .inspector import find_vendor_cli, get_spawn_defaults
from .protocol import parse_pointer
from .store import DeskStore, get_home_dir

KIND_PROMPTS = {
    "research": (
        "Conduct fast, high-signal technical research on the task below. "
        "Cite exact file:line pointers or concrete evidence. Avoid filler."
    ),
    "critique": (
        "Critically evaluate the proposed research, architecture, or algorithm. "
        "Identify flawed assumptions, complexity traps, missing baselines, and stronger alternatives."
    ),
    "hole_hunt": (
        "Adversarial hole-hunting: find race conditions, edge cases, failure modes, "
        "security/isolation leaks, silent data corruption, or scaling bottlenecks. Rank by severity."
    ),
    "ideate": (
        "Generate 3 distinct, non-obvious, high-leverage design or algorithmic ideas "
        "with concrete trade-offs (latency, complexity, failure modes)."
    ),
    "code_review": (
        "Perform a strict code review against the contract and referenced files. "
        "Report only real bugs, regressions, contract mismatches, or missing edge-case tests with file:line."
    ),
    "implement": (
        "Implement the requested change cleanly within leased files and verify checks."
    ),
}

# Per-session read-only permission rules for headless `agy -p` (never saved to user settings.json).
# Precedence in Antigravity is Deny > Ask > Allow, so `write_file(*)` in deny hard-blocks edits
# while allowing read_file(*) and safe read-only inspection commands without unpromptable headless Ask.
_AGY_BASE_READONLY_ALLOW = [
    "read_file(*)",
    "read_url(*)",
    "command(git)",
    "command(rg)",
    "command(grep)",
    "command(find)",
    "command(ls)",
    "command(cat)",
    "command(head)",
    "command(tail)",
    "command(wc)",
    "command(stat)",
    "command(file)",
    "command(tree)",
    "command(diff)",
    "command(sed)",
    "command(awk)",
    "command(jq)",
    "command(regex:(git|rg|grep|find|ls|cat|head|tail|wc|stat|file|tree|diff|sed|awk|jq)( .*)?)",
]

_AGY_READONLY_SETTINGS = {
    "permissions": {
        "allow": list(_AGY_BASE_READONLY_ALLOW),
        "deny": [
            "write_file(*)",
        ],
    }
}

_AGY_WRITE_ALLOW = [
    "read_file(*)",
    "write_file(*)",
    "command(git)",
    "command(rg)",
    "command(grep)",
    "command(find)",
    "command(ls)",
    "command(cat)",
    "command(head)",
    "command(tail)",
    "command(python3)",
    "command(pytest)",
]

_AGY_WRITE_SETTINGS = {
    "permissions": {
        "allow": list(_AGY_WRITE_ALLOW),
    }
}

_AGY_ACTION_RE = re.compile(r"^(read_file|write_file|read_url|execute_url|command|unsandboxed|mcp)\(.*\)$")


def normalize_allow_tokens(allow_cmds: Any) -> List[str]:
    """Split comma-separated or list allow-rules while preserving commas inside parentheses."""
    if not allow_cmds:
        return []
    items: List[str] = []
    raw_list = allow_cmds if isinstance(allow_cmds, (list, tuple)) else [str(allow_cmds)]
    for entry in raw_list:
        for part in re.split(r",\s*(?![^()]*\))", str(entry or "")):
            tok = part.strip()
            if tok and tok not in items:
                items.append(tok)
    return items


def format_agy_allow_rules(tokens: List[str]) -> List[str]:
    rules: List[str] = []
    for tok in tokens:
        if _AGY_ACTION_RE.match(tok):
            r = tok
        elif tok == "*":
            r = "command(*)"
        else:
            r = f"command({tok})"
        if r not in rules:
            rules.append(r)
    return rules


def format_claude_allowed_tools(tokens: List[str]) -> List[str]:
    tools: List[str] = []
    for tok in tokens:
        m = re.match(r"^command\((.*)\)$", tok)
        inner = m.group(1).strip() if m else tok
        if inner in ("*", "Bash"):
            t = "Bash"
        elif inner.startswith(("Bash(", "mcp__", "Read", "WebFetch", "WebSearch", "Edit", "Write")):
            t = inner
        elif _AGY_ACTION_RE.match(tok):
            continue
        else:
            t = f"Bash({inner} *)"
        if t not in tools:
            tools.append(t)
    return tools

# Parent-session env vars that must not leak into spawned cross-vendor child CLIs
_NESTED_SESSION_VARS = {
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_CODE_SIMPLE",
    "ANTIGRAVITY_AGENT",
    "ANTIGRAVITY_CONVERSATION_ID",
    "ANTIGRAVITY_TRAJECTORY_ID",
    "ANTIGRAVITY_SOURCE_METADATA",
    "ANTIGRAVITY_LS_ADDRESS",
    "ANTIGRAVITY_CSRF_TOKEN",
    "ANTIGRAVITY_PROJECT_ID",
    "ANTIGRAVITY_VSCODE_HOST",
}


def pick_opposite_vendor(caller_vendor: str) -> str:
    v = (caller_vendor or "").lower()
    if "claude" in v:
        return "agy" if find_vendor_cli("agy") else "claude"
    if "agy" in v or "antigravity" in v or "gemini" in v:
        return "claude" if find_vendor_cli("claude") else "agy"
    if find_vendor_cli("agy"):
        return "agy"
    if find_vendor_cli("claude"):
        return "claude"
    return "custom"


def _local_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.15):
            return True
    except OSError:
        return False


def build_clean_worker_env(home_dir: str, peer_id: str) -> Dict[str, str]:
    """Sanitize nested CLI markers and dead ephemeral proxy sockets inherited by long-lived daemons."""
    env = os.environ.copy()
    for k in _NESTED_SESSION_VARS:
        env.pop(k, None)

    # Check if daemon inherited an ephemeral 127.0.0.1 proxy from an earlier finished step that is now closed
    proxy_url = env.get("HTTP_PROXY") or env.get("http_proxy") or env.get("HTTPS_PROXY") or env.get("https_proxy") or ""
    if proxy_url:
        try:
            pu = urlparse(proxy_url)
            if pu.hostname in ("127.0.0.1", "localhost") and pu.port and not _local_port_open(pu.hostname, int(pu.port)):
                for pk in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
                    env.pop(pk, None)
                for ck in (
                    "SSL_CERT_FILE",
                    "NODE_EXTRA_CA_CERTS",
                    "CURL_CA_BUNDLE",
                    "REQUESTS_CA_BUNDLE",
                    "PIP_CERT",
                    "GIT_SSL_CAINFO",
                    "AWS_CA_BUNDLE",
                    "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH",
                    "npm_config_cafile",
                ):
                    if "/tmp/proxy_cert_" in env.get(ck, ""):
                        env.pop(ck, None)
        except Exception:
            pass

    env["AGENT_DESK_HOME"] = home_dir
    env["AGENT_DESK_PEER"] = peer_id
    return env


def extract_extra_dirs(workspace: str, ptrs: List[str], contract_ptr: str = "", notes: str = "") -> List[str]:
    """Find existing directories outside `workspace` referenced in pointers or notes for `--add-dir`."""
    ws_path = Path(workspace).expanduser().resolve() if workspace else Path.cwd().resolve()
    candidates: List[str] = []
    for p in list(ptrs or []) + ([contract_ptr] if contract_ptr else []):
        raw_p, _, _ = parse_pointer(p)
        if raw_p and raw_p != "-":
            candidates.append(raw_p)

    # Also detect explicit ~/... or /... filesystem paths mentioned in notes
    for m in re.findall(r"(?:~|/home/[a-zA-Z0-9_.-]+|/[a-zA-Z0-9_.-]+)(?:/[a-zA-Z0-9_.-]+)+", notes or ""):
        candidates.append(m)

    extra: List[str] = []
    for raw in candidates:
        cand = Path(raw).expanduser()
        if not cand.is_absolute():
            cand = ws_path / cand
        try:
            resolved = cand.resolve()
        except Exception:
            continue
        if not resolved.exists():
            parent = resolved.parent
            if not parent.exists():
                continue
            resolved = parent
        target_dir = resolved if resolved.is_dir() else resolved.parent
        try:
            target_dir.relative_to(ws_path)
            continue  # Already inside workspace
        except ValueError:
            pass
        d_str = str(target_dir)
        if d_str not in extra:
            extra.append(d_str)
    return extra[:8]


def _no_window_kw() -> Dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def collect_script_summary(workspace: str, check_cmd: str = "", timeout_s: int = 60) -> Dict[str, str]:
    """Generate git diff --shortstat and optional test/check verdict via script (0 LLM tokens)."""
    ws = workspace if (workspace and os.path.isdir(workspace)) else os.getcwd()
    diff_stat = ""
    try:
        res = subprocess.run(
            ["git", "-C", ws, "diff", "--shortstat"],
            capture_output=True,
            text=True,
            timeout=3.0,
            **_no_window_kw(),
        )
        if res.returncode == 0 and res.stdout.strip():
            diff_stat = res.stdout.strip()
        else:
            st = subprocess.run(
                ["git", "-C", ws, "status", "--porcelain"],
                capture_output=True,
                text=True,
                timeout=3.0,
                **_no_window_kw(),
            )
            if st.returncode == 0 and st.stdout.strip():
                cnt = len([ln for ln in st.stdout.splitlines() if ln.strip()])
                diff_stat = f"{cnt} dirty file(s)"
    except Exception:
        pass

    check_status = "na"
    check_output = ""
    if check_cmd.strip():
        t0 = time.time()
        try:
            cres = subprocess.run(
                check_cmd,
                shell=True,
                cwd=ws,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                **_no_window_kw(),
            )
            dt = round(time.time() - t0, 2)
            check_status = f"pass({dt}s)" if cres.returncode == 0 else f"fail:rc={cres.returncode}({dt}s)"
            check_output = ((cres.stdout or "") + "\n" + (cres.stderr or "")).strip()[-2000:]
        except subprocess.TimeoutExpired:
            check_status = f"timeout({timeout_s}s)"

    return {
        "diff_stat": diff_stat,
        "check_status": check_status,
        "check_output": check_output,
    }


def build_worker_command(
    *,
    vendor: str,
    prompt: str,
    workspace: str,
    readonly: bool = True,
    model: str = "",
    effort: str = "",
    resume_session: str = "",
    peer_id: str = "worker",
    home_dir: str = "",
    custom_cmd: str = "",
    extra_dirs: Optional[List[str]] = None,
    perm_mode: str = "readonly",
    allow_cmds: Any = None,
) -> Tuple[List[str], str]:
    """Build verified CLI argv for agy, claude, codex, or custom command."""
    v = vendor.lower().strip()
    dirs = extra_dirs or []
    pm = (perm_mode or "readonly").strip().lower()
    if pm in ("turbo", "skip", "bypass", "unrestricted"):
        pm = "full"
    elif pm not in ("readonly", "auto", "commands", "full"):
        pm = "readonly"
    extra_tokens = normalize_allow_tokens(allow_cmds)

    if v in ("antigravity", "agy", "gemini"):
        v_norm = "agy"
        # IMPORTANT:
        # 1. In `agy`, `-p` takes the prompt string directly (`-p=<prompt>`), so flags precede `-p=...`.
        # 2. `agy` carries effort inside the model slug (`gemini-4-neon-high`). Combine family + effort cleanly!
        # 3. `perm_mode` controls sandbox & command permissions:
        #    - readonly: --sandbox + read-only git/rg/ls allowlist + deny write_file(*)
        #    - auto:     --sandbox + --mode auto + browser execute_url(*) + /tmp writes
        #    - commands: --sandbox + command(*) (inside & outside sandbox) + browser execute_url(*) + mcp(*) + /tmp writes
        #    - full:     --dangerously-skip-permissions (unrestricted commands, browser, and host tools)
        cmd = ["agy", "--output-format", "stream-json"]
        if pm == "full":
            cmd.append("--dangerously-skip-permissions")
        else:
            cmd.append("--sandbox")
        for d in dirs:
            cmd += ["--add-dir", d]
        m_clean = (model or "").strip()
        e_clean = (effort or "").strip().lower()
        eff_suffixes = ("-low", "-medium", "-high", "-xhigh", "-max")
        if m_clean and e_clean and not m_clean.endswith(eff_suffixes) and "orchestrator" not in m_clean:
            cmd += ["--model", f"{m_clean}-{e_clean}"]
        else:
            if m_clean:
                cmd += ["--model", m_clean]
            if e_clean and not m_clean.endswith(eff_suffixes) and "orchestrator" not in m_clean:
                cmd += ["--effort", e_clean]
        if resume_session:
            cmd += ["--conversation", resume_session]

        if pm != "full":
            agy_extra = format_agy_allow_rules(extra_tokens)
            if pm == "commands":
                allow_list = [
                    "command(*)",
                    "read_file(*)",
                    "read_url(*)",
                    "execute_url(*)",
                    "mcp(*)",
                    "write_file(/tmp)",
                ]
                if not readonly:
                    allow_list.append("write_file(*)")
                for r in agy_extra:
                    if r not in allow_list:
                        allow_list.append(r)
                settings_obj: Dict[str, Any] = {"permissions": {"allow": allow_list}}
            elif pm == "auto":
                allow_list = list(_AGY_BASE_READONLY_ALLOW if readonly else _AGY_WRITE_ALLOW)
                for r in ["execute_url(*)", "write_file(/tmp)", "command(curl)", "command(python3)"] + agy_extra:
                    if r not in allow_list:
                        allow_list.append(r)
                settings_obj = {"permissions": {"allow": allow_list}}
                cmd += ["--mode", "auto"]
            else:
                base_allow = list(_AGY_BASE_READONLY_ALLOW if readonly else _AGY_WRITE_ALLOW)
                for r in agy_extra:
                    if r not in base_allow:
                        base_allow.append(r)
                has_explicit_write = any(r.startswith("write_file(") for r in agy_extra)
                perms_dict: Dict[str, Any] = {"allow": base_allow}
                if readonly and not has_explicit_write:
                    perms_dict["deny"] = ["write_file(*)"]
                settings_obj = {"permissions": perms_dict}
            cmd += ["--settings", json.dumps(settings_obj, separators=(",", ":"))]
            if not readonly and pm != "auto":
                cmd += ["--mode", "accept-edits"]

        cmd.append(f"-p={prompt}")
        return cmd, v_norm

    if v in ("claude", "claude-code"):
        v_norm = "claude"
        cmd = ["claude", "-p", "--output-format", "json"]
        for d in dirs:
            cmd += ["--add-dir", d]
        if model:
            cmd += ["--model", model]
        if effort:
            cmd += ["--effort", effort]
        if resume_session:
            cmd += ["--resume", resume_session]
        if pm == "full":
            cmd.append("--dangerously-skip-permissions")
        else:
            if pm == "auto":
                cmd += ["--permission-mode", "auto"]
            elif pm == "commands":
                cmd += ["--allowedTools", "Bash,Read,Grep,Glob,WebFetch,WebSearch"]
            claude_extra = format_claude_allowed_tools(extra_tokens)
            if claude_extra and pm != "commands":
                cmd += ["--allowedTools", ",".join(claude_extra)]
            if readonly:
                cmd += ["--disallowedTools", "Edit,Write,MultiEdit"]
        settings_env = {
            "env": {
                "AGENT_DESK_PEER": peer_id,
                "AGENT_DESK_HOME": home_dir,
            }
        }
        # `--` ensures positional prompt is never swallowed by variadic flags or leading dashes
        cmd += ["--settings", json.dumps(settings_env), "--", prompt]
        return cmd, v_norm

    if v == "codex" and find_vendor_cli("codex"):
        cmd = ["codex", "exec"]
        if pm == "full":
            cmd.append("--dangerously-bypass-approvals-and-sandbox")
        elif readonly and pm == "readonly":
            cmd += ["--sandbox", "read-only"]
        cmd.append(prompt)
        return cmd, "codex"

    if custom_cmd:
        if custom_cmd.lstrip().startswith("@python "):
            return [sys.executable, "-c", custom_cmd.lstrip()[8:]], "custom"
        return ["bash", "-lc", custom_cmd], "custom"

    raise ValueError(f"Unsupported or uninstalled vendor CLI: '{vendor}'")


def _extract_verdict_and_text(raw_stdout: str, vendor: str) -> Tuple[str, str, str, bool, Dict[str, Any]]:
    """Extract (body_markdown, one_line_verdict, session_id, had_blocking_error, diag) from stream-json, json, or text."""
    text = (raw_stdout or "").strip()
    session_ref = ""
    had_error = False
    denied_names: List[str] = []
    tool_errors: List[str] = []
    streamed_deltas: List[str] = []
    result_obj: Optional[Dict[str, Any]] = None

    for ln in text.splitlines():
        s = ln.strip()
        if not (s.startswith("{") and s.endswith("}")):
            continue
        try:
            obj = json.loads(s)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue

        ev = obj.get("event")
        if ev == "init":
            session_ref = str(obj.get("conversation_id") or session_ref)
        elif ev == "step_update":
            su = obj.get("step_update") or {}
            if su.get("conversation_id"):
                session_ref = str(su["conversation_id"])
            if su.get("step_type") == "agent_response" and su.get("state") == "DONE" and su.get("text_delta"):
                streamed_deltas.append(str(su["text_delta"]))
            if su.get("state") == "ERROR":
                tinfo = su.get("tool_info") or {}
                tname = str(su.get("tool_name") or tinfo.get("name") or "tool")
                tparams = tinfo.get("parameters") or {}
                target_cmd = str(tparams.get("CommandLine") or tparams.get("Path") or tparams.get("url") or "").strip()
                err_msg = str((tinfo.get("error") or {}).get("message") or su.get("error") or "").strip()
                first_err_line = err_msg.splitlines()[0] if err_msg else "tool execution failed"
                detail = f"{tname}({target_cmd[:260]}): {first_err_line[:320]}" if target_cmd else f"{tname}: {first_err_line[:340]}"
                if detail not in tool_errors:
                    tool_errors.append(detail)
        elif ev == "result" and isinstance(obj.get("result"), dict):
            result_obj = obj["result"]
        elif any(k in obj for k in ("response", "result", "session_id", "conversation_id")):
            result_obj = obj

    if result_obj is not None:
        session_ref = str(
            result_obj.get("session_id")
            or result_obj.get("sessionId")
            or result_obj.get("conversation_id")
            or result_obj.get("conversationId")
            or session_ref
        )
        if str(result_obj.get("status") or "").upper() in ("ERROR", "CANCELED", "INVALID") or result_obj.get("is_error"):
            had_error = True
        denied = result_obj.get("denied_actions")
        if isinstance(denied, list) and denied:
            denied_names = [str(d.get("action") or d.get("display_name") or "tool") for d in denied if isinstance(d, dict)]
        extracted = ""
        for key in ("result", "response", "text", "content", "output"):
            val = result_obj.get(key)
            if isinstance(val, str) and val.strip():
                extracted = val.strip()
                break
        if not extracted and streamed_deltas:
            extracted = "".join(streamed_deltas).strip()
        if not extracted and result_obj.get("error"):
            had_error = True
            extracted = (
                f"VERDICT: ERROR — {result_obj['error']}\n"
                f"NEED_DATA: Worker failed with `{result_obj['error']}`; inspect worker log or prepare missing context/permissions and retry."
            )
        if not extracted and denied_names:
            had_error = True
            last_te = f" [{tool_errors[-1]}]" if tool_errors else ""
            err_lines = [
                f"VERDICT: Headless permission denied for {', '.join(denied_names)}{last_te[:95]}",
                f"NEED_DATA: Re-run with `--perm-mode commands` (or `--perm-mode full` / `--allow-cmd`), or have initiator run the denied command and pass its output via `--ptr`.",
            ]
            if tool_errors:
                err_lines.append("\n### Tool / Permission Error Diagnostics")
                err_lines.extend(f"- `{te}`" for te in tool_errors[-5:])
            extracted = "\n".join(err_lines)
        elif not extracted and tool_errors:
            had_error = True
            extracted = (
                f"VERDICT: BLOCKED — Worker tool error: {tool_errors[-1]}\n"
                f"NEED_DATA: Initiator should check accessibility/paths for `{tool_errors[-1]}` or prepare required data as a `--ptr` file.\n\n"
                + "\n".join(f"- `{te}`" for te in tool_errors[-5:])
            )
        if extracted:
            text = extracted

    if "jetski: no output produced" in raw_stdout and (not result_obj or not text or "jetski: no output produced" in text):
        had_error = True

    verdict = ""
    need_data = ""
    reported_errors: List[str] = []
    for line in text.splitlines():
        s = line.strip().lstrip("#*- ")
        if not s:
            continue
        if not verdict:
            mv = re.match(r"^VERDICT\s*:\s*(.+)$", s, re.IGNORECASE)
            if mv:
                verdict = mv.group(1).strip()
                continue
        mn = re.match(r"^NEED(?:S)?_DATA\s*:\s*(.+)$", s, re.IGNORECASE)
        if mn and not need_data:
            need_data = mn.group(1).strip()
            continue
        me = re.match(r"^ERRORS?_(?:REPORT|ENCOUNTERED)\s*:\s*(.+)$", s, re.IGNORECASE)
        if me:
            val_e = me.group(1).strip()
            if val_e and val_e.lower() not in ("none", "n/a", "-", "0"):
                reported_errors.append(val_e)

    if not verdict:
        first_nonempty = ""
        for line in text.splitlines():
            s = line.strip().lstrip("#*- ")
            if s and not first_nonempty:
                first_nonempty = s
            if len(s) >= 10:
                verdict = s
                break
        if not verdict and first_nonempty:
            verdict = first_nonempty
    verdict = (verdict or "Completed analysis (see artifact pointer)")[:165]

    # Detect worker-reported semantic blocks (e.g. `VERDICT: BLOCKED — ...`, `VERDICT: Blocked: ...`, `VERDICT: ERROR: ...`)
    if re.match(r"^(blocked\b|error\b|failed\b|cannot[ _-]proceed\b|headless permission denied)", verdict, re.IGNORECASE):
        had_error = True

    diag = {
        "need_data": need_data,
        "reported_errors": reported_errors,
        "tool_errors": tool_errors[-6:],
        "denied_actions": denied_names,
    }
    return text, verdict, session_ref, had_error, diag


def list_reusable_workers(
    store: DeskStore,
    *,
    workspace: str = "",
    vendor: str = "",
) -> List[Dict[str, Any]]:
    """Return healthy previously-used headless workers with valid session_ref for context & cache reuse."""
    ws_norm = str(Path(workspace).expanduser().resolve()) if workspace and os.path.exists(workspace) else (workspace or "")
    v_filter = vendor.lower().strip()
    if v_filter in ("antigravity", "gemini"):
        v_filter = "agy"

    tasks_by_id = {t["task_id"]: t for t in store.list_tasks()}
    peers_by_id = {p["peer_id"]: p for p in store.list_peers()}
    by_peer: Dict[str, Dict[str, Any]] = {}

    # list_workers returns newest first
    for w in store.list_workers(limit=100):
        pid = str(w.get("peer_id") or "")
        p_rec = peers_by_id.get(pid) or {}
        sref = str(w.get("session_ref") or p_rec.get("session_id") or "").strip()
        if not pid or not sref:
            continue
        w_status = str(w.get("status") or "")
        # Skip workers currently busy or whose latest run failed/blocked
        if w_status in ("running", "starting"):
            by_peer.setdefault(pid, {"_skip": True})
            continue
        if pid in by_peer and by_peer[pid].get("_skip"):
            continue
        t = tasks_by_id.get(w.get("task_id") or "") or {}
        t_status = str(t.get("status") or "")
        t_verdict = str(t.get("verdict") or "").strip()
        if (
            w_status != "done"
            or t_status in ("failed", "blocked")
            or re.match(r"^(blocked\b|error\b|headless permission denied)", t_verdict, re.IGNORECASE)
        ):
            continue

        wv = str(w.get("vendor") or p_rec.get("vendor") or "")
        if v_filter and v_filter not in ("auto", "") and wv != v_filter:
            continue

        w_cwd = str(w.get("cwd") or t.get("workspace") or p_rec.get("cwd") or "")
        w_cwd_norm = str(Path(w_cwd).expanduser().resolve()) if w_cwd and os.path.exists(w_cwd) else w_cwd
        same_ws = (not ws_norm) or (w_cwd_norm == ws_norm)

        in_ptrs: List[str] = []
        try:
            in_ptrs = json.loads(t.get("input_ptrs_json") or "[]")
        except Exception:
            pass
        if t.get("contract_ptr"):
            in_ptrs = [str(t["contract_ptr"])] + in_ptrs

        if pid not in by_peer:
            by_peer[pid] = {
                "peer_id": pid,
                "vendor": wv,
                "session_ref": sref,
                "model": str(p_rec.get("model") or ""),
                "workspace": w_cwd,
                "same_workspace": same_ws,
                "last_task_id": str(w.get("task_id") or ""),
                "last_kind": str(t.get("kind") or p_rec.get("role") or ""),
                "last_title": str(t.get("title") or ""),
                "task_history": [f"{t.get('task_id')}: {t.get('title', '')[:60]}"] if t else [],
                "cached_ptrs": in_ptrs[:6],
                "updated_at": float(w.get("finished_at") or t.get("updated_at") or 0.0),
            }
        else:
            entry = by_peer[pid]
            if t and len(entry["task_history"]) < 5:
                entry["task_history"].append(f"{t.get('task_id')}: {t.get('title', '')[:60]}")
            for ip in in_ptrs:
                if ip not in entry["cached_ptrs"] and len(entry["cached_ptrs"]) < 8:
                    entry["cached_ptrs"].append(ip)

    results = [v for v in by_peer.values() if not v.get("_skip")]
    # Prioritize same workspace first, then most recently finished
    results.sort(key=lambda r: (1 if r.get("same_workspace") else 0, r.get("updated_at", 0.0)), reverse=True)
    return results


def resolve_reusable_worker(store: DeskStore, reuse_ref: str) -> Optional[Dict[str, Any]]:
    """Resolve `@peer_id`, `T-xxx`, `W-xxx`, or raw `session_ref` to a warm worker record (even after a recoverable NEED_DATA/ERROR turn)."""
    ref = (reuse_ref or "").strip().lstrip("@")
    if not ref:
        return None
    candidates = list_reusable_workers(store)
    ref_low = ref.lower()
    for c in candidates:
        if (
            c["peer_id"].lower() == ref_low
            or c["last_task_id"].lower() == ref_low
            or c["session_ref"] == ref
        ):
            return c
    # Also check earlier task_id / worker_id or warm workers whose latest turn reported NEED_DATA/ERROR
    peers_by_id = {p["peer_id"]: p for p in store.list_peers()}
    for w in store.list_workers(limit=100):
        pid = str(w.get("peer_id") or "")
        p_rec = peers_by_id.get(pid) or {}
        sref = str(w.get("session_ref") or p_rec.get("session_id") or "").strip()
        if not pid or not sref or str(w.get("status") or "") in ("running", "starting"):
            continue
        if (
            pid.lower() == ref_low
            or str(w.get("task_id") or "").lower() == ref_low
            or str(w.get("worker_id") or "").lower() == ref_low
            or sref == ref
        ):
            return {
                "peer_id": pid,
                "vendor": str(w.get("vendor") or p_rec.get("vendor") or "agy"),
                "session_ref": sref,
                "model": str(p_rec.get("model") or ""),
                "workspace": str(w.get("cwd") or p_rec.get("cwd") or ""),
            }
    return None


def prepare_worker_spec(
    store: DeskStore,
    *,
    task: Dict[str, Any],
    vendor: str,
    caller_peer: str = "user",
    model: str = "",
    effort: str = "",
    resume_session: str = "",
    reuse_ref: str = "",
    readonly: Optional[bool] = None,
    extra_instructions: str = "",
    custom_cmd: str = "",
    perm_mode: str = "",
    allow_cmds: Any = None,
) -> Tuple[Dict[str, Any], Path]:
    """Register worker in SQLite and write a worker spec JSON file ready for detached execution."""
    task_id = task["task_id"]
    kind = task["kind"]
    is_readonly = (kind != "implement") if readonly is None else bool(readonly)
    ws = task.get("workspace") or os.getcwd()
    ptrs = json.loads(task.get("input_ptrs_json") or "[]")
    contract = task.get("contract_ptr") or ""

    # Resolve warm worker context reuse (`--reuse @peer_id | T-xxx | session_id` or matching `resume_session`)
    reused_worker = resolve_reusable_worker(store, reuse_ref or resume_session)
    reused_peer_id = ""
    if reused_worker:
        resume_session = reused_worker["session_ref"]
        reused_peer_id = reused_worker["peer_id"]
        if vendor.lower().strip() in ("", "auto"):
            vendor = reused_worker["vendor"]

    extra_dirs = extract_extra_dirs(ws, ptrs, contract_ptr=contract, notes=extra_instructions)

    role_guide = KIND_PROMPTS.get(kind, KIND_PROMPTS["research"])
    prompt_lines = [
        f"[AGENT-DESK TASK {task_id} | KIND: {kind.upper()} | MODE: {'READ-ONLY' if is_readonly else 'WRITE'}]",
        role_guide,
        f"Task: {task['title']}",
    ]
    if resume_session:
        prompt_lines.append(
            "[WARM SESSION CONTINUATION]: Reuse files, architecture context, and cached knowledge already loaded in this session; only read newly referenced or modified files."
        )
    if contract:
        prompt_lines.append(f"Contract / Rubric file to check first: {contract}")
    if ptrs:
        prompt_lines.append(f"Target pointers / files to inspect: {', '.join(ptrs)}")
    if extra_instructions.strip():
        prompt_lines.append(f"Focus notes: {extra_instructions.strip()}")
    try:
        t_meta = json.loads(task.get("meta_json") or "{}")
    except Exception:
        t_meta = {}
    for ctx_item in (t_meta.get("added_context") or []):
        if isinstance(ctx_item, dict) and ctx_item.get("text"):
            prompt_lines.append(
                f"Additional context (@{ctx_item.get('from_peer') or 'peer'}): {str(ctx_item['text']).strip()}"
            )
    prompt_lines.append(
        "Tool, resilience & initiator-reporting rules:\n"
        "1. Prefer built-in file reading & search tools (read_file/view_file/grep_search or Read/Grep/Glob); for git inspection use simple `git show`, `git log`, `git diff`, or `rg`.\n"
        "2. First line of your response MUST be `VERDICT: <1 concise sentence summary <= 140 chars with core finding/decision>`.\n"
        "3. KEEP PROCESS GOING AFTER ERRORS & INFORM INITIATOR: If a file/directory is missing or unreadable (e.g. outside workspace/--add-dir), a command/tool/permission fails, or data is incomplete, DO NOT stop or abort the whole task! Continue analyzing everything accessible, AND explicitly report the error right below `VERDICT:`:\n"
        f"   - `ERROR_REPORT: <exact error / failed path / denied command>`\n"
        f"   - `NEED_DATA: <exact files, git diff, command output, --ptr path, or --perm-mode that initiator @{caller_peer} should prepare>`\n"
        "   Only use `VERDICT: BLOCKED — <cause>` when 100% of target inputs are inaccessible.\n"
        "4. Follow with compact bullet points referencing exact `file:line` pointers. Zero pleasantries."
    )
    full_prompt = "\n".join(prompt_lines)

    # Apply UI/configured spawn defaults when caller omitted explicit model/effort/permissions
    v_key = "agy" if vendor.lower().strip() in ("antigravity", "agy", "gemini") else ("claude" if "claude" in vendor.lower() else vendor.lower().strip())
    s_defs = get_spawn_defaults(store.home_dir).get(v_key) or {}
    if not model and s_defs.get("model"):
        model = str(s_defs["model"])
    if not effort and s_defs.get("effort"):
        effort = str(s_defs["effort"])
    if not perm_mode and s_defs.get("perm_mode"):
        perm_mode = str(s_defs["perm_mode"])
    merged_allow_cmds = normalize_allow_tokens(s_defs.get("allow_cmds"))
    for tok in normalize_allow_tokens(allow_cmds):
        if tok not in merged_allow_cmds:
            merged_allow_cmds.append(tok)

    worker_id = f"W-{task_id}-{int(time.time() * 10) % 1000000}"
    cmd_preview, v_norm = build_worker_command(
        vendor=vendor,
        prompt=full_prompt,
        workspace=ws,
        readonly=is_readonly,
        model=model,
        effort=effort,
        resume_session=resume_session,
        peer_id=reused_peer_id or f"{vendor}-{task_id.lower()}",
        home_dir=str(store.home_dir),
        custom_cmd=custom_cmd,
        extra_dirs=extra_dirs,
        perm_mode=perm_mode or "readonly",
        allow_cmds=merged_allow_cmds,
    )
    peer_id = reused_peer_id if (reused_peer_id and (reused_worker or {}).get("vendor") == v_norm) else f"{v_norm}-{task_id.lower()}"
    # Rebuild with exact normalized peer_id
    cmd, _ = build_worker_command(
        vendor=v_norm if v_norm != "custom" else vendor,
        prompt=full_prompt,
        workspace=ws,
        readonly=is_readonly,
        model=model,
        effort=effort,
        resume_session=resume_session,
        peer_id=peer_id,
        home_dir=str(store.home_dir),
        custom_cmd=custom_cmd,
        extra_dirs=extra_dirs,
        perm_mode=perm_mode or "readonly",
        allow_cmds=merged_allow_cmds,
    )

    log_path = store.workers_dir / f"{worker_id}.log"
    artifact_path = store.artifacts_dir / f"{task_id}-{v_norm}.md"
    spec_path = store.workers_dir / f"{worker_id}.spec.json"

    effective_model_label = f"{model}-{effort}" if (v_norm == "agy" and model and effort and not model.endswith(("-low", "-medium", "-high", "-xhigh", "-max")) and "orchestrator" not in model) else (f"{model} ({effort})" if model and effort else model)

    store.upsert_peer(
        peer_id=peer_id,
        vendor=v_norm,
        role=kind,
        transport="headless",
        session_id=resume_session,
        cwd=ws,
        model=effective_model_label,
        status="running",
    )
    store.update_task(task_id, status="running", assignee_peer=peer_id, actor_peer=caller_peer)
    w_rec = store.upsert_worker(
        worker_id=worker_id,
        task_id=task_id,
        vendor=v_norm,
        peer_id=peer_id,
        session_ref=resume_session,
        cmd=cmd,
        cwd=ws,
        log_path=str(log_path),
        artifact_path=str(artifact_path),
        status="starting",
    )

    spec_data = {
        "home_dir": str(store.home_dir),
        "worker_id": worker_id,
        "task_id": task_id,
        "task_title": task["title"],
        "kind": kind,
        "vendor": v_norm,
        "peer_id": peer_id,
        "caller_peer": caller_peer,
        "resume_session": resume_session,
        "model": model,
        "workspace": ws,
        "cmd": cmd,
        "log_path": str(log_path),
        "artifact_path": str(artifact_path),
    }
    spec_path.write_text(json.dumps(spec_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return w_rec, spec_path


def prepare_user_prompt_spec(
    store: DeskStore,
    *,
    task: Dict[str, Any],
    peer_id: str,
    vendor: str,
    user_prompt: str,
    resume_session: str = "",
    cli_resumable: bool = True,
    prior_turns: Optional[List[Dict[str, Any]]] = None,
    model: str = "",
    effort: str = "",
    readonly: Optional[bool] = None,
    custom_cmd: str = "",
    perm_mode: str = "",
    allow_cmds: Any = None,
    peer_transport: str = "headless",
    peer_role: str = "lead",
    keep_peer_session_id: str = "",
) -> Tuple[Dict[str, Any], Path]:
    """Prepare a detached CLI turn spec for a direct human prompt from the Transcript Window."""
    task_id = task["task_id"]
    kind = task["kind"]
    ws = task.get("workspace") or os.getcwd()
    ptrs = json.loads(task.get("input_ptrs_json") or "[]")

    v_low = (vendor or "").lower().strip()
    v_key = "agy" if v_low in ("antigravity", "agy", "gemini") else ("claude" if "claude" in v_low else v_low)
    s_defs = get_spawn_defaults(store.home_dir).get(v_key) or {}
    if not model and s_defs.get("model"):
        model = str(s_defs["model"])
    if not effort and s_defs.get("effort"):
        effort = str(s_defs["effort"])
    eff_perm = (perm_mode or str(s_defs.get("perm_mode") or "auto")).strip().lower()
    is_readonly = (eff_perm == "readonly") if readonly is None else bool(readonly)

    merged_allow_cmds = normalize_allow_tokens(s_defs.get("allow_cmds"))
    for tok in normalize_allow_tokens(allow_cmds):
        if tok not in merged_allow_cmds:
            merged_allow_cmds.append(tok)

    eff_resume = resume_session if cli_resumable else ""
    prompt_parts: List[str] = []
    if not eff_resume and prior_turns:
        ctx_lines = ["[RECENT TRANSCRIPT CONTEXT]:"]
        for trn in prior_turns[-6:]:
            role_lbl = str(trn.get("role") or "turn").upper()
            snippet = " ".join(str(trn.get("text") or "").split())[:420]
            if snippet:
                ctx_lines.append(f"- {role_lbl}: {snippet}")
        if len(ctx_lines) > 1:
            prompt_parts.append("\n".join(ctx_lines))
            prompt_parts.append("[USER PROMPT]:")

    prompt_parts.append(user_prompt.strip())
    if ptrs:
        prompt_parts.append(f"Referenced pointers / files: {', '.join(ptrs)}")
    full_prompt = "\n\n".join(prompt_parts)

    extra_dirs = extract_extra_dirs(ws, ptrs, notes=user_prompt)
    worker_id = f"W-{task_id}-{int(time.time() * 10) % 1000000}"
    cmd, v_norm = build_worker_command(
        vendor=v_key if v_key != "custom" else (vendor or "custom"),
        prompt=full_prompt,
        workspace=ws,
        readonly=is_readonly,
        model=model,
        effort=effort,
        resume_session=eff_resume,
        peer_id=peer_id,
        home_dir=str(store.home_dir),
        custom_cmd=custom_cmd,
        extra_dirs=extra_dirs,
        perm_mode=eff_perm,
        allow_cmds=merged_allow_cmds,
    )

    log_path = store.workers_dir / f"{worker_id}.log"
    artifact_path = store.artifacts_dir / f"{task_id}-user-response-{v_norm}.md"
    spec_path = store.workers_dir / f"{worker_id}.spec.json"

    effective_model_label = (
        f"{model}-{effort}"
        if (
            v_norm == "agy"
            and model
            and effort
            and not model.endswith(("-low", "-medium", "-high", "-xhigh", "-max"))
            and "orchestrator" not in model
        )
        else (f"{model} ({effort})" if model and effort else model)
    )

    store.upsert_peer(
        peer_id=peer_id,
        vendor="antigravity" if (v_low == "antigravity" and peer_transport != "headless") else v_norm,
        role=peer_role or "lead",
        transport=peer_transport or "headless",
        session_id=keep_peer_session_id or eff_resume,
        cwd=ws,
        model=effective_model_label,
        status="running",
    )
    store.update_task(task_id, status="running", assignee_peer=peer_id, actor_peer="user")
    w_rec = store.upsert_worker(
        worker_id=worker_id,
        task_id=task_id,
        vendor=v_norm,
        peer_id=peer_id,
        session_ref=eff_resume,
        cmd=cmd,
        cwd=ws,
        log_path=str(log_path),
        artifact_path=str(artifact_path),
        status="starting",
    )

    spec_data = {
        "home_dir": str(store.home_dir),
        "worker_id": worker_id,
        "task_id": task_id,
        "task_title": task["title"],
        "kind": kind,
        "vendor": v_norm,
        "peer_vendor": "antigravity" if (v_low == "antigravity" and peer_transport != "headless") else v_norm,
        "peer_id": peer_id,
        "peer_transport": peer_transport or "headless",
        "peer_role": peer_role or "lead",
        "keep_peer_session_id": keep_peer_session_id,
        "caller_peer": "user",
        "is_user_prompt": True,
        "raw_user_prompt": user_prompt,
        "resume_session": eff_resume,
        "model": effective_model_label or model,
        "workspace": ws,
        "cmd": cmd,
        "log_path": str(log_path),
        "artifact_path": str(artifact_path),
    }
    spec_path.write_text(json.dumps(spec_data, ensure_ascii=False, indent=2), encoding="utf-8")
    return w_rec, spec_path


def _popen_detach_kwargs(detached: bool = True) -> Dict[str, Any]:
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if detached:
            flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return {"creationflags": flags}
    return {"start_new_session": True}


def _resolve_exec_cmd(cmd: List[str]) -> List[str]:
    if not cmd:
        return cmd
    out = list(cmd)
    if os.name == "nt" and out[0] == "bash":
        git_bash = Path(r"C:\Program Files\Git\bin\bash.exe")
        if git_bash.is_file():
            out[0] = str(git_bash)
            return out
    resolved = find_vendor_cli(out[0]) or shutil.which(out[0])
    if resolved:
        out[0] = resolved
    return out


def launch_detached_supervisor(spec_path: Path, home_dir: Path, peer_id: str) -> int:
    """Spawn `python3 -m agent_desk.runner --worker-spec <spec_path>` in a clean detached session."""
    pkg_root = str(Path(__file__).resolve().parent.parent)
    env = build_clean_worker_env(str(home_dir), peer_id)
    env["PYTHONPATH"] = pkg_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    proc = subprocess.Popen(
        [sys.executable, "-m", "agent_desk.runner", "--worker-spec", str(spec_path)],
        cwd=pkg_root,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        **_popen_detach_kwargs(detached=True),
    )
    pid = proc.pid
    proc.returncode = 0  # Intentionally detached supervisor
    return pid


def spawn_delegated_worker(
    store: DeskStore,
    *,
    task: Dict[str, Any],
    vendor: str,
    caller_peer: str = "user",
    model: str = "",
    effort: str = "",
    resume_session: str = "",
    readonly: Optional[bool] = None,
    extra_instructions: str = "",
    custom_cmd: str = "",
    perm_mode: str = "",
    allow_cmds: Any = None,
) -> Dict[str, Any]:
    """Prepare worker spec and launch detached supervisor immediately."""
    w_rec, spec_path = prepare_worker_spec(
        store,
        task=task,
        vendor=vendor,
        caller_peer=caller_peer,
        model=model,
        effort=effort,
        resume_session=resume_session,
        readonly=readonly,
        extra_instructions=extra_instructions,
        custom_cmd=custom_cmd,
        perm_mode=perm_mode,
        allow_cmds=allow_cmds,
    )
    launch_detached_supervisor(spec_path, store.home_dir, w_rec["peer_id"])
    return w_rec


def execute_worker_spec(spec_path: Path) -> int:
    """Supervisor process body: runs the target CLI, writes artifact markdown, and posts VERDICT/DONE."""
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    store = DeskStore(get_home_dir(spec["home_dir"]))
    worker_id = spec["worker_id"]
    task_id = spec["task_id"]
    kind = spec["kind"]
    v_norm = spec["vendor"]
    peer_vendor = str(spec.get("peer_vendor") or v_norm)
    peer_id = spec["peer_id"]
    peer_transport = str(spec.get("peer_transport") or "headless")
    peer_role = str(spec.get("peer_role") or kind)
    keep_peer_session_id = str(spec.get("keep_peer_session_id") or "")
    is_user_prompt = bool(spec.get("is_user_prompt"))
    raw_user_prompt = str(spec.get("raw_user_prompt") or "")
    caller_peer = spec["caller_peer"]
    resume_session = spec.get("resume_session") or ""
    model = spec.get("model") or ""
    ws = spec.get("workspace") or os.getcwd()
    cmd = spec["cmd"]
    log_path = Path(spec["log_path"])
    artifact_path = Path(spec["artifact_path"])

    env = build_clean_worker_env(str(store.home_dir), peer_id)
    exec_cmd = _resolve_exec_cmd(cmd)
    try:
        with open(log_path, "w", encoding="utf-8") as lf:
            proc = subprocess.Popen(
                exec_cmd,
                cwd=ws if os.path.isdir(ws) else None,
                stdin=subprocess.DEVNULL,
                stdout=lf,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                **_popen_detach_kwargs(detached=False),
            )
            store.upsert_worker(
                worker_id=worker_id,
                task_id=task_id,
                vendor=v_norm,
                peer_id=peer_id,
                pid=proc.pid,
                status="running",
            )
            store.upsert_peer(
                peer_id=peer_id,
                vendor=peer_vendor,
                role=peer_role,
                transport=peer_transport,
                pid=proc.pid if peer_transport == "headless" else 0,
                cwd=ws,
                model=model,
                status="running",
            )
            rc = proc.wait()
    except Exception as exc:
        log_path.write_text(f"Worker launch failed: {exc}\n", encoding="utf-8")
        rc = 127

    raw_out = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    body_md, verdict, sess_ref, had_err, diag = _extract_verdict_and_text(raw_out, v_norm)
    eff_session = sess_ref or resume_session
    need_data = str(diag.get("need_data") or "").strip()
    rep_errors: List[str] = list(diag.get("reported_errors") or [])
    tool_errors: List[str] = list(diag.get("tool_errors") or [])
    has_nonfatal_err = bool(need_data or rep_errors or tool_errors)

    diag_header_lines: List[str] = []
    if has_nonfatal_err or had_err or rc != 0:
        diag_header_lines.append(f"## Initiator Error & Missing-Data Report (for `@{caller_peer}`)")
        if rep_errors:
            for re_item in rep_errors:
                diag_header_lines.append(f"- **Worker Error Report**: {re_item}")
        if tool_errors:
            for te_item in tool_errors:
                diag_header_lines.append(f"- **Tool Error**: `{te_item}`")
        if need_data:
            diag_header_lines.append(f"- **Data / Action Needed from Initiator (`NEED_DATA`)**: {need_data}")
        if eff_session:
            diag_header_lines.append(
                f"- **Warm Follow-Up Command**: `desk delegate --reuse @{peer_id} --kind {kind} --title \"Follow-up {task_id}\" --ptr <prepared_data_path>`"
            )
        diag_header_lines.append("")

    diag_section = ("\n".join(diag_header_lines) + "\n---\n\n") if diag_header_lines else ""

    if is_user_prompt:
        artifact_path.write_text(
            f"# {task_id} · USER PROMPT & RESPONSE ({v_norm})\n\n"
            f"- **Agent**: `@{peer_id}`\n"
            f"- **Summary**: {verdict}\n"
            f"- **Exit Code**: `{rc}`\n"
            f"- **Session Ref**: `{eff_session or '-'}`\n\n"
            f"## User Prompt\n\n{raw_user_prompt}\n\n"
            f"## Agent Response\n\n{diag_section}{body_md or raw_out}\n",
            encoding="utf-8",
        )
    else:
        artifact_path.write_text(
            f"# {task_id} · {kind.upper()} ({v_norm})\n\n"
            f"- **Task**: {spec['task_title']}\n"
            f"- **Verdict**: {verdict}\n"
            f"- **Exit Code**: `{rc}`\n"
            f"- **Session Ref**: `{eff_session or '-'}`\n\n"
            f"---\n\n{diag_section}{body_md or raw_out}\n",
            encoding="utf-8",
        )

    cur_workers = [x for x in store.list_workers(limit=100) if x["worker_id"] == worker_id]
    was_interrupted = bool(cur_workers and cur_workers[0].get("status") == "interrupted")
    if was_interrupted:
        store.upsert_worker(
            worker_id=worker_id,
            task_id=task_id,
            vendor=v_norm,
            peer_id=peer_id,
            session_ref=eff_session,
            status="interrupted",
            exit_code=rc,
            finished_at=time.time(),
        )
        store.upsert_peer(
            peer_id=peer_id,
            vendor=peer_vendor,
            role=peer_role,
            transport=peer_transport,
            session_id=keep_peer_session_id or eff_session,
            cwd=ws,
            model=model,
            status="idle",
        )
        cur_task = store.get_task(task_id)
        if cur_task and not cur_task.get("result_ptr"):
            store.update_task(
                task_id,
                result_ptr=str(artifact_path),
                actor_peer=peer_id,
            )
        try:
            spec_path.unlink()
        except OSError:
            pass
        return 0

    ok_run = (rc == 0) and (not had_err)
    fin_status = "done" if ok_run else ("blocked" if had_err and rc == 0 else "failed")
    if ok_run:
        chk_badge = "needs-data" if need_data else ("ok+err" if (rep_errors or tool_errors) else "ok")
    else:
        chk_badge = (
            "perm-denied"
            if diag.get("denied_actions")
            else ("needs-data" if need_data else ("blocked" if rc == 0 else f"rc={rc}"))
        )

    store.upsert_worker(
        worker_id=worker_id,
        task_id=task_id,
        vendor=v_norm,
        peer_id=peer_id,
        session_ref=eff_session,
        status=fin_status,
        exit_code=rc,
        finished_at=time.time(),
    )
    store.upsert_peer(
        peer_id=peer_id,
        vendor=peer_vendor,
        role=peer_role,
        transport=peer_transport,
        session_id=keep_peer_session_id or eff_session,
        cwd=ws,
        model=model,
        status="idle",
    )
    store.update_task(
        task_id,
        status=("done" if is_user_prompt else ("review" if kind != "implement" else fin_status)) if ok_run else fin_status,
        result_ptr=str(artifact_path),
        verdict=verdict,
        check_status=chk_badge,
        actor_peer=peer_id,
        notify_peer=caller_peer,
    )

    # IMPORTANT PROTOCOL GUARANTEE:
    # Even when the worker KEPT GOING (`ok_run == True`) and delivered a VERDICT/DONE,
    # if ANY error or missing-data condition occurred, send an explicit `KIND:NEED_DATA` or `KIND:ERROR`
    # wire message to the initiator (`caller_peer`) so it knows to prepare extra data!
    if caller_peer and caller_peer != peer_id:
        if ok_run and has_nonfatal_err:
            err_kind = "NEED_DATA" if need_data else "ERROR"
            err_summary = need_data or (rep_errors[0] if rep_errors else tool_errors[-1])
            store.send_message(
                from_peer=peer_id,
                to_peer=caller_peer,
                kind=err_kind,
                task_id=task_id,
                ptr=str(artifact_path),
                check_badge="keep-going",
                summary=f"Kept going; {err_summary}",
            )
        elif (not ok_run) and need_data:
            store.send_message(
                from_peer=peer_id,
                to_peer=caller_peer,
                kind="NEED_DATA",
                task_id=task_id,
                ptr=str(artifact_path),
                check_badge=chk_badge,
                summary=need_data,
            )
    try:
        spec_path.unlink()
    except OSError:
        pass
    return 0 if rc == 0 else 1


def stop_worker(store: DeskStore, worker_id: str, reason: str = "Interrupted") -> Dict[str, Any]:
    """Interrupt a running background worker cleanly (mark interrupted in DB first, then terminate OS process tree)."""
    workers = [w for w in store.list_workers(limit=100) if w["worker_id"] == worker_id]
    if not workers:
        raise KeyError(f"Worker {worker_id} not found")
    w = workers[0]
    pid = int(w.get("pid") or 0)

    # Persist 'interrupted' state BEFORE killing PID so the supervisor waking from proc.wait() never races to 'failed'
    updated_w = store.upsert_worker(
        worker_id=worker_id,
        task_id=w["task_id"],
        vendor=w["vendor"],
        peer_id=w["peer_id"],
        session_ref=w.get("session_ref") or "",
        status="interrupted",
        finished_at=time.time(),
    )
    if w.get("peer_id"):
        existing_peers = [p for p in store.list_peers() if p["peer_id"] == w["peer_id"]]
        p_vendor = existing_peers[0]["vendor"] if existing_peers else w["vendor"]
        store.upsert_peer(peer_id=w["peer_id"], vendor=p_vendor, status="idle")
    t = store.get_task(w["task_id"])
    if t and t.get("status") in ("running", "queued"):
        store.update_task(
            w["task_id"],
            status="blocked",
            verdict=f"INTERRUPTED: {reason}"[:240],
            check_status="interrupted",
            actor_peer=w.get("peer_id") or "system",
        )

    if pid > 0:
        if os.name == "nt":
            killed_tree = False
            try:
                tk = subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    capture_output=True,
                    timeout=3.0,
                    **_no_window_kw(),
                )
                killed_tree = (tk.returncode == 0)
            except Exception:
                killed_tree = False
            if not killed_tree:
                try:
                    os.kill(pid, signal.SIGTERM)
                except Exception:
                    pass
        else:
            try:
                os.killpg(pid, signal.SIGTERM)
            except Exception:
                try:
                    os.kill(pid, signal.SIGTERM)
                except Exception:
                    pass

    return updated_w


def main() -> int:
    ap = argparse.ArgumentParser(description="Agent Desk detached worker supervisor")
    ap.add_argument("--worker-spec", required=True)
    args = ap.parse_args()
    return execute_worker_spec(Path(args.worker_spec))


if __name__ == "__main__":
    sys.exit(main())

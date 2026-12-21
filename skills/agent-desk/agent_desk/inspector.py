"""Zero-token live session, transcript, resource (/proc), and git conflict inspector.

Supports:
- Claude Code (`~/.claude/sessions/*.json` + `~/.claude/projects/*/*.jsonl`)
- Google Antigravity (`~/.gemini/antigravity*/brain/*/.system_generated/logs/transcript.jsonl`)
- Canonical inclusive token & cache-hit % normalization with `(mtime_ns, size)` bounded cache (ModStage pattern).
"""

from __future__ import annotations

from collections import Counter
import ctypes
from datetime import datetime, timezone
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .protocol import est_tokens, parse_pointer

# Bounded (path -> (mtime_ns, size, parsed_summary)) cache so polling costs <1 ms and 0 tokens
_TRANSCRIPT_CACHE: Dict[str, Tuple[int, int, Dict[str, Any]]] = {}
_GIT_DIRTY_CACHE: Dict[str, Tuple[float, List[str], str]] = {}
_CLK_TCK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
_PAGE_SIZE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096


def _no_window_kw() -> Dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def _get_parent_pid_map_win32() -> Dict[int, Tuple[int, str]]:
    """Fast (<0.5 ms) Win32 process snapshot mapping pid -> (ppid, exe_name)."""
    if os.name != "nt":
        return {}
    out: Dict[int, Tuple[int, str]] = {}
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
        k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        k32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32FirstW.restype = ctypes.c_int
        k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32NextW.restype = ctypes.c_int
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int

        invalid = ctypes.c_void_p(-1).value
        snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
        if not snap or snap == invalid:
            return out
        try:
            pe = _PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            if k32.Process32FirstW(snap, ctypes.byref(pe)):
                while True:
                    out[int(pe.th32ProcessID)] = (int(pe.th32ParentProcessID), str(pe.szExeFile or ""))
                    if not k32.Process32NextW(snap, ctypes.byref(pe)):
                        break
        finally:
            k32.CloseHandle(snap)
    except Exception:
        pass
    return out


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong(0)
                if k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return code.value == 259  # STILL_ACTIVE
                return True
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def find_vendor_cli(binary_name: str) -> Optional[str]:
    """Locate vendor CLI (`agy`, `claude`, `codex`), probing Windows/user bin paths when off PATH."""
    found = shutil.which(binary_name)
    if found:
        return found
    home = Path.home()
    candidates: List[Path] = []
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        if binary_name == "agy":
            candidates.extend(
                [
                    local_app / "agy" / "bin" / "agy.exe",
                    local_app / "Programs" / "agy" / "bin" / "agy.exe",
                    home / ".local" / "bin" / "agy.exe",
                    home / ".local" / "bin" / "agy.cmd",
                ]
            )
        elif binary_name == "claude":
            candidates.extend(
                [
                    home / ".local" / "bin" / "claude.exe",
                    home / ".local" / "bin" / "claude.cmd",
                    local_app / "Programs" / "claude" / "claude.exe",
                ]
            )
        else:
            candidates.append(home / ".local" / "bin" / f"{binary_name}.exe")
    else:
        candidates.append(home / ".local" / "bin" / binary_name)

    for cand in candidates:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


def read_proc_resources(pid: int) -> Dict[str, Any]:
    """Read CPU, RSS RAM (MB), state, threads, and CWD from /proc/<pid> on Linux (with Windows liveness support)."""
    if pid <= 0:
        return {"alive": False, "pid": pid, "rss_mb": 0.0, "cpu_s": 0.0, "threads": 0, "state": "exited"}
    if os.name == "nt":
        alive = pid_alive(pid)
        return {
            "alive": alive,
            "pid": pid,
            "rss_mb": 0.0,
            "cpu_s": 0.0,
            "threads": 1 if alive else 0,
            "state": "running" if alive else "exited",
        }
    if not Path(f"/proc/{pid}").exists():
        return {"alive": False, "pid": pid, "rss_mb": 0.0, "cpu_s": 0.0, "threads": 0, "state": "exited"}
    info: Dict[str, Any] = {"alive": True, "pid": pid, "rss_mb": 0.0, "cpu_s": 0.0, "threads": 1, "state": "S"}
    try:
        stat_raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        rparen = stat_raw.rfind(")")
        fields = stat_raw[rparen + 2 :].split()
        info["state"] = fields[0]
        utime = int(fields[11])
        stime = int(fields[12])
        info["cpu_s"] = round((utime + stime) / float(_CLK_TCK), 2)
        info["threads"] = int(fields[17])
        rss_pages = int(fields[21])
        info["rss_mb"] = round((rss_pages * _PAGE_SIZE) / (1024.0 * 1024.0), 1)
    except Exception:
        pass
    try:
        info["cwd"] = os.readlink(f"/proc/{pid}/cwd")
    except Exception:
        pass
    return info


def _cache_get_or_parse(path: str, parser_fn) -> Dict[str, Any]:
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (st.st_mtime_ns, st.st_size)
    cached = _TRANSCRIPT_CACHE.get(path)
    if cached and cached[0] == key[0] and cached[1] == key[1]:
        return cached[2]
    parsed = parser_fn(path)
    if len(_TRANSCRIPT_CACHE) > 96:
        _TRANSCRIPT_CACHE.clear()
    _TRANSCRIPT_CACHE[path] = (key[0], key[1], parsed)
    return parsed


def _tail_lines(path: str, max_bytes: int = 262144) -> Tuple[List[str], bool]:
    """Read full lines if small, or tail max_bytes plus head 16KB for metadata."""
    p = Path(path)
    size = p.stat().st_size
    with p.open("rb") as f:
        if size <= max_bytes:
            raw = f.read().decode("utf-8", errors="replace")
            return [ln for ln in raw.splitlines() if ln.strip()], False
        head = f.read(16384).decode("utf-8", errors="replace").splitlines()[:15]
        f.seek(max(0, size - max_bytes))
        tail_chunk = f.read().decode("utf-8", errors="replace").splitlines()[1:]
        return [ln for ln in (head + tail_chunk) if ln.strip()], True


def parse_antigravity_transcript(path: str) -> Dict[str, Any]:
    """Parse Antigravity transcript.jsonl with canonical inclusive token math."""
    uncached_in = 0
    cache_read = 0
    out_toks = 0
    model = ""
    model_counts: Counter[str] = Counter()
    turns: List[Dict[str, Any]] = []
    commands: List[Dict[str, Any]] = []
    bg_tasks: List[Dict[str, Any]] = []
    touched_files: List[str] = []
    final_response = ""

    # Read full lines for accurate token totals up to 4MB, otherwise stream lines fast
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                uncached_in += int(d.get("input_tokens") or 0)
                cache_read += int(d.get("cache_read_tokens") or 0)
                out_toks += int(d.get("output_tokens") or 0)
                if d.get("model"):
                    model = str(d["model"])
                    model_counts[model] += 1

                src = d.get("source") or d.get("type") or ""
                content = d.get("content")
                ts = d.get("created_at") or ""

                if isinstance(content, str) and content.strip():
                    role = "user" if "user" in str(src).lower() else "assistant"
                    clean_c = content.strip()
                    turns.append(
                        {
                            "role": role,
                            "step": d.get("step_index"),
                            "timestamp": ts,
                            "text": clean_c[:1600],
                        }
                    )
                    if role == "assistant":
                        final_response = clean_c[:3200]

                tcs = d.get("tool_calls")
                if isinstance(tcs, list):
                    for tc in tcs:
                        if not isinstance(tc, dict):
                            continue
                        tname = tc.get("name") or tc.get("tool_name") or "tool"
                        args = tc.get("args") or tc.get("arguments") or {}
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except Exception:
                                args = {"raw": args[:200]}
                        if not isinstance(args, dict):
                            args = {}
                        cmd_str = (
                            args.get("CommandLine")
                            or args.get("Path")
                            or args.get("query")
                            or args.get("Role")
                            or json.dumps(args)[:140]
                        )
                        commands.append(
                            {
                                "tool": tname,
                                "detail": str(cmd_str)[:240],
                                "timestamp": ts,
                            }
                        )
                        if tname in ("write_file", "edit_file") and args.get("Path"):
                            fp = str(args["Path"])
                            if fp not in touched_files:
                                touched_files.append(fp)
                        if tname in ("invoke_subagent", "schedule", "manage_task") or args.get("IsDaemon"):
                            bg_tasks.append(
                                {
                                    "kind": tname,
                                    "detail": str(cmd_str)[:200],
                                    "timestamp": ts,
                                }
                            )
    except Exception:
        pass

    # Antigravity input_tokens is exclusive of cache_read_tokens -> normalize to canonical inclusive input
    canonical_in = uncached_in + cache_read
    cache_hit_pct = round((100.0 * cache_read / canonical_in), 1) if canonical_in > 0 else 0.0
    main_model = model_counts.most_common(1)[0][0] if model_counts else model

    return {
        "vendor": "antigravity",
        "transcript_path": path,
        "model": model or main_model,
        "main_model": main_model or model,
        "canonical_input_tokens": canonical_in,
        "uncached_input_tokens": uncached_in,
        "cache_read_tokens": cache_read,
        "output_tokens": out_toks,
        "total_tokens": canonical_in + out_toks,
        "cache_hit_pct": cache_hit_pct,
        "recent_turns": turns[-14:],
        "final_response": final_response,
        "recent_commands": commands[-25:],
        "background_tasks": bg_tasks[-15:],
        "touched_files": touched_files[-30:],
    }


def parse_claude_transcript(path: str) -> Dict[str, Any]:
    """Parse Claude Code project session .jsonl with canonical inclusive token math."""
    uncached_in = 0
    cache_create = 0
    cache_read = 0
    out_toks = 0
    model = ""
    model_counts: Counter[str] = Counter()
    cwd = ""
    git_branch = ""
    turns: List[Dict[str, Any]] = []
    commands: List[Dict[str, Any]] = []
    bg_tasks: List[Dict[str, Any]] = []
    touched_files: List[str] = []
    final_response = ""

    try:
        lines, _ = _tail_lines(path, max_bytes=524288)
        for line in lines:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("cwd"):
                cwd = str(d["cwd"])
            if d.get("gitBranch"):
                git_branch = str(d["gitBranch"])
            ts = d.get("timestamp") or ""
            etype = d.get("type")
            msg = d.get("message") if isinstance(d.get("message"), dict) else {}

            if etype == "user":
                c = msg.get("content")
                txt = ""
                if isinstance(c, str):
                    txt = c.strip()
                elif isinstance(c, list):
                    parts = [
                        b.get("text", "")
                        for b in c
                        if isinstance(b, dict) and b.get("type") == "text"
                    ]
                    txt = "\n".join(p for p in parts if p).strip()
                if txt:
                    turns.append({"role": "user", "timestamp": ts, "text": txt[:1600]})

            elif etype == "assistant":
                if msg.get("model"):
                    m_val = str(msg["model"])
                    if m_val and not m_val.startswith("<synthetic"):
                        model = m_val
                        model_counts[m_val] += 1
                usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
                uncached_in += int(usage.get("input_tokens") or 0)
                cache_create += int(usage.get("cache_creation_input_tokens") or 0)
                cache_read += int(usage.get("cache_read_input_tokens") or 0)
                out_toks += int(usage.get("output_tokens") or 0)

                c = msg.get("content")
                if isinstance(c, list):
                    text_parts = []
                    for blk in c:
                        if not isinstance(blk, dict):
                            continue
                        btype = blk.get("type")
                        if btype == "text" and blk.get("text"):
                            text_parts.append(str(blk["text"]).strip())
                        elif btype == "tool_use":
                            tname = str(blk.get("name") or "tool")
                            inp = blk.get("input") if isinstance(blk.get("input"), dict) else {}
                            detail = (
                                inp.get("command")
                                or inp.get("file_path")
                                or inp.get("pattern")
                                or inp.get("description")
                                or json.dumps(inp)[:140]
                            )
                            commands.append(
                                {"tool": tname, "detail": str(detail)[:240], "timestamp": ts}
                            )
                            if tname in ("Edit", "Write", "MultiEdit") and inp.get("file_path"):
                                fp = str(inp["file_path"])
                                if fp not in touched_files:
                                    touched_files.append(fp)
                            if tname in ("Task", "Agent") or inp.get("run_in_background"):
                                bg_tasks.append(
                                    {"kind": tname, "detail": str(detail)[:200], "timestamp": ts}
                                )
                    if text_parts:
                        joined = "\n".join(text_parts)
                        turns.append({"role": "assistant", "timestamp": ts, "text": joined[:1600]})
                        final_response = joined[:3200]
    except Exception:
        pass

    canonical_in = uncached_in + cache_create + cache_read
    cache_hit_pct = round((100.0 * cache_read / canonical_in), 1) if canonical_in > 0 else 0.0
    main_model = model_counts.most_common(1)[0][0] if model_counts else model
    if not main_model:
        main_model = _default_claude_model()
        model = model or main_model

    return {
        "vendor": "claude",
        "transcript_path": path,
        "model": model,
        "main_model": main_model,
        "cwd": cwd,
        "git_branch": git_branch,
        "canonical_input_tokens": canonical_in,
        "uncached_input_tokens": uncached_in,
        "cache_read_tokens": cache_read,
        "output_tokens": out_toks,
        "total_tokens": canonical_in + out_toks,
        "cache_hit_pct": cache_hit_pct,
        "recent_turns": turns[-14:],
        "final_response": final_response,
        "recent_commands": commands[-25:],
        "background_tasks": bg_tasks[-15:],
        "touched_files": touched_files[-30:],
    }


def _default_claude_model() -> str:
    try:
        sp = Path(os.path.expanduser("~/.claude/settings.json"))
        if sp.exists():
            d = json.loads(sp.read_text(encoding="utf-8"))
            if d.get("model"):
                return str(d["model"])
    except Exception:
        pass
    return ""


def find_claude_transcript(session_id: str) -> Optional[str]:
    if not session_id:
        return None
    if session_id.startswith("agent-"):
        sub_matches = glob.glob(os.path.expanduser(f"~/.claude/projects/*/*/subagents/{session_id}.jsonl"))
        if sub_matches:
            return sub_matches[0]
    matches = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{session_id}.jsonl"))
    return matches[0] if matches else None


def discover_claude_subagents(parent_session_id: str, max_items: int = 12) -> List[Dict[str, Any]]:
    """Discover native Claude Code subagents spawned by `parent_session_id`."""
    if not parent_session_id:
        return []
    meta_files = sorted(
        glob.glob(os.path.expanduser(f"~/.claude/projects/*/{parent_session_id}/subagents/agent-*.meta.json")),
        key=lambda p: os.path.getmtime(p),
        reverse=True,
    )[:max_items]
    out: List[Dict[str, Any]] = []
    for mf in meta_files:
        try:
            meta = json.loads(Path(mf).read_text(encoding="utf-8"))
        except Exception:
            continue
        sub_id = Path(mf).name.replace(".meta.json", "")
        jsonl_path = mf.replace(".meta.json", ".jsonl")
        mtime = os.path.getmtime(jsonl_path) if os.path.exists(jsonl_path) else os.path.getmtime(mf)
        finished = bool(meta.get("finished", True))
        model = str(meta.get("pickedEffortModel") or meta.get("model") or "")
        out.append(
            {
                "subagent_id": sub_id,
                "parent_session_id": parent_session_id,
                "vendor": "claude",
                "agent_type": str(meta.get("agentType") or "subagent"),
                "description": str(meta.get("description") or meta.get("name") or sub_id),
                "model": model,
                "main_model": model,
                "spawn_depth": int(meta.get("spawnDepth") or 1),
                "status": "done" if finished else "running",
                "finished": finished,
                "updated_at": mtime,
                "transcript_path": jsonl_path if os.path.exists(jsonl_path) else "",
            }
        )
    return out


def resolve_initiator_aliases(
    peers: List[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    discovered: List[Dict[str, Any]],
) -> Dict[str, str]:
    """Map ephemeral `claude-<bash_pid>` task creators back to their true initiating session peer_id."""
    aliases: Dict[str, str] = {}
    registered_ids = {p["peer_id"] for p in peers}

    # Build candidate sessions with their peer handle (registered peer_id if adopted, else discovered name)
    candidates: List[Tuple[str, str, str, str]] = []  # (handle, session_id, cwd, vendor)
    sid_to_peer = {p["session_id"]: p["peer_id"] for p in peers if p.get("session_id")}
    for p in peers:
        if p.get("session_id") and p.get("transport") != "headless":
            candidates.append((p["peer_id"], p["session_id"], p.get("cwd") or "", (p.get("vendor") or "").lower()))
    for s in discovered:
        sid = s.get("session_id") or ""
        if sid and sid not in sid_to_peer:
            candidates.append((s.get("name") or sid[:8], sid, s.get("cwd") or "", (s.get("vendor") or "").lower()))

    for t in tasks:
        creator = str(t.get("creator_peer") or "")
        tid = str(t.get("task_id") or "")
        if not creator or creator in registered_ids or creator in ("user", "desk-ui", "human"):
            continue
        if creator in aliases:
            continue

        want_vendor = "claude" if creator.startswith("claude") else ("antigravity" if creator.startswith("agy") else "")
        ws = t.get("workspace") or ""
        ordered = [
            c for c in candidates
            if (not want_vendor or want_vendor in c[3])
            and (not ws or not c[2] or c[2] == ws)
        ]
        matched_handle = ""
        for handle, sid, _cwd, _vnd in ordered:
            tp = find_claude_transcript(sid) if "claude" in _vnd else find_antigravity_transcript(sid)
            if not tp or not os.path.exists(tp):
                continue
            try:
                with open(tp, "rb") as f:
                    f.seek(max(0, os.path.getsize(tp) - 1048576))
                    tail_txt = f.read().decode("utf-8", errors="replace")
                if tid and tid in tail_txt:
                    matched_handle = handle
                    break
            except Exception:
                continue
        if matched_handle:
            aliases[creator] = matched_handle

    return aliases


def find_antigravity_transcript_with_surface(session_id: str) -> Tuple[Optional[str], str]:
    if not session_id:
        return None, ""
    for root in ("antigravity", "antigravity-cli", "antigravity-ide"):
        cand = os.path.expanduser(
            f"~/.gemini/{root}/brain/{session_id}/.system_generated/logs/transcript.jsonl"
        )
        if os.path.exists(cand):
            return cand, root
    return None, ""


def find_antigravity_transcript(session_id: str) -> Optional[str]:
    return find_antigravity_transcript_with_surface(session_id)[0]


def discover_local_sessions(max_recent: int = 16) -> List[Dict[str, Any]]:
    """Auto-discover live & recent Claude Code and Antigravity sessions on this machine."""
    discovered: List[Dict[str, Any]] = []
    now = time.time()

    # 1. Claude Code sessions (~/.claude/sessions/*.json)
    claude_meta_files = sorted(
        glob.glob(os.path.expanduser("~/.claude/sessions/*.json")),
        key=lambda p: os.path.getmtime(p),
        reverse=True,
    )[: max_recent]
    for mf in claude_meta_files:
        try:
            meta = json.loads(Path(mf).read_text(encoding="utf-8"))
        except Exception:
            continue
        pid = int(meta.get("pid") or 0)
        alive = pid_alive(pid)
        mtime = os.path.getmtime(mf)
        if not alive and (now - mtime) > 86400:
            continue
        sid = str(meta.get("sessionId") or "")
        tp = find_claude_transcript(sid)
        tdata = _cache_get_or_parse(tp, parse_claude_transcript) if tp else {}
        proc = read_proc_resources(pid) if alive else {"alive": False, "pid": pid, "rss_mb": 0.0, "cpu_s": 0.0}
        discovered.append(
            {
                "session_id": sid,
                "vendor": "claude",
                "surface": "claude-cli",
                "window_kind": "live_window",
                "name": meta.get("name") or f"claude-{sid[:8]}",
                "pid": pid,
                "alive": alive,
                "status": meta.get("status") if alive else "offline",
                "cwd": meta.get("cwd") or tdata.get("cwd") or proc.get("cwd", ""),
                "git_branch": tdata.get("git_branch", ""),
                "model": tdata.get("main_model") or tdata.get("model") or _default_claude_model(),
                "main_model": tdata.get("main_model") or tdata.get("model") or _default_claude_model(),
                "has_ipc_socket": bool(meta.get("messagingSocketPath")),
                "updated_at": mtime,
                "resources": proc,
                "tokens": {
                    "input": tdata.get("canonical_input_tokens", 0),
                    "cache_read": tdata.get("cache_read_tokens", 0),
                    "output": tdata.get("output_tokens", 0),
                    "total": tdata.get("total_tokens", 0),
                    "cache_hit_pct": tdata.get("cache_hit_pct", 0.0),
                },
                "last_command": (tdata.get("recent_commands") or [{}])[-1].get("detail", ""),
                "quiet_for_s": round(max(0.0, now - mtime), 1),
                "subagents": discover_claude_subagents(sid),
            }
        )

    # 2. Antigravity conversations (~/.gemini/antigravity*/brain/*/.system_generated/logs/transcript.jsonl)
    agy_transcripts = sorted(
        glob.glob(
            os.path.expanduser("~/.gemini/antigravity*/brain/*/.system_generated/logs/transcript.jsonl")
        ),
        key=lambda p: os.path.getmtime(p),
        reverse=True,
    )[: max_recent]
    for tp in agy_transcripts:
        mtime = os.path.getmtime(tp)
        if (now - mtime) > 86400 * 2:
            continue
        parts = Path(tp).parts
        try:
            b_idx = parts.index("brain")
            cid = parts[b_idx + 1]
            surface = parts[b_idx - 1]
        except ValueError:
            continue
        tdata = _cache_get_or_parse(tp, parse_antigravity_transcript)
        quiet_s = round(max(0.0, now - mtime), 1)
        is_hot = quiet_s < 300
        discovered.append(
            {
                "session_id": cid,
                "vendor": "antigravity",
                "surface": surface,
                "window_kind": "headless_worker" if surface == "antigravity-cli" else "live_window",
                "name": f"agy-{cid[:8]}",
                "pid": 0,
                "alive": is_hot,
                "status": "active" if quiet_s < 45 else ("idle" if is_hot else "recent"),
                "cwd": "",
                "git_branch": "",
                "model": tdata.get("main_model") or tdata.get("model", ""),
                "main_model": tdata.get("main_model") or tdata.get("model", ""),
                "updated_at": mtime,
                "resources": {"alive": is_hot, "pid": 0, "rss_mb": 0.0, "cpu_s": 0.0},
                "tokens": {
                    "input": tdata.get("canonical_input_tokens", 0),
                    "cache_read": tdata.get("cache_read_tokens", 0),
                    "output": tdata.get("output_tokens", 0),
                    "total": tdata.get("total_tokens", 0),
                    "cache_hit_pct": tdata.get("cache_hit_pct", 0.0),
                },
                "last_command": (tdata.get("recent_commands") or [{}])[-1].get("detail", ""),
                "quiet_for_s": quiet_s,
            }
        )

    discovered.sort(key=lambda x: (1 if x.get("alive") else 0, x.get("updated_at", 0)), reverse=True)
    return discovered[:max_recent]


def inspect_session_detail(session_id: str, vendor: str = "", pid: int = 0) -> Dict[str, Any]:
    """Full inspection payload for SessionPreviewModal (transcript slice, final answer, commands, bg tasks, resources)."""
    tp = None
    surface = ""
    parsed: Dict[str, Any] = {}
    if vendor == "claude" or not vendor:
        tp = find_claude_transcript(session_id)
        if tp:
            surface = "claude-cli"
            parsed = _cache_get_or_parse(tp, parse_claude_transcript)
    if not tp and (vendor in ("antigravity", "agy") or not vendor):
        tp, surface = find_antigravity_transcript_with_surface(session_id)
        if tp:
            parsed = _cache_get_or_parse(tp, parse_antigravity_transcript)

    # Also check if pid can be resolved from ~/.claude/sessions/*.json
    if pid <= 0 and session_id:
        for mf in glob.glob(os.path.expanduser("~/.claude/sessions/*.json")):
            try:
                m = json.loads(Path(mf).read_text(encoding="utf-8"))
                if m.get("sessionId") == session_id:
                    pid = int(m.get("pid") or 0)
                    break
            except Exception:
                pass

    proc = read_proc_resources(pid) if pid > 0 else {"alive": False, "pid": 0, "rss_mb": 0.0, "cpu_s": 0.0}
    mtime = os.path.getmtime(tp) if tp and os.path.exists(tp) else 0.0
    eff_vendor = parsed.get("vendor") or vendor or "unknown"
    if eff_vendor in ("antigravity", "agy"):
        cli_resumable = (not session_id) or (surface == "antigravity-cli")
    elif eff_vendor == "claude":
        cli_resumable = True
    else:
        cli_resumable = not bool(session_id)

    return {
        "session_id": session_id,
        "vendor": eff_vendor,
        "surface": surface,
        "cli_resumable": cli_resumable,
        "transcript_path": tp or "",
        "updated_at": mtime,
        "quiet_for_s": round(max(0.0, time.time() - mtime), 1) if mtime else None,
        "resources": proc,
        **parsed,
    }


def detect_git_dirty_and_conflicts(
    workspaces: List[str], leases: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Scan active git workspaces for dirty files and detect lease overlaps / unleased edits."""
    now = time.time()
    dirty_by_ws: Dict[str, List[str]] = {}
    branch_by_ws: Dict[str, str] = {}
    conflicts: List[Dict[str, Any]] = []

    unique_ws = sorted({str(Path(w).resolve()) for w in workspaces if w and os.path.isdir(w)})
    for ws in unique_ws[:10]:
        cached = _GIT_DIRTY_CACHE.get(ws)
        if cached and (now - cached[0]) < 3.0:
            files, branch = cached[1], cached[2]
        else:
            files = []
            branch = ""
            try:
                res = subprocess.run(
                    ["git", "-C", ws, "status", "--porcelain", "-b"],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                    **_no_window_kw(),
                )
                if res.returncode == 0:
                    for idx, ln in enumerate(res.stdout.splitlines()):
                        if idx == 0 and ln.startswith("## "):
                            branch = ln[3:].split("...")[0].strip()
                            continue
                        if len(ln) > 3:
                            fp = ln[3:].strip().split(" -> ")[-1]
                            files.append(fp)
            except Exception:
                pass
            _GIT_DIRTY_CACHE[ws] = (now, files, branch)
        dirty_by_ws[ws] = files
        branch_by_ws[ws] = branch

        # Cross-check multiple leases or dirty files against exclusive leases
        ws_leases = [l for l in leases if l.get("workspace") == ws]
        for fp in files:
            holders = [
                l["owner_peer"]
                for l in ws_leases
                if fp == l["path_pattern"] or fp.startswith(l["path_pattern"].rstrip("/") + "/")
            ]
            if len(set(holders)) > 1:
                conflicts.append(
                    {
                        "workspace": ws,
                        "file": fp,
                        "type": "multi_lease_overlap",
                        "peers": sorted(set(holders)),
                    }
                )

    return {
        "dirty_by_workspace": dirty_by_ws,
        "branch_by_workspace": branch_by_ws,
        "conflicts": conflicts,
    }


def _classify_step_kind(tool_name: str) -> str:
    t = (tool_name or "").lower()
    if any(k in t for k in ("read", "view", "glob", "list_dir", "pointer")):
        return "READ"
    if any(k in t for k in ("grep", "search", "find")):
        return "SEARCH"
    if any(k in t for k in ("edit", "write", "replace")):
        return "WRITE"
    if any(k in t for k in ("command", "bash", "exec", "shell")):
        return "CMD"
    if any(k in t for k in ("subagent", "task", "agent", "delegate")):
        return "AGENT"
    if "think" in t:
        return "THINK"
    return "TOOL"


def parse_worker_stream_activity(log_path: str) -> Dict[str, Any]:
    """Extract live internal steps from an `agy --output-format stream-json` or `claude` worker log."""
    steps: List[Dict[str, Any]] = []
    thinking_toks = 0
    total_toks = 0
    current_action = ""
    if not log_path or not os.path.exists(log_path):
        return {"steps": [], "current_action": "", "thinking_tokens": 0, "total_tokens": 0}

    try:
        lines, _ = _tail_lines(log_path, max_bytes=131072)
        for ln in lines:
            s = ln.strip()
            if not s.startswith("{"):
                if "jetski:" in s or "Error:" in s:
                    current_action = s[:110]
                    steps.append({"kind": "ERR", "tool": "error", "detail": s[:110], "state": "DONE"})
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            ev = obj.get("event")
            if ev == "step_update" and isinstance(obj.get("step_update"), dict):
                su = obj["step_update"]
                stype = str(su.get("step_type") or "")
                state = str(su.get("state") or "DONE")
                usage = su.get("usage") if isinstance(su.get("usage"), dict) else {}
                thinking_toks += int(usage.get("thinking_tokens") or 0)
                total_toks = max(total_toks, int(usage.get("total_tokens") or 0))
                if stype == "tool":
                    tname = str(su.get("tool_name") or "tool")
                    tinfo = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {}
                    params = tinfo.get("parameters") if isinstance(tinfo.get("parameters"), dict) else {}
                    detail = (
                        params.get("CommandLine")
                        or params.get("Path")
                        or params.get("TargetFile")
                        or params.get("Query")
                        or json.dumps(params)[:90]
                    )
                    kind = _classify_step_kind(tname)
                    steps.append(
                        {
                            "kind": kind,
                            "tool": tname,
                            "detail": str(detail)[:110],
                            "state": state,
                            "duration_s": su.get("duration_seconds"),
                        }
                    )
                    current_action = f"{tname}: {str(detail)[:80]}"
                elif stype == "agent_response":
                    delta = str(su.get("text_delta") or "").strip().splitlines()
                    headline = delta[0][:90] if delta else "generating verdict..."
                    steps.append({"kind": "RESP", "tool": "response", "detail": headline, "state": state})
                    current_action = f"response: {headline}"
            elif "usage" in obj and isinstance(obj["usage"], dict):
                u = obj["usage"]
                thinking_toks = max(thinking_toks, int(u.get("thinking_tokens") or 0))
                total_toks = max(total_toks, int(u.get("total_tokens") or 0))
                denied = obj.get("denied_actions")
                if isinstance(denied, list) and denied:
                    dn = ",".join(str(x.get("action") or "tool") for x in denied if isinstance(x, dict))
                    steps.append({"kind": "ERR", "tool": "denied", "detail": f"denied: {dn}", "state": "DONE"})
                    current_action = f"permission denied: {dn}"
    except Exception:
        pass

    return {
        "steps": steps[-10:],
        "current_action": current_action,
        "thinking_tokens": thinking_toks,
        "total_tokens": total_toks,
    }


def collect_agent_activities(
    peers: List[Dict[str, Any]],
    workers: List[Dict[str, Any]],
    discovered: List[Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Build per-peer internal work activity snapshot (recent tool steps, current action, token stats)."""
    out: Dict[str, Dict[str, Any]] = {}
    disc_by_sid = {s["session_id"]: s for s in discovered if s.get("session_id")}
    worker_by_peer: Dict[str, Dict[str, Any]] = {}
    for w in workers:
        if w.get("peer_id") and w["peer_id"] not in worker_by_peer:
            worker_by_peer[w["peer_id"]] = w

    for p in peers:
        pid_name = p["peer_id"]
        sid = p.get("session_id") or ""
        vendor = p.get("vendor") or ""
        steps: List[Dict[str, Any]] = []
        current_action = ""
        tok_total = 0
        cache_pct = 0.0
        main_model = str(p.get("model") or "")

        # 1. Check worker stream-json log first if headless worker
        w = worker_by_peer.get(pid_name)
        if w:
            if w.get("log_path"):
                wa = parse_worker_stream_activity(w["log_path"])
                steps.extend(wa["steps"])
                current_action = wa["current_action"]
                tok_total = wa["total_tokens"]
            if not sid and w.get("session_ref"):
                sid = w["session_ref"]
            if not main_model and w.get("cmd_json"):
                try:
                    argv = json.loads(w["cmd_json"])
                    if "--model" in argv:
                        idx = argv.index("--model")
                        if idx + 1 < len(argv):
                            main_model = str(argv[idx + 1])
                except Exception:
                    pass

        # 2. Enrich from live Claude / Antigravity session transcript if available
        if sid:
            tp = find_claude_transcript(sid) if "claude" in vendor.lower() else find_antigravity_transcript(sid)
            if not tp:
                tp = find_claude_transcript(sid) or find_antigravity_transcript(sid)
            if tp:
                norm_tp = tp.replace("\\", "/")
                parser = parse_claude_transcript if norm_tp.endswith(".jsonl") and "/.claude/" in norm_tp else parse_antigravity_transcript
                td = _cache_get_or_parse(tp, parser)
                tok_total = max(tok_total, int(td.get("total_tokens") or 0))
                cache_pct = float(td.get("cache_hit_pct") or 0.0)
                if not main_model:
                    main_model = str(td.get("main_model") or td.get("model") or "")
                if not steps:
                    for cmd in (td.get("recent_commands") or [])[-8:]:
                        tname = str(cmd.get("tool") or "tool")
                        steps.append(
                            {
                                "kind": _classify_step_kind(tname),
                                "tool": tname,
                                "detail": str(cmd.get("detail") or "")[:110],
                                "state": "DONE",
                            }
                        )
                if not current_action and steps:
                    last = steps[-1]
                    current_action = f"{last['tool']}: {last['detail'][:75]}"
            elif sid in disc_by_sid:
                dtok = disc_by_sid[sid].get("tokens") or {}
                tok_total = max(tok_total, int(dtok.get("total") or 0))
                cache_pct = float(dtok.get("cache_hit_pct") or 0.0)
                main_model = main_model or str(disc_by_sid[sid].get("main_model") or disc_by_sid[sid].get("model") or "")

        if not main_model:
            if "claude" in vendor.lower():
                # Match active discovered Claude session in same CWD or default model
                same_cwd = [s for s in discovered if s.get("vendor") == "claude" and p.get("cwd") and s.get("cwd") == p.get("cwd") and s.get("main_model")]
                main_model = same_cwd[0]["main_model"] if same_cwd else _default_claude_model()
            elif "agy" in vendor.lower() or "antigravity" in vendor.lower():
                recent_agy = [s for s in discovered if s.get("vendor") == "antigravity" and s.get("main_model")]
                if recent_agy:
                    main_model = recent_agy[0]["main_model"]

        subagents = discover_claude_subagents(sid) if (sid and "claude" in vendor.lower()) else []
        try:
            peer_meta = json.loads(p.get("meta_json") or "{}") if isinstance(p.get("meta_json"), str) else (p.get("meta") or {})
        except Exception:
            peer_meta = {}
        surface = str(peer_meta.get("surface") or "")
        current_tool = str(peer_meta.get("current_tool") or "")
        last_hook_event = str(peer_meta.get("last_event") or "")
        if p.get("transport") == "headless" or peer_meta.get("window_kind") == "headless_worker" or surface == "antigravity-cli":
            window_kind = "headless_worker"
        elif p.get("transport") == "live-hook" or peer_meta.get("window_kind") == "live_window" or (sid and p.get("transport") in ("cli", "mcp")):
            window_kind = "live_window"
        else:
            window_kind = "cli_peer"

        if p.get("status") == "running" and current_tool and not w:
            current_action = f"{current_tool} (live)" if not current_action else f"{current_tool} · {current_action[:70]}"

        out[pid_name] = {
            "peer_id": pid_name,
            "main_model": main_model,
            "window_kind": window_kind,
            "surface": surface,
            "current_tool": current_tool,
            "last_hook_event": last_hook_event,
            "subagents": subagents,
            "steps": steps[-8:],
            "current_action": current_action or ("waiting / idle" if p.get("status") == "idle" else p.get("status", "idle")),
            "total_tokens": tok_total,
            "cache_hit_pct": cache_pct,
            "worker_status": w.get("status") if w else None,
            "worker_id": w.get("worker_id") if w else "",
        }
    return out


_BUILTIN_AGY_FAMILIES: List[Dict[str, Any]] = [
    {
        "id": "gemini-4-neon",
        "label": "Gemini 4 Neon",
        "efforts": ["low", "medium", "high", "xhigh"],
        "default_effort": "high",
        "recommended_for": ["hole_hunt", "critique", "code_review"],
    },
    {
        "id": "gemini-4-carbon",
        "label": "Gemini 4 Carbon",
        "efforts": ["low", "medium", "high"],
        "default_effort": "medium",
        "recommended_for": ["implement"],
    },
    {
        "id": "gemini-4-hydrogen",
        "label": "Gemini 4 Hydrogen (Fast)",
        "efforts": ["low", "medium", "high", "xhigh"],
        "default_effort": "high",
        "recommended_for": ["research", "ideate"],
    },
    {
        "id": "gemini-pro-orchestrator-neon",
        "label": "Orchestrator (Neon)",
        "efforts": [""],
        "default_effort": "",
        "recommended_for": [],
    },
    {
        "id": "gemini-pro-orchestrator",
        "label": "Orchestrator (Carbon)",
        "efforts": [""],
        "default_effort": "",
        "recommended_for": [],
    },
    {
        "id": "claude-opus-5-5",
        "label": "Claude Opus 5.5 (via AGY)",
        "efforts": ["low", "medium", "high"],
        "default_effort": "high",
        "recommended_for": [],
    },
    {
        "id": "claude-sonnet-5-5",
        "label": "Claude Sonnet 5.5 (via AGY)",
        "efforts": ["low", "medium", "high"],
        "default_effort": "high",
        "recommended_for": [],
    },
]


def _discover_agy_families(cache_file: Path) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Return (grouped_families, raw_slugs) for `agy`, cached for 6h with 2s timeout fallback."""
    now = time.time()
    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if (now - float(cached.get("ts") or 0)) < 21600 and cached.get("families"):
                return cached["families"], cached.get("slugs") or []
        except Exception:
            pass

    slugs: List[str] = []
    labels: Dict[str, str] = {}
    try:
        agy_bin = find_vendor_cli("agy") or "agy"
        res = subprocess.run(
            [agy_bin, "models"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.2,
            **_no_window_kw(),
        )
        if res.returncode == 0:
            for ln in res.stdout.splitlines():
                parts = ln.strip().split()
                if not parts:
                    continue
                slug = parts[0].strip()
                lbl = ln.strip()[len(slug) :].strip() or slug
                slugs.append(slug)
                labels[slug] = lbl
    except Exception:
        pass

    if not slugs:
        return _BUILTIN_AGY_FAMILIES, []

    eff_set = ("low", "medium", "high", "xhigh", "max")
    fam_map: Dict[str, Dict[str, Any]] = {}
    for slug in slugs:
        segs = slug.rsplit("-", 1)
        if len(segs) == 2 and segs[1] in eff_set:
            base, eff = segs[0], segs[1]
            base_lbl = labels.get(slug, slug).rsplit("(", 1)[0].strip()
            if base not in fam_map:
                fam_map[base] = {
                    "id": base,
                    "label": base_lbl,
                    "efforts": [],
                    "default_effort": eff,
                }
            if eff not in fam_map[base]["efforts"]:
                fam_map[base]["efforts"].append(eff)
        else:
            fam_map[slug] = {
                "id": slug,
                "label": labels.get(slug, slug),
                "efforts": [""],
                "default_effort": "",
            }

    order = {"low": 0, "medium": 1, "high": 2, "xhigh": 3, "max": 4, "": 0}
    families = list(fam_map.values())
    for f in families:
        f["efforts"].sort(key=lambda e: order.get(e, 9))
        if "high" in f["efforts"] and "neon" in f["id"]:
            f["default_effort"] = "high"
        elif "medium" in f["efforts"] and "carbon" in f["id"]:
            f["default_effort"] = "medium"

    try:
        cache_file.write_text(
            json.dumps({"ts": now, "families": families, "slugs": slugs}, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass
    return families, slugs


def _discover_claude_models() -> List[Dict[str, Any]]:
    efforts = ["low", "medium", "high", "xhigh", "max"]
    models: List[Dict[str, Any]] = []
    seen = set()
    cfg_default = "opus"
    cfg_efforts: Dict[str, str] = {}
    try:
        sp = Path(os.path.expanduser("~/.claude/settings.json"))
        if sp.exists():
            d = json.loads(sp.read_text(encoding="utf-8"))
            if d.get("model"):
                cfg_default = str(d["model"])
            ms = d.get("modelSettings") if isinstance(d.get("modelSettings"), dict) else {}
            for mk, mv in ms.items():
                if isinstance(mv, dict) and mv.get("effortLevel"):
                    cfg_efforts[mk] = str(mv["effortLevel"])
    except Exception:
        pass

    # Put user's configured default & explicit modelSettings models first
    seed = [
        (cfg_default, f"{cfg_default} (Claude CLI default)", cfg_efforts.get(cfg_default, "high")),
        ("claude-opus-5-5", "Claude Opus 5.5", cfg_efforts.get("claude-opus-5-5", "high")),
        ("claude-fable-5-2", "Claude Fable 5.2", cfg_efforts.get("claude-fable-5-2", "high")),
        ("claude-fable-5-1", "Claude Fable 5.1", cfg_efforts.get("claude-fable-5-1", "high")),
        ("opus", "Opus (latest alias)", "high"),
        ("sonnet", "Sonnet (fast balanced alias)", "high"),
        ("haiku", "Haiku (lightweight alias)", "medium"),
    ]
    for mk, e in cfg_efforts.items():
        seed.append((mk, mk, e))

    for mid, lbl, deff in seed:
        if not mid or mid in seen:
            continue
        seen.add(mid)
        models.append(
            {
                "id": mid,
                "label": lbl,
                "efforts": efforts,
                "default_effort": deff if deff in efforts else "high",
            }
        )
    return models


def get_spawn_defaults(home_dir: Path) -> Dict[str, Any]:
    df = home_dir / "spawn_defaults.json"
    base = {
        "agy": {"model": "gemini-4-neon", "effort": "high", "perm_mode": "readonly", "allow_cmds": ""},
        "claude": {"model": _default_claude_model() or "opus", "effort": "high", "perm_mode": "readonly", "allow_cmds": ""},
        "codex": {"model": "", "effort": "high", "perm_mode": "readonly", "allow_cmds": ""},
        "ask_before_spawn": True,
    }
    if df.exists():
        try:
            saved = json.loads(df.read_text(encoding="utf-8"))
            for k in ("agy", "claude", "codex"):
                if isinstance(saved.get(k), dict):
                    base[k].update(saved[k])
            if "ask_before_spawn" in saved:
                base["ask_before_spawn"] = bool(saved["ask_before_spawn"])
        except Exception:
            pass
    return base


def save_spawn_defaults(home_dir: Path, updates: Dict[str, Any]) -> Dict[str, Any]:
    cur = get_spawn_defaults(home_dir)
    for k in ("agy", "claude", "codex"):
        if isinstance(updates.get(k), dict):
            cur[k].update(updates[k])
    if "ask_before_spawn" in updates:
        cur["ask_before_spawn"] = bool(updates["ask_before_spawn"])
    (home_dir / "spawn_defaults.json").write_text(
        json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return cur


def get_model_catalog(home_dir: Path) -> Dict[str, Any]:
    agy_families, agy_slugs = _discover_agy_families(home_dir / "models_cache.json")
    claude_models = _discover_claude_models()
    defaults = get_spawn_defaults(home_dir)
    return {
        "defaults": defaults,
        "vendors": {
            "agy": {
                "models": agy_families,
                "raw_slugs": agy_slugs,
                "proposed_by_kind": {
                    "hole_hunt": defaults["agy"],
                    "critique": defaults["agy"],
                    "code_review": defaults["agy"],
                    "research": {"model": "gemini-4-hydrogen", "effort": "high"},
                    "ideate": {"model": "gemini-4-neon", "effort": "high"},
                    "implement": {"model": "gemini-4-carbon", "effort": "high"},
                },
            },
            "claude": {
                "models": claude_models,
                "proposed_by_kind": {
                    "hole_hunt": defaults["claude"],
                    "critique": defaults["claude"],
                    "code_review": defaults["claude"],
                    "research": {"model": "sonnet", "effort": "high"},
                    "ideate": defaults["claude"],
                    "implement": defaults["claude"],
                },
            },
            "codex": {
                "models": [
                    {"id": "", "label": "Codex CLI Default", "efforts": ["low", "medium", "high"], "default_effort": "high"}
                ],
                "proposed_by_kind": {},
            },
        },
    }


def extract_artifact_section(ptr: str, section_heading: str = "", workspace: str = "") -> str:
    """Extract clean text body from an auto-spilled message or prompt/response artifact pointer."""
    if not ptr or ptr == "-":
        return ""
    for part in str(ptr).split(","):
        raw_path, _, _ = parse_pointer(part.strip())
        if not raw_path or raw_path == "-":
            continue
        cand = Path(raw_path).expanduser()
        if not cand.is_absolute() and workspace:
            cand = Path(workspace) / cand
        try:
            cand = cand.resolve()
        except Exception:
            continue
        if not cand.is_file() or cand.suffix.lower() != ".md":
            continue
        try:
            txt = cand.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if section_heading and f"## {section_heading}" in txt:
            chunk = txt.split(f"## {section_heading}", 1)[1]
            if "\n## " in chunk:
                chunk = chunk.split("\n## ", 1)[0]
            return chunk.strip()
        if "## Full Payload" in txt:
            return txt.split("## Full Payload", 1)[1].strip()
        if "## Agent Response" in txt and section_heading != "User Prompt":
            return txt.split("## Agent Response", 1)[1].strip()
    return ""


def read_pointer_preview(ptr: str, workspace: str = "") -> Dict[str, Any]:
    """Read exact line slice from `path#L10-40` or artifact markdown for instant UI preview."""
    raw_path, start, end = parse_pointer(ptr)
    if not raw_path or raw_path == "-":
        return {"ok": False, "error": "Empty pointer"}
    cand = Path(raw_path).expanduser()
    if not cand.is_absolute() and workspace:
        cand = Path(workspace) / cand
    cand = cand.resolve()
    if not cand.exists() or not cand.is_file():
        return {"ok": False, "path": str(cand), "error": "File not found"}
    try:
        all_lines = cand.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, start or 1)
        e = min(len(all_lines), end or min(len(all_lines), s + 120))
        numbered = [f"{ln_no:4d} | {all_lines[ln_no - 1]}" for ln_no in range(s, e + 1)]
        return {
            "ok": True,
            "path": str(cand),
            "start_line": s,
            "end_line": e,
            "total_lines": len(all_lines),
            "content": "\n".join(numbered),
        }
    except Exception as exc:
        return {"ok": False, "path": str(cand), "error": str(exc)}


def sanitize_peer_handle(raw: str, max_len: int = 0) -> str:
    import re as _re
    cleaned = _re.sub(r"[^a-zA-Z0-9_.-]+", "-", str(raw or "").lstrip("@")).strip("-")
    if max_len > 0:
        cleaned = cleaned[:max_len].strip("-")
    return cleaned


def detect_connecting_session(
    explicit_peer: str = "",
    explicit_vendor: str = "",
    explicit_cwd: str = "",
    store: Any = None,
) -> Dict[str, Any]:
    """Detect caller's live Claude Code or Antigravity session for automatic adoption on first contact."""
    import re as _re

    agy_cid = (os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or "").strip()
    if not agy_cid:
        raw_meta = os.environ.get("ANTIGRAVITY_SOURCE_METADATA") or ""
        if raw_meta:
            try:
                md = json.loads(raw_meta)
                agy_cid = str(md.get("rootConversationId") or md.get("conversationId") or "").strip()
            except Exception:
                pass

    cl_sock = os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET") or ""
    env_peer = (os.environ.get("AGENT_DESK_PEER") or "").strip()

    cl_sid = ""
    cl_name = ""
    cl_cwd = ""
    cl_pid = 0
    agy_pid = 0
    is_headless_proc = False

    cur = os.getpid()
    win_pmap = _get_parent_pid_map_win32() if os.name == "nt" else {}
    for _ in range(12):
        if cur <= 1:
            break
        sf = Path(os.path.expanduser(f"~/.claude/sessions/{cur}.json"))
        if not cl_sid and sf.exists():
            try:
                d = json.loads(sf.read_text(encoding="utf-8"))
                cl_sid = str(d.get("sessionId") or "")
                cl_name = str(d.get("name") or "")
                cl_cwd = str(d.get("cwd") or "")
                cl_pid = cur
            except Exception:
                pass
        if os.name == "nt":
            ppid, exe_name = win_pmap.get(cur, (0, ""))
            exe_low = exe_name.lower()
            if not agy_pid and ("antigravity" in exe_low or "language_server" in exe_low):
                agy_pid = cur
            if not cl_pid and ("claude" in exe_low):
                cl_pid = cur
            if ppid <= 0 or ppid == cur:
                break
            cur = ppid
            continue
        try:
            cmdline = (
                Path(f"/proc/{cur}/cmdline")
                .read_bytes()
                .replace(b"\x00", b" ")
                .decode("utf-8", errors="replace")
            )
            if "agent_desk.runner" in cmdline:
                is_headless_proc = True
            if not cl_sid and "claude" in cmdline and "--session-id" in cmdline:
                m = _re.search(r"--session-id\s+([0-9a-fA-F-]{8,})", cmdline)
                if m:
                    cl_sid = m.group(1)
                    cl_pid = cur
            if not agy_pid and ("antigravity" in cmdline.lower() or "language_server" in cmdline):
                agy_pid = cur
        except Exception:
            pass
        try:
            stat_txt = Path(f"/proc/{cur}/stat").read_text(encoding="utf-8")
            cur = int(stat_txt[stat_txt.rfind(")") + 2 :].split()[1])
        except Exception:
            break

    vendor = explicit_vendor.strip()
    if not vendor:
        if agy_cid or agy_pid or os.environ.get("ANTIGRAVITY_LS_ADDRESS") or os.environ.get("ANTIGRAVITY_AGENT"):
            vendor = "antigravity"
        elif cl_sid or cl_pid or cl_sock or os.environ.get("CLAUDECODE"):
            vendor = "claude"
        else:
            vendor = "cli"

    session_id = agy_cid or cl_sid
    peer = sanitize_peer_handle(explicit_peer or env_peer)
    existing_peer_row: Optional[Dict[str, Any]] = None
    probe_cwd = str(explicit_cwd or cl_cwd or os.getcwd())
    try:
        norm_probe_cwd = str(Path(probe_cwd).resolve()).lower()
    except Exception:
        norm_probe_cwd = probe_cwd.lower()

    try:
        if store is not None and store.db_path.exists():
            peers = store.list_peers()
            if session_id:
                for p in peers:
                    if p.get("session_id") == session_id:
                        existing_peer_row = p
                        if not peer:
                            peer = p["peer_id"]
                        break
            elif not peer and vendor in ("antigravity", "agy", "claude"):
                # Match live hook-registered window in the same workspace so child shells don't mint phantom <vendor>-<pid> peers
                now_ts = time.time()
                want_v = "claude" if vendor == "claude" else "agy"
                best_live: Optional[Dict[str, Any]] = None
                for p in peers:
                    if p.get("transport") == "headless" or not p.get("session_id"):
                        continue
                    pv = str(p.get("vendor") or "").lower()
                    if want_v == "claude" and "claude" not in pv:
                        continue
                    if want_v == "agy" and ("agy" not in pv and "antigravity" not in pv):
                        continue
                    p_cwd = str(p.get("cwd") or "")
                    try:
                        norm_p_cwd = str(Path(p_cwd).resolve()).lower() if p_cwd else ""
                    except Exception:
                        norm_p_cwd = p_cwd.lower()
                    cwd_match = bool(norm_p_cwd and (norm_p_cwd == norm_probe_cwd or norm_probe_cwd.startswith(norm_p_cwd)))
                    is_fresh_running = p.get("status") == "running" and (now_ts - float(p.get("last_seen_at") or 0)) < 120
                    if cwd_match and (p.get("transport") == "live-hook" or is_fresh_running or best_live is None):
                        best_live = p
                        if is_fresh_running:
                            break
                if best_live is not None:
                    existing_peer_row = best_live
                    peer = best_live["peer_id"]
                    session_id = str(best_live.get("session_id") or "")
            if peer and existing_peer_row is None:
                for p in peers:
                    if p["peer_id"] == peer:
                        existing_peer_row = p
                        if not session_id and p.get("session_id"):
                            session_id = str(p["session_id"])
                        break
    except Exception:
        pass

    if not peer:
        if agy_cid:
            peer = f"agy-{agy_cid[:8]}"
        elif cl_name:
            peer = sanitize_peer_handle(cl_name, max_len=20) or f"claude-{cl_sid[:8]}"
        elif cl_sid:
            peer = f"claude-{cl_sid[:8]}"
        else:
            peer = f"{vendor}-{cl_pid or agy_pid or os.getppid()}"

    if peer and existing_peer_row is None:
        try:
            if store is not None and store.db_path.exists():
                for p in store.list_peers():
                    if p["peer_id"] == peer:
                        existing_peer_row = p
                        break
        except Exception:
            pass

    is_headless = bool(
        is_headless_proc
        or (existing_peer_row and existing_peer_row.get("transport") == "headless")
    )

    cwd = str(explicit_cwd or cl_cwd or os.getcwd())
    model = ""
    git_branch = ""
    if session_id and not is_headless:
        try:
            if vendor == "claude":
                tp = find_claude_transcript(session_id)
                tdata = _cache_get_or_parse(tp, parse_claude_transcript) if tp else {}
                model = str(tdata.get("main_model") or tdata.get("model") or _default_claude_model() or "")
                git_branch = str(tdata.get("git_branch") or "")
                if not explicit_cwd and tdata.get("cwd"):
                    cwd = str(tdata["cwd"])
            elif vendor in ("antigravity", "agy"):
                tp = find_antigravity_transcript(session_id)
                tdata = _cache_get_or_parse(tp, parse_antigravity_transcript) if tp else {}
                model = str(tdata.get("main_model") or tdata.get("model") or "")
        except Exception:
            pass

    eff_pid = cl_pid or agy_pid or os.getppid()
    is_agent_session = bool(
        session_id
        or explicit_peer
        or env_peer
        or vendor in ("claude", "antigravity", "agy")
    )
    return {
        "peer_id": peer,
        "vendor": vendor,
        "session_id": session_id,
        "pid": eff_pid,
        "cwd": cwd,
        "git_branch": git_branch,
        "model": model,
        "existing_role": (existing_peer_row or {}).get("role") or "",
        "existing_transport": (existing_peer_row or {}).get("transport") or "",
        "existing_status": (existing_peer_row or {}).get("status") or "",
        "is_headless_worker": is_headless,
        "should_auto_adopt": bool(is_agent_session and not is_headless),
    }


def auto_adopt_connected_peers(
    store: Any,
    peers: List[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    messages: List[Dict[str, Any]],
    discovered: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Automatically adopt any discovered local session that has connected via Agent Desk
    (created tasks, sent messages, or registered without session_id).
    """
    if not discovered:
        return peers

    reserved = {"", "user", "human", "desk-ui", "system", "queue", "all", "@all", "mcp-peer"}
    peers_by_id = {p["peer_id"]: p for p in peers}
    adopted_sids = {p["session_id"] for p in peers if p.get("session_id")}

    unadopted_by_handle: Dict[str, Dict[str, Any]] = {}
    unadopted_by_sid: Dict[str, Dict[str, Any]] = {}
    for s in discovered:
        sid = str(s.get("session_id") or "")
        if not sid or sid in adopted_sids:
            continue
        unadopted_by_sid[sid] = s
        raw_name = str(s.get("name") or "")
        handles = {
            raw_name,
            sanitize_peer_handle(raw_name),
            sanitize_peer_handle(raw_name, max_len=20),
            f"claude-{sid[:8]}",
            f"agy-{sid[:8]}",
        }
        for h in handles:
            if h and h not in reserved and h not in unadopted_by_handle:
                unadopted_by_handle[h] = s

    if not unadopted_by_sid:
        return peers

    connected_handles: List[str] = []
    for p in peers:
        pid = str(p.get("peer_id") or "")
        if pid not in reserved and p.get("transport") != "headless" and not p.get("session_id"):
            connected_handles.append(pid)
    for t in tasks:
        cp = str(t.get("creator_peer") or "").lstrip("@")
        if cp not in reserved and cp not in connected_handles:
            if cp not in peers_by_id or not peers_by_id[cp].get("session_id"):
                connected_handles.append(cp)
    for m in messages:
        fp = str(m.get("from_peer") or "").lstrip("@")
        if fp not in reserved and fp not in connected_handles:
            if fp not in peers_by_id or not peers_by_id[fp].get("session_id"):
                connected_handles.append(fp)

    if not connected_handles:
        return peers

    aliases = resolve_initiator_aliases(peers, tasks, discovered)
    changed = False
    for handle in connected_handles:
        cand = unadopted_by_handle.get(handle)
        if cand is None and handle in aliases:
            cand = unadopted_by_handle.get(aliases[handle])
        if cand is None:
            continue
        sid = str(cand.get("session_id") or "")
        if not sid or sid in adopted_sids:
            continue
        existing = peers_by_id.get(handle)
        if existing and existing.get("transport") == "headless":
            continue
        target_peer_id = handle
        store.upsert_peer(
            peer_id=target_peer_id,
            vendor=str(cand.get("vendor") or (existing or {}).get("vendor") or "claude"),
            role=str((existing or {}).get("role") or "lead"),
            transport=str((existing or {}).get("transport") or "cli"),
            session_id=sid,
            pid=int(cand.get("pid") or (existing or {}).get("pid") or 0),
            cwd=str(cand.get("cwd") or (existing or {}).get("cwd") or ""),
            git_branch=str(cand.get("git_branch") or (existing or {}).get("git_branch") or ""),
            model=str(cand.get("main_model") or cand.get("model") or (existing or {}).get("model") or ""),
            status="active" if cand.get("alive") else "idle",
        )
        adopted_sids.add(sid)
        changed = True

    return store.list_peers() if changed else peers


def build_initiator_groups(
    peers: List[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    messages: List[Dict[str, Any]],
    activities: Optional[Dict[str, Any]] = None,
    aliases: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Build strict 1-initiator-per-group hierarchies without Union-Find merging.

    - Each initiator owns its own group (never merged with another initiator).
    - Delegated headless workers belong deterministically to the creator of their earliest task (`min created_at`).
    - Cross-group delegations/messages (including initiator->other-initiator or reusing another group's worker)
      are recorded as lightweight `cross_refs` on both groups instead of joining groups.
    """
    act_map = activities or {}
    alias_map = aliases or {}
    reserved = {"", "user", "queue", "desk-ui", "human", "system", "all", "@all"}

    def _canon(raw: Any) -> str:
        s = str(raw or "").strip().lstrip("@")
        return alias_map.get(s, s) if s else ""

    peers_map: Dict[str, Dict[str, Any]] = {}
    for p in peers or []:
        pid = str(p.get("peer_id") or "").strip()
        if not pid or pid in reserved:
            continue
        subs = list((act_map.get(pid) or {}).get("subagents") or [])
        peers_map[pid] = {
            **p,
            "is_initiator": False,
            "is_delegated_worker": p.get("transport") == "headless",
            "parent_peer": "",
            "parent_rel": "",
            "owned_tasks": [],
            "children": [],
            "subagents": subs,
        }

    tasks_asc = sorted(
        list(tasks or []),
        key=lambda t: (float(t.get("created_at") or 0.0), str(t.get("task_id") or "")),
    )

    created_any: set[str] = set()
    participated_any: set[str] = set()
    for t in tasks_asc:
        c = _canon(t.get("creator_peer"))
        a = _canon(t.get("assignee_peer"))
        if c and c not in reserved:
            created_any.add(c)
            participated_any.add(c)
        if a and a not in reserved:
            participated_any.add(a)
        for pid in (c, a):
            if pid and pid not in reserved and pid not in peers_map:
                v_guess = "claude" if "claude" in pid else ("agy" if "agy" in pid else "cli")
                peers_map[pid] = {
                    "peer_id": pid,
                    "vendor": v_guess,
                    "role": "lead" if pid == c else "worker",
                    "transport": "cli" if pid == c else "headless",
                    "session_id": "",
                    "pid": 0,
                    "cwd": str(t.get("workspace") or ""),
                    "model": "",
                    "status": "idle",
                    "last_seen_at": float(t.get("updated_at") or t.get("created_at") or 0.0),
                    "unread_count": 0,
                    "is_initiator": False,
                    "is_delegated_worker": pid != c,
                    "parent_peer": "",
                    "parent_rel": "",
                    "owned_tasks": [],
                    "children": [],
                    "subagents": [],
                }

    for m in messages or []:
        f = _canon(m.get("from_peer"))
        to = _canon(m.get("to_peer"))
        if f and f not in reserved:
            participated_any.add(f)
        if to and to not in reserved:
            participated_any.add(to)

    # 1. Identify Initiators first so an Initiator can NEVER become a child of another Initiator
    for pid, p in peers_map.items():
        if not p["is_delegated_worker"] and (
            pid in created_any
            or p.get("role") == "lead"
            or bool(p.get("subagents"))
            or pid in participated_any
        ):
            p["is_initiator"] = True

    # 2. Assign deterministic parent_peer for non-initiator workers using EARLIEST task (min created_at)
    for t in tasks_asc:
        c = _canon(t.get("creator_peer"))
        a = _canon(t.get("assignee_peer"))
        if not a or a in reserved or a not in peers_map:
            continue
        child = peers_map[a]
        if child["is_initiator"]:
            continue
        if c and c not in reserved and c != a and c in peers_map:
            if not child["parent_peer"]:
                child["parent_peer"] = c
                child["parent_rel"] = f"{t.get('task_id')} · {t.get('kind')}"
            if child["parent_peer"] == c:
                tid = str(t.get("task_id") or "")
                if tid and tid not in child["owned_tasks"]:
                    child["owned_tasks"].append(tid)
                child["parent_rel"] = f"{tid} · {t.get('kind')}"

    # 3. Resolve transitive owner_group for every peer
    owner_group: Dict[str, str] = {}
    for pid, p in peers_map.items():
        if p["is_initiator"]:
            owner_group[pid] = pid
            continue
        cur = pid
        seen_chain: set[str] = {pid}
        root_cand = ""
        for _ in range(10):
            par = peers_map[cur]["parent_peer"] if cur in peers_map else ""
            if not par or par in seen_chain or par not in peers_map:
                break
            seen_chain.add(par)
            cur = par
            if peers_map[cur]["is_initiator"]:
                root_cand = cur
                break
        if root_cand:
            owner_group[pid] = root_cand
        elif cur != pid and cur in peers_map:
            owner_group[pid] = cur
        elif pid in participated_any:
            # Orphan worker (e.g. spawned directly by UI/user with no initiator session)
            owner_group[pid] = pid

    # 4. Group members by owner_group (strictly 1 group per root; zero Union-Find merging)
    members_by_group: Dict[str, List[Dict[str, Any]]] = {}
    for pid, g_id in owner_group.items():
        members_by_group.setdefault(g_id, []).append(peers_map[pid])

    # 5. Collect cross-group references (tasks & messages crossing group boundaries)
    refs_by_group: Dict[str, Dict[str, Dict[str, Any]]] = {g: {} for g in members_by_group}

    def _record_ref(src_group: str, target_peer: str, target_group: str, direction: str, task_id: str, ts: float) -> None:
        if src_group not in refs_by_group or target_peer not in peers_map:
            return
        g_refs = refs_by_group[src_group]
        tp = peers_map[target_peer]
        rec = g_refs.get(target_peer)
        if rec is None:
            rec = {
                "peer_id": target_peer,
                "target_group": target_group,
                "is_initiator": bool(tp.get("is_initiator")),
                "vendor": str(tp.get("vendor") or ""),
                "dir": direction,
                "task_ids": [],
                "msg_count": 0,
                "last_ts": ts,
            }
            g_refs[target_peer] = rec
        else:
            if rec["dir"] != direction:
                rec["dir"] = "both"
            if ts > rec["last_ts"]:
                rec["last_ts"] = ts
        if task_id and task_id != "-" and task_id not in rec["task_ids"]:
            rec["task_ids"].append(task_id)
        else:
            rec["msg_count"] += 1

    for t in tasks_asc:
        c = _canon(t.get("creator_peer"))
        a = _canon(t.get("assignee_peer"))
        gc = owner_group.get(c, "")
        ga = owner_group.get(a, "")
        if gc and ga and gc != ga:
            ts = float(t.get("updated_at") or t.get("created_at") or 0.0)
            tid = str(t.get("task_id") or "")
            _record_ref(gc, a, ga, "out", tid, ts)
            _record_ref(ga, c, gc, "in", tid, ts)

    for m in messages or []:
        f = _canon(m.get("from_peer"))
        to = _canon(m.get("to_peer"))
        if not f or not to or to in reserved:
            continue
        gf = owner_group.get(f, "")
        gt = owner_group.get(to, "")
        if gf and gt and gf != gt:
            ts = float(m.get("created_at") or 0.0)
            tid = str(m.get("task_id") or "")
            _record_ref(gf, to, gt, "out", tid if tid != "-" else "", ts)
            _record_ref(gt, f, gf, "in", tid if tid != "-" else "", ts)

    # 6. Assemble recursive trees for each group
    groups: List[Dict[str, Any]] = []
    for idx, (g_id, raw_members) in enumerate(members_by_group.items()):
        by_id: Dict[str, Dict[str, Any]] = {
            m["peer_id"]: {**m, "owner_group": g_id, "children": []} for m in raw_members
        }
        roots: List[Dict[str, Any]] = []
        for m in by_id.values():
            par = m.get("parent_peer") or ""
            if par and par != m["peer_id"] and par in by_id:
                by_id[par]["children"].append(m)
            else:
                roots.append(m)

        roots.sort(
            key=lambda r: (
                1 if r["peer_id"] == g_id else 0,
                1 if r.get("is_initiator") else 0,
                len(r.get("children") or []),
            ),
            reverse=True,
        )
        lead_root = roots[0] if roots else None
        ws = (lead_root or {}).get("cwd") or next((m.get("cwd") for m in raw_members if m.get("cwd")), "") or ""
        ws_short = Path(ws.rstrip("/")).name if ws else "global"
        member_set = set(by_id.keys())
        rel_tasks = [
            t for t in (tasks or [])
            if _canon(t.get("creator_peer")) in member_set or _canon(t.get("assignee_peer")) in member_set
        ]
        total_subs = sum(len(m.get("subagents") or []) for m in raw_members)
        cross_refs = sorted(
            refs_by_group.get(g_id, {}).values(),
            key=lambda r: (1 if r["is_initiator"] else 0, r["last_ts"]),
            reverse=True,
        )
        groups.append(
            {
                "id": f"tree-{idx}",
                "initiator": lead_root["peer_id"] if lead_root else g_id,
                "isInitiatorTree": bool(lead_root and lead_root.get("is_initiator")),
                "workspace": ws,
                "wsShort": ws_short,
                "members": list(by_id.values()),
                "roots": roots,
                "tasks": rel_tasks,
                "totalSubagents": total_subs,
                "crossRefs": cross_refs,
            }
        )

    groups.sort(
        key=lambda g: (
            len(g["tasks"]),
            1 if g["isInitiatorTree"] else 0,
            g["totalSubagents"],
        ),
        reverse=True,
    )
    return groups


_SUBAGENT_HEX_RE = re.compile(r"^a?[0-9a-f]{12,}$", re.IGNORECASE)
_UDS_PID_RE = re.compile(r"/(\d+)$")


def _parse_iso_ts(val: Any) -> float:
    if isinstance(val, (int, float)):
        v = float(val)
        return v / 1000.0 if v > 1e12 else v
    s = str(val or "").strip()
    if not s:
        return 0.0
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _sanitize_handle(raw: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_.-]+", "-", (raw or "").strip().lstrip("@")).strip("-")
    return clean[:48]


def _parse_claude_ipc_file(path: str) -> Dict[str, Any]:
    """Extract native Claude Code cross-session IPC events (outbound SendMessage + inbound peer queued_command)."""
    events: List[Dict[str, Any]] = []
    session_id = ""
    cwd = ""
    try:
        p = Path(path)
        size = p.stat().st_size
        max_bytes = 1048576
        with p.open("rb") as f:
            if size <= max_bytes:
                raw_lines = f.read().decode("utf-8", errors="replace").splitlines()
                start_line = 1
            else:
                head_chunk = f.read(8192).decode("utf-8", errors="replace")
                for hln in head_chunk.splitlines()[:10]:
                    try:
                        hd = json.loads(hln)
                        if not session_id and hd.get("sessionId"):
                            session_id = str(hd["sessionId"])
                        if not cwd and hd.get("cwd"):
                            cwd = str(hd["cwd"])
                    except Exception:
                        pass
                f.seek(max(0, size - max_bytes))
                tail_bytes = f.read()
                # Approximate line number offset for pointer previews
                raw_lines = tail_bytes.decode("utf-8", errors="replace").splitlines()[1:]
                start_line = 1

        for idx, ln in enumerate(raw_lines, start=start_line):
            if not ln.strip():
                continue
            if '"SendMessage"' not in ln and '"queued_command"' not in ln:
                if not session_id and '"sessionId"' in ln:
                    try:
                        d0 = json.loads(ln)
                        if d0.get("sessionId"):
                            session_id = str(d0["sessionId"])
                        if not cwd and d0.get("cwd"):
                            cwd = str(d0["cwd"])
                    except Exception:
                        pass
                continue
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            if d.get("sessionId"):
                session_id = str(d["sessionId"])
            if d.get("cwd"):
                cwd = str(d["cwd"])
            ts = _parse_iso_ts(d.get("timestamp"))
            etype = d.get("type")

            # 1. Outbound Claude SendMessage (session / name cross-session IPC)
            if etype == "assistant":
                msg = d.get("message") if isinstance(d.get("message"), dict) else {}
                for blk in (msg.get("content") or []):
                    if not isinstance(blk, dict) or blk.get("type") != "tool_use" or blk.get("name") != "SendMessage":
                        continue
                    inp = blk.get("input") if isinstance(blk.get("input"), dict) else {}
                    rk = str(inp.get("recipient_kind") or "").strip().lower()
                    to_raw = str(inp.get("to") or inp.get("recipient") or "").strip()
                    if not to_raw:
                        continue
                    # Skip internal subagent messages (already visualized in subagent tree)
                    if rk == "agent" or (not rk and _SUBAGENT_HEX_RE.match(to_raw)):
                        continue
                    summary = str(inp.get("summary") or "").strip()
                    body = str(inp.get("message") or inp.get("content") or summary).strip()
                    if not summary and body:
                        summary = " ".join(body.splitlines()[0].split())[:140]
                    events.append(
                        {
                            "direction": "out",
                            "session_id": session_id,
                            "cwd": cwd,
                            "to_raw": to_raw,
                            "recipient_kind": rk or ("session" if to_raw.startswith("uds:") else "name"),
                            "summary": summary[:160],
                            "body": body[:1600],
                            "ts": ts,
                            "line_no": idx,
                            "transcript_path": path,
                        }
                    )

            # 2. Inbound Claude cross-session peer message (`queued_command` with `origin.kind == "peer"`)
            elif etype == "attachment":
                att = d.get("attachment") if isinstance(d.get("attachment"), dict) else {}
                if att.get("type") != "queued_command":
                    continue
                orig = att.get("origin") if isinstance(att.get("origin"), dict) else {}
                if orig.get("kind") != "peer":
                    continue
                body = str(orig.get("body") or att.get("prompt") or "").strip()
                first_line = " ".join(body.splitlines()[0].split()) if body else "peer message"
                events.append(
                    {
                        "direction": "in",
                        "session_id": session_id,
                        "cwd": cwd,
                        "from_raw": str(orig.get("from") or "").strip(),
                        "from_name": str(orig.get("name") or "").strip(),
                        "from_pid": int(orig.get("verifiedPeerPid") or 0),
                        "ipc_msg_id": str(orig.get("msg_id") or "").strip(),
                        "summary": first_line[:160],
                        "body": body[:1600],
                        "ts": _parse_iso_ts(att.get("timestamp")) or ts,
                        "line_no": idx,
                        "transcript_path": path,
                    }
                )
    except Exception:
        pass
    return {"session_id": session_id, "cwd": cwd, "events": events}


def discover_claude_ipc_messages(
    peers: List[Dict[str, Any]],
    discovered: List[Dict[str, Any]],
    *,
    sessions_dir: Optional[Path] = None,
    projects_dir: Optional[Path] = None,
    max_sessions: int = 24,
    max_messages: int = 80,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Passively discover native Claude-to-Claude cross-session IPC messages & virtual peers (read-only, 0 tokens)."""
    sess_root = sessions_dir if sessions_dir is not None else Path(os.path.expanduser("~/.claude/sessions"))
    proj_root = projects_dir if projects_dir is not None else Path(os.path.expanduser("~/.claude/projects"))

    sid_to_handle: Dict[str, str] = {}
    pid_to_handle: Dict[int, str] = {}
    sock_to_handle: Dict[str, str] = {}
    name_to_handle: Dict[str, str] = {}
    handle_meta: Dict[str, Dict[str, Any]] = {}

    # 1. Seed from adopted Agent Desk peers (highest priority for canonical names)
    for p in peers or []:
        pid_h = str(p.get("peer_id") or "").strip()
        if not pid_h:
            continue
        if p.get("session_id"):
            sid_to_handle[str(p["session_id"])] = pid_h
        if p.get("pid"):
            pid_to_handle[int(p["pid"])] = pid_h
        name_to_handle[pid_h] = pid_h
        handle_meta[pid_h] = {
            "session_id": str(p.get("session_id") or ""),
            "pid": int(p.get("pid") or 0),
            "cwd": str(p.get("cwd") or ""),
            "model": str(p.get("model") or ""),
            "status": str(p.get("status") or "idle"),
            "updated_at": float(p.get("last_seen_at") or 0.0),
        }

    # 2. Enrich from ~/.claude/sessions/*.json (maps PID, messagingSocketPath, name, formerNames -> sessionId)
    sess_files: List[str] = []
    if sess_root.exists():
        sess_files = sorted(
            glob.glob(str(sess_root / "*.json")),
            key=lambda p: os.path.getmtime(p),
            reverse=True,
        )[: max_sessions * 3]
    for sf in sess_files:
        try:
            meta = json.loads(Path(sf).read_text(encoding="utf-8"))
        except Exception:
            continue
        sid = str(meta.get("sessionId") or "").strip()
        spid = int(meta.get("pid") or 0)
        raw_name = str(meta.get("name") or "").strip()
        handle = (
            sid_to_handle.get(sid)
            or pid_to_handle.get(spid)
            or _sanitize_handle(raw_name)
            or (f"claude-{sid[:8]}" if sid else (f"claude-pid-{spid}" if spid else ""))
        )
        if not handle:
            continue
        if sid and sid not in sid_to_handle:
            sid_to_handle[sid] = handle
        if spid and spid not in pid_to_handle:
            pid_to_handle[spid] = handle
        sock = str(meta.get("messagingSocketPath") or "").strip()
        if sock:
            sock_to_handle[sock] = handle
            sock_to_handle[f"uds:{sock}"] = handle
        if raw_name:
            name_to_handle.setdefault(raw_name, handle)
            name_to_handle.setdefault(_sanitize_handle(raw_name), handle)
        for fn in (meta.get("formerNames") or []):
            if isinstance(fn, str) and fn.strip():
                name_to_handle.setdefault(fn.strip(), handle)
                name_to_handle.setdefault(_sanitize_handle(fn), handle)
        if handle not in handle_meta:
            alive = pid_alive(spid) if spid > 0 else False
            handle_meta[handle] = {
                "session_id": sid,
                "pid": spid,
                "cwd": str(meta.get("cwd") or ""),
                "model": "",
                "status": str(meta.get("status") or ("active" if alive else "idle")),
                "updated_at": _parse_iso_ts(meta.get("updatedAt")) or os.path.getmtime(sf),
            }

    # 3. Enrich from already-discovered sessions
    for s in discovered or []:
        if (s.get("vendor") or "").lower() != "claude":
            continue
        sid = str(s.get("session_id") or "").strip()
        spid = int(s.get("pid") or 0)
        raw_name = str(s.get("name") or "").strip()
        handle = sid_to_handle.get(sid) or pid_to_handle.get(spid) or _sanitize_handle(raw_name) or (f"claude-{sid[:8]}" if sid else "")
        if not handle:
            continue
        if sid and sid not in sid_to_handle:
            sid_to_handle[sid] = handle
        if spid and spid not in pid_to_handle:
            pid_to_handle[spid] = handle
        if raw_name:
            name_to_handle.setdefault(raw_name, handle)
        hm = handle_meta.setdefault(
            handle,
            {"session_id": sid, "pid": spid, "cwd": "", "model": "", "status": "idle", "updated_at": 0.0},
        )
        if not hm["cwd"] and s.get("cwd"):
            hm["cwd"] = str(s["cwd"])
        if not hm["model"] and (s.get("main_model") or s.get("model")):
            hm["model"] = str(s.get("main_model") or s.get("model"))
        hm["updated_at"] = max(float(hm["updated_at"]), float(s.get("updated_at") or 0.0))

    def _resolve_target(raw_ref: str, pid_hint: int = 0, name_hint: str = "") -> str:
        if pid_hint and pid_hint in pid_to_handle:
            return pid_to_handle[pid_hint]
        if raw_ref:
            if raw_ref in sock_to_handle:
                return sock_to_handle[raw_ref]
            stripped = raw_ref[4:] if raw_ref.startswith("uds:") else raw_ref
            if stripped in sock_to_handle:
                return sock_to_handle[stripped]
            m_pid = _UDS_PID_RE.search(stripped)
            if m_pid:
                p_num = int(m_pid.group(1))
                if p_num in pid_to_handle:
                    return pid_to_handle[p_num]
                if name_hint:
                    return name_to_handle.get(name_hint) or _sanitize_handle(name_hint) or f"claude-{p_num}"
                return f"claude-{p_num}"
            if raw_ref in name_to_handle:
                return name_to_handle[raw_ref]
            sh = _sanitize_handle(raw_ref)
            if sh in name_to_handle:
                return name_to_handle[sh]
            if sh:
                return sh
        if name_hint:
            return name_to_handle.get(name_hint) or _sanitize_handle(name_hint)
        return f"claude-{pid_hint}" if pid_hint else ""

    # 4. Collect candidate Claude transcripts (recent project transcripts + known session transcripts)
    candidate_paths: List[str] = []
    seen_paths: set[str] = set()
    if proj_root.exists():
        for tp in sorted(
            glob.glob(str(proj_root / "*" / "*.jsonl")),
            key=lambda p: os.path.getmtime(p),
            reverse=True,
        )[:max_sessions]:
            if tp not in seen_paths:
                seen_paths.add(tp)
                candidate_paths.append(tp)

    raw_records: List[Dict[str, Any]] = []
    for tp in candidate_paths:
        cache_key = f"ipc::{tp}"
        try:
            st = os.stat(tp)
        except OSError:
            continue
        cached = _TRANSCRIPT_CACHE.get(cache_key)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            parsed = cached[2]
        else:
            parsed = _parse_claude_ipc_file(tp)
            if len(_TRANSCRIPT_CACHE) > 160:
                _TRANSCRIPT_CACHE.clear()
            _TRANSCRIPT_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, parsed)

        file_sid = parsed.get("session_id") or Path(tp).stem
        file_handle = sid_to_handle.get(file_sid) or f"claude-{file_sid[:8]}"
        if file_handle not in handle_meta:
            handle_meta[file_handle] = {
                "session_id": file_sid,
                "pid": 0,
                "cwd": str(parsed.get("cwd") or ""),
                "model": "",
                "status": "idle",
                "updated_at": st.st_mtime,
            }
        for ev in parsed.get("events") or []:
            if ev["direction"] == "out":
                from_p = file_handle
                to_p = _resolve_target(ev["to_raw"])
            else:
                from_p = _resolve_target(ev.get("from_raw") or "", ev.get("from_pid") or 0, ev.get("from_name") or "")
                to_p = file_handle
            if not from_p or not to_p or from_p == to_p:
                continue
            raw_records.append(
                {
                    "direction": ev["direction"],
                    "from_peer": from_p,
                    "to_peer": to_p,
                    "summary": ev["summary"],
                    "body": ev["body"],
                    "ts": float(ev.get("ts") or st.st_mtime),
                    "ipc_msg_id": ev.get("ipc_msg_id") or "",
                    "ptr": f"{tp}#L{ev['line_no']}-{ev['line_no']}",
                }
            )

    # 5. Deduplicate outbound+inbound pairs for the same Claude IPC transfer
    raw_records.sort(key=lambda r: (r["ts"], 0 if r["direction"] == "out" else 1))
    deduped: List[Dict[str, Any]] = []
    seen_ipc_ids: set[str] = set()
    for rec in raw_records:
        imid = rec["ipc_msg_id"]
        if imid and imid in seen_ipc_ids:
            continue
        merged = False
        rec_b = " ".join((rec["body"] or rec["summary"]).split())[:64].lower()
        for prev in reversed(deduped[-20:]):
            if prev["from_peer"] != rec["from_peer"] or prev["to_peer"] != rec["to_peer"]:
                continue
            if abs(prev["ts"] - rec["ts"]) > 12.0:
                continue
            prev_b = " ".join((prev["body"] or prev["summary"]).split())[:64].lower()
            if prev["direction"] != rec["direction"] and (
                (rec_b and prev_b and (rec_b[:32] in prev_b or prev_b[:32] in rec_b))
                or abs(prev["ts"] - rec["ts"]) <= 2.5
            ):
                # Prefer outbound summary (explicit SendMessage summary), keep longest body
                if rec["direction"] == "out" and rec["summary"]:
                    prev["summary"] = rec["summary"]
                if len(rec["body"]) > len(prev["body"]):
                    prev["body"] = rec["body"]
                if imid:
                    seen_ipc_ids.add(imid)
                merged = True
                break
        if not merged:
            if imid:
                seen_ipc_ids.add(imid)
            deduped.append(rec)

    deduped.sort(key=lambda r: r["ts"], reverse=True)
    deduped = deduped[:max_messages]

    # 6. Format into Agent Desk message objects + virtual peers for unadopted Claude sessions
    existing_peer_ids = {str(p.get("peer_id") or "") for p in (peers or [])}
    ipc_messages: List[Dict[str, Any]] = []
    ipc_participants: Dict[str, float] = {}

    for rec in deduped:
        fp = rec["from_peer"]
        tp_id = rec["to_peer"]
        ts = rec["ts"]
        ipc_participants[fp] = max(ipc_participants.get(fp, 0.0), ts)
        ipc_participants[tp_id] = max(ipc_participants.get(tp_id, 0.0), ts)
        sig = f"{fp}|{tp_id}|{int(ts)}|{rec['summary'][:40]}".encode("utf-8", errors="ignore")
        neg_id = -(100000 + (int(hashlib.sha1(sig).hexdigest()[:7], 16) % 899999))
        short_ptr = Path(rec["ptr"].split("#")[0]).name + ("#" + rec["ptr"].split("#", 1)[1] if "#" in rec["ptr"] else "")
        summary_clean = " ".join((rec["summary"] or "Claude IPC message").split())[:150]
        wire = f"KIND:CLAUDE_IPC | TASK:- | PTR:{short_ptr} | CHECK:claude-ipc | MSG:{summary_clean}"
        ipc_messages.append(
            {
                "msg_id": neg_id,
                "from_peer": fp,
                "to_peer": tp_id,
                "kind": "CLAUDE_IPC",
                "task_id": "-",
                "ptr": rec["ptr"],
                "check_badge": "claude-ipc",
                "summary": summary_clean,
                "wire_text": wire,
                "full_body": rec["body"],
                "source": "claude_ipc",
                "raw_chars": len(rec["body"] or summary_clean),
                "wire_chars": len(wire),
                "est_tokens": est_tokens(rec["body"] or summary_clean),
                "saved_tokens": 0,
                "is_state_change": 1,
                "created_at": ts,
                "read_at": ts,
                "delivery_ms": 0,
            }
        )

    ipc_peers: List[Dict[str, Any]] = []
    for pid_h, last_ts in ipc_participants.items():
        if pid_h in existing_peer_ids:
            continue
        hm = handle_meta.get(pid_h) or {}
        ipc_peers.append(
            {
                "peer_id": pid_h,
                "vendor": "claude",
                "role": "lead",
                "transport": "claude_ipc",
                "session_id": hm.get("session_id") or "",
                "pid": int(hm.get("pid") or 0),
                "cwd": hm.get("cwd") or "",
                "git_branch": "",
                "model": hm.get("model") or _default_claude_model(),
                "status": hm.get("status") or "idle",
                "last_seen_at": max(float(hm.get("updated_at") or 0.0), last_ts),
                "unread_count": 0,
            }
        )

    return ipc_messages, ipc_peers

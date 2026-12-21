"""Comprehensive end-to-end test suite for Agent Desk."""

from __future__ import annotations

import concurrent.futures
import http.client
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_ROOT / "skills" / "agent-desk"
DESK_PY = SKILL_DIR / "desk.py"
if str(SKILL_DIR) not in sys.path:
    sys.path.insert(0, str(SKILL_DIR))

from agent_desk.inspector import (
    auto_adopt_connected_peers,
    build_initiator_groups,
    discover_claude_ipc_messages,
    parse_antigravity_transcript,
    read_pointer_preview,
)  # noqa: E402
from agent_desk.protocol import ProtocolError, pack_message  # noqa: E402
from agent_desk.runner import (
    _extract_verdict_and_text,
    build_worker_command,
    extract_extra_dirs,
    list_reusable_workers,
    prepare_worker_spec,
)  # noqa: E402
from agent_desk.server import ensure_service, read_service_info  # noqa: E402
from agent_desk.store import DeskStore  # noqa: E402
from agent_desk.ui_html import render_dashboard_html  # noqa: E402


class AgentDeskTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="agent_desk_test_")
        self.home = Path(self.tmp.name)
        self.env = os.environ.copy()
        self.env["AGENT_DESK_HOME"] = str(self.home)
        self.env["AGENT_DESK_PORT"] = "18840"

    def tearDown(self) -> None:
        info = read_service_info(self.home)
        if info and info.get("pid"):
            try:
                os.kill(int(info["pid"]), signal.SIGTERM)
                time.sleep(0.15)
            except OSError:
                pass
        self.tmp.cleanup()

    def test_01_compact_protocol_and_auto_spill(self) -> None:
        art_dir = self.home / "artifacts"
        # 1. Empty acks must be rejected
        with self.assertRaises(ProtocolError):
            pack_message(kind="HANDOFF", summary="Ok, thanks!", artifacts_dir=art_dir)

        # 2. Pleasantries stripped & <=40 token target met
        pm = pack_message(
            kind="VERDICT",
            task_id="T-001",
            ptr="src/lock.py#L12-44",
            check_badge="pass",
            summary="Hello @claude! Sure, I found a stale PID race when owner.json is partially written.",
            artifacts_dir=art_dir,
        )
        self.assertLessEqual(pm.wire_chars, 300)
        self.assertLessEqual(pm.tokens, 45)
        self.assertNotIn("Hello", pm.summary)
        self.assertIn("KIND:VERDICT | TASK:T-001", pm.wire_text)

        # 3. Over-budget prose/code auto-spills to artifact pointer
        huge_body = "Detailed analysis:\n```python\n" + ("x = 1\n" * 120) + "```\nEnd."
        spilled = pack_message(
            kind="VERDICT",
            task_id="T-002",
            summary=huge_body,
            artifacts_dir=art_dir,
            sender="agy-rev",
        )
        self.assertIsNotNone(spilled.spilled_path)
        self.assertTrue(Path(spilled.spilled_path).exists())
        self.assertLessEqual(spilled.wire_chars, 300)
        self.assertGreater(spilled.saved_tokens, 100)

    def test_02_write_time_lease_fencing_and_handoff(self) -> None:
        store = DeskStore(self.home)
        ws = str(REPO_ROOT)

        ok1, l1 = store.acquire_lease(
            path_pattern="src/core/*.py", workspace=ws, owner_peer="claude-a", task_id="T-010"
        )
        self.assertTrue(ok1)
        self.assertEqual(l1["fence"], 1)

        # Conflicting exclusive claim on overlapping path denied
        ok2, conflict = store.acquire_lease(
            path_pattern="src/core/engine.py", workspace=ws, owner_peer="agy-b", task_id="T-011"
        )
        self.assertFalse(ok2)
        self.assertEqual(conflict["owner_peer"], "claude-a")

        # Write-time check blocks agy-b, allows claude-a
        self.assertIsNotNone(store.check_write_conflict("src/core/engine.py", ws, "agy-b"))
        self.assertIsNone(store.check_write_conflict("src/core/engine.py", ws, "claude-a"))

        # Atomic 1-step handoff transfers lease to agy-b
        store.handoff_task(
            task_id="T-010",
            from_peer="claude-a",
            to_peer="agy-b",
            ptr="src/core/engine.py#L1-50",
            summary="Core refactored; handed over for edge-case tests",
        )
        self.assertIsNone(store.check_write_conflict("src/core/engine.py", ws, "agy-b"))
        self.assertIsNotNone(store.check_write_conflict("src/core/engine.py", ws, "claude-a"))

    def test_03_concurrent_autostart_dir_lock_and_api(self) -> None:
        # 5 concurrent callers try to auto-start the service simultaneously
        def _boot(_idx: int) -> str:
            info = ensure_service(self.home, preferred_port=18845)
            return f"{info['pid']}:{info['port']}"

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(_boot, range(5)))

        self.assertEqual(len(set(results)), 1, f"Expected single daemon instance, got {results}")
        info = read_service_info(self.home)
        self.assertIsNotNone(info)
        url = info["url"]

        # Verify dark-theme Monitor UI renders with SessionPreviewModal
        hc = http.client.HTTPConnection("127.0.0.1", int(info["port"]), timeout=3.0)
        hc.request("GET", "/")
        html = hc.getresponse().read().decode("utf-8")
        hc.close()
        self.assertIn("AGENT DESK", html)
        self.assertIn("--bg-canvas: #111214", html)
        self.assertIn("openSessionModal", html)

        # Verify Human Gate blocks agent self-approval without ui.secret
        r_gate = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "--json", "gate", "--as", "cl-1", "--question", "Drop v1 table?"],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        gid = json.loads(r_gate.stdout)["gate"]["gate_id"]

        # Attempt self-resolve without --human must fail
        bad_res = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "gate-resolve", "--id", str(gid), "--decision", "Approve"],
            capture_output=True,
            text=True,
            env=self.env,
        )
        self.assertNotEqual(bad_res.returncode, 0)
        self.assertIn("ERR_HUMAN_ONLY", bad_res.stderr)

        # Operator resolve with --human succeeds and delivers ANSWER to cl-1 inbox
        ok_res = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "gate-resolve", "--id", str(gid), "--decision", "Keep dual-write", "--human"],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertIn("GATE_RESOLVED", ok_res.stdout)

        inb = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "inbox", "--as", "cl-1"],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertIn("Keep dual-write", inb.stdout)

    def test_04_zero_token_hooks_and_pretool_guard(self) -> None:
        store = DeskStore(self.home)
        store.acquire_lease(path_pattern="locked.py", workspace=str(self.home), owner_peer="peer-alpha", task_id="T-1")

        # 1. Empty inbox hook-check emits `{}` (0 tokens) and exits 0
        empty_payload = json.dumps({"conversationId": "bbbb2222-0000", "hookEventName": "PreInvocation", "invocationNum": 0})
        hk = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=empty_payload,
            capture_output=True,
            text=True,
            env=self.env,
        )
        self.assertEqual(hk.returncode, 0)
        self.assertEqual(hk.stdout.strip(), "{}")

        # 2. Send compact message -> next hook-check injects `[AGENT-DESK INBOX ...]` once, then returns `{}` again
        store.send_message(from_peer="peer-alpha", to_peer="agy-bbbb2222", kind="VERDICT", summary="Found bug in retry loop", ptr="locked.py#L1-10")
        hk2 = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=empty_payload,
            capture_output=True,
            text=True,
            env=self.env,
        )
        self.assertEqual(hk2.returncode, 0)
        out2 = json.loads(hk2.stdout)
        self.assertIn("injectSteps", out2)
        self.assertIn("Found bug in retry loop", json.dumps(out2))

        hk3 = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=empty_payload,
            capture_output=True,
            text=True,
            env=self.env,
        )
        self.assertEqual(hk3.stdout.strip(), "{}")

        # 3. PreToolUse hook-guard denies conflicting edit_file by another peer
        guard_payload = json.dumps(
            {
                "conversationId": "bbbb2222-0000",
                "hookEventName": "PreToolUse",
                "cwd": str(self.home),
                "toolCall": {"name": "edit_file", "args": {"Path": str(self.home / "locked.py")}},
            }
        )
        gd = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-guard"],
            input=guard_payload,
            capture_output=True,
            text=True,
            env=self.env,
        )
        self.assertEqual(gd.returncode, 0)
        gd_obj = json.loads(gd.stdout)
        self.assertEqual(gd_obj["decision"], "deny")
        self.assertIn("peer-alpha", gd_obj["reason"])

    def test_05_async_custom_delegation_and_mcp_3_tools(self) -> None:
        # Delegate a fast custom mock reviewer and wait for verdict + artifact pointer
        del_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "delegate",
                "--as",
                "agy-lead",
                "--to",
                "custom",
                "--kind",
                "hole_hunt",
                "--title",
                "Audit lock timeout edge case",
                "--custom-cmd",
                "printf 'VERDICT: Missing fsync before atomic rename on crash recovery\\n- store.py:42 needs flush\\n'",
                "--wait",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertIn("Missing fsync", del_res.stdout)
        self.assertIn("PTR:", del_res.stdout)

        # Test 3-tool Stdio MCP server (tools/list has strictly 3 tools)
        mcp_reqs = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "desk_sync", "arguments": {"peer": "agy-lead"}},
                    }
                ),
            ]
        ) + "\n"
        mcp_proc = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "mcp"],
            input=mcp_reqs,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        lines = [json.loads(x) for x in mcp_proc.stdout.splitlines() if x.strip()]
        self.assertEqual(len(lines), 3)
        tools = lines[1]["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["desk_sync", "desk_task", "desk_send"])
        sync_txt = lines[2]["result"]["content"][0]["text"]
        self.assertIn("VERDICT", sync_txt)

    def test_06_pointer_preview_and_canonical_token_math(self) -> None:
        sample = self.home / "sample.py"
        sample.write_text("\n".join(f"line_{i}" for i in range(1, 30)), encoding="utf-8")
        prev = read_pointer_preview(f"{sample}#L5-8")
        self.assertTrue(prev["ok"])
        self.assertIn("   5 | line_5", prev["content"])
        self.assertNotIn("line_10", prev["content"])

        fake_tr = self.home / "transcript.jsonl"
        fake_tr.write_text(
            "\n".join(
                [
                    json.dumps({"step_index": 1, "source": "user", "content": "Review lock"}),
                    json.dumps(
                        {
                            "step_index": 2,
                            "source": "model",
                            "model": "gemini-4-pro",
                            "input_tokens": 200,
                            "cache_read_tokens": 800,
                            "output_tokens": 50,
                            "content": "VERDICT: Looks solid.",
                        }
                    ),
                ]
            ),
            encoding="utf-8",
        )
        parsed = parse_antigravity_transcript(str(fake_tr))
        self.assertEqual(parsed["canonical_input_tokens"], 1000)
        self.assertEqual(parsed["cache_hit_pct"], 80.0)
        self.assertEqual(parsed["final_response"], "VERDICT: Looks solid.")

    def test_07_agy_and_claude_argv_and_extra_dirs(self) -> None:
        ext_dir = self.home / "external_repo"
        ext_dir.mkdir(parents=True, exist_ok=True)
        ext_file = ext_dir / "code-map.md"
        ext_file.write_text("# map\n", encoding="utf-8")

        ws_dir = self.home / "main_ws"
        ws_dir.mkdir(parents=True, exist_ok=True)

        dirs = extract_extra_dirs(
            str(ws_dir),
            [f"{ext_file}#L1-20"],
            notes=f"Compare against {ext_dir}",
        )
        self.assertIn(str(ext_dir.resolve()), dirs)

        agy_cmd, v1 = build_worker_command(
            vendor="agy",
            prompt="Critique proposal",
            workspace=str(ws_dir),
            readonly=True,
            model="gemini-4-neon",
            effort="xhigh",
            extra_dirs=dirs,
        )
        self.assertEqual(v1, "agy")
        # Crucial regression guard: `-p=<prompt>` must carry the prompt directly, AFTER flags & `--settings`,
        # and `gemini-4-neon` + `xhigh` combines cleanly to `--model gemini-4-neon-xhigh`
        self.assertEqual(agy_cmd[:4], ["agy", "--output-format", "stream-json", "--sandbox"])
        self.assertIn("--add-dir", agy_cmd)
        self.assertIn("--model", agy_cmd)
        self.assertEqual(agy_cmd[agy_cmd.index("--model") + 1], "gemini-4-neon-xhigh")
        self.assertIn("--settings", agy_cmd)
        self.assertIn("write_file(*)", agy_cmd[agy_cmd.index("--settings") + 1])
        self.assertEqual(agy_cmd[-1], "-p=Critique proposal")

        cl_cmd, v2 = build_worker_command(
            vendor="claude",
            prompt="Review code",
            workspace=str(ws_dir),
            readonly=True,
            extra_dirs=dirs,
        )
        self.assertEqual(v2, "claude")
        self.assertEqual(cl_cmd[-2:], ["--", "Review code"])

    def test_08_permission_modes_and_failure_notifies_initiator(self) -> None:
        # 1. `perm_mode="commands"` grants command(*) + execute_url(*) + custom allow_cmds
        cmd_allow, _ = build_worker_command(
            vendor="agy",
            prompt="Render Chrome",
            workspace=str(self.home),
            readonly=True,
            perm_mode="commands",
            allow_cmds="curl, execute_url(127.0.0.1)",
        )
        self.assertIn("--sandbox", cmd_allow)
        s_json = json.loads(cmd_allow[cmd_allow.index("--settings") + 1])
        self.assertIn("command(*)", s_json["permissions"]["allow"])
        self.assertIn("execute_url(*)", s_json["permissions"]["allow"])
        self.assertIn("command(curl)", s_json["permissions"]["allow"])
        self.assertIn("execute_url(127.0.0.1)", s_json["permissions"]["allow"])

        # 2. `perm_mode="full"` passes --dangerously-skip-permissions without --sandbox
        cmd_full, _ = build_worker_command(
            vendor="agy",
            prompt="Full render",
            workspace=str(self.home),
            readonly=True,
            perm_mode="full",
        )
        self.assertIn("--dangerously-skip-permissions", cmd_full)
        self.assertNotIn("--sandbox", cmd_full)

        # 3. Tool ERROR in stream-json surfaces exact denied command in verdict & artifact body
        stream_sample = "\n".join(
            [
                json.dumps(
                    {
                        "event": "step_update",
                        "step_update": {
                            "conversation_id": "conv-7",
                            "state": "ERROR",
                            "step_type": "tool",
                            "tool_name": "run_command",
                            "tool_info": {
                                "name": "run_command",
                                "parameters": {"CommandLine": "curl -s http://127.0.0.1:8091/"},
                                "error": {"message": "permission check failed for unsandboxed curl"},
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "event": "result",
                        "result": {
                            "conversation_id": "conv-7",
                            "status": "SUCCESS",
                            "response": "",
                            "denied_actions": [{"action": "command", "display_name": "Bash"}],
                        },
                    }
                ),
            ]
        )
        body_md, verdict, sref, had_err, diag = _extract_verdict_and_text(stream_sample, "agy")
        self.assertTrue(had_err)
        self.assertEqual(sref, "conv-7")
        self.assertIn("curl -s http://127.0.0.1:8091/", verdict)
        self.assertIn("--perm-mode commands", body_md)
        self.assertTrue(diag["tool_errors"])

        # 4. Any worker failure (`failed` or `blocked`) posts KIND:BLOCKED notification to initiator inbox
        store = DeskStore(self.home)
        t = store.create_task(
            kind="research",
            title="Check port 8091",
            creator_peer="claude-init",
            assignee_peer="agy-t-001",
            emit_dispatch_msg=False,
        )
        store.update_task(
            t["task_id"],
            status="failed",
            result_ptr=str(self.home / "err.md"),
            verdict="Worker crashed rc=1",
            check_status="rc=1",
            actor_peer="agy-t-001",
            notify_peer="claude-init",
        )
        unread = store.recv_unread("claude-init")
        self.assertEqual(len(unread), 1)
        self.assertEqual(unread[0]["kind"], "BLOCKED")
        self.assertIn("Worker crashed rc=1", unread[0]["wire_text"])

    def test_09_warm_worker_reuse_preserves_peer_and_session(self) -> None:
        store = DeskStore(self.home)
        t1 = store.create_task(
            kind="critique",
            title="Initial UX audit",
            creator_peer="claude-lead",
            assignee_peer="agy-t-001",
            workspace=str(self.home),
            input_ptrs=["docs/ux.md#L1-50"],
            emit_dispatch_msg=False,
        )
        store.upsert_peer(
            peer_id="agy-t-001",
            vendor="agy",
            role="critique",
            transport="headless",
            session_id="conv-warm-999",
            cwd=str(self.home),
            model="gemini-4-neon-high",
            status="idle",
        )
        store.upsert_worker(
            worker_id="W-T-001-111",
            task_id=t1["task_id"],
            vendor="agy",
            peer_id="agy-t-001",
            session_ref="conv-warm-999",
            cwd=str(self.home),
            status="done",
            exit_code=0,
            finished_at=100.0,
        )
        store.update_task(t1["task_id"], status="review", verdict="Found 3 traps", actor_peer="agy-t-001")

        reusable = list_reusable_workers(store, workspace=str(self.home))
        self.assertEqual(len(reusable), 1)
        self.assertEqual(reusable[0]["peer_id"], "agy-t-001")
        self.assertEqual(reusable[0]["session_ref"], "conv-warm-999")

        t2 = store.create_task(
            kind="code_review",
            title="Follow-up check on UX traps",
            creator_peer="claude-lead",
            workspace=str(self.home),
            input_ptrs=["src/ui.ts#L10-40"],
            emit_dispatch_msg=False,
        )
        w2, spec_path = prepare_worker_spec(
            store,
            task=t2,
            vendor="auto",
            caller_peer="claude-lead",
            reuse_ref="@agy-t-001",
        )
        # Reusing @agy-t-001 preserves its exact peer_id and passes `--conversation conv-warm-999`!
        self.assertEqual(w2["peer_id"], "agy-t-001")
        self.assertEqual(w2["session_ref"], "conv-warm-999")
        spec_obj = json.loads(spec_path.read_text(encoding="utf-8"))
        self.assertIn("--conversation", spec_obj["cmd"])
        self.assertIn("conv-warm-999", spec_obj["cmd"])

    def test_10_keep_going_error_and_need_data_protocol(self) -> None:
        # 1. Spawned worker hits an error, KEEPS GOING, completes partial audit, and emits ERROR_REPORT + NEED_DATA
        del_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "delegate",
                "--as",
                "claude-init",
                "--to",
                "custom",
                "--kind",
                "code_review",
                "--title",
                "Audit cross-repo integration",
                "--custom-cmd",
                (
                    "printf 'VERDICT: Core pipeline clean, external v20 diff unreadable\\n"
                    "ERROR_REPORT: read_file(/ext/v20.diff) failed outside sandbox\\n"
                    "NEED_DATA: Export v20 git diff to /tmp/v20.diff and pass --ptr /tmp/v20.diff\\n"
                    "- engine.py:44 verified clean\\n'"
                ),
                "--wait",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        # Task finishes cleanly (`review` / `CHK:needs-data`) AND prints the error/missing-data report directly to initiator!
        self.assertIn("CHK:needs-data", del_res.stdout)
        self.assertIn("Export v20 git diff", del_res.stdout)

        # Initiator inbox receives BOTH the VERDICT and the explicit KIND:NEED_DATA (CHECK:keep-going) wire message!
        store = DeskStore(self.home)
        unread = store.recv_unread("claude-init", mark_read=False)
        kinds = [m["kind"] for m in unread]
        self.assertIn("VERDICT", kinds)
        self.assertIn("NEED_DATA", kinds)
        nd_msg = [m for m in unread if m["kind"] == "NEED_DATA"][0]
        self.assertEqual(nd_msg["check_badge"], "keep-going")
        self.assertLessEqual(nd_msg["est_tokens"], 40)

        # Proactive CLI alert surfaces pending NEED_DATA / ERROR on next `desk status` call for @claude-init
        env_init = dict(self.env)
        env_init["AGENT_DESK_PEER"] = "claude-init"
        st_res = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "status"],
            capture_output=True,
            text=True,
            env=env_init,
            check=True,
        )
        self.assertIn("WORKER ERROR / NEED_DATA ALERT FOR @claude-init", st_res.stdout)

        # Direct mid-run CLI `desk report-error` also works within <=40-tok protocol budget
        rep_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "report-error",
                "--as",
                "agy-worker-2",
                "--to",
                "@claude-init",
                "--task",
                "T-001",
                "--msg",
                "Missing benchmark JSON",
                "--need",
                "Generate /tmp/bench.json",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertIn("KIND:NEED_DATA", rep_res.stdout)
        self.assertIn("CHECK:keep-going", rep_res.stdout)

    def test_11_auto_adopt_connecting_sessions(self) -> None:
        # 1. CLI call with ANTIGRAVITY_CONVERSATION_ID auto-adopts session silently without `desk adopt`
        env_agy = dict(self.env)
        env_agy["ANTIGRAVITY_CONVERSATION_ID"] = "abcd1234-5678-90ef-1111-222233334444"
        env_agy.pop("AGENT_DESK_PEER", None)
        st_res = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "--json", "status"],
            capture_output=True,
            text=True,
            env=env_agy,
            check=True,
        )
        st_obj = json.loads(st_res.stdout)
        adopted = [p for p in st_obj["peers"] if p["peer_id"] == "agy-abcd1234"]
        self.assertEqual(len(adopted), 1)
        self.assertEqual(adopted[0]["session_id"], "abcd1234-5678-90ef-1111-222233334444")
        self.assertEqual(adopted[0]["role"], "lead")

        # 2. Server-side `auto_adopt_connected_peers` retroactively links unadopted task creators
        #    (e.g. `@prep`) to discovered local sessions while leaving headless workers untouched
        store = DeskStore(self.home)
        store.create_task(
            kind="hole_hunt",
            title="Check prep pipeline",
            creator_peer="prep",
            assignee_peer="agy-t-099",
            workspace="/tmp/prep-ws",
            emit_dispatch_msg=False,
        )
        store.upsert_peer(
            peer_id="agy-t-099",
            vendor="agy",
            role="hole_hunt",
            transport="headless",
            session_id="",
            cwd="/tmp/prep-ws",
            status="idle",
        )
        discovered = [
            {
                "session_id": "sess-prep-998877",
                "vendor": "claude",
                "name": "prep",
                "pid": 42424,
                "alive": True,
                "cwd": "/tmp/prep-ws",
                "git_branch": "feat/prep",
                "main_model": "claude-opus-4-6",
            }
        ]
        peers_after = auto_adopt_connected_peers(
            store,
            store.list_peers(),
            store.list_tasks(),
            store.list_messages(limit=50),
            discovered,
        )
        prep_rows = [p for p in peers_after if p["peer_id"] == "prep"]
        self.assertEqual(len(prep_rows), 1)
        self.assertEqual(prep_rows[0]["session_id"], "sess-prep-998877")
        self.assertEqual(prep_rows[0]["vendor"], "claude")
        self.assertEqual(prep_rows[0]["role"], "lead")
        self.assertEqual(prep_rows[0]["model"], "claude-opus-4-6")

        worker_rows = [p for p in peers_after if p["peer_id"] == "agy-t-099"]
        self.assertEqual(worker_rows[0]["transport"], "headless")

    def test_12_ui_brightness_and_time_span_inactive_switch(self) -> None:
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "sec")
        # 2nd +10% brighter non-bright fonts
        self.assertIn("--fg-main: #b2b2b2;", html)
        self.assertIn("--fg-bright: #a09e98;", html)
        self.assertIn("--fg-muted: #7d848f;", html)
        # Excluded bright elements kept untouched
        self.assertIn(".badge-count-bright {\n    background: #232730; color: #d5d9e2;", html)
        self.assertIn("color: #b4b9c4;", html)
        self.assertIn(".btn-primary { background: var(--accent); border-color: var(--accent); color: #fff; }", html)
        # +20% brighter lines in tree view & graphs
        self.assertIn("border-left: 1.5px solid #464e5c;", html)
        self.assertIn("DISPATCH: '#6292d9'", html)
        # Time-span inactive items switch (Remove by default, Gray out option)
        self.assertIn('id="flowInactiveModeSel"', html)
        self.assertIn('<option value="remove" selected>Inactive: Remove</option>', html)
        self.assertIn('<option value="grayout">Inactive: Gray out</option>', html)
        self.assertIn("inactiveMode: 'remove'", html)

        # Validate embedded JS syntax if `node` is present on host
        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            js_file = self.home / "dashboard_check.js"
            js_file.write_text(script_body, encoding="utf-8")
            chk = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, f"JS syntax error: {chk.stderr}")

    def test_13_error_explanation_reason_and_handling_modes(self) -> None:
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "sec")
        self.assertIn("function buildErrorExplanation(", html)
        self.assertIn("function renderErrorExplanationHtml(", html)
        self.assertIn("CONTINUED WITH ERROR INFO", html)
        self.assertIn("PROCESS STOPPED", html)

        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            # Stub minimal DOM globals before running dashboard script & testing buildErrorExplanation directly
            harness = (
                "global.window = {addEventListener:()=>{}, innerHeight:900};\n"
                "global.document = {addEventListener:()=>{}, querySelectorAll:()=>[], getElementById:()=>({addEventListener:()=>{}, style:{}, classList:{add:()=>{},remove:()=>{},toggle:()=>{},contains:()=>false}, value:''}), documentElement:{style:{setProperty:()=>{},getPropertyValue:()=>''}}, body:{style:{}}};\n"
                "global.fetch = () => Promise.resolve({json:()=>Promise.resolve({ok:false})});\n"
                "global.setInterval = () => 0;\n"
                + script_body
                + """
STATE = {
  initiator_aliases: {},
  tasks: [
    {task_id:'T-030', status:'review', check_status:'ok+err', verdict:'Bit-identical fixes cut runtime ~45%.', creator_peer:'cl-core', assignee_peer:'agy-t-030'},
    {task_id:'T-007', status:'blocked', check_status:'perm-denied', verdict:'Headless permission denied for: command', creator_peer:'cl-ui', assignee_peer:'agy-t-007'},
    {task_id:'T-014', status:'failed', check_status:'rc=1', verdict:'ERROR: interrupted', creator_peer:'cl-api', assignee_peer:'agy-t-014'}
  ],
  workers: [
    {worker_id:'W-30', task_id:'T-030', peer_id:'agy-t-030', status:'done', exit_code:0},
    {worker_id:'W-07', task_id:'T-007', peer_id:'agy-t-007', status:'blocked', exit_code:0},
    {worker_id:'W-14', task_id:'T-014', peer_id:'agy-t-014', status:'interrupted', exit_code:1}
  ],
  messages: [
    {msg_id:62, task_id:'T-030', from_peer:'agy-t-030', to_peer:'cl-core', kind:'VERDICT', check_badge:'ok+err', summary:'Bit-identical fixes...', wire_text:'KIND:VERDICT | TASK:T-030 | CHECK:ok+err | MSG:Bit-identical fixes...'},
    {msg_id:63, task_id:'T-030', from_peer:'agy-t-030', to_peer:'cl-core', kind:'ERROR', check_badge:'keep-going', summary:'Kept going; read_file(/workspace/ref/cas...', wire_text:'KIND:ERROR | TASK:T-030 | CHECK:keep-going | MSG:Kept going; read_file(/workspace/ref/cas...'}
  ]
};
const art30 = [
  '   1 | # T-030 · RESEARCH (agy)',
  '   5 | - **Exit Code**: `0`',
  '  10 | ## Initiator Error & Missing-Data Report (for `@cl-core`)',
  '  11 | - **Tool Error**: `read_file(/workspace/benchmarks/ref/sample_01/run2.prof.txt): file does not exist`'
].join('\\n');
const e30 = buildErrorExplanation({msg_id:63, kind:'ERROR', task_id:'T-030'}, art30);
const e07 = buildErrorExplanation({kind:'BLOCKED', task_id:'T-007'}, '');
const e14 = buildErrorExplanation({task_id:'T-014'}, '');
console.log(JSON.stringify({e30, e07, e14}));
"""
            )
            js_file = self.home / "err_explain_harness.js"
            js_file.write_text(harness, encoding="utf-8")
            run = subprocess.run([node_bin, str(js_file)], capture_output=True, text=True, check=True)
            out = json.loads(run.stdout.strip().splitlines()[-1])

            # Case 1: Continued with error information (untruncated reason from artifact + kept going)
            self.assertTrue(out["e30"]["isContinued"])
            self.assertIn("run2.prof.txt): file does not exist", out["e30"]["reasons"][0])
            self.assertIn("did NOT stop", out["e30"]["handlingTitle"])
            self.assertIn("Bit-identical fixes", out["e30"]["deliveredVerdict"])

            # Case 2: Stopped process (blocked by headless permission check)
            self.assertFalse(out["e07"]["isContinued"])
            self.assertTrue(out["e07"]["isPermDenied"])
            self.assertIn("Process STOPPED", out["e07"]["handlingTitle"])
            self.assertTrue(out["e07"]["canRetryCmds"])

            # Case 3: Stopped process (failed / interrupted rc=1)
            self.assertFalse(out["e14"]["isContinued"])
            self.assertIn("Process STOPPED", out["e14"]["handlingTitle"])
            self.assertIn("rc=1", out["e14"]["handlingPill"])

    def test_14_one_initiator_per_group_26h_span_and_sequence_sync(self) -> None:
        # 1. Server-side 1-initiator-per-group engine: shared worker & initiator->initiator communication
        #    NEVER merge two initiators into one group; shared worker belongs to earliest creator (`min created_at`),
        #    and cross-group links appear as `crossRefs` leaves.
        peers = [
            {"peer_id": "cl-api", "vendor": "claude", "role": "lead", "transport": "cli", "cwd": "/ws/a", "status": "idle"},
            {"peer_id": "cl-core", "vendor": "claude", "role": "lead", "transport": "cli", "cwd": "/ws/b", "status": "idle"},
            {"peer_id": "agy-t-002", "vendor": "agy", "role": "hole_hunt", "transport": "headless", "cwd": "/ws/a", "status": "idle"},
        ]
        # Listed DESC by updated_at just like store.list_tasks() to verify deterministic earliest-created ownership!
        tasks = [
            {
                "task_id": "T-003",
                "kind": "critique",
                "title": "Direct cross-initiator check",
                "creator_peer": "cl-api",
                "assignee_peer": "cl-core",
                "workspace": "/ws/a",
                "status": "done",
                "created_at": 300.0,
                "updated_at": 310.0,
            },
            {
                "task_id": "T-002B",
                "kind": "hole_hunt",
                "title": "Reuse shared worker from cl-core",
                "creator_peer": "cl-core",
                "assignee_peer": "agy-t-002",
                "workspace": "/ws/b",
                "status": "done",
                "created_at": 200.0,
                "updated_at": 250.0,
            },
            {
                "task_id": "T-002A",
                "kind": "hole_hunt",
                "title": "Initial worker spawn from cl-api",
                "creator_peer": "cl-api",
                "assignee_peer": "agy-t-002",
                "workspace": "/ws/a",
                "status": "done",
                "created_at": 100.0,
                "updated_at": 150.0,
            },
        ]
        messages = [
            {"msg_id": 1, "task_id": "T-003", "from_peer": "cl-api", "to_peer": "cl-core", "kind": "QUESTION", "created_at": 305.0},
        ]
        groups = build_initiator_groups(peers, tasks, messages, {}, {})
        by_init = {g["initiator"]: g for g in groups}
        self.assertEqual(set(by_init.keys()), {"cl-api", "cl-core"})

        g_api = by_init["cl-api"]
        g_core = by_init["cl-core"]
        self.assertEqual([m["peer_id"] for m in g_api["members"]], ["cl-api", "agy-t-002"])
        self.assertEqual([c["peer_id"] for c in g_api["roots"][0]["children"]], ["agy-t-002"])
        self.assertEqual([m["peer_id"] for m in g_core["members"]], ["cl-core"])
        self.assertEqual(g_core["roots"][0]["children"], [])

        # Cross-group references recorded without merging groups
        refs_api = {r["peer_id"]: r for r in g_api["crossRefs"]}
        refs_core = {r["peer_id"]: r for r in g_core["crossRefs"]}
        self.assertIn("cl-core", refs_api)
        self.assertTrue(refs_api["cl-core"]["is_initiator"])
        self.assertEqual(refs_api["cl-core"]["target_group"], "cl-core")
        self.assertIn("agy-t-002", refs_core)
        self.assertFalse(refs_core["agy-t-002"]["is_initiator"])
        self.assertEqual(refs_core["agy-t-002"]["target_group"], "cl-api")

        # 2. Frontend UX & runtime checks (26h default rolling span, cross-group edge dash, left-pane -> sequence sync)
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "sec")
        self.assertIn("DEFAULT_FLOW_SPAN_SECONDS = 26 * 3600", html)
        self.assertIn("initiator-card", html)
        self.assertIn("cross-ref-leaf", html)
        self.assertIn('stroke-dasharray="7 3"', html)

        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            harness = (
                "const els = {};\n"
                "function mkEl() { return {addEventListener:()=>{}, style:{}, classList:{add:()=>{},remove:()=>{},toggle:()=>{},contains:()=>false}, setAttribute:()=>{}, getAttribute:()=>'', querySelectorAll:()=>[], innerHTML:'', textContent:'', value:'', clientWidth:640}; }\n"
                "global.window = {addEventListener:()=>{}, innerHeight:900};\n"
                "global.document = {addEventListener:()=>{}, querySelectorAll:()=>[], getElementById:(id)=>(els[id]||(els[id]=mkEl())), documentElement:{style:{setProperty:()=>{},getPropertyValue:()=>''}}, body:{style:{}}};\n"
                "global.fetch = () => Promise.resolve({json:()=>Promise.resolve({ok:false})});\n"
                "global.setInterval = () => 0;\n"
                + script_body
                + """
const now = Date.now() / 1000;
STATE = {
  initiator_aliases: {},
  initiator_groups: [
    {
      id: 'tree-0', initiator: 'cl-api', isInitiatorTree: true, workspace: '/ws/a', wsShort: 'ws/a',
      members: [
        {peer_id:'cl-api', vendor:'claude', is_initiator:true, children:[{peer_id:'agy-t-002', vendor:'agy', parent_peer:'cl-api', children:[], subagents:[]}], subagents:[{subagent_id:'sub-99', agent_type:'Explore', description:'Audit UI', finished:true, updated_at: now - 1800}]},
        {peer_id:'agy-t-002', vendor:'agy', parent_peer:'cl-api', children:[], subagents:[]}
      ],
      roots: [{peer_id:'cl-api', vendor:'claude', is_initiator:true, children:[{peer_id:'agy-t-002', vendor:'agy', parent_peer:'cl-api', children:[], subagents:[]}], subagents:[{subagent_id:'sub-99', agent_type:'Explore', description:'Audit UI', finished:true, updated_at: now - 1800}]}],
      tasks: [{task_id:'T-002A', creator_peer:'cl-api', assignee_peer:'agy-t-002', status:'done', created_at: now - 7200, updated_at: now - 7000}],
      totalSubagents: 1,
      crossRefs: [{peer_id:'cl-core', target_group:'cl-core', is_initiator:true, vendor:'claude', dir:'out', task_ids:['T-003'], msg_count:1, last_ts: now - 3600}]
    },
    {
      id: 'tree-1', initiator: 'cl-core', isInitiatorTree: true, workspace: '/ws/b', wsShort: 'ws/b',
      members: [
        {peer_id:'cl-core', vendor:'claude', is_initiator:true, children:[{peer_id:'agy-old', vendor:'agy', parent_peer:'cl-core', children:[], subagents:[]}], subagents:[]},
        {peer_id:'agy-old', vendor:'agy', parent_peer:'cl-core', children:[], subagents:[]}
      ],
      roots: [{peer_id:'cl-core', vendor:'claude', is_initiator:true, children:[{peer_id:'agy-old', vendor:'agy', parent_peer:'cl-core', children:[], subagents:[]}], subagents:[]}],
      tasks: [{task_id:'T-OLD', creator_peer:'cl-core', assignee_peer:'agy-old', status:'done', created_at: now - 40*3600, updated_at: now - 39*3600}],
      totalSubagents: 0,
      crossRefs: []
    }
  ],
  peers: [
    {peer_id:'cl-api', vendor:'claude', status:'idle', last_seen_at: now - 3600},
    {peer_id:'agy-t-002', vendor:'agy', transport:'headless', status:'idle', last_seen_at: now - 7000},
    {peer_id:'cl-core', vendor:'claude', status:'idle', last_seen_at: now - 40*3600},
    {peer_id:'agy-old', vendor:'agy', transport:'headless', status:'idle', last_seen_at: now - 40*3600}
  ],
  tasks: [
    {task_id:'T-002A', kind:'hole_hunt', creator_peer:'cl-api', assignee_peer:'agy-t-002', status:'done', created_at: now - 7200, updated_at: now - 7000},
    {task_id:'T-OLD', kind:'critique', creator_peer:'cl-core', assignee_peer:'agy-old', status:'done', created_at: now - 40*3600, updated_at: now - 39*3600}
  ],
  workers: [],
  messages: [
    {msg_id:10, task_id:'T-002A', from_peer:'cl-api', to_peer:'agy-t-002', kind:'DISPATCH', summary:'hunt', wire_text:'KIND:DISPATCH', created_at: now - 7200},
    {msg_id:11, task_id:'T-OLD', from_peer:'cl-core', to_peer:'agy-old', kind:'DISPATCH', summary:'old', wire_text:'KIND:DISPATCH', created_at: now - 40*3600}
  ],
  agent_activities: {
    'cl-api': {subagents:[{subagent_id:'sub-99', agent_type:'Explore', description:'Audit UI', finished:true, updated_at: now - 1800}]}
  }
};

// A) 26h rolling span default excludes 40h-old peer and keeps 2h-old peer
const defPreset = FLOW_TIME_FILTER.preset;
const defRelS = FLOW_TIME_FILTER.fromRelS;
const span26 = getActiveSpanInfo(STATE);
const hasRecent26 = span26.activePeers.has('cl-api') && span26.activePeers.has('agy-t-002');
const hasOld26 = span26.activePeers.has('agy-old');

setFlowTimePreset('all');
const spanAll = getActiveSpanInfo(STATE);
const hasOldAll = spanAll.activePeers.has('agy-old');

// B) Sequence diagram switches group when clicking ANY group item in Left Pane (even if FOCUS_PEER was on another group!)
VIEW_MODE = 'sequence';
FOCUS_PEER = 'cl-api';
ACTIVE_SEQ_GROUP_INITIATOR = 'cl-api';

// Selecting initiator or item in 'cl-core' switches ACTIVE_SEQ_GROUP_INITIATOR to 'cl-core' and clears cross-group FOCUS_PEER
selectPeerItem('cl-core', '', 'claude', 0, '', '@cl-core', 'cl-core');
const afterCoreGroup = ACTIVE_SEQ_GROUP_INITIATOR;
const afterCoreFocus = FOCUS_PEER;
const seqSelEl = document.getElementById('seqGroupSelect');
const seqSvgEl = document.getElementById('seqDiagramSvgContainer');
const seqSelAfterCore = seqSelEl ? seqSelEl.innerHTML : '';
const seqSvgAfterCore = seqSvgEl ? seqSvgEl.innerHTML : '';

// Selecting subagent inside 'cl-api' switches sequence diagram back to 'cl-api'
selectSubagentItem('cl-api', 'sub-99', 'Audit UI');
const afterSubGroup = ACTIVE_SEQ_GROUP_INITIATOR;
const seqSelAfterSub = seqSelEl ? seqSelEl.innerHTML : '';
const seqSvgAfterSub = seqSvgEl ? seqSvgEl.innerHTML : '';

// Selecting cross-ref leaf pointing to 'cl-core' switches sequence diagram to 'cl-core'
selectCrossRefLeaf('cl-core', 'cl-core');
const afterCrossRefGroup = ACTIVE_SEQ_GROUP_INITIATOR;

// Verify unified Left Pane rendering (1 initiator card as root, cross-ref-leaf present, no separate cluster-head)
renderSessions(STATE);
const sessionsHtml = document.getElementById('sessionsList').innerHTML;

console.log(JSON.stringify({
  defPreset, defRelS, removeDefault: span26.removeInactive,
  hasRecent26, hasOld26, hasOldAll,
  afterCoreGroup, afterCoreFocus, seqSelAfterCore, seqSvgAfterCore,
  afterSubGroup, seqSelAfterSub, seqSvgAfterSub, afterCrossRefGroup,
  hasCrossRefLeaf: sessionsHtml.includes('cross-ref-leaf'),
  hasSeparateClusterHead: sessionsHtml.includes('class="cluster-head"')
}));
"""
            )
            js_file = self.home / "ux_26h_seq_harness.js"
            js_file.write_text(harness, encoding="utf-8")
            run = subprocess.run([node_bin, str(js_file)], capture_output=True, text=True, check=True)
            out = json.loads(run.stdout.strip().splitlines()[-1])

            self.assertEqual(out["defPreset"], "26h")
            self.assertEqual(out["defRelS"], 26 * 3600)
            self.assertTrue(out["removeDefault"])
            self.assertTrue(out["hasRecent26"])
            self.assertFalse(out["hasOld26"])
            self.assertTrue(out["hasOldAll"])

            self.assertEqual(out["afterCoreGroup"], "cl-core")
            self.assertEqual(out["afterCoreFocus"], "")
            self.assertIn('value="cl-core" selected', out["seqSelAfterCore"])
            self.assertIn("@cl-core", out["seqSvgAfterCore"])
            self.assertIn("seq-edge-group", out["seqSvgAfterCore"])

            self.assertEqual(out["afterSubGroup"], "cl-api")
            self.assertIn('value="cl-api" selected', out["seqSelAfterSub"])
            self.assertIn("@cl-api", out["seqSvgAfterSub"])
            self.assertIn("seq-edge-group", out["seqSvgAfterSub"])
            self.assertEqual(out["afterCrossRefGroup"], "cl-core")
            self.assertTrue(out["hasCrossRefLeaf"])
            self.assertFalse(out["hasSeparateClusterHead"])

    def test_15_transcript_user_prompt_api_cli_and_hook_delivery(self) -> None:
        from agent_desk.inspector import extract_artifact_section
        from agent_desk.server import local_http_json

        # 1. Protocol: human PROMPT allows short replies like "Yes" (while peer messages still reject empty acks)
        art_dir = self.home / "artifacts"
        short_human = pack_message(kind="PROMPT", summary="Yes", sender="user", artifacts_dir=art_dir)
        self.assertEqual(short_human.kind, "PROMPT")
        self.assertIn("KIND:PROMPT", short_human.wire_text)
        with self.assertRaises(ProtocolError):
            pack_message(kind="HANDOFF", summary="Yes", sender="cl-peer", artifacts_dir=art_dir)

        long_prompt = "Please inspect these 5 invariants:\n" + "\n".join(f"- Invariant {i}: mutex order" for i in range(1, 8))
        spilled_prompt = pack_message(kind="PROMPT", summary=long_prompt, sender="user", artifacts_dir=art_dir)
        self.assertIsNotNone(spilled_prompt.spilled_path)
        self.assertLessEqual(spilled_prompt.tokens, 40)
        self.assertIn("Invariant 7: mutex order", extract_artifact_section(spilled_prompt.ptr, "User Prompt"))

        # 2. Boot daemon & verify human token auth guard on /api/session/prompt
        info = ensure_service(self.home, preferred_port=18865)
        url = info["url"]
        unauth = local_http_json(
            url,
            "POST",
            "/api/session/prompt",
            payload={"peer_id": "py-agent", "prompt": "Spoofed prompt"},
        )
        self.assertFalse(unauth.get("ok"))
        self.assertIn("ERR_HUMAN_ONLY", str(unauth.get("error")))

        # 3. End-to-end CLI user prompt turn (`desk prompt --wait --human`) -> PROMPT + RESPONSE + transcript inspect
        prm_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "prompt",
                "--to",
                "@py-agent",
                "--vendor",
                "custom",
                "--custom-cmd",
                "@python print('SQLite WAL prevents reader/writer blocking.')",
                "--msg",
                "Yes, explain why WAL mode helps concurrency",
                "--wait",
                "--human",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertIn("SQLite WAL prevents reader/writer blocking.", prm_res.stdout)

        st = local_http_json(url, "GET", "/api/state?msg_limit=20")
        msgs = st.get("messages") or []
        prompt_msgs = [m for m in msgs if m["kind"] == "PROMPT" and m["from_peer"] == "user" and m["to_peer"] == "py-agent"]
        resp_msgs = [m for m in msgs if m["kind"] == "RESPONSE" and m["from_peer"] == "py-agent" and m["to_peer"] == "user"]
        self.assertEqual(len(prompt_msgs), 1)
        self.assertEqual(len(resp_msgs), 1)
        self.assertIn("SQLite WAL prevents reader/writer blocking.", resp_msgs[0]["summary"])

        insp = local_http_json(url, "GET", "/api/session/inspect?peer_id=py-agent")
        self.assertTrue(insp.get("ok"))
        det = insp["detail"]
        self.assertIn("SQLite WAL prevents reader/writer blocking.", det["final_response"])
        roles_and_texts = [(t["role"], t["text"]) for t in det["recent_turns"]]
        self.assertTrue(any(r == "user" and "WAL mode helps concurrency" in txt for r, txt in roles_and_texts))
        self.assertTrue(any(r == "assistant" and "SQLite WAL prevents reader/writer blocking." in txt for r, txt in roles_and_texts))

        # 4. Live Inbox delivery + adopted session alias resolution in `hook-check` + task auto-completion on RESPONSE
        local_http_json(
            url,
            "POST",
            "/api/peers/register",
            payload={
                "peer_id": "ag-live",
                "vendor": "antigravity",
                "role": "lead",
                "transport": "cli",
                "session_id": "43393f9a-desktop-1111",
                "status": "active",
            },
        )
        sec = (self.home / "ui.secret").read_text(encoding="utf-8").strip()
        inb_prm = local_http_json(
            url,
            "POST",
            "/api/session/prompt",
            payload={
                "peer_id": "ag-live",
                "session_id": "43393f9a-desktop-1111",
                "vendor": "antigravity",
                "delivery_mode": "inbox",
                "prompt": "Check audio buffer size in midi.rs",
            },
            headers={"X-Desk-Human-Token": sec},
        )
        self.assertTrue(inb_prm.get("ok"))
        self.assertEqual(inb_prm["delivery"], "inbox")
        inb_tid = inb_prm["task"]["task_id"]

        hook_payload = json.dumps(
            {"conversationId": "43393f9a-desktop-1111", "hookEventName": "PreInvocation", "invocationNum": 0}
        )
        hk = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=hook_payload,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        hk_out = json.loads(hk.stdout)
        self.assertIn("injectSteps", hk_out)
        hk_str = json.dumps(hk_out)
        self.assertIn("AGENT-DESK USER PROMPT for @ag-live", hk_str)
        self.assertIn("Check audio buffer size in midi.rs", hk_str)
        self.assertIn("--kind RESPONSE", hk_str)

        # Agent replies via `desk send --as ag-live --to @user --kind RESPONSE` -> completes prompt task
        subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "send",
                "--as",
                "ag-live",
                "--to",
                "@user",
                "--kind",
                "RESPONSE",
                "--msg",
                "Buffer size is 256 samples in midi.rs:88",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        st2 = local_http_json(url, "GET", "/api/state?msg_limit=20")
        done_t = [t for t in st2["tasks"] if t["task_id"] == inb_tid][0]
        self.assertEqual(done_t["status"], "done")
        self.assertIn("256 samples", done_t["verdict"])

    def test_16_transcript_prompt_ui_and_graph_user_node_message_response(self) -> None:
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "test-secret-token")
        self.assertIn('id="smPromptBar"', html)
        self.assertIn('id="smPromptInput"', html)
        self.assertIn("submitTranscriptPrompt", html)
        self.assertIn("openUserInputInspector", html)

        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            harness = (
                "const els = {};\n"
                "const calls = [];\n"
                "function mkClassList() {\n"
                "  const s = new Set();\n"
                "  return { add:(c)=>s.add(c), remove:(c)=>s.delete(c), toggle:(c,f)=>{ if(f===undefined){s.has(c)?s.delete(c):s.add(c);} else {f?s.add(c):s.delete(c);} }, contains:(c)=>s.has(c) };\n"
                "}\n"
                "function mkEl(id) { return {id, addEventListener:()=>{}, style:{}, classList:mkClassList(), setAttribute:()=>{}, getAttribute:()=>'', querySelectorAll:()=>[], focus:()=>{}, innerHTML:'', textContent:'', value: id==='smPromptMode'?'auto':(id==='smPromptPerm'?'default':''), clientWidth:840, scrollHeight:32}; }\n"
                "global.window = {addEventListener:()=>{}, innerHeight:900};\n"
                "global.document = {addEventListener:()=>{}, querySelectorAll:()=>[], getElementById:(id)=>(els[id]||(els[id]=mkEl(id))), documentElement:{style:{setProperty:()=>{},getPropertyValue:()=>''}}, body:{style:{}}};\n"
                "global.fetch = (u, opts) => {\n"
                "  calls.push({u, opts});\n"
                "  if (String(u).startsWith('/api/session/inspect')) {\n"
                "    return Promise.resolve({json:()=>Promise.resolve({ok:true, detail:{peer_id:'cl-api', vendor:'claude', recommended_delivery:'cli', is_running:false, final_response:'WAL answer ready', recent_turns:[{role:'user', text:'Explain WAL', via_desk:true}, {role:'assistant', text:'WAL answer ready', kind:'RESPONSE', via_desk:true}]}})});\n"
                "  }\n"
                "  if (u === '/api/session/prompt') {\n"
                "    return Promise.resolve({json:()=>Promise.resolve({ok:true, delivery:'cli', peer_id:'cl-api', task:{task_id:'T-010'}})});\n"
                "  }\n"
                "  return Promise.resolve({json:()=>Promise.resolve({ok:false})});\n"
                "};\n"
                "global.setInterval = () => 0;\n"
                + script_body
                + """
(async () => {
  const now = Date.now() / 1000;
  STATE = {
    initiator_aliases: {},
    peers: [
      {peer_id:'cl-api', vendor:'claude', role:'lead', transport:'cli', session_id:'sess-1', cwd:'/ws/a', status:'idle', last_seen_at: now - 30}
    ],
    tasks: [
      {task_id:'T-001', kind:'research', title:'First question', creator_peer:'user', assignee_peer:'cl-api', status:'done', created_at: now - 120, updated_at: now - 100},
      {task_id:'T-002', kind:'research', title:'Second question', creator_peer:'user', assignee_peer:'cl-api', status:'done', created_at: now - 60, updated_at: now - 40}
    ],
    workers: [],
    gates: [],
    leases: [],
    agent_activities: {},
    messages: [
      {msg_id:4, task_id:'T-002', from_peer:'cl-api', to_peer:'user', kind:'RESPONSE', summary:'Second response text', wire_text:'KIND:RESPONSE | MSG:Second response text', est_tokens:14, created_at: now - 40},
      {msg_id:3, task_id:'T-002', from_peer:'user', to_peer:'cl-api', kind:'PROMPT', summary:'Second prompt text', wire_text:'KIND:PROMPT | MSG:Second prompt text', est_tokens:10, created_at: now - 60},
      {msg_id:2, task_id:'T-001', from_peer:'cl-api', to_peer:'user', kind:'RESPONSE', summary:'First response text', wire_text:'KIND:RESPONSE | MSG:First response text', est_tokens:12, created_at: now - 100},
      {msg_id:1, task_id:'T-001', from_peer:'user', to_peer:'cl-api', kind:'PROMPT', summary:'First prompt text', wire_text:'KIND:PROMPT | MSG:First prompt text', est_tokens:9, created_at: now - 120}
    ]
  };

  // 1. Flowchart renders USER INPUT node AND two separate directed edges (prompts -> cl-api, responses -> user) even when Aggregate is ON
  FLOW_AGGREGATE_EDGES = true;
  VIEW_MODE = 'flowchart';
  renderFlowchartAndSequence(STATE);
  const flowSvg = document.getElementById('flowSvgContainer').innerHTML;
  const hasUserNode = LAST_FLOW_NODE_MAP.has('user') && flowSvg.includes('USER INPUT');
  const edgeKeys = Array.from(LAST_FLOW_EDGE_MAP.keys());
  const fwdEdge = Array.from(LAST_FLOW_EDGE_MAP.values()).find(e => e.from === 'user' && e.to === 'cl-api');
  const revEdge = Array.from(LAST_FLOW_EDGE_MAP.values()).find(e => e.from === 'cl-api' && e.to === 'user');

  // 2. Sequence Diagram places USER INPUT (@user) on far left (column 0) with PROMPT + return RESPONSE arrows
  VIEW_MODE = 'sequence';
  renderSequenceDiagram(STATE);
  const seqSvg = document.getElementById('seqDiagramSvgContainer').innerHTML;
  const seqActors = LAST_SEQ_RENDER_META.orderedActors;

  // 3. Opening agent transcript shows prompt input bar and submits prompt to /api/session/prompt
  await openSessionModal('sess-1', 'claude', 0, '', '@cl-api', 'cl-api', '/ws/a');
  const barVisibleOnTranscript = document.getElementById('smPromptBar').classList.contains('visible');
  const targetLabel = document.getElementById('smPromptTargetLbl').textContent;
  document.getElementById('smPromptInput').value = 'Follow-up prompt from transcript';
  await submitTranscriptPrompt({preventDefault:()=>{}});
  const promptPost = calls.find(c => c.u === '/api/session/prompt');
  const inputCleared = document.getElementById('smPromptInput').value === '';

  // 4. Clicking USER INPUT node opens User Prompts & Responses inspector
  openUserInputInspector();
  const barHiddenOnUserInspector = !document.getElementById('smPromptBar').classList.contains('visible');
  const dockBodyAfterUserClick = document.getElementById('smBody').innerHTML;

  console.log(JSON.stringify({
    hasUserNode,
    edgeKeys,
    hasFwdPromptEdge: Boolean(fwdEdge && fwdEdge.count === 2 && fwdEdge.label.includes('2 prompts')),
    hasRevRespEdge: Boolean(revEdge && revEdge.count === 2 && revEdge.label.includes('2 responses') && revEdge.dashed),
    flowHasGoldPrompt: flowSvg.includes('#e0af68'),
    flowHasGreenResp: flowSvg.includes('#54a362'),
    seqActors,
    seqHasUserInput: seqSvg.includes('USER INPUT (@user)') && seqSvg.includes('PROMPT') && seqSvg.includes('RESPONSE'),
    barVisibleOnTranscript,
    targetLabel,
    postedPromptBody: promptPost ? JSON.parse(promptPost.opts.body) : null,
    postedToken: promptPost ? promptPost.opts.headers['X-Desk-Human-Token'] : '',
    inputCleared,
    barHiddenOnUserInspector,
    userInspectorHasPromptBtn: dockBodyAfterUserClick.includes('Prompt @cl-api')
  }));
})();
"""
            )
            js_file = self.home / "user_prompt_graph_harness.js"
            js_file.write_text(harness, encoding="utf-8")
            run = subprocess.run([node_bin, str(js_file)], capture_output=True, text=True, check=True)
            out = json.loads(run.stdout.strip().splitlines()[-1])

            self.assertTrue(out["hasUserNode"])
            self.assertTrue(out["hasFwdPromptEdge"])
            self.assertTrue(out["hasRevRespEdge"])
            self.assertTrue(out["flowHasGoldPrompt"])
            self.assertTrue(out["flowHasGreenResp"])
            self.assertEqual(out["seqActors"][0], "user")
            self.assertEqual(out["seqActors"][1], "cl-api")
            self.assertTrue(out["seqHasUserInput"])
            self.assertTrue(out["barVisibleOnTranscript"])
            self.assertEqual(out["targetLabel"], "@cl-api")
            self.assertEqual(out["postedToken"], "test-secret-token")
            self.assertEqual(out["postedPromptBody"]["prompt"], "Follow-up prompt from transcript")
            self.assertEqual(out["postedPromptBody"]["peer_id"], "cl-api")
            self.assertTrue(out["inputCleared"])
            self.assertTrue(out["barHiddenOnUserInspector"])
            self.assertTrue(out["userInspectorHasPromptBtn"])

    def test_17_agent_notify_done_and_input_required(self) -> None:
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import threading

        received: list[dict] = []

        class _HookHandler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length).decode("utf-8", errors="replace") if length else "{}"
                received.append(json.loads(raw))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format: str, *args: object) -> None:
                return

        srv = HTTPServer(("127.0.0.1", 0), _HookHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            env_n = dict(self.env)
            env_n["AGENT_DESK_NOTIFY"] = "force"
            env_n["AGENT_DESK_WEBHOOK_URL"] = f"http://127.0.0.1:{port}/hook"
            env_n["DISPLAY"] = ""
            env_n["WAYLAND_DISPLAY"] = ""
            env_n["DBUS_SESSION_BUS_ADDRESS"] = ""

            # 1. Any agent reports work done -> records KIND:DONE + sets peer idle + sends normal notification
            r_done = subprocess.run(
                [
                    sys.executable,
                    str(DESK_PY),
                    "--home",
                    str(self.home),
                    "--json",
                    "notify",
                    "--done",
                    "--as",
                    "cl-worker",
                    "--msg",
                    "Auth refactor complete; all tests pass",
                    "--ptr",
                    "src/auth.py#L1-50",
                ],
                capture_output=True,
                text=True,
                env=env_n,
                check=True,
            )
            d_done = json.loads(r_done.stdout)
            self.assertTrue(d_done["ok"])
            self.assertEqual(d_done["event"], "done")
            self.assertTrue(d_done["notified"])
            self.assertIn("webhook", d_done["via"])
            self.assertEqual(d_done["message"]["kind"], "DONE")
            self.assertEqual(d_done["message"]["to_peer"], "user")

            # 2. Any agent reports input required -> records KIND:NEEDS_USER + sets peer waiting + sends critical alert
            r_in = subprocess.run(
                [
                    sys.executable,
                    str(DESK_PY),
                    "--home",
                    str(self.home),
                    "--json",
                    "notify",
                    "--input",
                    "--as",
                    "agy-worker",
                    "--msg",
                    "Need staging URL before running integration suite",
                ],
                capture_output=True,
                text=True,
                env=env_n,
                check=True,
            )
            d_in = json.loads(r_in.stdout)
            self.assertTrue(d_in["ok"])
            self.assertEqual(d_in["event"], "input")
            self.assertTrue(d_in["notified"])
            self.assertEqual(d_in["message"]["kind"], "NEEDS_USER")

            # 3. Input required with --options also opens a clickable needs_user gate
            r_gate = subprocess.run(
                [
                    sys.executable,
                    str(DESK_PY),
                    "--home",
                    str(self.home),
                    "--json",
                    "notify",
                    "--input",
                    "--as",
                    "agy-worker",
                    "--msg",
                    "Choose storage engine",
                    "--options",
                    "SQLite,Postgres",
                ],
                capture_output=True,
                text=True,
                env=env_n,
                check=True,
            )
            d_gate = json.loads(r_gate.stdout)
            self.assertTrue(d_gate["ok"])
            self.assertIsNotNone(d_gate["gate"])
            self.assertEqual(d_gate["gate"]["status"], "open")

            # Verify webhook payloads received
            self.assertGreaterEqual(len(received), 3)
            self.assertEqual(received[0]["event"], "done")
            self.assertEqual(received[0]["urgency"], "normal")
            self.assertIn("Work Done", received[0]["title"])
            self.assertIn("@cl-worker", received[0]["title"])
            self.assertEqual(received[1]["event"], "input")
            self.assertEqual(received[1]["urgency"], "critical")
            self.assertIn("Input Required", received[1]["title"])
            self.assertEqual(received[2]["urgency"], "critical")
            self.assertIn("Decision Needed", received[2]["title"])

            # Verify peer statuses updated on the board
            store = DeskStore(self.home)
            peers_by_id = {p["peer_id"]: p for p in store.list_peers()}
            self.assertEqual(peers_by_id["cl-worker"]["status"], "idle")
            self.assertEqual(peers_by_id["agy-worker"]["status"], "waiting")

            # 4. MCP desk_task supports op=notify_done and op=notify_input
            mcp_reqs = (
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
                + "\n"
                + json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "desk_task",
                            "arguments": {"op": "notify_done", "peer": "mcp-bot", "title": "Indexing finished"},
                        },
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "desk_task",
                            "arguments": {"op": "notify_input", "peer": "mcp-bot", "title": "Confirm deploy target"},
                        },
                    }
                )
                + "\n"
            )
            mcp_proc = subprocess.run(
                [sys.executable, str(DESK_PY), "--home", str(self.home), "mcp"],
                input=mcp_reqs,
                capture_output=True,
                text=True,
                env=env_n,
                check=True,
            )
            mcp_lines = [json.loads(ln) for ln in mcp_proc.stdout.strip().splitlines() if ln.strip()]
            self.assertIn("NOTIFIED_DONE", mcp_lines[1]["result"]["content"][0]["text"])
            self.assertIn("NOTIFIED_INPUT", mcp_lines[2]["result"]["content"][0]["text"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_18_claude_internal_ipc_monitoring_and_visualization(self) -> None:
        # Build synthetic ~/.claude/sessions and ~/.claude/projects layout
        sess_dir = self.home / "fake_claude_sessions"
        proj_dir = self.home / "fake_claude_projects" / "demo-project"
        sess_dir.mkdir(parents=True)
        proj_dir.mkdir(parents=True)

        (sess_dir / "9001.json").write_text(
            json.dumps(
                {
                    "pid": 9001,
                    "sessionId": "11111111-aaaa-bbbb-cccc-000000000001",
                    "name": "cl-frontend",
                    "cwd": "/workspace/app",
                    "messagingSocketPath": "/run/user/1000/cc-socks/9001",
                    "status": "active",
                }
            ),
            encoding="utf-8",
        )
        (sess_dir / "9002.json").write_text(
            json.dumps(
                {
                    "pid": 9002,
                    "sessionId": "22222222-aaaa-bbbb-cccc-000000000002",
                    "name": "cl-backend",
                    "cwd": "/workspace/app",
                    "messagingSocketPath": "/run/user/1000/cc-socks/9002",
                    "status": "active",
                }
            ),
            encoding="utf-8",
        )

        # Sender transcript: 1 cross-session SendMessage by UDS socket + 1 internal subagent SendMessage (must be skipped)
        (proj_dir / "11111111-aaaa-bbbb-cccc-000000000001.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "assistant",
                            "sessionId": "11111111-aaaa-bbbb-cccc-000000000001",
                            "cwd": "/workspace/app",
                            "timestamp": "2026-12-21T15:00:00.000Z",
                            "message": {
                                "content": [
                                    {
                                        "type": "tool_use",
                                        "name": "SendMessage",
                                        "input": {
                                            "to": "uds:/run/user/1000/cc-socks/9002",
                                            "recipient_kind": "session",
                                            "summary": "Verify v2 auth endpoint schema",
                                            "message": "Please confirm /api/v2/auth returns token_ttl_s.",
                                        },
                                    },
                                    {
                                        "type": "tool_use",
                                        "name": "SendMessage",
                                        "input": {
                                            "to": "a1d4069c7b860527c",
                                            "recipient_kind": "agent",
                                            "summary": "Internal subagent note",
                                            "message": "Should be ignored as subagent traffic.",
                                        },
                                    },
                                ]
                            },
                        }
                    )
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        # Receiver transcript: matching inbound peer queued_command (deduplicated) + reply back to cl-frontend
        (proj_dir / "22222222-aaaa-bbbb-cccc-000000000002.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "type": "attachment",
                            "sessionId": "22222222-aaaa-bbbb-cccc-000000000002",
                            "cwd": "/workspace/app",
                            "timestamp": "2026-12-21T15:00:01.000Z",
                            "attachment": {
                                "type": "queued_command",
                                "timestamp": "2026-12-21T15:00:01.000Z",
                                "origin": {
                                    "kind": "peer",
                                    "from": "uds:/run/user/1000/cc-socks/9001",
                                    "verifiedPeerPid": 9001,
                                    "name": "cl-frontend",
                                    "msg_id": "ipc-msg-001",
                                    "body": "Please confirm /api/v2/auth returns token_ttl_s.",
                                },
                            },
                        }
                    ),
                    json.dumps(
                        {
                            "type": "assistant",
                            "sessionId": "22222222-aaaa-bbbb-cccc-000000000002",
                            "cwd": "/workspace/app",
                            "timestamp": "2026-12-21T15:00:25.000Z",
                            "message": {
                                "content": [
                                    {
                                        "type": "tool_use",
                                        "name": "SendMessage",
                                        "input": {
                                            "to": "cl-frontend",
                                            "recipient_kind": "name",
                                            "summary": "Confirmed token_ttl_s is int seconds",
                                            "message": "Confirmed: /api/v2/auth returns token_ttl_s as integer seconds.",
                                        },
                                    }
                                ]
                            },
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        ipc_msgs, ipc_peers = discover_claude_ipc_messages(
            peers=[],
            discovered=[],
            sessions_dir=sess_dir,
            projects_dir=proj_dir.parent,
        )
        # Exactly 2 session-to-session messages (outbound+inbound deduplicated; internal subagent skipped)
        self.assertEqual(len(ipc_msgs), 2)
        self.assertEqual({p["peer_id"] for p in ipc_peers}, {"cl-frontend", "cl-backend"})
        self.assertTrue(all(m["kind"] == "CLAUDE_IPC" for m in ipc_msgs))
        self.assertTrue(all(m["source"] == "claude_ipc" for m in ipc_msgs))

        # Ordered newest first: reply (cl-backend -> cl-frontend), then request (cl-frontend -> cl-backend)
        self.assertEqual((ipc_msgs[0]["from_peer"], ipc_msgs[0]["to_peer"]), ("cl-backend", "cl-frontend"))
        self.assertIn("token_ttl_s", ipc_msgs[0]["summary"])
        self.assertEqual((ipc_msgs[1]["from_peer"], ipc_msgs[1]["to_peer"]), ("cl-frontend", "cl-backend"))
        self.assertEqual(ipc_msgs[1]["summary"], "Verify v2 auth endpoint schema")

        # Feeds cleanly into build_initiator_groups -> 2 separate Claude initiator groups with bidirectional crossRefs!
        groups = build_initiator_groups(ipc_peers, [], ipc_msgs, {}, {})
        by_init = {g["initiator"]: g for g in groups}
        self.assertEqual(set(by_init.keys()), {"cl-frontend", "cl-backend"})
        self.assertEqual(by_init["cl-frontend"]["crossRefs"][0]["peer_id"], "cl-backend")
        self.assertEqual(by_init["cl-frontend"]["crossRefs"][0]["dir"], "both")

        # UI contains CLAUDE_IPC styling and valid JS syntax
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "sec")
        self.assertIn("CLAUDE_IPC: '#b98462'", html)
        self.assertIn("badge-claude-ipc", html)

    def test_19_flow_pair_req_resp_and_single_caller_arrow(self) -> None:
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "sec")
        self.assertIn('id="pairReqRespChk"', html)
        self.assertIn("function setFlowPairReqResp(", html)
        self.assertNotIn("marker-start=", html)

        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            harness = (
                "const els = {};\n"
                "function mkEl() { return {addEventListener:()=>{}, style:{}, classList:{add:()=>{},remove:()=>{},toggle:()=>{},contains:()=>false}, setAttribute:()=>{}, getAttribute:()=>'', querySelectorAll:()=>[], innerHTML:'', textContent:'', value:'', clientWidth:900, checked:false}; }\n"
                "global.window = {addEventListener:()=>{}, innerHeight:900};\n"
                "global.document = {addEventListener:()=>{}, querySelectorAll:()=>[], getElementById:(id)=>(els[id]||(els[id]=mkEl())), documentElement:{style:{setProperty:()=>{},getPropertyValue:()=>''}}, body:{style:{}}};\n"
                "global.fetch = () => Promise.resolve({json:()=>Promise.resolve({ok:false})});\n"
                "global.setInterval = () => 0;\n"
                + script_body
                + """
const now = Date.now() / 1000;
STATE = {
  initiator_aliases: {},
  initiator_groups: [
    {
      id: 'tree-0', initiator: 'cl-a', isInitiatorTree: true, workspace: '/ws', wsShort: 'ws',
      members: [{peer_id:'cl-a', vendor:'claude', is_initiator:true, children:[], subagents:[]}],
      roots: [{peer_id:'cl-a', vendor:'claude', is_initiator:true, children:[], subagents:[]}],
      tasks: [], totalSubagents: 0, crossRefs: []
    },
    {
      id: 'tree-1', initiator: 'cl-b', isInitiatorTree: true, workspace: '/ws', wsShort: 'ws',
      members: [{peer_id:'cl-b', vendor:'claude', is_initiator:true, children:[], subagents:[]}],
      roots: [{peer_id:'cl-b', vendor:'claude', is_initiator:true, children:[], subagents:[]}],
      tasks: [], totalSubagents: 0, crossRefs: []
    }
  ],
  peers: [
    {peer_id:'cl-a', vendor:'claude', status:'active', last_seen_at: now},
    {peer_id:'cl-b', vendor:'claude', status:'active', last_seen_at: now}
  ],
  tasks: [],
  workers: [],
  messages: [
    {msg_id:1, task_id:'-', from_peer:'cl-a', to_peer:'cl-b', kind:'CLAUDE_IPC', summary:'Req 1', wire_text:'KIND:CLAUDE_IPC', created_at: now - 40},
    {msg_id:2, task_id:'-', from_peer:'cl-b', to_peer:'cl-a', kind:'CLAUDE_IPC', summary:'Resp 1', wire_text:'KIND:CLAUDE_IPC', created_at: now - 35},
    {msg_id:3, task_id:'-', from_peer:'cl-a', to_peer:'cl-b', kind:'CLAUDE_IPC', summary:'Req 2', wire_text:'KIND:CLAUDE_IPC', created_at: now - 20},
    {msg_id:4, task_id:'-', from_peer:'cl-b', to_peer:'cl-a', kind:'CLAUDE_IPC', summary:'Resp 2', wire_text:'KIND:CLAUDE_IPC', created_at: now - 15}
  ],
  agent_activities: {}
};

VIEW_MODE = 'flowchart';
// 1. Aggregate ALL -> 1 edge from caller (cl-a) to callee (cl-b), 0 marker-start arrowheads
setFlowAggregateEdges(true);
const aggEdges = Array.from(LAST_FLOW_EDGE_MAP.values());
const aggSvg = document.getElementById('flowSvgContainer').innerHTML;

// 2. Pair req+resp -> 2 separate paths (Req1+Resp1 and Req2+Resp2), each from caller cl-a -> cl-b with 1 arrowhead
setFlowPairReqResp(true);
const pairEdges = Array.from(LAST_FLOW_EDGE_MAP.values());
const pairSvg = document.getElementById('flowSvgContainer').innerHTML;

// 3. Unaggregated -> 4 separate paths
setFlowPairReqResp(false);
const rawEdges = Array.from(LAST_FLOW_EDGE_MAP.values());

// 4. Full Aggregate with BOTH outgoing (cl-a->cl-b) AND incoming non-response (cl-b->cl-a) initiations -> 2 separate directed aggregates!
STATE.messages.push(
  {msg_id:5, task_id:'T-900', from_peer:'cl-b', to_peer:'cl-a', kind:'DISPATCH', summary:'B calls A', wire_text:'KIND:DISPATCH', created_at: now - 10},
  {msg_id:6, task_id:'T-900', from_peer:'cl-a', to_peer:'cl-b', kind:'VERDICT', summary:'A replies to B', wire_text:'KIND:VERDICT', created_at: now - 5}
);
setFlowAggregateEdges(true);
const biAggEdges = Array.from(LAST_FLOW_EDGE_MAP.values());

console.log(JSON.stringify({
  aggCount: aggEdges.length,
  aggFromTo: aggEdges.map(e => `${e.from}->${e.to}(${e.count})`),
  aggHasMarkerStart: aggSvg.includes('marker-start='),
  aggHasMarkerEnd: aggSvg.includes('marker-end='),
  pairCount: pairEdges.length,
  pairFromTo: pairEdges.map(e => `${e.from}->${e.to}(${e.count})`),
  pairHasMarkerStart: pairSvg.includes('marker-start='),
  pairHasMarkerEnd: pairSvg.includes('marker-end='),
  rawCount: rawEdges.length,
  biAggCount: biAggEdges.length,
  biAggFromTo: biAggEdges.map(e => `${e.from}->${e.to}(${e.count})`).sort()
}));
"""
            )
            js_file = self.home / "flow_pair_harness.js"
            js_file.write_text(harness, encoding="utf-8")
            run = subprocess.run([node_bin, str(js_file)], capture_output=True, text=True, check=True)
            out = json.loads(run.stdout.strip().splitlines()[-1])

            self.assertEqual(out["aggCount"], 1)
            self.assertEqual(out["aggFromTo"], ["cl-a->cl-b(4)"])
            self.assertFalse(out["aggHasMarkerStart"])
            self.assertTrue(out["aggHasMarkerEnd"])

            self.assertEqual(out["pairCount"], 2)
            self.assertEqual(out["pairFromTo"], ["cl-a->cl-b(2)", "cl-a->cl-b(2)"])
            self.assertFalse(out["pairHasMarkerStart"])
            self.assertTrue(out["pairHasMarkerEnd"])

            self.assertEqual(out["rawCount"], 4)
            self.assertEqual(out["biAggCount"], 2)
            self.assertEqual(out["biAggFromTo"], ["cl-a->cl-b(4)", "cl-b->cl-a(2)"])

    def test_20_timeline_axis_span_buttons_and_calendar_start(self) -> None:
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "sec")
        self.assertIn('id="axisSpanBtnFull"', html)
        self.assertIn('id="axisSpanBtn7d"', html)
        self.assertIn('id="axisSpanBtn3d"', html)
        self.assertIn('id="axisSpanBtn1d"', html)
        self.assertIn('id="flowStartDateInput"', html)
        self.assertIn("DEFAULT_AXIS_SPAN_MODE = '3d'", html)

        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            harness = (
                "const els = {};\n"
                "function mkEl() { return {addEventListener:()=>{}, style:{}, classList:{add:()=>{},remove:()=>{},toggle:()=>{},contains:()=>false}, setAttribute:()=>{}, getAttribute:()=>'', querySelectorAll:()=>[], innerHTML:'', textContent:'', value:'', clientWidth:640}; }\n"
                "global.window = {addEventListener:()=>{}, innerHeight:900};\n"
                "global.document = {addEventListener:()=>{}, activeElement:null, querySelectorAll:()=>[], getElementById:(id)=>(els[id]||(els[id]=mkEl())), documentElement:{style:{setProperty:()=>{},getPropertyValue:()=>''}}, body:{style:{}}};\n"
                "global.fetch = () => Promise.resolve({json:()=>Promise.resolve({ok:false})});\n"
                "global.setInterval = () => 0;\n"
                + script_body
                + """
const now = Date.now() / 1000;
const data = {
  initiator_aliases: {},
  peers: [],
  tasks: [],
  messages: [
    {msg_id:1, from_peer:'cl-a', to_peer:'cl-b', kind:'HANDOFF', created_at: now - 10 * 86400},
    {msg_id:2, from_peer:'cl-a', to_peer:'cl-b', kind:'HANDOFF', created_at: now - 2 * 3600}
  ],
  agent_activities: {}
};

const defMode = FLOW_TIME_FILTER.axisSpanMode;
const win3d = computeTimeBoundsAndWindow(data);
const span3dDays = Math.round((win3d.axisMaxTs - win3d.axisMinTs) / 86400);

setFlowAxisSpan('7d');
const win7d = computeTimeBoundsAndWindow(data);
const span7dDays = Math.round((win7d.axisMaxTs - win7d.axisMinTs) / 86400);

setFlowAxisSpan('1d');
const win1d = computeTimeBoundsAndWindow(data);
const span1dDays = Math.round((win1d.axisMaxTs - win1d.axisMinTs) / 86400);

setFlowAxisSpan('full');
const winFull = computeTimeBoundsAndWindow(data);
const spanFullDays = Math.round((winFull.axisMaxTs - winFull.axisMinTs) / 86400);

// Calendar start date picker sets custom start timestamp & expands axisMinTs if earlier than 1d stripe
setFlowAxisSpan('1d');
const fiveDaysAgo = new Date((now - 5 * 86400) * 1000);
const pad2 = n => String(n).padStart(2, '0');
const calStr = `${fiveDaysAgo.getFullYear()}-${pad2(fiveDaysAgo.getMonth()+1)}-${pad2(fiveDaysAgo.getDate())}T${pad2(fiveDaysAgo.getHours())}:${pad2(fiveDaysAgo.getMinutes())}`;
onFlowStartDateChange(calStr);
const winCal = computeTimeBoundsAndWindow(data);

console.log(JSON.stringify({
  defMode, span3dDays, span7dDays, span1dDays, spanFullDays,
  calPreset: FLOW_TIME_FILTER.preset,
  calExpandedAxis: (winCal.axisMaxTs - winCal.axisMinTs) >= 4.5 * 86400,
  calEffFromMatches: Math.abs(winCal.effFrom - FLOW_TIME_FILTER.fromTs) < 2
}));
"""
            )
            js_file = self.home / "timeline_span_harness.js"
            js_file.write_text(harness, encoding="utf-8")
            run = subprocess.run([node_bin, str(js_file)], capture_output=True, text=True, check=True)
            out = json.loads(run.stdout.strip().splitlines()[-1])

            self.assertEqual(out["defMode"], "3d")
            self.assertEqual(out["span3dDays"], 3)
            self.assertEqual(out["span7dDays"], 7)
            self.assertEqual(out["span1dDays"], 1)
            self.assertEqual(out["spanFullDays"], 10)
            self.assertEqual(out["calPreset"], "custom")
            self.assertTrue(out["calExpandedAxis"])
            self.assertTrue(out["calEffFromMatches"])

    def test_21_mid_turn_hooks_live_window_autoconnect_status_and_interrupt(self) -> None:
        from agent_desk.server import local_http_json

        info = ensure_service(self.home, preferred_port=18885)
        url = info["url"]

        # 1. Limit 2 eliminated: Open Antigravity Desktop chat auto-connects on hook-check without manual `desk adopt`
        live_agy_payload = json.dumps(
            {
                "conversationId": "f47ac10b-live-window",
                "hookEventName": "PreInvocation",
                "invocationNum": 0,
                "workspacePaths": [str(self.home)],
                "transcriptPath": str(self.home / ".gemini/antigravity/brain/f47ac10b-live-window/.system_generated/logs/transcript.jsonl"),
                "modelName": "gemini-4-neon",
            }
        )
        hk0 = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=live_agy_payload,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertEqual(hk0.stdout.strip(), "{}")

        win_res = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "--json", "windows"],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        wins = json.loads(win_res.stdout)
        agy_win = next(w for w in wins if w["peer_id"] == "agy-f47ac10b")
        self.assertTrue(agy_win["connected"])
        self.assertEqual(agy_win["window_kind"], "live_window")
        self.assertEqual(agy_win["status"], "running")

        # Direct delegation to `@agy-f47ac10b` routes to live window inbox without spawning headless process
        del_live = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "--json",
                "delegate",
                "--as",
                "cl-lead",
                "--to",
                "@agy-f47ac10b",
                "--kind",
                "critique",
                "--title",
                "Check WAL lock ordering",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        del_obj = json.loads(del_live.stdout)
        self.assertEqual(del_obj["mode"], "peer_inbox")
        live_tid = del_obj["task"]["task_id"]

        # 2. Limit 1 eliminated: Mid-turn PreInvocation (invocationNum=3) delivers DISPATCH + STATUS_REQ while working!
        ask_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "--json",
                "ask-status",
                "--as",
                "cl-lead",
                "--to",
                "@agy-f47ac10b",
                "--task",
                live_tid,
                "--msg",
                "How far along on WAL check?",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        ask_obj = json.loads(ask_res.stdout)
        self.assertTrue(ask_obj["ok"])
        self.assertEqual(ask_obj["snapshot"]["window_kind"], "live_window")

        mid_turn_agy = json.dumps(
            {
                "conversationId": "f47ac10b-live-window",
                "hookEventName": "PreInvocation",
                "invocationNum": 3,
                "workspacePaths": [str(self.home)],
            }
        )
        hk_mid = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=mid_turn_agy,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        hk_mid_out = json.loads(hk_mid.stdout)
        self.assertIn("injectSteps", hk_mid_out)
        mid_txt = json.dumps(hk_mid_out)
        self.assertIn("AGENT-DESK MID-TURN STATUS QUESTION", mid_txt)
        self.assertIn("How far along on WAL check?", mid_txt)
        self.assertIn("status-reply", mid_txt)

        # Agent sends mid-turn `desk status-reply`
        sr_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "status-reply",
                "--as",
                "agy-f47ac10b",
                "--to",
                "@cl-lead",
                "--task",
                live_tid,
                "--msg",
                "75% done; verified store.py#L740, 0 blockers",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertIn("STATUS_REPLIED", sr_res.stdout)

        # Claude Code mid-turn `PostToolUse` hook receives the STATUS_REPLY immediately!
        claude_post_tool = json.dumps(
            {
                "session_id": "c1a0de99-live-term",
                "hook_event_name": "PostToolUse",
                "cwd": str(self.home),
            }
        )
        local_http_json(
            url,
            "POST",
            "/api/peers/register",
            payload={"peer_id": "cl-lead", "vendor": "claude", "session_id": "c1a0de99-live-term", "transport": "cli"},
        )
        hk_cl = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=claude_post_tool,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        cl_out = json.loads(hk_cl.stdout)
        self.assertEqual(cl_out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("75% done; verified store.py#L740", cl_out["hookSpecificOutput"]["additionalContext"])

        # 3. Mid-turn STEER interrupt cancels pending outdated PreToolUse call immediately
        subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "interrupt",
                "--as",
                "cl-lead",
                "--to",
                "@agy-f47ac10b",
                "--mode",
                "steer",
                "--task",
                live_tid,
                "--msg",
                "Skip read benchmark; check write fence overflow instead",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        pre_tool_payload = json.dumps(
            {
                "conversationId": "f47ac10b-live-window",
                "hookEventName": "PreToolUse",
                "cwd": str(self.home),
                "toolCall": {"name": "run_command", "args": {"CommandLine": "python bench_reads.py"}},
            }
        )
        gd_steer = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-guard"],
            input=pre_tool_payload,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        gd_steer_obj = json.loads(gd_steer.stdout)
        self.assertEqual(gd_steer_obj["decision"], "deny")
        self.assertIn("URGENT STEER INTERRUPT", gd_steer_obj["reason"])
        self.assertIn("check write fence overflow instead", gd_steer_obj["reason"])

        # Next tool call after consuming steer is allowed normally
        gd_after = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-guard"],
            input=pre_tool_payload,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertEqual(json.loads(gd_after.stdout)["decision"], "allow")

        # 4. Mid-turn ABORT interrupt denies in-flight parallel PreToolUse AND terminates turn in PreInvocation!
        subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "interrupt",
                "--as",
                "cl-lead",
                "--to",
                "@agy-f47ac10b",
                "--mode",
                "abort",
                "--task",
                live_tid,
                "--msg",
                "Stop immediately; PR closed",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        gd_abort = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-guard"],
            input=pre_tool_payload,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertEqual(json.loads(gd_abort.stdout)["decision"], "deny")

        hk_term = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=mid_turn_agy,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        term_obj = json.loads(hk_term.stdout)
        self.assertEqual(term_obj.get("terminationBehavior"), "terminate")
        self.assertIn("Stop immediately; PR closed", json.dumps(term_obj))

        # 5. Headless running worker process tree is killed cleanly by `desk interrupt --mode abort`
        del_bg = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "--json",
                "delegate",
                "--as",
                "cl-lead",
                "--to",
                "custom",
                "--kind",
                "research",
                "--title",
                "Long background scan",
                "--custom-cmd",
                "@python import time; time.sleep(30)",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        bg_obj = json.loads(del_bg.stdout)
        bg_peer = bg_obj["worker"]["peer_id"]
        bg_tid = bg_obj["task"]["task_id"]
        time.sleep(0.45)

        kill_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "--json",
                "interrupt",
                "--as",
                "cl-lead",
                "--to",
                f"@{bg_peer}",
                "--mode",
                "abort",
                "--task",
                bg_tid,
                "--msg",
                "Abort long scan",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        kill_obj = json.loads(kill_res.stdout)
        self.assertEqual(kill_obj["delivery"], "killed_worker")
        self.assertEqual(len(kill_obj["stopped_workers"]), 1)
        self.assertEqual(kill_obj["stopped_workers"][0]["status"], "interrupted")

        st_after = local_http_json(url, "GET", "/api/state?msg_limit=10")
        bg_task = next(t for t in st_after["tasks"] if t["task_id"] == bg_tid)
        self.assertEqual(bg_task["status"], "blocked")
        self.assertIn("INTERRUPTED: Abort long scan", bg_task["verdict"])

    def test_22_ui_status_and_interrupt_controls_and_graphs(self) -> None:
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "ui-test-secret")
        self.assertIn('id="smAskStatusBtn"', html)
        self.assertIn('id="smSteerBtn"', html)
        self.assertIn('id="smAbortBtn"', html)
        self.assertIn("askAgentStatusFromTranscript", html)
        self.assertIn("interruptAgentFromTranscript", html)
        self.assertIn("badge-live-win", html)

        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            harness = (
                "const els = {};\n"
                "const calls = [];\n"
                "function mkClassList() {\n"
                "  const s = new Set();\n"
                "  return { add:(c)=>s.add(c), remove:(c)=>s.delete(c), toggle:(c,f)=>{ if(f===undefined){s.has(c)?s.delete(c):s.add(c);} else {f?s.add(c):s.delete(c);} }, contains:(c)=>s.has(c) };\n"
                "}\n"
                "function mkEl(id) { return {id, addEventListener:()=>{}, style:{}, classList:mkClassList(), setAttribute:()=>{}, getAttribute:()=>'', querySelectorAll:()=>[], focus:()=>{}, innerHTML:'', textContent:'', value: id==='smPromptMode'?'auto':(id==='smPromptPerm'?'default':''), clientWidth:840, scrollHeight:32}; }\n"
                "global.window = {addEventListener:()=>{}, innerHeight:900};\n"
                "global.document = {addEventListener:()=>{}, querySelectorAll:()=>[], getElementById:(id)=>(els[id]||(els[id]=mkEl(id))), documentElement:{style:{setProperty:()=>{},getPropertyValue:()=>''}}, body:{style:{}}};\n"
                "global.fetch = (u, opts) => {\n"
                "  calls.push({u, opts});\n"
                "  if (String(u).startsWith('/api/session/inspect')) {\n"
                "    return Promise.resolve({json:()=>Promise.resolve({ok:true, detail:{peer_id:'agy-live', vendor:'antigravity', recommended_delivery:'inbox', is_running:true, final_response:'Working...', recent_turns:[]}})});\n"
                "  }\n"
                "  if (u === '/api/session/ask-status') {\n"
                "    return Promise.resolve({json:()=>Promise.resolve({ok:true, peer_id:'agy-live', message:{msg_id:77}, snapshot:{window_kind:'live_window', status:'running', current_action:'edit_file (live)', total_tokens:12400, cache_hit_pct:88.5}})});\n"
                "  }\n"
                "  if (u === '/api/session/interrupt') {\n"
                "    const b = JSON.parse(opts.body);\n"
                "    return Promise.resolve({json:()=>Promise.resolve({ok:true, peer_id:'agy-live', mode:b.mode, delivery:'mid_turn_hook', stopped_workers:[], message:{msg_id:78}})});\n"
                "  }\n"
                "  return Promise.resolve({json:()=>Promise.resolve({ok:false})});\n"
                "};\n"
                "global.setInterval = () => 0;\n"
                + script_body
                + """
(async () => {
  const now = Date.now() / 1000;
  STATE = {
    initiator_aliases: {},
    peers: [
      {peer_id:'agy-live', vendor:'antigravity', role:'lead', transport:'live-hook', session_id:'81a7e3a9', cwd:'/ws/a', status:'running', last_seen_at: now - 5},
      {peer_id:'cl-worker', vendor:'claude', role:'hole_hunt', transport:'headless', session_id:'c111', cwd:'/ws/a', status:'running', last_seen_at: now - 4}
    ],
    tasks: [
      {task_id:'T-020', kind:'hole_hunt', title:'Audit fences', creator_peer:'agy-live', assignee_peer:'cl-worker', status:'running', created_at: now - 40, updated_at: now - 10}
    ],
    workers: [],
    gates: [],
    leases: [],
    agent_activities: {
      'agy-live': {peer_id:'agy-live', window_kind:'live_window', current_action:'edit_file (live)', total_tokens:12400, cache_hit_pct:88.5, steps:[]},
      'cl-worker': {peer_id:'cl-worker', window_kind:'headless_worker', current_action:'rg: fence', total_tokens:4200, cache_hit_pct:70.0, steps:[]}
    },
    messages: [
      {msg_id:3, task_id:'T-020', from_peer:'agy-live', to_peer:'cl-worker', kind:'INTERRUPT', check_badge:'interrupt:steer', summary:'Focus on Windows locking', wire_text:'KIND:INTERRUPT | MSG:Focus on Windows locking', est_tokens:11, created_at: now - 8},
      {msg_id:2, task_id:'T-020', from_peer:'cl-worker', to_peer:'agy-live', kind:'STATUS_REPLY', summary:'50% done scanning store.py', wire_text:'KIND:STATUS_REPLY | MSG:50% done scanning store.py', est_tokens:10, created_at: now - 15},
      {msg_id:1, task_id:'T-020', from_peer:'agy-live', to_peer:'cl-worker', kind:'STATUS_REQ', summary:'Progress?', wire_text:'KIND:STATUS_REQ | MSG:Progress?', est_tokens:8, created_at: now - 20}
    ]
  };

  renderSessions(STATE);
  const sessionsHtml = document.getElementById('sessionsList').innerHTML;

  FLOW_AGGREGATE_EDGES = false;
  FLOW_PAIR_REQ_RESP = false;
  VIEW_MODE = 'flowchart';
  renderFlowchartAndSequence(STATE);
  const flowSvg = document.getElementById('flowSvgContainer').innerHTML;

  VIEW_MODE = 'sequence';
  renderSequenceDiagram(STATE);
  const seqSvg = document.getElementById('seqDiagramSvgContainer').innerHTML;

  await openSessionModal('81a7e3a9', 'antigravity', 0, '', '@agy-live', 'agy-live', '/ws/a');
  await askAgentStatusFromTranscript();
  const bodyAfterAsk = document.getElementById('smBody').innerHTML;

  document.getElementById('smPromptInput').value = 'Switch to CreateToolhelp32Snapshot';
  await interruptAgentFromTranscript('steer');
  await interruptAgentFromTranscript('abort');

  const askCall = calls.find(c => c.u === '/api/session/ask-status');
  const intCalls = calls.filter(c => c.u === '/api/session/interrupt').map(c => JSON.parse(c.opts.body));

  console.log(JSON.stringify({
    hasLiveBadge: sessionsHtml.includes('badge-live-win') && sessionsHtml.includes('>LIVE<'),
    flowHasStatusCyan: flowSvg.includes('#5bc0de'),
    flowHasInterruptRed: flowSvg.includes('#f07178'),
    seqHasStatusAndInt: seqSvg.includes('STATUS_REQ') && seqSvg.includes('STATUS_REPLY') && seqSvg.includes('INTERRUPT'),
    snapBannerRendered: bodyAfterAsk.includes('LIVE STATUS @agy-live') && bodyAfterAsk.includes('edit_file (live)'),
    askedOk: Boolean(askCall),
    intModes: intCalls.map(x => x.mode),
    steerReason: intCalls[0] ? intCalls[0].reason : ''
  }));
})();
"""
            )
            js_file = self.home / "status_interrupt_ui_harness.js"
            js_file.write_text(harness, encoding="utf-8")
            run = subprocess.run([node_bin, str(js_file)], capture_output=True, text=True, check=True)
            out = json.loads(run.stdout.strip().splitlines()[-1])

            self.assertTrue(out["hasLiveBadge"])
            self.assertTrue(out["flowHasStatusCyan"])
            self.assertTrue(out["flowHasInterruptRed"])
            self.assertTrue(out["seqHasStatusAndInt"])
            self.assertTrue(out["snapBannerRendered"])
            self.assertTrue(out["askedOk"])
            self.assertEqual(out["intModes"], ["steer", "abort"])
            self.assertEqual(out["steerReason"], "Switch to CreateToolhelp32Snapshot")

    def test_23_add_context_to_previous_message_mid_turn_wake_idle_and_ui(self) -> None:
        from agent_desk.server import local_http_json

        info = ensure_service(self.home, preferred_port=18895)
        url = info["url"]

        # 1. Auto-connect a live Antigravity window & send initial delegated task/message
        init_hk = json.dumps(
            {
                "conversationId": "c77a1122-live-ctx",
                "hookEventName": "PreInvocation",
                "invocationNum": 0,
                "workspacePaths": [str(self.home)],
            }
        )
        subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=init_hk,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        del_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "--json",
                "delegate",
                "--as",
                "cl-lead",
                "--to",
                "@agy-c77a1122",
                "--kind",
                "code_review",
                "--title",
                "Audit parser edge cases",
                "--ptr",
                "parser.py#L1-60",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        tid = json.loads(del_res.stdout)["task"]["task_id"]

        # Consume initial DISPATCH on invocationNum=0
        subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=init_hk,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )

        # 2. Initiator appends additional context + extra pointer to the previous message (`desk add-context`)
        ctx_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "--json",
                "add-context",
                "--as",
                "cl-lead",
                "--to",
                "@agy-c77a1122",
                "--ptr",
                "win_paths.py#L10-45",
                "--msg",
                "Also preserve Windows UNC backslash prefixes",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        ctx_obj = json.loads(ctx_res.stdout)
        self.assertTrue(ctx_obj["ok"])
        self.assertEqual(ctx_obj["task_id"], tid)
        self.assertGreater(ctx_obj["prev_msg_id"], 0)
        self.assertEqual(ctx_obj["delivery"], "mid_turn_hook")
        self.assertIn("win_paths.py#L10-45", json.loads(ctx_obj["task"]["input_ptrs_json"]))
        t_meta = json.loads(ctx_obj["task"]["meta_json"])
        self.assertEqual(t_meta["added_context"][0]["text"], "Also preserve Windows UNC backslash prefixes")

        # 3. Crucial distinction vs Steer Interrupt: PreToolUse (`hook-guard`) is NOT canceled by `KIND:CONTEXT`!
        pre_tool = json.dumps(
            {
                "conversationId": "c77a1122-live-ctx",
                "hookEventName": "PreToolUse",
                "cwd": str(self.home),
                "toolCall": {"name": "read_file", "args": {"Path": "parser.py"}},
            }
        )
        gd = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-guard"],
            input=pre_tool,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertEqual(json.loads(gd.stdout)["decision"], "allow")

        # 4. Next mid-turn PreInvocation (`invocationNum=2`) delivers `[AGENT-DESK ADDITIONAL CONTEXT ...]`
        mid_hk = json.dumps(
            {
                "conversationId": "c77a1122-live-ctx",
                "hookEventName": "PreInvocation",
                "invocationNum": 2,
                "workspacePaths": [str(self.home)],
            }
        )
        hk_ctx = subprocess.run(
            [sys.executable, str(DESK_PY), "--home", str(self.home), "hook-check"],
            input=mid_hk,
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        hk_ctx_str = hk_ctx.stdout
        self.assertIn("AGENT-DESK ADDITIONAL CONTEXT for @agy-c77a1122", hk_ctx_str)
        self.assertIn("Also preserve Windows UNC backslash prefixes", hk_ctx_str)
        self.assertIn("win_paths.py#L10-45", hk_ctx_str)

        # 5. `--wake-if-idle` on an already-finished custom worker runs a follow-up turn incorporating added context
        w_init = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "--json",
                "delegate",
                "--as",
                "cl-lead",
                "--to",
                "custom",
                "--kind",
                "research",
                "--title",
                "Initial pass",
                "--custom-cmd",
                "@python print('VERDICT: Initial pass complete')",
                "--wait",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        w_tid = json.loads(w_init.stdout)["task_id"]
        st_mid = local_http_json(url, "GET", "/api/state?msg_limit=10")
        w_peer = next(t["assignee_peer"] for t in st_mid["tasks"] if t["task_id"] == w_tid)

        wake_res = subprocess.run(
            [
                sys.executable,
                str(DESK_PY),
                "--home",
                str(self.home),
                "add-context",
                "--as",
                "cl-lead",
                "--to",
                f"@{w_peer}",
                "--msg",
                "Include newly discovered fallback flag",
                "--wake-if-idle",
                "--wait",
            ],
            capture_output=True,
            text=True,
            env=self.env,
            check=True,
        )
        self.assertIn(w_tid, wake_res.stdout)
        self.assertIn("Initial pass complete", wake_res.stdout)

        # 6. UI `+ Context` button & `#b48ead` CONTEXT graph edge verification
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "ctx-ui-secret")
        self.assertIn('id="smAddContextBtn"', html)
        self.assertIn("addContextFromTranscript", html)
        self.assertIn("badge-context", html)

        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            harness = (
                "const els = {};\n"
                "const calls = [];\n"
                "function mkClassList() {\n"
                "  const s = new Set();\n"
                "  return { add:(c)=>s.add(c), remove:(c)=>s.delete(c), toggle:(c,f)=>{ if(f===undefined){s.has(c)?s.delete(c):s.add(c);} else {f?s.add(c):s.delete(c);} }, contains:(c)=>s.has(c) };\n"
                "}\n"
                "function mkEl(id) { return {id, addEventListener:()=>{}, style:{}, classList:mkClassList(), setAttribute:()=>{}, getAttribute:()=>'', querySelectorAll:()=>[], focus:()=>{}, innerHTML:'', textContent:'', value: id==='smPromptMode'?'auto':(id==='smPromptPerm'?'default':''), clientWidth:840, scrollHeight:32}; }\n"
                "global.window = {addEventListener:()=>{}, innerHeight:900};\n"
                "global.document = {addEventListener:()=>{}, querySelectorAll:()=>[], getElementById:(id)=>(els[id]||(els[id]=mkEl(id))), documentElement:{style:{setProperty:()=>{},getPropertyValue:()=>''}}, body:{style:{}}};\n"
                "global.fetch = (u, opts) => {\n"
                "  calls.push({u, opts});\n"
                "  if (String(u).startsWith('/api/session/inspect')) {\n"
                "    return Promise.resolve({json:()=>Promise.resolve({ok:true, detail:{peer_id:'agy-live', vendor:'antigravity', recommended_delivery:'inbox', is_running:true, final_response:'Working...', recent_turns:[{role:'user', text:'Also check UTF-8 BOM', kind:'CONTEXT', via_desk:true}]}})});\n"
                "  }\n"
                "  if (u === '/api/session/add-context') {\n"
                "    return Promise.resolve({json:()=>Promise.resolve({ok:true, peer_id:'agy-live', task_id:'T-020', prev_msg_id:12, delivery:'mid_turn_hook', message:{msg_id:81}})});\n"
                "  }\n"
                "  return Promise.resolve({json:()=>Promise.resolve({ok:false})});\n"
                "};\n"
                "global.setInterval = () => 0;\n"
                + script_body
                + """
(async () => {
  const now = Date.now() / 1000;
  STATE = {
    initiator_aliases: {},
    peers: [
      {peer_id:'agy-live', vendor:'antigravity', role:'lead', transport:'live-hook', session_id:'81a7e3a9', cwd:'/ws/a', status:'running', last_seen_at: now - 5},
      {peer_id:'cl-worker', vendor:'claude', role:'hole_hunt', transport:'headless', session_id:'c111', cwd:'/ws/a', status:'running', last_seen_at: now - 4}
    ],
    tasks: [
      {task_id:'T-020', kind:'hole_hunt', title:'Audit fences', creator_peer:'agy-live', assignee_peer:'cl-worker', status:'running', created_at: now - 40, updated_at: now - 10}
    ],
    workers: [],
    gates: [],
    leases: [],
    agent_activities: {},
    messages: [
      {msg_id:2, task_id:'T-020', from_peer:'agy-live', to_peer:'cl-worker', kind:'CONTEXT', check_badge:'ctx:+msg#1', summary:'Also check UTF-8 BOM', wire_text:'KIND:CONTEXT | MSG:Also check UTF-8 BOM', est_tokens:10, created_at: now - 8},
      {msg_id:1, task_id:'T-020', from_peer:'agy-live', to_peer:'cl-worker', kind:'DISPATCH', summary:'Audit fences', wire_text:'KIND:DISPATCH | MSG:Audit fences', est_tokens:8, created_at: now - 20}
    ]
  };

  FLOW_AGGREGATE_EDGES = false;
  FLOW_PAIR_REQ_RESP = false;
  VIEW_MODE = 'flowchart';
  renderFlowchartAndSequence(STATE);
  const flowSvg = document.getElementById('flowSvgContainer').innerHTML;

  VIEW_MODE = 'sequence';
  renderSequenceDiagram(STATE);
  const seqSvg = document.getElementById('seqDiagramSvgContainer').innerHTML;

  await openSessionModal('81a7e3a9', 'antigravity', 0, '', '@agy-live', 'agy-live', '/ws/a');
  const bodyHtml = document.getElementById('smBody').innerHTML;
  document.getElementById('smPromptInput').value = 'Also check Windows junctions';
  document.getElementById('smPromptPtr').value = 'links.py#L40-70';
  await addContextFromTranscript();
  const ctxCall = calls.find(c => c.u === '/api/session/add-context');

  console.log(JSON.stringify({
    flowHasContextPurple: flowSvg.includes('#b48ead'),
    seqHasContext: seqSvg.includes('CONTEXT'),
    transcriptHasContextBadge: bodyHtml.includes('+ CONTEXT'),
    postedCtx: ctxCall ? JSON.parse(ctxCall.opts.body) : null,
    inputCleared: document.getElementById('smPromptInput').value === '' && document.getElementById('smPromptPtr').value === ''
  }));
})();
"""
            )
            js_file = self.home / "add_context_ui_harness.js"
            js_file.write_text(harness, encoding="utf-8")
            run = subprocess.run([node_bin, str(js_file)], capture_output=True, text=True, check=True)
            out = json.loads(run.stdout.strip().splitlines()[-1])

            self.assertTrue(out["flowHasContextPurple"])
            self.assertTrue(out["seqHasContext"])
            self.assertTrue(out["transcriptHasContextBadge"])
            self.assertEqual(out["postedCtx"]["context"], "Also check Windows junctions")
            self.assertEqual(out["postedCtx"]["ptr"], "links.py#L40-70")
            self.assertTrue(out["inputCleared"])

    def test_24_modern_composer_card_ghost_tab_ring_and_toolbar(self) -> None:
        html = render_dashboard_html({"port": 8795, "pid": 1234}, "composer-secret")
        self.assertIn("composer-shell", html)
        self.assertIn('id="smGhostOverlay"', html)
        self.assertIn('id="smGhostTabBtn"', html)
        self.assertIn('id="smCtxRingArc"', html)
        self.assertIn('id="smComposerModelName"', html)
        self.assertIn('id="smElapsedLbl"', html)

        import shutil
        node_bin = shutil.which("node")
        if node_bin:
            script_body = html.split("<script>", 1)[1].rsplit("</script>", 1)[0]
            harness = (
                "const els = {};\n"
                "function mkClassList() {\n"
                "  const s = new Set();\n"
                "  return { add:(c)=>s.add(c), remove:(c)=>s.delete(c), toggle:(c,f)=>{ if(f===undefined){s.has(c)?s.delete(c):s.add(c);} else {f?s.add(c):s.delete(c);} }, contains:(c)=>s.has(c) };\n"
                "}\n"
                "function mkEl(id) {\n"
                "  const attrs = {};\n"
                "  return {id, addEventListener:()=>{}, style:{}, classList:mkClassList(), setAttribute:(k,v)=>{attrs[k]=v;}, getAttribute:(k)=>(attrs[k]||''), querySelectorAll:()=>[], focus:()=>{}, setSelectionRange:()=>{}, innerHTML:'', textContent:'', value: id==='smPromptMode'?'auto':(id==='smPromptPerm'?'default':''), clientWidth:840, scrollHeight:24};\n"
                "}\n"
                "global.window = {addEventListener:()=>{}, innerHeight:900};\n"
                "global.document = {addEventListener:()=>{}, querySelectorAll:()=>[], getElementById:(id)=>(els[id]||(els[id]=mkEl(id))), documentElement:{style:{setProperty:()=>{},getPropertyValue:()=>''}}, body:{style:{}}};\n"
                "global.fetch = (u) => {\n"
                "  if (String(u).startsWith('/api/session/inspect')) {\n"
                "    return Promise.resolve({json:()=>Promise.resolve({ok:true, detail:{peer_id:'cl-mighty', vendor:'claude', main_model:'claude-opus-5-5-xhigh', total_tokens:84500, cache_hit_pct:92.5, quiet_for_s:3060, recommended_delivery:'cli', is_running:false, final_response:'Would you like me to commit and push?', recent_turns:[]}})});\n"
                "  }\n"
                "  return Promise.resolve({json:()=>Promise.resolve({ok:false})});\n"
                "};\n"
                "global.setInterval = () => 0;\n"
                + script_body
                + """
(async () => {
  const now = Date.now() / 1000;
  STATE = {
    initiator_aliases: {},
    peers: [{peer_id:'cl-mighty', vendor:'claude', role:'lead', transport:'live-hook', session_id:'49ccf12d', cwd:'/ws/app', status:'active', last_seen_at: now - 3060}],
    tasks: [], workers: [], gates: [], leases: [], agent_activities: {}, messages: []
  };

  await openSessionModal('49ccf12d', 'claude', 240, '', '@cl-mighty', 'cl-mighty', '/ws/app');
  const modelName = document.getElementById('smComposerModelName').textContent;
  const modelEffort = document.getElementById('smComposerModelEffort').textContent;
  const elapsedLbl = document.getElementById('smElapsedLbl').textContent;
  const ringDash = document.getElementById('smCtxRingArc').getAttribute('stroke-dasharray');
  const ghostVisibleBefore = !document.getElementById('smGhostOverlay').classList.contains('hidden-ghost');
  const ghostText = document.getElementById('smGhostText').textContent;
  const sendActiveBefore = document.getElementById('smPromptSendBtn').classList.contains('has-text');

  // Pressing Tab when input is empty accepts ghost suggestion, hides ghost overlay, and activates Send button!
  let prevented = false;
  onTranscriptPromptKeydown({key:'Tab', shiftKey:false, ctrlKey:false, altKey:false, metaKey:false, preventDefault:()=>{prevented=true;}});
  const valAfterTab = document.getElementById('smPromptInput').value;
  const ghostHiddenAfter = document.getElementById('smGhostOverlay').classList.contains('hidden-ghost');
  const sendActiveAfter = document.getElementById('smPromptSendBtn').classList.contains('has-text');

  // Toggle + PTR tray
  toggleComposerPtrTray();
  const ptrTrayOpen = document.getElementById('smPtrTray').classList.contains('open');

  console.log(JSON.stringify({
    modelName, modelEffort, elapsedLbl, ringDash,
    ghostVisibleBefore, ghostText, sendActiveBefore,
    prevented, valAfterTab, ghostHiddenAfter, sendActiveAfter, ptrTrayOpen
  }));
})();
"""
            )
            js_file = self.home / "modern_composer_harness.js"
            js_file.write_text(harness, encoding="utf-8")
            run = subprocess.run([node_bin, str(js_file)], capture_output=True, text=True, check=True)
            out = json.loads(run.stdout.strip().splitlines()[-1])

            self.assertEqual(out["modelName"], "Opus 5.5")
            self.assertEqual(out["modelEffort"], "Extra high")
            self.assertEqual(out["elapsedLbl"], "51m")
            self.assertTrue(bool(out["ringDash"]))
            self.assertTrue(out["ghostVisibleBefore"])
            self.assertFalse(out["sendActiveBefore"])
            self.assertTrue(out["prevented"])
            self.assertEqual(out["valAfterTab"], out["ghostText"])
            self.assertTrue(out["ghostHiddenAfter"])
            self.assertTrue(out["sendActiveAfter"])
            self.assertTrue(out["ptrTrayOpen"])


if __name__ == "__main__":
    unittest.main()

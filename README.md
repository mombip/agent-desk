# Agent Desk (`agent-desk`)

Lightweight, zero-dependency multi-agent session coordinator, cross-model review dispatcher, write-fenced file lease board, and dark monitor UI for **Claude Code**, **Antigravity**, and other coding CLIs.

## Key Capabilities

- **Auto-Started Local Service with Atomic Dir Lock**: First agent or CLI call acquires `~/.agent-desk/startup.lockdir` + `daemon.flock`, binds an available localhost port (`8795+`), and publishes `~/.agent-desk/service.json`.
- **Token-Minimized Wire Protocol (`<= 40 tokens` / `<= 300 chars`)**:
  - `KIND:<kind> | TASK:<id> | PTR:<path#L1-40> | CHECK:<badge> | MSG:<1-line summary>`
  - Rejects empty acknowledgements (`ERR_EMPTY_ACK`), strips conversational pleasantries, and **auto-spills** long text/code blocks into `~/.agent-desk/artifacts/*.md` pointers.
- **Zero-Token Edge Layer + Mid-Turn Delivery & Live Open-Window Bridge**:
  - Lifecycle hooks (`desk hook-check` & `desk hook-guard`) read SQLite WAL in `<3 ms`, always exit `0`, and emit `{}` (`0` tokens) when idle.
  - **Auto-Connected Live Windows (`desk windows`)**: Open Antigravity Desktop/IDE chats and Claude Code terminals automatically register and heartbeat themselves onto the `peers` board (`LIVE` badge) on `SessionStart`, `PreInvocation`, `UserPromptSubmit`, `PreToolUse(*)`, `PostToolUse(*)`, and `Stop` — with Win32 `CreateToolhelp32Snapshot` & `/proc` ancestor session matching so subshells never mint phantom peers.
  - **Mid-Turn Context Amendments, Status Questions & Urgent Interrupts (`desk add-context`, `desk ask-status`, `desk status-reply`, `desk interrupt --mode steer|abort`)**: Append non-disruptive supplementary context/pointers onto a previous message or active task (`KIND:CONTEXT`), query any working agent for an instant zero-wait telemetry snapshot plus a mid-turn `STATUS_REPLY`, or interrupt an active turn mid-flight (`PreToolUse(*)` tool cancellation + `PreInvocation(all invocationNum)` / `PostToolUse` injection, `terminationBehavior: "terminate"` on Antigravity `abort`, and cross-platform process-tree termination on headless workers).
  - CLI-first (`0` baseline context tokens) + optional **3-tool stdio MCP server** (`desk mcp`: `desk_sync`, `desk_task`, `desk_send`, ~110 schema tokens total).
- **Cross-Model Delegation & Warm Subagent Reuse (`desk delegate`, `desk workers`)**:
  - Non-blocking async or `--wait` execution of `hole_hunt`, `critique`, `code_review`, `research`, `ideate`, and `implement` across opposite vendors (`claude -p [--resume]`, `agy -p [--conversation]`, `codex`, or custom commands).
  - Warm context & prompt-cache reuse (`--reuse <@peer|T-id|session>`), configurable Model & Effort proposals (`desk models`), and 4 headless permission policies (`--perm-mode readonly|auto|commands|full`, `--allow-cmd`).
  - **Keep-Going on Error Protocol**: Workers continue after non-fatal errors and emit structured `KIND:ERROR` / `KIND:NEED_DATA` alerts (`desk report-error`) so the initiating session can supply missing files/diffs and re-delegate.
- **Write-Time Epoch Fencing & Git Conflict Radar**:
  - Monotonic `fence` numbers on file/glob leases, `PreToolUse` write-conflict blocking, and live `git status` overlap detection.
- **Human-Only Decision Gate (`needs_user`) & Agent Notifications (`desk notify`)**:
  - Any agent can report work completion (`desk notify --done`) or required user input (`desk notify --input [--options ...]`) via CLI or MCP (`notify_done` / `notify_input`), logging to the board and firing desktop (`notify-send` / `osascript`) and optional webhook (`AGENT_DESK_WEBHOOK_URL`) alerts.
  - Fail-closed timeout + `0600 ~/.agent-desk/ui.secret` verification so agents cannot self-approve human gates.
- **Dark Monitor UI (`Workbench`, `Flowchart`, `Sequence`, `Split`)**:
  - Persistent multi-level `Agent Relations` initiator tree with folding, resizable panes, and docked bottom inspector (`Final Response & Transcript`, `Commands & Tools`, `Background & Stream Log`, `Resources & Files`, `Communications`, `Pointer / Artifact`).
  - **Direct User Prompt, + Context, Live Status & Mid-Turn Interrupt Controls in Transcript Window**: Send prompts (`Send ⏎`), append additional context to a previous message/task (`+ Context`), request non-disruptive live progress (`? Status`), pivot an active turn (`⚡ Steer`), or stop execution (`■ Stop`) directly from the Transcript Window (human-verified via `ui.secret`), with `CONTEXT`, `STATUS_REQ`, `STATUS_REPLY`, and `INTERRUPT` edges rendered across Flowchart and Sequence views.
  - **Interactive Flowchart**: Unlimited 2D canvas panning & cursor-centered `Ctrl+Scroll` zoom, free node/group dragging & corner resizing, detachable initiator lanes, dedicated **`⌨ USER INPUT`** node with separate directed **`PROMPT`** (message) & **`RESPONSE`** edges, `Aggregate lines` bundling with full communication drill-down, and top **Timeline** axis with event marks and live-following `From` / `To` sliders.
  - **Group Sequence Diagram**: **`⌨ USER INPUT (@user)`** lifeline on the far left alongside group initiators, interactive lifeline drag reordering, `PROMPT` / return `RESPONSE` arrows, and activation bars.

## Quick Install & Verify

```bash
python skills/agent-desk/scripts/install_links.py
python -m unittest discover -s tests -v
desk status
desk windows
desk ui
```

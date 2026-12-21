# Agent Desk (`agent-desk`)

Lightweight, zero-dependency multi-agent session coordinator, cross-model review dispatcher, write-fenced file lease board, and **JetBrains Darcula-Darker** monitor UI for **Claude Code**, **Antigravity**, and other coding CLIs.

## Key Capabilities

- **Auto-Started Local Service with Atomic Dir Lock**: First agent or CLI call acquires `~/.agent-desk/startup.lockdir` + `daemon.flock`, binds an available localhost port (`8795+`), and publishes `~/.agent-desk/service.json`.
- **Token-Minimized Wire Protocol (`<= 40 tokens` / `<= 300 chars`)**:
  - `KIND:<kind> | TASK:<id> | PTR:<path#L1-40> | CHECK:<badge> | MSG:<1-line summary>`
  - Rejects empty acknowledgements (`ERR_EMPTY_ACK`), strips conversational pleasantries, and **auto-spills** long text/code blocks into `~/.agent-desk/artifacts/*.md` pointers.
- **Zero-Token Edge Layer**:
  - Lifecycle hooks (`desk hook-check` & `desk hook-guard`) read SQLite WAL in `<3 ms`, always exit `0`, and emit `{}` (`0` tokens) when idle.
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
- **Obsidian / JetBrains Darcula-Darker style inspired Monitor UI (`Workbench`, `Flowchart`, `Sequence`, `Split`)**:
  - Persistent multi-level `Agent Relations` initiator tree with folding, resizable panes, and docked bottom inspector (`Final Response & Transcript`, `Commands & Tools`, `Background & Stream Log`, `Resources & Files`, `Communications`, `Pointer / Artifact`).
  - **Direct User Prompt Input in Transcript Window**: Send messages directly from the user to any agent (`Auto`, `Run CLI Turn (--resume)`, or `Live Inbox (Hook)`, human-verified via `ui.secret` / `desk prompt --human`), with live response streaming into the transcript.
  - **Interactive Flowchart**: Unlimited 2D canvas panning & cursor-centered `Ctrl+Scroll` zoom, free node/group dragging & corner resizing, detachable initiator lanes, dedicated **`⌨ USER INPUT`** node with separate directed **`PROMPT`** (message) & **`RESPONSE`** edges, `Aggregate lines` bundling with full communication drill-down, and top **Timeline** axis with event marks and live-following `From` / `To` sliders.
  - **Group Sequence Diagram**: **`⌨ USER INPUT (@user)`** lifeline on the far left alongside group initiators, interactive lifeline drag reordering, `PROMPT` / return `RESPONSE` arrows, and activation bars.

## Quick Install & Verify

```bash
bash skills/agent-desk/scripts/install_links.sh
python3 -m unittest discover -s tests -v
desk status
desk ui
```

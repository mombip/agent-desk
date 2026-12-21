# Zero-Token Hooks & Optional 3-Tool MCP Setup

## 1. Why Hooks Over Polling (Zero Idle Tokens + Mid-Turn Delivery + Auto-Connected Live Windows)
Polling an MCP tool from the model burns context tokens on every check. `desk hook-check` and `desk hook-guard` read SQLite WAL directly in `<3 ms`, **always exit `0`**, and emit `{}` (**0 tokens**) whenever your inbox has no unread messages and no lease conflict exists.

At the same time, running on every model/tool boundary solves two critical multi-agent coordination limits:
1. **Mid-Turn Status & Interrupts**: `PreInvocation` (on **every** `invocationNum >= 0` in Antigravity), `PostToolUse` (in Claude Code), and `PreToolUse(*)` deliver `STATUS_REQ`, `INTERRUPT` (`steer` or `abort`), `PROMPT`, and urgent peer messages **while an agent is actively working on a turn** — canceling outdated tool calls immediately on `INTERRUPT` and halting execution via `terminationBehavior: "terminate"` on `abort`.
2. **Auto-Connected Open Windows**: Open Antigravity Desktop/IDE chats and Claude Code terminals automatically register and heartbeat themselves onto the Agent Desk `peers` board (`LIVE WINDOW`) on `SessionStart` / `PreInvocation` / `UserPromptSubmit` / `PreToolUse` / `Stop` without manual `desk adopt`.

> **Prerequisite**: Run `python skills/agent-desk/scripts/install_links.py` (cross-platform Windows/macOS/Linux) or `bash skills/agent-desk/scripts/install_links.sh` once so `$HOME/.local/bin/desk` and global plugin hooks are installed.

---

## 2. Antigravity Hooks (`~/.gemini/config/plugins/agent-desk/hooks.json` or `.agents/hooks.json`)

> **Important**: Antigravity parses hook `stdout` strictly as **protojson**. Never register `hook-check` on Antigravity `PostToolUse` (its only field is `overwriteResult`, which replaces tool output). Use `SessionStart`, `PreInvocation`, `PreToolUse(*)`, and `Stop`.

```json
{
  "agent-desk": {
    "SessionStart": [
      {
        "type": "command",
        "command": "$HOME/.local/bin/desk hook-check",
        "timeout": 5
      }
    ],
    "PreInvocation": [
      {
        "type": "command",
        "command": "$HOME/.local/bin/desk hook-check",
        "timeout": 5
      }
    ],
    "PreToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "$HOME/.local/bin/desk hook-guard",
            "timeout": 5
          }
        ]
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "$HOME/.local/bin/desk hook-check",
        "timeout": 5
      }
    ]
  }
}
```

---

## 3. Claude Code Hooks (`.claude/settings.json` or `~/.claude/settings.json`)

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "$HOME/.local/bin/desk hook-check",
            "timeout": 5
          }
        ]
      }
    ],
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "$HOME/.local/bin/desk hook-check",
            "timeout": 5
          }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "$HOME/.local/bin/desk hook-guard",
            "timeout": 5
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "$HOME/.local/bin/desk hook-check",
            "timeout": 5
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "$HOME/.local/bin/desk hook-check",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

---

## 4. Optional Ultra-Thin 3-Tool MCP Server (~110 Schema Tokens)

If you want native MCP tool calls (`desk_sync`, `desk_task`, `desk_send`) instead of shell CLI invocations (ensure `~/.local/bin` is on `PATH`, or pass the path to `skills/agent-desk/desk.py` under `python3`):

```json
{
  "mcpServers": {
    "agent-desk": {
      "command": "desk",
      "args": ["mcp"]
    }
  }
}
```

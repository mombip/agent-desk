# Zero-Token Hooks & Optional 3-Tool MCP Setup

## 1. Why Hooks Over Polling
Polling an MCP tool from the model burns context tokens on every check. `desk hook-check` and `desk hook-guard` read SQLite WAL directly in `<3 ms`, **always exit `0`**, and emit `{}` (**0 tokens**) whenever your inbox has no unread messages and no lease conflict exists.

> **Prerequisite**: Run `bash skills/agent-desk/scripts/install_links.sh` once so `$HOME/.local/bin/desk` is linked (or substitute `<path-to-agent-desk>/skills/agent-desk/desk.py` below).

---

## 2. Antigravity Workspace Hooks (`.agents/hooks.json`)

```json
{
  "agent-desk": {
    "PreInvocation": [
      {
        "type": "command",
        "command": "$HOME/.local/bin/desk hook-check",
        "timeout": 5
      }
    ],
    "PreToolUse": [
      {
        "matcher": "edit_file|write_file",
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
        "matcher": "Edit|Write|MultiEdit",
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

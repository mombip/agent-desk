#!/usr/bin/env python3
"""Cross-platform installer for Agent Desk (CLI-first mode + zero-token lifecycle hooks).

Registers:
1. CLI entrypoint: `~/.local/bin/desk` (+ `desk.cmd` on Windows)
2. Global skills: `~/.claude/skills/agent-desk`, `~/.gemini/config/skills/agent-desk` (real copy), `~/.agents/skills/agent-desk`
3. Antigravity CLI-first plugin (`~/.gemini/config/plugins/agent-desk/`): `plugin.json` + `hooks.json`
   (`PreInvocation` hook-check, `PreToolUse(edit_file|write_file)` hook-guard, `Stop` hook-check; 0 MCP schema tokens)
4. Claude Code lifecycle hooks (`~/.claude/settings.json`): idempotently merges `UserPromptSubmit`,
   `PreToolUse(Edit|Write|MultiEdit)`, and `Stop` without clobbering existing settings.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_SRC = SCRIPT_DIR.parent
REPO_ROOT = SKILL_SRC.parent.parent
DESK_PY = (SKILL_SRC / "desk.py").resolve()


def _python_cmd() -> str:
    return "python" if os.name == "nt" else "python3"


def _copy_skill_tree(src: Path, dst: Path) -> None:
    if dst.is_symlink() or dst.is_file():
        dst.unlink()
    elif dst.is_dir():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
    )


def _link_or_copy_dir(src: Path, dst: Path, force_copy: bool = False) -> str:
    if not force_copy and os.name != "nt":
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        elif dst.is_dir():
            shutil.rmtree(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(str(src), str(dst))
        return f"symlinked {dst} -> {src}"
    _copy_skill_tree(src, dst)
    return f"installed copy {dst}"


def _install_cli_shims(bin_dir: Path) -> list[str]:
    bin_dir.mkdir(parents=True, exist_ok=True)
    actions: list[str] = []
    bash_shim = bin_dir / "desk"
    if os.name != "nt":
        if bash_shim.is_symlink() or bash_shim.exists():
            bash_shim.unlink()
        os.symlink(str(DESK_PY), str(bash_shim))
        actions.append(f"symlinked {bash_shim} -> {DESK_PY}")
    else:
        posix_desk = DESK_PY.as_posix()
        bash_shim.write_text(
            f'#!/usr/bin/env bash\nexec python "{posix_desk}" "$@"\n',
            encoding="utf-8",
            newline="\n",
        )
        bash_shim.chmod(bash_shim.stat().st_mode | stat.S_IEXEC)
        cmd_shim = bin_dir / "desk.cmd"
        cmd_shim.write_text(
            f'@echo off\r\npython "{DESK_PY}" %*\r\n',
            encoding="utf-8",
        )
        actions.append(f"wrote CLI shims {cmd_shim} and {bash_shim}")
    return actions


def _install_antigravity_hooks_plugin(home: Path) -> str:
    plugin_dir = home / ".gemini" / "config" / "plugins" / "agent-desk"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": "agent-desk",
        "displayName": "Agent Desk — Live Coordination & Lease Board",
        "version": "1.0.0",
        "description": (
            "CLI-first cross-model delegation, file write-lease fencing, and Darcula-Darker "
            "monitor UI with zero-token idle lifecycle hooks."
        ),
    }
    (plugin_dir / "plugin.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    py = _python_cmd()
    check_cmd = {"type": "command", "command": f'{py} "{DESK_PY}" hook-check', "timeout": 5}
    guard_cmd = {"type": "command", "command": f'{py} "{DESK_PY}" hook-guard', "timeout": 5}
    hooks_payload = {
        "agent-desk": {
            "SessionStart": [check_cmd],
            "PreInvocation": [check_cmd],
            "PreToolUse": [{"matcher": "*", "hooks": [guard_cmd]}],
            "Stop": [check_cmd],
        }
    }
    (plugin_dir / "hooks.json").write_text(
        json.dumps(hooks_payload, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    _copy_skill_tree(SKILL_SRC, plugin_dir / "skills" / "agent-desk")
    return f"installed Antigravity CLI-first plugin & hooks at {plugin_dir}"


def _merge_claude_settings_hooks(home: Path) -> str:
    settings_path = home / ".claude" / "settings.json"
    data: dict = {}
    if settings_path.is_file():
        raw = settings_path.read_text(encoding="utf-8").strip()
        if raw:
            data = json.loads(raw)

    hooks_root = data.setdefault("hooks", {})
    py = _python_cmd()
    desk_posix_or_native = str(DESK_PY)
    check_cmd_str = f'{py} "{desk_posix_or_native}" hook-check'
    guard_cmd_str = f'{py} "{desk_posix_or_native}" hook-guard'

    def _upsert_hook_group(event_name: str, sub_marker: str, new_group: dict) -> None:
        groups = hooks_root.setdefault(event_name, [])
        filtered = [
            g
            for g in groups
            if not any(
                sub_marker in str(h.get("command") or "")
                for h in (g.get("hooks") or [])
                if isinstance(h, dict)
            )
        ]
        filtered.append(new_group)
        hooks_root[event_name] = filtered

    _upsert_hook_group(
        "SessionStart",
        "hook-check",
        {"hooks": [{"type": "command", "command": check_cmd_str, "timeout": 5}]},
    )
    _upsert_hook_group(
        "UserPromptSubmit",
        "hook-check",
        {"hooks": [{"type": "command", "command": check_cmd_str, "timeout": 5}]},
    )
    _upsert_hook_group(
        "PreToolUse",
        "hook-guard",
        {
            "matcher": "*",
            "hooks": [{"type": "command", "command": guard_cmd_str, "timeout": 5}],
        },
    )
    _upsert_hook_group(
        "PostToolUse",
        "hook-check",
        {
            "matcher": "*",
            "hooks": [{"type": "command", "command": check_cmd_str, "timeout": 5}],
        },
    )
    _upsert_hook_group(
        "Stop",
        "hook-check",
        {"hooks": [{"type": "command", "command": check_cmd_str, "timeout": 5}]},
    )

    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return f"merged zero-token hooks into {settings_path}"


def main() -> int:
    home = Path.home()
    actions: list[str] = []
    actions.extend(_install_cli_shims(home / ".local" / "bin"))
    actions.append(_link_or_copy_dir(SKILL_SRC, home / ".claude" / "skills" / "agent-desk"))
    # Antigravity skips symlinked skill directories -> always copy real files
    actions.append(
        _link_or_copy_dir(
            SKILL_SRC, home / ".gemini" / "config" / "skills" / "agent-desk", force_copy=True
        )
    )
    actions.append(_link_or_copy_dir(SKILL_SRC, home / ".agents" / "skills" / "agent-desk"))
    actions.append(_install_antigravity_hooks_plugin(home))
    actions.append(_merge_claude_settings_hooks(home))
    for act in actions:
        print(f"[agent-desk:install] {act}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

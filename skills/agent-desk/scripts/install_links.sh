#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
SKILL_SRC="$REPO_ROOT/skills/agent-desk"

chmod +x "$SKILL_SRC/desk.py"

mkdir -p "$HOME/.gemini/config/skills" "$HOME/.claude/skills" "$HOME/.local/bin"

ln -sfn "$SKILL_SRC" "$HOME/.gemini/config/skills/agent-desk"
ln -sfn "$SKILL_SRC" "$HOME/.claude/skills/agent-desk"
ln -sfn "$SKILL_SRC/desk.py" "$HOME/.local/bin/desk"

echo "Installed symlinks:"
echo "  Antigravity skill : $HOME/.gemini/config/skills/agent-desk -> $SKILL_SRC"
echo "  Claude Code skill : $HOME/.claude/skills/agent-desk -> $SKILL_SRC"
echo "  CLI binary        : $HOME/.local/bin/desk -> $SKILL_SRC/desk.py"

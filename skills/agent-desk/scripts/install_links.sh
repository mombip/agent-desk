#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  exec python3 "${SCRIPT_DIR}/install_links.py" "$@"
elif command -v python >/dev/null 2>&1; then
  exec python "${SCRIPT_DIR}/install_links.py" "$@"
fi

REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
SKILL_SRC="$REPO_ROOT/skills/agent-desk"

chmod +x "$SKILL_SRC/desk.py"
mkdir -p "$HOME/.gemini/config/skills" "$HOME/.claude/skills" "$HOME/.local/bin"

cp -R "$SKILL_SRC" "$HOME/.gemini/config/skills/agent-desk"
ln -sfn "$SKILL_SRC" "$HOME/.claude/skills/agent-desk"
ln -sfn "$SKILL_SRC/desk.py" "$HOME/.local/bin/desk"

#!/bin/bash
# uninstall.sh — sprint. Removes the CLI. Leaves ~/.sprint alone: those are your plans and their history.
set -euo pipefail
BINDIR="${BINDIR:-$HOME/.local/bin}"
rm -f "$BINDIR/sprint"
printf '  \033[32m✓\033[0m %s is gone\n' "$BINDIR/sprint"
[ -d "$HOME/.sprint" ] && printf '  \033[33m!\033[0m %s kept (plans and history; delete by hand if you want)\n' "$HOME/.sprint" || true

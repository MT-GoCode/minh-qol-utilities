#!/bin/bash
# install.sh — irreproachable. Installs ~/.local/bin/irreproachable and runs the one service
# under the OS manager: a LaunchAgent on macOS, a systemd user unit on Linux. No sudo. Safe to re-run.
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
BIN="$HOME/.local/bin/irreproachable"          # the one path both units name
STATE="$HOME/.irreproachable"
ok()  { printf '  \033[32m✓\033[0m %s\n' "$*"; }
bad() { printf '  \033[31m✗\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || bad "do not run as root — irreproachable is a per-user tool"
OS="$(uname -s)"
if [ "$OS" = Darwin ]; then
  # The agent environment: launchd starts the service through a login zsh, and plain ssh lacks this PATH.
  export PATH="$(/bin/zsh -lic 'printf %s "$PATH"' 2>/dev/null)"
else
  export PATH="$HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
fi
for x in python3 t3 pacemaker; do
  command -v "$x" >/dev/null || {
    [ "$x" = t3 ] && bad "t3 not found — install T3 Code first (see scripts/setup-t3.sh)"
    bad "$x not found in the agent environment"; }
done
python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$SRC/irreproachable" || bad "irreproachable does not parse"
mkdir -p "$HOME/.local/bin" "$STATE"
install -m 0755 "$SRC/irreproachable" "$BIN"
ok "$BIN"

"$BIN" help >/dev/null          # writes ~/.irreproachable/defaults.conf from the shipped text if still absent

# ---- the service
if [ "$OS" = Darwin ]; then
  LABEL=com.minh.irreproachable
  PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
  mkdir -p "$HOME/Library/LaunchAgents"
  cat > "$PLIST.tmp" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/zsh</string><string>-lic</string><string>exec "\$0" "\$@"</string>
    <string>$BIN</string><string>serve</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/dev/null</string>
  <key>StandardErrorPath</key><string>/dev/null</string>
</dict>
</plist>
EOF
  mv "$PLIST.tmp" "$PLIST"
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  for _ in $(seq 40); do                      # 20 s: launchd's default ExitTimeOut, after which it SIGKILLs
    launchctl list | awk -F'\t' -v l="$LABEL" '$3==l{f=1} END{exit !f}' || break
    sleep 0.5
  done
  ! launchctl list | awk -F'\t' -v l="$LABEL" '$3==l{f=1} END{exit !f}' \
    || bad "$LABEL did not stop within 20 s — see: launchctl list | grep irreproachable"
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
else
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
  [ "$(loginctl show-user "$USER" -p Linger)" = "Linger=yes" ] || bad "linger is off: run loginctl enable-linger $USER"
  UNITDIR="$HOME/.config/systemd/user"; mkdir -p "$UNITDIR"
  cat > "$UNITDIR/irreproachable.service" <<'EOF'
[Unit]
Description=irreproachable goal service

[Service]
ExecStart=%h/.local/bin/irreproachable serve
Restart=always
RestartSec=5
Environment=HOME=%h
Environment=PATH=%h/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
StandardOutput=null

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable irreproachable.service >/dev/null 2>&1
  systemctl --user restart irreproachable.service
fi

# ---- verify, with no side effects: poll ls for START_WAIT seconds (read from the installed file: one source)
W="$(sed -n 's/^START_WAIT *= *\([0-9]*\).*/\1/p' "$BIN")"
for _ in $(seq $((W * 2))); do
  "$BIN" ls 2>/dev/null | head -1 | grep -q '^service: running' && { ok "service running"; exit 0; }
  sleep 0.5
done
printf '  \033[31m✗\033[0m the service did not come up within %ss\n' "$W" >&2
tail -20 "$STATE/serve.log" 2>/dev/null >&2 || true
if [ "$OS" = Darwin ]; then launchctl list | grep irreproachable >&2 || true
else journalctl --user -u irreproachable -n 20 --no-pager >&2 || true; fi
exit 1

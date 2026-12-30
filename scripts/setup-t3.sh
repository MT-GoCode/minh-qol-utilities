#!/usr/bin/env bash
# setup-t3.sh [--connect] — make this machine a T3 Code host for Minh's agent tooling. Idempotent.
# First install T3 Code: the CLI (`npm i -g t3`; on a Mac with Homebrew's npm) and, on a Mac, the app
# (`brew install --cask t3-code`). minh-agent-doctrines must already be installed.
#
#   1. t3 service install    T3's own unit keeps the server up: a LaunchAgent on macOS (login to logout), a
#                            systemd user unit on Linux (from boot; needs linger, and `t3 service protect` adds
#                            OOM protection). Agents inherit the login shell's PATH from it.
#   2. environment name      the mad machine folder (mac-work-2, ox-dev, ...): the name delegate_task targets.
#   3. --connect             T3 Connect, so other machines and devices reach this one (a sign-in link, once).
#   4. mad update            writes T3's Claude instance: Minh's binary, prompt, settings and tools.
#   5. pacemaker, irreproachable, sprint  their installers.
#   6. proof                 a Claude thread must quote Minh's doctrine, have REPL, and not have Agent.
#   7. desktop app (macOS)   a client only: the service owns ~/.t3, and the app refuses a home another server
#                            holds, so its own server is turned off and it is paired to the service, once.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
CONNECT=0
[ "${1:-}" = --connect ] && CONNECT=1
ok()  { printf '  \033[32m✓\033[0m %s\n' "$*"; }
bad() { printf '  \033[31m✗\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || bad "run as yourself, not root"
OS="$(uname -s)"
[ "$OS" = Darwin ] && export PATH="$(/bin/zsh -lic 'printf %s "$PATH"' 2>/dev/null)"   # the agent environment
command -v t3 >/dev/null || bad "t3 not found — install the CLI first: npm i -g t3"
NAME="$(sed -n 's/^# folder=//p' "$HOME/.minh-agent-doctrines-manifest" 2>/dev/null | head -1)"
[ -n "$NAME" ] || bad "minh-agent-doctrines is not installed (no folder= in ~/.minh-agent-doctrines-manifest)"

if [ "$OS" = Linux ] && [ "$(loginctl show-user "$USER" -p Linger)" != "Linger=yes" ]; then
  sudo loginctl enable-linger "$USER"
fi
t3 service install
[ "$OS" = Linux ] && t3 service protect --yes
for _ in $(seq 60); do t3 environment name >/dev/null 2>&1 && break; sleep 0.5; done   # 30 s for a first start
t3 environment name "$NAME" >/dev/null || bad "the T3 server did not answer within 30 s — see: t3 service status"
ok "T3 server running as $NAME"
if [ "$CONNECT" = 1 ]; then t3 up --connect --yes; ok "T3 Connect on"; fi

"$HOME/.local/bin/mad" update
"$HERE/pacemaker/install.sh"
"$HERE/irreproachable/install.sh"
"$HERE/sprint/install.sh"

P="$(mktemp -d)"
git -C "$P" init -q && git -C "$P" -c user.name=t3 -c user.email=t3@setup commit -q --allow-empty -m init
t3 project add "$P" >/dev/null
reply="$(cd "$P" && t3 thread start . 'Answer in exactly 2 lines, no other text:
1. Quote verbatim the sentence in your system prompt that begins "The interface is the product".
2. Comma-separated names of every top-level tool you have (not MCP tools).' \
  --provider claudeAgent --model claude-sonnet-5-5 --wait --json)" || true
t3 project remove "$P" --force >/dev/null; rm -rf "$P"
printf '%s' "$reply" | python3 -c '
import json, re, sys
r = json.load(sys.stdin)["reply"]
tools = re.findall(r"[A-Za-z]+", r.splitlines()[-1])
ok = "The interface is the product; the implementation is a detail." in r and "REPL" in tools and "Agent" not in tools
sys.exit(not ok)' || bad "a T3 Claude thread does not run the doctrine: $reply"
ok "a T3 Claude thread runs Minh's doctrine, in Code Mode, without Agent"

APP="$(ls -d {,"$HOME"}/Applications/T3\ Code*.app 2>/dev/null | head -1 || true)"
if [ "$OS" = Darwin ] && [ -n "$APP" ]; then
  DS="$HOME/.t3/userdata/desktop-settings.json"
  if python3 -c 'import json,os,sys; p=sys.argv[1]; sys.exit(not (os.path.exists(p) and json.load(open(p)).get("localEnvironmentEnabled") is False))' "$DS"; then
    ok "desktop app already a client of the service"
  else
    # A quarantined app waits on macOS's first-open prompt, which is yours to answer (flag 0x40: approved).
    q="$(xattr -p com.apple.quarantine "$APP" 2>/dev/null || true)"
    [ -z "$q" ] || [ $(( 0x${q%%;*} & 0x40 )) -ne 0 ] \
      || bad "macOS has not cleared T3 Code yet: open it once from Applications, click Open, quit it, then re-run this script"
    osascript -e "quit app \"$(basename "$APP" .app)\"" 2>/dev/null || true
    python3 - "$DS" <<'PY'
import json, os, sys
p = sys.argv[1]
d = json.load(open(p)) if os.path.exists(p) else {}
d["localEnvironmentEnabled"] = False
tmp = p + ".tmp"; json.dump(d, open(tmp, "w"), indent=2); os.replace(tmp, p)
PY
    label="$NAME desktop app"
    link="$(t3 pair --label "$label" | sed -n 's/^App link: //p')"
    [ -n "$link" ] || bad "t3 pair printed no app link"
    # A link sent during a cold start is dropped, so the app gets it once its window's renderer runs.
    open -a "$APP" || bad "could not start $APP (over ssh, run this script with rac exec)"
    for _ in $(seq 60); do pgrep -f "$(basename "$APP" .app) Helper (Renderer)" >/dev/null && break; sleep 0.5; done
    open "$link" || bad "could not open the app link (over ssh, run this script with rac exec)"
    # T3 asks a person to confirm a backend before it spends the one-time token.
    printf '  T3 Code asks "Add the backend at http://127.0.0.1:...?" — click Add (waiting 2 min)\n'
    paired=0
    for _ in $(seq 240); do
      t3 auth pairing list | grep -qF "($label)" || { paired=1; break; }
      sleep 0.5
    done
    if [ "$paired" = 0 ]; then
      python3 -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d.pop("localEnvironmentEnabled"); json.dump(d, open(p, "w"), indent=2)' "$DS"
      bad "the desktop app was not paired within 2 min (Add was not clicked); re-run this script"
    fi
    ok "desktop app is a client of the service, paired"
  fi
fi

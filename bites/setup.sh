#!/bin/bash
# Installs everything bites needs for the current user. No sudo. Safe to run again.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DATA="$HOME/.local/share/bites"
mkdir -p "$DATA" "$HOME/bites" "$HOME/.local/bin"

# TeX: a TinyTeX owned by bites. tlmgr must be current before it installs anything.
if ! ls "$DATA"/tinytex/TinyTeX/bin/*/tlmgr >/dev/null 2>&1; then
  mkdir -p "$DATA/tinytex"
  curl -fsSL https://yihui.org/tinytex/install-bin-unix.sh | TINYTEX_DIR="$DATA/tinytex" sh -s - "" --no-path
fi
TLMGR="$(ls "$DATA"/tinytex/TinyTeX/bin/*/tlmgr)"
"$TLMGR" update --self
"$TLMGR" install standalone lm pgf pgfplots dvisvgm xcolor amsmath amsfonts tools preview xkeyval latex-bin

# The bites command runs an installed copy, never this checkout: `git pull && ./setup.sh` redeploys. The copy is
# what bites reads at run time: the package, runtime/ (RUNTIME is beside the package) and the lockfile.
LIB="$HOME/.local/lib/bites"
mkdir -p "$LIB"
rsync -a --delete --exclude .venv --exclude __pycache__ "$HERE/bites" "$HERE/runtime" "$HERE/pyproject.toml" "$HERE/uv.lock" "$LIB/"
uv sync --frozen --no-dev --project "$LIB"
# uv by its absolute path: Bites.app runs this wrapper, and an app's PATH has no ~/.local/bin.
printf '#!/bin/sh\nexec "%s" run --frozen -q --no-dev --project "%s" bites "$@"\n' "$(command -v uv)" "$LIB" > "$HOME/.local/bin/bites"
chmod +x "$HOME/.local/bin/bites"
# Headless WebKit for `bites build` checks, owned by bites.
PLAYWRIGHT_BROWSERS_PATH="$DATA/playwright" uv run --frozen --no-dev --project "$LIB" playwright install webkit

# Bites.app in ~/Applications (no admin needed), registered for .bite and bite://.
"$HERE/app/build.sh"
rm -rf "$HOME/Applications/Bites.app"
mkdir -p "$HOME/Applications"
cp -R "$HERE/app/build/Bites.app" "$HOME/Applications/Bites.app"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$HOME/Applications/Bites.app"

# A built page holds the runtime that built it, so every bite is built again with this one. One bite at a time: each
# build already spreads its beats over parallel pages.
# A bite that fails does not stop the others, and setup fails at the end.
failed=""
for page in "$HOME"/bites/*.bite/bite.html; do
  [ -e "$page" ] || continue
  slug="$(basename "$(dirname "$page")" .bite)"
  "$HOME/.local/bin/bites" build "$slug" < /dev/null | awk '/^built/' || failed="$failed $slug"
done
[ -z "$failed" ] || { echo "bites: these did not build:$failed"; exit 1; }

echo "bites: setup OK"

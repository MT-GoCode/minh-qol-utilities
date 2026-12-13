#!/bin/bash
# rotate — build, deploy to ~/Applications, link the CLI into ~/.local/bin, launch. No sudo.
# Expects displayplacer already installed (brew install displayplacer).
set -euo pipefail
cd "$(dirname "$0")"
./scripts/build.sh
pkill -x rotate || true
rm -rf ~/Applications/rotate.app
cp -R build/rotate.app ~/Applications/
mkdir -p ~/.local/bin
ln -sf ~/Applications/rotate.app/Contents/MacOS/rotate ~/.local/bin/rotate
open ~/Applications/rotate.app
echo "✓ installed ~/Applications/rotate.app + ~/.local/bin/rotate"

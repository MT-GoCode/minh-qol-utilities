#!/bin/zsh
# Build release binary, assemble + codesign build/rotate.app. ../install.sh deploys it.
set -euo pipefail
cd "$(dirname "$0")/.."

swift build -c release

APP=build/rotate.app
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp .build/release/rotate "$APP/Contents/MacOS/rotate"
cp scripts/Info.plist "$APP/Contents/Info.plist"

IDENTITY=$(bash ../signing-ladder.sh 2>/dev/null || echo "-")
codesign --force --sign "${IDENTITY:--}" "$APP"
echo "built + signed $APP (identity: ${IDENTITY:--})"

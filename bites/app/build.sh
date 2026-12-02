#!/bin/bash
# build.sh [out-dir]: builds <out-dir>/Bites.app, default app/build. Ad-hoc signed: the app needs no permissions, so no identity is required.
set -euo pipefail
cd "$(dirname "$0")"
OUT="${1:-build}"
swift build -c release
APP="$OUT/Bites.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp .build/release/Bites "$APP/Contents/MacOS/Bites"
cp Info.plist "$APP/Contents/Info.plist"
codesign --force --sign - "$APP"
echo "built $APP"

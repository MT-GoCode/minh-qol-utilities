#!/bin/bash
# Builds app/build/Bites.app. Ad-hoc signed: the app needs no permissions, so no identity is required.
set -euo pipefail
cd "$(dirname "$0")"
swift build -c release
APP=build/Bites.app
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp .build/release/Bites "$APP/Contents/MacOS/Bites"
cp Info.plist "$APP/Contents/Info.plist"
codesign --force --sign - "$APP"
echo "built $APP"

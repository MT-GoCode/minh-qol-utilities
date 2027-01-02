#!/bin/bash
# Build + bundle + sign demonlock as Demonlock.app.
# Run as your normal user (needs the login keychain for the Developer ID cert). No sudo.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
cd "$HERE"
APP="Demonlock.app"

# Pick the signing identity — Developer ID → stable self-signed → ad-hoc (shared picker;
# it prints the choice to stderr). See ../signing-ladder.sh.
SIGN_SH="$HERE/../signing-ladder.sh"
if [ -f "$SIGN_SH" ]; then ID="$(bash "$SIGN_SH")"; else ID="${CODESIGN_IDENTITY:--}"; fi
[ -z "${ID:-}" ] && ID="-"

# xcodebuild, because `swift build` cannot compile the Metal shaders of ContentGuard's model. The first build takes minutes:
# low priority and 4 jobs, so that it never takes over the Mac. The scheme has tests, and Xcode would count coverage for those,
# which slows the app down and makes it write a default.profraw wherever it runs.
echo "▸ xcodebuild -scheme demonlock"
nice -n 19 xcodebuild build -quiet -scheme demonlock -configuration Release \
  -destination 'platform=macOS,arch=arm64' -derivedDataPath .build/xcode \
  -skipPackagePluginValidation -skipMacroValidation -jobs 4 CLANG_COVERAGE_MAPPING=NO

PRODUCTS=.build/xcode/Build/Products/Release
echo "▸ assembling $APP"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$PRODUCTS/demonlock" "$APP/Contents/MacOS/demonlock"
cp -R "$PRODUCTS/mlx-swift_Cmlx.bundle" "$APP/Contents/Resources/"
cp install/Info.plist "$APP/Contents/Info.plist"

echo "▸ codesign with: $ID"
SIGN=(--force --options runtime --sign "$ID")
[ "$ID" != "-" ] && SIGN+=(--timestamp)
codesign "${SIGN[@]}" "$APP"
codesign --verify --strict --verbose=2 "$APP"

echo
echo "✓ built $HERE/$APP  (signed: $ID)"
echo "  install with:  sudo ./install/install.sh"

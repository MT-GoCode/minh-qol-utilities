#!/bin/bash
# Checks with real windows that contentguard closes the right ones. Needs the model (`sudo demonlock contentguard setup`), and a
# terminal with Screen Recording and Accessibility. It shows harmless windows on the built-in display for about a minute and
# looks at nothing else. `test.sh lock` also lets it lock the Mac, which covers every display, for 3 seconds.
set -euo pipefail
cd "$(dirname "$0")"
demonlock=${DEMONLOCK:-/Applications/Demonlock.app/Contents/MacOS/demonlock}
lock=0; [ "${1:-}" != lock ] || lock=3
out=$(mktemp -d)
swiftc windows.swift -o "$out/windows"
fail() { echo "FAIL: $1"; cat "$out"/*.txt; exit 1; }
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$out"' EXIT
show() {  # show <lockout seconds> <page or flag>...: opens the pages and guards only them
  jq ".enforcement[1].lockoutSeconds = $1" config.json > "$out/config.json"; shift
  "$out/windows" "$@" > "$out/windows.txt" & windows=$!
  "$demonlock" contentguard _try "$out/config.json" $windows > "$out/guard.txt" 2>&1 & guard=$!
  until_true 'grep -q "watching:" "$out/guard.txt"' "the guard never started watching"
  kill -USR1 $windows  # only now: what can be seen when the guard starts is not scored until it changes
}
until_true() { for _ in {1..45}; do if eval "$1"; then return; fi; kill -0 $guard || fail "the guard stopped"; sleep 1; done; fail "$2"; }
finish() { kill -0 $guard || fail "the guard stopped"; kill $windows $guard; wait $windows $guard 2>/dev/null || true; }
closed() { grep -q "^closed $1$" "$out/windows.txt"; }

show $lock shapes1 shapes2 text --untitled shapes3
until_true 'closed shapes1 && closed shapes2' "a bad window stayed open"
if [ $lock = 3 ]; then until_true 'grep -q "^uncovered" "$out/windows.txt"' "the lockout never came or never ended"; fi
sleep 6  # a few more checks, in which nothing else may close
grep -q 'ok .*  text$' "$out/guard.txt" || fail "the good window was never scored"
[ "$(grep -c '^closed' "$out/windows.txt")" = 2 ] || fail "a good window or the one without a title closed too"
[ "$(grep -c '^covered' "$out/windows.txt")" = $((lock / 3)) ] || fail "it did not lock once if it should, or at all if it should not"
finish
echo "closed both bad windows, left the good one and the one without a title, and locked $((lock / 3)) times"

show 0 shapes1 --cover
sleep 8
! grep -q 'shapes1' "$out/guard.txt" || fail "a hidden window was scored"
kill -USR2 $windows
until_true 'closed shapes1' "the bad window stayed open after it was uncovered"
finish
echo "left a hidden bad window alone, and closed it once it could be seen"

for see_through in --glass --faint; do
  show 0 shapes1 $see_through
  until_true 'closed shapes1' "a $see_through window hid the bad one"
  finish
done
echo "closed the bad window behind see-through ones"

show 0 --bare shapes1
until_true '! kill -0 $windows 2>/dev/null' "an app without a close button kept running"
code=0; wait $windows || code=$?
[ $code = 137 ] || fail "the test app ended by itself with $code"
echo "force quit the app whose window has no close button"

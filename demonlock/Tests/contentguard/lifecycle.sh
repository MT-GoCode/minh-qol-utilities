#!/bin/bash
# The installed contentguard from arming to disarming, with real kills, a real delayed disarm and a real re-arm. Takes about 9
# minutes, needs sudo, and starts and ends disarmed. Your config and delay are put back at the end. It looks only at the harmless
# windows it opens itself, because its config skips every app that is running. It locks the Mac twice, for up to 20 seconds.
set -euo pipefail
cd "$(dirname "$0")"
support="/Library/Application Support/Demonlock" log=~/Library/Logs/demonlock-contentguard.log
job=gui/$(id -u)/com.minh.demonlock.contentguard
out=$(mktemp -d)
cg() { demonlock contentguard "$@"; }
fail() { echo "FAIL: $1"; cg status; tail -20 "$log"; cat "$out"/*.txt; exit 1; }
until_true() { local end=$((SECONDS + $1)); until eval "$2"; do [ $SECONDS -lt $end ] || fail "$3"; sleep 0.5; done; }
armed() { [ "$(cat "$support/contentguard-armed")" = 1 ]; }
checking() { jq -e ".contentGuard.armed and .contentGuard.beat.checkedAt > ${1:-0} and now - .contentGuard.beat.checkedAt < 5" "$support/state.json" > /dev/null; }  # since this time
pid() { launchctl print "$job" 2>/dev/null | awk '/^\tpid = /{print $3}'; }
count() { grep -c "^$1" "$out/windows.txt" || true; }

armed && { echo "disarm contentguard first"; exit 1; }
[ "$(cat "$support/armed")" = 0 ] || { echo "disarm demonlock first: step 6 would lock you out"; exit 1; }
swiftc windows.swift -o "$out/windows"
cp "$support"/contentguard.json "$out/before.json" 2>/dev/null || true
delay=$(jq -r '.contentGuardDelaySec // 43200' "$support/settings.json")
restore() {
  kill $(jobs -p) 2>/dev/null || true
  sudo demonlock contentguard disarm > /dev/null
  [ ! -e "$support/contentguard-model/away" ] || sudo mv "$support/contentguard-model/away" "$support/contentguard-model/singvl-4b.safetensors"
  sudo demonlock contentguard set-delay "$((${delay%.*} / 60))m" > /dev/null
  if [ -e "$out/before.json" ]; then sudo demonlock contentguard set-config "$out/before.json" > /dev/null
  else sudo rm -f "$support"/contentguard{,-active}.json; fi
  rm -rf "$out"
}
trap restore EXIT
configure() {  # configure <lockout seconds>
  lsappinfo list | grep -o 'bundleID="[^"]*"' | cut -d'"' -f2 | sort -u | jq -R . | jq -s . > "$out/apps"
  jq --slurpfile apps "$out/apps" ".skipApps = \$apps[0] | .enforcement[1].lockoutSeconds = $1" config.json > "$out/config.json"
  sudo demonlock contentguard set-config "$out/config.json"
}
open() { "$out/windows" "$@" > "$out/windows.txt" & windows=$!; sleep 1; kill -USR1 $windows; }
shut() { kill $windows 2>/dev/null || true; wait $windows 2>/dev/null || true; }

echo '{"questions": []}' > "$out/broken.json"
! sudo demonlock contentguard set-config "$out/broken.json" 2> /dev/null || fail "it took a broken config"
configure 20
cg arm
until_true 60 checking "it never started checking"
echo "1. armed, and checking"

open shapes1 text
until_true 30 '[ $(count "closed shapes1") = 1 ] && [ $(count covered) = 1 ]' "it did not close the bad window and lock"
sleep 3
old=$(pid); kill -9 "$old"
until_true 15 '[ $(count covered) = 2 ]' "the lock did not come back after a kill"
until_true 30 '[ $(count uncovered) = 2 ]' "the lock never ended"
[ "$(count closed)" = 1 ] || fail "it closed a good window"
shut
until_true 60 checking "it did not go on checking after the lock"
echo "2. closed the bad window and locked. Killed in the middle, it locked again for the rest"

open shapes1
until_true 30 '[ $(count covered) = 1 ]' "it did not lock the second time"
sudo demonlock contentguard disarm
until_true 5 '[ $(count uncovered) = 1 ]' "disarming did not end the lock"
shut
until_true 10 '[ "$(ps -o rss= -p "$(pid)")" -lt 300000 ]' "disarmed, it still holds the model in memory"
cg arm
until_true 60 checking "it did not come back after arming again"
echo "3. sudo disarm ended a lock at once and freed the memory"

configure 0
sleep 5
open shapes1
until_true 30 '[ $(count "closed shapes1") = 1 ]' "it did not close the window with the new config"
sleep 3
[ "$(count covered)" = 0 ] || fail "a new config did not count within seconds"
shut
sudo cp "$out/broken.json" "$support/contentguard.json"
until_true 5 'cg status | grep -q "last good one is still in use"' "status does not mention the broken config"
open shapes2
until_true 30 '[ $(count "closed shapes2") = 1 ]' "a broken config stopped it"
shut
configure 0
echo "4. a new config counted within seconds, and a broken one changed nothing"

for how in 'kill -9 $(pid)' 'kill -STOP $(pid)' 'launchctl bootout $job' 'launchctl disable $job; launchctl bootout $job'; do
  old=$(pid); start=$(date +%s)
  eval "$how"
  sleep 1  # the last check of the old one
  until_true 75 'new=$(pid); [ -n "$new" ] && [ "$new" != "$old" ] && checking $((start + 1))' "it did not check again after: $how"
  echo "5. checking again $(($(date +%s) - start)) s after: $how"
done

sudo mv "$support/contentguard-model/singvl-4b.safetensors" "$support/contentguard-model/away"
kill -9 "$(pid)"
until_true 180 'jq -e ".verdict == \"block\" and (.reason | test(\"ContentGuard is armed but\"))" "$support/state.json" > /dev/null' "demonlock does not notice that it cannot run"
echo "6. demonlock would lock: $(jq -r .reason "$support/state.json")"
sudo mv "$support/contentguard-model/away" "$support/contentguard-model/singvl-4b.safetensors"
until_true 90 'jq -e ".verdict == \"allow\"" "$support/state.json" > /dev/null' "demonlock does not notice that it runs again"

sudo demonlock contentguard set-delay 1m
cg delay-disarm  # the next line follows within the same second
cg delay-disarm abort
sleep 70
armed || fail "a disarm that was called off still happened"
cg delay-disarm --in 10s --re-arm 1m
sleep 45
armed || fail "--in made the delay shorter"
until_true 25 '! armed' "the delayed disarm never happened"
sleep 45
! armed || fail "it came back too early"
until_true 25 armed "it was never armed again"
until_true 60 checking "armed again, it does not check"
echo "7. called off a disarm. The next one took the whole delay, and it armed itself again on time"
echo "PASS"

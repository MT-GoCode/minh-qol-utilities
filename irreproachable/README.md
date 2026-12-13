# irreproachable

Keep a T3 Code thread working toward a goal until its agent says the goal is met. One supervised service watches
every goal on the machine. It re-sends the goal when the thread has sat idle, and steers it on a fixed cadence.
Every message asks the agent to acknowledge it; an agent that cannot act (logged out, stopped) leaves it
unacknowledged, and its goal goes quiet without ending. A goal ends only when it is cleared, replaced, or its thread
is gone.

```
irreproachable new "<goal>" [--steer-every DUR] [--idle-after DUR] [--steer-prompt TEXT] [--agent ID]
irreproachable ack <nonce> [--agent ID]
irreproachable clear [--agent ID]
irreproachable mute [DURATION] [--agent ID]
irreproachable unmute [--agent ID]
irreproachable revive
irreproachable ls
irreproachable serve                  run by launchd/systemd
irreproachable help | reset-defaults
irreproachable --selftest [SECTION ...]
```

Run `new` inside a T3 thread and it governs that thread (`$T3CODE_THREAD_ID`, which T3 sets in every agent's
environment); `--agent` targets another. A thread has at most one goal, so editing a goal is running `new` again:
it replaces the old one.

## Messages

- **Goal prompt**: the goal again, once the thread has sat idle `--idle-after` (default 1m). While one of the
  agent's pacemaker runs is watched, the wait is 21m instead (pacemaker pings at least every 1200s).
- **Steer**: every `--steer-every` (default 30m), a progress-and-discipline check with the goal.

Both go through `t3 thread send`: an idle thread starts the message at once, a busy one takes it as its next turn, so
a running turn is never cut short. Nothing is sent while the thread waits on a question or approval
(`pendingRequestCount`); a send would answer the question. `mute [DURATION]` holds goal prompts (not steers) for up
to 1h; `unmute` ends it at once.

## Acknowledgement and dormancy

Every message starts with `Acknowledge first: irreproachable ack <nonce>`, a fresh nonce per message. The agent
runs it first. When the next message is due and the last one is still unacknowledged:

- if the thread is busy (`activeRunId` set), it is working: nothing is sent, and it is checked again after
  `--idle-after`;
- if it is not busy, it had its turn and could not act: the goal goes **dormant**. Nothing is sent, goal prompts or
  steers, and the goal stays registered.

A message sent to a busy thread runs the moment that turn ends, so the thread is never idle before it ran. A thread
held at a usage limit stays busy until the reset, so a limit never makes a goal dormant.

A dormant goal comes back when the agent acks late or when `revive` runs.

## revive

`irreproachable revive` is idempotent. It starts the service through the OS manager if it is down, wakes every
dormant goal (one message each), retries faulted ones, and prints one line per goal.

## Files and owners

```
~/.irreproachable/
  serve.lock serve.pid serve.log serve.log.prev     the service's
  defaults.conf                                     yours to edit; `reset-defaults` restores it
  <thread-id>/
    goal.json     written by new (create/replace) and clear (delete)
    state.json    written by the service only
    fault         written by the service: "<goal.json mtime_ns> <message>" while a goal is faulted
    ack           written by ack and revive
    muted         written by mute, unmute, clear
    log           `<epoch> <EVENT> ...` lines: history, never read for live state
```

T3 errors never end a goal except a thread T3 no longer has, seen twice `--idle-after` apart; they are retried and
logged once per error streak. A goal whose own files are broken is FAULTED (shown by `ls`) and skipped until its
`goal.json` changes; the other goals continue.

## Service units

- **macOS**: `~/Library/LaunchAgents/com.minh.irreproachable.plist`, `KeepAlive`, started through
  `/bin/zsh -lic` so it runs with the login PATH (where `t3` and `pacemaker` live).
- **Linux**: `~/.config/systemd/user/irreproachable.service`, `Restart=always`; needs linger
  (`loginctl enable-linger $USER`).

`install.sh` writes the unit and restarts the service (safe: all state is on disk). `uninstall.sh` refuses while
goals exist.

## Selftest

`irreproachable --selftest [SECTION ...]` runs behavioural checks against real T3 threads (claude-haiku-4-5) in
throwaway T3 projects, and a private service in a temporary home, through a fake `t3` that can simulate outages,
hangs and failed sends. Nothing installed is touched. On a Mac run it as
`/bin/zsh -lic 'python3 irreproachable/irreproachable --selftest'`. About 30 minutes and a few cents.
`python3 irreproachable/mutants.py` proves the checks: each mutant breaks one line and its check must go red.

# minh-qol-utilities

My macOS self-discipline + workflow tools. Each is a self-contained folder with its own README
(architecture, file layout, permissions, OS interactions). This page is the **index** and the
**fresh-machine setup order** — clone the repo, install each app, and you're up.

Built for a Mac **you control** (the discipline model: you remove your own admin day-to-day and
regain it only via demonlock's **delay-gated admin release valve** — no password is held anywhere;
the wait *is* the gate). Nothing secret is committed — installers scaffold the credential files on
the target machine and you fill them in.

## Reinstall / uninstall (quick reference)

Run from a **normal Terminal, not a root shell** (the installers refuse `SUDO_USER=root`). Run `sudo -v`
first so you enter your password once. Full step-by-step setup (permissions + secrets) is in
[Fresh-machine setup](#fresh-machine-setup-in-order) below.

**Uninstall everything:**
```bash
cd ~/code/minh-qol-utilities
sudo -v
sudo nextdns-sidecar networklockdown disarm
sudo demonlock disarm
rac teardown
sudo ./nextdns-sidecar/uninstall.sh
sudo ./wtalk/uninstall.sh
sudo ./multistreamviewer/uninstall.sh
sudo ./stayup/uninstall.sh
./evp/uninstall.sh
sudo ./blockrem/uninstall.sh
sudo ./remote-agent-connector/uninstall.sh
t3 service uninstall
./browser-blitz/browser-blitz/install.sh --uninstall
sudo ./demonlock/uninstall.sh
./gitas/uninstall.sh
```

**Reinstall everything:**
```bash
cd ~/code/minh-qol-utilities && git pull
sudo -v
sudo ./demonlock/install.sh
sudo ./multistreamviewer/install.sh
sudo ./stayup/install.sh
./evp/install.sh
sudo ./blockrem/install.sh
sudo ./remote-agent-connector/install.sh
./wtalk/setup.sh
sudo ./wtalk/install.sh
sudo ./nextdns-sidecar/install.sh --profile-src ~/Downloads/NextDNS*.mobileconfig
./browser-blitz/browser-blitz/install.sh
./scripts/setup-t3.sh
sudo ./demonlock/register-recommended-spares.sh
./gitas/install.sh ~/my-accounts.ini
./bites/setup.sh
```

## The tools

| Tool | What it does | Install | Root? |
|---|---|---|---|
| **demonlock** | conditional locker: location / time / Wi‑Fi-BSSID policy → 10s countdown → force-close GUI apps. Also folds in **settings-guard** (slams the FileVault / Device-Management panes shut) and the internal **admin (sudo) grant/revoke** — the release valve replaces the old `sudome`. And **contentguard**: an on-device vision model that closes adult windows and can lock the Mac. | `sudo ./demonlock/install.sh` | yes |
| **nextdns-sidecar** | NextDNS list manager **+** DNS-bypass `pf` lockdown in one root daemon (`domains block`=no-sudo, `add`=sudo, `delay-add`=no-sudo/lands in 12h; `networklockdown arm/disarm`). Merges the old `nextdns-discipline` + `nextdns-lockdown`. | `sudo ./nextdns-sidecar/install.sh` | yes |
| **remote-agent-connector** | reverse-SSH connector + `rac` CLI so a remote agent can act **as you**: a real terminal, plus GUI/keychain via `rac exec`. Nothing listens inbound. | `sudo ./remote-agent-connector/install.sh` | yes |
| **wtalk** | push-to-talk dictation daemon (Parakeet transcribe + Gemini cleanup); PyInstaller-frozen, sealed, root-owned | `sudo ./wtalk/install.sh` | yes |
| **multistreamviewer** | desktop groups that scope ⌘⇥ + a hold-⌘⌥ overview; never moves windows; `multistreamviewer` CLI | `sudo ./multistreamviewer/install.sh` | yes |
| **stayup** | menu-bar toggle for staying awake with the lid closed (`pmset disablesleep`); `stayup` CLI | `sudo ./stayup/install.sh` | yes |
| **evp** | Ergonomic Video Player: a libmpv video and audio player with the controls below the picture, per-file resume, VSCode-style window restore and the F7/F8/F9 media keys under your control; `evp <file>` CLI | `./evp/install.sh` (no sudo; needs `brew install mpv pkgconf`) | no |
| **blockrem** | scheduled **un-quittable screen blocks** for forced breaks — a root daemon revives a grey full-screen cover + input freeze at each alarm; **fail-open** (a bug always lifts it); managing alarms is no-sudo | `sudo ./blockrem/install.sh` | yes |
| **browser-blitz** | drive your **real, logged-in Chrome** with `agent-browser`: a shim impersonates a Chrome CDP endpoint over an MV3 extension, and each agent session is fenced to its own tab group; `browser-blitz` CLI | `./browser-blitz/browser-blitz/install.sh` | no |
| **pacemaker** | turn a silent long-running command into one that pings you: run it under Monitor and it detaches the job, stays quiet under 60s, then reports elapsed, silence, and whatever the job has written since the last ping. Survives Monitor expiry; `--attach` resumes. **Also runs on Linux.** | `./pacemaker/install.sh` | no |
| **irreproachable** | keep a T3 Code thread working toward a goal: one service; goal prompts after 1m idle, steers every 30m, each taken as the thread's next turn if it is busy; agents acknowledge every message, and a goal whose agent cannot act goes dormant until it can (`irreproachable revive`). The agent ends it with `irreproachable clear`. **Also runs on Linux.** | `./irreproachable/install.sh` | no |
| **sprint** | hold the plan of a big job as a graph of tasks, gates and runs, and refuse the steps that would break it: building on open work, reviewing your own work, closing with a high or medium left; `sprint visualize` draws it. **Also runs on Linux.** | `./sprint/install.sh` | no |
| **gitas** | one git identity manager: per-account name/email/PAT in one 0600 file, routed automatically by remote URL (authorship *and* auth from the same trigger). All GitHub over HTTPS+PAT — no keys, no `gh auth`. **Also runs on Linux.** | `./gitas/install.sh <accounts.ini>` | no |
| **bites** | small visual explanations for agents: one HTML file per bite (d3, SVG, three.js, p5, TikZ, matplotlib, all with LaTeX) built into a standalone click-through page, checked in headless WebKit with a screenshot per beat; `bites` CLI + Bites.app (tabs, `bite://` links). Agents use the `bites` skill. | `./bites/setup.sh` | no |

**T3 Code host (`scripts/setup-t3.sh`).** Agents run in T3 Code. After installing it (the CLI with
`npm i -g t3`, and on a Mac the app with `brew install --cask t3-code`), `./scripts/setup-t3.sh` (`--connect` on
machines other devices must reach) makes the machine a host: T3's own background service (`t3 service install`:
a LaunchAgent on macOS, a systemd user unit with linger on Linux), the environment named after the mad machine
folder, T3's Claude instance wired to the doctrine by `mad update`, pacemaker, irreproachable and sprint installed, the
desktop app turned into a client of the service, and a check thread that proves the doctrine reached Claude.
Idempotent. Restart the server with `t3 service restart`; remove it with `t3 service uninstall`.

**Installers are commonized.** Every `install.sh` is a short manifest over the shared
`scripts/install-lib.sh` (build as you → deploy root-owned → CLI → launchd, **verified running** →
register the demonlock spare); every `uninstall.sh` is one `dl_uninstall_common` call. The shared Swift
plumbing (marker I/O, the delay queue, time parsing, JSON/process/user helpers) lives once in
`MacUtilsCore/` and is linked into demonlock, nextdns-sidecar, and blockrem. There is deliberately
**no top-level all-in-one driver**: each tool is its own install (`sudo ./<tool>/install.sh`, or
`./<tool>/install.sh` for the no-sudo ones), idempotent, and each verifies its own launchd job is
actually *running* before printing ✓. This README is the index and the order.
They don't share one rigid runtime interface — most lockers have `arm`/`disarm`, but wtalk and
browser-blitz don't fit that mold, and that's fine.

**wtalk media auto-pause (optional):** if `nowplaying-cli` is on your `PATH`
(`brew install nowplaying-cli`), wtalk fades the system volume out + pauses whatever's playing when
you start a dictation and fades it back in on stop (decoupled — it only toggles media it actually
paused; no-op if nowplaying-cli isn't installed).

## Fresh-machine setup (in order)

### 1. Base prerequisites (you have admin)
- **Full Xcode, not just the Command Line Tools** — do this FIRST. Install Xcode from the App Store, then:
  ```bash
  xcode-select --install
  sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
  sudo xcodebuild -license accept
  sudo xcodebuild -runFirstLaunch
  ```
  CLT alone is **not enough**. `libSwiftUIMacros.dylib` ships only inside Xcode
  (`Xcode.app/Contents/Developer/Platforms/MacOSX.platform/Developer/usr/lib/swift/host/plugins/`);
  there is no copy anywhere under `/Library/Developer/CommandLineTools`. SwiftUI implements `@State`
  as an attached macro, so with CLT active every `@State` fails with *"external macro implementation
  type 'SwiftUIMacros.StateMacro' could not be found"*, followed by a cascade of `cannot find
  '$foo' in scope` and `cannot assign to property: 'self' is immutable` — all downstream of that one
  missing plugin. Verify with `xcode-select -p` (must print the Xcode path, not CommandLineTools) and
  `xcrun --show-sdk-path`. Needed to build the Swift apps (demonlock, nextdns-sidecar, blockrem,
  multistreamviewer, stayup, remote-agent-connector).
- **A console (GUI) login as you** — the root-run app installers' gui-domain LaunchAgents can't load over plain SSH (the per-user ones from `setup-t3.sh` and `irreproachable/install.sh` can), and the installers now fail loudly when a job doesn't come up. Run installs from a local terminal (or `rac exec`), and reinstall `remote-agent-connector` only from a local terminal — its reinstall kills the tunnel an SSH session rides on.
- **Admin**: you must be in the `admin` group. On a hardened machine that means a live demonlock release-valve grant with enough time left (`demonlock admin-release-valve status`); the grant can be extended while live with `sudo demonlock admin-release-valve i-still-need-sudo "for 1h"`.
- **git identity (gitas)** — `./gitas/install.sh ~/my-accounts.ini` (no sudo). Do this before any git work:
  it purges every other credential store and is what makes `git push` and `gh` authenticate as the right
  account. Copy your filled-in `accounts.ini` onto the machine by hand — PATs are never committed.
- **Homebrew**, then `brew install ffmpeg` — for wtalk.
- **uv:** `curl -LsSf https://astral.sh/uv/install.sh | sh` — for wtalk.
- **Karabiner-Elements** — to bind wtalk's push-to-talk key.
- **Node** — `brew install node` — for browser-blitz (its installer also pulls `@playwright/cli` via npm).
- **T3 Code** — the CLI from Homebrew's npm (`/opt/homebrew/bin/npm i -g t3`) and the app
  (`brew install --cask t3-code`); needed for step 8.
- **Third-party menubar apps you use** *(optional, for step 8)* — Raycast, AltTab, Shottr, Amphetamine,
  BetterDisplay, Scroll Reverser: `register-recommended-spares.sh` can only spare what's installed (it prints ✗ per missing app).
- **NextDNS Encrypted-DNS profile** (for nextdns-sidecar's `networklockdown`): log in at <https://apple.nextdns.io> (a browser step) and download your `.mobileconfig` — it lands as `~/Downloads/NextDNS (<id>).mobileconfig` — the nextdns-sidecar installer hardens it (`--profile-src`) and prints the `open` lines to install it in System Settings ▸ General ▸ Device Management. Pass credentials via `--credentials-file <0600 file with PROFILE=… / API_KEY=…>` so the profile ID (a credential) never sits on argv. *(nextdns-sidecar refuses to `arm` without the profile — arming would strand all DNS.)*
- *(Optional)* **Pluckeye** — an extra layer; the lockers' real teeth is demonlock's admin-release-valve delay.

### 2. Install (each app is `sudo ./<app>/install.sh`)
`git clone https://github.com/MT-GoCode/minh-qol-utilities.git ~/code/minh-qol-utilities && cd ~/code/minh-qol-utilities`
(https — a fresh machine has no SSH key yet), then, in this order:

1. **demonlock** — `sudo ./demonlock/install.sh` → `demonlock perm-ask` (grant **Location → Always**, **Accessibility** and **Screen Recording**, the last two for settings-guard and contentguard) → `demonlock scan` / `demonlock zones` / `sudo demonlock setpolicy '…'` → `sudo demonlock arm`. Configure the admin release valve (`sudo demonlock admin-release-valve set-gate-policy/set-delay/set-max-request-duration`) so you can get sudo back without holding a password. For **contentguard**: `sudo demonlock contentguard setup` (a 9 GB download), then `set-config` with your own config. There is none in this repo.
2. **nextdns-sidecar** — `sudo ./nextdns-sidecar/install.sh --profile-src ~/Downloads/NextDNS*.mobileconfig` (enter your Profile ID + API key; it hardens that profile and prints the two `open` lines — approve both in Settings ▸ Device Management) → confirm with `nextdns-sidecar networklockdown status` → `nextdns-sidecar networklockdown arm`. (`nextdns-sidecar domains test <domain>` checks whether a domain is blocked.)
3. **wtalk** — `cd wtalk && ./setup.sh` (venv+deps+ffmpeg) → `sudo ./install.sh` (PyInstaller-freeze, sign, deploy **root-owned** to `/Applications`, seed `~/.wtalk`) → put your Gemini key in `~/.wtalk/.env` → `wtalk restart` → bind a key in Karabiner to `/usr/local/bin/wtalk toggle` → grant **Microphone + Accessibility**.
4. **multistreamviewer / stayup** — `sudo ./multistreamviewer/install.sh`, `sudo ./stayup/install.sh` (each builds, signs, deploys root-owned, and registers itself as a demonlock spare).
5. **blockrem** — `sudo ./blockrem/install.sh` → `blockrem perm-ask` (Accessibility, for the input freeze) → `blockrem set …` / `blockrem list`. Alarm management is no-sudo.
6. **remote-agent-connector** *(optional)* — `sudo ./remote-agent-connector/install.sh`, then Dock ▸ Get Permissions and `rac setup`.
7. **browser-blitz** *(optional, no sudo)* — `./browser-blitz/browser-blitz/install.sh` deploys the shim + CLI + extension to `~/.local/lib/browser-blitz` (nothing runs from the checkout; `git pull && ./install.sh` redeploys and restarts the shim), then load the extension once per Chrome profile you want to drive: `chrome://extensions` → Developer mode → **Load unpacked** → `~/.local/lib/browser-blitz/extension`.
8. **T3 Code host** (required) — `./scripts/setup-t3.sh`; then, optionally, `sudo ./demonlock/register-recommended-spares.sh` (spares karabiner/alttab/raycast/etc.).

### 2b. The clicks only a human can do (once per machine)
System Settings ▸ Privacy & Security: **Location Services** → Demonlock: *Always* · **Accessibility** →
Demonlock, Blockrem, multistreamviewer, wtalk, RemoteAgentConnector · **Screen Recording** →
Demonlock, multistreamviewer, RemoteAgentConnector · **Microphone** → wtalk · **Automation** → RemoteAgentConnector ·
**Input Monitoring** + the driver-extension approval → Karabiner-Elements. Then General ▸ Device
Management → install the two NextDNS profiles; Karabiner → a rule `F5 → /usr/local/bin/wtalk toggle`;
Chrome → Load unpacked (above); `rac setup` once MIDDLEMAN is reachable.

### 3. Only then harden
Verify each tool's `status`. *Then* drop your daily admin with `demonlock nosudo` (re-login to fully
apply). Because there's **no held password**, keep a second admin recovery path (a spare admin
account, or macOS Recovery) until you've confirmed the release valve grants admin back after its
delay.

## Credentials (never in this repo)
Installers scaffold these on the target Mac; you fill them in:
| File | Created by | You |
|---|---|---|
| `/usr/local/etc/nextdns-sidecar/credentials` | nextdns-sidecar install | enter Profile ID + API key at the prompt |
| `~/.wtalk/.env` | wtalk `sudo ./install.sh` (template, user-owned `600`) | paste Gemini/Groq/HF keys |

(demonlock no longer holds a password anywhere — admin is granted only by the delay-gated release
valve, which edits the `admin` group directly.)

## TCC permissions — human-click only
**Location** → demonlock · **Accessibility** → demonlock (settings-guard, contentguard) + wtalk · **Screen Recording** →
demonlock (contentguard) · **Microphone** → wtalk. macOS won't let a script grant these; you click them once per machine (`demonlock perm-ask`
opens the demonlock panes).

Only the tools that build macOS `.app`s sign anything (nextdns-sidecar ships a plain CLI binary — no
signing; the bash tools don't sign). They all call the **same** ladder, `signing-ladder.sh`, which
chooses best-first and prints the choice at install:

1. **Developer ID Application** — if one's in your login keychain. Apple-rooted; the TCC grant
   persists across rebuilds and survives cert expiry (secure timestamp). *Get one (optional):* a
   paid Apple Developer account, then Xcode ▸ Settings ▸ Accounts ▸ Manage Certificates ▸ ＋ ▸
   Developer ID Application.
2. **Stable self-signed** (`Mac Utils Local Signing`) — created automatically when you have no
   Developer ID. Grant still persists across rebuilds; no Apple account.
3. **Ad-hoc** — last resort; works, but the grant resets each rebuild.

Override with `CODESIGN_IDENTITY="…"`.

## JAMF / MDM caveats (org policy — can't be fixed in code)
- A managed **content/network filter or pinned DNS** will fight nextdns-sidecar's `pf` lockdown + DoH profile.
- **PPPC** profiles can deny or lock the TCC grants above → the lockers fail-closed, wtalk can't record.
- An MDM-managed **admin group** can revert demonlock's release-valve admin grant/revoke.
- Restrictions on third-party **LaunchDaemons**, or a notarization-required **Gatekeeper** policy, can block the daemons/apps.

These need the org to allowlist the tools (and stable signing identities) — not something the installers can force.

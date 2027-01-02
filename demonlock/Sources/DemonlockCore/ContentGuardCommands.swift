import Foundation
import MacUtilsCore

private let contentGuardUsage = """
usage:
  demonlock contentguard status                 # armed or not, what it does at which score, and whether it is really checking
  demonlock contentguard arm                    # on, any time and anywhere (no sudo; tightening). Calls off a pending disarm
  demonlock contentguard test                   # watch in this terminal and only notify. Nothing is closed or locked
  sudo demonlock contentguard disarm            # off now
  demonlock contentguard delay-disarm [--in <dur>] [--re-arm <dur>]
                                                # off after the delay (no sudo). --in waits longer than the delay, never
                                                # shorter. --re-arm turns it back on that long after. Without it, it stays off
  demonlock contentguard delay-disarm abort     # call the pending disarm off
  sudo demonlock contentguard set-delay "<dur>" # the delay, 12h unless you change it
  sudo demonlock contentguard set-config <file> # what to look for and what to do about it. Checked before it lands
  sudo demonlock contentguard setup             # get the model (9 GB download, 3.6 GB kept)
  (the config in use is at "\(Paths.cgConfigFile)")
"""

/// `test` and `setup` need the model, so the ContentGuardEngine target answers those before demonlockMain is reached.
func runContentGuard(_ args: [String]) {
    let rest = Array(args.dropFirst())
    switch args.first ?? "status" {
    case "status", "show", "--status": contentGuardStatus()
    case "arm":                        contentGuardArm()
    case "disarm":                     contentGuardDisarm()
    case "delay-disarm":               contentGuardDelayDisarm(rest)
    case "set-delay":                  contentGuardSetDelay(rest.joined(separator: " "))
    case "set-config":                 contentGuardSetConfig(rest.first)
    case "help", "--help", "-h":       print(contentGuardUsage)
    default: fail("✗ unknown subcommand '\(args[0])'\n" + contentGuardUsage)
    }
}

// MARK: - status

private func contentGuardStatus() {
    guard let s = StateStore.read(), let status = s.contentGuard else {
        print("contentguard: no state yet — is the enforcer running?")
        return
    }
    print(contentGuardLines(status, disarm: s.contentGuardDisarm))
}

/// The ContentGuard section of `demonlock status`.
func contentGuardLines(_ g: ContentGuardStatus, disarm: DelayQueue.QStatus?) -> String {
    let now = nowEpoch()
    var L = ["\n  contentguard  : " + (g.armed ? "ARMED" : g.blockers.isEmpty ? "DISARMED" : "NOT SET UP")]
    func add(_ line: String) { L.append("                  " + line) }
    for b in g.blockers { add("needs: " + b) }
    if let p = g.configProblem, g.blockers.isEmpty { add("⚠️  the edited config is broken, so the last good one is still in use: " + p) }
    if let e = g.reArmEpoch { add("back on \(TimeSpec.fmtWhen(e)) (in \(TimeSpec.fmtLeft(e - now)))") }
    for l in g.levels {
        add("\(Int((l.above * 100).rounded()))% and up: closes the window" + (l.lockoutSeconds > 0 ? ", then locks the Mac for \(TimeSpec.fmtLeft(Double(l.lockoutSeconds)))" : ""))
    }
    if g.armed {
        if let b = g.beat, now - b.guardTs < 10, b.screenRecording, b.accessibility, let c = b.checkedAt, now - c < 30 {
            add("checking, last check \(Int(max(0, now - c)))s ago")
        } else { add("⚠️  " + (g.beat.map { now - $0.guardTs < 10 && $0.checkedAt == nil && $0.screenRecording && $0.accessibility } ?? false
                               ? "starting" : GuardWatch.why(g.beat, now: now))) }
        if let u = g.lockUntilEpoch { add("LOCKED for another \(TimeSpec.fmtLeft(u - now))") }
    }
    add("delay-disarm waits \(TimeSpec.fmtLeft(g.delaySec))")
    if let q = disarm, let lines = queueStatusLines("contentguard", q, abortCmd: "demonlock contentguard delay-disarm abort") { L.append(lines) }
    return L.joined(separator: "\n")
}

// MARK: - arm / disarm

/// Everything that would leave it armed and not working. The permissions are the agent's: it is the same signed app.
private func contentGuardBlockers(_ snap: StateSnapshot?) -> [String] {
    let perms = AgentPerms.from(snap?.health)
    return ContentGuard.blockers()
        + (perms.screenRecording ? [] : ["Screen Recording not granted — it can't see the windows (`demonlock perm-ask`)"])
        + (perms.accessibility ? [] : ["Accessibility not granted — it can't close them (`demonlock perm-ask`)"])
}

private func contentGuardArm() {
    let blockers = contentGuardBlockers(StateStore.read())
    if !blockers.isEmpty { fail("✗ refusing to arm ContentGuard — fix these first:\n    • " + blockers.joined(separator: "\n    • ")) }
    // Root's own marker would fail the inbox's owner check, so root arms directly.
    if geteuid() == 0 { ContentGuard.arm(now: nowEpoch()) } else { dropDelayMarker(Paths.cgArmMarker) }
    for _ in 0 ..< 50 {  // the daemon ticks every second
        if ContentGuard.isArmed(), EpochFile.read(Paths.cgReArmFile) == nil { break }
        usleep(100_000)
    }
    guard ContentGuard.isArmed() else { fail("✗ not armed — the enforcer did not take the request. Is it running? (`demonlock status`)") }
    print("✓ ContentGuard is ARMED, any time and anywhere. It needs about half a minute to load.")
    print("  the way back without sudo: `demonlock contentguard delay-disarm`")
}

private func contentGuardDisarm() {
    requireRoot("contentguard disarm")
    do { try ContentGuard.setArmed(false) } catch { fail("✗ couldn't disarm: \(error)") }
    ContentGuard.disarmQueue().rootCancel(keys: ["disarm"], now: nowEpoch(), reason: "disarmed with sudo")
    print("✓ ContentGuard is DISARMED, until you arm it again.")
}

// MARK: - delay-disarm

/// The durations may come as one argument or several: `--in 14h 30m --re-arm 3h`. Throws on anything else.
func parseDelayDisarm(_ args: [String]) throws -> ContentGuard.DisarmRequest {
    var request = ContentGuard.DisarmRequest(), flag: String?, text: [String: String] = [:]
    for a in args {
        if a.hasPrefix("--") {
            guard a == "--in" || a == "--re-arm" else { throw ParseError(message: "unknown option '\(a)'") }
            guard text[a] == nil else { throw ParseError(message: "\(a) is given twice") }
            flag = a; text[a] = ""
        } else if let flag { text[flag]! += a } else { throw ParseError(message: "unexpected '\(a)'") }
    }
    func seconds(_ flag: String) throws -> Double? {
        guard let t = text[flag] else { return nil }
        guard let s = TimeSpec.parseDuration(t), s > 0 else { throw ParseError(message: "\(flag) needs a duration like 3h or 1h 30m") }
        return s
    }
    request.inSec = try seconds("--in"); request.reArmSec = try seconds("--re-arm")
    return request
}

private func contentGuardDelayDisarm(_ args: [String]) {
    if handleRequestFlags(args, usage: contentGuardUsage, abortMarker: Paths.cgDisarmAbortMarker, status: contentGuardStatus) { return }
    let request: ContentGuard.DisarmRequest
    do { request = try parseDelayDisarm(args) } catch { fail("✗ \(error)\n" + contentGuardUsage) }
    guard ContentGuard.isArmed() else { fail("✗ ContentGuard isn't armed, so there is nothing to turn off.") }
    let delay = Settings.load().contentGuardDelaySec
    if let asked = request.inSec, asked < delay {
        print("  note: --in \(TimeSpec.fmtLeft(asked)) is shorter than the \(TimeSpec.fmtLeft(delay)) delay, so the delay counts.")
    }
    let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
    if let old = ContentGuard.disarmQueue().status().rows.first {
        print("  note: a disarm for \(TimeSpec.fmtWhen(old.applyAt)) is already pending. A different one replaces it and starts the wait again.")
    }
    dropDelayMarker(Paths.cgDisarmMarker, payload: String(decoding: try! encoder.encode(request), as: UTF8.self))
    // Only once root has it: a request and its abort that arrive in the same tick would leave the request standing.
    var queued: Double?
    for _ in 0 ..< 50 {
        queued = FileManager.default.fileExists(atPath: Paths.cgDisarmMarker) ? nil : ContentGuard.disarmQueue().status().rows.first?.applyAt
        if queued != nil { break }
        usleep(100_000)
    }
    guard let off = queued else { fail("✗ not queued — the enforcer did not take the request. Is it running? (`demonlock status`)") }
    print("✓ ContentGuard turns off \(TimeSpec.fmtWhen(off)) (in \(TimeSpec.fmtLeft(off - nowEpoch())))"
          + (request.reArmSec.map { ", and back on \(TimeSpec.fmtWhen(off + $0))." } ?? ", and stays off until you arm it."))
    print("  watch it: `demonlock contentguard status`  ·  call it off: `demonlock contentguard delay-disarm abort`")
}

private func contentGuardSetDelay(_ text: String) {
    requireRoot("contentguard set-delay")
    guard let secs = TimeSpec.parseDuration(text), secs > 0 else { fail("✗ bad delay — e.g. \"12h\" or \"1h 30m\".") }
    Settings.mutate { $0.contentGuardDelaySec = secs }
    print("✓ contentguard delay set to \(TimeSpec.fmtLeft(secs)). A disarm that is already pending keeps its time.")
}

// MARK: - config

private func contentGuardSetConfig(_ path: String?) {
    requireRoot("contentguard set-config")
    guard let path else { fail("✗ usage: sudo demonlock contentguard set-config <file>") }
    let config: ContentGuardConfig
    do {
        config = try ContentGuard.readConfig(path)
        try FileManager.default.contents(atPath: path)!.write(to: URL(fileURLWithPath: Paths.cgConfigFile), options: .atomic)
    } catch { fail("✗ not installed: \(error)") }
    chmod(Paths.cgConfigFile, 0o644)
    print("✓ config installed: \(config.questions.count) questions, \(config.enforcement.count) levels. ContentGuard uses it within seconds.")
}

import Foundation
import MacUtilsCore

// MARK: - Config (contentguard.json, root-owned)

/// What ContentGuard looks for and what it does about it. There is NO default: the questions are personal and this repo is
/// public, so a fresh install has no config and refuses to arm. README, "contentguard", describes every field.
package struct ContentGuardConfig: Codable, Equatable {
    package struct Option: Codable, Equatable {
        package var name, meaning: String
        package var adult: Bool

        package init(name: String, meaning: String, adult: Bool) { (self.name, self.meaning, self.adult) = (name, meaning, adult) }
    }

    package struct Question: Codable, Equatable {
        package var question: String
        /// How much this question's answer counts.
        package var weight: Double
        /// Without the picture it reads only the app and the window title. The model recognizes far more names that way.
        package var picture: Bool
        /// The model reads only the meanings. The names are for people.
        package var options: [Option]

        package init(question: String, weight: Double, picture: Bool, options: [Option]) {
            (self.question, self.weight, self.picture, self.options) = (question, weight, picture, options)
        }
    }

    /// Every level closes the window. Then the Mac is locked for `lockoutSeconds`, or not at all if that is 0.
    package struct Level: Codable, Equatable {
        package var above: Double
        package var lockoutSeconds: Int
    }

    /// What happens to a window from which score (0 to 1). Only the highest level it reaches applies.
    package var enforcement: [Level]
    /// Checks in a row a window must reach a level for it to apply. The lowest of their scores decides.
    package var hitsInARow: Int
    /// The pause between checks is random between these two.
    package var minSeconds, maxSeconds: Double
    /// A window that keeps changing but scores safe, under one title, may sit out up to this many checks, unless it is the one in use.
    package var maxSkips: Int
    /// Larger windows are shrunk to this many megapixels.
    package var megapixels: Double
    /// Apps never looked at, by bundle identifier.
    package var skipApps: [String]
    /// Apps whose small windows without a title are not looked at: a browser titles every page, so those are its menus.
    package var skipUntitledApps: [String]
    /// Asked one by one about each window. A question's answer is the share the model gives to its adult options.
    package var questions: [Question]
    /// Moves every score: below 0 towards safe, above 0 towards adult.
    package var bias: Double
    /// Most windows are plainly fine, and one question settles that: when the first answer is below this, the others are not asked
    /// and it is the score. 0 always asks them all.
    package var enoughBelow: Double

    /// The most options the model can tell apart.
    package static let maxOptions = 26
    /// The same as blockrem's: it bounds how long a typo can lock the Mac.
    package static let maxLockout = 3600

    package func level(_ score: Double) -> Level? {
        enforcement.filter { score >= $0.above }.max { $0.above < $1.above }
    }

    /// Logistic regression: the answers' log odds add up, each times its weight, plus the bias. So a sure answer counts for more than
    /// an unsure one, and questions that agree make the score surer than any one of them.
    package func score(_ answers: [Double]) -> Double {
        if answers[0] < enoughBelow { return answers[0] }
        let odds = answers.map { answer in
            let bounded = min(max(answer, 1e-3), 1 - 1e-3)  // or one certain answer would outvote all the others
            return log(bounded / (1 - bounded))
        }
        return 1 / (1 + exp(-zip(odds, questions).reduce(bias) { $0 + $1.0 * $1.1.weight }))
    }

    /// Everything wrong with it, at once.
    var problems: [String] {
        var p: [String] = []
        if enforcement.isEmpty { p.append("enforcement needs at least one level") }
        if Set(enforcement.map(\.above)).count != enforcement.count { p.append("two enforcement levels have the same \"above\"") }
        for l in enforcement {
            if !(l.above > 0 && l.above <= 1) { p.append("above is \(l.above), and must be over 0 and at most 1") }
            if !(0 ... Self.maxLockout).contains(l.lockoutSeconds) { p.append("lockoutSeconds is \(l.lockoutSeconds), and must be 0 to \(Self.maxLockout)") }
        }
        if hitsInARow < 1 { p.append("hitsInARow must be 1 or more") }
        if maxSkips < 0 { p.append("maxSkips must be 0 or more") }
        if !(minSeconds >= 0 && minSeconds <= maxSeconds) { p.append("minSeconds must be 0 or more and at most maxSeconds") }
        if maxSeconds > 60 { p.append("maxSeconds is \(maxSeconds), and must be at most 60") }
        if !(megapixels > 0) { p.append("megapixels must be over 0") }
        if !(enoughBelow >= 0 && enforcement.allSatisfy { enoughBelow < $0.above }) { p.append("enoughBelow must be 0 or more and below every level") }
        if questions.isEmpty { p.append("there are no questions") }
        for q in questions {
            let name = "question \"\(q.question.prefix(40))\""
            if !(q.weight > 0) { p.append("\(name) needs a weight over 0") }
            if Set(q.options.map(\.adult)).count != 2 { p.append("\(name) needs both adult and safe options") }
            if q.options.count > Self.maxOptions { p.append("\(name) has \(q.options.count) options, and \(Self.maxOptions) is the most") }
        }
        return p
    }
}

// MARK: - Sign of life (ContentGuard → root, over the same cdhash-checked socket as the agent's feed)

/// Sent every second by the process that does the checking. Only our own signed binary can send it, so a dummy cannot stand in.
package struct GuardBeat: Codable {
    package var guardTs: Double
    /// When the last check finished. It stands still when the process is alive but stuck, or may not see the screen.
    package var checkedAt: Double?
    package var screenRecording: Bool
    package var accessibility: Bool
    /// The end of the lockout that is showing, if any. Root remembers it, so that killing the process does not end it.
    package var lockUntil: Double?

    package init(guardTs: Double, checkedAt: Double?, screenRecording: Bool, accessibility: Bool, lockUntil: Double?) {
        (self.guardTs, self.checkedAt, self.screenRecording, self.accessibility, self.lockUntil)
            = (guardTs, checkedAt, screenRecording, accessibility, lockUntil)
    }
}

// MARK: - Published status

struct ContentGuardStatus: Codable {
    var armed: Bool
    /// Why it may not be armed: no config, a broken one, or no model. Empty when it is ready.
    var blockers: [String]
    /// Set when contentguard.json is broken but a good one from before is still in use.
    var configProblem: String?
    var levels: [ContentGuardConfig.Level]
    var reArmEpoch: Double?
    var lockUntilEpoch: Double?
    var delaySec: Double
    var beat: GuardBeat?
}

// MARK: - Root side

package enum ContentGuard {
    /// Payload of a delayed disarm. `inSec` can only lengthen the wait.
    struct DisarmRequest: Codable, Equatable {
        var inSec: Double?
        var reArmSec: Double?
    }

    /// Reads and checks a config file. The error lists everything wrong with it.
    package static func readConfig(_ path: String) throws -> ContentGuardConfig {
        guard let data = FileManager.default.contents(atPath: path) else { throw ParseError(message: "there is no config at \(path)") }
        let config: ContentGuardConfig
        do { config = try JSONDecoder().decode(ContentGuardConfig.self, from: data) } catch {
            throw ParseError(message: "\(path) is not a ContentGuard config: \(describe(error))")
        }
        if !config.problems.isEmpty { throw ParseError(message: "\(path): " + config.problems.joined(separator: "; ")) }
        return config
    }

    private static func describe(_ error: Error) -> String {
        func path(_ c: DecodingError.Context) -> String { c.codingPath.map { $0.intValue.map { "[\($0)]" } ?? $0.stringValue }.joined(separator: ".") }
        switch error as? DecodingError {
        case .keyNotFound(let key, let c)?: return "\"\(key.stringValue)\" is missing" + (c.codingPath.isEmpty ? "" : " in \(path(c))")
        case .typeMismatch(_, let c)?, .valueNotFound(_, let c)?: return "\(path(c)): \(c.debugDescription)"
        default: return "it is not valid JSON"
        }
    }

    /// Nil unless the flag file says "1". A missing file means a demonlock from before ContentGuard, which never armed it.
    package static func isArmed(_ path: String = Paths.cgArmedFile) -> Bool {
        (try? String(contentsOfFile: path, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) == "1"
    }

    static func modelIsReady() -> Bool { FileManager.default.fileExists(atPath: Paths.cgModelReadyFile) }

    /// What stands between this Mac and arming, apart from the permissions. The config in use counts, not a broken newer one.
    package static func blockers() -> [String] {
        var b: [String] = []
        if !FileManager.default.fileExists(atPath: Paths.cgActiveConfigFile) {
            do { _ = try readConfig(Paths.cgConfigFile) } catch { b.append("\(error) — `sudo demonlock contentguard set-config <file>`") }
        }
        if !modelIsReady() { b.append("the model is not installed — `sudo demonlock contentguard setup`") }
        return b
    }

    static func setArmed(_ on: Bool) throws {
        try (on ? "1" : "0").write(toFile: Paths.cgArmedFile, atomically: true, encoding: .utf8)
        try EpochFile.write(nil, to: Paths.cgReArmFile)
        if !on { try EpochFile.write(nil, to: Paths.cgLockFile) }
    }

    static func disarmQueue() -> DelayQueue {
        DelayQueue(kind: "contentguard-disarm", store: .file(Paths.cgPendingFile, legacyDecode: nil),
                   requestMarker: Paths.cgDisarmMarker, abortMarker: Paths.cgDisarmAbortMarker,
                   onFailure: .drop, payloadIsJSON: true, auditLog: Paths.queueAuditLog)
    }

    static func decode(_ line: String) -> DisarmRequest? { try? JSONDecoder().decode(DisarmRequest.self, from: Data(line.utf8)) }

    /// How long a request waits: the set delay, or longer if it asked for longer.
    static func wait(_ r: DisarmRequest, delaySec: Double) -> Double { max(delaySec, r.inSec ?? 0) }

    /// When an armed ContentGuard comes back on by itself, as the queue applies a due disarm.
    static func reArmDate(_ r: DisarmRequest, landedAt now: Double) -> Date? { r.reArmSec.map { Date(timeIntervalSince1970: now + $0) } }

    /// The last valid config is the one in use, so a broken edit changes nothing. Returns what is wrong with the newest one.
    static func publishConfig(from edited: String = Paths.cgConfigFile, to active: String = Paths.cgActiveConfigFile) -> String? {
        do {
            _ = try readConfig(edited)
            let new = FileManager.default.contents(atPath: edited)
            if let new, new != FileManager.default.contents(atPath: active) {
                try new.write(to: URL(fileURLWithPath: active), options: .atomic)
                chmod(active, 0o644)
            }
            return nil
        } catch { return "\(error)" }
    }

    /// One tick, whoever is logged in: config, the no-sudo arm, a delayed disarm, the re-arm after it, and a running lockout.
    static func tick(now: Double, enforcedUID: uid_t?, delaySec: Double, beat: GuardBeat?) -> (ContentGuardStatus, DelayQueue.QStatus) {
        let problem = publishConfig(), blockers = blockers(), q = disarmQueue()
        if let euid = enforcedUID, MarkerIO.consumeFlag(Paths.cgArmMarker, enforcedUID: euid) {
            if blockers.isEmpty {
                arm(now: now)
            } else { logStderr("contentguard: refused to arm — " + blockers.joined(separator: "; ")) }
        }
        let valid: (String) -> Bool = { decode($0) != nil }
        q.consumeMarkers(now: now, enforcedUID: enforcedUID, delaySec: { wait(decode($0) ?? DisarmRequest(), delaySec: delaySec) },
                         key: { _ in "disarm" }, validate: { valid($0) && isArmed() })
        let queue = q.applyDue(now: now, validate: valid) { due in
            Dictionary(uniqueKeysWithValues: due.map { d in
                do {
                    try setArmed(false)
                    if let back = decode(d.payload).flatMap({ reArmDate($0, landedAt: now) }) { try EpochFile.write(back, to: Paths.cgReArmFile) }
                    return (d.key, (true, nil))
                } catch { return (d.key, (false, "\(error)")) }
            })
        }
        if let back = EpochFile.read(Paths.cgReArmFile), now >= back.timeIntervalSince1970 { arm(now: now) }
        if let until = beat?.lockUntil, isArmed(), until > now, until < now + Double(ContentGuardConfig.maxLockout) + 5,
           abs((EpochFile.read(Paths.cgLockFile)?.timeIntervalSince1970 ?? 0) - until) > 1 {
            try? EpochFile.write(Date(timeIntervalSince1970: until), to: Paths.cgLockFile)
        }
        let lock = EpochFile.read(Paths.cgLockFile)?.timeIntervalSince1970
        return (ContentGuardStatus(armed: isArmed(), blockers: blockers, configProblem: problem,
                                   levels: (try? readConfig(Paths.cgActiveConfigFile))?.enforcement.sorted { $0.above < $1.above } ?? [],
                                   reArmEpoch: EpochFile.read(Paths.cgReArmFile)?.timeIntervalSince1970,
                                   lockUntilEpoch: lock.flatMap { $0 > now ? $0 : nil }, delaySec: delaySec, beat: beat), queue)
    }

    /// Arming tightens, so it also calls off a pending disarm.
    static func arm(now: Double) {
        disarmQueue().rootCancel(keys: ["disarm"], now: now, reason: "armed")
        do { try setArmed(true); logStderr("contentguard: ARMED") } catch { logStderr("contentguard: could not arm: \(error)") }
    }
}

// MARK: - Watch (root): is it really checking?

/// Counts only the seconds this Mac was awake, so waking from a night's sleep never looks like a dead ContentGuard.
struct GuardWatch {
    /// Silent this long, its launchd job is loaded and started again, at most this often.
    static let restartAfter = 25.0
    /// Not checking for this long while armed, demonlock treats it like being out of policy.
    static let blockAfter = 120.0

    private(set) var silent = 0.0      // since the last sign of life
    private(set) var unchecked = 0.0   // since the last finished check
    private var lastTick: Double?
    private var nextRestart = 0.0

    var isDown: Bool { unchecked >= Self.blockAfter }

    /// Returns whether to restart the job now.
    mutating func tick(now: Double, armed: Bool, beat: GuardBeat?) -> Bool {
        let step = min(max(now - (lastTick ?? now), 0), 5)
        lastTick = now
        guard armed else { self = GuardWatch(lastTick: now); return false }
        silent = (beat.map { now - $0.guardTs < 5 } ?? false) ? 0 : silent + step
        unchecked = (beat?.checkedAt.map { now - $0 < 30 } ?? false) ? 0 : unchecked + step
        guard silent >= Self.restartAfter, now >= nextRestart else { return false }
        nextRestart = now + Self.restartAfter + 5
        return true
    }

    init(lastTick: Double? = nil) { self.lastTick = lastTick }

    static func why(_ beat: GuardBeat?, now: Double) -> String {
        guard let beat, now - beat.guardTs < 30 else { return "ContentGuard is armed but not running" }
        if !beat.screenRecording { return "ContentGuard is armed but may not see the screen (demonlock perm-ask)" }
        if !beat.accessibility { return "ContentGuard is armed but may not close windows (demonlock perm-ask)" }
        return "ContentGuard is armed but has stopped checking"
    }
}

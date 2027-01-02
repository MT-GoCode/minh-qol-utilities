import XCTest
import MacUtilsCore
@testable import DemonlockCore

final class ContentGuardTests: XCTestCase {
    var dir = ""
    var uid: uid_t { getuid() }

    override func setUpWithError() throws {
        dir = NSTemporaryDirectory() + "cg-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    }
    override func tearDown() { try? FileManager.default.removeItem(atPath: dir) }

    let good = """
        {"enforcement": [{"above": 0.5, "lockoutSeconds": 0}, {"above": 0.9, "lockoutSeconds": 600}],
         "hitsInARow": 2, "minSeconds": 2, "maxSeconds": 3, "maxSkips": 3, "megapixels": 0.7, "skipApps": [], "skipUntitledApps": [],
         "bias": 0, "enoughBelow": 0, "questions": [{"question": "Is it a cat?", "weight": 1, "picture": true, "options": [
            {"name": "yes", "meaning": "A cat", "adult": true}, {"name": "no", "meaning": "Anything else", "adult": false}]}]}
        """

    func read(_ text: String) throws -> ContentGuardConfig {
        try text.write(toFile: dir + "/c.json", atomically: true, encoding: .utf8)
        return try ContentGuard.readConfig(dir + "/c.json")
    }

    // MARK: config

    /// One row per way to get it wrong. Each names the words the error has to contain, so that he can find the mistake.
    func testEveryBrokenConfigIsRefusedWithItsReason() throws {
        XCTAssertEqual(try read(good).enforcement.count, 2)
        let option = #"{"name": "yes", "meaning": "A cat", "adult": true},"#
        for (from, to, reason) in [
            ("{\"enforcement\"", "{{\"enforcement\"", "not valid JSON"),
            ("\"maxSkips\": 3,", "", "\"maxSkips\" is missing"),
            ("\"picture\": true,", "", "questions.[0]"),
            ("\"megapixels\": 0.7", "\"megapixels\": \"big\"", "megapixels"),
            ("\"above\": 0.5", "\"above\": 50", "above is 50"),
            ("\"above\": 0.5", "\"above\": 0", "above is 0"),
            ("\"above\": 0.5", "\"above\": 0.9", "the same \"above\""),
            ("600", "3601", "lockoutSeconds is 3601"),
            ("600", "-1", "lockoutSeconds is -1"),
            ("\"hitsInARow\": 2", "\"hitsInARow\": 0", "hitsInARow"),
            ("\"minSeconds\": 2", "\"minSeconds\": 4", "minSeconds"),
            ("\"maxSeconds\": 3", "\"maxSeconds\": 3000", "maxSeconds is 3000"),
            ("\"maxSkips\": 3", "\"maxSkips\": -1", "maxSkips"),
            ("\"megapixels\": 0.7", "\"megapixels\": 0", "megapixels must"),
            ("\"enoughBelow\": 0", "\"enoughBelow\": 0.5", "enoughBelow"),
            ("\"weight\": 1", "\"weight\": 0", "weight over 0"),
            ("\"adult\": true", "\"adult\": false", "both adult and safe"),
            (option, String(repeating: option, count: 26), "27 options"),
        ] {
            XCTAssertTrue(good.contains(from), from)
            XCTAssertThrowsError(try read(good.replacingOccurrences(of: from, with: to)), reason) {
                XCTAssertTrue("\($0)".contains(reason), "\($0) does not say: \(reason)")
            }
        }
        XCTAssertThrowsError(try ContentGuard.readConfig(dir + "/none.json"))
    }

    func testEverythingWrongIsListedAtOnce() {
        let bad = good.replacingOccurrences(of: "600", with: "9999").replacingOccurrences(of: "\"hitsInARow\": 2", with: "\"hitsInARow\": 0")
        XCTAssertThrowsError(try read(bad)) {
            XCTAssertTrue("\($0)".contains("9999") && "\($0)".contains("hitsInARow"))
        }
    }

    func testOnlyTheHighestLevelReachedApplies() throws {
        let config = try read(good)
        XCTAssertNil(config.level(0.49))
        XCTAssertEqual(config.level(0.5)?.lockoutSeconds, 0)
        XCTAssertEqual(config.level(0.89)?.lockoutSeconds, 0)
        XCTAssertEqual(config.level(0.9)?.lockoutSeconds, 600)
    }

    func testQuestionsThatAgreeMakeTheScoreSurer() throws {
        var config = try read(good)
        XCTAssertEqual(config.score([0.8]), 0.8, accuracy: 1e-9)
        config.questions.append(config.questions[0])
        XCTAssertEqual(config.score([0.8, 0.8]), 16.0 / 17, accuracy: 1e-9)   // 4:1 twice is 16:1
        XCTAssertEqual(config.score([0.8, 0.2]), 0.5, accuracy: 1e-9)
        config.questions[1].weight = 0.5
        XCTAssertEqual(config.score([0.8, 0.8]), 8.0 / 9, accuracy: 1e-9)
        config.bias = -log(8)
        XCTAssertEqual(config.score([0.8, 0.8]), 0.5, accuracy: 1e-9)
        config.enoughBelow = 0.1
        XCTAssertEqual(config.score([0.09]), 0.09)                              // the second one was not asked
        XCTAssertEqual(config.score([0.1, 0.9]), 1 / (1 + 9.0 / 3 * 8), accuracy: 1e-9)
        XCTAssertLessThan(config.score([0, 1]), 1)                             // nothing is ever certain
    }

    /// A broken edit changes nothing, and says what is wrong. A good one replaces what is in use.
    func testABrokenEditKeepsTheLastGoodConfig() throws {
        let edited = dir + "/edited.json", active = dir + "/active.json"
        func publish(_ text: String) throws -> String? {
            try text.write(toFile: edited, atomically: true, encoding: .utf8)
            return ContentGuard.publishConfig(from: edited, to: active)
        }
        XCTAssertNotNil(ContentGuard.publishConfig(from: edited, to: active))
        XCTAssertFalse(FileManager.default.fileExists(atPath: active))
        XCTAssertNil(try publish(good))
        XCTAssertEqual(try ContentGuard.readConfig(active).hitsInARow, 2)
        XCTAssertNotNil(try publish("{"))
        XCTAssertEqual(try ContentGuard.readConfig(active).hitsInARow, 2)
        XCTAssertNil(try publish(good.replacingOccurrences(of: "\"hitsInARow\": 2", with: "\"hitsInARow\": 5")))
        XCTAssertEqual(try ContentGuard.readConfig(active).hitsInARow, 5)
    }

    // MARK: delay-disarm

    func testDelayDisarmArguments() throws {
        func parse(_ line: String) throws -> ContentGuard.DisarmRequest { try parseDelayDisarm(line.split(separator: " ").map(String.init)) }
        XCTAssertEqual(try parse(""), .init())
        XCTAssertEqual(try parse("--in 14h 30m"), .init(inSec: 52_200))
        XCTAssertEqual(try parse("--re-arm 3h"), .init(reArmSec: 10_800))
        XCTAssertEqual(try parse("--re-arm 3h --in 1h"), .init(inSec: 3600, reArmSec: 10_800))
        for bad in ["3h", "--in", "--in soon", "--in 0m", "--in 1h --in 2h", "--out 3h", "--re-arm --in 3h"] {
            XCTAssertThrowsError(try parse(bad), bad)
        }
    }

    /// From the request to the switch, through the same queue the enforcer uses.
    func testADelayedDisarmWaitsTheWholeDelayAndBringsItBack() throws {
        func queue() -> DelayQueue {
            DelayQueue(kind: "contentguard-disarm", store: .file(dir + "/q.json", legacyDecode: nil), requestMarker: dir + "/req",
                       abortMarker: dir + "/abort", onFailure: .drop, payloadIsJSON: true, auditLog: dir + "/audit.log")
        }
        func run(_ request: ContentGuard.DisarmRequest, delay: Double) throws -> (waited: Double, back: Date?) {
            _ = MarkerIO.append(dir + "/req", line: String(decoding: try JSONEncoder().encode(request), as: UTF8.self))
            _ = queue().consumeMarkers(now: 1000, enforcedUID: uid, delaySec: { ContentGuard.wait(ContentGuard.decode($0)!, delaySec: delay) },
                                       key: { _ in "disarm" }, validate: { ContentGuard.decode($0) != nil })
            for now in stride(from: 1000.0, through: 200_000, by: 100) {
                var landed: ContentGuard.DisarmRequest?
                _ = queue().applyDue(now: now, validate: { _ in true }) { due in
                    landed = ContentGuard.decode(due[0].payload)
                    return [due[0].key: (true, nil)]
                }
                if let landed { return (now - 1000, ContentGuard.reArmDate(landed, landedAt: now)) }
            }
            XCTFail("never landed"); return (0, nil)
        }
        let plain = try run(.init(), delay: 43_200)
        XCTAssertEqual(plain.waited, 43_200)
        XCTAssertNil(plain.back)
        XCTAssertEqual(try run(.init(inSec: 60), delay: 43_200).waited, 43_200)     // shorter than the delay does not count
        let long = try run(.init(inSec: 50_000, reArmSec: 7200), delay: 43_200)
        XCTAssertEqual(long.waited, 50_000)
        XCTAssertEqual(long.back?.timeIntervalSince1970, 1000 + 50_000 + 7200)
    }

    // MARK: watch

    /// Runs the watch once a second and returns the seconds at which it restarts the job, and when it first counts as down.
    func watch(seconds: Int, armed: Bool = true, asleep: Range<Int>? = nil, beat: (Double) -> GuardBeat?) -> (restarts: [Int], down: Int?) {
        var watch = GuardWatch(), restarts: [Int] = [], down: Int?
        for s in 0 ..< seconds where asleep?.contains(s) != true {
            if watch.tick(now: Double(s), armed: armed, beat: beat(Double(s))) { restarts.append(s) }
            if down == nil, watch.isDown { down = s }
        }
        return (restarts, down)
    }
    func beat(_ at: Double, checked: Double?) -> GuardBeat { .init(guardTs: at, checkedAt: checked, screenRecording: true, accessibility: true, lockUntil: nil) }

    func testTheWatchRestartsAndThenBlocks() {
        let healthy = watch(seconds: 1000) { self.beat($0, checked: $0) }
        XCTAssertEqual(healthy.restarts, []); XCTAssertNil(healthy.down)

        let dead = watch(seconds: 130) { _ in nil }
        XCTAssertEqual(dead.restarts, [25, 55, 85, 115]); XCTAssertEqual(dead.down, 120)

        // Alive but not checking: a restart would not help, and it still counts as down.
        let stuck = watch(seconds: 200) { self.beat($0, checked: 10) }
        XCTAssertEqual(stuck.restarts, []); XCTAssertEqual(stuck.down, 159)

        // Loading the model takes a while, and then all is well again.
        let slow = watch(seconds: 300) { self.beat($0, checked: $0 < 90 ? nil : $0) }
        XCTAssertNil(slow.down)

        let disarmed = watch(seconds: 1000, armed: false) { _ in nil }
        XCTAssertEqual(disarmed.restarts, []); XCTAssertNil(disarmed.down)
    }

    func testArmingAgainStartsFromZero() {
        var watch = GuardWatch()
        for s in 0 ..< 130 { _ = watch.tick(now: Double(s), armed: true, beat: nil) }
        XCTAssertTrue(watch.isDown)
        _ = watch.tick(now: 130, armed: false, beat: nil)
        _ = watch.tick(now: 131, armed: true, beat: nil)
        XCTAssertFalse(watch.isDown)
    }

    func testANightAsleepIsNotADeadGuard() {
        let night = watch(seconds: 30_060, asleep: 10 ..< 30_000) { $0 < 10 || $0 > 30_010 ? self.beat($0, checked: $0) : nil }
        XCTAssertEqual(night.restarts, []); XCTAssertNil(night.down)
    }

    /// What `demonlock arm` refuses on. An agent that does not report counts as not allowed.
    func testDemonlockArmNeedsScreenRecording() {
        var health = Health()
        (health.axTrusted, health.screenRecording) = (true, true)
        XCTAssertEqual(AgentPerms.from(health).warnings, [])
        for missing in [false, nil] {
            health.screenRecording = missing
            XCTAssertEqual(AgentPerms.from(health).warnings.count, 1)
            XCTAssertTrue(AgentPerms.from(health).warnings[0].contains("Screen Recording"))
        }
    }

    // MARK: status

    func testStatusSaysWhatIsGoingOn() {
        func lines(_ edit: (inout ContentGuardStatus) -> Void) -> String {
            var status = ContentGuardStatus(armed: true, blockers: [], configProblem: nil,
                                            levels: [.init(above: 0.5, lockoutSeconds: 0), .init(above: 0.9, lockoutSeconds: 600)],
                                            reArmEpoch: nil, lockUntilEpoch: nil, delaySec: 43_200, beat: beat(nowEpoch(), checked: nowEpoch()))
            edit(&status)
            return contentGuardLines(status, disarm: nil)
        }
        XCTAssertTrue(lines { _ in }.contains("ARMED"))
        XCTAssertTrue(lines { _ in }.contains("checking, last check 0s ago"))
        XCTAssertTrue(lines { _ in }.contains("90% and up: closes the window, then locks the Mac for 10m"))
        XCTAssertTrue(lines { $0.beat = nil }.contains("armed but not running"))
        XCTAssertTrue(lines { $0.beat!.screenRecording = false }.contains("may not see the screen"))
        XCTAssertTrue(lines { $0.beat!.accessibility = false }.contains("may not close windows"))
        XCTAssertTrue(lines { $0.beat!.checkedAt = nowEpoch() - 90 }.contains("stopped checking"))
        XCTAssertTrue(lines { $0.beat!.checkedAt = nil }.contains("starting"))
        XCTAssertTrue(lines { $0.armed = false; $0.blockers = ["the model"] }.contains("NOT SET UP"))
        XCTAssertTrue(lines { $0.armed = false; $0.reArmEpoch = nowEpoch() + 7205 }.contains("back on"))
        XCTAssertTrue(lines { $0.configProblem = "a typo" }.contains("a typo"))
    }
}

import AppKit
import XCTest
@testable import DemonlockCore

final class KillRuleTests: XCTestCase {
    private func kills(_ policy: NSApplication.ActivationPolicy, _ bid: String?, window: Bool, apple: Bool = false) -> Bool {
        SensorFeeder.shouldKill(policy: policy, bid: bid, ownsWindow: window, appleSigned: apple)
    }
    func testWindowlessCommandLineProcessesSurvive() {
        XCTAssertFalse(kills(.accessory, nil, window: false))
        XCTAssertFalse(kills(.accessory, "org.python.python", window: false))
    }
    func testCommandLineProcessWithAWindowDies() {
        XCTAssertTrue(kills(.accessory, nil, window: true))
        XCTAssertTrue(kills(.accessory, "org.python.python", window: true))
    }
    func testDockAppDiesEvenWithoutABundleOrWindow() {
        XCTAssertTrue(kills(.regular, nil, window: false))
        XCTAssertTrue(kills(.regular, "org.python.python", window: false))
    }
    func testWindowlessMenubarAppStillDies() {
        XCTAssertTrue(kills(.accessory, "com.example.menubar", window: false))
    }
    func testAppleMenubarItemSurvives() {
        XCTAssertFalse(kills(.accessory, "com.apple.controlcenter", window: true, apple: true))
    }
}

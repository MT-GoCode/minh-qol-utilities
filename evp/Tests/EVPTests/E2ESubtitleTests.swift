import EVPCore
import XCTest

/// The subtitle panel of the real app, judged by where the subtitle is drawn. The film is wider than the window, so it
/// has black bars, and its subtitle is a white box stored as a picture, as on a DVD.
final class E2ESubtitleTests: E2ETestCase {
    /// The size of what is drawn in the black bar below the film, in points; nil while the bar is empty.
    private func drawnBelowFilm(_ window: WindowInfo, _ pixels: Pixels) -> (width: Int, height: Int)? {
        let scale = Double(pixels.width) / window.width
        let filmHeight = window.width * 400 / 960
        let videoBottom = window.height - PlayerLayout.barHeight
        let barHeight = (videoBottom - 28 - filmHeight) / 2  // 28: the title bar
        // 3 points off both ends keep the edges of the film and of the control bar out.
        let rows = Int((videoBottom - barHeight + 3) * scale)..<Int((videoBottom - 3) * scale)
        return pixels.nonBlackBounds(rows: rows).map { (Int(Double($0.width) / scale), Int(Double($0.height) / scale)) }
    }

    func testTheSlidersPutTheSubtitleInTheBlackBarAndItStaysThereForThisFilm() throws {
        let home = stateFolder()
        let film = try Fixtures.url("wide.mkv").path
        app = try RunningApp.launch([film], home: home)
        _ = try app!.wait(for: "time") { $0 >= "0:01" }
        _ = try app!.waitForSnapshot("an empty black bar") { drawnBelowFilm($0, $1) == nil }

        try app!.press("menu-sub-settings")
        XCTAssertEqual(Double(try app!.wait(for: "subtitle-position") { !$0.isEmpty }), 100)
        try app!.key("space")
        _ = try app!.wait(for: "play-pause") { $0 == "▶" }

        try app!.setValue("subtitle-position", to: 110)
        let (window, moved) = try app!.waitForSnapshot("the subtitle in the black bar") { drawnBelowFilm($0, $1) != nil }
        try saveToResults("subtitle-in-black-bar.png", moved)
        let full = try XCTUnwrap(drawnBelowFilm(window, moved)).width
        try app!.setValue("subtitle-scale", to: 0.5)
        _ = try app!.waitForSnapshot("a subtitle of half the width") { abs((drawnBelowFilm($0, $1)?.width ?? 0) - full / 2) <= 2 }
        usleep(2_000_000)  // longer than the 1 s flush interval, so the change has reached the disk
        try app!.terminate()

        app = try RunningApp.launch([film], home: home)
        _ = try app!.waitForSnapshot("the same subtitle after a restart") { abs((drawnBelowFilm($0, $1)?.width ?? 0) - full / 2) <= 2 }
        try app!.press("menu-sub-settings")
        try app!.press("subtitle-reset")
        _ = try app!.waitForSnapshot("an empty black bar after the reset") { drawnBelowFilm($0, $1) == nil }
    }
}

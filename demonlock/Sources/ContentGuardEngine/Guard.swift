import CoreGraphics
import DemonlockCore
import Foundation

struct Sighting {
    let app, title: String
    let pid: pid_t
    let window: CGWindowID
    let score: Double
    let level: ContentGuardConfig.Level
    /// Reactions to this window right before this one. Above 0, it is still open although it was told to close.
    let repeats: Int
}

/// The loop: look at every window that can be seen, score the ones that changed, react to adult ones. What can be seen at the
/// start is only remembered, so a window there is not scored until it changes.
final class Guard {
    private struct Seen {
        var title: String
        var tiles: [UInt64]
        /// The last `hitsInARow` of them.
        var scores: [Double]
        /// Checks in a row that led to a reaction.
        var reactions = 0
        /// Safe scores in a row under this title, up to `maxSkips`, and the checks it may still sit out.
        var calm = 0, skips = 0
    }

    /// A blinking text cursor touches at most two tiles, and is not worth a model run.
    private static let ignoredTiles = 2

    private let config: () -> ContentGuardConfig?
    private var settings: ContentGuardConfig
    private let model: Model
    private let life: Life
    private let only: Set<pid_t>?
    private let react: ([Sighting]) async throws -> Void
    private var seen: [CGWindowID: Seen] = [:]
    private var known: [Int: Double] = [:]
    private var isStarting = true
    /// No window gave a picture, although some can be seen. macOS asks now and then whether this app may still look at the screen.
    private var isBlind = false

    /// `config` is asked before every check, so an edit counts at once. With `only`, windows of other processes are never
    /// scored. `react` gets all adult windows of a check at once.
    init(_ config: @escaping () -> ContentGuardConfig?, _ model: Model, _ life: Life, only: Set<pid_t>? = nil,
         react: @escaping ([Sighting]) async throws -> Void) throws {
        guard let settings = config() else { throw GuardError("there is no valid config") }
        (self.config, self.settings, self.model, self.life, self.only, self.react) = (config, settings, model, life, only, react)
    }

    /// Until `isWanted` says no.
    func run(while isWanted: () -> Bool) async throws {
        while isWanted() {
            guard CGPreflightScreenCaptureAccess() else { throw GuardError("lost the Screen Recording permission") }
            if let new = config(), new != settings {
                say("the config changed")
                (settings, seen, known) = (new, [:], [:])  // every window is scored again, by the new questions
            }
            let sightings = check()
            if !isBlind { life.checked() }
            if !sightings.isEmpty {
                do { try await react(sightings) } catch { say("the reaction failed, trying again at the next check: \(error)") }
            }
            try await Task.sleep(for: .seconds(.random(in: settings.minSeconds ... settings.maxSeconds)))
        }
    }

    private func check() -> [Sighting] {
        let windows = Capture.windows()
        if windows.isEmpty {  // the screen is locked, say: forgetting now would score everything again afterwards
            isBlind = false
            return []
        }
        let open = Set(windows.map(\.id))
        seen = seen.filter { open.contains($0.key) }
        let inUse = windows.first { $0.layer == 0 }?.id  // the front one that is not floating above the others

        // Front to back, so that what is in front of a window is known when its turn comes.
        var sightings: [Sighting] = [], visible = Capture.displays, pictures = 0, missing = 0
        for window in windows where !isSkipped(window) {
            // A window nobody can see is not worth a picture, and every picture leaves about 1.5 KB behind in macOS's replayd.
            let pieces = visible.map(window.frame.intersection).filter { !$0.isEmpty }
            guard pieces.reduce(0, { $0 + $1.width * $1.height }) >= 64 * 64 else { continue }
            autoreleasepool {
                guard let image = Capture.image(of: window) else { missing += 1; return }
                pictures += 1
                if image.isOpaque { visible = visible.flatMap { $0.cut(by: window.frame) } }
                if only?.contains(window.pid) != false, let sighting = look(at: window, image, inUse: window.id == inUse) { sightings.append(sighting) }
            }
            life.sign()
        }
        let wasBlind = isBlind
        isBlind = pictures == 0 && missing > 0
        if isBlind != wasBlind { say(isBlind ? "macOS gives no picture of any window" : "windows can be seen again") }
        if isStarting { say("watching: \(seen.count) windows can be seen, and each is scored once it changes") }
        isStarting = false
        return sightings
    }

    private func isSkipped(_ window: Window) -> Bool {
        if settings.skipApps.contains(window.bundle) { return true }
        // Half a screen is more than any menu takes, so a full-screen video without a title would still be looked at.
        let half = Capture.displays.map { $0.width * $0.height / 2 }.min() ?? 0
        return window.title.isEmpty && settings.skipUntitledApps.contains(window.bundle) && window.frame.width * window.frame.height < half
    }

    private func look(at window: Window, _ image: CGImage, inUse: Bool) -> Sighting? {
        let title = window.title, picture = Picture(image, maxPixels: settings.megapixels * 1e6), tiles = picture.tiles
        var now = seen[window.id] ?? (isStarting ? Seen(title: title, tiles: tiles, scores: [0]) : Seen(title: "", tiles: [], scores: [0]))
        let changed = now.tiles.count != tiles.count || now.title != title
            || zip(now.tiles, tiles).lazy.filter({ $0 != $1 }).count > Self.ignoredTiles
        var score = now.scores.last!
        if changed, now.title == title, now.skips > 0, !inUse {
            now.skips -= 1
        } else if changed {
            do {
                score = try self.score(picture, tiles, window, rest: inUse ? 0 : 0.5)
            } catch {
                say("could not score \(window.app)  \(title): \(error)")
                return nil  // still counts as changed at the next check
            }
            now.calm = now.title == title && settings.level(score) == nil ? min(now.calm + 1, settings.maxSkips) : 0
            (now.title, now.tiles, now.skips) = (title, tiles, now.calm)
        }
        now.scores = (now.scores + [score]).suffix(settings.hitsInARow)
        // The lowest one counts, so that one odd frame of a video never closes a window, or locks the Mac where closing would do.
        let lowest = now.scores.min()!, level = now.scores.count < settings.hitsInARow ? nil : settings.level(lowest)
        now.reactions = level == nil ? 0 : now.reactions + 1
        seen[window.id] = now
        guard let level else { return nil }
        return Sighting(app: window.app, title: title, pid: window.pid, window: window.id, score: lowest, level: level, repeats: now.reactions - 1)
    }

    /// The same picture under the same title always gets the same score, so it is only ever scored once.
    /// `known` is never emptied: a million scores, at least a week of scoring without a pause, take about 34 MB.
    private func score(_ picture: Picture, _ tiles: [UInt64], _ window: Window, rest: Double) throws -> Double {
        var hasher = Hasher()
        hasher.combine(tiles); hasher.combine(picture.width); hasher.combine(window.app); hasher.combine(window.title)
        let key = hasher.finalize()
        if let score = known[key] { return score }
        let start = ContinuousClock.now
        let answers = try model.answers(picture, app: window.app, title: window.title, settings, rest: rest), score = settings.score(answers)
        known[key] = score
        say(String(format: "%.3f %@ %5.0f ms  [%@] %4.0fx%-4.0f  %@  %@", score, settings.level(score) == nil ? "ok   " : "ADULT",
                   (ContinuousClock.now - start) / .milliseconds(1), answers.map { String(format: "%.2f", $0) }.joined(separator: " "),
                   window.frame.width, window.frame.height, window.app, window.title))
        return score
    }
}

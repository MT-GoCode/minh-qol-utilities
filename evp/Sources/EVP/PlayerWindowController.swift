import AppKit
import EVPCore

/// One window playing one file. `perform` is the single place every user action ends up.
final class PlayerWindowController: NSWindowController, NSWindowDelegate {
    private struct NoOpenGL: LocalizedError {
        var errorDescription: String? { "OpenGL is not available" }
    }

    var onClose: ((PlayerWindowController) -> Void)?
    /// Called when this window starts or stops playing, or becomes or stops being the main window.
    var onMediaStateChanged: (() -> Void)?
    private(set) var isPlaying = false
    private var duration = 0.0
    /// Thumbnails for hovering the strip; made on the first hover, so a window never hovered runs no second decoder.
    private var preview: FramePreview?
    /// The preview failed during this hover: the next hover tries again, the rest of this one builds no more players.
    private var previewBroken = false
    private let bubble = PreviewBubble()
    private var hoverTop: NSPoint?
    private lazy var subtitlePopover = SubtitlePopover { [weak self] in self?.handleKey($0) ?? false }
    private let player: MpvPlayer
    private let content: PlayerContentView
    private let id: UUID
    let path: String
    private let session: SessionRegistry
    private let restored: Bool
    private let store: StateStore
    private var settings: Settings { store.state.settings }

    private var bar: ControlBar { content.bar }
    private var video: GLVideoView { content.video }

    /// `restoring` is the saved state of a window from the last run: it comes back at its frame, with its bar, paused
    /// at the position the file was left at.
    init(_ request: OpenRequest, store: StateStore, session: SessionRegistry, restoring: WindowState? = nil) throws {
        player = try MpvPlayer(output: .video)
        guard let video = GLVideoView(player: player) else { throw NoOpenGL() }
        let bar = ControlBar(settings: store.state.settings)
        content = PlayerContentView(video: video, bar: bar)
        let window = PlayerWindow(contentRect: NSRect(x: 0, y: 0, width: 960, height: 540),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.contentView = content
        window.contentMinSize = NSSize(width: bar.minimumWidth, height: PlayerLayout.barHeight + 1)
        window.collectionBehavior = .fullScreenPrimary
        window.acceptsMouseMovedEvents = true
        window.appearance = NSAppearance(named: .darkAqua)
        window.title = request.file.lastPathComponent
        window.representedURL = request.file
        window.isReleasedWhenClosed = false
        id = restoring?.id ?? UUID()
        path = request.file.path
        self.session = session
        self.store = store
        restored = restoring != nil
        if let restoring {
            window.setFrame(restoring.frame.rect, display: false)
            content.barHidden = restoring.barHidden
        }
        super.init(window: window)
        window.delegate = self
        window.handleKey = { [weak self] in self?.handleKey($0) ?? false }
        bar.onCommand = { [weak self] in self?.perform($0) }
        bar.trackItems = { [weak self] kind in try self?.trackItems(kind) ?? [] }
        bar.onScrubHover = { [weak self] in self?.scrubHovered($0) }
        subtitlePopover.onChange = { [weak self] in self?.perform(.setSubtitleLayout($0)) }
        let memory = FileMemory(store: store, file: request.file)
        player.onEvent = { [weak self] event in
            guard let self else { return }
            do { try memory.handle(event, player: self.player) } catch { self.bar.showFeedback("Error: \(error)") }
            self.handle(event)
        }
        video.onReady = { [weak self] in
            guard let self else { return }
            do {
                if self.restored { try self.player.setPaused(true) }
                try memory.open(request.file, in: self.player, start: request.start)
            } catch { self.fail(error) }
        }
    }

    required init?(coder: NSCoder) { fatalError("PlayerWindowController is created in code") }

    /// Shows the window and returns the point the next window should cascade from. A restored window stays where it was.
    func show(cascadingFrom point: NSPoint) -> NSPoint {
        guard let window else { return point }
        var next = point
        if !restored {
            if point == .zero { window.center() }
            next = window.cascadeTopLeft(from: point == .zero ? NSPoint(x: window.frame.minX, y: window.frame.maxY) : point)
        }
        showWindow(nil)
        // A file that failed to open closes its window inside showWindow: it must not be recorded as open.
        guard window.isVisible else { return next }
        session.opened(WindowState(id: id, path: path, frame: Frame(window.frame), barHidden: content.barHidden))
        return next
    }

    func windowWillClose(_ notification: Notification) {
        // `onClose` drops the app's reference to this controller; it must live to the end of this call.
        withExtendedLifetime(self) {
            // Detaching the video output makes mpv end the file with an error; a closing window must not report it.
            player.onEvent = nil
            subtitlePopover.close()
            bubble.hide()
            preview = nil
            video.shutdown()
            session.closed(id)
            isPlaying = false
            onClose?(self)
            onMediaStateChanged?()
        }
    }

    /// The settings changed: the bar shows the new seek steps.
    func settingsChanged() { bar.apply(settings) }

    /// The lines of the Audio or Subtitles menu for the file playing here.
    func trackItems(_ kind: Track.Kind) throws -> [TrackMenuItem] { TrackMenu.items(for: kind, in: try player.tracks()) }

    func select(_ kind: Track.Kind, trackID: Int?) { perform(.selectTrack(kind, trackID)) }

    private func scrubHovered(_ hover: (fraction: Double, top: NSPoint)?) {
        guard let hover, duration > 0 else {
            hoverTop = nil
            return bubble.hide()
        }
        // Reset where a hover starts, not where one ends: a failure can arrive after the pointer has left.
        if hoverTop == nil { previewBroken = false }
        hoverTop = hover.top
        guard !previewBroken else { return }
        do {
            if preview == nil {
                let made = try FramePreview(file: URL(fileURLWithPath: path))
                made.onFrame = { [weak self] _, jpeg in self?.thumbnailReady(jpeg) }
                made.onError = { [weak self] in self?.previewFailed($0) }
                preview = made
            }
            preview?.show(hover.fraction * duration)
        } catch {
            previewFailed(error)
        }
    }

    /// Dropping the preview makes the next hover try again and report again, instead of waiting on a dead player.
    private func previewFailed(_ error: Error) {
        preview = nil
        previewBroken = true
        bubble.hide()
        bar.showFeedback("Preview: \(error.localizedDescription)")
    }

    private func thumbnailReady(_ jpeg: Data) {
        guard let hoverTop, let window else { return }
        bubble.show(jpeg, above: hoverTop, in: window)
    }

    /// What the global pause key acts on.
    var pausable: Pausable { player }

    func showFeedback(_ text: String) { bar.showFeedback(text) }

    func windowDidMove(_ notification: Notification) { reportFrame() }

    func windowDidResize(_ notification: Notification) {
        scrubHovered(nil)
        reportFrame()
    }

    func windowWillEnterFullScreen(_ notification: Notification) { scrubHovered(nil) }

    func windowWillExitFullScreen(_ notification: Notification) { scrubHovered(nil) }

    func windowWillMiniaturize(_ notification: Notification) { scrubHovered(nil) }

    func windowDidBecomeMain(_ notification: Notification) { onMediaStateChanged?() }

    func windowDidResignMain(_ notification: Notification) { onMediaStateChanged?() }

    /// A full-screen window reports nothing: the frame to bring back is the one it had before.
    private func reportFrame() {
        guard let window, !window.styleMask.contains(.fullScreen) else { return }
        session.moved(id, to: Frame(window.frame))
    }

    // MARK: Commands

    /// A key press: looked up in the keymap, run once per press unless the action repeats when held. Global actions
    /// are not the window's.
    private func handleKey(_ event: NSEvent) -> Bool {
        guard let chord = KeyChord.chord(keyCode: event.keyCode, characters: event.charactersIgnoringModifiers ?? "", modifiers: Modifiers(event.modifierFlags)),
              let action = settings.keymap.action(for: chord), !Action.global.contains(action) else { return false }
        if action.runs(onRepeat: event.isARepeat) { perform(.action(action)) }
        return true
    }

    func perform(_ command: Command) {
        do {
            switch try player.perform(command, settings: settings) {
            case .done(let feedback): feedback.map(bar.showFeedback)
            case .interface(let action): performInterface(action)
            }
        } catch {
            bar.showFeedback("Error: \(error)")
        }
    }

    private func performInterface(_ action: InterfaceAction) {
        switch action {
        case .fullscreen: window?.toggleFullScreen(nil)
        case .toggleBar:
            scrubHovered(nil)
            content.barHidden.toggle()
            session.barToggled(id, hidden: content.barHidden)
        case .screenshot: copyScreenshot()
        case .subtitleSettings: showSubtitleSettings()
        case .pauseAll: preconditionFailure("pause-all is global: the app's hotkey runs it, `handleKey` never passes it to a window")
        }
    }

    private func showSubtitleSettings() {
        do {
            // Above the button, or in the same corner of the video while the bar is hidden.
            let layout = try player.subtitleLayout()
            if content.barHidden {
                subtitlePopover.show(layout, at: NSRect(x: video.bounds.maxX - 200, y: 0, width: 1, height: 1), of: video)
            } else {
                subtitlePopover.show(layout, at: bar.subtitleAnchor.bounds, of: bar.subtitleAnchor)
            }
        } catch {
            bar.showFeedback("Error: \(error)")
        }
    }

    /// The frame being shown, as a PNG on the clipboard and nowhere else.
    private func copyScreenshot() {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("evp-\(UUID().uuidString).png")
        defer { try? FileManager.default.removeItem(at: file) }
        do {
            try player.screenshot(to: file)
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setData(try Data(contentsOf: file), forType: .png)
            bar.showFeedback("Screenshot copied")
        } catch {
            bar.showFeedback("Error: \(error)")
        }
    }

    private func handle(_ event: MpvPlayer.Event) {
        switch event {
        case .loadFailed(let error): fail(error)
        case .time(let seconds): bar.setTime(seconds)
        case .duration(let seconds):
            duration = seconds
            bar.setDuration(seconds)
        case .paused(let paused):
            bar.setPaused(paused)
            isPlaying = !paused
            onMediaStateChanged?()
        case .speed(let speed): bar.setSpeed(speed)
        case .volume(let volume): bar.setVolume(volume)
        case .fileLoaded, .playbackRestart, .muted, .endOfFile, .subtitleScale, .subtitlePosition: break
        }
    }

    private func fail(_ error: Error) {
        NSLog("EVP: %@ could not play: %@", path, error.localizedDescription)
        NSAlert(error: error).runModal()
        close()
    }
}

extension Frame {
    init(_ rect: NSRect) { self.init(x: rect.minX, y: rect.minY, width: rect.width, height: rect.height) }
    var rect: NSRect { NSRect(x: x, y: y, width: width, height: height) }
}

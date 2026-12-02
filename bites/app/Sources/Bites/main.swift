import AppKit

/// Where bites live and how links map to them. `bite://slug#concept/beat` names ~/bites/slug.bite.
enum Bites {
    static let home = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("bites").resolvingSymlinksInPath()

    static func resolve(_ url: URL) -> (folder: URL, beat: String?)? {
        if url.scheme == "bite", let slug = url.host, !slug.isEmpty {
            return (home.appendingPathComponent("\(slug).bite"), url.fragment)
        }
        return url.isFileURL ? (url.resolvingSymlinksInPath(), nil) : nil
    }

    static func link(_ folder: URL, beat: String?) -> String {
        let base = folder.deletingLastPathComponent() == home
            ? "bite://\(folder.deletingPathExtension().lastPathComponent)"
            : folder.absoluteString
        return base + (beat.map { "#\($0)" } ?? "")
    }

    /// One tab per bite: an open bite is focused and reloaded, anything else opens a new tab.
    static func open(_ url: URL) {
        guard let (folder, beat) = resolve(url),
              FileManager.default.fileExists(atPath: folder.appendingPathComponent("index.html").path) else {
            let alert = NSAlert()
            alert.messageText = "No built bite for \(url.absoluteString)"
            alert.informativeText = "Run `bites build <slug>` first."
            alert.runModal()
            return
        }
        if let doc = NSDocumentController.shared.document(for: folder) as? BiteDocument {
            doc.reveal(beat: beat)
            return
        }
        BiteDocument.pendingBeat[folder.path] = beat
        NSDocumentController.shared.openDocument(withContentsOf: folder, display: true) { _, _, error in
            if let error { NSApp.presentError(error) }
        }
    }
}

/// The open tabs, saved on every change so a relaunch brings them back in order at the same beat.
enum Session {
    static let file = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Bites/session.json")
    static var quitting = false

    static func save() {
        guard !quitting else { return }
        var seen = Set<ObjectIdentifier>(), links: [String] = []
        for window in NSApp.windows {
            for tab in window.tabGroup?.windows ?? [window] {
                guard let doc = tab.windowController?.document as? BiteDocument, let url = doc.fileURL,
                      seen.insert(ObjectIdentifier(doc)).inserted else { continue }
                links.append(Bites.link(url, beat: doc.beat))
            }
        }
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = .withoutEscapingSlashes
        try! encoder.encode(links).write(to: file, options: .atomic)
    }

    static func restore() {
        guard let data = try? Data(contentsOf: file) else { return }
        // A bite deleted since the last session is not reopened.
        for link in try! JSONDecoder().decode([String].self, from: data) {
            if let url = URL(string: link), let (folder, _) = Bites.resolve(url),
               FileManager.default.fileExists(atPath: folder.appendingPathComponent("index.html").path) {
                Bites.open(url)
            }
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationWillFinishLaunching(_ notification: Notification) {
        NSWindow.allowsAutomaticWindowTabbing = true
        NSApp.mainMenu = makeMenu()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        Session.restore()
        if NSDocumentController.shared.documents.isEmpty { Launcher.show() }
    }

    func application(_ application: NSApplication, open urls: [URL]) { urls.forEach(Bites.open) }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        Session.save()
        Session.quitting = true
        return .terminateNow
    }

    @objc func newWindowForTab(_ sender: Any?) { Launcher.show() }
    @objc func showLauncher(_ sender: Any?) { Launcher.show() }
}

private func makeMenu() -> NSMenu {
    let main = NSMenu()
    func menu(_ title: String, _ items: [NSMenuItem]) -> NSMenu {
        let m = NSMenu(title: title)
        items.forEach(m.addItem)
        main.addItem(withTitle: title, action: nil, keyEquivalent: "").submenu = m
        return m
    }
    func item(_ title: String, _ action: String, _ key: String = "", _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: Selector(action), keyEquivalent: key)
        i.keyEquivalentModifierMask = mods
        return i
    }
    let recent = NSMenuItem(title: "Open Recent", action: nil, keyEquivalent: "")
    recent.submenu = NSMenu(title: "Open Recent")
    recent.submenu!.addItem(item("Clear Menu", "clearRecentDocuments:"))

    _ = menu("Bites", [item("Hide Bites", "hide:", "h"), .separator(), item("Quit Bites", "terminate:", "q")])
    _ = menu("File", [
        item("New Tab", "newWindowForTab:", "t"),
        item("Open…", "showLauncher:", "o"),
        item("Open Location…", "showLauncher:", "l"),
        item("Open File…", "openDocument:", "o", [.command, .shift]),
        recent, .separator(),
        item("Reload", "reloadBite:", "r"),
        item("Close Tab", "performClose:", "w"),
    ])
    _ = menu("Edit", [
        item("Copy", "copy:", "c"),
        item("Select All", "selectAll:", "a"),
        item("Copy Link to This Beat", "copyBiteLink:", "c", [.control, .shift]),
    ])
    _ = menu("View", [
        item("Zoom In", "zoomIn:", "="),
        item("Zoom Out", "zoomOut:", "-"),
        item("Actual Size", "actualSize:", "0"),
        .separator(),
        item("Enter Full Screen", "toggleFullScreen:", "f", [.command, .control]),
    ])
    NSApp.windowsMenu = menu("Window", [
        item("Minimize", "performMiniaturize:", "m"),
        item("Show Previous Tab", "selectPreviousTab:", "[", [.command, .shift]),
        item("Show Next Tab", "selectNextTab:", "]", [.command, .shift]),
    ])
    return main
}

let delegate = AppDelegate()
NSApplication.shared.delegate = delegate
NSApplication.shared.setActivationPolicy(.regular)
NSApplication.shared.run()

import AppKit

/// Where bites live and how links map to them. `bite://slug#concept/beat` names ~/bites/slug.bite.
enum Bites {
    static let home = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("bites").resolvingSymlinksInPath()

    /// The folder and beat that a link or a file URL names, when that bite is built.
    static func built(_ url: URL) -> (folder: URL, beat: String?)? {
        let folder: URL
        if url.scheme == "bite", let slug = url.host, !slug.isEmpty {
            folder = home.appendingPathComponent("\(slug).bite")
        } else if url.isFileURL {
            folder = URL(fileURLWithPath: url.path).resolvingSymlinksInPath()
        } else {
            return nil
        }
        let index = folder.appendingPathComponent("index.html").path
        return FileManager.default.fileExists(atPath: index) ? (folder, url.fragment) : nil
    }

    /// An empty window that joins the one tab group.
    static func tab() -> Tab {
        let window = Tab(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 840),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable],
                              backing: .buffered, defer: false)
        window.tabbingMode = .preferred
        window.tabbingIdentifier = "bites"
        window.isRestorable = false
        return window
    }

    static func link(_ folder: URL, beat: String?) -> String {
        let base = folder.resolvingSymlinksInPath().deletingLastPathComponent().path == home.path
            ? "bite://\(folder.deletingPathExtension().lastPathComponent)"
            : folder.absoluteString
        return base + (beat.map { "#\($0)" } ?? "")
    }

    /// One tab per bite: an open bite is focused and reloaded, anything else opens a new tab.
    static func open(_ url: URL, then done: @escaping () -> Void = {}) {
        guard let (folder, beat) = built(url) else {
            let alert = NSAlert()
            alert.messageText = "No built bite for \(url.absoluteString)"
            alert.informativeText = "Run `bites build <slug>` first."
            alert.runModal()
            return done()
        }
        if let doc = NSDocumentController.shared.document(for: folder) as? BiteDocument {
            doc.reveal(beat: beat)
            return done()
        }
        BiteDocument.pendingBeat[folder.path] = beat
        NSDocumentController.shared.openDocument(withContentsOf: folder, display: true) { _, _, error in
            if let error { NSApp.presentError(error) }
            done()
        }
    }
}

/// A window of the one tab group. It tells its place as it closes: by its willClose it has left the group.
final class Tab: NSWindow {
    var closing: (_ place: Int) -> Void = { _ in }

    override func close() {
        if let place = tabGroup?.windows.firstIndex(of: self) { closing(place) }
        super.close()
    }
}

/// The open tabs, saved on every change so a relaunch brings them back in order at the same beat.
enum Session {
    static let file = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Bites/session.json")
    static var frozen = false
    /// Closed tabs, last on top: the link at its beat and the tab's place, for Cmd-Shift-T.
    static var closed: [(link: URL, place: Int)] = []

    static func save() {
        guard !frozen else { return }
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

    static func restore(then done: @escaping () -> Void) {
        guard let data = try? Data(contentsOf: file) else { return done() }
        // A bite deleted since the last session is not reopened.
        let urls = try! JSONDecoder().decode([String].self, from: data).compactMap(URL.init(string:)).filter { Bites.built($0) != nil }
        frozen = true
        openInOrder(urls[...]) {
            frozen = false
            save()
            done()
        }
    }

    static func openInOrder(_ urls: ArraySlice<URL>, then done: @escaping () -> Void) {
        guard let next = urls.first else { return done() }
        let previous = NSDocumentController.shared.documents.last?.windowControllers.first?.window
        Bites.open(next) {
            let opened = NSDocumentController.shared.documents.last?.windowControllers.first?.window
            if let previous, let opened, previous !== opened { previous.addTabbedWindow(opened, ordered: .above) }
            openInOrder(urls.dropFirst(), then: done)
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    /// URLs that arrive before the session is back. They open last, so a clicked link ends up in front.
    private var waiting: [URL]? = []

    func applicationWillFinishLaunching(_ notification: Notification) {
        NSWindow.allowsAutomaticWindowTabbing = true
        NSApp.mainMenu = makeMenu()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        Session.restore { [self] in
            let urls = waiting ?? []
            waiting = nil
            Session.openInOrder(urls[...]) {
                if NSDocumentController.shared.documents.isEmpty { Launcher.show() }
            }
        }
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        if waiting != nil { waiting! += urls } else { Session.openInOrder(urls[...]) {} }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        Session.save()
        Session.frozen = true
        return .terminateNow
    }

    @objc func newWindowForTab(_ sender: Any?) { Launcher.show() }
    @objc func showLauncher(_ sender: Any?) { Launcher.show() }

    /// Cmd-1 to Cmd-8 show that tab, Cmd-9 the last one, as in Chrome.
    @objc func showTab(_ sender: NSMenuItem) {
        let tabs = NSApp.mainWindow?.tabGroup?.windows ?? []
        let k = sender.tag == 9 ? tabs.count : sender.tag
        if tabs.indices.contains(k - 1) { tabs[k - 1].makeKeyAndOrderFront(nil) }
    }

    @objc func reopenClosedTab(_ sender: Any?) {
        guard let (link, place) = Session.closed.popLast() else { return NSSound.beep() }
        Bites.open(link) {
            guard let folder = Bites.built(link)?.folder,
                  let tab = NSDocumentController.shared.document(for: folder)?.windowControllers.first?.window else { return }
            let others = tab.tabGroup!.windows.filter { $0 !== tab }
            if others.indices.contains(place) { others[place].addTabbedWindow(tab, ordered: .below) }
            else { others.last?.addTabbedWindow(tab, ordered: .above) }
            tab.makeKeyAndOrderFront(nil)
            Session.save()
        }
    }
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
    /// A second key for a command, as Chrome has: it works and is not listed.
    func hidden(_ i: NSMenuItem, tag: Int = 0) -> NSMenuItem {
        i.isHidden = true
        i.allowsKeyEquivalentWhenHidden = true
        i.tag = tag
        return i
    }
    let key = { (k: Int) in String(UnicodeScalar(UInt16(k))!) }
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
        item("Reopen Closed Tab", "reopenClosedTab:", "T"),  // an uppercase letter is Shift and that letter
    ])
    _ = menu("Edit", [
        item("Cut", "cut:", "x"),
        item("Copy", "copy:", "c"),
        item("Paste", "paste:", "v"),
        item("Select All", "selectAll:", "a"),
        item("Copy Link to This Beat", "copyBiteLink:", "c", [.control, .shift]),
    ])
    _ = menu("View", [
        item("Enter Full Screen", "toggleFullScreen:", "f", [.command, .control]),
    ])
    NSApp.windowsMenu = menu("Window", [
        item("Minimize", "performMiniaturize:", "m"),
        item("Show Previous Tab", "selectPreviousTab:", "[", [.command, .shift]),
        item("Show Next Tab", "selectNextTab:", "]", [.command, .shift]),
        hidden(item("Show Previous Tab", "selectPreviousTab:", key(NSLeftArrowFunctionKey), [.command, .option])),
        hidden(item("Show Next Tab", "selectNextTab:", key(NSRightArrowFunctionKey), [.command, .option])),
        hidden(item("Show Previous Tab", "selectPreviousTab:", key(NSBackTabCharacter), [.control, .shift])),
        hidden(item("Show Next Tab", "selectNextTab:", "\t", .control)),
    ] + (1...9).map { hidden(item($0 == 9 ? "Show Last Tab" : "Show Tab \($0)", "showTab:", "\($0)"), tag: $0) })
    return main
}

let delegate = AppDelegate()
NSApplication.shared.delegate = delegate
NSApplication.shared.run()

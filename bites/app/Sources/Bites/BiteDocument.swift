import AppKit
import WebKit

/// One bite in one tab. The document is read-only: it shows the bite's built index.html.
@objc(BiteDocument)
final class BiteDocument: NSDocument, WKNavigationDelegate {
    /// The beat a newly opened tab should land on, keyed by folder path, set just before opening.
    static var pendingBeat: [String: String] = [:]

    private(set) var beat: String?
    private var webView: WKWebView!
    private var beatAfterReload: String?
    private var titleObservation: NSKeyValueObservation?

    override class var autosavesInPlace: Bool { false }
    override func read(from url: URL, ofType typeName: String) throws {}

    override var displayName: String! {
        get { webView?.title.flatMap { $0.isEmpty ? nil : $0 } ?? fileURL?.deletingPathExtension().lastPathComponent }
        set {}
    }

    override func makeWindowControllers() {
        let config = WKWebViewConfiguration()
        for name in BeatListener.names { config.userContentController.add(BeatListener(self), name: name) }
        for name in Files.names { config.userContentController.addScriptMessageHandler(Files(self), contentWorld: .page, name: name) }
        // The mark the runtime routes on: this page runs in the app, which keeps its files.
        config.userContentController.addUserScript(WKUserScript(
            source: "window.biteApp = { post: (name, body = {}) => window.webkit.messageHandlers[name].postMessage(body) };",
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
        webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = self
        let window = Bites.tab()
        window.contentView = webView
        window.closing = { [weak self] place in
            guard let self, !Session.frozen else { return }
            Session.closed.append((URL(string: Bites.link(fileURL!, beat: beat))!, place))
        }
        window.setFrameAutosaveName("Bites")
        addWindowController(NSWindowController(window: window))
        titleObservation = webView.observe(\.title) { [weak self] _, _ in
            self?.windowControllers.forEach { $0.synchronizeWindowTitleWithDocumentName() }
        }
        load(beat: Self.pendingBeat.removeValue(forKey: fileURL!.path))
    }

    private func load(beat: String?) {
        self.beat = beat
        var index = URLComponents(url: fileURL!.appendingPathComponent("index.html"), resolvingAgainstBaseURL: false)!
        index.fragment = beat
        webView.loadFileURL(index.url!, allowingReadAccessTo: fileURL!)
    }

    /// Focus this tab and reload the latest build. Without a beat the tab keeps its current beat.
    func reveal(beat: String?) {
        beatAfterReload = beat
        webView.reloadFromOrigin()
        showWindows()
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if let beat = beatAfterReload {
            beatAfterReload = nil
            let hash = String(data: try! JSONEncoder().encode("#" + beat), encoding: .utf8)!
            webView.evaluateJavaScript("location.hash = \(hash)")
        }
        webView.window?.makeFirstResponder(webView)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.reload() }

    fileprivate func beatChanged(_ id: String) {
        beat = id
        Session.save()
    }

    override func showWindows() {
        super.showWindows()
        Session.save()
    }

    override func close() {
        for name in BeatListener.names + Files.names { webView?.configuration.userContentController.removeScriptMessageHandler(forName: name) }
        super.close()
        Session.save()
    }

    @objc func reloadBite(_ sender: Any?) { reveal(beat: nil) }

    @objc func copyBiteLink(_ sender: Any?) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(Bites.link(fileURL!, beat: beat), forType: .string)
        webView.evaluateJavaScript("bite.toast('Link copied')")
    }
}

/// WKUserContentController keeps its handlers alive, so the document is held weakly here.
private final class BeatListener: NSObject, WKScriptMessageHandler {
    /// "bite" tells the beat on screen, "copy" is the bar's link button.
    static let names = ["bite", "copy"]
    weak var doc: BiteDocument?
    init(_ doc: BiteDocument) { self.doc = doc }
    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.name == "copy" { doc?.copyBiteLink(nil) } else { doc?.beatChanged(message.body as! String) }
    }
}

/// The page's files. "store" reads or writes questions.json and ping.json beside the bite. "keys" reads and
/// changes the reader's keys: the page's own, and the app's menu keys.
private final class Files: NSObject, WKScriptMessageHandlerWithReply {
    static let names = ["store", "keys"]
    static let stored: Set<String> = ["questions", "ping"]
    weak var doc: BiteDocument?
    init(_ doc: BiteDocument) { self.doc = doc }

    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        let body = message.body as! [String: Any]
        if message.name == "keys" { return replyHandler(Keys.handle(body), nil) }
        let name = body["name"] as! String
        guard Self.stored.contains(name), let folder = doc?.fileURL else { return replyHandler(nil, "no file \(name)") }
        let file = folder.appendingPathComponent("\(name).json")
        if let value = body["value"] {
            try! JSONSerialization.data(withJSONObject: value, options: [.prettyPrinted, .sortedKeys]).write(to: file, options: .atomic)
            replyHandler(nil, nil)
        } else {
            replyHandler((try? Data(contentsOf: file)).map { try! JSONSerialization.jsonObject(with: $0) }, nil)
        }
    }
}

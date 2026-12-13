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
    /// Fires when a file leaves questions/sent (bites resolve), so the page takes its mark away.
    private var sentWatch: DispatchSourceFileSystemObject?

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
        watchSent()
    }

    /// A bite whose folder cannot hold questions still opens. Its page shows why it has none.
    private func watchSent() {
        let sent = Questions.folder(fileURL!, "sent")
        do {
            for state in ["draft", "sent"] { try FileManager.default.createDirectory(at: Questions.folder(fileURL!, state), withIntermediateDirectories: true) }
        } catch {
            return  // the page's first list of questions fails with this error and shows it
        }
        let fd = open(sent.path, O_EVTONLY)
        guard fd >= 0 else { return }
        let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor: fd, eventMask: .write, queue: .main)
        source.setEventHandler { [weak self] in self?.webView.evaluateJavaScript("bite.refreshQuestions?.()") }
        source.setCancelHandler { Darwin.close(fd) }
        source.resume()
        sentWatch = source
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
        sentWatch?.cancel()
        for name in BeatListener.names + Files.names { webView?.configuration.userContentController.removeScriptMessageHandler(forName: name) }
        super.close()
        Session.save()
    }

    @objc func reloadBite(_ sender: Any?) { reveal(beat: nil) }

    /// Runs `bites caption`, which writes bite.html and builds, then reloads the tab at its beat, or replies the error.
    fileprivate func editCaption(_ body: [String: Any], reply: @escaping (Any?, String?) -> Void) {
        guard let n = body["n"] as? Int, let was = body["was"] as? String, let text = body["text"] as? String else { return reply(nil, "bad caption edit") }
        let run = Process(), input = Pipe(), output = Pipe()
        run.executableURL = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".local/bin/bites")
        run.arguments = ["caption", fileURL!.path, String(n)]
        (run.standardInput, run.standardOutput, run.standardError) = (input, output, output)
        let edit = try! JSONSerialization.data(withJSONObject: ["was": was, "text": text])
        DispatchQueue.global().async { [weak self] in
            let failed: String?
            do {
                try run.run()
                input.fileHandleForWriting.write(edit)
                try input.fileHandleForWriting.close()
                let said = String(decoding: output.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                run.waitUntilExit()
                failed = run.terminationStatus == 0 ? nil : said.trimmingCharacters(in: .whitespacesAndNewlines)
            } catch {
                failed = "\(run.executableURL!.path): \(error.localizedDescription)"
            }
            DispatchQueue.main.async {
                if let failed { return reply(nil, failed) }
                reply(nil, nil)
                self?.reveal(beat: nil)
            }
        }
    }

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

/// The page's files. "questions" keeps the questions beside the bite, one file each, in questions/draft (the page's)
/// and questions/sent (the agent's, which bites resolve deletes). "keys" reads and changes the reader's keys: the
/// page's own, and the app's menu keys.
private final class Files: NSObject, WKScriptMessageHandlerWithReply {
    static let names = ["questions", "keys", "caption"]
    weak var doc: BiteDocument?
    init(_ doc: BiteDocument) { self.doc = doc }

    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        let body = message.body as! [String: Any]
        if message.name == "keys" { return replyHandler(Keys.handle(body), nil) }
        guard let doc, let folder = doc.fileURL else { return replyHandler(nil, "no bite") }
        if message.name == "caption" { return doc.editCaption(body, reply: replyHandler) }
        do { replyHandler(try questions(body, folder), nil) } catch { replyHandler(nil, "\(error)") }
    }

    private func questions(_ body: [String: Any], _ folder: URL) throws -> Any? {
        let draft = Questions.folder(folder, "draft"), sent = Questions.folder(folder, "sent"), fm = FileManager.default
        let files = { (dir: URL) in try fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil).filter { $0.pathExtension == "json" } }
        switch body["op"] as? String {
        case "list":
            let read = { (dir: URL) in try files(dir).map { try JSONSerialization.jsonObject(with: Data(contentsOf: $0)) } }
            return ["draft": try read(draft), "sent": try read(sent)]
        case "write":
            guard let q = body["question"] as? [String: Any], let id = Questions.id(q["id"]) else { throw Questions.Refused("bad question") }
            try JSONSerialization.data(withJSONObject: q, options: [.prettyPrinted, .sortedKeys])
                .write(to: draft.appendingPathComponent("\(id).json"), options: .atomic)
        case "delete":
            guard let id = Questions.id(body["id"]) else { throw Questions.Refused("bad question id") }
            try fm.removeItem(at: draft.appendingPathComponent("\(id).json"))
        case "send":
            // A rename, so a listener never reads half a file.
            let moved = try files(draft)
            for f in moved { try fm.moveItem(at: f, to: sent.appendingPathComponent(f.lastPathComponent)) }
            return moved.count
        default:
            throw Questions.Refused("no op \(body["op"] ?? "")")
        }
        return nil
    }
}

enum Questions {
    struct Refused: Error, CustomStringConvertible { let description: String; init(_ d: String) { description = d } }

    static func folder(_ bite: URL, _ state: String) -> URL { bite.appendingPathComponent("questions/\(state)") }

    /// An id is also a file name, so it is letters and digits only.
    static func id(_ value: Any?) -> String? {
        guard let id = value as? String, !id.isEmpty, id.allSatisfy({ $0.isASCII && ($0.isLowercase || $0.isNumber) }) else { return nil }
        return id
    }
}

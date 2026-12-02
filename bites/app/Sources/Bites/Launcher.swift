import AppKit
import SwiftUI

/// The tab behind Cmd-T, Cmd-O and Cmd-L: search every bite, or paste a bite:// link.
enum Launcher {
    private static var open: Set<NSWindow> = []

    static func show() {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 840),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable],
                              backing: .buffered, defer: false)
        window.tabbingMode = .preferred
        window.tabbingIdentifier = "bites"
        window.isRestorable = false
        window.isReleasedWhenClosed = false
        window.title = "Open a bite"
        window.contentView = NSHostingView(rootView: LauncherView { [weak window] in window?.close() })
        if let key = NSApp.keyWindow, key.tabbingIdentifier == "bites" {
            key.addTabbedWindow(window, ordered: .above)
        } else {
            window.center()
        }
        window.makeKeyAndOrderFront(nil)
        open.insert(window)
        NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: window, queue: .main) { _ in
            open.remove(window)
        }
    }
}

private struct Item: Identifiable {
    let folder: URL, title: String, beats: Int, built: Date, haystack: String
    var id: URL { folder }
}

private struct Meta: Decodable { let title: String; let tags: [String]; let beats: [String]; let built: Double }

private func loadItems() -> [Item] {
    let folders = (try? FileManager.default.contentsOfDirectory(at: Bites.home, includingPropertiesForKeys: nil)) ?? []
    return folders.compactMap { folder -> Item? in
        guard folder.pathExtension == "bite",
              let data = try? Data(contentsOf: folder.appendingPathComponent(".build/meta.json")) else { return nil }
        let m = try! JSONDecoder().decode(Meta.self, from: data)
        let slug = folder.deletingPathExtension().lastPathComponent
        return Item(folder: folder, title: m.title, beats: m.beats.count, built: Date(timeIntervalSince1970: m.built),
                    haystack: ([slug, m.title] + m.tags + m.beats).joined(separator: " ").lowercased())
    }.sorted { $0.built > $1.built }
}

/// Every query character appears in order: "smx" finds "softmax".
private func matches(_ query: String, _ haystack: String) -> Bool {
    var rest = haystack[...]
    for ch in query.lowercased() where !ch.isWhitespace {
        guard let i = rest.firstIndex(of: ch) else { return false }
        rest = rest[rest.index(after: i)...]
    }
    return true
}

private struct LauncherView: View {
    let close: () -> Void
    @State private var items = loadItems()
    @State private var query = ""
    @State private var selected = 0
    @FocusState private var focused: Bool

    private var shown: [Item] { items.filter { matches(query, $0.haystack) } }

    var body: some View {
        VStack(spacing: 0) {
            TextField("Search bites, or paste a bite:// link", text: $query)
                .textFieldStyle(.plain)
                .font(.system(size: 22))
                .padding(20)
                .focused($focused)
                .onSubmit(openSelected)
                .onChange(of: query) { selected = 0 }
                .onKeyPress(.downArrow) { selected = min(selected + 1, max(shown.count - 1, 0)); return .handled }
                .onKeyPress(.upArrow) { selected = max(selected - 1, 0); return .handled }
            Divider()
            ScrollViewReader { proxy in
                List(Array(shown.enumerated()), id: \.element.id) { k, item in
                    HStack {
                        Text(item.title).font(.system(size: 15))
                        Spacer()
                        Text("\(item.folder.deletingPathExtension().lastPathComponent) · \(item.beats) beats · \(item.built.formatted(.relative(presentation: .named)))")
                            .font(.system(size: 12)).foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 4)
                    .listRowBackground(k == selected ? Color.accentColor.opacity(0.18) : Color.clear)
                    .contentShape(Rectangle())
                    .onTapGesture { Bites.open(item.folder); close() }
                    .id(k)
                }
                .onChange(of: selected) { proxy.scrollTo(selected) }
            }
            Divider()
            HStack {
                Button("Open File…") { NSDocumentController.shared.openDocument(nil) }
                Spacer()
                Text("\(shown.count) of \(items.count) bites").foregroundStyle(.secondary)
            }
            .padding(12)
        }
        .onAppear { focused = true }
    }

    private func openSelected() {
        let text = query.trimmingCharacters(in: .whitespaces)
        if text.hasPrefix("bite://"), let url = URL(string: text) {
            Bites.open(url)
        } else if shown.indices.contains(selected) {
            Bites.open(shown[selected].folder)
        } else {
            return
        }
        close()
    }
}

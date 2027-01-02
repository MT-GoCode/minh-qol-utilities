import AppKit
// Shows one window per page, `shapes` or `text`, and prints when one closes, and when a lockout covers the screen and lifts again.
// The windows appear on SIGUSR1. Flags apply to the windows after them: --bare has no close button, --untitled no title.
// --cover, --glass and --faint put a window over the one before, until SIGUSR2: an opaque one, one you can see through, and
// an opaque one that is faded as a whole. Everything stays on the built-in display, or the program refuses to start.
setvbuf(stdout, nil, _IOLBF, 0)
let app = NSApplication.shared
app.setActivationPolicy(.accessory)  // or its windows could not show over a full-screen app
var style: NSWindow.StyleMask = [.titled, .closable], titled = true, windows: [NSWindow] = [], covers: [NSWindow] = []
func make(_ frame: NSRect, _ title: String) -> NSWindow {
    let window = NSWindow(contentRect: frame, styleMask: style, backing: .buffered, defer: false)
    (window.title, window.isReleasedWhenClosed) = (title, false)
    // On top and on every desktop, so that using the Mac during the test does not hide them.
    (window.collectionBehavior, window.level) = ([.canJoinAllSpaces, .fullScreenAuxiliary], .floating)
    return window
}
let screen = CGDisplayBounds(CGMainDisplayID())
guard CGDisplayIsBuiltin(CGMainDisplayID()) != 0 else { print("the main display is not the built-in one"); exit(1) }
/// Coloured circles, or lines of code. Tests/contentguard/config.json treats the circles as adult.
final class Page: NSView {
    let shapes: Bool
    init(shapes: Bool) { self.shapes = shapes; super.init(frame: .zero) }
    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.white.setFill()
        bounds.fill()
        for row in 0 ..< (shapes ? 4 : 24) {
            guard shapes else {
                let line = "    loss = model(batch[\(row)]).loss.backward()  # step \(row)"
                line.draw(at: NSPoint(x: 24, y: 16 + row * 20), withAttributes: [.font: NSFont.monospacedSystemFont(ofSize: 14, weight: .regular)])
                continue
            }
            for column in 0 ..< 6 {
                NSColor(hue: CGFloat(row * 6 + column) / 24, saturation: 0.8, brightness: 0.9, alpha: 1).setFill()
                NSBezierPath(ovalIn: NSRect(x: 20 + column * 130, y: 15 + row * 125, width: 110, height: 110)).fill()
            }
        }
    }
}
for argument in CommandLine.arguments.dropFirst() {
    switch argument {
    case "--bare": style = .borderless
    case "--untitled": titled = false
    case "--cover", "--glass", "--faint":
        let normal = style
        style = .borderless
        let cover = make(windows.last!.frame, "text")
        style = normal
        cover.contentView = Page(shapes: false)
        if argument == "--glass" {
            (cover.isOpaque, cover.backgroundColor) = (false, .clear)
            cover.contentView!.alphaValue = 0.5
        }
        if argument == "--faint" { cover.alphaValue = 0.5 }
        covers.append(cover)
    default:
        let frame = NSRect(x: 40 + 260 * windows.count, y: 120, width: 800, height: 520)
        precondition(frame.maxX <= screen.width)
        let window = make(frame, titled ? argument : "")
        window.contentView = Page(shapes: argument.hasPrefix("shapes"))
        NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification, object: window, queue: nil) { _ in print("closed \(argument)") }
        windows.append(window)
    }
}
func on(_ number: Int32, _ act: @escaping () -> Void) -> DispatchSourceSignal {
    signal(number, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
    source.setEventHandler(handler: act)
    source.resume()
    return source
}
let show = on(SIGUSR1) { for window in windows + covers { window.orderFrontRegardless() } }
let uncover = on(SIGUSR2) { for cover in covers { cover.orderOut(nil) } }
var covered = false
Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { _ in
    let list = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as! [[String: Any]]
    let now = list.contains { $0[kCGWindowLayer as String] as! Int == Int(CGShieldingWindowLevel()) }
    if now != covered { print(now ? "covered" : "uncovered") }
    covered = now
}
app.run()

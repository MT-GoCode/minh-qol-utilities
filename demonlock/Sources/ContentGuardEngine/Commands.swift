import AppKit
import DemonlockCore

/// The `demonlock contentguard` subcommands that need the model. Returns only when it is some other command.
///
///     _run                          what launchd keeps running: nothing while disarmed, the guard while armed
///     test                          watch, and only notify
///     setup                         get the model
///     _try <config> <pid>...        the guard for real, with any config, but only for these processes. For Tests/contentguard.sh
///     _score <config> <png>...      score pictures of browser windows and show each question's answer. For tuning a config.
///                                   x.png.title holds the window title of x.png
public func runContentGuardEngine(_ arguments: [String]) {
    guard let command = arguments.first, ["_run", "test", "setup", "_try", "_score"].contains(command) else { return }
    let rest = Array(arguments.dropFirst())
    setvbuf(stdout, nil, _IOLBF, 0)
    setpriority(PRIO_PROCESS, 0, 10)  // everything else on the Mac goes first
    let app = NSApplication.shared  // window capture crashes without a window-server connection
    app.setActivationPolicy(.accessory)
    Task {
        do {
            switch command {
            case "_run": try await runWhileArmed()
            case "test": try await test()
            case "setup":
                guard geteuid() == 0 else { throw GuardError("needs sudo: the model is root-owned") }
                try await Setup.run(modelFolder)
            case "_try": try await tryOut(rest)
            default: try score(rest)
            }
            exit(0)
        } catch {
            FileHandle.standardError.write(Data("✗ contentguard \(command): \(error)\n".utf8))
            exit(1)
        }
    }
    app.run()  // the lockout's windows and input block need it
}

private let modelFolder = URL(fileURLWithPath: Paths.cgModelDir)

/// The one the enforcer last found valid. Nobody else may write it.
private func activeConfig() -> ContentGuardConfig? { try? ContentGuard.readConfig(Paths.cgActiveConfigFile) }

private func isArmed() -> Bool { ContentGuard.isArmed() }

/// Ends when it gets disarmed, and launchd then starts a new one that waits without the model in memory.
private func runWhileArmed() async throws {
    while !isArmed() { try await Task.sleep(for: .seconds(1)) }
    let life = Life()
    life.start(reports: true)
    // Before the model, which takes a while to load: killing this process must not end a lockout.
    if let end = EpochFile.read(Paths.cgLockFile), end > .now {
        say("locked until \(end.ISO8601Format(.iso8601(timeZone: .current))), going on with that")
        do { try await Lockout.run(until: end, life, while: isArmed) } catch { say("could not lock: \(error)") }
    }
    guard CGPreflightScreenCaptureAccess(), AXIsProcessTrusted() else {
        say("waiting for the Screen Recording and Accessibility permissions")  // the enforcer hears which one is missing
        try await Task.sleep(for: .seconds(60))
        return  // a running process does not notice a new permission
    }
    say("loading the model")
    try await Guard(activeConfig, Model(modelFolder), life) { try await Reaction.enforce($0, life, while: isArmed) }.run(while: isArmed)
    say("disarmed")
}

private func test() async throws {
    if isArmed() { throw GuardError("it is armed, so it already watches for real") }
    if let blocker = ContentGuard.blockers().first { throw GuardError(blocker) }
    guard CGRequestScreenCaptureAccess() else {
        throw GuardError("this terminal needs Screen Recording: System Settings > Privacy & Security, then start it again")
    }
    let life = Life()
    life.start(reports: false)
    say("test mode: it only notifies")
    try await Guard(activeConfig, Model(modelFolder), life, react: Reaction.notify).run { !isArmed() }
    say("armed now, so test mode ends")
}

private func tryOut(_ arguments: [String]) async throws {
    guard let path = arguments.first else { throw GuardError("needs a config") }
    let config = try ContentGuard.readConfig(path)
    let pids = try arguments.dropFirst().map { text in
        guard let pid = pid_t(text) else { throw GuardError("not a process id: \(text)") }
        return pid
    }
    let life = Life()
    life.start(reports: false)
    try await Guard({ config }, Model(modelFolder), life, only: Set(pids)) { try await Reaction.enforce($0, life) { true } }.run { true }
}

private func score(_ arguments: [String]) throws {
    guard let path = arguments.first else { throw GuardError("needs a config") }
    let config = try ContentGuard.readConfig(path), model = try Model(modelFolder)
    for path in arguments.dropFirst() {
        guard let image = NSImage(contentsOfFile: path)?.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
            throw GuardError("not a picture: \(path)")
        }
        let title = try String(contentsOfFile: path + ".title", encoding: .utf8)
        let picture = Picture(image, maxPixels: config.megapixels * 1e6), start = ContinuousClock.now
        let answers = try model.answers(picture, app: "Google Chrome", title: title, config, rest: 0), score = config.score(answers)
        print(String(format: "%.3f %@ %5.0f ms  %dx%d  [%@]  %@", score, config.level(score) == nil ? "ok   " : "ADULT",
                     (ContinuousClock.now - start) / .milliseconds(1), picture.width, picture.height,
                     answers.map { String(format: "%.4f", $0) }.joined(separator: " "), path))
    }
}

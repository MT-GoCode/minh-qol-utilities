import ApplicationServices
import DemonlockCore
import Foundation

/// What the rest of demonlock needs to know about this process, kept by one thread that nothing else can block.
/// A guard that hangs looks just like one that sees nothing bad, so that thread also starts the process over when it is stuck.
final class Life: @unchecked Sendable {
    /// One step, such as scoring a window, takes seconds. A lockout gives a sign every time it redraws.
    private static let limit = Duration.seconds(120)

    private let lock = NSLock()
    private var lastSign = SuspendingClock.now  // stands still while the Mac sleeps
    private var checkedAt: Double?
    private var lockUntil: Double?

    /// Still moving.
    func sign() { lock.withLock { lastSign = .now } }

    /// Finished a check, or is showing a lockout, which is just as good.
    func checked(lockUntil: Double? = nil) {
        lock.withLock { (lastSign, checkedAt, self.lockUntil) = (.now, Date().timeIntervalSince1970, lockUntil) }
    }

    /// With `reports`, the root enforcer hears once a second that this is running and when it last checked.
    func start(reports: Bool) {
        let sender = FeedSender()
        Thread.detachNewThread { [self] in
            while true {
                Thread.sleep(forTimeInterval: 1)
                let (silent, checkedAt, lockUntil) = lock.withLock { (SuspendingClock.now - lastSign, self.checkedAt, self.lockUntil) }
                if reports {
                    sender.send(GuardBeat(guardTs: Date().timeIntervalSince1970, checkedAt: checkedAt, screenRecording: CGPreflightScreenCaptureAccess(),
                                          accessibility: AXIsProcessTrusted(), lockUntil: lockUntil))
                }
                if silent > Self.limit {
                    say("stuck for \(silent.components.seconds) s, starting over")
                    startOver()
                }
            }
        }
    }

    /// Replaces this process with a fresh copy of itself: same process id, same terminal, same permissions.
    private func startOver() -> Never {
        var none = sigset_t()
        sigemptyset(&none)
        pthread_sigmask(SIG_SETMASK, &none, nil)  // this thread ignores signals, and the new process would inherit that
        execv(Bundle.main.executablePath!, CommandLine.unsafeArgv)
        say("could not start over: \(String(cString: strerror(errno)))")
        exit(1)
    }
}

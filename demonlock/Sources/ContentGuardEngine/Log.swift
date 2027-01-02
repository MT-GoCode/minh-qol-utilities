import Foundation

/// One line with the time, to this process's output and to the log file. The file holds window titles, so only its owner may read it.
func say(_ line: String) {
    let line = "\(Date.now.ISO8601Format(.iso8601(timeZone: .current))) \(line)"
    print(line)
    if lseek(logFile, 0, SEEK_END) > 50_000_000 { ftruncate(logFile, 0) }  // a busy day writes about 3 MB
    write(logFile, line + "\n", line.utf8.count + 1)
}

private let logFile = open(NSHomeDirectory() + "/Library/Logs/demonlock-contentguard.log", O_WRONLY | O_APPEND | O_CREAT, 0o600)

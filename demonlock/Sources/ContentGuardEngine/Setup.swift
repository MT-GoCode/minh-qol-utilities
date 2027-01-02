import CryptoKit
import DemonlockCore
import Foundation

struct Download { let name, url, sha256: String }

/// Gets the model in place and proves that it works. Runs as root, because nobody else may change the model. Safe to run
/// again: finished steps are only checked.
enum Setup {
    static func run(_ folder: URL) async throws {
        let ready = URL(fileURLWithPath: Paths.cgModelReadyFile)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        for file in Model.files { try await fetch(file, into: folder) }
        try Model.prepare(folder)
        if !FileManager.default.fileExists(atPath: folder.appending(path: Model.weights).path) {
            for file in Model.originals { try await fetch(file, into: folder) }
            print("packing   \(Model.weights)")
            try Model.pack(folder)
        }
        for original in Model.originals.map({ folder.appending(path: $0.name) }) where FileManager.default.fileExists(atPath: original.path) {
            try FileManager.default.removeItem(at: original)
        }
        try Model(folder).check()
        for file in try FileManager.default.contentsOfDirectory(atPath: folder.path) {  // the guard, which is not root, has to read them
            try FileManager.default.setAttributes([.ownerAccountID: 0, .groupOwnerAccountID: 0, .posixPermissions: 0o644], ofItemAtPath: folder.path + "/" + file)
        }
        try Data().write(to: ready)
        print("✓ the model is ready")
    }

    private static func fetch(_ file: Download, into folder: URL) async throws {
        let url = folder.appending(path: file.name)
        if !FileManager.default.fileExists(atPath: url.path) {
            print("download  \(file.name)")
            let (temporary, response) = try await URLSession.shared.download(from: URL(string: file.url)!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw GuardError("download failed: \(response)") }
            try FileManager.default.moveItem(at: temporary, to: url)
        }
        guard try sha256(url) == file.sha256 else { throw GuardError("\(url.path) is not the expected file. Delete it and run setup again") }
        print("verified  \(file.name)")
    }

    private static func sha256(_ url: URL) throws -> String {
        let file = try FileHandle(forReadingFrom: url)
        var hash = SHA256()
        while let chunk = try autoreleasepool(invoking: { try file.read(upToCount: 8 << 20) }), !chunk.isEmpty { hash.update(data: chunk) }
        return hash.finalize().map { String(format: "%02x", $0) }.joined()
    }
}

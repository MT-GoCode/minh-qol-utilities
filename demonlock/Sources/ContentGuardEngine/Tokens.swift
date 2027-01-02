import Foundation

/// The model's tokenizer, read in place from one packed file, so it costs clean pages instead of dirty memory.
/// Layout, little-endian UInt32: merge count n, 256 byte tokens, n merges (left, right, result) sorted by pair.
struct Tokens {
    /// The only added tokens the prompt uses. Window titles cannot contain them.
    private static let markers = ["<|im_start|>": 248_045, "<|im_end|>": 248_046, "<|vision_start|>": 248_053, "<|vision_end|>": 248_054,
                                  "<think>": 248_068, "</think>": 248_069]
    private static let marker = try! NSRegularExpression(pattern: "<\\|(?:im_start|im_end|vision_start|vision_end)\\|>|</?think>")
    /// From tokenizer.json.
    private static let word = try! NSRegularExpression(pattern: #"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"#)

    private let file: Data
    private let merges: Int

    init(_ url: URL) throws {
        file = try Data(contentsOf: url, options: .alwaysMapped)
        merges = Int(file.withUnsafeBytes { $0.load(as: UInt32.self) })
    }

    func encode(_ text: String) -> [Int] {
        file.withUnsafeBytes { raw in
            let numbers = raw.bindMemory(to: UInt32.self), table = numbers[257...]
            /// The token two neighbors merge into. A lower token merges first.
            func merged(_ left: UInt32, _ right: UInt32) -> UInt32 {
                let pair = UInt64(left) << 32 | UInt64(right)
                var (low, high) = (0, merges)
                while low < high {
                    let middle = (low + high) / 2, at = table.startIndex + middle * 3
                    let key = UInt64(table[at]) << 32 | UInt64(table[at + 1])
                    if key == pair { return table[at + 2] }
                    if key < pair { low = middle + 1 } else { high = middle }
                }
                return .max
            }
            func bpe(_ piece: String) -> [Int] {
                var ids = piece.utf8.map { numbers[1 + Int($0)] }
                var next = zip(ids, ids.dropFirst()).map(merged)
                while let best = next.min(), best != .max {
                    let i = next.firstIndex(of: best)!
                    ids[i] = best
                    ids.remove(at: i + 1); next.remove(at: i)
                    if i < next.count { next[i] = merged(best, ids[i + 1]) }
                    if i > 0 { next[i - 1] = merged(ids[i - 1], best) }
                }
                return ids.map(Int.init)
            }
            return Self.split(text, Self.marker).flatMap { part -> [Int] in
                if let id = Self.markers[part] { return [id] }
                return Self.split(part.precomposedStringWithCanonicalMapping, Self.word).flatMap(bpe)
            }
        }
    }

    /// The matches and the text between them. Offsets are UTF-16, as NSRegularExpression counts.
    private static func split(_ text: String, _ regex: NSRegularExpression) -> [String] {
        let text = text as NSString
        var parts: [String] = [], start = 0
        func take(_ end: Int) { if end > start { parts.append(text.substring(with: NSRange(location: start, length: end - start))) }; start = end }
        for match in regex.matches(in: text as String, range: NSRange(location: 0, length: text.length)) {
            take(match.range.location); take(NSMaxRange(match.range))
        }
        take(text.length)
        return parts
    }

    /// Builds the packed file from the published tokenizer.json. Every merge's result has a higher token than the merge
    /// before it, which is what lets the token stand in for the merge order.
    static func pack(_ json: URL, to url: URL) throws {
        let model = (try JSONSerialization.jsonObject(with: Data(contentsOf: json)) as! [String: Any])["model"] as! [String: Any]
        let ids = model["vocab"] as! [String: UInt32]
        // GPT-2's alphabet: printable Latin-1 stands for itself, the other bytes for U+0100 and up.
        var alphabet: [Character] = [], spare: UInt32 = 256
        for byte in UInt32(0) ..< 256 {
            let own = (33 ... 126).contains(byte) || (161 ... 172).contains(byte) || byte >= 174
            alphabet.append(Character(UnicodeScalar(own ? byte : spare)!))
            if !own { spare += 1 }
        }
        var merges: [(pair: UInt64, result: UInt32)] = [], last: UInt32 = 0
        for merge in model["merges"] as! [[String]] {
            let result = ids[merge[0] + merge[1]]!
            precondition(result > last, "the merges are not in token order")
            last = result
            merges.append((UInt64(ids[merge[0]]!) << 32 | UInt64(ids[merge[1]]!), result))
        }
        merges.sort { $0.pair < $1.pair }
        let numbers = [UInt32(merges.count)] + alphabet.map { ids[String($0)]! }
            + merges.flatMap { [UInt32($0.pair >> 32), UInt32(truncatingIfNeeded: $0.pair), $0.result] }
        try numbers.withUnsafeBytes { Data($0) }.write(to: url, options: .atomic)
    }
}

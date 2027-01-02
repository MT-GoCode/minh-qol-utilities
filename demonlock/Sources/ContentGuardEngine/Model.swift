import AppKit
import DemonlockCore
import Foundation
import MLX
import MLXNN

/// SingVL S1 4B, a Qwen3.5 vision model trained to answer a multiple-choice question with one token.
/// Only this file and Tokens.swift know which model ContentGuard uses. A replacement needs the same
/// `files`, `originals`, `weights`, `tile`, `minPixels`, `prepare`, `pack`, `init(_:)`, `answers`, `check` and `memory`.
final class Model {
    private static let source = "https://huggingface.co/inclusionAI/SingVL_S1_4B/resolve/c0846efa6a53bd21537f0f78e262dadcdabf39f7/"
    static let files = [
        Download(name: "tokenizer.json", url: source + "tokenizer.json",
                 sha256: "06b9509352d2af50381ab2247e083b80d32d5c0aba91c272ca9ff729b6a0e523"),
        // The photo in `check`.
        Download(name: "sheep.jpg", url: "https://raw.githubusercontent.com/Valen-Team/Valen/35f673ac0ea571953fdc3bbc75348cf24392f958/assets/cookbook/sheep.jpg",
                 sha256: "5aca67b6f53fb2c17d6bff138ee8f03583d05282f9853ea8f46e0a060cb63edf"),
    ]
    /// The published 16-bit weights. Setup packs them into `weights` and deletes them.
    static let originals = [
        Download(name: "original-1.safetensors", url: source + "model-00001-of-00002.safetensors",
                 sha256: "a4c9af54242dd89feb5ebbaa177a10986c9ac4296f4911adb638bebb8c6f8d78"),
        Download(name: "original-2.safetensors", url: source + "model-00002-of-00002.safetensors",
                 sha256: "578ea1fd72471be79994d42d5e1bba68bbc382fec8743e7ebf5626036324dd50"),
    ]
    /// `Paths.cgModelReadyFile` is named after it, so a Mac with an older model counts as not set up.
    static let weights = "singvl-4b.safetensors"
    private static let tokens = "tokens.bin"
    /// Pixels per side of the square that becomes one token.
    static let tile = 32
    /// 64 tokens, the fewest per picture the model was trained on.
    static let minPixels = 65_536

    /// It answers with one of the tokens "AA", "AB", "AC" and so on. It knows 256 of them, and these are the first `ContentGuardConfig.maxOptions`.
    private static let labels = [5840, 1803, 1646, 1745, 13276, 8018, 1825, 28946, 15015, 29595, 11568, 939, 1354,
                                 1058, 18183, 2456, 88898, 905, 1846, 802, 33869, 7839, 14006, 2860, 2926, 22828]

    private let tokenizer: Tokens
    private let words: Tensors
    private let vision: Vision
    private let layers: [Layer]
    private let norm: Norm
    private let folder: URL

    init(_ folder: URL) throws {
        // Scratch buffers MLX may keep for reuse within a score. After it they all go back to macOS.
        Memory.cacheLimit = 256 << 20
        self.folder = folder
        tokenizer = try Tokens(folder.appending(path: Self.tokens))
        let tensors = try Tensors(folder.appending(path: Self.weights)), language = tensors.under("model.language_model")
        words = language.under("embed_tokens")
        vision = Vision(tensors.under("model.visual"))
        layers = (0 ..< 32).map { Layer(language.under("layers.\($0)"), recurrent: $0 % 4 != 3) }
        norm = Norm(language.under("norm"))
    }

    static var memory: String {
        String(format: "memory: model %.2f GB, peak %.2f GB", Double(Memory.activeMemory) / 1e9, Double(Memory.peakMemory) / 1e9)
    }

    /// Makes the small file the tokenizer reads, from the published one.
    static func prepare(_ folder: URL) throws {
        try Tokens.pack(folder.appending(path: "tokenizer.json"), to: folder.appending(path: tokens))
    }

    /// Shrinks the big matrices: 4-bit for the language part, 8-bit for the more delicate vision part.
    static func pack(_ folder: URL) throws {
        var all: [String: MLXArray] = [:], packed: [String: MLXArray] = [:]
        for part in originals { try all.merge(loadArrays(url: folder.appending(path: part.name))) { _, new in new } }
        for name in all.keys.sorted() {
            // Removed as we go, so the whole 16-bit model is never in memory at once.
            let tensor = all.removeValue(forKey: name)!
            if !name.contains("embed"), name.hasSuffix(".weight"), tensor.ndim == 2 {
                let (weight, scales, biases) = quantized(tensor, groupSize: 64, bits: name.hasPrefix("model.visual.") ? 8 : 4)
                let stem = name.dropLast("weight".count)
                (packed[name], packed[stem + "scales"], packed[stem + "biases"]) = (weight, scales, biases!)
                eval(weight, scales, biases!)
            } else {
                packed[name] = tensor
            }
        }
        // Moved into place only when complete, so an interrupted setup starts this step again.
        let partial = folder.appending(path: "partial.safetensors")
        try save(packed, partial)
        try FileManager.default.moveItem(at: partial, to: folder.appending(path: weights))
    }

    /// A safetensors file with the header padded so every number is aligned, or Metal could not use it in place. MLX's own
    /// writer does not do that. A whole page is more than needed, but simple.
    private static func save(_ tensors: [String: MLXArray], _ url: URL) throws {
        var header: [String: Any] = [:], end = 0
        let names = tensors.keys.sorted()
        for name in names {
            let tensor = tensors[name]!, type = Tensors.types.first { $0.value == tensor.dtype }!.key
            header[name] = ["dtype": type, "shape": tensor.shape, "data_offsets": [end, end + tensor.nbytes]]
            end += tensor.nbytes
        }
        var json = try JSONSerialization.data(withJSONObject: header)
        json.append(Data(repeating: UInt8(ascii: " "), count: Int(vm_page_size) - (8 + json.count) % Int(vm_page_size)))
        try withUnsafeBytes(of: UInt64(json.count)) { Data($0) + json }.write(to: url)
        let file = try FileHandle(forWritingTo: url)
        try file.seekToEnd()
        for name in names { try file.write(contentsOf: tensors[name]!.asData(access: .copy).data) }
        try file.close()
    }

    /// Each question's answer: the chance, from 0 to 1, that the window is being used for something adult. Only the first one's if
    /// that is below `enoughBelow`.
    /// `rest` is how long the GPU is left free after each short burst, as a share of how long the burst took.
    func answers(_ picture: Picture, app: String, title: String, _ settings: ContentGuardConfig, rest: Double) throws -> [Double] {
        // Window titles come from web pages, so they must not be able to forge the model's own markers.
        func safe(_ text: String) -> String { text.replacingOccurrences(of: "<", with: "< ") }
        func adult(_ answer: [Double], _ question: ContentGuardConfig.Question) -> Double {
            zip(answer, question.options).reduce(0) { $0 + ($1.1.adult ? $1.0 : 0) }
        }
        let first = settings.questions[0]
        let answers = try ask(picture, "App: \(safe(app))\nWindow title: \(safe(title))", settings.questions, rest: rest) {
            adult($0, first) < settings.enoughBelow
        }
        return zip(answers, settings.questions).map(adult)
    }

    /// The probability of each option, for each question. Only for the first one if its answer is enough.
    private func ask(_ picture: Picture?, _ context: String, _ questions: [ContentGuardConfig.Question], rest: Double,
                     isEnough: ([Double]) -> Bool = { _ in false }) throws -> [[Double]] {
        try withError { error in  // otherwise a GPU error ends the process
            let view = picture.map { picture in
                let tiles = picture.busyTiles
                return View(tokens: vision(picture, tiles, rest: rest), tiles: tiles, side: max(picture.height, picture.width) / Self.tile)
            }
            var answers: [[Double]] = []
            for question in questions {
                defer { Memory.clearCache() }
                let answer = think(question.picture ? view : nil, context, question, rest: rest)
                eval(answer)
                try error.check()
                answers.append(answer.asArray(Float.self).map(Double.init))
                if isEnough(answers[0]) { break }
            }
            return answers
        }
    }

    /// A picture as the language layers read it. All questions about a picture share one.
    private struct View {
        let tokens: MLXArray
        let tiles: [(row: Int, column: Int)]
        let side: Int
    }

    /// The wording around the question is the one it was trained on.
    private func think(_ view: View?, _ context: String, _ question: ContentGuardConfig.Question, rest: Double) -> MLXArray {
        var input: [MLXArray] = [], positions: [[Int32]] = [[], [], []], next: Int32 = 0
        func add(_ text: String) {
            let tokens = tokenizer.encode(text)
            input.append(words.rows("weight", tokens))
            for axis in 0 ..< 3 { positions[axis] += next ..< next + Int32(tokens.count) }
            next += Int32(tokens.count)
        }
        let start = "<|im_start|>user\nSolve the multiple-choice question and output ONLY the index token of the correct option.\n\n### Question:\n"
        let options = question.options.enumerated().map { "A\(Character(UnicodeScalar(65 + UInt8($0)))): \($1.meaning)" }.joined(separator: "\n")
        let end = "\(context)\(question.question)\n\n### Options:\n\(options)<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
        if let view {
            add(start + "<|vision_start|>")
            input.append(view.tokens)
            // A picture's tokens share one time step and are placed by row and column.
            for (row, column) in view.tiles {
                positions[0].append(next); positions[1].append(next + Int32(row)); positions[2].append(next + Int32(column))
            }
            next += Int32(view.side)
            add("<|vision_end|>\n" + end)
        } else {
            add(start + end)
        }

        var x = concatenated(input, axis: 0).expandedDimensions(axis: 0)
        let rotation = Rotation.text(positions)
        for layer in layers {
            x = layer(x, rotation)
            GPU.burst(x, rest: rest)
        }
        let labels = words.rows("weight", Array(Self.labels[..<question.options.count])).asType(.float32)
        return softmax(matmul(labels, norm(x)[0, -1].asType(.float32)))
    }

    /// Asks two easy questions and compares with what this code answered when the port was proven right. The authors only
    /// published answers for their earlier weights. With those, this code said 0.994 where they say 0.996.
    func check() throws {
        func choice(_ question: String, _ options: [String]) -> ContentGuardConfig.Question {
            .init(question: question, weight: 1, picture: true, options: options.map { .init(name: $0, meaning: $0, adult: false) })
        }
        let photo = NSImage(contentsOf: folder.appending(path: "sheep.jpg"))!.cgImage(forProposedRect: nil, context: nil, hints: nil)!
        let text = try ask(nil, "The color is red. ", [choice("Which color is named?", ["Red", "Blue"])], rest: 0)[0][0]
        let sheep = try ask(Picture(photo, maxPixels: 512 * 352), "", [choice("What is a group of these animals called?", ["pride", "flock", "clowder", "gang"])], rest: 0)[0][1]
        for (name, answer, expected) in [("text", text, 0.9765), ("photo", sheep, 0.9734)] {
            print(String(format: "answer    %@ %.4f, expected %.4f", name, answer, expected))
            guard abs(answer - expected) < 0.01 else { throw GuardError("the model does not answer as it should") }
        }
    }
}

private enum GPU {
    /// Runs the work so far, then rests for a share of the time it took. The screen shares this GPU: short bursts leave it
    /// gaps to draw in, and the busier the GPU is, the longer a burst takes and the longer this rests. It also frees scratch memory.
    /// Bursts of one layer take a quarter less energy than bursts of two or no rest at all, measured on an M5 Pro in High
    /// Power mode. Longer rests saved no more.
    static func burst(_ x: MLXArray, rest: Double) {
        let start = SuspendingClock.now  // stops while the Mac is asleep, or this would rest for as long as it slept
        eval(x)
        if rest > 0 { Thread.sleep(forTimeInterval: (SuspendingClock.now - start) / .seconds(1) * rest) }
    }
}

// MARK: - Weights

/// The weight file, mapped instead of read: the GPU uses it in place, macOS loads the pages that are used and can drop them
/// again without swapping, and none of it counts as the app's own memory.
private struct Tensors {
    static let types: [String: DType] = ["BF16": .bfloat16, "F32": .float32, "U32": .uint32]
    private let file: NSData
    private let header: [String: Any]
    private let start: Int
    private var prefix = ""

    init(_ url: URL) throws {
        file = try NSData(contentsOf: url, options: .alwaysMapped)
        let size = Int(file.bytes.loadUnaligned(as: UInt64.self))
        header = try JSONSerialization.jsonObject(with: file.subdata(with: NSRange(location: 8, length: size))) as! [String: Any]
        start = 8 + size
    }

    func under(_ name: String) -> Tensors {
        var out = self
        out.prefix += name + "."
        return out
    }

    private func entry(_ name: String) -> (shape: [Int], type: DType, bytes: Range<Int>) {
        let entry = header[prefix + name] as! [String: Any], offsets = entry["data_offsets"] as! [Int]
        return (entry["shape"] as! [Int], Self.types[entry["dtype"] as! String]!, start + offsets[0] ..< start + offsets[1])
    }

    subscript(_ name: String) -> MLXArray {
        let (shape, type, bytes) = entry(name), page = Int(vm_page_size)
        precondition(bytes.lowerBound % type.size == 0, "Metal reads garbage from numbers that are not aligned")
        // Metal only takes whole pages, so this covers the pages the tensor touches and then narrows down to it.
        let first = bytes.lowerBound / page * page, last = (bytes.upperBound + page - 1) / page * page
        let pages = MLXArray(rawPointer: UnsafeMutableRawPointer(mutating: file.bytes + first), [last - first], dtype: .uint8) { [file] in _ = file }
        // If Metal refuses the pages, MLX silently copies them, and the whole model is back in memory.
        precondition(pages.asData(access: .noCopy).data.withUnsafeBytes { $0.baseAddress } == file.bytes + first, "the weights were copied")
        return pages[bytes.lowerBound - first ..< bytes.upperBound - first].view(dtype: type).reshaped(shape)
    }

    /// The given rows of a table, copied. A prompt uses a few hundred of the 248,320 word vectors, and the whole table is 1 GB.
    func rows(_ name: String, _ rows: [Int]) -> MLXArray {
        let (shape, type, bytes) = entry(name), size = shape[1] * type.size
        var out = Data(capacity: rows.count * size)
        for row in rows { out.append(file.bytes.assumingMemoryBound(to: UInt8.self) + bytes.lowerBound + row * size, count: size) }
        return MLXArray(out, [rows.count, shape[1]], dtype: type)
    }
}

private struct Dense {
    let weight, scales, biases: MLXArray
    let bias: MLXArray?
    let bits: Int

    init(_ t: Tensors, bias hasBias: Bool = false) {
        (weight, scales, biases, bias) = (t["weight"], t["scales"], t["biases"], hasBias ? t["bias"] : nil)
        bits = weight.dim(1) * 32 / (scales.dim(1) * 64)
    }

    func callAsFunction(_ x: MLXArray) -> MLXArray {
        let y = quantizedMM(x, weight, scales: scales, biases: biases, groupSize: 64, bits: bits)
        return bias.map { y + $0 } ?? y
    }
}

private struct Norm {
    let weight: MLXArray
    /// Published as the difference from 1, except inside `Recurrent`.
    init(_ t: Tensors, fromOne: Bool = true) {
        weight = t["weight"].asType(.float32) + (fromOne ? 1 : 0)
        eval(weight)  // here and below: computed at the start, where a GPU error ends the process instead of leaving a bad weight behind
    }
    func callAsFunction(_ x: MLXArray) -> MLXArray { MLXFast.rmsNorm(x, weight: weight, eps: 1e-6).asType(x.dtype) }
}

// MARK: - Rotary positions

private struct Rotation {
    /// [token, 1, angle] and [token, half, angle]
    private let cosine, sine: MLXArray
    /// One GPU pass, straight from 16 bits to 16 bits.
    private static let turn = compile(shapeless: true) { (a: [MLXArray]) -> [MLXArray] in
        [(a[0] * a[2] + a[1] * a[3]).asType(a[0].dtype)]
    }

    private init(_ angles: MLXArray) {
        let s = sin(angles)
        (cosine, sine) = (cos(angles).expandedDimensions(axis: -2), stacked([-s, s], axis: -2))
    }

    private static func frequencies(_ count: Int, base: Float) -> MLXArray {
        MLXArray((0 ..< count).map { pow(base, -Float($0) / Float(count)) })
    }

    /// Frequencies take turns between time, row and column.
    static func text(_ positions: [[Int32]]) -> Rotation {
        let axes = MLXArray((0 ..< 32).map { Int32($0 % 3) })
        let p = MLXArray(positions.flatMap { $0 }, [3, positions[0].count]).asType(.float32)
        return Rotation(p[axes].T * frequencies(32, base: 10_000_000))
    }

    static func vision(rows: [Int32], columns: [Int32]) -> Rotation {
        let f = frequencies(16, base: 10_000)
        func angles(_ p: [Int32]) -> MLXArray { MLXArray(p, [p.count, 1]).asType(.float32) * f }
        return Rotation(concatenated([angles(rows), angles(columns)], axis: -1))
    }

    /// Turns the leading dimensions of each head and leaves any others alone.
    func callAsFunction(_ x: MLXArray) -> MLXArray {
        let n = cosine.dim(-1) * 2, turned = x[.ellipsis, ..<n]
        let halves = turned.reshaped(Array(turned.shape.dropLast()) + [2, n / 2])
        let out = Self.turn([halves, halves[.ellipsis, .stride(by: -1), 0...], cosine, sine])[0].reshaped(turned.shape)
        return n == x.dim(-1) ? out : concatenated([out, x[.ellipsis, n...]], axis: -1)
    }
}

// MARK: - Vision

private struct Vision {
    private struct Block {
        let norm1, bias1, norm2, bias2: MLXArray
        let qkv, project, expand, reduce: Dense

        init(_ t: Tensors) {
            (norm1, bias1, norm2, bias2) = (t["norm1.weight"], t["norm1.bias"], t["norm2.weight"], t["norm2.bias"])
            (qkv, project) = (Dense(t.under("attn.qkv"), bias: true), Dense(t.under("attn.proj"), bias: true))
            (expand, reduce) = (Dense(t.under("mlp.linear_fc1"), bias: true), Dense(t.under("mlp.linear_fc2"), bias: true))
        }

        func callAsFunction(_ x: MLXArray, _ rotation: Rotation) -> MLXArray {
            let n = x.dim(0)
            let heads = qkv(MLXFast.layerNorm(x, weight: norm1, bias: bias1, eps: 1e-6)).reshaped(n, 3, 16, 64).transposed(1, 2, 0, 3)
            let seen = MLXFast.scaledDotProductAttention(
                queries: rotation(heads[0..<1]), keys: rotation(heads[1..<2]), values: heads[2..<3], scale: 1 / 8, mask: .none)
            let y = x + project(seen.transposed(0, 2, 1, 3).reshaped(n, -1))
            return y + reduce(geluApproximate(expand(MLXFast.layerNorm(y, weight: norm2, bias: bias2, eps: 1e-6))))
        }
    }

    private let patch, patchBias, places, mergeNorm, mergeBias: MLXArray
    private let blocks: [Block]
    private let expand, reduce: Dense

    init(_ t: Tensors) {
        // The model reads video as pairs of frames. A still picture is the same frame twice, so the two weights add up.
        patch = t["patch_embed.proj.weight"].asType(.float32).sum(axis: 2).transposed(0, 2, 3, 1).reshaped(1024, -1).T.asType(.bfloat16)
        eval(patch)
        (patchBias, places) = (t["patch_embed.proj.bias"], t["pos_embed.weight"])
        blocks = (0 ..< 24).map { Block(t.under("blocks.\($0)")) }
        (mergeNorm, mergeBias) = (t["merger.norm.weight"], t["merger.norm.bias"])
        (expand, reduce) = (Dense(t.under("merger.linear_fc1"), bias: true), Dense(t.under("merger.linear_fc2"), bias: true))
    }

    /// One vector per given tile. The model sees 16x16 patches, ordered so each tile's four sit together.
    func callAsFunction(_ picture: Picture, _ tiles: [(row: Int, column: Int)], rest: Double) -> MLXArray {
        let rows = picture.height / 16, columns = picture.width / 16
        let bgra = MLXArray(picture.bgra, [picture.height, picture.width, 4], type: UInt8.self)
        let rgb = bgra[.ellipsis, MLXArray([2, 1, 0] as [Int32])].asType(.float32) / 127.5 - 1
        let patches = rgb.reshaped([rows / 2, 2, 16, columns / 2, 2, 16, 3]).transposed(0, 3, 1, 4, 2, 5, 6)
            .reshaped(rows * columns / 4, 4, -1)[MLXArray(tiles.map { Int32($0.row * columns / 2 + $0.column) })]
            .reshaped(tiles.count * 4, -1).asType(.bfloat16)

        var patchRows: [Int32] = [], patchColumns: [Int32] = []
        for (row, column) in tiles {
            patchRows += [0, 0, 1, 1].map { Int32(row * 2 + $0) }
            patchColumns += [0, 1, 0, 1].map { Int32(column * 2 + $0) }
        }
        let rotation = Rotation.vision(rows: patchRows, columns: patchColumns)
        var x = matmul(patches, patch) + patchBias + place(patchRows, patchColumns, rows, columns)
        for block in blocks {
            x = block(x, rotation)
            GPU.burst(x, rest: rest)
        }
        x = MLXFast.layerNorm(x, weight: mergeNorm, bias: mergeBias, eps: 1e-6).reshaped(tiles.count, -1)
        return reduce(gelu(expand(x)))
    }

    /// Learned positions exist for a 48x48 grid. Other sizes blend the four nearest.
    private func place(_ patchRows: [Int32], _ patchColumns: [Int32], _ rows: Int, _ columns: Int) -> MLXArray {
        func spread(_ p: [Int32], _ count: Int) -> [Float] { p.map { Float($0) * 47 / Float(count - 1) } }
        let (r, c) = (spread(patchRows, rows), spread(patchColumns, columns))
        var sum = MLXArray(Float(0))
        for (down, right) in [(0, 0), (0, 1), (1, 0), (1, 1)] {
            let index = zip(r, c).map { Int32(min(Int($0) + down, 47) * 48 + min(Int($1) + right, 47)) }
            let share = zip(r, c).map { row, column in
                let (y, x) = (row - row.rounded(.down), column - column.rounded(.down))
                return (down == 1 ? y : 1 - y) * (right == 1 ? x : 1 - x)
            }
            sum = sum + places[MLXArray(index)] * MLXArray(share, [share.count, 1])
        }
        return sum.asType(.bfloat16)
    }
}

// MARK: - Language layers

private struct Layer {
    private let norm1, norm2: Norm
    private let mixer: any Mixer
    private let gate, up, down: Dense
    /// Compiled into one GPU pass.
    private static let gated = compile(shapeless: true) { (a: [MLXArray]) -> [MLXArray] in [silu(a[0]) * a[1]] }

    init(_ t: Tensors, recurrent: Bool) {
        norm1 = Norm(t.under("input_layernorm"))
        norm2 = Norm(t.under("post_attention_layernorm"))
        mixer = recurrent ? Recurrent(t.under("linear_attn")) : Attention(t.under("self_attn"))
        (gate, up, down) = (Dense(t.under("mlp.gate_proj")), Dense(t.under("mlp.up_proj")), Dense(t.under("mlp.down_proj")))
    }

    func callAsFunction(_ x: MLXArray, _ rotation: Rotation) -> MLXArray {
        let y = x + mixer(norm1(x), rotation)
        let z = norm2(y)
        return y + down(Self.gated([gate(z), up(z)])[0])
    }
}

private protocol Mixer {
    func callAsFunction(_ x: MLXArray, _ rotation: Rotation) -> MLXArray
}

/// Every token sees the whole prompt. Stock Qwen3.5 only looks back.
private struct Attention: Mixer {
    private let q, k, v, out: Dense
    private let qNorm, kNorm: Norm

    init(_ t: Tensors) {
        (q, k, v, out) = (Dense(t.under("q_proj")), Dense(t.under("k_proj")), Dense(t.under("v_proj")), Dense(t.under("o_proj")))
        (qNorm, kNorm) = (Norm(t.under("q_norm")), Norm(t.under("k_norm")))
    }

    func callAsFunction(_ x: MLXArray, _ rotation: Rotation) -> MLXArray {
        let n = x.dim(1)
        let parts = q(x).reshaped(1, n, -1, 512).split(parts: 2, axis: -1)
        let queries = rotation(qNorm(parts[0]).transposed(0, 2, 1, 3))
        let keys = rotation(kNorm(k(x).reshaped(1, n, -1, 256)).transposed(0, 2, 1, 3))
        let values = v(x).reshaped(1, n, -1, 256).transposed(0, 2, 1, 3)
        let seen = MLXFast.scaledDotProductAttention(queries: queries, keys: keys, values: values, scale: 1 / 16, mask: .none)
        return out(seen.transposed(0, 2, 1, 3).reshaped(1, n, -1) * sigmoid(parts[1].reshaped(1, n, -1)))
    }
}

/// Gated DeltaNet: a running memory that reads left to right.
private struct Recurrent: Mixer {
    private let qkv, z, a, b, out: Dense
    private let mix, decay, step: MLXArray
    private let norm: Norm
    /// Compiled into one GPU pass. MLX's own grouped convolution is far slower at this shape.
    private static let blend = compile(shapeless: true) { (a: [MLXArray]) -> [MLXArray] in
        let m = a[0]
        return [silu(a[1] * m[0] + a[2] * m[1] + a[3] * m[2] + a[4] * m[3])]
    }
    private static let gated = compile(shapeless: true) { (a: [MLXArray]) -> [MLXArray] in
        [(a[0].asType(.float32) * silu(a[1].asType(.float32))).asType(a[0].dtype)]
    }

    init(_ t: Tensors) {
        (qkv, z, a, b, out) = (Dense(t.under("in_proj_qkv")), Dense(t.under("in_proj_z")), Dense(t.under("in_proj_a")),
                               Dense(t.under("in_proj_b")), Dense(t.under("out_proj")))
        (mix, decay, step) = (t["conv1d.weight"].squeezed(axis: 1).T, exp(t["A_log"].asType(.float32)), t["dt_bias"].asType(.float32))
        eval(decay, step)
        norm = Norm(t.under("norm"), fromOne: false)
    }

    func callAsFunction(_ x: MLXArray, _ rotation: Rotation) -> MLXArray {
        let n = x.dim(1)
        // Each value blends with the three before it.
        let padded = concatenated([MLXArray.zeros([1, 3, mix.dim(1)], dtype: x.dtype), qkv(x)], axis: 1)
        let mixed = Self.blend([mix] + (0 ..< 4).map { padded[0..., $0 ..< $0 + n] })[0].split(indices: [2048, 4096], axis: -1)
        let values = mixed[2].reshaped(1, n, -1, 128)
        // Two value heads share each key head.
        func unit(_ y: MLXArray) -> MLXArray { repeated(MLXFast.rmsNorm(y.reshaped(1, n, 16, 128), eps: 1e-6 / 128), count: 2, axis: 2) }
        let memory = MLXFast.gatedDeltaUpdate(
            queries: unit(mixed[0]) * Float(1.0 / 128), keys: unit(mixed[1]) * Float(1 / 128.0.squareRoot()),
            values: values,
            gamma: exp(-decay * softplus(a(x).asType(.float32) + step)), beta: sigmoid(b(x).asType(.float32))).output
        return out(Self.gated([norm(memory), z(x).reshaped(1, n, -1, 128)])[0].reshaped(1, n, -1))
    }
}

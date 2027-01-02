import CoreGraphics
import Foundation

/// Pixels at exactly the size the model reads: BGRA, both sides a multiple of `Model.tile`.
struct Picture {
    let width: Int
    let height: Int
    let bgra: Data

    /// The model's own resize rule: round to whole tiles, then fit between `Model.minPixels` and `maxPixels`.
    static func fit(_ width: Double, _ height: Double, maxPixels: Double) -> (Int, Int) {
        let t = Double(Model.tile)
        func sides(_ scale: Double, _ rule: FloatingPointRoundingRule) -> (Int, Int) {
            func side(_ d: Double) -> Int { Int(max(t, (d * scale / t).rounded(rule) * t)) }
            return (side(width), side(height))
        }
        let (w, h) = sides(1, .toNearestOrEven)
        if Double(w * h) > maxPixels { return sides((maxPixels / (width * height)).squareRoot(), .down) }
        if w * h < Model.minPixels { return sides((Double(Model.minPixels) / (width * height)).squareRoot(), .up) }
        return (w, h)
    }

    init(_ image: CGImage, maxPixels: Double) {
        (width, height) = Self.fit(Double(image.width), Double(image.height), maxPixels: maxPixels)
        let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!,
            bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)!
        let all = CGRect(x: 0, y: 0, width: width, height: height)
        context.interpolationQuality = .high
        context.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        context.fill(all)
        context.draw(image, in: all)
        bgra = Data(bytes: context.data!, count: width * height * 4)
    }

    /// The tiles worth the model's time, as (row, column). A tile that is one flat color says nothing, and most
    /// windows are full of them. The top row always counts, so there is always something to look at.
    var busyTiles: [(row: Int, column: Int)] {
        let columns = width / Model.tile
        return bgra.withUnsafeBytes { raw in
            let pixels = raw.bindMemory(to: UInt32.self)
            func flat(_ row: Int, _ column: Int) -> Bool {
                let start = (row * width + column) * Model.tile
                return (0 ..< Model.tile).allSatisfy { y in
                    (0 ..< Model.tile).allSatisfy { pixels[start + y * width + $0] == pixels[start] }
                }
            }
            return (0 ..< height / Model.tile).flatMap { row in
                (0 ..< columns).filter { row == 0 || !flat(row, $0) }.map { (row, $0) }
            }
        }
    }

    /// One fingerprint per tile. Two pictures differ in exactly the tiles whose fingerprints differ.
    var tiles: [UInt64] {
        let columns = width / Model.tile, words = Model.tile * 4 / 8
        var out = [UInt64](repeating: 0xcbf2_9ce4_8422_2325, count: columns * height / Model.tile)
        bgra.withUnsafeBytes { raw in
            let pixels = raw.bindMemory(to: UInt64.self)
            var i = 0
            for y in 0 ..< height {
                let row = y / Model.tile * columns
                for x in 0 ..< columns {
                    var hash = out[row + x]
                    for _ in 0 ..< words {
                        hash = (hash ^ pixels[i]) &* 0x9e37_79b9_7f4a_7c15
                        hash ^= hash >> 32
                        i += 1
                    }
                    out[row + x] = hash
                }
            }
        }
        return out
    }
}

/// How large a file's subtitles are drawn, and how high they sit.
public struct SubtitleLayout: Codable, Equatable {
    /// Half to double size: this app's decision. mpv itself takes 0 to 100.
    public static let scales = 0.5...2.0
    /// 110 puts DVD and Blu-ray subtitles against the bottom of the screen (measured). Text leaves the screen soon after.
    public static let positions = 0.0...110.0

    /// 1 is the size the file asks for.
    public var scale: Double
    /// In percent of the height. 0 is the top, 100 is where the file puts them, and more moves them into the black bar.
    public var position: Double

    public init(scale: Double = 1, position: Double = 100) { (self.scale, self.position) = (scale, position) }
}

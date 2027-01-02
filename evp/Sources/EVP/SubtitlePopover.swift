import AppKit
import EVPCore

/// The panel with the subtitle sliders. Every move of a slider is sent out at once, so the picture shows it.
final class SubtitlePopover: NSObject {
    /// Offers the keys to the player window, because the panel takes the keyboard while it is open.
    private final class Rows: NSStackView {
        var handleKey: ((NSEvent) -> Bool)?
        override var acceptsFirstResponder: Bool { true }
        override func keyDown(with event: NSEvent) { if handleKey?(event) != true { super.keyDown(with: event) } }
    }

    var onChange: ((SubtitleLayout) -> Void)?
    private let popover = NSPopover()
    private let rows = Rows()
    private let scale = NSSlider(value: 1, minValue: SubtitleLayout.scales.lowerBound, maxValue: SubtitleLayout.scales.upperBound, target: nil, action: nil)
    private let position = NSSlider(value: 100, minValue: SubtitleLayout.positions.lowerBound, maxValue: SubtitleLayout.positions.upperBound, target: nil, action: nil)
    private let scaleLabel = NSTextField(labelWithString: "")
    private let positionLabel = NSTextField(labelWithString: "")

    init(handleKey: @escaping (NSEvent) -> Bool) {
        super.init()
        for (slider, id) in [(scale, "subtitle-scale"), (position, "subtitle-position")] {
            slider.target = self
            slider.action = #selector(sliderMoved)
            slider.widthAnchor.constraint(equalToConstant: 220).isActive = true
            slider.setAccessibilityIdentifier(id)
        }
        let reset = NSButton(title: "Reset to Default", target: self, action: #selector(resetPressed))
        reset.setAccessibilityIdentifier("subtitle-reset")
        rows.handleKey = handleKey
        rows.orientation = .vertical
        rows.alignment = .trailing
        rows.spacing = 10
        rows.setViews([row("Size", scale, scaleLabel), row("Up / down", position, positionLabel), reset], in: .top)
        rows.translatesAutoresizingMaskIntoConstraints = false
        let content = NSView()
        content.addSubview(rows)
        NSLayoutConstraint.activate([
            rows.topAnchor.constraint(equalTo: content.topAnchor, constant: 14),
            rows.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -14),
            rows.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 16),
            rows.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -16),
        ])
        popover.contentViewController = NSViewController()
        popover.contentViewController?.view = content
        popover.behavior = .transient
    }

    /// Opens the panel below `rect`, where it covers no picture. AppKit puts it above when the screen ends there.
    /// `rect` must lie inside `view`: AppKit shows nothing, without an error, when it does not.
    func show(_ layout: SubtitleLayout, at rect: NSRect, of view: NSView) {
        display(layout)
        popover.show(relativeTo: rect, of: view, preferredEdge: view.isFlipped ? .maxY : .minY)
        rows.window?.makeFirstResponder(rows)
    }

    func close() { popover.close() }

    private func row(_ title: String, _ slider: NSSlider, _ value: NSTextField) -> NSView {
        let label = NSTextField(labelWithString: title)
        label.widthAnchor.constraint(equalToConstant: 70).isActive = true
        value.widthAnchor.constraint(equalToConstant: 44).isActive = true
        value.alignment = .right
        value.font = .monospacedDigitSystemFont(ofSize: NSFont.systemFontSize, weight: .regular)
        return NSStackView(views: [label, slider, value])
    }

    private func display(_ layout: SubtitleLayout) {
        scale.doubleValue = layout.scale
        position.doubleValue = layout.position
        scaleLabel.stringValue = String(format: "%.0f%%", layout.scale * 100)
        positionLabel.stringValue = String(format: "%.0f", layout.position)
    }

    private func change(to layout: SubtitleLayout) {
        display(layout)
        onChange?(layout)
    }

    /// Rounded to what the labels show.
    @objc private func sliderMoved() {
        change(to: SubtitleLayout(scale: (scale.doubleValue * 100).rounded() / 100, position: position.doubleValue.rounded()))
    }

    @objc private func resetPressed() { change(to: SubtitleLayout()) }
}

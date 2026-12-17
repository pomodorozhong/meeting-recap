import AppKit
import Observation
import SwiftUI

// MOCKUP ONLY: variants for a design review, switched while the app runs from the Mockup menu: Control-Option-N for
// the Notes row, Control-Option-C for the speaker colors (Look), Control-Option-P for the speaker patterns. The color
// sets and patterns come from the feat/app-calmer-colors trial (97f1ae3). Remove this file and the Mockup menu once
// one of each is chosen.

/// How the Notes row on the timeline draws your notes.
enum NotesStyle: String, CaseIterable {
    /// Solid bars, the same shape as the speaker turns (the app before this mockup).
    case bars
    /// A pin with a pencil at each note's start, standing on a thin line that runs for as long as you typed.
    case pins
    /// Outlined, lightly filled chips with a pencil inside, dashed while a note is still being typed.
    case outline

    var title: String {
        switch self {
        case .bars: "Solid bars (current)"
        case .pins: "Pins on a line"
        case .outline: "Outlined chips"
        }
    }
}

/// The speaker color schemes to compare. Original is the first design, in custom colors; the others use only Apple's
/// system colors, which adapt to light and dark mode and to Increase Contrast. Only the speaker and note colors change,
/// never the app's tint, so buttons keep their colors.
enum Look: String, CaseIterable {
    case original, system, blueOrange, indigoMint, cyanPink

    var title: String {
        switch self {
        case .original: "Original (custom colors)"
        case .system: "System: orange, teal, purple"
        case .blueOrange: "System: blue, orange, mint"
        case .indigoMint: "System: indigo, mint, pink"
        case .cyanPink: "System: cyan, pink, brown"
        }
    }
}

/// How a stretch on the timeline is filled. With fewer colors, a pattern per speaker keeps them apart.
enum FillPattern {
    case solid, dotted, striped, crosshatch, outline, tint
}

/// Which pattern each speaker gets. All solid is the first design. Your notes are not patterned.
enum PatternSet: String, CaseIterable {
    case solid, stripesDots, outlineStripes, dotsOutline, allPatterned, weight

    var title: String {
        switch self {
        case .solid: "All solid"
        case .stripesDots: "Solid, stripes, dots"
        case .outlineStripes: "Solid, outline, stripes"
        case .dotsOutline: "Solid, dots, outline"
        case .allPatterned: "Stripes, dots, crosshatch"
        case .weight: "Solid, light, outline"
        }
    }

    /// Speakers A, B and C, in order; A is you.
    var patterns: [FillPattern] {
        switch self {
        case .solid: [.solid, .solid, .solid]
        case .stripesDots: [.solid, .striped, .dotted]
        case .outlineStripes: [.solid, .outline, .striped]
        case .dotsOutline: [.solid, .dotted, .outline]
        case .allPatterned: [.striped, .dotted, .crosshatch]
        case .weight: [.solid, .tint, .outline]
        }
    }

    static func speaker(_ index: Int) -> FillPattern {
        let patterns = Mockup.shared.patterns.patterns
        return patterns[index % patterns.count]
    }
}

/// The variants on screen. Remembered in the app's defaults (the same `look` and `patterns` keys as the trial branch),
/// which also lets a launch pick them, for example `MeetingRecap -look indigoMint -patterns stripesDots -mockupNotes pins`.
@Observable final class Mockup {
    static let shared = Mockup()

    var notesStyle: NotesStyle {
        didSet { UserDefaults.standard.set(notesStyle.rawValue, forKey: "mockupNotes") }
    }
    var look: Look {
        didSet { UserDefaults.standard.set(look.rawValue, forKey: "look") }
    }
    var patterns: PatternSet {
        didSet { UserDefaults.standard.set(patterns.rawValue, forKey: "patterns") }
    }
    /// The label shown for a moment after a switch, naming what is on screen now.
    private(set) var banner: String?
    @ObservationIgnored private var bannerTask: Task<Void, Never>?

    private init() {
        let defaults = UserDefaults.standard
        notesStyle = defaults.string(forKey: "mockupNotes").flatMap(NotesStyle.init) ?? .bars
        look = defaults.string(forKey: "look").flatMap(Look.init) ?? .original
        patterns = defaults.string(forKey: "patterns").flatMap(PatternSet.init) ?? .solid
    }

    func nextNotesStyle() { setNotesStyle(Self.next(after: notesStyle)) }
    func nextLook() { setLook(Self.next(after: look)) }
    func nextPatterns() { setPatterns(Self.next(after: patterns)) }

    func setNotesStyle(_ style: NotesStyle) {
        notesStyle = style
        announce("Notes row", style.title, style)
    }

    func setLook(_ look: Look) {
        self.look = look
        announce("Look", look.title, look)
    }

    func setPatterns(_ patterns: PatternSet) {
        self.patterns = patterns
        announce("Speaker patterns", patterns.title, patterns)
    }

    private func announce<T: CaseIterable & Equatable>(_ what: String, _ title: String, _ value: T) {
        let all = Array(T.allCases)
        let place = (all.firstIndex(of: value) ?? 0) + 1
        banner = "\(what): \(title)  (\(place) of \(all.count))"
        bannerTask?.cancel()
        bannerTask = Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(2.2))
            guard !Task.isCancelled else { return }
            self?.banner = nil
        }
    }

    private static func next<T: CaseIterable & Equatable>(after value: T) -> T {
        let all = Array(T.allCases)
        let index = all.firstIndex(of: value) ?? 0
        return all[(index + 1) % all.count]
    }
}

/// The Mockup menu: what to switch, its shortcuts, and every option with a check by the one on screen.
struct MockupCommands: Commands {
    var body: some Commands {
        CommandMenu("Mockup") {
            Button("Next Notes Row Style") { Mockup.shared.nextNotesStyle() }
                .keyboardShortcut("n", modifiers: [.control, .option])
            Button("Next Look (Speaker Colors)") { Mockup.shared.nextLook() }
                .keyboardShortcut("c", modifiers: [.control, .option])
            Button("Next Speaker Patterns") { Mockup.shared.nextPatterns() }
                .keyboardShortcut("p", modifiers: [.control, .option])
            Divider()
            Picker("Notes Row", selection: Binding(get: { Mockup.shared.notesStyle }, set: { Mockup.shared.setNotesStyle($0) })) {
                ForEach(NotesStyle.allCases, id: \.self) { Text($0.title).tag($0) }
            }
            Picker("Look", selection: Binding(get: { Mockup.shared.look }, set: { Mockup.shared.setLook($0) })) {
                ForEach(Look.allCases, id: \.self) { Text($0.title).tag($0) }
            }
            Picker("Speaker Patterns", selection: Binding(get: { Mockup.shared.patterns }, set: { Mockup.shared.setPatterns($0) })) {
                ForEach(PatternSet.allCases, id: \.self) { Text($0.title).tag($0) }
            }
        }
    }
}

/// The label at the bottom of the window for a moment after a switch.
struct MockupBanner: View {
    var body: some View {
        if let text = Mockup.shared.banner {
            Label(text, systemImage: "paintpalette")
                .font(.callout.weight(.medium))
                .padding(.horizontal, 14).padding(.vertical, 8)
                .background(.thickMaterial, in: Capsule())
                .overlay(Capsule().strokeBorder(.separator))
                .shadow(color: .black.opacity(0.2), radius: 8, y: 2)
                .padding(.bottom, 18)
                .transition(.opacity.combined(with: .move(edge: .bottom)))
                .allowsHitTesting(false)
        }
    }
}

/// A speaker's turn, legend mark or talk-time bar, in the speaker's color and pattern. Grey and solid for someone on
/// the call whose speaker isn't known yet.
struct SpeakerFill: View {
    let who: Int
    var known = true
    var radius: CGFloat = 2

    var body: some View {
        TimelineBlock(color: known ? Palette.speaker(who) : Palette.unknownSpeaker,
                      pattern: known ? PatternSet.speaker(who) : .solid, radius: radius)
    }
}

/// A speaker's mark beside their name: a dot, or a small swatch showing the pattern when the speakers are patterned.
struct SpeakerMark: View {
    let who: Int

    var body: some View {
        if Mockup.shared.patterns == .solid {
            Circle().fill(Palette.speaker(who)).frame(width: 8, height: 8)
        } else {
            SpeakerFill(who: who, radius: 2.5).frame(width: 16, height: 10)
        }
    }
}

/// One stretch on the timeline, or a legend swatch, filled in its color and pattern (from feat/app-calmer-colors).
struct TimelineBlock: View {
    let color: Color
    var pattern: FillPattern = .solid
    var radius: CGFloat = 2

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: radius)
        switch pattern {
        case .solid:
            shape.fill(color)
        case .dotted:
            shape.fill(color.opacity(0.12))
                .overlay(Canvas { context, size in
                    for y in stride(from: 2.5, to: size.height, by: 4) {
                        for x in stride(from: 2.5, to: size.width, by: 4) {
                            context.fill(Path(ellipseIn: CGRect(x: x - 1.2, y: y - 1.2, width: 2.4, height: 2.4)), with: .color(color))
                        }
                    }
                })
                .clipShape(shape)
        case .striped, .crosshatch:
            shape.fill(color.opacity(0.18))
                .overlay(Canvas { context, size in
                    var lines = Path()
                    for x in stride(from: -size.height, to: size.width, by: 5) {
                        lines.move(to: CGPoint(x: x, y: size.height))
                        lines.addLine(to: CGPoint(x: x + size.height, y: 0))
                        if pattern == .crosshatch {
                            lines.move(to: CGPoint(x: x, y: 0))
                            lines.addLine(to: CGPoint(x: x + size.height, y: size.height))
                        }
                    }
                    context.stroke(lines, with: .color(color), lineWidth: pattern == .crosshatch ? 1.2 : 2)
                })
                .clipShape(shape)
        case .outline:
            shape.fill(color.opacity(0.12)).overlay(shape.strokeBorder(color, lineWidth: 1.5))
        case .tint:
            shape.fill(color.opacity(0.45))
        }
    }
}

extension Color {
    /// A color with one value in light appearance and another in dark, from 0xRRGGBB.
    static func adaptive(light: UInt32, dark: UInt32) -> Color {
        func ns(_ hex: UInt32) -> NSColor {
            NSColor(srgbRed: CGFloat(hex >> 16 & 0xFF) / 255, green: CGFloat(hex >> 8 & 0xFF) / 255,
                    blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
        }
        return Color(nsColor: NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? ns(dark) : ns(light)
        })
    }
}

import AppKit
import Observation
import SwiftUI

// MOCKUP ONLY: variants for a design review, switched while the app runs from the Mockup menu (Control-Option-N for
// the Notes row, Control-Option-C for the speaker colors). Remove this file and the Mockup menu once one is chosen.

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

/// Which colors (and patterns) the speakers get.
enum SpeakerColors: String, CaseIterable {
    /// The app's colors before this mockup: saturated coral, teal and purple, the same in light and dark.
    case original
    /// Lower saturation, picked to stay apart for the common kinds of color blindness, with a light and a dark version.
    case soft
    /// The soft colors, plus a pattern per speaker: solid, stripes, dots.
    case softPatterns
    /// No hue at all: three greys of different lightness, plus the patterns. Only your notes keep a color.
    case greyPatterns

    var title: String {
        switch self {
        case .original: "Original"
        case .soft: "Soft"
        case .softPatterns: "Soft with patterns"
        case .greyPatterns: "Grey with patterns"
        }
    }
}

/// How a speaker's turns are filled, so speakers can be told apart without color.
enum SpeakerPattern {
    case solid, stripes, dots
}

/// The variant on screen. Remembered in the app's defaults, which also lets a launch pick one, for example
/// `MeetingRecap -mockupColors soft -mockupNotes pins`.
@Observable final class Mockup {
    static let shared = Mockup()

    var notesStyle: NotesStyle {
        didSet { UserDefaults.standard.set(notesStyle.rawValue, forKey: "mockupNotes") }
    }
    var colors: SpeakerColors {
        didSet { UserDefaults.standard.set(colors.rawValue, forKey: "mockupColors") }
    }
    /// The label shown for a moment after a switch, naming what is on screen now.
    private(set) var banner: String?
    @ObservationIgnored private var bannerTask: Task<Void, Never>?

    private init() {
        let defaults = UserDefaults.standard
        notesStyle = defaults.string(forKey: "mockupNotes").flatMap(NotesStyle.init) ?? .bars
        colors = defaults.string(forKey: "mockupColors").flatMap(SpeakerColors.init) ?? .original
    }

    func nextNotesStyle() { setNotesStyle(Self.next(after: notesStyle)) }
    func nextColors() { setColors(Self.next(after: colors)) }

    func setNotesStyle(_ style: NotesStyle) {
        notesStyle = style
        announce("Notes row", style.title, style)
    }

    func setColors(_ colors: SpeakerColors) {
        self.colors = colors
        announce("Speaker colors", colors.title, colors)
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
            Button("Next Speaker Colors") { Mockup.shared.nextColors() }
                .keyboardShortcut("c", modifiers: [.control, .option])
            Divider()
            Picker("Notes Row", selection: Binding(get: { Mockup.shared.notesStyle }, set: { Mockup.shared.setNotesStyle($0) })) {
                ForEach(NotesStyle.allCases, id: \.self) { Text($0.title).tag($0) }
            }
            Picker("Speaker Colors", selection: Binding(get: { Mockup.shared.colors }, set: { Mockup.shared.setColors($0) })) {
                ForEach(SpeakerColors.allCases, id: \.self) { Text($0.title).tag($0) }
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

/// A speaker's turn, legend mark or talk-time bar: the speaker's color, with the speaker's pattern on top when the
/// chosen colors use patterns.
struct SpeakerFill: View {
    let who: Int
    var known = true
    var radius: CGFloat = 2

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: radius)
        let pattern = known ? Palette.pattern(who) : .solid
        shape.fill(known ? Palette.speaker(who) : Palette.unknownSpeaker)
            .overlay {
                if pattern != .solid {
                    PatternMarks(pattern: pattern).clipShape(shape)
                }
            }
    }
}

/// A speaker's mark beside their name: a dot, or a small swatch showing the pattern when the colors use patterns.
struct SpeakerMark: View {
    let who: Int

    var body: some View {
        if Palette.pattern(who) == .solid {
            Circle().fill(Palette.speaker(who)).frame(width: 8, height: 8)
        } else {
            SpeakerFill(who: who, radius: 2.5).frame(width: 16, height: 10)
        }
    }
}

/// Stripes or dots cut out of a fill in the window's background color.
struct PatternMarks: View {
    let pattern: SpeakerPattern

    var body: some View {
        Canvas { context, size in
            let ink = GraphicsContext.Shading.color(Color(nsColor: .windowBackgroundColor).opacity(0.75))
            switch pattern {
            case .solid:
                break
            case .stripes:
                var path = Path()
                var x = -size.height
                while x < size.width + size.height {
                    path.move(to: CGPoint(x: x, y: size.height))
                    path.addLine(to: CGPoint(x: x + size.height, y: 0))
                    x += 5
                }
                context.stroke(path, with: ink, lineWidth: 1.6)
            case .dots:
                let step: CGFloat = 4
                var row = 0
                var y = step / 2
                while y < size.height {
                    var x = step / 2 + (row.isMultiple(of: 2) ? 0 : step / 2)
                    while x < size.width {
                        context.fill(Path(ellipseIn: CGRect(x: x - 1.1, y: y - 1.1, width: 2.2, height: 2.2)), with: ink)
                        x += step
                    }
                    y += step
                    row += 1
                }
            }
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

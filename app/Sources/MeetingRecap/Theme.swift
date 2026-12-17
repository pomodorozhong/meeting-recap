import SwiftUI

/// The speaker color schemes to compare, picked from the View menu or with `--look <name>`. Original is the first
/// design, in custom colors; the others use only Apple's system colors, which adapt to light and dark mode and to
/// Increase Contrast. Only the speaker and note colors change.
enum Look: String, CaseIterable, Identifiable {
    case original, system, blueOrange, indigoMint, cyanPink

    var id: String { rawValue }

    var name: String {
        switch self {
        case .original: "Original (custom colors)"
        case .system: "System: orange, teal, purple"
        case .blueOrange: "System: blue, orange, mint"
        case .indigoMint: "System: indigo, mint, pink"
        case .cyanPink: "System: cyan, pink, brown"
        }
    }

    /// Set from the app's stored choice before each redraw; every speaker color reads it.
    static var current: Look = .original
}

/// Colors that carry meaning: one per speaker, grey for a speaker not known yet, and your notes. Speaker A is always
/// you, because the microphone track is yours, so it is the one speaker known while recording.
enum Palette {
    private static func rgb(_ red: Double, _ green: Double, _ blue: Double) -> Color { Color(red: red, green: green, blue: blue) }

    static var speakers: [Color] {
        switch Look.current {
        case .original: [rgb(0.85, 0.35, 0.19), rgb(0.11, 0.62, 0.46), rgb(0.50, 0.47, 0.87)]
        case .system: [.orange, .teal, .purple]
        case .blueOrange: [.blue, .orange, .mint]
        case .indigoMint: [.indigo, .mint, .pink]
        case .cyanPink: [.cyan, .pink, .brown]
        }
    }

    static let speakerNames = ["Speaker A", "Speaker B", "Speaker C"]

    static func speaker(_ index: Int) -> Color { speakers[index % speakers.count] }
    static func speakerName(_ index: Int) -> String { speakerNames[index % speakerNames.count] }

    static var you: Color { speaker(0) }
    /// Your typed notes, kept apart from the speaker colors.
    /// Someone on the call whose speaker isn't known yet.
    static let unknownSpeaker = Color.secondary.opacity(0.45)
    static var note: Color { Look.current == .original ? rgb(0.78, 0.58, 0.08) : .yellow }
}

/// How a stretch on the timeline is filled. With fewer colors, a pattern per speaker keeps them apart.
enum FillPattern {
    case solid, dotted, striped, crosshatch, outline, tint
}

/// Which pattern each speaker gets, picked from the View menu or with `--patterns <name>`. All solid is the first
/// design; the others are for comparing with the designer. Your notes stay solid in every set.
enum PatternSet: String, CaseIterable, Identifiable {
    case solid, stripesDots, outlineStripes, dotsOutline, allPatterned, weight

    var id: String { rawValue }

    var name: String {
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

    /// Set from the app's stored choice before each redraw.
    static var current: PatternSet = .solid

    static func speaker(_ index: Int) -> FillPattern { current.patterns[index % current.patterns.count] }
}

/// One stretch on the timeline, or a legend swatch, filled in its color and pattern.
struct TimelineBlock: View {
    let color: Color
    var pattern: FillPattern = .solid

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 2)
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

func clock(_ seconds: Double) -> String {
    let total = Int(seconds.rounded())
    return total >= 3600
        ? String(format: "%d:%02d:%02d", total / 3600, total % 3600 / 60, total % 60)
        : String(format: "%d:%02d", total / 60, total % 60)
}

/// Soft color behind the detail pane, so the glass has something to refract.
struct Backdrop: View {
    var body: some View {
        ZStack {
            Rectangle().fill(.background)
            Circle().fill(Palette.speaker(0).opacity(0.16)).frame(width: 420).blur(radius: 90).offset(x: -260, y: -190)
            Circle().fill(Palette.speaker(1).opacity(0.14)).frame(width: 460).blur(radius: 100).offset(x: 300, y: 150)
            Circle().fill(Palette.speaker(2).opacity(0.14)).frame(width: 380).blur(radius: 90).offset(x: 80, y: -240)
        }
        .ignoresSafeArea()
    }
}

extension View {
    /// A floating Liquid Glass card.
    func glassCard(radius: CGFloat = 20, padding: CGFloat = 16) -> some View {
        self.padding(padding).glassEffect(.regular, in: .rect(cornerRadius: radius))
    }
}

struct StatusPill: View {
    enum Tone {
        case good, warn, bad, neutral
        var color: Color {
            switch self {
            case .good: .green
            case .warn: .orange
            case .bad: .red
            case .neutral: .secondary
            }
        }
    }

    let text: String
    var tone: Tone = .neutral

    var body: some View {
        Text(text)
            .font(.caption2.weight(.medium))
            .padding(.horizontal, 7).padding(.vertical, 2)
            .background(tone.color.opacity(0.18), in: Capsule())
            .foregroundStyle(tone.color)
    }
}

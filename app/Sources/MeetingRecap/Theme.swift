import SwiftUI

/// Colors that carry meaning: one per speaker, grey for a speaker not known yet, and your notes. Speaker A is always
/// you, because the microphone track is yours, so it is the one speaker known while recording. The speaker and note
/// colors follow the set chosen in the Mockup menu (see Mockup.swift).
enum Palette {
    static let coral = Color(red: 0.85, green: 0.35, blue: 0.19)
    static let teal = Color(red: 0.11, green: 0.62, blue: 0.46)
    static let purple = Color(red: 0.50, green: 0.47, blue: 0.87)

    /// Lower saturation than the original, and chosen so every pair stays apart under protanopia, deuteranopia and
    /// tritanopia (CIEDE2000 of 12 or more, simulated). Each passes 4.5:1 as text on the window in its appearance.
    static let softSpeakers = [
        Color.adaptive(light: 0x9A5E52, dark: 0xF0B4A8), // rose clay
        Color.adaptive(light: 0x2F6584, dark: 0x6FAED3), // steel blue
        Color.adaptive(light: 0x59561A, dark: 0x9C9C5C), // moss
    ]
    /// Three greys far apart in lightness; the patterns tell them apart too. Each passes 4.5:1 as text.
    static let greySpeakers = [
        Color.adaptive(light: 0x2B2B2E, dark: 0xE6E6EA),
        Color.adaptive(light: 0x4F4F55, dark: 0xB4B4BA),
        Color.adaptive(light: 0x6B6B72, dark: 0x8C8C94),
    ]

    static var speakers: [Color] {
        switch Mockup.shared.colors {
        case .original: [coral, teal, purple]
        case .soft, .softPatterns: softSpeakers
        case .greyPatterns: greySpeakers
        }
    }
    static let speakerNames = ["Speaker A", "Speaker B", "Speaker C"]

    static func speaker(_ index: Int) -> Color { speakers[index % speakers.count] }
    static func speakerName(_ index: Int) -> String { speakerNames[index % speakerNames.count] }

    /// Solid for everyone unless the chosen colors use patterns: then A solid, B stripes, C dots.
    static func pattern(_ index: Int) -> SpeakerPattern {
        switch Mockup.shared.colors {
        case .original, .soft: .solid
        case .softPatterns, .greyPatterns: [SpeakerPattern.solid, .stripes, .dots][index % 3]
        }
    }

    static var you: Color { speaker(0) }
    /// Someone on the call whose speaker isn't known yet.
    static let unknownSpeaker = Color.secondary.opacity(0.45)
    /// Your typed notes, kept apart from the speaker colors: gold originally, a neutral slate with the soft colors (so
    /// notes don't compete with speakers), and the one muted gold among the greys.
    static var note: Color {
        switch Mockup.shared.colors {
        case .original: Color(red: 0.78, green: 0.58, blue: 0.08)
        case .soft, .softPatterns: Color.adaptive(light: 0x5E5A66, dark: 0xB9B4C2)
        case .greyPatterns: Color.adaptive(light: 0x8A6A1E, dark: 0xD4B46A)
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

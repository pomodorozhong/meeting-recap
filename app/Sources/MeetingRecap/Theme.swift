import SwiftUI

/// Colors that carry meaning: one per speaker, grey for a speaker not known yet, and your notes. Speaker A is always
/// you, because the microphone track is yours, so it is the one speaker known while recording. The speaker and note
/// colors follow the Look chosen in the Mockup menu (see Mockup.swift); nothing else in the app changes color.
enum Palette {
    private static func rgb(_ red: Double, _ green: Double, _ blue: Double) -> Color { Color(red: red, green: green, blue: blue) }

    static var speakers: [Color] {
        switch Mockup.shared.look {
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
    /// Someone on the call whose speaker isn't known yet.
    static let unknownSpeaker = Color.secondary.opacity(0.45)
    /// Your typed notes, kept apart from the speaker colors: the original gold, or system yellow with the system looks.
    static var note: Color { Mockup.shared.look == .original ? rgb(0.78, 0.58, 0.08) : .yellow }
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

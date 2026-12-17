import AppKit
import SwiftUI

@main
struct MeetingRecapApp: App {
    @State private var model = AppModel()
    /// The color scheme being compared; see `Look`.
    @AppStorage("look") private var look: Look = .original
    /// The speakers' timeline patterns being compared; see `PatternSet`.
    @AppStorage("patterns") private var patterns: PatternSet = .solid

    var body: some Scene {
        let _ = Look.current = look
        let _ = PatternSet.current = patterns
        WindowGroup("Meeting Recap") {
            ContentView()
                .environment(model)
                // Palette's colors are static, so rebuild the views when the look changes.
                .id("\(look.rawValue)-\(patterns.rawValue)")
                .frame(minWidth: 980, minHeight: 640)
                .onAppear {
                    // A bare executable starts behind the terminal; the bundled app does not need this.
                    NSApp.setActivationPolicy(.regular)
                    NSApp.activate(ignoringOtherApps: true)
                }
        }
        .commands {
            CommandGroup(after: .sidebar) {
                Picker("Look", selection: $look) {
                    ForEach(Array(Look.allCases.enumerated()), id: \.element) { index, look in
                        Text(look.name).tag(look)
                            .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: .command)
                    }
                }
                Picker("Speaker patterns", selection: $patterns) {
                    ForEach(Array(PatternSet.allCases.enumerated()), id: \.element) { index, set in
                        Text(set.name).tag(set)
                            .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: [.command, .option])
                    }
                }
            }
        }
    }
}

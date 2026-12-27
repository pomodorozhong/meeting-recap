// swift-tools-version: 6.0
// Apple's on-device language model (FoundationModels' SystemLanguageModel, macOS 26) as a recap model for #70.
// apple.py drives it; plan and results: docs/experiments/2026-12-18-apple-foundation-model-recap.md.
import PackageDescription

let package = Package(
    name: "AppleRecap",
    platforms: [.macOS("26.4")],
    targets: [.executableTarget(name: "AppleRecap", path: "Sources/AppleRecap")]
)

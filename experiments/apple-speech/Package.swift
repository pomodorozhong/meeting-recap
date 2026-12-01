// swift-tools-version: 6.0
// Apple's on-device recognizer (SpeechAnalyzer with SpeechTranscriber, macOS 26) for #112.
// Plan and results: docs/experiments/2026-12-01-apple-speech-synthetic.md.
import PackageDescription

let package = Package(
    name: "AppleSpeech",
    platforms: [.macOS("26.0")],
    targets: [.executableTarget(name: "AppleSpeech", path: "Sources/AppleSpeech")]
)

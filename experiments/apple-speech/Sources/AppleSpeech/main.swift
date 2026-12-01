// Transcribe one 16 kHz mono WAV with SpeechAnalyzer and SpeechTranscriber in one fixed locale, and print one JSON
// object: the text, one segment per final result with its timed words, and the decode time.
//
//   AppleSpeech CALL.wav LOCALE        transcribe (refuses if the locale's model isn't installed)
//   AppleSpeech --locales               list supported and installed locales
//   AppleSpeech --install LOCALE        install the locale's model (needs the network once)
//
// Called by run.py, which adds the hashes, the memory figures and the settings. No partial results are requested:
// only finished ones, each with the audio time range of every run of text.
import AVFoundation
import Foundation
import Speech

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(2)
}

func seconds(_ time: CMTime) -> Double { (time.seconds * 1000).rounded() / 1000 }

struct Word: Codable, Sendable { let word: String; let start: Double; let end: Double }
struct Segment: Codable, Sendable { let start: Double; let end: Double; let text: String; let words: [Word] }
struct Report: Codable, Sendable { let segments: [Segment]; let elapsed_seconds: Double; let locale: String }
struct Locales: Codable { let supported: [String]; let installed: [String] }

func json(_ value: some Encodable) throws -> String {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    return String(decoding: try encoder.encode(value), as: UTF8.self)
}

func transcriber(_ identifier: String) async -> SpeechTranscriber {
    guard let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Locale(identifier: identifier)),
          locale.identifier(.bcp47) == identifier else { fail("\(identifier) is not a supported locale") }
    return SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [],
                             attributeOptions: [.audioTimeRange])
}

func words(_ text: AttributedString) -> [Word] {
    var out: [Word] = []
    for run in text.runs {
        guard let range = run.audioTimeRange else { continue }
        let word = String(text[run.range].characters)
        if word.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { continue }
        out.append(Word(word: word, start: seconds(range.start), end: seconds(range.end)))
    }
    return out
}

func transcribe(_ path: String, _ identifier: String) async throws -> Report {
    let module = await transcriber(identifier)
    guard await SpeechTranscriber.installedLocales.contains(where: { $0.identifier(.bcp47) == identifier }) else {
        fail("\(identifier)'s model is not installed: run setup.sh")
    }
    let file = try AVAudioFile(forReading: URL(fileURLWithPath: path))
    let analyzer = SpeechAnalyzer(modules: [module])
    let started = ContinuousClock.now
    let collect = Task {
        var segments: [Segment] = []
        for try await result in module.results where result.isFinal {
            segments.append(Segment(start: seconds(result.range.start), end: seconds(result.range.end),
                                    text: String(result.text.characters), words: words(result.text)))
        }
        return segments
    }
    if let last = try await analyzer.analyzeSequence(from: file) {
        try await analyzer.finalizeAndFinish(through: last)
    } else {
        await analyzer.cancelAndFinishNow()
    }
    let segments = try await collect.value
    let elapsed = started.duration(to: .now)
    let total = Double(elapsed.components.seconds) + Double(elapsed.components.attoseconds) / 1e18
    return Report(segments: segments, elapsed_seconds: (total * 100).rounded() / 100, locale: identifier)
}

let arguments = CommandLine.arguments.dropFirst()
do {
    switch Array(arguments) {
    case ["--locales"]:
        let supported = await SpeechTranscriber.supportedLocales.map { $0.identifier(.bcp47) }.sorted()
        let installed = await SpeechTranscriber.installedLocales.map { $0.identifier(.bcp47) }.sorted()
        print(try json(Locales(supported: supported, installed: installed)))
    case let list where list.count == 2 && list[0] == "--install":
        let module = await transcriber(list[1])
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [module]) {
            try await request.downloadAndInstall()
        }
        print("\(list[1]) installed")
    case let list where list.count == 2 && !list[0].hasPrefix("--"):
        print(try json(try await transcribe(list[0], list[1])))
    default:
        fail("usage: AppleSpeech CALL.wav LOCALE | --locales | --install LOCALE")
    }
} catch {
    fail("\(error)")
}

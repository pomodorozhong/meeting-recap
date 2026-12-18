// One JSON request per line on stdin, one JSON reply per line on stdout, so apple.py can keep one process for a
// whole recap. Requests:
//   {"op": "info"}                                       the model's availability, context size and languages
//   {"op": "count", "text": "..."}                       tokens the model counts in a prompt
//   {"op": "generate", "prompt": "...", "max_tokens": N, "guided": false, "guardrails": "permissive"}
// generate starts a new session for each prompt (no history), with greedy sampling. guided asks for the recap's
// JSON shape through guided generation (a dynamic schema of the notes) instead of free text, and returns that JSON as the reply.
// guardrails is "permissive" (permissiveContentTransformations, the default here) or "default".
// A generation error comes back as {"error": "...", "kind": "..."} instead of a reply.
import Foundation
import FoundationModels

// The recap's JSON shape (pipeline.SCHEMA with line-ids) as a dynamic schema: the Generable macros need Xcode's
// macro plugin, which the Command Line Tools lack.
func notesSchema() throws -> GenerationSchema {
    let text = DynamicGenerationSchema(type: String.self)
    let evidence = DynamicGenerationSchema.Property(
        name: "evidence", description: "支持它的逐字稿行號，如 L12", schema: DynamicGenerationSchema(arrayOf: text))
    func object(_ name: String, _ fields: [DynamicGenerationSchema.Property]) -> DynamicGenerationSchema {
        DynamicGenerationSchema(name: name, properties: fields + [evidence])
    }
    let statement = object("Statement", [.init(name: "text", schema: text)])
    let topic = object("Topic", [.init(name: "title", schema: text), .init(name: "summary", schema: text)])
    let action = object("ActionItem", [
        .init(name: "task", schema: text),
        .init(name: "owner", description: "負責人的說話者標籤；逐字稿沒有明確指出時省略", schema: text, isOptional: true),
        .init(name: "due", description: "期限的原文；沒有明確提到時省略", schema: text, isOptional: true),
    ])
    func list(_ name: String, _ item: String, max: Int? = nil) -> DynamicGenerationSchema.Property {
        .init(name: name, schema: DynamicGenerationSchema(arrayOf: DynamicGenerationSchema(referenceTo: item),
                                                            maximumElements: max))
    }
    let root = DynamicGenerationSchema(name: "Notes", properties: [
        list("topics", "Topic", max: 8), list("decisions", "Statement"), list("action_items", "ActionItem"),
        list("proposals", "Statement"), list("open_questions", "Statement"),
    ])
    return try GenerationSchema(root: root, dependencies: [topic, statement, action])
}

func json(_ object: [String: Any]) -> String {
    let data = try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    return String(decoding: data, as: UTF8.self)
}

func kind(_ error: Error) -> String {
    guard let error = error as? LanguageModelSession.GenerationError else { return "other" }
    switch error {
    case .exceededContextWindowSize: return "exceededContextWindowSize"
    case .assetsUnavailable: return "assetsUnavailable"
    case .guardrailViolation: return "guardrailViolation"
    case .unsupportedGuide: return "unsupportedGuide"
    case .unsupportedLanguageOrLocale: return "unsupportedLanguageOrLocale"
    case .decodingFailure: return "decodingFailure"
    case .rateLimited: return "rateLimited"
    case .concurrentRequests: return "concurrentRequests"
    case .refusal: return "refusal"
    @unknown default: return "unknown"
    }
}

let model = SystemLanguageModel.default
// Apple's guardrails for transforming the user's own text (such as summarizing it): the default ones refused even a
// one-line Mandarin prompt about a checklist as "sensitive or unsafe" on 2026-12-18.
let permissive = SystemLanguageModel(guardrails: .permissiveContentTransformations)

func handle(_ request: [String: Any]) async -> [String: Any] {
    switch request["op"] as? String {
    case "info":
        let info = ProcessInfo.processInfo
        return ["availability": "\(model.availability)", "available": model.isAvailable,
                "context_size": model.contextSize, "os": info.operatingSystemVersionString,
                "languages": model.supportedLanguages.map { $0.maximalIdentifier }.sorted()]
    case "count":
        do {
            return ["tokens": try await model.tokenCount(for: request["text"] as? String ?? "")]
        } catch {
            return ["error": "\(error)", "kind": kind(error)]
        }
    case "generate":
        let prompt = request["prompt"] as? String ?? ""
        let options = GenerationOptions(sampling: .greedy, maximumResponseTokens: request["max_tokens"] as? Int)
        let guarded = request["guardrails"] as? String == "default"
        let session = LanguageModelSession(model: guarded ? model : permissive)
        let start = Date()
        do {
            var reply: String
            if request["guided"] as? Bool ?? false {
                let response = try await session.respond(to: prompt, schema: try notesSchema(), options: options)
                reply = response.content.jsonString
            } else {
                reply = try await session.respond(to: prompt, options: options).content
            }
            let seconds = Date().timeIntervalSince(start)
            let used = try await model.tokenCount(for: session.transcript)
            return ["reply": reply, "seconds": seconds, "transcript_tokens": used,
                    "reply_tokens": try await model.tokenCount(for: reply)]
        } catch {
            return ["error": "\(error)", "kind": kind(error), "seconds": Date().timeIntervalSince(start)]
        }
    default:
        return ["error": "unknown op", "kind": "request"]
    }
}

setvbuf(stdout, nil, _IOLBF, 0)
while let line = readLine() {
    guard let data = line.data(using: .utf8),
          let request = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
        print(json(["error": "unreadable request", "kind": "request"]))
        continue
    }
    print(json(await handle(request)))
}

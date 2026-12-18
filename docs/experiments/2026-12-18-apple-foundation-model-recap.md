# 2026-12-18: Apple's on-device Foundation Model as a recap model

**Status:** complete

**Outcome:** Apple's on-device model (`SystemLanguageModel`, macOS 26.6.2) is available on the M2 Pro and is by far the fastest and lightest recap model tried: 4 to 32 seconds per synthetic call, about 2 minutes per hour of a real call, with no model in the project's own process. But it scored 6 of 9 safe facts on the two graded synthetic calls (MiniCPM5 2B sampled 8, Qwen3.5 9B budget 9), its context window is 4,096 tokens for prompt and reply together, and it refuses the project's Mandarin prompt as an "unsupported language" whenever the transcript is in English or mixes much English, so it only works with an English prompt as a fallback. On a 50-minute real call it finished but kept only 4 action items and 4 decisions. It is not a candidate for the 5 GB recap pick; it may suit a quick live summary later.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once | `experiments/recap-setups/setup.sh` (the Python environment; the Apple model needs no download) |
| Check the model | `experiments/recap-setups/.venv/bin/python experiments/recap-setups/apple.py --info` after `swift build -c release --package-path experiments/recap-setups/apple` |
| Run one setting | `experiments/recap-setups/run.sh apple "$STEP3" "$OUT" --setting plain\|guided --prompt zh\|en\|fallback [--guardrails default]` |
| Check saved results without the model | not possible as a script: the grades below were written by hand from each run's `summary.md` |

- **It needs:** macOS 26.4 or later with Apple Intelligence turned on and the Swift 6 toolchain (the Command Line Tools are enough); `STEP3`, the step 3 output folder of [the recap setup search](2026-12-01-recap-setups-by-budget.md) (one folder per synthetic call, holding `recaps/<setup>/lines.json`, outside the repository). The runner reads the lines every step 3 recap of a call read, and refuses a call whose recaps read different lines.
- **It writes:** `OUT/<call>/apple-<setting>[-<prompt>][-guarded]/` with `lines.json`, `notes.json`, `summary.md` and `run.json` (status, items, citations, each request's prompt language, reply cap, time and error, the service's peak resident memory, the macOS build), and `OUT/apple.time` from `/usr/bin/time -l`. Calls with a `run.json` are skipped.
- **Takes about:** 1 to 4 minutes per setting for the 16 synthetic calls; 102 seconds for the 50-minute real call.
- **By hand:** grading, as below.
- **Expect to differ:** timings. The text should repeat: decoding is greedy, and two runs gave identical notes. Apple updates the model with macOS and it can't be pinned, so every `run.json` records the build.

## Question

Is Apple's on-device model a useful recap candidate on the project's M2 Pro with 16 GB: is it available, how big is its context, and do its recaps of a synthetic Mandarin or mixed call compare with the current Qwen and MiniCPM5 recaps? This is [#70](https://github.com/pomodorozhong/meeting-recap/issues/70).

- **Decision it informs:** whether it joins the 5 GB recap pick ("First" in the project's notes; item 1 of the pick table in [the recap setup plan](2026-12-01-recap-setups-by-budget.md)) as one more setup.
- **Expected result:** a small window (about 4,096 tokens), so short calls only unless the recap is chunked finely; quality below Qwen3.5 9B.
- **Builds on:** step 3 of [the recap setup search](2026-12-01-recap-setups-by-budget.md): its Turbo + Who transcripts of the 16 synthetic Audio8 calls, its recaps, and its blind grades on `onboarding` and `english-audit` (4 and 5 checks).

## Plan

- **Input:** the 16 synthetic calls of the Audio8 collection, as step 3's Turbo Q4 + Who transcripts (the same lines every step 3 recap read): ten Mandarin calls with English terms, six English calls, 0.8 to 6 minutes each. One real call, real-07 (50 minutes, Mandarin with English terms), only for completion and time; nothing from it is quoted.
- **Assumptions:** models served by macOS, so other software using Apple Intelligence at the same time could slow or refuse requests; other agents were working on the Mac during the runs, so times are rough.

| Run ID | Model | Settings |
| --- | --- | --- |
| `apple-plain` | `SystemLanguageModel.default`, macOS 26.6.2 (25G83) | the pipeline's Mandarin prompt; the reply read as text, as every other model's |
| `apple-plain-fallback` | same | as `apple-plain`, but a prompt refused as an unsupported language is sent again translated into English |
| `apple-guided-fallback` | same | as `apple-plain-fallback`, with guided generation to a schema of the notes instead of free text |
| `apple-plain-fallback-guarded` | same | as `apple-plain-fallback`, with Apple's default guardrails |

Every run uses the pipeline's recap ([`recap_model.py`](../../experiments/pipelines/whisper-sortformer/recap_model.py), decision 28) with step 1's fixes `code-merge+loop-stop+split-retry+line-ids+salvage`, thinking off, greedy decoding. Three things differ from the other models, all forced by the model:

- **Chunks of 1,500 characters**, not 6,000: a Mandarin transcript is about one token per character, and a 6,000-character chunk would not fit the 4,096-token window. Each reply's cap is what the window has left after the prompt (about 2,600 to 3,500 tokens).
- **Guardrails:** `permissiveContentTransformations`, Apple's setting for transforming the user's own text, unless `--guardrails default`. In a first test, the default guardrails refused even a one-line Mandarin prompt about a checklist as "sensitive or unsafe".
- **The English fallback:** the translation keeps the rules, the schema and the transcript, and asks for notes in the transcript's language instead of always in Traditional Chinese.

The runner is `experiments/recap-setups/apple.py` with a Swift helper in `experiments/recap-setups/apple/`, which takes one JSON request per line (availability, token count, generate). The model runs in a macOS service (`TGOnDeviceInferenceProviderService`, owned by the system user `_modelmanagerd`), not in the project's process.

### Changes to the plan

This summary was written after the runs, not before them as the template asks: the first runs were availability and smoke tests that became the experiment. The English fallback was added after the Mandarin prompt was refused on every English call.

## Results

**Availability.** Available: `SystemLanguageModel.default.availability` is `available` on the M2 Pro, macOS 26.6.2 (build 25G83), Swift 6.3.3 (Command Line Tools). Its context size is 4,096 tokens, prompt and reply together. It lists 23 languages, among them `zh-Hant-TW`, `zh-Hant-HK`, `zh-Hans-CN` and English. Apple describes the on-device model as about 3 billion parameters, compressed to 2 bits per weight ([Apple's 2025 report](https://machinelearning.apple.com/research/apple-foundation-models-tech-report-2025)); the version in this macOS may be newer.

**Language refusals.** With the pipeline's Mandarin prompt, the model refused all 6 English calls and the long mixed call `script` (`unsupportedLanguageOrLocale`, in a few milliseconds, before generating): 7 of 16 calls failed. Translated into English, every refused prompt was accepted, for English and mixed chunks alike, and all 16 calls finished. In all, 18 of 47 chunks needed the English prompt. On the real call, 1 of 16 chunks did.

**Grades.** The two graded calls of step 3, under decision 23 and the owner's grading rules of 2026-12-09; correct is full or harmless. These were graded by the agent that ran them, knowing which model wrote them, so not blind, unlike step 3's grades.

| Setup | onboarding (4) | english-audit (5) | Correct of 9 | Wrong or absent | Partial |
| --- | --- | --- | --- | --- | --- |
| Apple plain, Mandarin prompt only | 3 | failed (refused) | 3 | 6 | 0 |
| Apple plain, English fallback | 3 | 3 | 6 | 1 | 2 |
| Apple guided, English fallback | 1 | 4 | 5 | 4 | 0 |
| MiniCPM5 2B sampled (step 3, blind) | 4 | 4 | 8 | 0 | 1 |
| Gemma4 E2B thinking (step 3, blind) | 3 | 3 | 6 | 1 | 2 |
| Qwen3.5 9B budget (step 3, blind) | 4 | 5 | 9 | 0 | 0 |

- `onboarding`, plain: the test-account owner and deadline and the missing login steps are right; production access needing its own application is right but doesn't say it isn't approved yet (harmless); the test environment access now working is missing. Guided gave one action item that mixes two lines into a garbled task, and missed both owners' tasks.
- `english-audit`, plain: 15 adapters and the second scale's unresolved fault are right; 6 usable cables is right but says they are usable "despite having split outer covers" (harmless, the wrong detail is about the damaged pair); the booking moved to Thursday without the time, and the Friday delivery estimate is missing (both partial). It also lists "will finish updating the inventory by 5" as an open question. Guided got adapters, cables and the Friday delivery right and the scale harmless, but the booking only as "corrected the reservation date", with no date.
- Citations: in both settings, most items from the first chunk of `english-audit` (one 1,400-character line) have no citation; across the 16 calls, plain left 30 of 233 items uncited and guided 8 of 237.

**Default guardrails.** With Apple's default guardrails, the plain fallback run gave the same notes, byte for byte, on all 16 calls as with the permissive ones: no recap prompt was refused. Only the one-line test prompt was.

**A 50-minute real call (real-07).** Plain with the English fallback finished in 102 seconds (2.0 minutes per hour of call; on the same call in step 2, Gemma4 E2B off took 5.4) in 15 chunks, but kept 30 topics, 4 decisions, 4 action items and 12 open questions, and 26 of the 50 items have no citation; Gemma4 E2B off kept 47 items on the same call. The guided run couldn't run: the service error below.

**Service errors.** Twice, after a few hundred requests in a row, every request (even a token count of "hello") started failing with `ModelManagerError 1013`, in new processes too, while `availability` still said `available`. The first time it cleared within minutes. The second time, after about 500 requests in under 30 minutes, it had not cleared more than four hours later, so the guided run of the real call never ran. The runner retries for about a minute and then stops. Apple doesn't document the code; it looks like a usage limit for a process that isn't an app, and it makes the model unreliable for a batch tool.

**Limits.** Two short synthetic calls with one transcript each, graded by one agent who knew the model. The English fallback means the notes for English chunks follow English rules; for a mixed call, notes can come out in English.

## Runtime and memory

| Run | Synthetic calls (sum of recap times) | Longest call | Service resident peak | Project process peak |
| --- | --- | --- | --- | --- |
| plain, Mandarin only | 107 s (7 calls refused in under 1 s) | 15 s | 0.27 GB | 13 MB helper, 24 MB Python |
| plain, English fallback | 237 s | 32 s | 0.25 GB | same |
| guided, English fallback | 180 s | 27 s | 0.52 GB | same |
| real-07, plain fallback | 102 s | | 0.34 GB | same |

For comparison, step 3's recaps of `onboarding`: MiniCPM5 2B sampled 73 s at a 2.5 GB peak footprint, Qwen3.5 9B budget 97 s at 6.8 GB; Apple took 7 s. Peak memory is a lower bound: the service belongs to another user, so neither `footprint` nor `proc_pid_rusage` can read it without root, and `ps` sees only its resident set (sampled every 0.25 s). The weights are probably held outside that set; at 2 bits per weight, 3 billion parameters are about 0.75 GB. Prompt and reply together used at most 2,358 tokens of the window per chunk.

## Decision

Not a candidate for the 5 GB recap: it finished every call only with an English prompt the other models don't need, and scored 6 of 9 against MiniCPM5 2B sampled's 8 (decision 28's pick) at a fraction of the time and memory. On the long real call it dropped most tasks. Kept in `experiments/recap-setups` for a later look at live or quick summaries, where speed and near-zero memory matter more.

## Open questions

- What `ModelManagerError 1013` is, and whether an app (rather than a command-line tool) avoids it.
- Whether a token-aware chunk size, the English prompt for every chunk, or Mandarin instructions in the session's `instructions` instead of the prompt avoids the language refusals more cleanly.
- Whether a summary-of-summaries pass would recover the tasks the 15-chunk real recap dropped.

## Where this ran

- **Code:** branch `exp/apple-foundation-model` (this PR), not yet on `main`.
- **Models and weights:** `SystemLanguageModel.default` of macOS 26.6.2 (25G83); it can't be pinned.
- **Machine:** M2 Pro, 16 GB, macOS 26.6.2 (25G83), Apple Intelligence on, Swift 6.3.3 (Command Line Tools), other agents working at the same time.
- **Kept outside the repository:** the recaps and run records, and the real call's transcript and recap.

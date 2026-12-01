# 2026-12-01: Apple SpeechTranscriber on the Audio8 synthetic collection

**Status:** planned

**Outcome:** not run yet.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network for the locale models) | `experiments/apple-speech/setup.sh`, `uv sync --locked --project experiments/synthetic-call` and `uv sync --locked --project experiments/pipelines/whisper-sortformer` |
| Run everything | `experiments/apple-speech/run.sh "$FIXTURES" "$COLLECTION" "$RUNS"`, which transcribes with `--locale declared` and `--locale zh-TW` and scores both runs |
| Check saved results without the recognizer | `uv run --locked --project experiments/synthetic-call python experiments/synthetic-call/score_transcripts.py "$FIXTURES" "$RUNS/apple-declared" --output apple-declared-scores.json`, then `score_recognizer.py "$FIXTURES" "$COLLECTION" "$RUNS/apple-declared" apple-declared-scores.json --output apple-declared-rule.json` from the same folder (and the same for `apple-zh-tw`) |

- **It needs:** macOS 26 with the Swift 6 toolchain; `FIXTURES`, the verified Audio8 collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection) (the runner refuses audio or scripts that differ from `reference/collection-sha256.json`); and `COLLECTION`, the `collection` folder that [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md) wrote, for each call's saved Who segments (`who.json`) and Turbo transcript (`turbo.json`). Both stay outside the repository.
- **It writes:** `RUNS/apple-declared/<call>/asr.json` and `RUNS/apple-zh-tw/<call>/asr.json` for the fourteen scripted calls, each with its text, one segment per final result with its timed words, the audio and script hashes, the locale, the installed model version and the macOS build, the settings, its decode time, and its peak memory; the transcript scores in `RUNS/apple-<run>-scores.json`; and the rule's verdict in `RUNS/apple-<run>-rule.json`. Calls with a report are skipped.
- **Takes about:** a few minutes (to be measured).
- **By hand:** nothing.
- **Expect to differ:** timings, and the text if Apple updates the locale models: they can't be pinned to a revision, so every report records the installed version.

## Question

Is Apple's on-device recognizer (SpeechAnalyzer with SpeechTranscriber, macOS 26) a better recognizer than Turbo for this project's Mandarin calls with English terms, or for English calls, on the Audio8 synthetic collection, with word times the pipeline can attach Who's speaker labels to? This is [#112](https://github.com/pomodorozhong/meeting-recap/issues/112).

- **Decision it informs:** whether Apple SpeechTranscriber becomes a recognizer option in #28's Stage A grading, next to Qwen3-ASR, or #112 closes with the current recognizers kept.
- **Expected result:** worse than Turbo in Mandarin. SpeechTranscriber takes one locale chosen up front and has no language detection, so English terms in a zh-TW call depend on how well the Mandarin model handles code-switching. It may be close to Turbo in English. It should be much faster and lighter than any recognizer tested so far, since it runs on Apple's own engine and needs no model in the project's own process.
- **Builds on:** [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md) (whole-call full Whisper 2.49% Mandarin CER and 0.92% English WER; Turbo 3.17% and 0.66%) and [Qwen3-ASR's test](2026-12-01-qwen3-asr-synthetic.md), which this follows and whose scorer it reuses.

## Plan

- **Input:** the fourteen scripted calls of the hash-verified Audio8 collection (decision 26): eight in Mandarin with English terms and six in English, one to four speakers, 0.8 to 5.9 minutes each, 35.2 minutes in all. The two remixes and the silence control are left out, as in the recognizer comparisons.
- **Assumptions:** one M2 Pro with 16 GB, macOS 26.6.2 (build 25G83), serial local inference, nothing else using the GPU or Neural Engine during the runs, locale models installed by `setup.sh`. The reference is the intended script, not a listening judgment.

| Run ID | Recognizer | Locale |
| --- | --- | --- |
| `apple-declared` | Apple `SpeechTranscriber` through `SpeechAnalyzer`, macOS 26; transcription models `com.apple.speech.asr.transcription.cmn` and `.en`, version `3100.44005.81419` | `zh-TW` for the Mandarin calls and `en-US` for the English ones, from the script's declared language |
| `apple-zh-tw` | Same | `zh-TW` for every call, as an app set once to Taiwanese Mandarin would be |

Both runs use the module's defaults (no transcription options, no partial results) and ask for each text run's audio time range, which gives word times. A small Swift program in `experiments/apple-speech/` analyzes each call's file in one pass and prints the final results; `run.py` turns them into the `asr.json` shape the scorers and the pipeline read. Apple returns punctuation as its own timed runs and leaves spaces on runs, so `run.py` joins each punctuation mark to the word before it, trims spaces, and gives Latin words a leading space, as Whisper writes them. SpeechTranscriber can't detect the language, so there is no "auto" run; `apple-zh-tw` is the closest to it for these Mandarin-first meetings, and it only differs from `apple-declared` on the six English calls.

The model runs in a macOS speech service (`localspeechrecognition`), which starts a new copy for each call, not in the program's own process. So `run.py` samples the lifetime peak physical footprint (`proc_pid_rusage`) of the program and of every copy of that service that appears while it runs, and records their sum as the call's peak memory. In a trial on two calls before this plan, the service peaked under 0.1 GB, because the models (364 MB and 380 MB on disk) are mapped from their files rather than loaded into the footprint; system-wide memory in use rose by about 0.2 GB.

Scoring is the same as for Qwen3-ASR, both run by `run.sh`:

- [`score_transcripts.py`](../../experiments/synthetic-call/score_transcripts.py): English WER after the Whisper English normalizer, Mandarin CER after OpenCC conversion to Simplified and removal of punctuation and spaces.
- [`score_recognizer.py`](../../experiments/synthetic-call/score_recognizer.py): it checks the word times, attaches each call's words to the Audio8 reruns' saved Who segments with the pipeline's own attach step, scores the delivered speaker agreement against Turbo's on the same segments, and counts Simplified-only and Traditional-only characters.

**Decision rule**, the same as Qwen3-ASR's, agreed with the project owner in #112 and #113 (the thresholds are fixed here):

- **Error:** the better configuration's pooled Mandarin CER is at most 2.85%, or its pooled English WER at most 0.59%: 10% below Turbo's 3.17% and 0.66%.
- **Word times:** every word has a start and an end, no word ends before it starts, and no word starts before the word before it.
- **Speakers:** attached to Who's segments, its delivered speaker agreement on the fourteen calls is no more than 1 point below Turbo's (so at least 98.50%).
- **Memory:** peak memory, measured as above, under 9 GB on every call.

A configuration that meets all four becomes a recognizer option in #28's Stage A. Otherwise #112 closes with these results and the current recognizers stay. Both configurations are reported either way; if both pass, `apple-declared` is the option, since it is the one a user picks per meeting.

Also recorded: decode time and real-time factor per run, peak memory per call (program and service), and whether the Mandarin text is Traditional or Simplified.

### Changes to the plan

None yet.

## Results

Not run yet.

## Decision

Not decided yet.

## Where this ran

- **Code:** the commit that adds this plan, on `feat/apple-speech-test`.
- **Recognizer:** Apple's Speech framework on macOS 26.6.2 (25G83), transcription models version `3100.44005.81419`, built with Apple Swift 6.3.3.

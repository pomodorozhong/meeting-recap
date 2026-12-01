# 2026-12-01: Apple SpeechTranscriber on the Audio8 synthetic collection

**Status:** complete

**Outcome:** Apple SpeechTranscriber failed the rule. With each call's declared locale it scored 5.14% pooled Mandarin CER and 1.22% English WER, against Turbo's 3.17% and 0.66%, and its words gave 98.27% speaker agreement on Who's segments, under the 98.50% floor. It is by far the fastest and lightest recognizer tested (about 0.01× real time, under 0.14 GB), and it writes Traditional Chinese, but it is worse than Turbo in both languages and it drops English terms in Mandarin speech. Set to zh-TW for every call, its English calls came out at 47.92% WER. #112 closes, and it does not enter Stage A.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network for the locale models) | `experiments/apple-speech/setup.sh`, `uv sync --locked --project experiments/synthetic-call` and `uv sync --locked --project experiments/pipelines/whisper-sortformer` |
| Run everything | `experiments/apple-speech/run.sh "$FIXTURES" "$COLLECTION" "$RUNS"`, which transcribes with `--locale declared` and `--locale zh-TW` and scores both runs |
| Check saved results without the recognizer | `uv run --locked --project experiments/synthetic-call python experiments/synthetic-call/score_transcripts.py "$FIXTURES" "$RUNS/apple-declared" --output apple-declared-scores.json`, then `score_recognizer.py "$FIXTURES" "$COLLECTION" "$RUNS/apple-declared" apple-declared-scores.json --output apple-declared-rule.json` from the same folder (and the same for `apple-zh-tw`) |

- **It needs:** macOS 26 with the Swift 6 toolchain; `FIXTURES`, the verified Audio8 collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection) (the runner refuses audio or scripts that differ from `reference/collection-sha256.json`); and `COLLECTION`, the `collection` folder that [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md) wrote, for each call's saved Who segments (`who.json`) and Turbo transcript (`turbo.json`). Both stay outside the repository.
- **It writes:** `RUNS/apple-declared/<call>/asr.json` and `RUNS/apple-zh-tw/<call>/asr.json` for the fourteen scripted calls, each with its text, one segment per final result with its timed words, the audio and script hashes, the locale, the installed model version and the macOS build, the settings, its decode time, and its peak memory; the transcript scores in `RUNS/apple-<run>-scores.json`; and the rule's verdict in `RUNS/apple-<run>-rule.json`. Calls with a report are skipped.
- **Takes about:** 70 seconds for both runs with scoring, once the models are installed. Decoding itself took 23 and 25 seconds.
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

On the first try, the `apple-zh-tw` run's English training call ended with a result holding only a full stop. Its punctuation had no word to join, so the segment had text but no word times, and the pipeline's attach step refused the call. Commit `399beeb` leaves out results that are only punctuation, and both runs were then repeated from scratch. The first try's `apple-declared` text was identical on all fourteen calls, so the fix changed nothing there.

## Results

Both runs finished all fourteen calls. Scores are from `score_transcripts.py` and `score_recognizer.py`; an edit is one inserted, deleted or substituted word in English or character in Mandarin, and lower is better.

| Measure | `apple-declared` | `apple-zh-tw` | Turbo (same audio) | Rule |
| --- | --- | --- | --- | --- |
| Mandarin CER, 8 calls | 5.14% (159 / 3,095) | 5.14% (159 / 3,095) | 3.17% (98 / 3,095) | at most 2.85% |
| English WER, 6 calls | 1.22% (37 / 3,028) | 47.92% (1,451 / 3,028) | 0.66% (20 / 3,028) | or at most 0.59% |
| Words with a bad or missing time | 0 of 5,561 | 0 of 5,242 | | none |
| Speaker agreement on Who's segments | 98.27% (16,175 / 16,460) | 99.65% | 99.50% (16,344 / 16,426) | at least 98.50% |
| Peak memory, program and speech service | 0.095 GB | 0.139 GB | | under 9 GB |
| Passes | no: error and speakers | no: error | | |

- **Mandarin:** the two runs gave the same text on all eight Mandarin calls, since both used zh-TW there. Apple was worse than Turbo on five of the eight calls, equal on two, and better on one (the stocktake call, 6.03% against 7.76%). Its worst calls were the handoff (8.52%) and scheduling (8.16%, against Turbo's 2.45%).
- **English terms in Mandarin speech:** of the 93 Latin-script words in the eight Mandarin scripts, Apple's text has 74, against Turbo's 87 and Qwen3-ASR's 91. It misses common terms such as "timeout" (all four times), "backlog" and "ticket", and writes some as near-misses ("backlock", "andrid"). A zh-TW model has to carry the English terms, and this one often doesn't.
- **English:** with en-US, Apple was worse than Turbo on five of the six English calls. With zh-TW, the English calls stay in Latin letters but come out as near-English ("This the afternowono quitmen auted for the training room"), so that setting is unusable for English meetings.
- **Speakers:** on the Mandarin calls, Apple's words attached to Who's segments as well as or better than Turbo's (99.04% to 100% per call). On the English calls with en-US they attached worse (96.81% to 98.28% on five calls, against Turbo's 99.31% to 99.74%), which pulls the pooled figure under the floor. Why its English word times attach worse wasn't checked.
- **Chinese form:** Traditional. Of 2,567 Chinese characters, 835 are Traditional-only and one is Simplified-only.
- **Time:** 23.2 seconds to decode the 35.2 minutes of audio with `apple-declared` (about 0.011× real time) and 25.1 seconds with `apple-zh-tw`, timed inside the program from the start of analysis to the last result. A call took 0.8 to 3.1 seconds.
- **Memory:** the program peaked at 0.006 to 0.007 GB, and each call's copy of the speech service at 0.04 to 0.13 GB. The model files are mapped from disk, so this counts only what the service wrote into memory.

## Decision

Apple SpeechTranscriber does not become a recognizer option: it fails the error rule in both configurations and the speaker rule with declared locales. #112 closes with these results, and Stage A keeps Turbo and Qwen3-ASR as its recognizers. Its speed and tiny memory are real strengths, but the rule gives them no weight once the error part fails.

## Open questions

- Would zh-CN do better on the Mandarin calls, or on their English terms? It wasn't run, since the project writes Traditional Chinese and zh-TW is the locale a user here would pick.
- SpeechTranscriber can't switch locale inside a call, so a meeting that moves between Mandarin and English sections would need a locale per section from some other detector. Nothing here tests that.

## Where this ran

- **Code:** both runs used commit `399beeb` (the plan and runner from `e3de397`, plus the punctuation fix), on `feat/apple-speech-test`.
- **Recognizer:** Apple's Speech framework on macOS 26.6.2 (25G83), transcription models version `3100.44005.81419`, built with Apple Swift 6.3.3.

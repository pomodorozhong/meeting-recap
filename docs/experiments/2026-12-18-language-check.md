# 2026-12-18: a warning when `--language` looks wrong

**Status:** planned

**Outcome:** pending.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/pipelines/whisper-sortformer/recap.py setup --asr all` and `experiments/synthetic-call/collection_setup.sh` |
| Run everything | `experiments/pipelines/whisper-sortformer/.venv/bin/python experiments/pipelines/whisper-sortformer/language_check_eval.py "$FIXTURES" "$RESULTS/<collection>-<asr>.json" --asr <asr>`, for each collection and each of `large-v3`, `turbo-q4` and `qwen3-asr-0.6b` |
| Check saved results without models | not possible beyond reading the JSON: the check is the recognizer's own detection |

- **It needs:** `FIXTURES`, a verified collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection). This runs on both: the original voices (`collection.py --voices original`) and Audio8 (decision 26). `RESULTS` is a folder outside Git.
- **It writes:** one JSON per collection and recognizer, with each recording's windows, the language each window was heard as, and whether the check warns with the recording's own language and with the other one.
- **Takes about:** not run yet; a few seconds per recording.
- **By hand:** nothing.
- **Expect to differ:** nothing on the same machine and MLX build; language detection is deterministic.

## Question

Decision 12 asks the user to declare the spoken language, with Mandarin as the default, and nothing warns about a wrong choice. Forced to Mandarin, full Whisper translated the six English calls of the collection with its original voices into Chinese (84.41% WER against 2.18% with English declared, [recognition summary](2026-11-02-synthetic-collection-recognition.md)), and a recap built on that gives no error. Can the transcript stage warn about a wrong `--language` without changing the transcript?

- **Decision it informs:** whether the pipeline's transcript stage runs the check and prints its warning, and for which recognizers.
- **Expected result:** the recognizer's own detection on a few windows of speech tells Mandarin with English terms from English. A text-density check (little text for a long stretch of speech) would not work: forced to Mandarin, full Whisper wrote 347 to 719 Chinese characters per English call, a translation, not an empty transcript.
- **Builds on:** the recognition summary, and [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md) for the collection's current voices.

## Plan

**The check.** After the transcript is written, the stage picks up to five 30-second windows spread evenly over the recording's speech, where speech is everything outside stretches of five seconds or more of digital zero (the same spans as `--split-digital-pauses`), so no window falls in a long muted pause. The recognizer that wrote the transcript names each window's language:

- **Whisper (full and Turbo):** its language-ID pass on the window, comparing only Mandarin and English, the two choices `--language` offers. It reuses the model already loaded.
- **Qwen3-ASR:** the window transcribed with no language given; a language other than Mandarin or English counts for neither.

If most of the windows that name Mandarin or English name the other one, the stage records a warning in `asr.json` under `language_check`, and `recap.py run` prints it and records it in `stages.json`. The transcript is never changed, and a check that fails records its error and nothing else. An all-zero recording skips recognition, so it gets no check.

- **Input:** all 17 recordings of each hash-verified collection: eight Mandarin scripts with English terms, six English, two remixes (one speaker quieter with noise added, overlapping speech) and 12 s of digital silence. Two Mandarin calls, onboarding and stocktake, have long digital pauses. Synthetic audio only. Calls that change language between speakers aren't in the collection, so they aren't tested.
- **Assumptions:** one M2 Pro with 16 GB, models cached at the pins in `pins.py`.

| Run ID | Model and pinned version | Settings |
| --- | --- | --- |
| `large-v3` | Full Whisper `49e6aa28` | The check as above |
| `turbo-q4` | Turbo Q4 `660c343b` | Same |
| `qwen3-asr-0.6b` | Qwen3-ASR 0.6B `5eb14417` | Same |

Since the detection doesn't depend on the setting, each recording is checked once, and the warning is worked out for both settings: its own language, where a warning is false, and the other one, where it should warn.

**Decision rule**, set before the runs: the stage keeps the check for a recognizer only if, on both collections, it gives no false warning on any of the 16 spoken recordings and warns on all 16 with the wrong language. A recognizer that misses either keeps no check, and the result says why.

### Changes to the plan

None yet.

## Results

Not run yet.

## Runtime and memory

Not run yet. The check's time per recording is recorded with each result.

## Decision

Pending.

## Open questions

- Calls that change language between speakers.
- Long real calls, where five windows cover a smaller share of the call.

## Where this ran

- **Code:** this branch, `feat/language-check`.
- **Models and weights:** the revisions in the plan, as in [`pins.py`](../../experiments/pipelines/whisper-sortformer/pins.py).
- **Machine:** one M2 Pro with 16 GB.
- **Kept outside the repository:** the collections and the per-recording results.

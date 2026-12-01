# 2026-12-01: Qwen3-ASR transcription on the Audio8 synthetic collection

**Status:** planned

**Outcome:** pending.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/qwen3-asr/setup.sh`, `uv sync --locked --project experiments/synthetic-call` and `uv sync --locked --project experiments/pipelines/whisper-sortformer` |
| Run everything | `experiments/qwen3-asr/run.sh "$FIXTURES" "$COLLECTION" "$RUNS"`, which transcribes with `--language declared` and `--language auto` and scores both runs |
| Check saved results without models | `uv run --locked --project experiments/synthetic-call python experiments/synthetic-call/score_transcripts.py "$FIXTURES" "$RUNS/qwen3-declared" --output qwen3-declared-scores.json`, then `score_recognizer.py "$FIXTURES" "$COLLECTION" "$RUNS/qwen3-declared" qwen3-declared-scores.json --output qwen3-declared-rule.json` from the same folder (and the same for `qwen3-auto`) |

- **It needs:** `FIXTURES`, the verified Audio8 collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection) (the runner refuses audio or scripts that differ from `reference/collection-sha256.json`); and `COLLECTION`, the `collection` folder that [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md) wrote, for each call's saved Who segments (`who.json`) and Turbo transcript (`turbo.json`). Both stay outside the repository.
- **It writes:** `RUNS/qwen3-declared/<call>/asr.json` and `RUNS/qwen3-auto/<call>/asr.json` for the fourteen scripted calls, each with its text, its chunks, its aligned words, the audio and script hashes, the model pins, the settings, its time and its peak MLX memory; `RUNS/qwen3-<run>.time` from `/usr/bin/time -l`; the transcript scores in `RUNS/qwen3-<run>-scores.json`; and the rule's verdict in `RUNS/qwen3-<run>-rule.json`. Calls with a report are skipped.
- **Takes about:** not measured yet.
- **By hand:** nothing.
- **Expect to differ:** timings. Decoding is greedy, so text and word times should repeat on the same machine and MLX build.

## Question

Is Qwen3-ASR a better recognizer than Turbo for this project's Mandarin calls with English terms, or for English calls, on the Audio8 synthetic collection, with word times the pipeline can attach Who's speaker labels to? This is [#113](https://github.com/pomodorozhong/meeting-recap/issues/113).

- **Decision it informs:** whether Qwen3-ASR becomes a recognizer option in #28's Stage A grading, or #113 closes with the current recognizers kept.
- **Expected result:** Qwen3-ASR is close to Turbo in Mandarin, since Qwen trains on far more Chinese than Whisper, and may not be clearly better in English. Its word times come from a separate aligner model, so they may be less exact at turn changes than Whisper's, which would show in the speaker check.
- **Builds on:** [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md), whose recognizer scores on the same audio are the comparison (whole-call full Whisper 2.49% Mandarin CER and 0.92% English WER; Turbo 3.17% and 0.66%), and [LFM3's test](2026-11-27-lfm3-asr-synthetic.md), which this follows.

## Plan

- **Input:** the fourteen scripted calls of the hash-verified Audio8 collection (decision 26): eight in Mandarin with English terms and six in English, one to four speakers, 0.8 to 5.1 minutes each. The two remixes and the silence control are left out, as in the recognizer comparisons.
- **Assumptions:** one M2 Pro with 16 GB, serial local inference, nothing else using the GPU during the runs, models cached by `setup.sh`. The reference is the intended script, not a listening judgment.

| Run ID | Model and pinned version | Settings |
| --- | --- | --- |
| `qwen3-declared` | [Qwen3-ASR-1.7B](https://huggingface.co/Qwen/Qwen3-ASR-1.7B) `7278e1e7`, with [Qwen3-ForcedAligner-0.6B](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B) `c7cbfc20` for word times, both through [`mlx-qwen3-asr`](https://github.com/moona3k/mlx-qwen3-asr) 0.4.4 on MLX 0.32.5, float16 | Language `Chinese` or `English`, from the script's declared language |
| `qwen3-auto` | Same | No language given: the model detects it, and the aligner uses the detected one |

Both runs decode greedily with no context prompt, use the package's own chunking (about 30 s, cut at low-energy points) and its per-chunk token cap, and request word timestamps from the aligner. The aligner drops punctuation, so each call's text comes from the recognizer and its word times from the aligner; Latin words get a leading space, as Whisper writes them, so the pipeline's attach step joins them readably. Each chunk's aligned words are stored under that chunk.

Scoring has two parts, both run by `run.sh`:

- [`score_transcripts.py`](../../experiments/synthetic-call/score_transcripts.py), as for every recognizer on this collection: English WER after the Whisper English normalizer, Mandarin CER after OpenCC conversion to Simplified and removal of punctuation and spaces. So the scores don't count Simplified output as errors.
- [`score_recognizer.py`](../../experiments/synthetic-call/score_recognizer.py), added for this test and #112's: it checks the word times, attaches each call's words to the Audio8 reruns' saved Who segments with the pipeline's own attach step, and scores the delivered speaker agreement with `score_speakers.py`, as the reruns scored Turbo + Who. It scores Turbo's saved transcript on the same segments in the same way. On the saved reruns it gives Turbo 3.17% CER, 0.66% WER and 99.50% speaker agreement on the fourteen calls. It also counts the Chinese characters that only Simplified or only Traditional writes that way.

**Decision rule**, set before the runs and agreed with the project owner in #113 (the thresholds are fixed here):

- **Error:** the better configuration's pooled Mandarin CER is at most 2.85%, or its pooled English WER at most 0.59%: 10% below Turbo's 3.17% and 0.66%.
- **Word times:** every word has a start and an end, no word ends before it starts, and no word starts before the word before it.
- **Speakers:** attached to Who's segments, its delivered speaker agreement on the fourteen calls is no more than 1 point below Turbo's (so at least 98.50%).
- **Memory:** peak MLX memory under 9 GB on every call.

A configuration that meets all four becomes a recognizer option in #28's Stage A. Otherwise #113 closes with these results and the current recognizers stay. Both configurations are reported either way; if both pass, the one with the lower error in the language it passes on is the option.

Also recorded: decode time and real-time factor per run, peak MLX memory per call, chunks cut off at the token cap, the language the auto run detected, and whether the Mandarin text is Traditional or Simplified. The pipeline writes Traditional Chinese with OpenCC, so Simplified output is not a failure, but it is reported.

### Changes to the plan

None.

## Results

Pending.

## Runtime and memory

Pending.

## Decision

Pending.

## Open questions

## Where this ran

- **Code:** pending.
- **Models and weights:** `Qwen/Qwen3-ASR-1.7B` at `7278e1e70fe206f11671096ffdd38061171dd6e5` and `Qwen/Qwen3-ForcedAligner-0.6B` at `c7cbfc2048c462b0d63a45797104fc9db3ad62b7`, both Apache-2.0. Python packages are pinned in [`uv.lock`](../../experiments/qwen3-asr/uv.lock).
- **Machine:** pending.
- **Kept outside the repository:** the fixtures, the Audio8 reruns' outputs and the run outputs.

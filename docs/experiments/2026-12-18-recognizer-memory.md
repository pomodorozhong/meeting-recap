# 2026-12-18: which memory figure the recognizer reports mean

**Status:** complete

**Outcome:** the reports measured different things. The 2.6 to 3.6 GB of October is the maximum resident set, which misses most of what the GPU holds: it stayed at 1.9 to 3.9 GB in every run here. The 9.00 GB is the peak footprint with MLX's cache uncapped, and it repeated (9.07 GB on the 6-minute call, 12.40 GB on a 72-minute one); capping the cache at 1 GB brings it to 5.2 to 6.0 GB. Count the larger of the peak footprint and MLX's own peak, with the cache capped, as the pipeline already does: full Whisper's ASR stage needs 5.4 GB on 6 minutes and 5.8 GB on 72, over the 5 GB stage limit and well within 16 GB.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/synthetic-call/collection_setup.sh` and `uv sync --locked --project experiments/pipelines/whisper-sortformer` |
| Run everything | `experiments/synthetic-call/recognizer_memory.sh "$FIXTURES" "$RESULTS"` |
| Check saved results without models | `experiments/synthetic-call/.venv/bin/python experiments/synthetic-call/recognizer_memory.py table "$RESULTS"` |

- **It needs:** `FIXTURES`, the verified Audio8 collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection), and `RESULTS`, an absolute path outside Git.
- **It writes:** `RESULTS/short/` and `RESULTS/long/`, each with the recording (`audio.wav`) and, per setting, the run's record (`<setting>.json`, with MLX's peak) and `/usr/bin/time -l` report (`<setting>.time`); then `RESULTS/table.md`. A setting with both files is kept, so a stopped run resumes.
- **Takes about:** 33 minutes on a quiet machine: about 45 s per run on the short recording and 8 to 13 minutes per run on the long one.
- **By hand:** nothing.
- **Expect to differ:** timings, and the peaks by a few percent.

## Question

Full Whisper at the same pinned revision (`49e6aa28`) has very different reported peaks: 2.6 to 3.6 GB on recordings of 22 and 65 minutes in [the transcription follow-up of 2026-10-29](2026-10-24-transcription-variants.md#follow-up-whisper-and-breeze-through-mlx-2026-10-29), and 9.00 GB on a 6-minute file in [the recognition summary](2026-11-02-synthetic-collection-recognition.md#runtime-and-memory). Both ran through `experiments/mlx/run.py` under `/usr/bin/time -l`. Are they measuring different things, and which figure should count against the 16 GB Mac and the pipeline's 5 GB stage limit?

- **Decision it informs:** which figure the reports and the 16 GB budget use for a recognizer.
- **Expected result:** `/usr/bin/time -l` prints two figures. The October follow-up probably quoted the maximum resident set, which counts little of the GPU's buffers; the recognition summary quoted the peak footprint, which counts them and MLX's cache of freed buffers, which may grow to 12.7 GB on this Mac. The cache, not the model, would explain most of the 9.00 GB: in #28's step 2, capping it at 1 GB brought Turbo on a 50-minute call from 11.3 GB to 2.9 GB.
- **Builds on:** the two reports, the saved `/usr/bin/time` reports of the recognition summary's run (outside the repository), and the cache cap in [`pins.py`](../../experiments/pipelines/whisper-sortformer/pins.py) (`MLX_CACHE_LIMIT_BYTES`).

## Plan

- **Input:** two recordings from the Audio8 collection, synthetic audio only: `short`, the `script` call (5.9 minutes, the recording that peaked at 9.00 GB on the original voices), and `long`, the eight Mandarin calls joined in order and repeated to at least 60 minutes.
- **Assumptions:** one M2 Pro with 16 GB, one model process at a time from this run, model cached. Other work may share the machine.

| Run ID | Model and pinned version | Settings |
| --- | --- | --- |
| `uncapped` | Full Whisper `49e6aa28`, mlx-whisper 0.4.2 | As `experiments/mlx/run.py`: Mandarin, word timestamps, no previous-text conditioning, MLX's cache uncapped |
| `capped` | Same | Same, MLX's cache capped at 1 GB |
| `pipeline` | Same | The pipeline's ASR stage: the same settings, the 1 GB cap, and the spectrogram in blocks |

Each run records three figures together: the maximum resident set and the peak footprint from `/usr/bin/time -l`, and MLX's own peak allocation (`mlx_peak_bytes`).

**Decision rule**, set before the runs: the figure for the budget is the one that is never below the others in the capped runs, since the pipeline runs capped; if the footprint and MLX's peak differ, the pipeline's rule (the larger of the two) stands. The October figures are explained if the uncapped runs' maximum resident set falls in 2.6 to 3.6 GB, and the 9.00 GB if the uncapped footprint on `short` is near it and the capped one is not.

### Changes to the plan

None. The long recording came out at 71.8 minutes: five rounds of the eight Mandarin calls (14.4 minutes per round).

## Results

One process at a time, nothing else heavy running. GB is 10^9 bytes.

| Recording | Setting | Seconds | Max resident set | Peak footprint | MLX peak |
| --- | --- | ---: | ---: | ---: | ---: |
| short (5.9 min) | uncapped | 46 | 1.94 GB | 9.07 GB | 3.99 GB |
| short | capped | 41 | 3.76 GB | 5.24 GB | 4.07 GB |
| short | pipeline | 44 | 3.77 GB | 5.39 GB | 3.96 GB |
| long (71.8 min) | uncapped | 800 | 3.91 GB | 12.40 GB | 6.10 GB |
| long | capped | 505 | 3.53 GB | 5.99 GB | 6.10 GB |
| long | pipeline | 499 | 3.45 GB | 5.79 GB | 4.15 GB |

- **The October figures** are the maximum resident set: it stays between 1.9 and 3.9 GB whatever MLX holds, so it undercounts. That fits 2.6 to 3.6 GB on recordings of 22 and 65 minutes.
- **The recognition summary's 9.00 GB** is the peak footprint with the cache uncapped. It repeated on the same call with Audio8 voices (9.07 GB) and grows with the recording (12.40 GB on 72 minutes), because MLX keeps freed buffers, up to 12.7 GB on this Mac, and the footprint counts them.
- **With the cache capped,** the footprint falls to within about 1.2 GB of MLX's peak, and either can be the larger: the footprint on the short call (5.24 against 4.07 GB), MLX's peak on the long one (6.10 against 5.99 GB).
- **MLX's peak grows with the recording** through `experiments/mlx/run.py` (4.0 to 6.1 GB), from the whole-recording spectrogram. The pipeline's spectrogram in blocks keeps it at 4.0 to 4.2 GB, but its footprint still rose from 5.39 to 5.79 GB.
- The uncapped run on the long recording was also the slowest (800 s against about 500 s).

**Limits.** One run per setting, on synthetic audio, and the pipeline stage only for full Whisper; other recognizers and real calls were measured in #28's step 2.

## Decision

For the 16 GB budget and the 5 GB stage limit, count the larger of the process's peak footprint and MLX's own peak, measured with MLX's cache capped at 1 GB, as the pipeline's `peaks` check does. Neither the maximum resident set nor an uncapped footprint should be quoted as a model's need. Full Whisper's ASR stage then needs 5.4 to 5.8 GB on these recordings, which agrees with decision 28 (5.7 to 6.6 GB on real calls) and keeps it out of the 5 GB pipeline. The two reports and the runner guide now say which figure they quote.

## Where this ran

- **Code:** this branch, `docs/recognizer-memory`.
- **Models and weights:** the revision in the plan, as in [`pins.py`](../../experiments/pipelines/whisper-sortformer/pins.py).
- **Machine:** one M2 Pro with 16 GB.
- **Kept outside the repository:** the recordings and transcripts.

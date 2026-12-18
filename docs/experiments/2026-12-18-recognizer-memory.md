# 2026-12-18: which memory figure the recognizer reports mean

**Status:** planned

**Outcome:** pending.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/synthetic-call/collection_setup.sh` and `uv sync --locked --project experiments/pipelines/whisper-sortformer` |
| Run everything | `experiments/synthetic-call/recognizer_memory.sh "$FIXTURES" "$RESULTS"` |
| Check saved results without models | `experiments/synthetic-call/.venv/bin/python experiments/synthetic-call/recognizer_memory.py table "$RESULTS"` |

- **It needs:** `FIXTURES`, the verified Audio8 collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection), and `RESULTS`, an absolute path outside Git.
- **It writes:** `RESULTS/short/` and `RESULTS/long/`, each with the recording (`audio.wav`) and, per setting, the run's record (`<setting>.json`, with MLX's peak) and `/usr/bin/time -l` report (`<setting>.time`); then `RESULTS/table.md`. A setting with both files is kept, so a stopped run resumes.
- **Takes about:** not run yet; estimated at 35 minutes, from full Whisper's 0.12× real time on long calls.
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

None yet.

## Results

Not run yet.

## Decision

Pending.

## Where this ran

- **Code:** this branch, `docs/recognizer-memory`.
- **Models and weights:** the revision in the plan, as in [`pins.py`](../../experiments/pipelines/whisper-sortformer/pins.py).
- **Machine:** one M2 Pro with 16 GB.
- **Kept outside the repository:** the recordings and transcripts.

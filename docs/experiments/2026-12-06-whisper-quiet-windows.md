# 2026-12-06: Whisper and Turbo in quiet-point windows on the synthetic calls

**Status:** planned

**Outcome:** pending.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/synthetic-call/collection_setup.sh`, and the pipeline's setup for the two Whisper snapshots ([its README](../../experiments/pipelines/whisper-sortformer/README.md)) |
| Run everything | `uv run --locked --project experiments/synthetic-call python experiments/synthetic-call/window_check.py FIXTURES RUNS` |
| Check saved results without models | rerun the same command on the saved `RUNS`: every call is skipped and only the scoring runs |

- **It needs:** the verified Audio8 collection as `FIXTURES` (as `collection.py` builds it), and the full Whisper and Turbo Q4 snapshots cached.
- **It writes:** `RUNS/<recognizer>-<mode>/<call>/asr.json` for each of `whisper` and `turbo` and each of `whole` and `windows`, a `report.json` from `score_transcripts.py` in each of those four folders, and `RUNS/summary.json` with all four.
- **Takes about:** 5 minutes for all four, from a one-call test (3 s per call and mode with Turbo).
- **By hand:** nothing.
- **Expect to differ:** timings and peak memory.

## Question

In the LFM3-Audio-2B run ([summary](2026-11-27-lfm3-asr-synthetic.md), #88), LFM3 decoded each call in windows of at most 30 s cut at the quietest 0.1 s of each window's last 5 s, and on the original voices most of its Mandarin lead over whole-call Whisper came from `stocktake` and `onboarding`, the two calls with long pauses. Does cutting the same windows help full Whisper or Turbo, so that the windows, not the model, explain that lead ([#109](https://github.com/pomodorozhong/meeting-recap/issues/109))?

- **Decision it informs:** whether quiet-point windows become a pipeline option for Whisper and Turbo, next to decision 14's digital-pause split.
- **Expected result:** little or no gain. On the Audio8 collection ([reruns](2026-11-30-audio8-collection-reruns.md)) whole-call full Whisper is already the best Mandarin result (2.49% CER, against LFM3's 2.81%), and the digital-pause split raised Mandarin CER for both full Whisper (2.49% to 3.13%) and Turbo (3.17% to 3.42%). If the windows lower pooled Mandarin CER for either recognizer without raising English WER, they are worth a pipeline option; if they raise it, the issue closes with that result.
- **Builds on:** [the LFM3 transcription run](2026-11-27-lfm3-asr-synthetic.md) for the window rule, and [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md) for the whole-call and split figures. Both are on `main`.

## Plan

- **Input:** the fourteen scripted calls of the Audio8 synthetic collection (eight Mandarin, six English; 0.7 to 5.1 minutes each), with their scripts as the reference. The three control recordings are not scored.
- **Assumptions:** models cached; nothing else heavy running.

| Run ID | Model and pinned version | Settings |
| --- | --- | --- |
| `whisper-whole` | `mlx-community/whisper-large-v3-mlx` at `49e6aa2` | whole call; language from the script; temperature 0, no conditioning on previous text, no word timestamps |
| `whisper-windows` | same | the same settings in windows of at most 30 s, each cut at the quietest 0.1 s of its last 5 s (the LFM3 run's cutter, loaded from `experiments/lfm3-audio/run.py`); window texts joined with a space in English and nothing in Mandarin |
| `turbo-whole` | `mlx-community/whisper-large-v3-turbo-q4` at `660c343` | as `whisper-whole` |
| `turbo-windows` | same | as `whisper-windows` |

The whole-call runs are rerun here with the same code and settings as the windows, so the comparison doesn't depend on settings from another run; they are also checked against the reruns' figures.

### Changes to the plan

None.

## Results

Pending.

## Decision

Pending.

## Where this ran

- **Code:** branch `feat/whisper-quiet-windows` (not on `main`).
- **Machine:** M2 Pro, 16 GB.

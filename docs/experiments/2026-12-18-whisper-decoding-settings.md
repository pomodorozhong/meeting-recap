# 2026-12-18: full Whisper's word timestamps and temperature, one at a time

**Status:** planned

**Outcome:** pending.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/synthetic-call/collection_setup.sh` |
| Run everything | `experiments/synthetic-call/decoding_settings_run.sh "$FIXTURES" "$RESULTS"`, once per collection |
| Check saved results without models | `uv run --locked --project experiments/synthetic-call python experiments/synthetic-call/score_transcripts.py "$FIXTURES" "$RESULTS/<setting>" --output scores.json` for each setting, then `decoding_settings_table.py "$RESULTS"` |

- **It needs:** `FIXTURES`, a verified collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection), and `RESULTS`, an absolute path outside Git. This summary runs it twice: on the collection with its original voices (`collection.py --voices original`), which the [recognition summary](2026-11-02-synthetic-collection-recognition.md) used, and on the Audio8 collection (decision 26), which later experiments use.
- **It writes:** `RESULTS/<setting>/<call>/asr.json` for the settings `baseline`, `word-timestamps` and `pipeline`, each scored into `RESULTS/<setting>/scores.json`, and prints the tables. A rerun on the same `RESULTS` reuses every transcript it finds with matching provenance, so a stopped run resumes.
- **Takes about:** not run yet; estimated at 25 minutes for both collections, from the recognition summary's 345 s for full Whisper on 17 recordings.
- **By hand:** nothing.
- **Expect to differ:** timings. Decoding at temperature zero is greedy, so its text should repeat on the same machine and MLX build; the fallback setting samples only when a window fails its checks.

## Question

The [recognition summary](2026-11-02-synthetic-collection-recognition.md) compared full Whisper with word timestamps and mlx-whisper's default temperatures (309 Mandarin and 66 English edits on the original voices) with the component baseline, which has no word timestamps and decodes at temperature zero (287 and 57). Two settings differ, so it couldn't say which one costs the edits. Which one does?

- **Decision it informs:** whether the pipeline's recognition stage should decode at temperature zero. It uses word timestamps and the default temperatures today, and it needs word timestamps to attach speakers, so that setting stays either way.
- **Expected result:** the word-timestamps-at-zero setting lands between the two, with most of the gap from temperature, since the fallback resamples a window whose text looks repetitive or unlikely and sampled text can differ from the greedy text.
- **Builds on:** the recognition summary and its saved results, and [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md), whose full Whisper scores (2.49% Mandarin CER, 0.92% English WER) are the pipeline setting on the Audio8 collection.

## Plan

- **Input:** the fourteen independent scripts of each hash-verified collection: eight in Mandarin with English terms and six in English, one to four speakers, about 34 minutes in all. The two remixes and digital silence aren't scored, as in the recognition summary. Synthetic audio only.
- **Assumptions:** one M2 Pro with 16 GB, one model process at a time from this run, model cached. Other work may share the machine, so times are upper bounds. The reference is the intended script, not a listening judgment.

| Run ID | Model and pinned version | Settings |
| --- | --- | --- |
| `baseline` | Full Whisper `49e6aa28`, mlx-whisper 0.4.2 | No word timestamps, temperature 0 (the component baseline) |
| `word-timestamps` | Same | Word timestamps, temperature 0 |
| `pipeline` | Same | Word timestamps, temperatures 0, 0.2, 0.4, 0.6, 0.8 and 1.0 (mlx-whisper's default fallback, which the pipeline uses) |

All three declare the script's language and turn previous-text conditioning off, as the pipeline does. They run through [`transcribe_collection.py`](../../experiments/synthetic-call/transcribe_collection.py), whose new `--word-timestamps` and `--temperature-fallback` options each change one setting; with neither it is the component baseline, unchanged. `baseline` and `pipeline` repeat runs already saved, which checks that this runner reproduces them: on the original voices, `baseline` should match the committed [component baseline](../../experiments/synthetic-call/reference/transcript-baseline.json) (287 and 57) and `pipeline` the recognition summary's word-timestamp run (309 and 66), which ran through `experiments/mlx/run.py` with the same model and settings.

Edits are counted with `score_transcripts.py`, per language: words in English (WER) and characters in Mandarin (CER).

**Decision rule**, set before the runs:

- **Which setting costs the edits:** compare `word-timestamps` with `baseline` for word timestamps, and `pipeline` with `word-timestamps` for temperature, per language and collection.
- **The pipeline's temperature:** recommend temperature zero only if `word-timestamps` makes fewer edits than `pipeline` in both languages on both collections. Even then the change waits for a check on long real calls, since the fallback is there to break repetition loops, which these calls of at most six minutes rarely provoke. Otherwise the pipeline keeps the fallback.

### Changes to the plan

None yet.

## Results

Not run yet.

## Runtime and memory

Not run yet. Wall time per setting is recorded in `RESULTS/<setting>/seconds`. Memory isn't measured here; see #54.

## Decision

Pending.

## Open questions

## Where this ran

- **Code:** this branch, `docs/temperature-word-timestamps`.
- **Models and weights:** the revision in the plan, as in [`pins.py`](../../experiments/pipelines/whisper-sortformer/pins.py).
- **Machine:** one M2 Pro with 16 GB.
- **Kept outside the repository:** the collections and every transcript. Public results contain counts only.

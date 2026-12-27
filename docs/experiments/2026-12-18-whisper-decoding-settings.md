# 2026-12-18: full Whisper's word timestamps and temperature, one at a time

**Status:** complete

**Outcome:** temperature explains almost none of the gap, and word timestamps don't explain it consistently. Turning the temperature fallback off changed one call's text out of 28 (an English call on the original voices, where the fallback's sampled text varied between runs), and nothing on Audio8. Word timestamps cost 22 Mandarin and 10 English edits on the original voices, but on Audio8 they cut Mandarin edits from 141 to 77, nearly all on onboarding, a call with long digital pauses, and cost 6 English edits. The pipeline keeps its settings: word timestamps are needed to attach speakers, and temperature zero didn't make fewer edits in both languages.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/synthetic-call/collection_setup.sh` |
| Run everything | `experiments/synthetic-call/decoding_settings_run.sh "$FIXTURES" "$RESULTS"`, once per collection |
| Check saved results without models | `uv run --locked --project experiments/synthetic-call python experiments/synthetic-call/score_transcripts.py "$FIXTURES" "$RESULTS/<setting>" --output scores.json` for each setting, then `decoding_settings_table.py "$RESULTS"` |

- **It needs:** `FIXTURES`, a verified collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection), and `RESULTS`, an absolute path outside Git. This summary runs it twice: on the collection with its original voices (`collection.py --voices original`), which the [recognition summary](2026-11-02-synthetic-collection-recognition.md) used, and on the Audio8 collection (decision 26), which later experiments use.
- **It writes:** `RESULTS/<setting>/<call>/asr.json` for the settings `baseline`, `word-timestamps` and `pipeline`, each scored into `RESULTS/<setting>/scores.json`, and prints the tables. A rerun on the same `RESULTS` reuses every transcript it finds with matching provenance, so a stopped run resumes.
- **Takes about:** 1 to 6 minutes per setting and collection on a quiet machine; this run took 75 minutes in all because other model jobs shared the GPU (see Runtime).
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

None.

## Results

An edit is one inserted, deleted or substituted word in English or character in Mandarin; lower is better. Eight Mandarin calls (3,095 characters) and six English calls (3,028 words) per collection.

| Setting | Original voices: Mandarin | Original voices: English | Audio8: Mandarin | Audio8: English |
| --- | ---: | ---: | ---: | ---: |
| No word timestamps, temperature zero (component baseline) | 287 (9.27%) | 57 (1.88%) | 141 (4.56%) | 22 (0.73%) |
| Word timestamps, temperature zero | 309 (9.98%) | 67 (2.21%) | 77 (2.49%) | 28 (0.92%) |
| Word timestamps, temperature fallback (the pipeline's) | 309 (9.98%) | 74 (2.44%) | 77 (2.49%) | 28 (0.92%) |

- **Temperature:** with word timestamps on, the fallback and temperature zero gave the same edits on 27 of the 28 calls. The one difference is `english-design` on the original voices: 5 edits at zero, 12 with the fallback here, and 4 with the fallback in the recognition summary's saved run. The fallback samples when a window fails its checks, so its text there isn't repeatable; at zero, text repeats.
- **Word timestamps:** on the original voices they added edits on three Mandarin calls (mostly `handoff`, 16 to 32; the other five were unchanged) and on four of six English calls, and saved two on `english-tabletop`. On Audio8 they cut `onboarding` from 76 Mandarin edits to 9, which is the whole Mandarin gain, and added edits on two English calls (`english-audit` 4 to 9, `english-training` 9 to 13) while saving three on `english-committee`. So their effect depends on the audio and isn't one direction.
- **Reproduction:** `baseline` on the original voices matched the committed component baseline on every call (287 and 57). `pipeline` matched the recognition summary's word-timestamp run on every call but `english-design` (12 edits against 4), which explains its 74 English edits against 66. On Audio8, `pipeline` matched the Audio8 reruns' full Whisper (2.49% and 0.92%).
- **Long pauses:** the recognition summary's note that the baseline still fails on the original voices' `onboarding` (89) and `stocktake` (48) holds; neither setting moves them there. On Audio8 the baseline fails on `onboarding` (76) and word timestamps fix it.

**Limits.** Generated voices reading scripts, calls of at most six minutes, one run of each setting. Repetition loops, which the fallback exists to break, are rare on calls this short, so these results say nothing about the fallback on long real calls.

## Runtime and memory

Wall time per setting, with other model jobs (WhisperKit and Sortformer runs from other work) sharing the GPU for most of the run, so these are upper bounds and not a comparison: 156 s and 2,540 s for `word-timestamps` and `pipeline` on the original voices, and 176 s, 1,106 s and 420 s for the three settings on Audio8 (the original voices' `baseline` was reused from a first attempt that a stopped session cut short; its transcripts were kept). Single calls took 6 to 50 s when the machine was quiet and up to 750 s when it wasn't. Memory isn't measured here; see #54.

## Decision

The pipeline keeps word timestamps and the temperature fallback. By the rule, temperature zero would have to make fewer edits in both languages on both collections; it tied in Mandarin on both and in English on Audio8. Word timestamps stay because the pipeline attaches speakers word by word, and their cost isn't consistent: it reverses between the two sets of voices.

## Open questions

- Whether to decode at temperature zero anyway, for repeatable text: the one call where the settings differed gave 4 and 12 edits on two runs with the fallback. It would need a check on long real calls for repetition loops first.
- Why word timestamps change the text at all: mlx-whisper's word alignment shouldn't change decoding, but the text differs on several calls in both collections.

## Where this ran

- **Code:** this branch, `docs/temperature-word-timestamps`.
- **Models and weights:** the revision in the plan, as in [`pins.py`](../../experiments/pipelines/whisper-sortformer/pins.py).
- **Machine:** one M2 Pro with 16 GB.
- **Kept outside the repository:** the collections and every transcript. Public results contain counts only.

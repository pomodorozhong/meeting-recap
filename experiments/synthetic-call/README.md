# Synthetic call

A short, shareable three-person call for running the runners, the pipeline, and the review skill without private data ([#4](https://github.com/pomodorozhong/meeting-recap/issues/4)). The collection uses pinned F5-TTS and EmotiVoice female profiles with Qwen3-TTS male presets. See the [seventeen-recording collection](#seventeen-recording-collection) for other speaker counts and controlled changes to the audio.

## What it makes

[`script.json`](script.json) is a fictional sprint-planning call in Taiwanese Mandarin with English product terms: three speakers (A, B, C), 73 turns, with short interjections, an interruption, and four overlaps (a negative `gap_seconds`). It covers a login bug, dashboard performance, a push-notification feature, CI and Docker tech debt, and a demo date.

[`generate.py`](generate.py) speaks Qwen and F5 turns through MLX on the GPU and batches EmotiVoice turns in the locked CPU project. It writes under `out/<script name>/` (ignored by Git).

| File | Holds |
| --- | --- |
| `call.wav` | The call, 16 kHz mono PCM, each turn levelled to the same loudness |
| `turns/NN-<speaker>.wav` | Each turn on its own |
| `segments.json` | Ground-truth speaker turns in the `segments` format, labels `A`/`B`/`C` |
| `transcript.json` | Ground-truth text per turn in the `transcript` shape (no word times) |
| `manifest.json` | Model revision, seed, voices, duration, run time, and the call's sha256 |

Audio is generated locally. [`reference/`](reference/) holds the planning call's `segments.json`, `transcript.json` and `manifest.json`. It also holds the recap answer key (see [Score a run](#score-a-run)). Turn text and speaker IDs stay fixed when the voice changes, while the timed references and WAV hashes are regenerated together. Compare your WAV SHA-256 with the committed manifest before using these reference times. Other hardware or MLX builds can produce different bytes.

### Voices and the English-word gate

The F5 female profile is `f5-news-female`, generated with F5-TTS v1 4-bit through `f5-tts-mlx`. It uses the published `news-female.wav` demo reference from a pinned ZipVoice release. [`reference/f5-voice.json`](reference/f5-voice.json) records the archive URL and SHA-256, exact member, reference WAV hash and transcript, model and vocoder revisions, per-file hashes, and sampling settings. The reference clip is downloaded to the Hugging Face cache and checked before inference. Its source archive does not state a separate license for that reference recording.

Every F5 turn specifies `tts_duration_seconds` in its script. The handoff call's three voice-check turns use 4.5, 5.5 and 3.8 seconds with seed 7, eight RK4 steps and CFG 2. The automatic duration predictor produced unusable output in this setup. The male voices are the pinned Qwen presets `dylan`, `ryan` and `aiden`.

The localization call has three female speakers with EmotiVoice presets `emotivoice-1093`, `emotivoice-1012` and `emotivoice-1066`. Each ID selects its own factory speaker embedding. [The EmotiVoice pins](emotivoice/pins.json) cover source code, model and SimBERT files, phoneme resources and synthesis settings. Its [locked CPU project](emotivoice/pyproject.toml) uses Torch 2.10.0 and Transformers 4.57.6, matching the runtime these presets were auditioned with. Those auditions are kept outside this repository. The main generator runs this child project once for all EmotiVoice turns before loading GPU models. The manifest records the selected voice pins and the child runtime lock hash.

| Call speaker | Female profile |
| --- | --- |
| Planning A, handoff B, logistics A, scheduling A, design B, onboarding A | F5 female news voice |
| Localization A | EmotiVoice 1093 |
| Localization B | EmotiVoice 1012 |
| Localization C | EmotiVoice 1066 |

The three EmotiVoice profiles also pass the same English-word gate after level adjustment. Their native renders match the reference renders from the voice selection byte for byte. That selection audio is kept outside this repository.


The F5 voice passed a fixed three-turn Mandarin screen. Unprompted Whisper Large v3 at revision `49e6aa286ad60c14352c404340ded53710378a11`, forced to Chinese with temperature zero and previous-text conditioning disabled, must recover standalone `log` and `timeout` in their original turns. A second decode checks word timestamps against turn boundaries with a 0.2-second tolerance. Mandarin character agreement after OpenCC conversion must reach 65%. The selected voice reached 97.9%, and independent process launches produced identical WAV bytes. After building the collection below, run the same gate on its generated, levelled 16 kHz handoff turns. It writes a JSON report with input hashes, recognition text, turn checks and the verdict.

```bash
uv run --locked --project experiments/synthetic-call python \
  experiments/synthetic-call/check_voice.py "$OUT/handoff"
```

This screen covers intelligibility on the fixed script. Listening review determines naturalness and consistency.

### Historical checks

The earlier all-Qwen planning call had SHA-256 `6b7011c6057821e04fe1b3cd78659297218e83d0ed899496e769eb4992a25d48`. Its measured Whisper character error rate was 5.9%, and the earlier Sortformer review recovered 67 of 72 reference turns with seven of ten clips fully correct. Those results describe the earlier audio. Its source and reference files are preserved at commit `e208026`, which is in #32's PR history but not on `main`.

## Run

```bash
uv run --project experiments/synthetic-call experiments/synthetic-call/generate.py
```

From this folder, `uv run generate.py` is enough.

Further arguments set the script, the output folder and the seed (default 7). The first run downloads the pinned speech models, vocoder and reference archive.

## Seventeen-recording collection

[collection.py](collection.py) voices fourteen fictional calls with Audio8 and seed 7, then derives three controls. Since [decision 26](../../docs/decisions.md) (2026-11-30), each scripted call is voiced by `generate_audio8.py --picks reference/audio8-voice-picks.json` in a process of its own, so a call never depends on which call was voiced before it ([#102](https://github.com/pomodorozhong/meeting-recap/issues/102)). `--voices original` builds the collection with the voices of decisions 8 and 9 instead (Qwen, F5 and EmotiVoice through `generate.py`), against [its own hashes](reference/collection-sha256-original.json). Every result published on the collection before 2026-11-30 was made on that original collection; [the reruns on the Audio8 one](../../docs/experiments/2026-11-30-audio8-collection-reruns.md) are compared with them. The collection has seventeen main `call.wav` recordings, including fourteen scripted calls. Each folder contains `call.wav` (16 kHz mono PCM16), `transcript.json` (scripted text and turn times), `segments.json` (speaker intervals), and a manifest. The transcript is the intended script, not a listening judgment.

| Folder | Input |
| --- | --- |
| `script` | The existing three-speaker planning call, 73 turns |
| `handoff` | Two-speaker incident handoff, 12 turns |
| `logistics` | Four-speaker event planning call, 14 turns |
| `stocktake` | Single-speaker inventory update, six turns with an 18-second pause |
| `scheduling` | Two speakers, 12 turns. The final appointment is Friday at 10:00 with seven seats and copies, after explicit corrections |
| `design` | Three speakers, 15 turns. A five-minute cache replaces daily updates, backend ownership moves from B to C, and retention stays unresolved |
| `onboarding` | Four speakers, 16 turns. C and D join late, speak twice each, and A returns after a 12-second pause |
| `localization` | Three female speakers, 15 turns. Corrected error wording, rejected troubleshooting advice and an unresolved export check |
| `english-audit` | One speaker, 15 turns. Equipment counts, corrected quantities and measurements, a silent break, and an unresolved repair |
| `english-handoff` | Two speakers, 20 turns. Incident thresholds, rejected remedies, deadlines and a provisional test |
| `english-design` | Three speakers, 20 turns. Reversed export decision, reassignment, corrected deadlines and deferred retention |
| `english-tabletop` | Four speakers, 24 turns. Late arrival, corrected seat counts, delivery costs and accessibility measurements |
| `english-committee` | Three female speakers, 21 turns. Maintenance costs, booking hours, rejected work and pending fees |
| `english-training` | Two speakers, 22 turns. Checkbacks, corrected scan settings, spelled acronyms and return after silence |
| `handoff-channel` | Handoff with speaker B attenuated by 14 dB and seeded noise at −42 dBFS RMS; the reference timing stays fixed |
| `logistics-overlap` | The same logistics utterances with seven overlapping handoffs; both reference files move with the audio |
| `silence` | Twelve seconds of digital silence with empty text and speaker intervals |

A whole-call sanity decode of `onboarding` with the pinned Whisper Large v3 checkpoint, greedy Chinese decoding and previous-text conditioning disabled inserted unrelated text around the 12-second pause and omitted some following turns. The fixture preserves the scripted speech and exact pause for evaluating this failure. The intended transcript and speaker intervals come from generation.

From the repository root:

```bash
S=experiments/synthetic-call
OUT=$(mktemp -d)
uv run --locked --project "$S" python "$S/collection.py" "$OUT"
uv run --locked --project "$S" python "$S/collection.py" "$OUT" --check
uv run --locked --project "$S" python "$S/collection.py" "$OUT-original" --voices original
```

The first command builds missing recordings in staging directories and reuses matching completed ones. Both commands verify the WAV, transcript and speaker intervals against [the collection hashes](reference/collection-sha256.json). They also verify the fourteen source scripts and each manifest's provenance; elapsed synthesis time can vary. An existing file that differs is left intact and reported by name. Use a fresh output directory to rebuild it. `--check` reads existing files without loading TTS or generating audio.

The hashes describe seed 7 on the reference M2 Pro with the committed model revisions and uv lock: for the Audio8 collection, the picks file and each copied voice's reference audio, which `--picks` checks; for the original one, the female-reference hash and explicit F5 turn durations. `--record` writes the hash file for voices that have none yet, instead of checking against it; it refuses to replace one. Other hardware or MLX versions can produce different bytes. To generate a local variant with its own references, run `generate.py` directly as described above.

## English coverage and transcript regression checks

The six English scripts contain **2,947 scripted words** and produce **19.04 minutes** of audio on the reference machine. They span one through four speakers and use five voice profiles. Each sets `"language": "en"`. The generator selects English for Qwen and records that language in the manifest. The other scripts use the Mandarin default.

The coverage tests require at least six English scripts, 2,400 words, five voices and one/two/three/four-speaker cases. Every English-tagged turn must contain English speech without CJK characters.

| English voice | Calls |
| --- | --- |
| EmotiVoice 1093 | Audit A, design B, committee A |
| EmotiVoice 1012 | Handoff A, tabletop A, committee B |
| EmotiVoice 1066 | Design A, tabletop B, committee C, training A |
| Qwen Aiden | Handoff B, tabletop C |
| Qwen Ryan | Design C, tabletop D, training B |

[`score_transcripts.py`](score_transcripts.py) reads `RUNS/<call>/asr.json` for **every scripted call**. Each JSON contains either a top-level `text` string or `segments` with `text` strings. An optional `audio_sha256` must match the reference WAV. The tool also records each ASR file's hash.

English uses word error rate (WER), normalized with the pinned Transformers Whisper English normalizer for numbers and contractions. Mandarin uses character error rate (CER), after OpenCC conversion and removal of punctuation and spaces. Source calls are scored once each. The matched controls are evaluated separately with the existing tools.

[`score_recognizer.py`](score_recognizer.py) judges a new recognizer's run against the recognizer-candidate rule of #112 and #113: pooled error 10% below Turbo's in either language, word times that are present and in order, speaker agreement within 1 point of Turbo's when both are attached to the Audio8 reruns' saved Who segments, and peak memory under 9 GB. It needs `score_transcripts.py`'s report on the same run, and the pipeline's environment for its attach step.

[`transcribe_collection.py`](transcribe_collection.py) recreates the Whisper component baseline with model revision `49e6aa286ad60c14352c404340ded53710378a11`, forced language per script, temperature zero and previous-text conditioning disabled. It verifies the complete collection before loading Whisper, reuses reports with matching audio/script/model/settings provenance and refuses stale reports. Archive a stale report before intentionally decoding changed inputs again. `--word-timestamps` and `--temperature-fallback` each change one of its settings to the pipeline's; [`decoding_settings_run.sh`](decoding_settings_run.sh) runs the baseline, word timestamps alone and both, and scores each ([summary](../../docs/experiments/2026-12-18-whisper-decoding-settings.md)).

```bash
RUNS=$(mktemp -d)
uv run --locked --project "$S" python "$S/transcribe_collection.py" "$OUT" "$RUNS"
uv run --locked --project "$S" python "$S/score_transcripts.py" "$OUT" "$RUNS" \
  --output current-scores.json --baseline "$S/reference/transcript-baseline.json"
uv run --locked --project "$S" python "$S/score_transcripts.py" "$OUT" CANDIDATE_RUNS \
  --output candidate-scores.json --baseline "$S/reference/transcript-baseline.json"
```

The committed [component baseline](reference/transcript-baseline.json) records **1.88% English WER** (57 errors / 3,028 normalized words, six calls) and **9.27% Mandarin CER** (287 / 3,095 characters, eight calls), with per-call scores, exact input hashes, normalizer versions and recognizer settings. Normalized word counts differ from source word counts because contractions and numbers are expanded. These are recognizer component results; for the full pipeline on this collection, see [the comparison below](#compare-the-pipeline-on-this-collection). The English training checkback was rewritten after the first screen found garbled speech, then regenerated and checked again. Its final whole-call WER is 2.09%.

The report has separate English and Mandarin groups. Comparison exits with an error if either group's error rate increases, so improvement in Mandarin cannot conceal an English regression. Missing run files, mismatched reference hashes or changed normalization also fail. `--maximum-regression` sets an allowed absolute rate increase per language, with zero as the default. Reports use distinct output paths to protect the baseline and source data.

## Compare the pipeline on this collection

[`audio8_rerun.sh`](audio8_rerun.sh) `FIXTURES OUT` reruns this comparison and every other experiment published on the collection on its Audio8 voices, one after another, up to the hand grading ([summary](../../docs/experiments/2026-11-30-audio8-collection-reruns.md)).

One run compares the pipeline's options on all 17 recordings. [`collection_setup.sh`](collection_setup.sh) prepares what it needs, and [`collection_run.sh`](collection_run.sh) runs it up to the hand grading:

| Step | What it runs | Question it serves |
| --- | --- | --- |
| `decode` | Full Whisper, Turbo and Breeze on every recording | Recognizers and language |
| `recaps` | Full pipeline, Turbo + Who, and exact turns on two calls | Recap facts |
| `diarize` | Sortformer and Who on every recording, Community-1 and LS-EEND on three | Diarizers |
| `split` | The three recognizers on recordings with a five-second digital pause | Digital silence |
| `turns` | The review skill's known-turn evaluation of each attachment method | Attachment |
| `replays` | The pause option and per-segment lines through the pipeline's commands | Digital silence and citations |
| `scores` | [`collection_scores.py`](collection_scores.py), which needs every step's outputs | All of them |

Each finished step writes `RESULTS/<step>.done`, and `collection_run.sh FIXTURES RESULTS --resume` continues a folder from its first step without one. A step that stopped partway keeps its finished units (a model's transcript of a call or span, a diarizer's output, a recap cell, a call's turn evaluation) and redoes the unfinished ones from the start. Each step reads earlier steps' outputs, so run them in the order shown. A step started on a `RESULTS` folder that lacks an input stops before running any model, and the message names the missing file and the step that writes it. `decode` is the exception: it creates `RESULTS`, so it needs a path that doesn't exist yet.

| Step | Needs from earlier steps |
| --- | --- |
| `recaps` | `decode` input digests (`input.sha256`) |
| `diarize`, `split` | `decode` input digests and converted audio |
| `turns` | `decode` full Whisper and Breeze outputs; `diarize` Who and Sortformer outputs and weight digests |
| `replays` | `recaps` Turbo + Who run on the onboarding and English audit calls; `decode` Turbo output and audio and `diarize` Who output for English training |
| `scores` | every step above |

The `decode` outputs are shared: attachment scoring and the split comparison reuse them, which saves about 22 minutes of a roughly 76-minute total. The [experiments index](../../docs/experiments/README.md) lists one summary per question, and each names the steps it relies on. They all cite one measurements file, [`2026-11-02-synthetic-collection-results.json`](../../docs/experiments/2026-11-02-synthetic-collection-results.json).

### Rerun on a new folder (2026-11-06)

`collection_run.sh` ran from `decode` to `scores` on a new `RESULTS` folder, with exit status 0, in about 66 minutes. That is longer than the roughly 54 minutes of timed steps because it includes `turns` and `replays`. The scorer then recalculated the measurements, and a second `--step scores` on the same folder wrote a byte-identical file. Compared with the [committed measurements](../../docs/experiments/2026-11-02-synthetic-collection-results.json), 410 values differ:

| Kind | Values that differ | What it means |
| --- | --- | --- |
| Timings | 144 | Expected on any rerun. |
| Peak memory | 148 | The same models used slightly different peak memory, by a few percent in the cases checked. |
| Output file digests | 97 | Most digests differ only because each output file records its own run time. After removing that field, the Turbo, full Whisper (except one call), Breeze and Who outputs hold the same content. The Sortformer outputs have the same speech spans, listed in a different order with different anonymous labels. One full Whisper output (English design) differs in a few word times and one word. The text of all six recap summaries (three settings on each of two calls) is byte-identical to the original run. |
| Scores | 21 | Four kinds, below. |

The 21 score values that moved:

- **Full Whisper forced to Mandarin on English recordings** (a check of what happens with the wrong language): on the English committee call it produced 13 normalized units instead of 204, and 486 edits instead of 328. On English tabletop it produced 49 units instead of 37, with the edit count unchanged. Wrong-language output is unstable between runs, so these values shouldn't be compared across runs.
- **Community-1 with the speaker count given** (a diarization setting): on onboarding it found 4 speakers instead of 3 and its error rate rose from 0.51 to 0.57. On English tabletop its error rate rose from 0.26 to 0.40. The cause was not investigated.
- **Speaker-label agreement at word times** (how many script characters get the right speaker): on English design, the rerun's full Whisper text differed by one word, so full Whisper + Sortformer agreed on 2,378 of 2,396 characters instead of 2,377 of 2,395, and full Whisper + Who on 2,396 of 2,396 instead of 2,395 of 2,395. On logistics overlap, with the same text, full Whisper + Sortformer agreed on 161 characters instead of 158, and Turbo + Sortformer on 158 instead of 156 at word times and 136 instead of 135 in the delivered transcript. The Sortformer differences are one to three characters, and their cause was not investigated.
- **Line-end attachment with full Whisper + Sortformer on English tabletop:** 22 of 24 turns recovered instead of 24, and 4 of 6 whole clips instead of 5. Over the 14 independent scripts that moves the line-end total from 252 to 250 turns of 270 and from 40 to 39 whole clips of 61. The cause was not investigated, and the Sortformer output on that call has the same speech spans in a different order with different anonymous labels.

The scorer's `replays` figures (pause option and transcript lines) also matched on this folder, except the pause option's wall time: 30.04 s instead of 21.45 s.

The recognizers' error counts, the digital-silence split comparison, the Who diarization scores and the recap checks are unchanged. Word and segment attachment are unchanged. The Sortformer rows above are the only attachment or speaker-label results that moved.

Rules that apply to every step:

- Fixtures must pass `collection.py --check`. Outputs stay outside Git, and failed cells are kept.
- A recap cell whose model reply holds no readable JSON is a result: `recaps` keeps its folder, records the pipeline's error in `<case>/<arm>.failed.json` and goes on, and `scores` reports the cell as failed with no checks. It scores zero on its call. Any other failure, such as speech recognition crashing, a missing model or an empty transcript, stops the step, so a setup problem is never scored as a recap. `collection_recap_pairs.py` follows the same rule. A rerun keeps a finished or recorded cell; move both aside to run it again. The `silence` control must still finish.
- One inference process at a time, on one M2 Pro with 16 GB. No caching a model across timed invocations.
- No tuning on the scored scripts. Generated text, timestamps and identities are known intended references, not listener judgments.

These runners live here, not in their own experiment folder, because they import `collection.py` and nothing imports across experiment folders. They reach the pipeline and MLX runners only through their commands.

## Use with the review skill

Keep the dataset outside the checkout (the skill refuses one inside it). From the repository root, with `DATASET` set to a new folder:

```bash
SKILL=.agents/skills/meeting-experiment-review/scripts
python3 $SKILL/dataset.py init "$DATASET"
DURATION=$(python3 -c 'import json; print(json.load(open("experiments/synthetic-call/out/script/manifest.json"))["duration_seconds"])')
python3 $SKILL/dataset.py add-recording "$DATASET" --id synthetic --audio experiments/synthetic-call/out/script/call.wav --duration "$DURATION"
python3 $SKILL/review.py known "$DATASET" --recording synthetic --segments experiments/synthetic-call/reference/segments.json --id truth
```

Then run a diarization runner from [docs/runners.md](../../docs/runners.md) on `call.wav`, register its `segments` with `dataset.py add-run`, and score it with `evaluate.py --reference truth`. `review.py known` cuts the generated call into review clips using the current speaker intervals.

## Score a run

Two scorers compare a run on `call.wav` with the call's ground truth, so any pipeline or experiment can be measured the same way. Run them from the repository root through this folder's uv project. Its locked environment generates the current call. Earlier model scores use the earlier reference snapshot and audio hash.

### Who spoke when

```bash
uv run --project experiments/synthetic-call experiments/synthetic-call/score_speakers.py \
  --asr asr.json --segments segments.json --turns turns.json --audio experiments/synthetic-call/out/script/call.wav
```

**Inputs:**
- `--asr`: WhisperKit-shaped JSON with word timestamps.
- `--segments`: the run's diarization, in the `segments` format of [docs/runners.md](../../docs/runners.md).
- `--turns` (optional): the attached transcript, `[{"speaker_id", "text"}]` in spoken order.
- `--audio`, or `--audio-sha256` instead: the run's audio. It must be the call `reference/manifest.json` describes, or the scorer refuses.

**What it reports**, over characters and with the best label mapping (two labels may map to one speaker):
- **Diarization agreement:** each Whisper word is labelled at its own time by the run and by the known turns, so ASR timing errors don't count.
- **Transcript agreement**, with `--turns`: the turns are aligned to the script's text after OpenCC `t2s`, with punctuation and spaces dropped, so a word placed in the wrong turn counts as an error.

### Recap

```bash
python3 experiments/synthetic-call/score_recap.py RUN_DIR MATCHES.json
```

[`reference/recap-key.json`](reference/recap-key.json) lists 24 items a correct recap of this call holds:
- 10 decisions;
- 11 action items, with owners and deadlines, or null when the call states none;
- 2 proposals;
- 1 open question.

It also lists 7 questions the call answers, which a recap must not list as open. Each item gives its script turns and the recap sections where it counts. The key's wording is English, but no scorer compares wording: a person matches recap items to key ids by hand. For judging a Chinese recap, [`reference/recap-key.zh-TW.json`](reference/recap-key.zh-TW.json) gives each id's wording in Traditional Chinese, in the call's own terms. `recap-key.json` stays the key, and only it is read.

**Inputs:**
- `RUN_DIR`: holds the recap's `summary.json`, whose `notes` has the sections `topics`, `decisions`, `action_items`, `proposals` and `open_questions`. It also holds the `transcript.md` it was made from, plus an optional `names.json`. `score_recap.py` describes each one.
- `MATCHES.json`: a hand verdict for every recap item (correct, misplaced, wrong or duplicate) and the key items it states.

**What it reports:**
- key items found, and placed in an accepted section;
- whether the cited timestamps cover each item's script turns;
- recap items by verdict;
- action owners right;
- deadlines right.

**Where the key came from:** it was written from the script on 2026-11-01 for the [recap accuracy check](https://github.com/pomodorozhong/meeting-recap/issues/28) and frozen before any recap was scored. Two answered questions (X6, X7) were added after the first recap was read. Its SHA-256 is `4ef8c91b657d56528bf76b74d8301eb4e11f426636322a8867807a473ecac2e1`. Change it only with a note here, because scores made with different keys can't be compared.

### Tests

```bash
uv run --project experiments/synthetic-call python -m unittest discover -s tests/synthetic_call -t tests/synthetic_call
```

## LFM3 voices for comparison

[`generate_lfm3.py`](generate_lfm3.py) speaks the fourteen existing collection scripts again with [LFM3-Audio-2B](https://huggingface.co/LiquidAI/LFM3-Audio-2B), so its voices can be compared with the F5, Qwen and EmotiVoice ones the collection uses. Only the voices change: the scripts, turn order, gaps, levelling and mixing are the same as in `generate.py`. It is a comparison aid, not a new voice for the collection: the collection, its hashes and every published result still use the old voices.

```bash
S=experiments/synthetic-call
uv run --locked --project "$S" python "$S/generate_lfm3.py" "$S/out/lfm3"
uv run --locked --project "$S" python "$S/generate_lfm3.py" "$S/out/lfm3" handoff scheduling
```

Each call gets a folder under the output folder in the same layout as above, plus `lfm3-report.json` with each turn's prompt, length, stop reason and time. Finished folders are skipped. The model runs in the locked [`experiments/lfm3-audio`](../lfm3-audio/) project, shared with the LFM3 transcription runner, because MLX-VLM needs a newer `mlx-audio` than this project pins. [`tts_pins.json`](../lfm3-audio/tts_pins.json) records the model revision, prompt, sampling settings and the old-voice mapping.

LFM3 has no named voices: its TTS prompt is `Perform TTS in <language> using a <female|male> voice.` So each speaker gets the gender of their old voice, Mandarin scripts use `Chinese` and English scripts use `American English`. **Speakers of the same gender in one call share one voice prompt**, so they may sound alike; this affects every call with two speakers of the same gender, namely `script`, `design`, `logistics`, `onboarding`, `localization`, `english-design`, `english-committee` and `english-tabletop`. Sampling uses the model card's speech settings with the turn's seed (seed + turn index), and a repeat run of `handoff` gave the same WAV bytes.

[`lfm3_voice_run.sh`](lfm3_voice_run.sh) `OUT` reruns the whole test in [its summary](../../docs/experiments/2026-11-27-lfm3-tts-synthetic.md): it voices the fourteen scripts and runs the English-word gate on `handoff`.

**Rejected as a collection voice on 2026-11-27.** It failed the English-word gate on the handoff call and sounded poor in an informal listen; see [the summary](../../docs/experiments/2026-11-27-lfm3-tts-synthetic.md). The generator stays so a later LFM release can be compared on the same scripts with one command.

## Audio8 voices for comparison

[`generate_audio8.py`](generate_audio8.py) speaks the fourteen collection scripts again with [Audio8-TTS-Realistic-0.6B](https://huggingface.co/mlx-community/Audio8-TTS-Realistic-0.6b-bf16), the same way `generate_lfm3.py` does: only the voices change, and the scripts, turn order, gaps, levelling and mixing are the same as in `generate.py`. It began as a comparison aid; since decision 26 it voices the collection, through `--picks` (see [the collection](#seventeen-recording-collection)).

```bash
S=experiments/synthetic-call
uv run --locked --project "$S" python "$S/generate_audio8.py" "$S/out/audio8" --simplified
uv run --locked --project "$S" python "$S/generate_audio8.py" "$S/out/audio8" handoff --simplified
```

Audio8 has one default voice and clones any other voice from a reference clip and its exact transcript. So each old voice is cloned from a fixed sentence spoken by that voice's own engine (Qwen or EmotiVoice), once per voice and language, kept in `OUT/references/` with a `.json` of the text, seed and engine each was spoken from, and spoken again when those change; the F5 voice is cloned from its pinned reference clip. Same-gender speakers keep distinct voices because their references differ. `--simplified` converts Mandarin turns to Simplified characters with OpenCC t2s before speaking, as the F5 voice's frontend does; without it, Audio8 read the Traditional script poorly. Each call folder also gets `audio8-report.json` with each turn's voice, length, frame count, whether it hit the token limit, and the peak memory. The model runs in this project's locked `mlx-audio`; [`reference/audio8-voice.json`](reference/audio8-voice.json) records its revision, the reference sentences and the sampling settings. A repeat run of `handoff` gave the same WAV bytes. A call already in `OUT` is skipped only if it was made with the same `--seed`, text options and `--copy` voices; otherwise the run stops, so use a new `OUT` for each seed. `--copy f5-news-female=vivian` copies a collection voice from another Qwen or EmotiVoice voice's reference instead of its own.

### Text Audio8 reads badly

Audio8 garbles some Mandarin text that the collection's other voices read well. Five causes are known. Four have an option that changes only the text Audio8 is given, never the script or its timed references; the fifth, 帐号, is avoided in the script's own text:

- **Traditional characters.** Spoken from the scripts' Traditional text, Audio8's Mandarin was garbled. `--simplified` converts it with OpenCC t2s first. Found in [the Audio8 test](../../docs/experiments/2026-11-28-audio8-tts-synthetic.md#changes-to-the-plan).
- **An English word glued to full-width punctuation.** In `handoff` turn 10, 等一下，timeout 的原因…, Audio8 never said `timeout` clearly: Whisper heard it in 0 of 15 clips (three voices, five sampling seeds), and this failed the English-word gate for every voice tried. With a space after the comma, 等一下， timeout…, it was heard in 13 of 15. `--space-latin` puts a space between any of `，。！？、；：（）「」『』` and an English letter right after it (`LATIN_AFTER_PUNCTUATION` in `generate_audio8.py`). [`audio8_comma_check.py`](audio8_comma_check.py) reruns the comparison; results are in [the seed-voice summary](../../docs/experiments/2026-11-29-audio8-seed-voices.md#changes-to-the-plan).
- **A Chinese word right after a spaced English word.** In the new scripts, every F5 candidate said the word after an English one wrong (Mia 考了 as 扣了, sprint 原本 as 玩本, dark mode 移到 as 已到). With no space between them (这个sprint原本), Whisper heard the word in 27 of 27 clips (three lines, vivian, serena and serena-phone, three seeds each), against 7 of 27 as written, and still heard every English word; half-width punctuation did not help (4 of 27). `--glue-latin` drops that space and keeps the one after full-width punctuation. Tested with that exact text on six lines (the three above, and API 原本, API 改給, switch 到了 found in the scores), the word after the English one was heard in 54 of 54 clips, against 18 of 54 as written, and every English word was still heard (162 of 162). [`audio8_boundary_check.py`](audio8_boundary_check.py) reruns the comparison (`--form "as written" --form "glue latin"` for this one).
- **帐号.** Audio8 says 帐号 as 账告 in every voice and seed, but says 账号, 帐户 and 账户 right (18 of 18 clips each), so the new scripts write 賬號.
- **The particle 著.** OpenCC's t2s keeps 著, since it is also the Simplified character for *zhù* (著名, 显著), so 留著 reached Audio8 as 留著 rather than 留着. `--zhe` writes it 着 outside *zhù* words (`ZHE` in `generate_audio8.py`).

**Writing new scripts: Taiwan words are fine.** A Taiwan-only word (推播, 教育訓練, 筆電, 印表機, 坪數, 業者) can stay in a script as long as Audio8 says it right; change a word only when listening finds Audio8 mispronouncing it, as with 帐号. Whisper writes the mainland word for some of them (网络 for 网路), and `check_voice_turns.py` counts that as an error, but it is a spelling difference between the script and Whisper, not a voice fault; judge such lines by ear. The new scripts' earlier swaps to mainland words (网络, 内存, 屏幕 and others) were made before this rule and stay.

Not yet known: whether the reverse order, an English word followed straight by full-width punctuation (`log，`, `API。`), causes the same problem. It occurs more than 25 times in the scripts, and `--space-latin` leaves it alone. When a new line garbles an English term, look first at what touches the term on either side. To list every place in the scripts where full-width punctuation touches an English letter:

```bash
grep -noP "[，。！？、；：（）「」『』][A-Za-z]\S{0,12}|\S{0,12}[A-Za-z][，。！？、；：（）「」『』]" "$S"/scripts/*.json "$S"/script.json
```

[`check_voice_turns.py`](check_voice_turns.py) scores any folder of generated calls voice by voice: it decodes every scripted turn on its own with the gate's Whisper settings and reports, per voice, the English terms heard in Mandarin turns and the Mandarin and English error rates, in `voice-turns.json`. Its term match allows a space or hyphen inside a term ("Time Out" counts as `timeout`), which the gate does not, so its counts are not the gate's verdict. Before comparing Mandarin it reads digits as Chinese numerals (also 27,900 and 90%), reads a number cut short in full (六百二 as 六百二十), and treats 两 as 二, 啰 as 喽 and 泄露 as 泄漏, since the scripts and Whisper spell the same speech differently there (20分钟 for 二十分鐘); punctuation is dropped. `--context TURNS` prompts Whisper with the script's text of up to that many turns before each one (never the turn itself), so a short line isn't misheard for want of context; `--rescore REPORT` scores a saved report again without Whisper. Run it on the collection and on a re-voiced copy to compare them.

```bash
uv run --locked --project "$S" python "$S/check_voice_turns.py" "$S/out/audio8"
```

[`audio8_voice_run.sh`](audio8_voice_run.sh) `OUT COLLECTION LFM3` reruns the whole test in [its summary](../../docs/experiments/2026-11-28-audio8-tts-synthetic.md): every version of `handoff` it reports with the gate on each, all fourteen calls with seed 7, and the turn-by-turn scoring of Audio8, the collection and the LFM3 folder.

**Not adopted on 2026-11-28, but promising.** The project owner judged it the most natural voice tried, but its copy of the F5 voice failed the English-word gate on the handoff call with three seeds; see [the summary](../../docs/experiments/2026-11-28-audio8-tts-synthetic.md).

**Voices chosen on 2026-11-30 ([decision 24](../../docs/decisions.md)).** Seed-made voices sounded alike, so the F5 speaker is copied per script from Qwen's `vivian` or `serena`, as pinned in [`reference/audio8-voice-picks.json`](reference/audio8-voice-picks.json), with `--simplified --space-latin --zhe`. [`audio8_seed_run.sh`](audio8_seed_run.sh) `OUT COLLECTION` reruns that search; `generate_audio8.py OUT --picks reference/audio8-voice-picks.json` voices each script with its pick, checking each copied voice's reference audio against the hash the file pins; [its summary](../../docs/experiments/2026-11-29-audio8-seed-voices.md) has the results. Its tools: [`audition_audio8_seeds.py`](audition_audio8_seeds.py) speaks Audio8's own voice on several seeds; `generate_audio8.py --copy f5-news-female=vivian` copies a voice from another voice's sample, `--sample VOICE=NAME` speaks that sample from a text in [`reference/audio8-samples.json`](reference/audio8-samples.json), and `--only-voice VOICE --reuse FOLDER` voices one voice's lines and copies the rest; `compare_voices.py --only-voice VOICE` keeps one voice's lines on the page and marks each version's Mandarin errors from its turn report, and `--per-script` totals those errors per call and lists the lowest and the ties.

## Listen to voices side by side

[`compare_voices.py`](compare_voices.py) builds a local web page for listening to two or more voice versions of the collection calls, such as the current collection against a re-voiced copy from `generate_lfm3.py`. Give the current collection first:

```bash
S=experiments/synthetic-call
uv run --locked --project "$S" python "$S/compare_voices.py" "$S/out/compare" current="$COLLECTION" lfm3="$S/out/lfm3"
python3 -m http.server 5207 --bind 127.0.0.1 --directory "$S/out/compare"
```

Then open `http://127.0.0.1:5207`. The page plays each whole call in every version, and each scripted turn with one button per version, so the same sentence can be heard in each voice straight after another. On `handoff` it highlights the turns the English-word gate checks. A blind mode hides the version names and shuffles them per call, and a notes box per call is kept in the browser, with a button that copies all notes. The audio is linked from the version folders, not copied, and building again replaces the earlier page. The [`comparing-voices`](../../.claude/skills/comparing-voices/SKILL.md) skill runs this for an agent, including where to find the current collection and what to do with the notes.

## Model count and disk space

Generating the complete collection uses **three TTS systems**: Qwen3-TTS, F5-TTS and EmotiVoice. Including the separately downloaded Vocos and SimBERT supporting models, this is **five model packages using about 6.58 GB on disk**. The seven voice profiles share these weights; selecting another preset does not require another model download.

The following sizes were measured from the pinned cached files on the reference Mac on **2026-11-02**. They count allocated disk space with cache symlinks resolved and each underlying file counted once. Units are decimal: 1 GB = 1,000,000,000 bytes and 1 MB = 1,000,000 bytes. Filesystem allocation and rounding can change the reported sizes slightly.

| Model package | Role | Disk space |
| --- | --- | ---: |
| Qwen3-TTS 1.7B BF16, including its speech tokenizer | Aiden, Ryan and Dylan voice presets | 4.52 GB |
| F5-TTS v1, 4-bit | Female news voice | 232 MB |
| Vocos | F5 vocoder | 54 MB |
| EmotiVoice checkpoints | Female presets 1093, 1012 and 1066 | 1.39 GB |
| SimBERT | EmotiVoice text/style encoder | 386 MB |
| **Generation total** | **Five model packages** | **6.58 GB** |
| Whisper Large v3 MLX | Voice checks and transcript baseline | 3.08 GB |
| **Generation and verification total** | **Six model packages** | **9.66 GB** |

The pinned reference WAV, EmotiVoice source and NLTK frontend resources add roughly **29 MB**. These figures exclude Python environments, generated audio, other cached revisions and models tried during voice selection. The revisions and file hashes for the generation models are recorded below, in [`reference/f5-voice.json`](reference/f5-voice.json) and [`emotivoice/pins.json`](emotivoice/pins.json). The verification model is pinned in [`transcribe_collection.py`](transcribe_collection.py) and [`check_voice.py`](check_voice.py).

## Pins and licenses

| Part | Pin | License |
| --- | --- | --- |
| [mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16), MLX port of [Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) | `52f4770fd9726457eae3d3b6aa92047a25a10776` | Apache-2.0 |
| [F5-TTS MLX v1 4-bit](https://huggingface.co/lucasnewman/f5-tts-mlx), converted from [SWivid/F5-TTS](https://huggingface.co/SWivid/F5-TTS) | `2d719cadec8fd3887c8599475a5f65924d523654`, used files SHA-256 pinned | Original pretrained weights CC-BY-NC-4.0, MLX runtime code MIT |
| [Vocos MLX](https://huggingface.co/lucasnewman/vocos-mel-24khz) | `ee89d00fac94b61e1235e0869f3e8d49711b7484`, used files SHA-256 pinned | MIT |
| [EmotiVoice](https://github.com/netease-youdao/EmotiVoice) source and [published weights](https://huggingface.co/FPVG/EmotiVoice-pretrained-models) | Source `59f0f36de4db12825f4705dd4e0780d79dd6bb01`, weights `25c5d915525d8f661ad10a13c2b8e958b45a3d8a`, source and artifact SHA-256 pinned | Apache-2.0 upstream |
| [SimBERT encoder mirror](https://huggingface.co/WangZeJun/simbert-base-chinese) | `8096d1f9a7f7c2d9dbd7974511c4bc4a1755932b`, all used files SHA-256 pinned | Apache-2.0 upstream SimBERT and bert4vec |
| NLTK phoneme frontend resources | Immutable NLTK data revision and ZIP/extracted-file SHA-256 in `emotivoice/pins.json` | Resource metadata retained in pinned archives |
| Published female reference in [ZipVoice demo archive](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/sherpa-onnx-zipvoice-distill-int8-zh-en-emilia.tar.bz2) | Archive and exact reference WAV SHA-256 in `f5-voice.json` | Reference-specific redistribution terms are unstated in that archive |
| [LiquidAI/LFM3-Audio-2B-MLX-bf16](https://huggingface.co/LiquidAI/LFM3-Audio-2B-MLX-bf16), MLX port of [LiquidAI/LFM3-Audio-2B](https://huggingface.co/LiquidAI/LFM3-Audio-2B), used by `generate_lfm3.py` and the [LFM3 transcription runner](../lfm3-audio/run.py) | `452469a1afe66dd4932d0e9237603229fa606c0d` | `lfm1.0` (see the model's LICENSE file) |
| [mlx-community/Audio8-TTS-Realistic-0.6b-bf16](https://huggingface.co/mlx-community/Audio8-TTS-Realistic-0.6b-bf16), MLX port of [Edge0/Audio8-TTS-Realistic-Air](https://huggingface.co/Edge0/Audio8-TTS-Realistic-Air) (first published as Audio8-TTS-Realistic-0.6b), used by `generate_audio8.py` | `f2addfde1a6196399bf23330dfd66c47b2fe10ea` | Apache-2.0 |

Dependencies are declared in [`pyproject.toml`](pyproject.toml) and every package is pinned in [`uv.lock`](uv.lock); `uv run` uses both when it runs in this folder or with `--project`. The root environment and isolated EmotiVoice environment each have a committed lock. Check both with `uv lock --check --project experiments/synthetic-call` and `uv lock --check --project experiments/synthetic-call/emotivoice`. The LFM3 comparison uses the lock in `experiments/lfm3-audio`, checked with `uv lock --check --project experiments/lfm3-audio`. The generator prepares the locked child environment automatically when an EmotiVoice speaker is present.

## Input profile for comparable real recordings

To rerun an experiment on another real call instead, the recording should match the one the experiments used: an online call with three people, Taiwanese Mandarin with English terms mixed in, all voices mixed into one mono track, 20–65 minutes, converted to 16 kHz mono WAV. Note any difference (more people, people sharing a room, separate tracks) in the experiment's summary, since Sortformer's results are known only for this profile.

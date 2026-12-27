# whisper-sortformer pipeline

The first end-to-end pipeline for a saved recording ([#28](https://github.com/pomodorozhong/meeting-recap/issues/28)): audio → Whisper Large v3 Turbo Q4 (Mandarin by default, word timestamps) and Who → speaker labels attached per word → an editable speaker mapping → a Traditional Chinese Markdown transcript → a local recap of topics, decisions, action items, proposals and open questions, each with transcript timestamps.

It assembles the baseline from [decision 1](../../../docs/decisions.md) without further model comparison. It is made for an online call with two or three speakers in Mandarin with English terms. Everything runs locally on an M2 Pro with 16 GB of memory.

```mermaid
sequenceDiagram
    actor U as User
    participant R as recap.py
    participant F as ffmpeg
    participant A as asr_stage.py (Whisper, MLX)
    participant D as fluidaudiocli / who-diarize (Swift)
    participant S as summary_stage.py (MiniCPM5 2B, MLX)
    participant O as OUT folder

    U->>R: run AUDIO OUT [--diarizer sortformer]
    R->>O: run.json (input SHA-256, code commit, models)
    R->>F: convert AUDIO
    F->>O: audio.wav (16 kHz mono)
    R->>A: start process
    O-->>A: audio.wav
    A->>O: asr.json (text, word timestamps)
    R->>D: start process
    O-->>D: audio.wav
    D->>O: sortformer.raw.json or who.raw.json
    O-->>R: raw diarizer output
    R->>O: diarization.json (speaker segments)
    O-->>R: asr.json + diarization.json
    Note over R: attach: each word gets the label it overlaps most
    R->>O: turns.json, speakers.json (Speaker A/B/C)
    O-->>R: turns.json + speakers.json
    Note over R: apply names, OpenCC s2tw
    R->>O: transcript.md, .summary-input.json
    R->>S: start process
    O-->>S: .summary-input.json (named transcript lines)
    S->>O: summary.json (raw replies)
    O-->>R: summary.json
    Note over R: parse notes, keep only real timestamps
    R->>O: summary.json (+ notes, checks), summary.md
    Note over R,O: after every stage, R updates stages.json (status, time, memory) and logs/

    U->>O: edit speakers.json (rename or merge labels)
    U->>R: render OUT
    O-->>R: turns.json + speakers.json
    R->>O: transcript.md
    U->>R: summarize OUT --replace
    R->>S: start process with the new names
    S->>O: summary.json, summary.md
```

`recap.py` drives every stage, and the stages pass data only through files in the output folder. Each model (Whisper, the diarizer, the recap model) runs in its own process, one at a time, so only one model is in memory at once. `--resume` continues from the first stage that `stages.json` doesn't record as completed. Editing `speakers.json` and running `render` or `summarize --replace` rebuilds the transcript or recap from saved files, without rerunning ASR or diarization.

## Setup (once, needs the network)

From the repository root:

```bash
cd experiments/pipelines/whisper-sortformer
swift build -c release --product fluidaudiocli
swift build -c release --product who-diarize
cd -
uv run --project experiments/pipelines/whisper-sortformer experiments/pipelines/whisper-sortformer/recap.py setup
```

- `swift build` takes about two and a half minutes. It builds FluidAudio's `fluidaudiocli` and Who's `who-diarize` at the pinned revisions into this folder's `.build/`.
- `setup` downloads the pinned Hugging Face snapshots (Turbo Q4 by default, or `--asr all` for every recognizer; MiniCPM5 2B, about 1.3 GB) to the Hugging Face cache. It also runs Sortformer once on generated silence, so FluidAudio downloads its models to `~/Library/Application Support/FluidAudio/Models`, and downloads Who's int8 weights (44 MB) to `~/Library/Application Support/meeting-recap/who`, or to `$WHO_MODELS` if set. The old `--who` flag is still accepted and changes nothing.
- `ffmpeg` and `ffprobe` must be on `PATH` (`brew install ffmpeg`).
- **Cache cleanup:** a download by commit hash writes no ref (only a branch or tag name gets one, such as `refs/main`), so `hf cache prune` counts the snapshot as detached and deletes it ([#138](https://github.com/pomodorozhong/meeting-recap/issues/138)). `setup` and every run write `refs/meeting-recap-<first 12 characters of the commit>` beside each pinned snapshot, so prune keeps it and `hf cache ls` shows the ref. `hf cache rm` still removes a model on purpose, ref and all. For snapshots cached before this, and for the ones other experiments download with `snapshot_download` themselves, run `keep_models.py` once. It marks each cached snapshot whose commit hash appears in a file git tracks under `experiments/`, and downloads nothing:

  ```bash
  uv run --project experiments/pipelines/whisper-sortformer experiments/pipelines/whisper-sortformer/keep_models.py
  ```
- **Weight digests:** FluidAudio fetches Sortformer's weights from its model repo's `main` branch, not a fixed revision. So `setup` hashes every downloaded diarizer file and refuses weights whose SHA-256 differs from `pins.py`. If it refuses after a fresh download, the upstream weights changed and the baseline below no longer applies to them.

## Run (offline)

```bash
uv run --project experiments/pipelines/whisper-sortformer experiments/pipelines/whisper-sortformer/recap.py run recording.m4a ~/meeting-notes/2026-11-01-call
```

- **Input:** any file ffmpeg reads. Use `--language en` for an English recording; the default `zh` is for Mandarin, including calls with English terms. This selects the spoken language for ASR; the recap prompt still requests Traditional Chinese. A resumed run must use its original language.
- **Language check:** a wrong `--language` gives a translated or nearly empty transcript with no error, so after the transcript is written the stage has the recognizer name the language of up to five 30-second windows of speech (outside long digital pauses). If most of them name the other language, `run` prints a warning, and `asr.json` (`language_check`) and `stages.json` (`language_warning`) record it. The check never changes the transcript or fails the stage. Its test on the synthetic collections is [its summary](../../../docs/experiments/2026-12-18-language-check.md) (#53).
- **Output folder:** must be new or empty, and outside this Git checkout. An existing run is never replaced.
- **Offline:** both Python model stages run with `HF_HUB_OFFLINE=1`, so they fail rather than download a different revision. Who and Sortformer load their cached weights. Before any stage runs, `run` checks the chosen diarizer's weights against their pinned SHA-256 (about 0.2 s), and refuses on a mismatch.
- **Qwen3-ASR:** `--asr qwen3-asr-0.6b` transcribes with Qwen3-ASR 0.6B and its forced aligner (`mlx-qwen3-asr`), with the `--language` declared rather than detected, and writes the same `asr.json` shape as Whisper. The aligner drops punctuation, so each chunk's punctuation goes back on the word before it (or on a word the aligner spelled differently, when the mark follows the text that word stands for), and a mark inside a word ("twenty-four", "don't") stays in it; a Latin word gets Whisper's leading space only where the recognizer's text has one. The run records the aligner's revision and refuses a resume with another; a chunk the aligner gives no words stays as one word over the chunk, marked `"aligned": false`, and a result with text but no chunks becomes one such chunk over the recording. It passed its own test on the Audio8 calls (#113, #125); step 2 of the recap setup search times it (#136). `--split-digital-pauses` stays full Whisper only.
- **Recognizer:** Turbo Q4 by default ([decision 28](../../../docs/decisions.md)): it stays under 5 GB with MLX's cache capped (4.41 GB on a 79-minute call), where full Whisper took 5.7 to 6.6 GB. The stage computes Whisper's log-Mel spectrogram five minutes at a time (`asr_stage.log_mel_blocks`), bit for bit the one `mlx-whisper` computes for the whole recording at once, which grew with the call's length and put Turbo at 6.06 to 6.93 GB on calls of 117 to 154 minutes. On the 154-minute call the stage's peak fell from 6.93 to 1.98 GB. Turbo's transcript of that call isn't the same from run to run either way (two runs with the library's spectrogram were 97.9% alike, and the blocked run was 97.5% and 98.8% like them), while three runs on a 16-minute call were identical. `--asr large-v3` uses full Whisper; cache it first with `setup --asr large-v3` or `setup --asr all`. The run records the exact ASR revision and rejects a resume with a different model.
- **Long digital pauses:** `--split-digital-pauses` decodes speech spans separately with full Whisper when at least five seconds of samples are exactly zero. It keeps 250 ms of context at each cut and restores the source timestamps. This option targets digital edits and mutes; ordinary room noise does not trigger it. `run` refuses it with `--asr turbo-q4`: on the Audio8 collection Turbo invented a different fragment at the stretch before a digital pause, and the split raised its Mandarin error ([decision 27](../../../docs/decisions.md)).
- **Record a call:** `record RECORDING OUT` runs [the recorder](../../capture/README.md) into the new folder RECORDING (`--app` and `--mic` as there) until you press Ctrl-C, mixes `system.m4a` and `mic.m4a` into `RECORDING/mixed.wav` (16 kHz mono, 32-bit float, not normalized; the ASR stage reads it as 16-bit, so a sum above full scale clips there), then runs every stage on it into OUT with `run`'s options. It checks OUT, RECORDING and the diarizer's weights before recording, so a mistake fails before the call. Wear headphones, as the recorder's README says.

  ```bash
  uv run --project experiments/pipelines/whisper-sortformer experiments/pipelines/whisper-sortformer/recap.py record ~/meeting-notes/2026-12-10-call-audio ~/meeting-notes/2026-12-10-call --app Teams
  ```
- **Digital silence:** when every converted sample is exactly zero, the transcript is empty and the recap identifies the silent recording. Neither Whisper nor the recap model runs. Quiet nonzero audio takes the ordinary path.

Use `--keep-asr-segments` to give the recap a timestamp for each Whisper segment even when the speaker stays the same. With Turbo + Who, on three synthetic calls, this improved citation support on two and tied on one. With the defaults (full Whisper + Sortformer) it didn't help: on the same three calls no recap gained a fact you can rely on, and two facts went from stated to marked as still to check ([summary](../../../docs/experiments/2026-11-06-keep-segments-defaults.md)). Use it mainly with Turbo. Check the cited words: two lines can share a displayed second, and a valid timestamp does not guarantee a correct claim.

- **Order:** stages run one after another. Each model runs in its own process, so its memory is freed before the next model loads.
- **`--no-summary`:** stops after the transcript.
- **Diarizer:** Desert Ant Labs Who (int8) labels speakers by default ([decision 27](../../../docs/decisions.md)), in seconds instead of Sortformer's minutes. It refuses to run when its weights are missing rather than downloading them. Each load sends the SDK's licence check (an install ID, versions and platform, no audio) to `events.desertant.com`; the Who experiment (closed draft [#25](https://github.com/pomodorozhong/meeting-recap/pull/25), not on `main`; commit [`798d04a`](https://github.com/pomodorozhong/meeting-recap/commit/798d04a)) found inference still works when that server is unreachable. Its licence is source-available. Who can merge speakers on four-person calls ([decision 13](../../../docs/decisions.md)); if a run shows fewer labels than the people who spoke, rerun into a new folder with `--diarizer sortformer`. Who on real calls is judged on the notes in [#28](https://github.com/pomodorozhong/meeting-recap/issues/28)'s Stage B. A resumed run must use the diarizer it started with; a folder from before decision 27 that records no diarizer resumes as Sortformer.

| Stage | Writes | What it does |
| --- | --- | --- |
| `convert` | `audio.wav` | ffmpeg to 16 kHz mono 32-bit float, keeping the time origin |
| `asr` | `asr.json` | Whisper Large v3 Turbo Q4 (or `--asr`'s choice) through `mlx-whisper`: explicit `zh` or `en`, word timestamps, `condition_on_previous_text=False` |
| `diarize` | `sortformer.raw.json` or `who.raw.json`, `diarization.json` | FluidAudio Sortformer (`fluidaudiocli sortformer`) or Who (`who-diarize`), converted to segments |
| `attach` | `turns.json`, `speakers.json` | Each word gets the label it overlaps most (else the nearest within 1 s). Same-label words less than 1 s apart form one turn |
| `transcript` | `transcript.md` | Speaker names applied, OpenCC `s2tw` to Traditional characters, one `**[HH:MM:SS] Name:**` paragraph per turn |
| `summary` | `summary.json`, `summary.md` | MiniCPM5 2B through `mlx-lm` with step 1's recap, described below |

`run.json` records the input's name and SHA-256, the code commit, the pinned models and the diarizer weights' SHA-256. It also records the environment: macOS, Mac model, chip, memory, and the Python, MLX, `mlx-whisper`, `mlx-lm`, Swift and ffmpeg versions. `stages.json` records each stage's status, wall time, peak memory and output digests, or its error. `logs/` holds each process's output and `/usr/bin/time -l` report.

### Names and merging speakers

`speakers.json` maps each diarization label to a name. Defaults are `Speaker A`, `B`, `C` in order of first appearance, and `Unknown speaker` for words outside every diarization segment. Edit the names, then rebuild the transcript without rerunning any model:

```json
{"labels": {"Speaker_0": "Speaker A", "Speaker_2": "Speaker B", "Speaker_3": "Speaker B"}}
```

```bash
uv run --project experiments/pipelines/whisper-sortformer experiments/pipelines/whisper-sortformer/recap.py render ~/meeting-notes/2026-11-01-call
```

Giving two labels one name merges them, as when Sortformer splits one voice across two labels. `render` refuses a mapping that leaves a label out. A later `run --resume` never overwrites an edited `speakers.json`.

The recap names speakers as they were when it ran. `render` says when the names have changed since. Run `summarize OUT --replace` to rewrite `summary.md` with the new names.

### Recap

The transcript goes to the model as `[HH:MM:SS] Name: text` lines, split into chunks of about 6,000 characters (about 15 minutes of speech), never mid-line.

**Prompts and decoding.** The stage runs [`recap_model.py`](recap_model.py), the recap that [step 1 of the recap setup search](../../../docs/experiments/2026-12-01-recap-setups-by-budget.md) chose and the search's runner imports ([decision 28](../../../docs/decisions.md)), with the model, setting and fix pinned in [`pins.py`](pins.py): MiniCPM5 2B (`openbmb/MiniCPM5-2B-MLX`), thinking on with its model card's sampling (temperature 1.0, top-p 0.95) and seed 0 before each reply, up to 16,384 tokens per reply, and the fix `code-merge+loop-stop+split-retry+line-ids+salvage`. Each chunk gets one prompt ([`pipeline.extract_prompt`](pipeline.py)'s, with each line numbered `L1`, `L2`, … and cited by its number). Chunk notes are merged in code, not by another prompt; a reply that repeats one citation ten times in a row is stopped and its JSON closed; a chunk whose reply can't be read is split in half and asked again, down to quarters; and a reply still unreadable keeps the items that read on their own. The stage's peak was 3.2 to 3.6 GB on hour-long real calls in step 2.

**What the model is told:**
- Write in Traditional Chinese and keep English terms.
- Keep decisions apart from proposals and open questions.
- Fill an owner or deadline only when the transcript states it.
- Cite the line numbers that support each point; code maps each to its line's timestamp.

**Checks after the reply.** The pipeline keeps only cited timestamps that begin a transcript line. `summary.md` marks an item with no remaining support as "(no supporting timestamp)". `summary.json` keeps every raw reply, the parsed notes, the counts of dropped evidence, and what each fix did (`loops_stopped`, `splits`, `salvaged`, `salvage_items_dropped`).

**Limits.** The recap is a first draft. Nothing checks that a cited line actually says what the item claims. Read the cited lines before relying on a decision or an action item.

## Failures and reruns

- **A failed stage:** the run exits nonzero with `error: stage <name> failed: …` and the last log lines. `stages.json` records the failure, and every completed output stays. Fix the cause and rerun with `--resume`. It reruns only stages that aren't recorded as completed with unchanged output digests, and it refuses a different recording.
- **An unreadable recap:** when no reply can be read, even after the split and the salvage, the summary stage fails and keeps every reply it got in `.summary.partial.json` in the output folder, so the reply can be read. The seed is set before each reply, so `--resume` gets the same replies on the same machine and versions.
- **Sortformer:** `fluidaudiocli` exits 0 even when it fails, so the diarize stage treats a missing output file as a failure.
- **Partial files:** outputs are written beside their destination and renamed into place, so a crash leaves no half-written file under its final name.
- **Summary refusal:** `summarize` refuses to replace `summary.md` unless given `--replace`.

## Measurement

Each stage process runs under `/usr/bin/time -l`. `stages.json` records:
- **`wall_seconds`:** wall time.
- **`max_rss_bytes`:** maximum resident set size.
- **`peak_footprint_bytes`:** the peak memory footprint macOS reports.

Neither of the last two counts Metal buffers fully. For an MLX model they can show under 1 GB while the GPU holds about 5 GB of weights. The MLX stages therefore also record **`mlx_peak_bytes`**, MLX's own peak allocation. Each stage's **`peak_bytes`** is the larger of its peak footprint and `mlx_peak_bytes`, and the `peaks` entry lists them with the highest and whether every stage stayed under the 5 GB stage limit (`within_limit`); `run` prints that line at the end. Every MLX stage caps MLX's buffer cache at 1 GB (`pins.limit_mlx_cache`), since the footprint counts the cache: uncapped, Turbo peaked at 11.3 GB on a 50-minute call. The `total` entry is the wall time of that invocation only, so a resumed run counts just the stages it ran, and `peaks` covers the stages recorded so far.

## Pins

Each pin is written down once:

- **Model revisions and weight digests:** [`pins.py`](pins.py) holds the recognizers' and the recap models' Hugging Face revisions, the recap's model, setting and fix, and the SHA-256 of the Sortformer and Who weight folders. Whisper runs through `mlx-whisper` and the recap through `mlx-lm`. Licences: Qwen3.5 is Apache-2.0, and Who is under the Desert Ant Labs Source-Available License.
- **Swift packages:** [`Package.resolved`](Package.resolved) holds the FluidAudio and `desert-ant-core` revisions. `pins.py` reads them from there, and a test checks that `Package.swift` asks for the same ones. The `desert-ant-core` revision is tag `v4.2.1`, which names the Who weights `desert-ant-labs/who` `v0.3.4`, Core ML int8. Sortformer's model is `Sortformer_v2.1.mlmodelc`, as in [docs/runners.md](../../../docs/runners.md).
- **Python packages and interpreter:** [`uv.lock`](uv.lock) and [`.python-version`](.python-version). Script conversion uses `opencc-python-reimplemented`'s `s2tw`.

Python dependencies are in this folder's uv project. Rerun `uv lock` here after changing them.

## Tests

From the repository root, with generated audio and the model processes replaced by fakes:

```bash
uv run --project experiments/pipelines/whisper-sortformer python -m unittest discover -s tests/pipelines -t tests/pipelines
```

## Reproduce

The baseline below ran on this environment, as `run.json` now records it (the baseline runs predate that record; these are the same machine's versions on the same day):
- an M2 Pro (Mac14,9) with 16 GB of memory, on macOS 26.6.2;
- Python 3.12.13, MLX 0.32.4, `mlx-whisper` 0.4.2 and `mlx-lm` 0.32.2, from `uv.lock`;
- Swift 6.3.3 and ffmpeg 9.0.2.

The November 1 figures require the November 1 audio and reference: run the following in a checkout of `01eb50d` (merged #29). The 17-recording collection (#32) later regenerated the planning audio with different voices. For results and commands on that collection, see [its comparison](../../synthetic-call/README.md#compare-the-pipeline-on-this-collection).

Generate the historical call, run the pipeline on it, and score against that checkout's known turns:

```bash
uv run --project experiments/synthetic-call experiments/synthetic-call/generate.py
uv run --project experiments/pipelines/whisper-sortformer experiments/pipelines/whisper-sortformer/recap.py run experiments/synthetic-call/out/script/call.wav ~/meeting-notes/synthetic-call
uv run --project experiments/synthetic-call experiments/synthetic-call/score_speakers.py --asr ~/meeting-notes/synthetic-call/asr.json --segments ~/meeting-notes/synthetic-call/diarization.json --turns ~/meeting-notes/synthetic-call/turns.json --audio experiments/synthetic-call/out/script/call.wav
```

Add `--diarizer who` to `run`, into a new folder, for the Who column. On the same hardware and versions, expect the speaker agreement figures below. On other hardware or versions, expect close but not identical results: Whisper's word times, Sortformer's turns and the recap's wording can all shift slightly. Times scale with the chip and with what else is running. Compare the call's `call_sha256` first, as its README says.

## Acceptance under 5 GB (2026-12-09 and 2026-12-10)

[Decision 28](../../../docs/decisions.md)'s acceptance: every one of the 16 saved real calls and one new recording finishes, every stage's peak (`peak_bytes`) stays under 5 GB, and every recap has items. All of it passed, with the defaults (Turbo Q4, Who, MiniCPM5 2B sampled), on the M2 Pro with 16 GB of memory. The real calls are private and stay in the review dataset; the table gives only their lengths and results.

| Call | Minutes | ASR (GB) | Diarize (GB) | Recap (GB) | Highest (GB) | Recap items |
| --- | --- | --- | --- | --- | --- | --- |
| real-01 | 16 | 2.35 | 0.33 | 3.67 | 3.67 | 32 |
| real-02 | 19 | 2.55 | 0.35 | 3.32 | 3.32 | 32 |
| real-03 | 30 | 2.61 | 0.39 | 3.66 | 3.66 | 52 |
| real-04 | 37 | 2.47 | 0.42 | 3.67 | 3.67 | 39 |
| real-05 | 38 | 2.69 | 0.42 | 3.71 | 3.71 | 44 |
| real-06 | 41 | 2.86 | 0.43 | 3.59 | 3.59 | 56 |
| real-07 | 50 | 2.99 | 0.47 | 3.35 | 3.35 | 43 |
| real-08 | 53 | 3.01 | 0.48 | 3.38 | 3.38 | 58 |
| real-09 | 58 | 3.36 | 0.50 | 3.42 | 3.42 | 37 |
| real-10 | 133 | 2.79 | 0.80 | 3.69 | 3.69 | 277 |
| real-11 | 77 | 3.81 | 0.57 | 3.67 | 3.81 | 55 |
| real-12 | 79 | 4.01 | 0.58 | 3.68 | 4.01 | 110 |
| real-13 | 97 | 4.54 | 0.65 | 3.69 | 4.54 | 54 |
| real-14 | 117 | 2.68 | 0.73 | 3.73 | 3.73 | 95 |
| real-15 | 154 | 2.95 | 0.87 | 3.70 | 3.70 | 122 |
| real-16 | 52 | 3.08 | 0.48 | 3.70 | 3.70 | 46 |
| New recording | 48.5 | 2.41 | 0.47 | 3.66 | 3.66 | 36 |

- **Which code ran:** 13 real calls ran at `63565a0` on 2026-12-09. real-11 crashed there on punctuation-only segments with no word times, and finished with `--resume` after `4ba0110` fixed that. real-10, -14 and -15 first passed every stage but went over 5 GB in the ASR stage (6.06, 6.51 and 6.93 GB), so they were run again into new folders at `78e4181`, which computes the spectrogram in blocks; their rows are from that run. The other 13 calls weren't rerun at `78e4181`: the change only lowers the ASR stage's peak, and their ASR stage already stayed under 5 GB.
- **The new recording:** a 48.5-minute two-track call made with the prototype app's recorder (`RecorderCore`, the same recorder as `record.swift`), mixed as `record` mixes it and run with `run` at `78e4181`. Who gave it 6 speaker labels; the number of people on the call wasn't checked against that.
- **Not tested:** `record` itself, the command that runs the recorder and then the pipeline, ran only with a fake recorder in the tests. The recap's quality isn't graded here; that is the recap setup search's step 3 and the answer keys in [#28](https://github.com/pomodorozhong/meeting-recap/issues/28).

## Baseline on the synthetic call (2026-11-01)

The [synthetic call](../../synthetic-call/README.md) (seed 7, 5:29, three speakers, 73 turns) ran through every stage with `run`, on an M2 Pro with 16 GB of memory running macOS 26.6.2. Nothing else heavy was running.

### Time and memory

| Stage | Wall time | × audio length | Peak memory |
| --- | --- | --- | --- |
| convert | 0.2 s | — | — |
| asr | 47 s | 0.14× | 3.96 GB (MLX) |
| diarize | 136 s | 0.41× | 0.79 GB footprint, 1.06 GB RSS |
| attach + transcript | 0.1 s | — | — |
| summary (one chunk, about 2,000 prompt tokens) | 99 s | — | 6.71 GB (MLX) |
| **total** | **283 s** | **0.86×** | **6.71 GB**, one model at a time |

- **Matches earlier runs:** Sortformer's 0.41× matches its 2026-10-24 runs on 87 minutes of a real call.
- **Projection, not measured:** an hour-long call would take about 33 minutes before the summary (0.55×). The summary adds about one prompt per 15 minutes plus a merge prompt.

**With `--diarizer who`** (same call, same day):

| Stage | Sortformer | Who |
| --- | --- | --- |
| diarize | 136 s, 0.79 GB footprint | 2.1 s (0.4 s load, 0.7 s diarizing), 0.27 GB footprint |
| asr | 47 s | 47 s, identical text |
| summary | 99 s | 82 s |
| **total** | **283 s (0.86×)** | **132 s (0.40×)** |

With Who, Whisper and the summary model are the slow stages. An hour-long call would take about 9 minutes before the summary (projection, not measured). The summary's time varies by about 20 s between runs on the same transcript length.

### Quality

| Measure | Result | How |
| --- | --- | --- |
| Speaker agreement, diarization alone | 98.2% of characters | Each Whisper word's time is checked against the known turns, with the best label mapping |
| Speaker agreement, in the transcript | 95.1% of 1,317 aligned characters | Transcript characters are aligned to the script's text (OpenCC `t2s`, punctuation dropped), so text Whisper placed in the wrong turn counts as an error |
| Script characters recovered | 1,317 of 1,377 aligned | Same alignment; the rest are ASR errors |
| Labels | 4, for 3 speakers | The fourth holds 2 characters; renaming it in `speakers.json` merges it |
| Recap evidence | 6 topics, 7 decisions, 10 action items, 3 proposals, 2 open questions; every item kept a valid timestamp | Read by hand against the script, not scored |

With `--diarizer who`, measured the same way:
- **Speaker agreement:** 98.5% with diarization alone and 95.8% in the transcript, against Sortformer's 98.2% and 95.1%.
- **Labels:** exactly three, with no spare.
- **Turns:** 65 transcript turns, against Sortformer's 67 (73 in the script).
- **Recap:** 8 topics, 7 decisions, 8 action items, 3 proposals and 3 open questions, all with valid timestamps.

On this one generated call Who is at least as good end to end. That differs from closed draft #25 (not on `main`), where Who kept slightly fewer turns apart on clip-level turn order. The two measures count different things, and one call can't settle it.

### Issues found, most important first

The point of this baseline is to see where the whole pipeline loses most before optimizing any part. Each issue needs its own measurement on a real recording before it is fixed.

1. **Words cross turn boundaries.** Whisper's word times drift at turn changes, so a reply's first character often stays with the previous speaker (「聽」 then 「得到」). This costs about 3 points of speaker agreement on top of diarization's own errors, and it is visible on almost every short reply. Candidate fixes: split turns at Whisper segment or punctuation boundaries that lie near a diarization change, or align words with a separate forced aligner.
2. **The recap mixes assignments into decisions.** Who does what appears both as decisions and as action items, two action items repeat one task, and one action item's owner is doubtful. Every item cites real lines, but whether those lines support the item is checked only by reading. Only the private-recording review can say whether this matters.
3. **Runtime is dominated by Sortformer** at 0.41×, three times Whisper's time. `--diarizer who` removes this cost (2 s instead of 136 s). [Decision 27](../../../docs/decisions.md) has since made Who the default, and #28's Stage B compares Turbo + Who on real calls.
4. **ASR errors and punctuation.** Homophones land in the transcript and the recap (「分頁」 as 「糞頁」, 「時間」 as 「實踐」). Whisper writes mostly half-width punctuation (34 of 38 marks), which reads oddly in Chinese. `opencc-python-reimplemented` converts 「只有」 to 「隻有」 under both `s2tw` and `s2twp`.
5. **A spare speaker label** appears for a few characters. Naming handles it; nothing to change yet.

## Known limits

- **Speakers:** the speaker count is not set. Sortformer handles at most four speakers; Who is built for at most four per five-minute piece.
- **Overlaps:** overlapping speech goes to one speaker per word.
- **ASR runtime:** Whisper runs through MLX, not the WhisperKit CLI used on 2026-10-24. It has the same model weights but no VAD chunking, and long silences can still produce stray text.
- **Recap model:** MiniCPM5 2B sampled was pinned on step 3's first grades, on two short synthetic calls; the project owner's pick between the setups under 5 GB may change `pins.RECAP_MODEL` and `pins.RECAP_SETTING`. LFM3-1.7B loads through `mlx-vlm`, which this environment doesn't install, so pinning it needs that package added here first.
- **Scope:** no live transcription, GUI, or search.

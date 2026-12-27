# Experiment runners

The scripts in [`experiments/`](../experiments) produce model outputs for the `meeting-experiment-review` skill. Each writes to a scratch `OUT` directory or output path outside the repository. Register the outputs with `dataset.py add-run` afterwards, using the formats in [the skill's formats reference](../.agents/skills/meeting-experiment-review/references/formats.md).

All runs so far used macOS 26.6.2, Apple M2 Pro, 16 GB, Swift 6.3.3. On 2026-12-18 every runner below was run, or checked for what it needs, on the Audio8 synthetic collection; [the summary](experiments/2026-12-18-runners-on-synthetic-collection.md) gives each one's result.

| Component | Pinned version |
| --- | --- |
| WhisperKit / `whisperkit-cli` | 0.18.0, `e2adabbe7d98dc4d0ab9a5b75424ecc42a9cdbef` |
| FluidAudio / `fluidaudiocli` | `ea500621819cadc46d6212af44624f2b45ab3240` |
| WhisperKit Whisper model | `argmaxinc/whisperkit-coreml/openai_whisper-large-v3`; the 2026-12-18 runs used revision `0f63a7800b00dd0226abd051b906c246e1907482` (earlier runs didn't record one) |
| Sortformer model (downloaded by FluidAudio) | `Sortformer_v2.1.mlmodelc`; SHA-256 of `model0/weights/0-weight.bin` `88a98803e35186b1dfb41d7f748f7cee5093bb6efeb117f56953c17549792fa4`, `model1/weights/1-weight.bin` `4c85926af77684bce762b355a2b162df557d832444fbeb79ee195113a4bbf1db` |
| `mlx-whisper` | 0.4.2 |
| MLX Whisper model | `mlx-community/whisper-large-v3-mlx` at `49e6aa286ad60c14352c404340ded53710378a11` |
| MLX Breeze model | `eoleedi/Breeze-ASR-25-mlx` at `172151e3fd93ab6dc841d639f23dd48b24bc8301` |
| Breeze-ASR-25 (transformers) | `MediaTek-Research/Breeze-ASR-25` at `cffe7ccb404d025296a00758d0a33468bec3a9d0` |
| pyannote Community-1 | `pyannote/speaker-diarization-community-1` at `3533c8cf8e369892e6b79ff1bf80f7b0286a54ee` (including its bundled segmentation, embedding, and PLDA assets) |

Each Python runner's folder is a uv project, with a `pyproject.toml` and a committed `uv.lock`; run it from the repository root with `uv run --project <folder>`. The locks were made on 2026-10-29, after the 2026-10-24 experiments, so they don't record the package versions those runs used.

The runners download Hugging Face models by commit hash, which writes no ref, so `hf cache prune` would delete every one of them as detached ([#138](https://github.com/pomodorozhong/meeting-recap/issues/138)). After a runner downloads a model, run the pipeline's [`keep_models.py`](../experiments/pipelines/whisper-sortformer/README.md#setup-once-needs-the-network), which gives each cached snapshot the repository pins a `meeting-recap-…` ref so prune keeps it. Remove a model on purpose with `hf cache rm`.

Input audio for all runners is 16 kHz mono WAV:

```bash
ffmpeg -i recording.mp4 -ac 1 -ar 16000 -c:a pcm_f32le recording-16k.wav
```

The conversion keeps the source's time origin, so outputs line up with the original media registered in the dataset.

## `experiments/diarization/`

Swift package `diarexp` for FluidAudio's offline (Community-1) diarizer, plus `fluidaudiocli` for Sortformer and LS-EEND.

```bash
cd experiments/diarization
swift build -c release && swift build -c release --product fluidaudiocli
AUDIO=recording-16k.wav OUT=/scratch/dia ./run_sweep.sh
```

- Building `fluidaudiocli` takes about two minutes. FluidAudio downloads its models on first use to `~/Library/Application Support/FluidAudio/Models`.
- `diarexp <wav> <out.json> [key=value ...]` writes `segments` JSON directly. Keys: `num`, `min`, `max`, `thr`, `minseg`, `excl`, `exovl`, `step`, `mingap`, `fa`, `fb`.
- The sweep repeats each Community-1 setting five times (`__1`–`__5`) because results varied between identical runs, then runs Sortformer and four LS-EEND variants.
- `OUT` must be a new directory. The sweep reserves it before any model starts, refuses an existing destination (including a partial run), and converts only the five raw CLI outputs. Choose a new `OUT` for a retry; prior outputs are retained.
- `.build/release/fluidaudiocli sortformer <wav> --output <out.json>` runs Sortformer alone; `sortformer_to_segments.py <in> <out>` converts its JSON to `segments`.

## `experiments/mlx/run.py`

Whisper-format models through `mlx-whisper`, writing WhisperKit-shaped JSON with word timestamps. Its folder is a uv project.

```bash
uv run --project experiments/mlx experiments/mlx/run.py recording-16k.wav whisper.json mlx-community/whisper-large-v3-mlx zh
uv run --project experiments/mlx experiments/mlx/run.py recording-16k.wav breeze.json eoleedi/Breeze-ASR-25-mlx zh
```

- Arguments: WAV, output path, Hugging Face repo, language (default `zh`). Decoding uses `condition_on_previous_text=False` to limit repetition loops.
- The two listed repositories use the exact revisions in the table. The runner resolves that snapshot first, checks its revision, and passes its local path to MLX; the output records `model_revision`. An unlisted model requires `--revision <full-40-character-commit>`, which also permits an explicit revision for a listed model. Branch and tag names are refused.
- Set `HF_HUB_OFFLINE=1` when that exact revision is already cached. If it is missing, the runner fails rather than loading another cached version.
- Wrap in `/usr/bin/time -l` to record wall time and peak memory for the run spec.

Results from the [MLX follow-up](experiments/2026-10-24-transcription-variants.md#follow-up-whisper-and-breeze-through-mlx-2026-10-29) on 87 minutes of audio:

- Breeze-ASR-25 through MLX ran at about 0.22–0.25× real time (5.7 min for 22 min, 14.4 min for 65 min), against about 8× real time through transformers on MPS. Peak memory was 3.3–3.6 GB.
- Whisper Large v3 through MLX ran at about 0.12–0.14× real time with 2.6–3.6 GB peak memory.
- Breeze writes Traditional characters (0.1% of CJK characters change under OpenCC `s2tw`); Whisper's output had 14% that change, so it still needs conversion.

## `experiments/hushscribe-harness/`

Patch for HushScribe `51103f0c8f97344ec7ecdf6480a2ee53cd9a0e92` that runs one file import unattended with the language override and saves the diarizer's raw segments. Build and run steps are in its [README](../experiments/hushscribe-harness/README.md). Building needs the full Xcode, not only the Command Line Tools: HushScribe's `scripts/release.sh` compiles MLX's Metal shaders with `xcrun metal`, which the Command Line Tools don't include. The app downloads Whisper Large v3 itself on first use.

## WhisperKit CLI and model

`run_variants.sh` and `run_full.sh` need `whisperkit-cli` 0.18.0 and the Core ML Whisper Large v3 folder. Homebrew's `whisperkit-cli` is a later release (1.1.1 on 2026-12-18), not the pinned one, so build the pinned CLI from source (about 3 minutes, 435 MB of build files) and download the model (3.1 GB) by revision, both outside the repository:

```bash
git clone https://github.com/argmaxinc/WhisperKit.git && cd WhisperKit
git checkout e2adabbe7d98dc4d0ab9a5b75424ecc42a9cdbef
swift build -c release --product whisperkit-cli    # WHISPERKIT_CLI=.build/release/whisperkit-cli
hf download argmaxinc/whisperkit-coreml --revision 0f63a7800b00dd0226abd051b906c246e1907482 \
  --include 'openai_whisper-large-v3/*' --local-dir whisperkit-coreml    # WHISPER_MODEL_DIR=whisperkit-coreml/openai_whisper-large-v3
```

The first load of the model compiles it for the Neural Engine, which took over 10 minutes; later loads take about 20 to 80 s per run.

## `experiments/transcription/`

- `run_variants.sh` (env `WHISPERKIT_CLI`, `WHISPER_MODEL_DIR`, `AUDIO`, `OUT`): WhisperKit with Chinese forced vs. detection, VAD vs. none, SpeakerKit, and Turbo. Optional prompt runs read `MEETING_RECAP_CONTEXT_PROMPT` and `MEETING_RECAP_NAME_PROMPT`; keep those values out of the repository. Its variants are for Mandarin recordings. The Turbo run has the CLI download `large-v3-v20240930_turbo` (1.5 GB) from the model repository's latest revision into `$OUT/models`, so it isn't pinned and is downloaded again for every new `OUT`. SpeakerKit downloads its own models (14 MB) to `~/Documents/huggingface` on first use.
- `metrics.py <transcript.json>...`: proxy checks without a reference transcript. It counts Hangul or kana, segments with no CJK, stock hallucination phrases, the share of characters that change under `s2tw`, and optional expected terms from `MEETING_RECAP_EXPECTED_TERMS` (pipe-separated, kept private). Run with `uv run --project experiments/transcription`; the folder is a uv project.

## `experiments/pipelines/whisper-sortformer/`

The first end-to-end pipeline: saved audio to a speaker-labeled Markdown transcript and a local recap, with its own pinned FluidAudio and Who builds (Who labels speakers by default since decision 27; `--diarizer sortformer` uses Sortformer) and uv project. Setup, the `run`/`render`/`summarize` commands, outputs, measurement and its synthetic baseline are in [its README](../experiments/pipelines/whisper-sortformer/README.md).

## `experiments/full-recordings/run_full.sh`

Sortformer and WhisperKit Whisper Large v3 (VAD, word timestamps, language forced) on whole recordings with `/usr/bin/time -l`. Env `WHISPERKIT_CLI`, `FLUIDAUDIO_CLI`, `WHISPER_MODEL_DIR`, `OUT`, and optionally `LANGUAGE` (default `zh`; run English recordings separately with `LANGUAGE=en`); arguments are WAV files.

## `experiments/breeze/run.py` and `experiments/pyannote/run.py`

Each folder is a uv project; run them with `uv run --project experiments/breeze` or `--project experiments/pyannote`.

- `breeze/run.py <wav> <out.json> [language]` runs Breeze-ASR-25 through transformers and writes WhisperKit-shaped JSON; the language defaults to `zh`. It is slow on the M2 Pro; prefer the MLX runner. The model repository holds 16 GB, but the runner needs only `model.safetensors` (3.1 GB) and the small config and tokenizer files: `hf download MediaTek-Research/Breeze-ASR-25 --revision cffe7ccb404d025296a00758d0a33468bec3a9d0 --include '*.json' --include merges.txt --include model.safetensors`.
- `pyannote/run.py <wav> <out.json> [num_speakers]` writes `segments` and a sibling `<out-stem>.metadata.json` with the exact revision, device, inference time, and settings. Register the metadata as an additional run artifact and copy its revision into the run spec. The pinned Community-1 revision in the table is passed to the pipeline and its bundled models; `--revision <full-40-character-commit>` selects another immutable revision. It needs the Hugging Face terms accepted for `pyannote/speaker-diarization-community-1` and a logged-in token. With `HF_HUB_OFFLINE=1`, all assets for that exact revision must already be cached. To set it up: sign in at huggingface.co, accept the terms on the [model page](https://huggingface.co/pyannote/speaker-diarization-community-1), create a read token, run `hf auth login`, then run the script once online; the pinned revision is about 30 MB.

## Earlier findings

For an online Chinese + English call among three people on one mono track (2026-10-24 trial): forcing `language: zh` removed invented foreign-language lines; Sortformer separated speakers far better than Community-1 (29 of 30 turns vs. at most 19); both fit in under 1.6 GB peak memory. Treat these as a starting point, not a result for a different kind of recording.

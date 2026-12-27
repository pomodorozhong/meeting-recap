# 2026-12-18: every runner and the review skill on the Audio8 synthetic collection

**Status:** complete, except the runners that need a person or an install listed under Open questions

**Outcome:** five of the eight runners and the review skill ran end to end on the collection. MLX Whisper and Breeze reproduced the Audio8 reruns' scores exactly, the diarization sweep and `run_full.sh` ran on all seventeen calls, `run_variants.sh` ran on one Mandarin call, and the review skill registered, attached, built known-turn references and evaluated sixteen calls, and prepared and served a listening session. Breeze through transformers works on one 30 s window but didn't finish on any longer call. pyannote needs its terms accepted and a token, and the HushScribe harness needs the full Xcode, so neither ran. Three scripts weren't executable and two runners could only decode Mandarin; both are fixed.

## Reproduce

There is no single entry point: this checks each runner's own documented command from [`docs/runners.md`](../runners.md), unchanged apart from the fixes listed under "Changes to the plan".

| Step | Command |
| --- | --- |
| Set up once (needs the network) | Build `diarexp` and `fluidaudiocli` (`swift build -c release && swift build -c release --product fluidaudiocli` in `experiments/diarization`); build `whisperkit-cli` from WhisperKit `e2adabb` (`swift build -c release --product whisperkit-cli`); download the pinned models in the table below |
| MLX Whisper and Breeze | `uv run --locked --project experiments/mlx experiments/mlx/run.py call.wav out.json <repo> <language>` per call, with `HF_HUB_OFFLINE=1` |
| Diarization sweep | `AUDIO=call.wav OUT=<new folder> ./run_sweep.sh` in `experiments/diarization`, per call |
| WhisperKit Whisper and Sortformer | `LANGUAGE=<language> ./experiments/full-recordings/run_full.sh <call>.wav ...`, once for the Mandarin calls and once for the English ones |
| WhisperKit variants | `./experiments/transcription/run_variants.sh` with `AUDIO` set to one Mandarin call |
| Breeze through transformers | `uv run --locked --project experiments/breeze experiments/breeze/run.py call.wav out.json <language>` |
| Review skill | `review.py known`, `attach.py` and `evaluate.py` per call, and `pick_clips.py`, `review.py prepare` and `serve` on one call, as in the skill's steps 2 to 5 |
| Check saved results without models | `score_transcripts.py "$FIXTURES" <runs>` for each recognizer, `score_speakers.py` and `collection_scores.speaker_time` for each diarizer output |

- **It needs:** `FIXTURES`, the hash-verified Audio8 collection (decision 26) built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection). Each call's language comes from its `manifest.json`.
- **It writes:** outside the repository: one folder per runner with each call's output and its `/usr/bin/time -l` report, and a scratch review dataset.
- **Takes about:** see Runtime and memory.
- **By hand:** a listening session in the review page, which only a person can answer.
- **Expect to differ:** timings, and Sortformer's segments, which weren't byte-identical between two runs on the same audio.

## Question

Does every runner in `docs/runners.md`, and the `meeting-experiment-review` skill, run end to end on the synthetic collection as documented, and what does each one need that a contributor might not have? This closes the last part of #4.

- **Decision it informs:** none directly; it updates `docs/runners.md` where a documented command fails or needs more than it says.
- **Expected result:** the MLX and FluidAudio runners work offline; the WhisperKit runners work once the CLI is built and the model downloaded; pyannote and HushScribe need things an unattended run can't provide.
- **Builds on:** [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md), whose MLX Whisper and Breeze scores this should reproduce, and the [2026-10-24 runner experiments](2026-10-24-transcription-variants.md) that the WhisperKit scripts come from.

## Plan

- **Input:** the seventeen Audio8 recordings: fourteen scripted calls (eight in Mandarin with English terms, six in English, one to four speakers, 0.8 to 5.9 minutes, one mono 16 kHz track) and three controls (attenuated `handoff`, overlapping `logistics`, 12 s of digital silence); 37.3 minutes in all.
- **Assumptions:** one M2 Pro with 16 GB. The MLX and sweep runs ran alone overnight; later runs shared the machine with other jobs, so their times are upper bounds.

| Runner | Model and pinned version | Settings |
| --- | --- | --- |
| `experiments/mlx/run.py`, Whisper | `mlx-community/whisper-large-v3-mlx` `49e6aa28` | each call's language |
| `experiments/mlx/run.py`, Breeze | `eoleedi/Breeze-ASR-25-mlx` `172151e3` | each call's language |
| `experiments/diarization/run_sweep.sh` | FluidAudio `ea50062` (Community-1 ×10 settings ×5 repeats, Sortformer, LS-EEND ×4) | defaults |
| `experiments/full-recordings/run_full.sh` | WhisperKit 0.18.0 `e2adabb`, `argmaxinc/whisperkit-coreml` `0f63a780` `openai_whisper-large-v3`; Sortformer as above | each call's language, VAD chunking, word timestamps |
| `experiments/transcription/run_variants.sh` | as above, plus Turbo `large-v3-v20240930_turbo`, which the CLI downloads itself | the script's variants |
| `experiments/breeze/run.py` | `MediaTek-Research/Breeze-ASR-25` `cffe7ccb` | MPS, float16 |
| `experiments/pyannote/run.py` | `pyannote/speaker-diarization-community-1` `3533c8cf` | not run |
| HushScribe harness | HushScribe `51103f0` with the patch | not run |
| `meeting-experiment-review` | skill at this branch | known-turn references, 30 s windows |

### Changes to the plan

None: this summary was written after the MLX and sweep runs (a step of an unattended batch on 2026-12-06), together with the rest.

## Results

| Runner | Result | Calls |
| --- | --- | --- |
| MLX, full Whisper | works | 17 |
| MLX, Breeze-ASR-25 | works | 17 |
| Diarization sweep (`run_sweep.sh`) | works, once executable | 17 |
| `run_full.sh` (WhisperKit Whisper + Sortformer) | works, with `LANGUAGE` for the English calls | 17 |
| `run_variants.sh` (WhisperKit variants) | works | 1 (`handoff`) |
| Breeze through transformers | fails: finishes a 15 s clip, but ran over 15 min on 45 s and over 40 min on 54 s without finishing, and was stopped | 0 |
| pyannote Community-1 | skipped: needs the model's terms accepted on Hugging Face and a signed-in token | 0 |
| HushScribe harness | skipped: needs the full Xcode to build | 0 |
| Review skill, known turns | works | 16 (not `silence`, which has no turns) |
| Review skill, listening session | works up to the person: clips picked, session prepared, page served | 1 (`script`) |

Error rates are pooled over the fourteen scripted calls, character error rate (CER) for the eight Mandarin calls and word error rate (WER) for the six English ones, from `score_transcripts.py`. Lower is better.

| Recognizer | Mandarin CER | English WER |
| --- | ---: | ---: |
| MLX full Whisper | 2.49% | 0.92% |
| MLX Breeze | 13.47% | 1.59% |
| WhisperKit Whisper Large v3 (`run_full.sh`) | 3.39% | 0.83% |

- Both MLX runs match [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md) to the edit, so the runner reproduces them.
- Breeze stops early on two Mandarin calls, `logistics` and `localization`, leaving out their last 14 to 18 s.
- WhisperKit's VAD run invented a stock video sign-off phrase in the long pause of `stocktake` (25.00% CER on that call, against 7.76% for MLX Whisper). Without that call it made 76 Mandarin errors to MLX Whisper's 68.
- On `handoff`, the four WhisperKit Large v3 variants (Chinese forced or detected, VAD or none, with or without SpeakerKit) gave the same text, 4.93% CER, and Turbo 7.62%. SpeakerKit labeled the turns.

Speaker-time error is (missed + false-alarm + confused speaker-seconds) / reference speaker-seconds, one-to-one mapping, overlap included, zero collar, averaged over the sixteen calls with turns (Community-1 over its five repeats). Agreement is `score_speakers.py`'s share of MLX Whisper's characters given the right speaker.

| Diarizer | Speaker-time error | Agreement | Right label count |
| --- | ---: | ---: | ---: |
| Sortformer | 0.225 | 95.3% | 16 of 16 |
| LS-EEND (CALLHOME) | 0.243 | 90.3% | 12 of 16 |
| LS-EEND (AMI) | 0.254 | 76.8% | 9 of 16 |
| LS-EEND (DIHARD III) | 0.395 | 78.8% | |
| LS-EEND (DIHARD II) | 0.407 | 78.3% | |
| Community-1, best setting (`num=3 minseg=0.25 excl=false`) | 0.463 | 72.2% | |
| Community-1, defaults | 0.611 | 52.8% | |

- The sweep's Community-1 settings were made for one three-person call: eight of its ten settings fix three speakers, which is wrong for the collection's one-, two- and four-person calls. With the count fixed, the five repeats of a setting gave different results (up to 0.33 apart on one call); without it they were identical.
- `run_full.sh`'s Sortformer gave the same mean error (0.225) as the sweep's, but its segments were byte-identical on only 7 of 16 calls.

The review skill's known-turn evaluation (`evaluate.py`, 30 s windows, fitted mapping) on the sixteen calls:

| Run | Turns recovered | Clips correct |
| --- | ---: | ---: |
| Sortformer | 283 of 291 (97.3%) | 59 of 67 |
| MLX Whisper words attached to Sortformer (`attach.py --method word`) | 280 of 291 (96.2%) | 55 of 67 |
| LS-EEND (CALLHOME) | 264 of 291 (90.7%) | 47 of 67 |
| Community-1, defaults | 77 of 291 (26.5%) | 8 of 67 |

`dataset.py validate` found 16 recordings, 96 runs, 16 references and 16 sealed evaluations, and nothing incomplete. `pick_clips.py` picked seven clips on `script` with no shortfall, `review.py prepare` froze the session, and `review.py serve` served the page; no one answered it.

**Limits.** The reference is each script's intended text and turns, not a listening judgment. Known-turn scores count turn order in clips, not speaker error over the whole call. One call is not a test of `run_variants.sh`'s variants.

## Runtime and memory

From `/usr/bin/time -l`, over the 37.3 minutes of audio. The MLX and sweep runs ran alone; `run_full.sh` overlapped the transformers Breeze attempt, and the later runs overlapped another project job on the GPU.

| Runner | Wall time | Real-time factor | Peak |
| --- | ---: | ---: | ---: |
| MLX full Whisper | 5.0 min | 0.13× | 3.8 GB resident |
| MLX Breeze | 8.2 min | 0.22× | 5.3 GB resident |
| Diarization sweep (60 runs per call) | 37.5 min | 1.0× | 1.0 GB resident |
| `run_full.sh`, WhisperKit Whisper | 12.1 min | 0.32× | 1.05 GB footprint |
| `run_full.sh`, Sortformer | 23.6 min | 0.63× | 0.79 GB footprint |
| `run_variants.sh` on `handoff` (0.9 min) | 5.7 min | | |

WhisperKit's first load compiled the model for the Neural Engine and took over 10 minutes (the first attempt was stopped there); later loads took 20 to 80 s per run, most of each short call's time. Turbo's 251 s in `run_variants.sh` includes its 1.5 GB download. Breeze through transformers took 34 s for a 15 s clip.

## Decision

No project decision changes. `docs/runners.md` now says how to build the pinned WhisperKit CLI and download its model by revision, what pyannote and HushScribe need, and how to set the language for English recordings.

## Open questions

- Why does Breeze through transformers not finish past one 30 s window? The 2026-10-24 runs reported about 8× real time on long recordings, so this may be a newer transformers in the lock, the GPU sharing, or the chunked word timestamps. The MLX runner is the documented choice, so this matters only for comparing the two.
- pyannote Community-1 and the HushScribe harness still need running: pyannote after the owner accepts the terms and signs in, HushScribe after installing Xcode.
- `run_variants.sh` downloads Turbo unpinned into each `OUT`; pin it, or point it at one shared folder, before running it on the whole collection.

## Where this ran

- **Code:** branch `test/runners-end-to-end`, from `main` at `4bea9a5`; the MLX and sweep runs used `main` at `e33b488`, with the same runner code.
- **Models and weights:** as in the Plan table; `whisperkit-cli` built from WhisperKit `e2adabb`, Turbo from `argmaxinc/whisperkit-coreml` `0f63a780`.
- **Machine:** Apple M2 Pro, 16 GB, macOS 26.6.2, Swift 6.3.3, Command Line Tools only (no Xcode).
- **Kept outside the repository:** the collection, every runner output, the review dataset and the scoring scripts used here.

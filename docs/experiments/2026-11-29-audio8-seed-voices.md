# 2026-11-29: Audio8 voices made from seeds, without reference clips

**Status:** runs in progress

**Outcome:** pending.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `uv sync --locked --project experiments/synthetic-call`; the first run downloads the pinned model |
| Run everything | `experiments/synthetic-call/audio8_seed_run.sh "$OUT" "$COLLECTION"`, which speaks Audio8's own voice on seeds 1 to 16, voices `handoff` in each seed's voice, runs the English-word gate and the turn-by-turn scorer on each, and builds a comparison page. Once `reference/audio8-seed-voices.json` names a seed per voice, the same command also voices the fourteen collection scripts in those voices and gates them |
| Check saved results without models | not possible: both checks need Whisper |

- **It needs:** `COLLECTION`, the verified 17-recording collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection), only read. An optional third argument adds the copied voices of [the Audio8 test](2026-11-28-audio8-tts-synthetic.md) (its `seed-7` folder) to the page.
- **It writes:** `OUT/seed-references/` (each seed's two clips spoken with no reference), `OUT/seed-NN/` per seed (`sentences/` and `handoff/` in the collection's layout, `handoff/voice-check.json` from the gate, `voice-turns.json`), `OUT/seed-summary.json` (pitch, gate verdict and English terms heard per seed), then `OUT/collection/` once seeds are chosen, and the page in `OUT/compare/`.
- **Takes about:** not measured yet.
- **By hand:** listen to the seeds on the comparison page and pick one per collection voice; pin the picks and the clips' hashes in `reference/audio8-seed-voices.json`; rerun; listen to the result.
- **Expect to differ:** timings.

## Question

Can Audio8-TTS-Realistic-0.6B make each of the collection's voices itself, from a seed, so that no voice is copied from another engine?

- **Decision it informs:** whether seed-made Audio8 voices are usable for the collection. That feeds the separate decision to rebuild the collection with Audio8, which replaces decisions 8 and 9's voices.
- **Expected result:** Audio8's voice with no reference varies with the seed enough to give four distinct female and three distinct male voices, and every chosen voice says English terms in Mandarin clearly enough to pass the gate. If every seed gives the same voice, the experiment stops there. If no female seed passes the gate, seed-made voices don't fix the failure of [#95's copy of the F5 voice](2026-11-28-audio8-tts-synthetic.md).
- **Builds on:** [the Audio8 test](2026-11-28-audio8-tts-synthetic.md) (#95), which copied each voice from another engine and failed the gate on the copy of the F5 voice, and the [English-word gate](../../experiments/synthetic-call/README.md#voices-and-the-english-word-gate).

## Plan

- **Input:** the fourteen scripts of the 17-recording collection, unchanged. They use seven voices: four female (`f5-news-female`, `emotivoice-1093`, `emotivoice-1012`, `emotivoice-1066`) and three male (`dylan`, `ryan`, `aiden`).
- **Model:** [Audio8-TTS-Realistic-0.6b MLX bf16](https://huggingface.co/mlx-community/Audio8-TTS-Realistic-0.6b-bf16) `f2addfde` through the collection's locked mlx-audio, with the model card's sampling settings, as in [`audio8-voice.json`](../../experiments/synthetic-call/reference/audio8-voice.json).
- **Step 1, seeds.** [`audition_audio8_seeds.py`](../../experiments/synthetic-call/audition_audio8_seeds.py) speaks the fixed Mandarin and English sentences of `audio8-voice.json` with no reference clip on seeds 1 to 16, so 32 clips. Sixteen seeds, not the issue's eight, because the collection needs four distinct female voices.
- **Step 2, the gate on every seed.** Each seed's Mandarin clip is the reference for both speakers of `handoff`, voiced from Simplified text with turn seeds 7 plus the turn index, as `generate_audio8.py` voices the collection. Then the gate ([`check_voice.py`](../../experiments/synthetic-call/check_voice.py), unchanged) runs on turns 4, 6 and 10, and [`check_voice_turns.py`](../../experiments/synthetic-call/check_voice_turns.py) decodes all twelve turns, including turn 1, the other line with `timeout`. So every candidate voice is gated before it is chosen, not only the female one.
- **Step 3, picks by ear.** The project owner listens to the seeds on the [comparison page](../../experiments/synthetic-call/README.md#listen-to-voices-side-by-side) and picks a seed per collection voice, matching the current genders. A median pitch per clip is given as a hint only. Each pick's two clips become that voice's references, pinned by seed and sha256 in `reference/audio8-seed-voices.json`; Mandarin scripts copy the Mandarin clip and English scripts the English clip. Whether a seed's two clips sound like the same person is checked in the same listen; if they don't, the plan changes here and says so.
- **Step 4, the collection.** `generate_audio8.py --simplified --voices reference/audio8-seed-voices.json` voices the fourteen scripts with seed 7, checking that the clips it speaks again match the pinned hashes. The gate runs on `handoff` and `check_voice_turns.py` on every call, compared with the current collection and with #95's copied voices in [that summary's tables](2026-11-28-audio8-tts-synthetic.md#every-voice-turn-by-turn).
- **Step 5, listen** against the current collection on the comparison page. #95's copied audio is no longer on disk, so it is compared by its published numbers only, unless it is regenerated.
- **Pass rule for usable:** every chosen voice passes the gate on `handoff` (as the gate's turns 4, 6 and 10), every voice hears at least as many English terms in Mandarin turns as the current collection's voice in `check_voice_turns.py`, and the project owner judges the voices distinct and natural. This is the issue's done-when, written before the runs.

### Changes to the plan

- **The comma before `timeout` (added after steps 1 and 2).** Every seed failed the gate only on `handoff` turn 10, 等一下，timeout 的原因已經找到了嗎？, one of four places in the scripts where full-width punctuation comes straight before an English word (the other three are in `script`, which the gate doesn't check). The project owner suspected the comma. So turn 10 was spoken as written and with a space after the comma (等一下， timeout…), by three seed voices (1, 8 and 12) with turn seeds 16 to 20, and each clip decoded alone with the gate's Whisper model and settings. It is now [`audio8_comma_check.py`](../../experiments/synthetic-call/audio8_comma_check.py), which the entry point runs.
- **Copies from Qwen's female voices instead of seed-made voices (added after the listen to the seeds).** Seed-made voices sounded too similar, and Audio8 has no other voice control without a reference: the seed is its only setting. So steps 3 to 5 now voice the collection the way [#95](2026-11-28-audio8-tts-synthetic.md) did, copying each voice from its own engine's reference, except that the F5 voice's speakers are copied from Qwen CustomVoice's `vivian` (all fourteen calls) or `serena` (the six calls with an F5 speaker), both Mandarin female voices of the collection's pinned Qwen model. Every source is then Apache-2.0. Mandarin turns are spoken from Simplified text with a space put after full-width punctuation before a Latin letter (`generate_audio8.py --simplified --space-latin --copy f5-news-female=vivian`). The checks and the pass rule stay as planned: the gate on `handoff`, `check_voice_turns.py` on every call, and a listen against the current collection.

## Results

### Steps 1 and 2: sixteen seeds with no reference

- **The gate failed on every seed, always on the same line.** On `handoff` turn 10 (等一下，timeout 的原因…) no seed's `timeout` was heard ("TimeMode", "Time2", "猜MOD", "清透" and others), while on turn 1 (…付款测试的 timeout 还有出现吗？) all sixteen were heard as "Timeout". `rollback` in turn 9 was missed on every seed too. `log` was heard on every seed, and the gate's Mandarin agreement was 94.9% to 100%. Every seed spoke each turn with the same turn seed (7 plus the turn index), so the failure follows the line and its turn seed, not the voice; which of the two causes it was not tested.
- **Pitch.** The median pitch of the Mandarin clips was 150 to 233 Hz, and of the English clips 146 to 225 Hz ([`seed-summary.json`](#reproduce) per seed). Only seed 9's Mandarin clip and seed 13's English clip were below 160 Hz.
- **The comma check:** `timeout` was heard in 0 of 15 clips as written and in 13 of 15 with a space after the comma ("Timeout" each time; the two misses were both seed 12's voice, heard as 胎帽 and 太茂). In 3 of the 13 the 的 after `timeout` was not heard, and in one Whisper heard extra words at the start. So the failure on turn 10, here and probably in [#95's copy of the F5 voice](2026-11-28-audio8-tts-synthetic.md), comes from how Audio8 reads a Latin word glued to a full-width comma, not from the voice. The [synthetic-call README](../../experiments/synthetic-call/README.md#text-audio8-reads-badly) keeps this with the other known text problems and how to find them.
- **Listening (informal, not blind):** the project owner heard seeds 8 and 9 as male and seeds 1 and 16 as somewhat neutral, but judged that all sixteen seeds sound too similar: the seed alone doesn't give the collection distinct voices. So step 1's check failed, and steps 3 to 5 were not run on seed-made voices.

## Decision

Pending. Rebuilding the collection with Audio8 is a separate dated decision in `docs/decisions.md`.

## Where this ran

- **Code:** `feat/audio8-seed-voices`, not yet on `main`.
- **Models and weights:** as in the plan. The gate used Whisper Large v3 MLX `49e6aa28`.
- **Machine:** M2 Pro, 16 GB.
- **Kept outside the repository:** the generated audio and reference clips.

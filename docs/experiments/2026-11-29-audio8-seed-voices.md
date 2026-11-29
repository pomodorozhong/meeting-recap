# 2026-11-29: Audio8 voices made from seeds, without reference clips

**Status:** complete

**Outcome:** Seed-made voices are not usable: with no reference clip, Audio8's voice barely changes with the seed, so all sixteen seeds sounded alike. Instead the collection's F5 speaker is copied from Qwen's `vivian` or `serena`, and each script gets whichever passing version Whisper heard with the fewest Mandarin errors, ties broken by the project owner's ear ([decision 24](../decisions.md)). Two text fixes made the difference on the gate: Audio8 garbled an English word glued to a full-width comma, and read the particle 著 left in by the Simplified conversion. With them, the chosen voices made about half the current collection's Mandarin errors on that speaker's lines. Whether to rebuild the collection with these voices is a separate decision.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `uv sync --locked --project experiments/synthetic-call`; the first run downloads the pinned model |
| Run everything | `experiments/synthetic-call/audio8_seed_run.sh "$OUT" "$COLLECTION"`, which speaks Audio8's own voice on seeds 1 to 16 and gates and scores each, reruns the comma check, voices the fourteen calls with `vivian` copied for the F5 speaker and the six calls with that speaker with `serena`, then that speaker's lines again from the phone-call sample for both, gates and scores every version and the current collection, and builds the comparison page and the per-script error table |
| Check saved results without models | `uv run --project experiments/synthetic-call python experiments/synthetic-call/check_voice_turns.py --rescore REPORT` scores a saved turn report again; the gate and the decodes need Whisper |

- **It needs:** `COLLECTION`, the verified 17-recording collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection), only read. An optional third argument adds the copied voices of [the Audio8 test](2026-11-28-audio8-tts-synthetic.md) (its `seed-7` folder) to the page.
- **It writes:** `OUT/seed-references/` and `OUT/seed-NN/` (the seed voices, with `seed-summary.json`), `OUT/comma-check/`, `OUT/vivian/`, `OUT/serena/`, `OUT/vivian-phone/` and `OUT/serena-phone/` in the collection's layout, each with `handoff/voice-check.json` from the gate and `voice-turns.json`, `OUT/voice-turns-current.json`, and the page in `OUT/compare/` with `per-script.json`, each version's Mandarin errors per call and the lowest among the gate-passing versions. The chosen voices are pinned in [`audio8-voice-picks.json`](../../experiments/synthetic-call/reference/audio8-voice-picks.json).
- **Takes about:** on the M2 Pro, 22 minutes for the sixteen seeds with their gates and scoring; 53 minutes for the comma check, `vivian`'s fourteen calls, `serena`'s six, their gates and scoring; 15 minutes for the two phone-call versions; and a few minutes to score the current collection. In this run the 着 fix was applied afterwards to the two lines it changes; the entry point applies it from the start.
- **By hand:** break the ties that `per-script.json` lists, by listening on the comparison page, and pin the picks in `audio8-voice-picks.json`.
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
- **A longer sample for the copied female voice (added after the listen to `vivian` and `serena`).** The project owner heard some words read oddly and suspected the sample, about 4 seconds of one sentence. So `vivian` speaks a 38-second Mandarin sample with no English: the fable of the North Wind and the Sun, the passage phoneticians use as a voice sample, in this project's own wording ([`audio8-samples.json`](../../experiments/synthetic-call/reference/audio8-samples.json)). Only the F5 speaker's lines in the six calls are voiced again, copying from it (`--sample f5-news-female=north-wind --only-voice f5-news-female --reuse` the `vivian` run); every other line is reused unchanged. A one-line timing check found it makes each line about three times slower (21 s against 7 s for a 7.5-second line) with no change in peak memory; a 12-second sample cost nothing extra. Checked the same way: the gate, the turn-by-turn terms, and a listen.
- **A conversational sample instead of the fable (added after the fable result).** The fable sample was dropped: Whisper made more Mandarin errors on the female lines with it (40 wrong characters on 23 of 54 lines, against 32 on 18 with the 4-second sample). The project owner chose a short phone call asking a shop whether it is still open, with no English, as the sample for both `vivian` and `serena` (`phone-call` in [`audio8-samples.json`](../../experiments/synthetic-call/reference/audio8-samples.json)). It is written in Traditional characters and spoken and transcribed in Simplified, like every Mandarin line given to Audio8. Only the F5 speaker's lines in the six calls are voiced again, the rest reused from the `vivian` run; checked as before.

## Results

### Steps 1 and 2: sixteen seeds with no reference

- **The gate failed on every seed, always on the same line.** On `handoff` turn 10 (等一下，timeout 的原因…) no seed's `timeout` was heard ("TimeMode", "Time2", "猜MOD", "清透" and others), while on turn 1 (…付款测试的 timeout 还有出现吗？) all sixteen were heard as "Timeout". `rollback` in turn 9 was missed on every seed too. `log` was heard on every seed, and the gate's Mandarin agreement was 94.9% to 100%. Every seed spoke each turn with the same turn seed (7 plus the turn index), so the failure follows the line and its turn seed, not the voice; which of the two causes it was not tested.
- **Pitch.** The median pitch of the Mandarin clips was 150 to 233 Hz, and of the English clips 146 to 225 Hz ([`seed-summary.json`](#reproduce) per seed). Only seed 9's Mandarin clip and seed 13's English clip were below 160 Hz.
- **The comma check:** `timeout` was heard in 0 of 15 clips as written and in 13 of 15 with a space after the comma ("Timeout" each time; the two misses were both seed 12's voice, heard as 胎帽 and 太茂). In 3 of the 13 the 的 after `timeout` was not heard, and in one Whisper heard extra words at the start. So the failure on turn 10, here and probably in [#95's copy of the F5 voice](2026-11-28-audio8-tts-synthetic.md), comes from how Audio8 reads a Latin word glued to a full-width comma, not from the voice. The [synthetic-call README](../../experiments/synthetic-call/README.md#text-audio8-reads-badly) keeps this with the other known text problems and how to find them.
- **Listening (informal, not blind):** the project owner heard seeds 8 and 9 as male and seeds 1 and 16 as somewhat neutral, but judged that all sixteen seeds sound too similar: the seed alone doesn't give the collection distinct voices. So step 1's check failed, and steps 3 to 5 were not run on seed-made voices.

### Steps 3 and 4: the collection with `vivian` or `serena` copied for the F5 speaker

| Check | Current collection | #95's copies (F5 copied) | `vivian` copied | `serena` copied (six calls) |
| --- | --- | --- | --- | --- |
| Gate on `handoff` | Pass | Fail on seeds 7, 8, 9 | **Pass** (Mandarin 100%) | **Pass** (Mandarin 97.9%) |
| English terms heard in Mandarin turns, all voices | 77 of 93 | 84 of 93 | **88 of 93** | 82 of 85 in its six calls |
| Terms heard, the F5 speaker's lines | 34 of 37 | 32 of 37 | 36 of 37 | 35 of 37 |
| Mandarin CER, the F5 speaker's lines | 4.2% | 3.0% | 2.9% | 3.6% |

- **Both pass the plan's rule so far:** each passes the gate, and in the `vivian` version every voice hears at least as many English terms as in the current collection (`dylan` 27 against 20, `ryan` 20 against 20, the EmotiVoice voices and `aiden` all of theirs). The `serena` version voiced only the six calls with an F5 speaker; its other voices are the same as `vivian`'s.
- **Turn 10 is still borderline.** The gate, which decodes turns 4, 6 and 10 together, heard "Timeout" in both versions. Decoded alone by `check_voice_turns.py`, the same turn 10 was heard as 胎帽 in both, while the current collection's F5 voice was heard as "Time Out". So the space after the comma fixed the gate but not every decode.
- **The other misses** are the same in both versions and are said by the copied male voices: `rollback` in `handoff` turn 9 (heard as "ROBIC"), `Kotlin`, `pull` and `cache` in `script` and `design`. `serena` also missed `backlog` once ("Backtalk").
- **Generation:** the fourteen `vivian` calls, 35.3 minutes of audio, took 28.1 minutes; peak MLX memory 7.2 to 9.2 GB per call (9.4 GB for `serena`). No turn hit the frame limit.

### The female voice copied from the 38-second sample (dropped)

| Check, the F5 speaker's lines in the six calls | `vivian`, 4-second sample | `vivian`, 38-second fable |
| --- | --- | --- |
| Gate on `handoff` | Pass (Mandarin 100%) | Pass (Mandarin 97.9%) |
| English terms heard | 36 of 37 | 36 of 37 |
| Mandarin CER | 2.9% | 3.6% |
| `handoff` turn 10 decoded alone | 胎帽 | 胎帽 |
| Generation time for these lines | not timed separately | 9.6 minutes |
| Peak MLX memory, largest call | 9.22 GB | 9.74 GB |

- **By the numbers the longer sample changed little:** the same terms heard, slightly more Mandarin errors, and turn 10 still missed when decoded alone. The listen decides whether the odd words improved.
- **Memory:** the one-line check showed no change, but over the six calls the peak rose by about 0.5 GB, to 9.74 GB.
- The sample the run spoke has the same audio, sample for sample, as the one the project owner listened to before choosing it; only the WAV header differs.

### The female voice copied from the phone-call sample

The female speaker's 54 lines in the six calls, with each voice's sample (about 4 seconds for the usual sentence; 14.6 seconds for `vivian` and 15.3 for `serena` reading the phone call):

| Check | Current collection | `vivian` | `serena` | `vivian`, phone call | `serena`, phone call |
| --- | --- | --- | --- | --- | --- |
| Gate on `handoff` | Pass | Pass | Pass | **Fail** ("TiMall") | **Pass** (Mandarin 100%) |
| English terms heard | 34 of 37 | 36 of 37 | 35 of 37 | 36 of 37 | 36 of 37 |
| Lines with Mandarin errors | 26 | 18 | 17 | 20 | **16** |
| Wrong Mandarin characters in all | 46 | 32 | 39 | 37 | **27** |
| `handoff` turn 10 decoded alone | heard | missed | missed | missed | missed |

- **`serena` copied from the phone call made the fewest Mandarin errors** of any version and passed the gate; **`vivian` copied from it failed the gate**, on `timeout` in turn 10.
- Some counted errors are not the voice's: in `logistics` turn 13 every version has one, and what Whisper heard matches the script apart from a character variant (著 and 着) the scorer's conversion doesn't align. Small counts are therefore weak evidence either way.
- Each phone-call version took about 4 minutes for these lines, with peak MLX memory 9.19 GB (`vivian`) and 9.74 GB (`serena`). No turn hit the frame limit.

### Rescored with the script's and Whisper's spellings matched

The project owner pointed out three lines in `script` counted as errors when Whisper heard them right: 哈喽 for 哈囉 (turn 1), 20分钟 for 二十分鐘 (turn 46) and 2点 for 兩點 (turn 58). The scripts write every number in characters and Whisper writes digits, and OpenCC turns 囉 into 啰 where Whisper writes 喽. `check_voice_turns.py` now reads digits as Chinese numerals and treats 两 as 二 and 啰 as 喽 on both sides before comparing, and every version was scored again from its saved decodes (`--rescore`, no new Whisper run). The tables above this section use the earlier scoring; `score_transcripts.py`, which the collection's published transcription results use, is unchanged.

| The female speaker's 54 lines | Current collection | `vivian` | `serena` | `vivian`, phone call | `serena`, phone call |
| --- | ---: | ---: | ---: | ---: | ---: |
| Lines with Mandarin errors | 21 | **10** | 13 | 12 | 12 |
| Wrong Mandarin characters in all | 38 | **22** | 34 | 25 | **22** |
| Mandarin CER | 3.5% | **2.0%** | 3.1% | 2.3% | **2.0%** |
| Gate on `handoff` | Pass | Pass | Pass | Fail | Pass |

With the spellings matched, `vivian` with its usual 4-second sample and `serena` with the phone-call sample tie on Mandarin errors, and both pass the gate.

### The particle 著 written 着

Showing the exact text sent to Audio8 on the comparison page revealed that two of the female speaker's lines still held the Traditional 著 after the Simplified conversion: `handoff` turn 12 (先留著) and `logistics` turn 13 (这一项先留著). OpenCC keeps 著 because it is also the Simplified character for *zhù* (著名, 显著); here it is the particle *zhe*, which Simplified writes 着. `generate_audio8.py --zhe` now writes it 着 outside *zhù* words, and `check_voice_turns.py` treats 著 and 着 as one character. Only those two lines were voiced again in each version (every other line came out byte-identical), and Whisper heard 留着 in all eight. The entry point now passes `--zhe` from the start, so a fresh run gives these versions in one step.

| The female speaker's 54 lines | Current collection | `vivian` | `serena` | `vivian`, phone call | `serena`, phone call |
| --- | ---: | ---: | ---: | ---: | ---: |
| Lines with Mandarin errors | 21 | **8** | 11 | 10 | 10 |
| Wrong Mandarin characters in all | 38 | **20** | 32 | 23 | **20** |
| Mandarin CER | 3.5% | **1.8%** | 2.9% | 2.1% | **1.8%** |
| Gate on `handoff` | Pass | Pass | Pass | Fail | Pass |

### Choosing a voice per script

The project owner proposed keeping several voices and giving each script the one with the fewest errors on it, rather than one voice for every call, after judging by ear that about 80% of the Mandarin errors Whisper reported were Audio8's mispronunciations and not Whisper's. The pool is the versions that passed the gate (`vivian`, `serena` and `serena`'s phone-call copy; `vivian`'s phone-call copy failed it). Wrong Mandarin characters on the F5 speaker's lines, per script:

| Script | `vivian` | `serena` | `serena`, phone call | Current collection | Picked |
| --- | ---: | ---: | ---: | ---: | --- |
| `design` | 0 | 0 | 1 | 1 | `vivian`, by ear from a tie |
| `handoff` | 7 | 9 | 7 | 5 | `serena`, phone call, by ear from a tie |
| `logistics` | 0 | 0 | 0 | 1 | `serena`, by ear from a tie |
| `onboarding` | 2 | 2 | 2 | 2 | `serena`, by ear from a tie |
| `scheduling` | 2 | 2 | 2 | 3 | `serena`, phone call, by ear from a tie |
| `script` | 9 | 19 | 8 | 26 | `serena`, phone call, fewest errors |
| **All six** | 20 | 32 | 20 | **38** | **19** as picked |

### Listening

An informal listen by the project owner on the comparison page, not blind, sorting the errors Whisper reported into the voice's and Whisper's:

- **Audio8's mistakes:** every Audio8 version said 账号 as 账告 and 喔对 as 我对; half of them said `log 汇出来` as `log 款出来`; and these decodes were the voice's fault: "Backtalk" for `backlog`, "staging损尽准备好" and "staging算进准备好", "bug,给IOS的通知", "跟PM刹认", "bug,经iOS的通知" and "bug,Gain iOS的通知".
- **Whisper's mistakes:** 胎帽 for `timeout` in `handoff` turn 10 (so the line the gate struggled with is said well), 畸形, and 孤起来要多久.
- The project owner was happy with the result.

Three of the scorer's "errors" were neither: Whisper writing digits (20分钟, 2点) and 哈喽 where the scripts write 二十分鐘, 兩點 and 哈囉. The scorer now treats those spellings as the same, as described above.

**Limits.** Each version is one Audio8 reading per line, so small differences between versions are partly sampling luck, which is why ties were broken by ear. The pick is judged by Whisper Large v3, one of the recognizers the collection is used to compare: where the remaining errors are Whisper's own, picking the version it decodes best can favor Whisper-family results slightly. The F5 speaker is no longer one person across calls. The other six voices were copied as in #95 and only checked with the turn scorer, not picked. Whether any of this is better than the current collection overall was judged by one informal listen.

## Decision

Seed-made Audio8 voices are not usable, and the collection's F5 speaker is copied per script from a pool of gate-passing Qwen voices, pinned in [`audio8-voice-picks.json`](../../experiments/synthetic-call/reference/audio8-voice-picks.json) ([decision 24](../decisions.md)). Mandarin is sent to Audio8 in Simplified characters, with a space after full-width punctuation before an English letter and the particle 著 written 着. Rebuilding the collection with Audio8 is a separate dated decision, with which published results it reruns. [#106](https://github.com/pomodorozhong/meeting-recap/issues/106) proposes searching for samples automatically instead of by hand.

## Where this ran

- **Code:** the commit that adds this summary's decision, on `feat/audio8-seed-voices`.
- **Models and weights:** as in the plan. The gate used Whisper Large v3 MLX `49e6aa28`.
- **Machine:** M2 Pro, 16 GB; runs on 2026-11-29 and 2026-11-30.
- **Kept outside the repository:** the generated audio and reference clips.

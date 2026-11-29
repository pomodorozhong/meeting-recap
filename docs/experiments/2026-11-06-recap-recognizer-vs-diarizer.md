# 2026-11-06: which part of Turbo + Who changed the recap facts

**Status:** complete

**Outcome:** each part costs about one fact, in a different place, so neither explains the whole gap. Who lost the onboarding account-test owner with both recognizers, as expected. Turbo lost citations and one fact on the English audit with both diarizers, and gained one fact on onboarding. Fully correct facts out of 12: 9 for full Whisper + Sortformer, 9 for Turbo + Sortformer, 8 for full Whisper + Who and 8 for Turbo + Who; with supporting citations, 9, 7, 8 and 6. Each difference is one fact on one call, which the plan doesn't call an effect.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/synthetic-call/collection_setup.sh` |
| Run everything up to the hand grading | `uv run --project experiments/synthetic-call experiments/synthetic-call/collection_recap_pairs.py "$FIXTURES" "$PAIRS"` |
| Grade in the browser (a local page on 127.0.0.1) | `uv run --project experiments/synthetic-call experiments/synthetic-call/collection_recap_pairs.py "$FIXTURES" "$PAIRS" --serve`, then open the URL it prints |
| Count the grades once filled in | `uv run --project experiments/synthetic-call experiments/synthetic-call/collection_recap_pairs.py "$FIXTURES" "$PAIRS" --report` |

- **It needs:** `FIXTURES`, the verified collection built by [`collection.py`](../../experiments/synthetic-call/README.md#seventeen-recording-collection), and `PAIRS`, a new absolute path outside Git. The script is shared with the test of `--keep-asr-segments` with the defaults (issue #50), which uses the same run and the same grading round.
- **It writes:** one pipeline output folder per call and setting under `PAIRS`, plus a grading sheet for each call whose recaps are labeled by letter, the key to those letters (`key.json`), and an empty `grades.json`. `--report` writes `report.json` with the counts and the grades bound to the hash of each recap. This run's grades are in [`2026-11-06-recap-pairs-judgments.json`](2026-11-06-recap-pairs-judgments.json).
- **Takes about:** 32 minutes for the 15 runs of the shared batch (the pipeline's own run totals added; they ranged from 48 to 202 s).
- **By hand:** grade each lettered recap on the page that `--serve` opens (it shows each recap beside its own transcript with speakers in different colors, highlights the lines the recap cites, and plays the call's audio, so each timestamp jumps to that moment; answers save to `grades.json` as you click), or read `PAIRS/grading/<call>.md` and fill in `grades.json` yourself, for the 12 checks; then run `--report`. The sheet doesn't say which setting made a recap, but the number of transcript lines can give it away, so the grading is blinded only in part.
- **Expect to differ:** timings, and possibly model text on another machine. On the same machine and code, rerunning a setting that was run before (full Whisper + Sortformer and Turbo + Who on two calls) should give byte-identical text, because decoding is greedy.

## Question

When Turbo + Who produced worse recaps than full Whisper + Sortformer, was it the recognizer (Turbo instead of full Whisper) or the diarizer (Who instead of Sortformer)?

A **recognizer** turns speech into words and times. A **diarizer** decides who spoke when, and Who is faster but sometimes merges two speakers under one label. [The recap comparison](2026-11-02-synthetic-collection-recaps.md) changed both at once, so it can't say which change caused a difference. For example, on the onboarding call the Turbo + Who recap lost who owned the account test after two speakers were merged, but the recap's other differences can't be assigned to either part.

- **Decision it informs:** whether Turbo with Sortformer is safe to offer as a recap input beside the default, and whether the caution about Turbo + Who belongs to Turbo or to Who.
- **Expected result:** the onboarding owner error follows Who, because Who merged speakers on that call and the recognizer doesn't assign speakers. Nothing else is predicted. No result would make us rule out Turbo, since this checks 12 facts on three calls.
- **Builds on:** [the recap facts experiment](2026-11-02-synthetic-collection-recaps.md), whose model, prompt and fact checks this reuses unchanged.

## Plan

- **Input:** three generated calls from the 17-recording synthetic collection (`onboarding`: Mandarin with English terms, four speakers; `english-audit`: English, one speaker; `english-training`: English, two speakers). No real recording is used.
- **Assumptions:** one M2 Pro with 16 GB, serial local inference, models already cached, nothing else running.
- **Recap model and prompt:** unchanged from the recap facts experiment (Qwen3.5 9B, pinned in [`pins.py`](../../experiments/pipelines/whisper-sortformer/pins.py)), with the call's spoken language declared.

| Setting | Recognizer | Diarizer | Command options |
| --- | --- | --- | --- |
| `whisper-sortformer` | full Whisper | Sortformer | none (the pipeline's defaults) |
| `turbo-sortformer` | Turbo Q4 | Sortformer | `--asr turbo-q4` |
| `whisper-who` | full Whisper | Who | `--diarizer who` |
| `turbo-who` | Turbo Q4 | Who | `--asr turbo-q4 --diarizer who` |

All four settings are run again on all three calls in one batch so that the code, models and machine are the same for each. Two of them (full Whisper + Sortformer and Turbo + Who on onboarding and English audit) were graded in the recap facts experiment, and their text should repeat byte for byte.

**The 12 fact checks** are the ones from the recap facts experiment: four on onboarding, five on English audit and three on English training, listed in [`recap-checks.json`](../../experiments/synthetic-call/reference/recap-checks.json). Each recap is graded **full**, **partial** or **absent or wrong** on each check, and for each check whether a line the recap cites supports it. A fact is **fully correct with supporting citations** when it is graded full and a cited line supports it. Also counted: whether the recap reopens a question the call settled, whether it contains unsupported or garbled detail, and the **uncited items** the pipeline reports (recap items left with no valid cited line).

**What would count as an effect.** Graded once, by one person, on 12 facts, a difference of one or two facts between two settings is within what one regrading could change, so it won't be called an effect. The summary reports counts and the facts that moved, per call, and attributes a difference to the recognizer or the diarizer only when the two settings that share the other part show it in the same direction on the same call.

### Changes to the plan

None.

## Results

The batch ran on 2026-11-06 and wrote all 12 recaps for these four settings. They were graded on 2026-11-29 (see the grading notes below).

**Repeats.** The four settings that were graded in the recap facts experiment (full Whisper + Sortformer and Turbo + Who, on onboarding and English audit) produced transcripts and recaps that match the saved ones byte for byte. Turbo + Who on English training matches the saved merged-lines recap too.

**What can be counted without grading.** A **line** is one transcript line the recap can cite. An **uncited item** is a recap item with no valid cited line, and an **invalid citation** is a citation the pipeline removed because it pointed at no transcript line. Lower is better for both.

| Call | Setting | Transcript lines | Uncited items | Invalid citations removed | Run seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| Onboarding | full Whisper + Sortformer | 16 | 0 | 0 | 146 |
| Onboarding | Turbo + Sortformer | 17 | 0 | 0 | 108 |
| Onboarding | full Whisper + Who | 19 | 0 | 0 | 95 |
| Onboarding | Turbo + Who | 19 | 0 | 0 | 48 |
| English audit | full Whisper + Sortformer | 2 | 0 | 0 | 157 |
| English audit | Turbo + Sortformer | 2 | 21 | 37 | 165 |
| English audit | full Whisper + Who | 2 | 0 | 0 | 70 |
| English audit | Turbo + Who | 2 | 21 | 37 | 78 |
| English training | full Whisper + Sortformer | 22 | 0 | 0 | 174 |
| English training | Turbo + Sortformer | 22 | 0 | 0 | 202 |
| English training | full Whisper + Who | 22 | 0 | 0 | 131 |
| English training | Turbo + Who | 22 | 0 | 0 | 92 |

On English audit, which has one speaker, the diarizer made no difference: each recognizer gave the same recap text with Sortformer and with Who. The 21 uncited items and 37 invalid citations appear with Turbo and not with full Whisper, whichever diarizer is used. That is a property of Turbo's transcript on this call, not of Who. This summary doesn't establish why, because both recognizers' transcripts have two lines.

Run seconds come from one run of each setting and include loading models, so they can't rank the settings precisely.

**Graded facts.** Facts graded full, with the number of those a cited line supports in brackets. [Per-recap grades](2026-11-06-recap-pairs-judgments.json).

| Call (checks) | full Whisper + Sortformer | Turbo + Sortformer | full Whisper + Who | Turbo + Who |
| --- | ---: | ---: | ---: | ---: |
| Onboarding (4) | 2 (2) | 3 (3) | 1 (1) | 2 (2) |
| English audit (5) | 5 (5) | 4 (2) | 5 (5) | 4 (2) |
| English training (3) | 2 (2) | 2 (2) | 2 (2) | 2 (2) |
| **All 12** | **9 (9)** | **9 (7)** | **8 (8)** | **8 (6)** |
| Recaps that reopen a settled question | 3 of 3 | 2 of 3 | 3 of 3 | 2 of 3 |
| Recaps with unsupported or garbled detail | 2 of 3 | 3 of 3 | 2 of 3 | 3 of 3 |

Three facts moved, each in the same direction in both pairs that share the other part, so each can be assigned to one part:

- **The diarizer, on onboarding's account-test owner.** Full with Sortformer, partial with Who, whichever recognizer. Who gave the person who took the test (C) and the person who left early (D) one label, so the recap names an owner who could be either. This is the expected result.
- **The recognizer, on onboarding's production access.** Full with Turbo, partial with full Whisper, whichever diarizer. Full Whisper heard 正式權限 (production access) as 正是全線, so its recaps say only that "全線" rules aren't approved, not that production access is separate and unapproved. Turbo heard it correctly.
- **The recognizer, on English audit's delivery.** Full with full Whisper, partial with Turbo, whichever diarizer. Turbo's recaps say the cables haven't arrived and then ask whether they have. Turbo's recaps also cite no line for the scale fault or the booking, which is where its 21 uncited items fall.

English training didn't separate any setting: every recap got the two assignments and none stated that the count of 18 was verified.

**Answer to the question.** The onboarding owner error follows Who, as expected. The rest of the gap between Turbo + Who and the default isn't one part's: Turbo cost the audit its citations and one fact, and won one fact on onboarding. Turbo + Sortformer matched the default on fully correct facts (9 of 12) but had fewer with supporting citations (7 against 9), all on the audit's two-line transcript. Every difference is one fact on one call, below what the plan counts as an effect.

**Grading notes.**

- **Who graded.** Claude (an AI model) graded all 15 recaps of the shared batch on 2026-11-29, from the lettered sheets, and opened the letter key only after saving every grade and running `--report`. The project owner's spot-check of the grades that decide each difference above is pending.
- **Not fully blind.** Line counts and Who's merged speaker labels can give a setting away, as the plan warned. Before grading, the grader had also read the recap facts experiment's grades, and 5 of these recaps turned out to be byte-identical to recaps graded there (full Whisper + Sortformer and Turbo + Who on onboarding and the audit, and Turbo + Who on training). Their fact grades and flags here match the earlier ones exactly, but they aren't an independent check.
- **Supporting lines on partial facts.** Here a cited line counts as supporting whenever it contains the fact, even when the recap states the fact only in part. The earlier grader marked supporting lines false on partial facts. The counts are unaffected, because only full facts are counted with citations.
- **A close call.** On training, Turbo + Who's recap mentions "a step-by-step process for scanning 18 pages" without saying the count was checked; it was graded partial, like the others. Graded full, it would give Turbo + Who 9 of 12.

## Decision

None new. Decision 13 already offers Who only when speed matters more than speaker accuracy and warns that it can merge people under one label, and this run's only Who effect is that merge. Turbo + Sortformer matched the default on facts here, but on one call it lost the citations, so this run gives no reason to change decision 12's default.

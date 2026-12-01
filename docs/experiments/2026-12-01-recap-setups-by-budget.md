# 2026-12-01: The best recap setup for each memory and time budget

**Status:** planned

**Outcome:** pending.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/recap-setups/setup.sh` syncs the environment and downloads the pinned Qwen3.5 9B |
| Run step 1 | `experiments/recap-setups/run.sh "$REAL" "$AUDIO8" "$OUT"` runs the baseline and each single fix; `run.sh "$REAL" "$AUDIO8" "$OUT" code-merge+loop-stop` runs named fixes or combinations instead |
| Check saved results without models | `uv run --locked --project experiments/recap-setups python experiments/recap-setups/scores.py "$OUT"` rebuilds step 1's table from the saved `run.json` and `.time` files |

Steps 2 and 3 are added to `experiments/recap-setups/` once step 1's fix is recorded under Changes to the plan; until then the entry point runs step 1 only.

- **It needs:** the 16 saved real-call transcripts and their recordings in the private review dataset (`$MEETING_REVIEW_DATA`), the Audio8 collection built by `collection.py` and verified against `collection-sha256.json`. The collection with the original voices isn't used. Step 1 needs `REAL`, the folder of the 16 calls' saved pipeline outputs from the earlier mechanical pass (one folder per call with `turns.json`, `speakers.json`, `lines.json`, `asr.json` and `diarization.json`), and `AUDIO8`, the Audio8 reruns' output folder, from which it reads the three `english-audit` cells where Turbo's recap looped. Both stay outside the repository.
- **It writes:** step 1 writes `OUT/<input>/<fix>/{lines.json,notes.json,summary.md,run.json}`, where `run.json` holds every reply, its token count and timing, peak MLX memory, the evidence check and the source files' SHA-256; `OUT/<fix>.time` from `/usr/bin/time -l`; and `OUT/scores.json`, the table below as counts, times, memory and digests. Real calls are named `real-01` to `real-16` in the order of their folder names, never by the folder names, which may name the call; `OUT/real-inputs.json` records which folder each number is. `OUT` must be outside the repository. Real-call outputs, `real-inputs.json` among them, stay in the private dataset; the public results hold counts, times, memory and digests only.
- **Takes about:** to be measured. Step 1 recaps 19 inputs per fix, and 13 of the 16 calls failed after a full set of replies in the earlier pass, so expect hours per fix. Step 2 runs every setup on the one-hour calls, so it is the longest part.
- **By hand:** grading the recaps in step 3 on decision 23's levels, then the project owner's spot-check of grades that decide a cell; later, grading against the real-call answer keys once they exist.
- **Expect to differ:** timings, and any sampled reply. Greedy replies should repeat on the same machine and package versions.

## Question

For a one-hour call, which setup gives the best notes within each of four budgets?

| Budget | Under 5 minutes | Under 30 minutes |
| --- | --- | --- |
| **Under 5 GB** | cell A | cell B |
| **Under 9 GB** | cell C | cell D |

- **Time** is the total of speech-to-text, diarization and the recap stage, for a one-hour call.
- **Memory** is the highest peak of any stage, for a one-hour call. The pipeline loads one model at a time, so stages' memory doesn't add up.
- **Decision it informs:** the pipeline's default setup and the options the app offers, one per filled cell. A cell that no setup fits is reported as empty.
- **Expected result:** the 9 GB, 30 minute cell is filled by a setup close to today's default. The 5 GB cells rule out Qwen3.5 9B (about 6.7 GB at peak in decision 7), so only the smaller recap models compete there. The 5 minute cells may stay empty, since speech-to-text alone may take much of that time on a one-hour call.
- **Builds on:** [the small recap models](2026-11-28-small-recap-models.md) and [the Audio8 reruns](2026-11-30-audio8-collection-reruns.md) (decisions 20 and 27); [the recap stage's mechanical pass on 16 real calls](2026-11-04-recap-stage-real-calls.md), where every call of 37 minutes or more failed at the output cap (#28); #114 and #115.

This is a search, not a controlled comparison: each model gets whatever settings serve it best, and setups are compared only on quality, time and memory.

## Plan

- **Input:**
  - Time, memory and completion: the saved real calls of about one hour from the 16 in the private dataset (count and durations to be filled in from the dataset, without names). Online calls in Mandarin with English terms, one mixed track.
  - Quality: the script's exact turns (the scripted text with no recognition or speaker errors) and each setup's own transcripts of the synthetic `onboarding` and `english-audit` calls on the Audio8 collection, graded against the fixed checks in the small recap models summary; later the real-call answer keys (#28, item 8 of the ranked work).
- **Assumptions:** the M2 Pro with 16 GB; nothing else running during timed runs; models cached before any timed run. Setups with Turbo never use `--split-digital-pauses` (decision 27). Every run names its diarizer, since Who becomes the pipeline's default only when #118 lands.

A **setup** is one choice from each column, with settings chosen per model.

| Stage | Options |
| --- | --- |
| Speech-to-text | full Whisper Large v3; Turbo Q4; later Apple SpeechAnalyzer (#112) and Qwen3-ASR (#113) if they pass their own tests |
| Diarization | Who (the default after decision 27); Sortformer |
| Recap model | Qwen3.5 9B, Gemma4 E2B, MiniCPM5 2B, LFM3-1.7B, Spark X2.6-4B, pinned as in the small recap models run |
| Recap settings | thinking off; a thinking budget at a few sizes; the budget with the answer forced to start with `{` (#114); each model card's sampled thinking where it has one |

- **MiniCPM5 2B stays in** although decision 20 ruled it out: that run gave every model the same few settings, and none had the forced answer start. The project owner chose on 2026-12-01 to give it the same search as the others.
- **This plan covers #114's test.** Step 3 grades every budget setup with the forced `{`, on all five models, so #114 needs no separate run and closes when step 3 reports.

### Step 1: make long recaps finish

Nothing can be timed on a one-hour call until the recap finishes on one. With Qwen3.5 9B (the pipeline's pin), thinking off and greedy decoding, try on the 16 saved real transcripts, and on the three Audio8 cells where #115's loop happened (`english-audit` with Turbo: the recap-pair cells with Sortformer and with Who, and the collection cell with Who). Each input's transcript lines are rebuilt from its saved `turns.json` and `speakers.json` as the pipeline builds them, and with no line change they must equal the lines its earlier recap read (the 16-call pass's `lines.json`, the reruns' `.summary-input.json`), or the run refuses to start. The real calls' lines already have one line per Whisper segment.

Candidates, each run alone and named in `run.py`'s `FIXES`; combinations are written `a+b`:

| Fix | Change from today's recap (`baseline`) |
| --- | --- |
| `cap-8k` | #28: output cap of 8,192 tokens instead of 4,096 |
| `code-merge` | #28: chunk notes merged in code: each section's items joined in order, an item repeated word for word kept once with all its evidence; no merge prompt |
| `item-limit` | #28: one more prompt rule in each chunk's prompt: at most 5 items per section other than topics (topics already have at most 8) |
| `segments` | #115: one transcript line per recognizer segment (`--keep-asr-segments`); changes only the Audio8 cells |
| `split-lines` | #115: lines over 200 characters split at sentence ends into pieces of at most 200 characters; each piece's start is placed by its share of the line's characters, since saved turns have no time per sentence |
| `loop-stop` | #115: a reply stopped once the same quoted evidence timestamp comes 10 times in a row, cut after the first of them and its JSON closed; the run records that it was stopped |

`baseline` reruns today's recap on the same inputs, so the item counts in the rule below are measured on this run, not copied from the earlier pass. Each fix runs in its own process, one input after another.

Keep the simplest fix, or combination, with which every input completes, every cited timestamp matches a transcript line (no evidence dropped), peak MLX memory stays under 9 GB (10^9 bytes), and no input that completed under `baseline` loses more than 10% of its items (the sum of all sections' items). Simplest means fewest fixes combined; between equals, the project owner chooses. If no single fix passes, combinations of the fixes that come closest are run next. `scores.py` reports each part of the rule per fix. Every setup in steps 2 and 3 uses the chosen fix. The chosen fix is recorded as a change to this plan before step 2 starts.

### Step 2: measure cost on one-hour calls

Run each setup on the one-hour real calls and record, per stage: wall time, peak memory (`/usr/bin/time -l`), and whether the recap finished with readable JSON. A setup whose total time exceeds 30 minutes or whose peak exceeds 9 GB fits no cell and goes no further. Stages are shared across setups where they can be: each recognizer and diarizer runs once per call, and each recap setup reads their saved output.

### Step 3: measure quality on the setups that remain

- Grade each remaining setup's recaps of the synthetic calls on decision 23's four levels (full, harmless, partial, wrong or absent), blind from lettered sheets that hide which setup wrote each recap. The score is the number of the 9 fixed fact checks graded full or harmless with a supporting cited line (decision 20's safe-and-cited count; higher is better), summed over every graded input, with each input's count shown beside the total. The project owner spot-checks every grade that decides a cell.
- Completion and quality are reported separately: how many calls a setup finished, and its grades over the recaps it finished.
- Once the real-call answer keys exist, grade the cell winners and runners-up on them too; until then, a cell's winner is provisional.

### Result

One table of every setup: total time, time per stage, peak memory, completion, and quality. For each cell, the setup with the most safe-and-cited facts among those that fit it and finish every call; ties go to the lower memory, then the shorter time.

### Changes to the plan

None.

## Results

Pending.

**Limits.** Until the real-call answer keys exist, quality comes from two short synthetic calls, so a cell's winner may change once real calls are graded. Time and memory are measured on one machine.

## Runtime and memory

Pending.

## Decision

Pending.

## Open questions

- How many of the 16 saved calls are close enough to one hour to time on, and whether to scale shorter calls' times instead.
- Which thinking budget sizes to try beyond 2,048 tokens.

## Where this ran

Pending.

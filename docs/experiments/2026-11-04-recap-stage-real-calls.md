# 2026-11-04: recap stage, then whole pipelines, on real calls

**Status:** mechanical pass on all 16 calls done (below); grading, screening and the keys are not. A screening step against Amie's output comes first; Stage A's decision and Stage B need hand-written answer keys. Stage B's pipelines and rule are fixed, and its recap setting follows from Stage A.

**Outcome:** pending

<!--
This file is the plan, committed before any run. Results and the sections after them are filled in as the experiment goes.
-->

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `uv sync --locked --project experiments/recap-stage`; the first run downloads the pinned recap model |
| Run everything | `experiments/recap-stage/run.sh "$TRANSCRIPTS" "$OUT"` (`--variants A0,A1` runs only those) |
| Check saved results without models | `uv run --locked --project experiments/recap-stage python experiments/recap-stage/scores.py "$OUT"` rebuilds the mechanical tally below from the saved `run.json` files |

- **It needs:** `TRANSCRIPTS`, a folder of saved labeled transcripts, one `<call>.json` per call, each a JSON list of lines like `[00:01:05] Speaker A: ...`. They come from full Whisper with Mandarin declared, Sortformer, word attachment and one line per Whisper segment, and are kept in the private review dataset. `OUT` must be outside the repository; the script refuses a folder inside it.
- **It writes:** for each call, `OUT/<call>/inputs.json` (the transcript's SHA-256) and `OUT/<call>/<variant>/{notes.json,summary.md,run.json}`, where `run.json` holds each reply, its timing, peak MLX memory and the evidence check; and the tally in `OUT/scores.json`: per variant, the calls with valid notes, the calls not run, how the others failed (a reply cut off in a chunk or in the merge, a thinking reply still reasoning at the cap, or JSON that closes but is invalid), and the citation counts.
- **Takes about:** not timed as a whole. Each call's variants run one after another in one process, which loads the model once.
- **By hand:** the screening against Amie, the answer keys and the grading, as the plan below describes.
- **Expect to differ:** timings and memory. Decoding is greedy, so text should repeat on the same machine and MLX build.

Variants that already finished are skipped (`run.py --force` reruns one call's variants), and `run.py` refuses an output folder holding recaps of a different transcript. A1 is reported as "not run" when its prompt is over 32,000 tokens (`--max-prompt-tokens`), not shortened. Variants A0, A0-noise, A1, A2 and A3 are implemented, with the recap model pinned to the pipeline's revision; A4 and A5 are added after the plan's table names the A4 models and Stage A's winners. Tests, on generated transcripts with a fake model: `tests/experiments/test_recap_stage.py`.

## Question

Which full pipeline gives the most correct, correctly attributed and checkable meeting notes (decisions and action items) from a real call, within an M2 Pro with 16 GB and a reasonable wait?

- **Decision it informs:** whether the saved-audio pipeline's default recap model, prompt and chunking change, and whether Turbo + Who ever replaces full Whisper + Sortformer as the default. Both are decided on the final notes, not on transcript or speaker error alone.
- **Expected result:** the recap stage changes the notes more than the recognizer or diarizer does, and splitting a long transcript into chunks and merging their notes loses owners and items. If no recap variant beats a change to the prompt that shouldn't matter, the recap stage isn't the lever and Stage B decides alone.
- **Builds on:** the four [synthetic-collection summaries](2026-11-02-synthetic-collection-recaps.md) on `main` ([recognition](2026-11-02-synthetic-collection-recognition.md), [speakers](2026-11-02-synthetic-collection-speakers.md), [silence](2026-11-02-synthetic-collection-silence.md), recaps). They showed that component scores don't predict the notes (7/9, 6/9 and 6/9 facts for three inputs), that a diarizer putting two people under one label costs the recap the item's owner, and that the recap model and prompt were never varied. Tracked in #28 and #47.

## Why this replaces component ranking

- Turbo and full Whisper trade wins call by call, and Who and Sortformer trade wins by speaker count and overlap, so a component score doesn't say which pipeline gives better notes.
- The recap stage ran with one model, one prompt, greedy decoding and thinking off in every test.
- The synthetic calls were short, so most never used the chunk-and-merge path that long real calls need.
- The recap evidence is 12 facts from three calls, graded once by a grader who knew which version was which.

## Plan

- **Input:** real calls, 16 of them, mostly Mandarin, from 16 to 154 minutes, one mono track, with 2 to 7 speaker labels in Amie's transcript, which are its guesses and not counted speakers. They are in the private review dataset (the collection is described on the unmerged branch `feat/pipeline-baseline`, in `docs/amie-collection.md`). Nothing from them is in this repository. Results here say Speaker A/B/C and describe calls by length and kind.
- **Amie:** Amie is a commercial meeting-notes app. Its own transcript and summary for each call, copied from the app, are the reference in the screening step below. They are a reference, not ground truth: Amie's transcript is machine-made, its speaker labels are guesses, and whether the transcript was hand-corrected and which template the summary used are unknown. The export has no timestamps. Once hand-written keys exist, Amie is graded as one more candidate (B3).
- **Answer key:** written by the project owner from listening, for the calls the screening step flags, and before looking at any pipeline output for those calls other than the screening's. 8 to 12 items per call: decisions, action items with owner, task and due date, and things whose final value changed. Each item has the time it is said, so a grader can check it. Stage A's decision and Stage B need at least 6 keyed calls, with at least two over 60 minutes. The calls are chosen and written down before anyone grades a key item.
- **Grading:** outputs are coded and shuffled, so the project owner, who grades, doesn't know which pipeline made which. Each key item is marked full, partial, missing or wrong. The grader also counts unsupported statements (invented or wrong) and wrong-owner statements. The pipeline's own evidence check confirms that each cited timestamp matches a transcript line. Whether that line supports the claim is judged by the grader on a sample, by listening. Amie's summary has no timestamps, so it has no citation measure.
- **Assumptions:** models already cached; one inference process at a time; the desktop in normal use for timed runs.

### Screening against Amie

Added before any run, so the owner can learn something without writing keys for all 16 calls. Each Stage A variant's recap is compared with Amie's summary and transcript on all 16 calls, and the result is labeled exploratory.

- **What it can show:** large differences, such as a variant that drops half of what Amie's summary lists, that fails to produce valid notes, or that is far slower or heavier. The mechanical measures need no reference: whether the JSON parses, whether each cited timestamp matches a transcript line, time, and peak memory.
- **What it can't show:** which pipeline is correct. A variant that is right where Amie is wrong looks like a miss, and Amie's own output can't be scored against itself, so it is out of the screening comparison.
- **Not decided yet:** how agreement with Amie's summary is scored (a model judge or by hand). That method and its prompt must be fixed and committed before the first screening run.
- **Use of the result:** it picks which variants and which calls go forward to hand-written keys. It does not advance a variant by itself and it does not change a default.

### Stage A: the recap stage on fixed inputs

Each real call is run once through full Whisper with the declared language, Sortformer and word attachment, with transcript lines split per Whisper segment. That labeled transcript is saved and every variant reads the same file, so any difference comes from the recap alone. Today's recap is Qwen3.5-9B 4-bit through MLX. It sends the model one prompt per 6,000-character chunk of the transcript and, when there is more than one chunk, a second prompt that merges the notes. It picks the most likely next word every time (greedy decoding), and the model's step-by-step reasoning mode (thinking) is off.

Variants change one thing from the baseline, in order of expected effect. They are not a grid.

| Run ID | Change from baseline | Why |
| --- | --- | --- |
| A0 | None: today's recap | Baseline |
| A0-noise | A change that shouldn't matter: reordered JSON keys in the prompt | Greedy decoding repeats exactly, so rerunning measures nothing. This measures the noise floor instead: how much the notes move for a trivial change |
| A1 | Whole transcript in one pass instead of chunk and merge | The merge may drop owners and items. Calls too long for the model's context and 16 GB are reported as not run, not shortened |
| A2 | Thinking on | Earlier errors reopened settled facts and misread corrections |
| A3 | Rewritten prompt: owner only when clear (otherwise "unknown"), a later value replaces an earlier one, output language stated | Earlier errors were wrong owners and a recap in the wrong language |
| A4 | Other MLX recap models whose peak memory stays under 9 GB, measured with the recap stage's recorded MLX peak on the longest call. A model that goes over is reported as not run | The model was never varied. The candidates and their pinned revisions are added to this table before the first A4 run |
| A5 | The winners of A1 to A4 together | Confirms they combine |

Controls:

- **C1:** Amie's transcript through the baseline recap, to separate its transcript quality from its summarizer.
- **C2:** the synthetic calls' exact turns through each variant, where the true transcript is known.

For the decision, a variant advances only if it beats A0 on key items fully correct with the right owner by more than A0-noise's spread, pooled over the keyed real calls, with no more wrong or unsupported statements. A tie goes to the cheaper setting.

### Stage B: whole pipelines

With the recap setting that won Stage A, compare end to end on the same keyed calls, with the same answer keys, blind grading and pass rule as Stage A, plus wall time and peak memory per call.

| Run ID | Pipeline |
| --- | --- |
| B1 | Full Whisper + Sortformer with the declared language and word attachment (the current default) |
| B2 | Turbo + Who (the fast option) |
| B3 | Amie's own transcript and summary (the same outputs as C1's input, graded as a finished product against the hand-written keys, not against itself) |
| B4 | Added only if Stage A shows owner errors come from merged speakers: B1 with a speaker-merge guard, described in the table before it runs |

What is fixed now, so Stage B isn't redesigned after seeing Stage A:

- the three pipelines above, the keyed calls and their answer keys, the grading steps, and the pass rule, which is Stage A's rule with "baseline" replaced by B1;
- B1 and B2 use whichever recap setting won Stage A, so they differ only in recognizer and diarizer.

What Stage A's result sets: the recap setting, and whether B4 exists. Both are written into this section as a dated change, committed before any Stage B run.

### What Stage A leaves for Stage B

Stage A is not finished until each of these is recorded here or in the private dataset:

- the recap setting that won, with its run ID, model revision and prompt text, committed as code;
- the saved labeled transcript for every keyed call, with its hash, so Stage B reuses it for B1;
- the noise floor from A0-noise, as a number of key items;
- the screening results against Amie, with the agreement method and prompt, and which variants and calls they sent forward;
- the answer keys and the shuffled-code mapping for grading, kept private, plus which calls were keyed and why they were chosen;
- the per-call time and peak memory for the baseline and the winner;
- any call that didn't fit a variant (A1 especially) and was reported as not run.

### What this leaves out

The digital-silence pause split, Breeze, the other diarizers, and the action-recovery benchmark in draft PR #31 (not on `main`) are not re-tested here.

### Changes to the plan

- **2026-11-04, before any run, while draft PR #59 was open:** added the screening step against Amie, made Amie the reference in screening and a candidate only against hand-written keys, moved the answer keys to the calls screening flags, and set A4's limit to 9 GB peak memory instead of "fits in 16 GB with room to spare". The limit was first 12 GB; it was lowered to 9 GB the same day because macOS by default lets the GPU use only about two-thirds of this Mac's 16 GB (roughly 10.7 GB, from general knowledge of Apple silicon, not read from MLX here), the system already holds about 3 GB, and the peak grows with transcript length, so a 154-minute call peaks higher than the short synthetic calls did. The project owner asked to use Amie's output as ground truth for now; the plan keeps it a reference because a machine-made transcript and summary can't tell us which notes are correct.
- **2026-12-03, before any key was written or any recap of those calls graded:** the screening against Amie is skipped, at the project owner's choice; the owner attended the calls. The keyed calls are chosen by length instead: the four calls the recap setup search times (50 to 58 minutes) and the two calls just over an hour (77 and 79 minutes), six calls with two over 60 minutes. The selection, its rule and its date are kept privately with the keys. The owner writes each key from memory and listening; afterwards Claude reads the transcript for items the key may miss, and each added item is kept only once the owner confirms it by listening, marked as added after the key was frozen ([#63](https://github.com/pomodorozhong/meeting-recap/issues/63)).

## Results

### Mechanical pass on all 16 calls (exploratory, 2026-11-06 to 07)

Run once on this Mac with `experiments/recap-stage/run.py` (this pull request's code, A0 to A3) on 16 saved real calls of 16 to 154 minutes. Each transcript came from full Whisper with Mandarin declared, Sortformer, word attachment and one line per Whisper segment, then every variant read that same file. This pass measures only whether the recap stage produces valid, citable notes. Nothing was graded for correctness, no answer keys exist yet, and Amie's output was not used. Every call was run with the language declared as Mandarin, whatever its actual language.

| Variant | Valid notes | How the others ended |
| --- | --- | --- |
| A0 (baseline) | 3 of 16 | 10 cut off in the merge reply, 2 cut off in a chunk reply, 1 invalid JSON that was not cut off |
| A0-noise (keys reordered) | 1 of 16 | 12 cut off in a chunk reply, 2 cut off in the merge reply, 1 invalid JSON that was not cut off |
| A1 (one pass) | 10 of 12 run | 4 not run (prompts of 37,000 to 59,000 tokens, over the 32,000 limit); 2 cut off |
| A2 (thinking on) | 0 of 16 | all 16 ran out of 16,384 tokens while still reasoning, before any JSON |
| A3 (rewritten prompt) | 2 of 16 | 12 cut off in the merge reply, 2 cut off in a chunk reply |

- **Cause of most failures:** a reply reaches the 4,096-token output cap, which is about 8,000 characters, and stops partway through its JSON. The merge reply is the usual one, because it must repeat every chunk's items. The cap is the pipeline's own (`MAX_TOKENS` in its summary stage), so the shipped recap would fail the same way on a call that needs a merge. The three baseline successes are the three shortest calls (two or three chunks each); every call of 37 minutes or more failed.
- **Noise:** a change that shouldn't matter, reordering the schema's keys, moved the baseline from 3 valid to 1 valid, and moved 10 merge-step failures to 12 chunk-step ones. The valid-notes rate is too low for A0-noise to serve as the noise floor the plan's pass rule needs.
- **Citations on the notes that were valid:** every timestamp matched a transcript line for A0, A0-noise and A3 (0 of 202 items lacked a supporting timestamp, none dropped). A1 had 5 of 245 items with no matching timestamp left, both calls over 76 minutes, and 33 cited timestamps dropped as not matching any line across 5 of its 10 valid calls.
- **Items per recap:** A1 gave 18 to 34 items per call. The valid chunked recaps, all of the three shortest calls, gave 25 to 49. No comparison of what those items say has been made.

Because most baseline recaps are not valid notes, a comparison of notes against answer keys cannot start from this pass. Only A1 gives notes on most calls, and it cannot run on the longest four.

**Limits.** To be filled in after grading. Known already: the keys are written by one person for a small set of calls, Amie's settings are unknown, and nothing here covers a call in a language or room outside this set. The mechanical pass ran once per variant with greedy decoding, so it shows no spread, and it says nothing about whether valid notes are correct.

## Runtime and memory

**Transcripts (full Whisper + Sortformer, one run per call, `--no-summary`):** 11 to 78 minutes for calls of 16 to 154 minutes, roughly half the call's length. The outer `/usr/bin/time -l` reported a maximum resident size of 1.1 to 3.7 GB, which does not include the model processes' GPU memory. Runs were one after another, with the Mac otherwise in use.

**Recap variants (peak MLX memory, wall time per call):**

| Variant | Peak MLX memory | Time per call |
| --- | --- | --- |
| A0, A0-noise, A3 | 6.9 to 8.0 GB, rising with the number of chunks | 1 to 17 minutes |
| A1 (the 12 calls it ran on) | 7.2 to 9.6 GB, rising with prompt length; the 31,000-token prompt peaked at 9.6 GB | 1.5 to 4 minutes |
| A2 | 6.9 to 7.0 GB | 8 to 17 minutes, all spent in the failed reasoning |

A1's 9.6 GB peak is above the 9 GB limit the plan sets for A4 models, which the plan measures on the longest call. Whether that limit still fits is for the plan to decide.

## Decision

Pending.

## Open questions

- Which MLX recap models stay under 9 GB peak memory? A4 can't start without pinned candidates.
- How long a call fits in one pass (A1) with the chosen model and prompt?
- How is agreement with Amie's summary scored in the screening step?
- How many calls can be keyed by hand? The decision needs at least 6.

## Where this ran

Pending.

- **Kept outside the repository:** the recordings, Amie's exports, the answer keys, the grading and every recap output.

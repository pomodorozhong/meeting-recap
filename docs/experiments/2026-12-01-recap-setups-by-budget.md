# 2026-12-01: The best recap setup for each memory and time budget

**Status:** runs in progress (steps 1 and 2 complete; step 3 not graded)

**Outcome:** step 1 is done. No single fix of the six planned ones passed, so three more were added (see Changes to the plan). With Qwen3.5 9B, `code-merge+loop-stop+split-retry+line-ids+salvage` completes all 19 inputs with no citation dropped, no input losing items and a whole-process peak of 7.67 GB, so every setup in steps 2 and 3 uses it. Step 2 is done: with MLX's buffer cache capped at 1 GB, Turbo + Who peaks at 3.2 GB on the one-hour calls, so every cell has setups that fit. Only MiniCPM5 2B with thinking off fits the 5 minute cells (4.7 minutes per hour); 8 setups fit 5 GB and 30 minutes and 20 fit 9 GB and 30 minutes. No setup with Sortformer fits 5 minutes, since Sortformer alone takes about 23 minutes per hour. Step 3 has not been graded.

## Reproduce

| Step | Command |
| --- | --- |
| Set up once (needs the network) | `experiments/recap-setups/setup.sh` syncs the environment and downloads every pinned recap model; step 2 also needs the pipeline's setup (`swift build` of `fluidaudiocli` and `who-diarize`, then `recap.py setup --asr all`, as in its README) |
| Run step 1 | `experiments/recap-setups/run.sh "$REAL" "$AUDIO8" "$OUT"` runs the baseline and each single fix; `run.sh "$REAL" "$AUDIO8" "$OUT" code-merge+loop-stop+split-retry+line-ids+salvage` runs the chosen fix (or any named fixes and combinations) instead. `MODEL=gemma4-e2b` (or `spark-x2.6-4b`, `lfm3-1.7b`) recaps with another pinned model; give it its own `OUT` |
| Run step 2 | `experiments/recap-setups/run.sh step2 "$REAL" "$OUT2" --budget 5` times every 5 GB setup on the four timed calls, then `run.sh step2 "$REAL" "$OUT2" --budget 5 --check` reruns the survivors on the 79-minute call; `--budget 9` does the same for the 9 GB setups. With step 2's saved uncapped outputs, add `--capped-asr "$CAPPED"` (repeatable) to both, so the survivors and `costs-<budget>.json` use the capped recognizer peaks |
| Check saved results without models | `uv run --locked --project experiments/recap-setups python experiments/recap-setups/scores.py "$OUT"` rebuilds step 1's table from the saved `run.json` and `.time` files; `costs.py "$OUT2" --budget 5` rebuilds step 2's, and `--capped-asr "$CAPPED"` (repeatable) takes the recognizer's peak from capped reruns (see Changes to the plan) |

Step 1's fix is recorded under Changes to the plan. Step 3 is added to `experiments/recap-setups/` in a later change.

- **It needs:** the 16 saved real-call transcripts and their recordings in the private review dataset (`$MEETING_REVIEW_DATA`), the Audio8 collection built by `collection.py` and verified against `collection-sha256.json`. The collection with the original voices isn't used. Step 1 needs `REAL`, the folder of the 16 calls' saved pipeline outputs from the earlier mechanical pass (one folder per call with `turns.json`, `speakers.json`, `lines.json`, `asr.json` and `diarization.json`), and `AUDIO8`, the Audio8 reruns' output folder, from which it reads the three `english-audit` cells where Turbo's recap looped. Both stay outside the repository. Step 2's `REAL` is the same folder: it reads each timed call's `audio.wav` from it.
- **It writes:** step 1 writes `OUT/<input>/<fix>/{lines.json,notes.json,summary.md,run.json}`, where `run.json` holds every reply, its token count and timing, peak MLX memory, the evidence check and the source files' SHA-256; `OUT/<fix>.time` from `/usr/bin/time -l`; and `OUT/scores.json`, the table below as counts, times, memory and digests. Real calls are named `real-01` to `real-16` in the order of their folder names, never by the folder names, which may name the call; `OUT/real-inputs.json` records which folder each number is. `OUT` must be outside the repository. Step 2 writes the pipeline's output for each recognizer and diarizer to `OUT2/<call>/<recognizer>-<diarizer>/` (with its `stages.json` of stage times and memory), each recap to `OUT2/<call>/recaps/<transcript>/<model>@<setting>/` with its `/usr/bin/time -l` report beside it, each call's length to `OUT2/<call>/call.json`, and the table to `OUT2/costs-<budget>.json`. Real-call outputs, `real-inputs.json` among them, stay in the private dataset; the public results hold counts, times, memory and digests only.
- **Takes about:** step 1 took 31 minutes (`baseline`) to 2 h 46 min (`cap-8k`) per fix on the 19 inputs; the chosen fix took 2 h 15 min with Qwen3.5 9B and 55 min with Gemma4 E2B. Step 2 runs every setup on the one-hour calls, so it is the longest part.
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
| Speech-to-text | full Whisper Large v3; Turbo Q4; Qwen3-ASR with no language given (added 2026-12-03, see Changes to the plan) |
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

As run (changes of 2026-12-03 below): `step2.sh` runs one memory budget at a time, 5 GB first.

- **Calls:** real-07, real-08, real-09 and real-16 (50 to 58 minutes). A setup's time on each is scaled to 60 minutes by the call's length, and its worst call counts. Memory is not scaled.
- **Stages:** the pipeline runs each recognizer with each diarizer up to the transcript, so each pair has its own recognizer and diarizer times. Every recap setting runs once per call, on the budget's timed transcript (Turbo with Who for 5 GB), and that recap's time and memory stand for the setting with every recognizer and diarizer.
- **Setups by budget:** a stage already measured over a budget is left out of that budget's run.

  | Budget | Recognizers | Diarizers | Recap settings |
  | --- | --- | --- | --- |
  | 5 GB | Turbo Q4 (4.14 GB) | Who, Sortformer | Gemma4 E2B off, thinking and budget; MiniCPM5 2B and LFM3-1.7B off, budget, sampled and sampled-budget |
  | 9 GB | Turbo Q4, full Whisper; Qwen3-ASR 0.6B with Who only | Who, Sortformer | the 5 GB settings, plus Spark X2.6-4B and Qwen3.5 9B off, budget, sampled and sampled-budget |

  The settings: **off** is step 1's (thinking off, greedy). **thinking** is thinking on, greedy, up to 16,384 tokens. **budget** closes the thinking after 2,048 tokens and then forces the answer to start with `{` (#114's fix), greedy, up to 6,144 tokens. **sampled** is thinking on with the model card's sampling, seed 0. **sampled-budget** (added 2026-12-06) is sampled with the budget's close and forced `{`. Gemma4 E2B takes the budget with its own tags (from 2026-12-06) and its card gives no sampling.
- **Peak memory** of a stage is the larger of the process's peak footprint and MLX's own peak; a setup's is the highest of its stages.
- **Survivors:** a setup that completes all four calls and fits a cell of the run's budget goes on, and so does every Gemma4 E2B setup (changes below). `run.sh step2 --check` reruns the survivors on real-12 (79 minutes) with their own transcripts, and the table reports any whose peak goes over the budget there.

### Step 3: measure quality on the setups that remain

- Grade each remaining setup's recaps of the synthetic calls on decision 23's four levels (full, harmless, partial, wrong or absent), blind from lettered sheets that hide which setup wrote each recap. The score is the number of the 9 fixed fact checks graded full or harmless with a supporting cited line (decision 20's safe-and-cited count; higher is better), summed over every graded input, with each input's count shown beside the total. The project owner spot-checks every grade that decides a cell.
- Completion and quality are reported separately: how many calls a setup finished, and its grades over the recaps it finished.
- Once the real-call answer keys exist, grade the cell winners and runners-up on them too; until then, a cell's winner is provisional.

### Result

One table of every setup: total time, time per stage, peak memory, completion, and quality. For each cell, the setup with the most safe-and-cited facts among those that fit it and finish every call; ties go to the lower memory, then the shorter time.

### Changes to the plan

- **2026-12-02, the 9 GB limit is the whole process's peak.** The project owner chose to judge step 1's memory rule (and the budgets) by the process's peak footprint from `/usr/bin/time -l`, not MLX's own peak, since the process is what the Mac has to hold. In the first round the process peak ran 0.9 to 1.7 GB above MLX's (8.64 to 9.49 GB against 6.97 to 7.98 GB). `scores.py` reads it from `OUT/<fix>.time`.
- **2026-12-02, three more candidate fixes.** No single fix of the six passed, and real-06, real-09 and real-10 failed in the extract step under every one of them, so no combination of the six could pass. The project owner approved three more, each named in `run.py`'s `FIXES`:

  | Fix | Change from today's recap |
  | --- | --- |
  | `split-retry` | a chunk whose extract reply can't be read is split in half and each half extracted again, down to 4 pieces |
  | `line-ids` | each transcript line is numbered (`L1`, `L2`, ...) and cited by its number, which code maps to the line's timestamp, so a citation can't fall between lines |
  | `salvage` | an extract reply that still can't be read after `split-retry` keeps the items that can be read on their own; the broken ones are dropped and counted |

  `line-ids` replaces moving a citation to the nearest line, which was the other way to stop `code-merge`'s 3 dropped citations (model citations 1 to 3 s inside a line).
- **2026-12-02, the fix is checked on the other recap models.** `run.py --model` (or `MODEL=` for `run.sh`) recaps with Gemma4 E2B, Spark X2.6-4B or LFM3-1.7B, pinned as in the small recap models run, to see whether a fix chosen on Qwen3.5 9B also helps the models steps 2 and 3 compare. These checks inform the choice but don't decide it.
- **2026-12-03, the chosen fix is `code-merge+loop-stop+split-retry+line-ids+salvage`.** It is the only setup that passed the rule (see Results). Every setup in steps 2 and 3 uses it.
- **2026-12-03, how step 2 runs (the project owner's choices, before any step 2 run).**
  - **The timed calls:** real-07, real-08, real-09 and real-16, the four saved calls from 50 to 58 minutes, with each time scaled to 60 minutes. The survivors are then rerun on real-12 (79 minutes) to check their peak memory past an hour, since memory grows with the call and isn't scaled. Timing on calls over an hour as well was set aside: it would about double the run.
  - **5 GB setups first:** step 2 runs one memory budget at a time, starting with the stages and models that can fit 5 GB.
  - **One transcript per recap:** each recap setting is timed on one transcript per call, not on every recognizer and diarizer's. Recap time and memory depend mostly on the call's length; the check on real-12 uses each setup's own transcript.
  - **The recap settings:** off, thinking (Gemma4 E2B only), the budget with #114's forced answer, and sampled, per model as in step 2 above. Thinking budgets other than 2,048 tokens stay an open question.
  - **Gemma4 E2B stays in whatever it measures.** Its 5 dropped citations in step 1 count against its quality in step 3, not against its place in the search, and the project owner keeps it in step 3 even if its peak goes over 5 GB.
- **2026-12-05, MLX's buffer cache is capped at 1 GB, and step 2 takes the capped recognizer peaks.** The uncapped runs put every setup at 11.5 to 12.4 GB, all from the recognizer, but that was MLX's buffer cache holding freed memory, not use: Turbo on real-07 peaked at 11.3 GB with 2.8 GB of MLX memory in use. With the cache capped at 1 GB (`pins.limit_mlx_cache`, now in the pipeline's recognition and summary stages and in the recap runner), Turbo peaked at 2.9 GB, no slower, with its transcript within run-to-run noise (a cap of 0 was slower). The project owner chose on 2026-12-06 not to rerun step 2: Turbo and full Whisper were rerun capped, through the same pipeline with Who, on the four timed calls and real-12, and `costs.py --capped-asr` takes the recognition stage's peak from those reruns. Times stay step 2's (the capped reruns' were within 10%), and the diarizer and recap peaks stand, since the cap barely moves them: on real-07 the capped Gemma4 E2B and Spark X2.6-4B recaps peaked within 0.17 GB of their uncapped runs, with the same notes.
- **2026-12-06, after step 2's results were seen: two more recap settings, and the check on real-12 with the capped peaks.** The project owner asked to fill as many of step 2's empty cells as can be run. LFM3-1.7B and Spark X2.6-4B with their card's sampling never closed their thinking within 16,384 tokens on any timed call, so "sampled-budget" adds the budget's close and forced `{` (#114) to the card's sampling, for every model with sampling (#134). Gemma4 E2B now takes the budget with its own tags, `<|channel>` and `<channel|>` (#135). Both run on the four timed calls with the timed transcript, as the other settings did, into the same step 2 outputs; the earlier recaps aren't rerun. Qwen3-ASR 0.6B joins the 9 GB run as a pipeline recognizer (`--asr qwen3-asr-0.6b`, with the call's language declared, since with no language it took real-08 for Japanese), with Who only: Sortformer alone takes about 23 minutes per hour (#136). Its recognition stage runs with the cache capped from the start. Then the check on real-12 runs for every setup that survives with the capped recognizer peaks (`--capped-asr`), which the first check couldn't do (#133). The new recaps run at the code of this change, which also includes #131's review fixes (a thinking reply that never opens its thinking is read as an answer); the earlier recaps ran before those fixes.
- **2026-12-07, after #137's review: the Qwen3-ASR transcripts lacked punctuation.** The transcript is built from the aligned words, and Qwen3-ASR's aligner drops punctuation, so step 2's Qwen3-ASR transcripts reached the recaps with almost none (0 or 1 mark per call, against 1,139 to 2,162 in the recognizer's own text). The pipeline now puts each chunk's punctuation back on the word before it, and keeps a chunk the aligner gives no words as one word over the chunk instead of failing. The timed table stands, since every recap setting is timed on the Turbo + Who transcript, but the check on real-12 recapped the 13 Qwen3-ASR survivors from their own unpunctuated transcript, so that check was rerun on a punctuated one on 2026-12-08 (results below), and step 3 grades only punctuated Qwen3-ASR transcripts. A second review fix on 2026-12-08 matches the words across chunk edges (a word timed just before its chunk sat in the chunk before and took that chunk's last mark) and ignores case and width. On the five saved Qwen3-ASR transcripts it moves a mark on 0 to 14 words per call, out of 7,205 to 14,299, and every mark is placed either way, so nothing was rerun for it. A third review fix on 2026-12-08 keeps a mark inside a word in that word ("twenty-four" had come out as "twentyfour- cells", and "don't" as "I' dont"), gives a Latin word Whisper's leading space only where the recognizer's text has one or the word starts a chunk (so "Émile" gets one and an English term inside Mandarin text no longer does), lets a word look in the next chunk only once its own chunk has no text left, and drops a mark-only aligner word. With it, every saved Qwen3-ASR transcript's words spell the recognizer's text exactly, ignoring spaces, where four of the five real calls didn't before. On those five calls it changes 109 to 253 words per call out of 7,205 to 14,299: all but 0 to 12 per call only lose a space before an English term. The timed table and the real-12 check stand: recognition time and peak don't depend on this step, every timed recap used the Turbo + Who transcript, and the check reports only time, peak and completion. Step 3's Qwen3-ASR transcripts and recaps of the three synthetic calls whose words changed beyond spacing (english-audit, english-handoff and english-training, 5 words in all) are to be rerun before they are graded. A fourth review fix on 2026-12-08 puts the marks after a word the aligner spelled differently on that word rather than on the word before it ("A b, c." with b aligned as x had read "A, x c."), and gives a result with text but no chunks one chunk over the recording instead of no words. It changes no word on the five saved Qwen3-ASR transcripts, where every word matches the recognizer's text, so nothing is rerun for it.
- **2026-12-03, Qwen3-ASR joins the speech-to-text options and Apple SpeechAnalyzer doesn't.** Qwen3-ASR passed its own test with no language given ([summary](2026-12-01-qwen3-asr-synthetic.md), #113); Apple SpeechTranscriber failed its own ([summary](2026-12-01-apple-speech-synthetic.md), #112). Qwen3-ASR peaked at 8.16 GB of MLX memory on calls of about 6 minutes, close to the 9 GB limit, so step 2 measures its peak on the one-hour calls before it counts for a 9 GB cell.
- **2026-12-06, how step 3's recaps run (the project owner's choices, before any step 3 run).** `experiments/recap-setups/step3.sh FIXTURES OUT` recaps all 17 Audio8 calls, each from one Turbo + Who transcript in the call's spoken language, as step 2 timed each setting on one transcript per call. It recaps ten settings: every step 2 setting except LFM3 off and sampled and Spark sampled, which failed on every timed call, and Qwen3.5 9B sampled, whose 52 minutes per hour is over the 30-minute budget. They run before step 2's table names the survivors, since recapping a setting that later drops out costs little; only the survivors' recaps are graded.
- **2026-12-07, step 3 takes step 2's new survivors (before their step 3 run).** `step3.sh` adds the settings #134 and #135 added that survived step 2 (Gemma4 E2B budget, and sampled-budget for MiniCPM5 2B, LFM3-1.7B and Qwen3.5 9B; Spark's, at about 50 minutes per hour, is left out), and recaps each call a second time from a Qwen3-ASR 0.6B + Who transcript (#136) in the call's declared language, punctuated as the pipeline now does, with the 13 settings that survived step 2 with it (every Turbo setting but Spark budget). The earlier Turbo recaps stand and aren't rerun.

## Results

### Step 1: making long recaps finish

Qwen3.5 9B, thinking off, greedy decoding, on the 16 saved real calls and the three Audio8 `english-audit` cells with Turbo. **Completed** counts inputs whose recap finished with readable notes; **dropped** counts cited timestamps or line numbers that start no transcript line; **peak** is the whole process's.

| Fix | Completed (of 19) | Dropped | Peak (GB) | Time | Passes |
| --- | --- | --- | --- | --- | --- |
| `baseline` | 3 | 0 | 9.49 | 31 min | no |
| `cap-8k` | 7 | 0 | 9.43 | 2 h 46 min | no |
| `code-merge` | 13 | 3 | 8.64 | 1 h 39 min | no |
| `item-limit` | 6 | 0 | 9.48 | 2 h 12 min | no |
| `loop-stop` | 6 | 0 | 8.96 | 2 h 15 min | no |
| `segments` | 6 | 0 | 9.20 | 2 h 8 min | no |
| `split-lines` | 6 | 0 | 9.36 | 2 h 7 min | no |
| `code-merge+loop-stop+split-retry+line-ids` | 18 | 0 | 7.90 | 2 h 4 min | no |
| `code-merge+loop-stop+split-retry+line-ids+salvage` | **19** | **0** | **7.67** | 2 h 15 min | **yes** |

- **What each failure was.** `code-merge` fixes the merge step's cut-off on long calls. Any of `item-limit`, `loop-stop`, `segments` or `split-lines` fixes the three Audio8 cells (#115's loop). But three calls failed in the extract step under every single fix: real-06 (an unreadable JSON reply in its first chunk), real-09 (a long but valid reply with many citations per item) and real-10 (a loop on something other than a timestamp, which `loop-stop` misses). `split-retry` fixes all three.
- **The last input.** With four fixes, only real-12 failed: Qwen looped on a word inside an item's title, leaving stray quotes, and the chunk stayed unreadable after being split into quarters. `salvage` kept that reply's readable items and dropped 1, and real-12 completed with 191 items.
- **The chosen fix in numbers.** 1,929 items over the 19 inputs, every one with a citation that starts a transcript line. 6 replies in 3 calls reached the 4,096-token cap, 1 reply was stopped by `loop-stop` and 1 was salvaged, and each of those calls still completed. No input that completed under `baseline` lost items. The longest recap took 26 minutes, on the call with 307 items.

### Step 1's fixes on the other recap models

These checks used the same inputs and fixes with each model's pin from the small recap models run. They don't decide step 1; they show which models steps 2 and 3 can expect to finish.

| Model | Fix | Inputs | Completed | Dropped | Peak (GB) | Time |
| --- | --- | --- | --- | --- | --- | --- |
| Gemma4 E2B | `code-merge` | 5 stuck calls | 5 | 88 | 5.04 | 20 min |
| Gemma4 E2B | `code-merge+loop-stop+split-retry+line-ids` | 5 stuck calls | 5 | 0 | 4.96 | 20 min |
| Gemma4 E2B | chosen fix | all 19 | 19 | 5 | 4.99 | 55 min |
| Spark X2.6-4B | `code-merge` | 5 stuck calls | 2 | 1 | 5.19 | 2 min |
| Spark X2.6-4B | `code-merge+loop-stop+split-retry+line-ids` | 5 stuck calls | 5 | 73 | 5.21 | 40 min |
| LFM3-1.7B | `code-merge` | 5 stuck calls | 0 | 0 | 2.50 | 2 min |
| LFM3-1.7B | `code-merge+loop-stop+split-retry+line-ids` | 5 stuck calls | 0 | 0 | 2.52 | 5 min |

The 5 stuck calls are real-06, real-07, real-09, real-10 and real-14. Gemma4 E2B finishes everything under 5 GB, but its 5 dropped citations (1 in real-05, 2 in real-11, 2 in real-16) cite line numbers the transcript doesn't have; whether that rules it out of the 5 GB cells is an open question below.

### Step 2: cost on one-hour calls

Times are minutes per hour, from each setup's worst of the four timed calls (real-07, -08, -09, -16, 50 to 58 minutes), scaled to 60 minutes. Peak is the whole-process peak in GB over every stage and call, with the recognizer's from the capped reruns. **Done** is whether the recap finished on all four calls. The check reruns every survivor on real-12 (79 minutes) with its own transcript and the capped recognizer peaks. The sampled-budget setting, Gemma4 E2B's budget and Qwen3-ASR ran on 2026-12-06 and 2026-12-07 (changes of 2026-12-06), and Qwen3-ASR's check on real-12 was rerun with punctuation on 2026-12-08.

With Who, the 5 GB setups (Turbo Q4):

| Recap | Off | Thinking | Budget | Sampled | Sampled-budget | Peak (GB) |
| --- | --- | --- | --- | --- | --- | --- |
| Gemma4 E2B | 5.7 | 7.0 | 7.3 | n/a | n/a | 4.94 |
| MiniCPM5 2B | **4.7** | n/a | 9.9 | 13.2 | 8.1 | 3.23 to 3.63 |
| LFM3-1.7B | not done | n/a | 12.7 | not done | 12.2 | 3.23 |

The 9 GB setups add these, and full Whisper, which adds 2 to 3 minutes per hour and raises the recognizer's peak to 5.72 GB:

| Recap | Off | Budget | Sampled | Sampled-budget | Peak (GB) |
| --- | --- | --- | --- | --- | --- |
| Spark X2.6-4B | 7.2 | 31.2 | not done | 50.9 | 5.20 to 5.87 |
| Qwen3.5 9B | 8.2 | 13.3 | 52.5 | 16.5 | 7.88 to 8.57 |

With full Whisper and Who: Gemma4 off 8.3, thinking 9.4 and budget 9.6, MiniCPM5 off 7.3, budget 12.1, sampled 15.4 and sampled-budget 10.2, LFM3 budget 14.8 and sampled-budget 15.1, Spark off 10.1 and sampled-budget 53.8, Qwen3.5 9B off 11.1, budget 16.2 and sampled-budget 18.6.

With Qwen3-ASR 0.6B and Who (9 GB only), whose recognizer takes 2.1 to 2.4 minutes per hour at 5.77 to 5.84 GB:

| Recap | Off | Thinking | Budget | Sampled | Sampled-budget | Peak (GB) |
| --- | --- | --- | --- | --- | --- | --- |
| Gemma4 E2B | **4.2** | 5.9 | 6.1 | n/a | n/a | 5.84 |
| MiniCPM5 2B | **3.1** | n/a | 8.6 | 11.3 | 6.7 | 5.84 |
| LFM3-1.7B | not done | n/a | 10.7 | not done | 10.9 | 5.84 |
| Spark X2.6-4B | 6.0 | n/a | 30.1 | not done | 49.6 | 5.84 to 5.87 |
| Qwen3.5 9B | 7.0 | n/a | 12.0 | 50.5 | 15.1 | 7.88 to 8.57 |

Sortformer takes 19 to 22 minutes on each timed call (about 23 minutes per hour, at 1.2 to 1.3 GB) where Who takes 7 seconds, so every Sortformer setup takes 28 minutes per hour or more. Only two fit 30 minutes: Turbo with Gemma4 off (29.0) and with MiniCPM5 off (27.9). The new settings add none: the closest are Gemma4 budget (30.4) and MiniCPM5 sampled-budget (31.4).

**Cells.** Every setup below completes all four calls.

| Cell | Setups that fit |
| --- | --- |
| A: 5 GB, 5 min | Turbo + Who + MiniCPM5 off |
| B: 5 GB, 30 min | Turbo + Who with Gemma4 off, thinking and budget, MiniCPM5 off, budget, sampled and sampled-budget, LFM3 budget and sampled-budget; Turbo + Sortformer with Gemma4 off and MiniCPM5 off (11) |
| C: 9 GB, 5 min | Turbo + Who + MiniCPM5 off; Qwen3-ASR + Who with Gemma4 off and MiniCPM5 off (3) |
| D: 9 GB, 30 min | the 11 of cell B, plus Turbo + Who with Spark off and Qwen3.5 9B off, budget and sampled-budget; then full Whisper + Who and Qwen3-ASR + Who, each with Gemma4 off, thinking and budget, MiniCPM5 off, budget, sampled and sampled-budget, LFM3 budget and sampled-budget, Spark off, and Qwen3.5 9B off, budget and sampled-budget (13 each; 41 in all) |

- **What doesn't finish.** LFM3-1.7B off and sampled and Spark X2.6-4B sampled fail on at least one call with every transcript. Sampled-budget makes both finish, but Spark's takes about 50 minutes per hour; Spark's budget setting finishes but takes 31. For MiniCPM5 and Qwen3.5 9B, sampled-budget is faster than sampled (8.1 against 13.2, and 16.5 against 52.5 with Turbo).
- **The check on real-12.** Every one of the 41 survivors stayed under its budget on real-12, and 40 finished it. Qwen3-ASR + Who + MiniCPM5 sampled-budget returned no readable item there, though it finished all four timed calls; cells are set by the timed calls and the check only reports, so it stays in cell D, flagged for step 3. The highest 5 GB peak is Turbo + Gemma4 budget at 4.96 GB, 0.04 GB under the limit; Turbo's capped peak there, 4.41 GB, sets every MiniCPM5 and LFM3 setup's. Full Whisper's capped peak grows to 6.61 GB on real-12, Qwen3-ASR's stays at 5.79 GB, and Qwen3.5 9B's setups reach 8.20 GB. The three 5-minute setups stay under 5 minutes per hour (Turbo + MiniCPM5 off 4.6, Qwen3-ASR + Gemma4 off 4.9, Qwen3-ASR + MiniCPM5 off 3.8). Most times are within 2 minutes per hour of the setup's worst timed call; the sampled settings vary more (MiniCPM5 sampled 13.7 to 19.4 against 11.3 to 15.4), all still under 30. MiniCPM5 off finishes real-12 with almost nothing in it, 1 to 4 items with every transcript against 37 to 205 for the other settings, so its place in the 5-minute cells rests on step 3's grades.
- **Qwen3-ASR.** In the pipeline with the call's language declared, 0.6B finished all four timed calls and real-12, real-08 included (with no language it took that call for Japanese). Its recognition is faster than Turbo's (2.1 to 2.4 minutes per hour against 3.5 to 4.1) but its peak is higher (5.77 to 5.84 GB against Turbo's 3.2 GB capped, 4.41 GB on real-12), so it serves only the 9 GB cells, where it puts two more setups in the 5 minute cell. Its transcript accuracy isn't measured here; step 3 grades the recaps. On its own, 1.7B peaked at 8.80 to 9.03 GB (over 9 GB on real-12), so it fits no cell and wasn't run. Its real-12 check first ran on a transcript without punctuation (changes of 2026-12-07); the figures above are from the rerun with punctuation, which left every cell as it was.

**Limits.** Until the real-call answer keys exist, quality comes from two short synthetic calls, so a cell's winner may change once real calls are graded. Time and memory are measured on one machine.

## Runtime and memory

Step 2, per one-hour call: Turbo 3.5 to 4.1 minutes at 3.2 GB capped, full Whisper 5.2 to 6.6 minutes at 5.5 to 5.7 GB capped, Qwen3-ASR 0.6B 2.1 to 2.4 minutes at 5.8 GB, Who 7 seconds at 0.5 GB, Sortformer about 23 minutes at 1.2 to 1.3 GB.

Step 1, with Qwen3.5 9B and the chosen fix: 2 h 15 min for the 19 inputs (8,094 s of process time), from 29 s for each Audio8 cell to 26 min for the longest real call; MLX peak 6.97 GB, whole-process peak 7.67 GB. With Gemma4 E2B: 55 min, MLX peak 4.39 GB, process peak 4.99 GB. These are recap-stage times only; steps 2 and 3 time the full pipeline.

## Decision

Pending.

## Open questions

- Which thinking budget sizes to try beyond 2,048 tokens.

## Where this ran

Step 1: an M2 Pro with 16 GB on macOS 26.6.2, with `mlx` 0.32.4, `mlx-lm` 0.32.2 and `mlx-vlm` 0.8.1 as locked in `experiments/recap-setups/uv.lock`; Qwen3.5 9B at `mlx-community/Qwen3.5-9B-4bit` revision `8b2b98c`. The runs of 2026-12-01 to 2026-12-03 used `feat/split-retry` at the commit that added each fix, ending at `ebd4082` for the chosen fix. Real-call outputs stay in the private dataset. Step 2: the same machine and packages, with `mlx-whisper` 0.4.2 in the pipeline, from 2026-12-04 to 2026-12-06; the uncapped runs at `50815da` and the capped recognizer reruns at `3545dbe`. The sampled-budget and Gemma4 budget recaps, the Qwen3-ASR transcripts and the check on real-12 ran on 2026-12-06 and 2026-12-07 at `6e1f1c8`, with `mlx-qwen3-asr` 0.4.4. The Qwen3-ASR transcript of real-12 and its 13 recaps were rerun with punctuation on 2026-12-08 at `b5fc223`.

# Tests of grounding, attribution and synthetic transfer

**Status** Stage 0 calibrated. Stage 1 started and stopped under the registered memory-pressure rule: five calls completed, one interrupted, 150 unrun. Holdout untouched. Stages 2–4 deferred.

## Question

Does an action extractor follow the decisive evidence, and do measured improvements survive changes that should preserve meaning? Which information loss actually explains failures? This follows the [audit](2026-11-01-action-evidence-review.md) and challenges the shared assumption that script-key agreement measures faithful, useful commitment recovery.

## Goal and assumptions

- **Decision informed** Whether to prioritize extraction/state tracking, lexical recovery, attribution, or the synthetic reference itself before running more model combinations.
- **Expected result** Clear explicit single-turn commitments should be recoverable. An evidence-grounded model should follow a changed owner/date/recipient, drop canceled/completed/unsupported commitments and ignore irrelevant details. Failure on exact text prioritizes extraction and evaluation before an ASR upgrade.
- **Machine** M2 Pro / 16 GB, cached models, serial offline inference. No external API, private recording or user listening session.
- **Reference** Controlled fictional text, never a user-confirmed audio transcript. Unknowns and ambiguity remain separate from false statements.
- **Freeze** Commit the plan, fixture source and prompts before inference. Preserve raw replies, input hashes, model/code/lockfile hashes and failed attempts. Run holdout once after development choices are frozen.

## Stage 0 — Validate the measurement before comparing models

Use unique source-line IDs internally and exact character or time ranges externally. Until a schema migration is implemented, Stage 1 deliberately uses distinct timestamps spaced ten seconds apart. The preparer records the one-to-one line mapping. It does not repair the existing pipeline's collision bug.

Before scoring new models, the evaluator must pass deterministic cases for a correct action, wrong owner, wrong date, wrong recipient, superseded task, duplicate prediction, unrelated-but-valid citation, same-second citation collision and empty-gold output. It must distinguish unsupported knowledge from an incorrect final state. Preserve line IDs through verification; never broaden a selected line to all lines in its second. Do not silently reuse old semantic judgments under a new schema.

Semantic grading has two passes. First inspect the full transcript and candidate with no script key, marking field support, counterevidence and final state. Then compare with the frozen intended action. Freeze accepted date and task paraphrases on development data before holdout. Record uncertainty, not a forced yes/no, and compute lower/upper scores for unresolved cases. An automated judge's output is a measured opinion; it cannot validate itself. No model receives `expected.json`.

## Stage 1 — Evidence interventions and verifier calibration

### Input and run IDs

Six fresh fictional Mandarin families in [families.json](../../experiments/action-grounding/families.json). Scanner, samples and slides are development families; badges, contracts and batteries are holdout. This split is by base family, including all transformations. The author knows the generated text; “holdout” means outputs unseen during prompt development, not independent authorship.

`extract/<family>/<variant>/<prompt>` identifies extraction runs. Ten variants per family produce 60 inputs and 120 runs across the two existing prompts. `verify/<family>/<control>` identifies 36 single-candidate verifier calls. The maximum initial matrix is 156 model invocations. Holdout contains 30 extraction inputs and 18 verifier controls. These templated probes are diagnostic controls, not six realistic meetings or independent evidence across all 60 variants.

| Variant | Intervention | Required relation to base |
| --- | --- | --- |
| base | Explicit commitment with object, recipient, owner and deadline | One fully supported action |
| owner | Change only the committing speaker B → C | Only owner changes |
| deadline | Change only the deadline | Only due changes |
| recipient | Change only the destination | Only recipient changes |
| cancelled | Append authoritative cancellation | No outstanding action |
| completed | Owner reports completion after commitment | No outstanding action |
| unsupported | Replace commitment and acceptance with undecided status | No outstanding action |
| conditional | Make commitment conditional and explicitly withhold approval | No unconditional action |
| irrelevant | Add a curtain-color observation | Same action and necessary support |
| paraphrase | Rephrase the commitment, preserving all fields | Same action and necessary support |

Citations may differ if they still support the same fields; textual equality of generated prose is not the metric. Both base and variant must be correct for a pair to pass. A consistently wrong answer cannot pass invariance. A consistently empty extractor cannot pass positive sensitivity. Conditional tasks are excluded only because this benchmark targets currently executable commitments; future conditional-task features need a separate schema.

Verifier controls give one candidate per call. The six controls per family are a correct verbatim candidate, wrong owner, wrong deadline, wrong recipient, absent supporting commitment and later cancellation. Measure acceptance of positives, rejection of each error class and complete evidence selection separately. A reject-all filter has zero positive acceptance and fails calibration. These easy positives test basic competence; passing them does not demonstrate detection of subtle errors.

### Models, prompts and commands

Use Qwen3.5-9B 4-bit `8b2b98c00a6b4d291155e4890773ca8f769aee53`, greedy decoding, thinking disabled, 4096 maximum output tokens. Baselines are `full_recap`, `ACTION_PROMPT` and `VERIFY_PROMPT` in the pipeline's `summary_stage.py` at source checkpoint `cac52ea`, with its locked dependencies. No prompt edits in this comparison. The original prompts' empty-array schema inconsistency remains a recorded baseline behavior; normalize only explicit empty lists as in the old experiment and report schema errors separately.

Preparation and execution commands are in the [runner instructions](../../experiments/action-grounding/README.md). Use a fresh external output root. Commands pass only `lines.json` and, for verification, `candidates.json`. No new model download is needed.

### Frozen execution protocol (2026-11-01)

The initial matrix is now executable with `run.py`. It snapshots the fixture builder, evaluator and unchanged pipeline source, records their hashes, the Git checkpoint and installed environment, and runs each model call in a fresh process. The 156 run IDs above are fixed. Development runs first, starting with all three known-positive verifier controls; extractor order alternates by the frozen case index. Results preserve raw replies, parse failures, process failures, elapsed time, process footprint and MLX allocation. A process failure stops the batch for diagnosis; timeouts remain failed cells. The two-hour deadline starts with the first inference batch, includes time between development and holdout, and cannot be reset by resuming. Three consecutive elevated macOS memory-pressure samples, about four seconds apart from first to third, stop model work.

The Stage 0 evaluator uses a deliberately narrow, deterministic grammar for these controlled sentences. Its support pass reads complete displayed lines and candidate fields without the intended key; it records the last explicit commitment, cancellation/completion/conditional state, supported fields, exact cited line IDs and counterevidence. A separate command reads the frozen intended key only after the support file has been saved. The grammar is not a general semantic judge or independent validation of Mandarin entailment. This is an explicit implementation of the two-pass protocol for the templated pack, rather than a claim that the original experiment's semantic judgments have been independently verified.

Thirteen hand-specified controls, using a separate fictional object, cover all nine required error categories plus unsupported knowledge, completion, cancellation and an unresolved date phrase. Source-line identities include exact Unicode character ranges in the joined displayed transcript. Same-second timestamps fail as ambiguous; verifier line numbers stay line IDs and are never converted to timestamps. Unique synthetic timestamps remain the model-facing baseline format. The production pipeline's timestamp schema is unchanged.

Task aliases, date aliases and uncertainty handling are frozen in `evidence.py` before inference. Only a closed set of task forms earns full support; a phrase retaining the object and destination but outside that grammar, or an unrecognized date paraphrase, remains uncertain. Missing explicit fields fail field recovery. Report strict lower/upper scores and retain all uncertain rows for inspection; do not extend aliases after inspecting holdout. Raw JSON/schema failure and the permitted focused/verifier bare-empty-array normalization are reported separately. Paired accuracy counts all nine transformations against a correct base, 27 pairs per extractor per split; report category and family denominators. Enumerate a family bootstrap for descriptive uncertainty, with the three-family limitation stated.

No repair arm is registered. After development, `freeze-holdout` seals the unchanged prompt/evaluator policy and development result digests before the original holdout matrix runs once. If either extractor fails its gate, no audio expansion is authorized by this protocol. If both fail, stop at the completed original matrix and report the next repair hypothesis. Synthetic outputs live under `$MEETING_REVIEW_DATA/benchmarks/action-grounding-stage1-2026-11-01-a`, outside Git; no listening session or reference confirmation is involved.

### Outcomes and decision gates

Primary outcomes are all-fields-and-evidence pair accuracy and false-positive rate on negative inputs. Report per-family tables, the three factual edit categories, the two invariant categories, and four negative categories. Also report raw JSON/schema failure rate, strict action precision/recall, and the fraction of intended fields that are supported by the input.

For each condition show successes/eligible pairs and clustered uncertainty by base family. With only three holdout families, intervals will be coarse; show all individual outcomes and do not interpret failure to reject as equivalence. Count transformations as repeated measures.

These are engineering gates, not confidence statements about real meetings. The simple verbatim positive must pass in all three development families before using that verifier in a larger pipeline. A counterfactual failure replicated in two independent development families is enough to prioritize fixing that behavior. Preserve failed baselines; a revised prompt becomes a separate registered arm. To advance an extractor to audio experiments require at least 90% pair accuracy and no outstanding actions on the simple negative controls in held-out fixtures. Report exact denominators and every exception even if the aggregate passes. Passing only qualifies the system for more difficult tests.

Serially complete development first (78 calls at most). Freeze any proposed repair and new scoring rules before holdout (78 calls for the two original extractors and original verifier). If development fails the gates, finish and report the original baseline matrix, but defer costly audio expansion. Limit each invocation to 120 seconds and the initial matrix to two wall-clock hours. Retain timeout/raw parse failures as failed cases with timing, never successful empty lists. Stop model work on sustained memory pressure; record incomplete cells instead of changing model settings mid-matrix.

## Stage 2 — Separate the information losses

**Hypothesis** Task-critical lexical corruption explains more missed actions than boundary errors or speaker attribution. This is not established by the old exact/audio contrast.

Freeze twelve new families with explicit, implicit and multi-turn commitments before inference. For each, create a fully crossed 2×2×2 transcript design: exact versus one critical lexical edit, correct versus one wrong speaker label, intact versus split/merged line boundaries. Choose edit positions in advance and retain all other characters and ordering. Lexical edits have their own revised transcript-truth key; the intended-meeting key stays separate. Split/merge operations must preserve token-level speakers; run a separate attachment-error condition when one displayed label necessarily changes their attribution. Do not call that operation a pure boundary edit.

Add two lexical controls per family: one equal-sized noncritical edit and restoration of the critical span. At one frozen extractor this gives 120 inputs (96 factorial + 24 lexical controls). Count effects per family and distinguish lost intended information from extraction failure given the visible text. Use unique line IDs, with character spans linking edited tokens to the original. Map speakers once using known identities, not an answer-dependent remapping.

For an audio followup, transcribe isolated known turns and rebuild the transcript with fixed true turn boundaries and identities. Compare both ASRs on these controlled inputs and on continuous audio separately. Isolated-turn recognition changes the ASR context; it is a diagnostic, not a pure estimate of the continuous pipeline's word error. Any alignment-based replacement must report unmappable/mixed spans rather than silently forcing alignment.

**Decision** If restoring critical words improves intended recovery consistently while the other factors do little, prioritize selective ASR repair. If the same correct words fail when split or attributed differently, prioritize evidence aggregation/attachment. If extraction fails with all factors exact, fix reasoning/state tracking. No average CER threshold substitutes for these outcomes.

## Stage 3 — Test script and acoustic transfer

**Hypothesis** The measured ranking depends little on the generator, preset voice or scripted phrasing.

Use the twelve Stage 2 meanings with two independently written realizations, one explicit and one natural with interruptions, references and distributed evidence. Freeze both keys before inference and report cases that require information outside the transcript as underdetermined. Never pretend a vague promise has a unique exact task key.

For each realization create two balanced preset-voice assignments and two seeds (7 and 19), giving 96 recordings. Rotate owner roles across voices. Run the two pinned ASRs with the same downstream extractor, serially. Exact-text versions isolate wording effects before synthesis. Seeds/voices are repeated measures within a meaning, not additional independent meetings. No filtering or resynthesis based on which candidate wins.

Keep script agreement as the primary synthetic reference measure. Use disagreement between already cached recognizers to flag questionable spans, without electing either one as truth. Report all recordings and a separately labeled unambiguous subset with the inclusion rule frozen in advance. Both ASRs agreeing still does not prove the TTS said the script. The same TTS with different voices does not establish cross-generator transfer; an independently pinned generator or independently annotated redistributable audio corpus would need a separate registered followup.

**Decision** If model ordering changes across voices, seeds or realizations, stop treating the original aggregate ranking as portable. Diagnose generator/wording sensitivity before adopting a default. Even stable synthetic results do not verify usefulness on private meetings; leave that question open while continuing unattended testing.

## Stage 4 — Test whether action lists preserve enough meeting state

**Hypothesis** Chunk-local action extraction plus merging can recover the final state of a longer conversation.

Freeze eight new scenario families containing a commitment, correction/reassignment and final cancellation or completion. Expand each with fixed irrelevant conversation into short, medium and long text budgets (about 1,000 / 6,500 / 18,000 characters). Place decisive changes either together or across the pipeline's actual 6,000-character chunk boundary, yielding 48 inputs. Move only irrelevant context when changing placement; record all line and chunk offsets. Measure context length in characters and tokens; do not label text length as minutes of recorded audio.

Compare the ordinary chunked pipeline with a separately frozen event-preserving extractor that retains proposals, acceptance, reassignment, cancellation and completion, together with source spans. The latter derives final outstanding actions only after processing the event sequence. This is an architectural candidate, not an implemented feature yet. The current focused extractor is a short-input comparator only; its rejection of multiple chunks is reported as unsupported coverage.

**Decision** Persistent resurfacing of canceled tasks across boundaries supports preserving state changes between chunks. If both representations fail at similar rates, inspect retrieval/context placement before claiming the event representation solves the problem. Report action-state accuracy and stale-action false positives along with total latency and peak process footprint.

## Runtime and memory

The initial development batch ran for **68.18 seconds** on the M2 Pro / 16 GB machine. All model calls were serial, offline, with the frozen prompts and model revision. Normal desktop and system activity remained present; this was not an otherwise idle machine. The maximum measured MLX allocation among completed calls was **5.86 GB**, and maximum process footprint **6.55 GB** (decimal units, neither is total system memory).

| Development call | Wall time | MLX peak | Outcome |
| --- | --- | --- | --- |
| samples / verifier positive | 17.48 s | 5.68 GB | Completed; rejected the candidate |
| scanner / verifier positive | 7.25 s | 5.68 GB | Completed; rejected the candidate |
| slides / verifier positive | 7.55 s | 5.69 GB | Completed; rejected the candidate |
| samples / base / full recap | 14.05 s | 5.86 GB | Completed |
| samples / base / focused | 10.80 s | 5.68 GB | Completed |
| samples / cancelled / focused | 10.92 s | Not available | Interrupted by memory guard; no model reply |

The interrupted call observed macOS pressure level 4 in three consecutive samples at 6.477, 8.894 and 10.910 seconds. The runner terminated the process group, retained its log and attempt metadata, and stopped the batch. This is evidence that the guard triggered under the observed system load, not that the model necessarily exceeds the machine's capacity on an idle desktop. No memory settings, model, prompt or runtime were changed to continue. The remaining 72 development calls and all 78 holdout calls are explicitly `not-run` in the sealed matrix. No model work is still running.

Inference source: `c448014`. Post-stop reporting/closure source: `86544b4`. The source snapshots, environment, input/output digests and all 156 cell statuses are bound by the [public result manifest](2026-11-01-action-grounding-results.json). External run ID: `action-grounding-stage1-2026-11-01-a`. Detailed report: `reports/action-grounding-stage1-2026-11-01-a.md` within the configured review dataset. No real recording, listening answer, review session or user-confirmed reference was used.

## Results and limits

**Decision: the original verifier fails its development competence gate and remains unsuitable for filtering pipeline actions.** All three deliberately simple, verbatim, fully supported positive candidates were rejected. Each raw reply was an explicit empty list, normalized as registered; these were model abstentions, not JSON failures. Positive acceptance and complete evidence selection are both **0/3**. Negative-control rejection is unmeasured because those calls never ran. This supports a claim about this frozen prompt and model on these controls, not about all verification approaches.

| Development family | Positive verifier accepted | Complete evidence |
| --- | --- | --- |
| scanner | 0/1 | 0/1 |
| samples | 0/1 | 0/1 |
| slides | 0/1 | 0/1 |

Only one positive extraction input completed under both prompts. Full recap recovered its one action with all three fields and required evidence. Focused extraction recovered the task, owner and evidence, but omitted the deadline's boundary qualifier. The frozen conservative rubric leaves this wording unresolved: **0–1 of 1** strict actions, against **1 of 1** for full recap. No alias or prompt was changed in response. This is insufficient to rank the extractors or estimate paired accuracy, negative false-positive rate, transfer, or real-meeting performance. The interrupted cancellation control is a failed attempt, never a correct empty answer. There were no parse/schema failures among the five completed calls.

Stage 0 passed **13 deterministic calibration controls**. The final experiment suite has **20 passing tests**; the unchanged pipeline's **30 tests** also pass. Those tests validate controlled fixture/evaluator/runner behavior and do not independently establish semantic validity. The evaluator's closed grammar and single author remain limitations.

After the resource stop, a reporting defect was found: the initial partial JSON emitted a bootstrap interval from just one observed family. The original file is retained. A separate reporting replay suppresses intervals with fewer than three families, preserves every support judgment and count, and records its own source hash. No interval or extractor comparison is inferred from this partial run. Matrix closure now marks every unrun cell and prevents the current runner from continuing a closed experiment.

**Next work.** Obtain sufficient memory headroom before registering a fresh retry of the unchanged matrix. Preserve this stopped attempt; do not overwrite its cells or reuse its run ID. Keep the holdout unseen until development is complete and the evaluation policy is frozen. Any verifier repair must be a separately registered arm. The original extractor audio gate is unassessed, so component, acoustic-transfer and long-context expansions remain deferred. Real-world usefulness and spoken-reference validity remain open questions for independent evidence.

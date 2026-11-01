# Action grounding probes

This is the first executable input pack for the [falsification plan](../../docs/experiments/2026-11-01-action-grounding-plan.md). It prepares 60 exact-text extraction cases and 36 single-candidate verifier controls without synthesis, model inference or user input. The [audit](../../docs/experiments/2026-11-01-action-evidence-review.md) explains why these controls are needed.

The six families have a frozen development/holdout split. Every family has the same ten transformations. `families.json` and `prepare.py` together define the complete fixtures; neither model receives the answer key. This is a controlled diagnostic suite. Template transformations do not become independent natural meetings.

## Prepare

Run from the repository root with standard-library Python. The destination must not exist and must be outside a Git checkout. Use a persistent external benchmark directory for actual inference; the temporary directory below is suitable for inspecting the design.

```bash
PROBES_PARENT=$(mktemp -d)
PROBES="$PROBES_PARENT/action-grounding"
python3 experiments/action-grounding/prepare.py "$PROBES"
```

Each extraction folder holds `lines.json`, `evidence.json` and `expected.json`. Each verification folder also holds `candidates.json`. The manifest records every source/input/key digest and explicitly says `prepared-not-run`. `evidence.json` maps `L001`, `L002`, etc. to exact Unicode character ranges in the newline-joined input and to the displayed timestamps. Ten-second spacing guarantees unique timestamps in this pack. No actual audio timing is implied.

## Invoke existing baselines

These are example single-case commands for the planned runs, not instructions to expose expected answers. The pipeline must already have its pinned environment and models. Write each invocation to a fresh result directory, capture exit status, and enforce the plan's time limits in the future batch runner. Preserve failed outputs.

```bash
PIPE=experiments/pipelines/whisper-sortformer
CASE="$PROBES/extract/scanner/base"
RUN=$(mktemp -d)
HF_HUB_OFFLINE=1 /usr/bin/time -l -o "$RUN/stage.time" \
  uv run --locked --project "$PIPE" python "$PIPE/summary_stage.py" \
  "$CASE/lines.json" "$RUN/raw.json" --actions-only \
  > "$RUN/stage.log" 2>&1
```

Omit `--actions-only` for the original full-recap comparator. Use a separate result directory. For the verifier's known-good control, use the same pinned stage with one frozen candidate.

```bash
CASE="$PROBES/verify/scanner/positive"
RUN=$(mktemp -d)
HF_HUB_OFFLINE=1 /usr/bin/time -l -o "$RUN/stage.time" \
  uv run --locked --project "$PIPE" python "$PIPE/summary_stage.py" \
  "$CASE/lines.json" "$RUN/raw.json" --verify-actions "$CASE/candidates.json" \
  > "$RUN/stage.log" 2>&1
```

No module imports across experiment folders. The existing pipeline is invoked through its CLI. A model output is not automatically a score. Stage 0 evaluator calibration and separate transcript-support/intended-answer judgments precede reporting model comparisons.

## Run the frozen sequence

The model environment must be installed with `uv sync --locked --project experiments/pipelines/whisper-sortformer`. Commit the experiment source and plan before `init`; it refuses dirty source. All orchestration and evaluation use the standard library. On macOS the timed inference process needs access to Metal and the memory-pressure sysctl.

```bash
GROUNDING="$MEETING_REVIEW_DATA/benchmarks/action-grounding-stage1-2026-11-01-a"
python3 experiments/action-grounding/calibration.py
python3 experiments/action-grounding/run.py init "$GROUNDING"
python3 experiments/action-grounding/run.py run "$GROUNDING" --split development
python3 experiments/action-grounding/score.py support "$GROUNDING" --split development
python3 experiments/action-grounding/score.py score "$GROUNDING" --split development
python3 experiments/action-grounding/run.py freeze-holdout "$GROUNDING"
python3 experiments/action-grounding/run.py run "$GROUNDING" --split holdout
python3 experiments/action-grounding/score.py support "$GROUNDING" --split holdout
python3 experiments/action-grounding/score.py score "$GROUNDING" --split holdout
python3 experiments/action-grounding/run.py status "$GROUNDING"
```

Every model invocation receives a copy of only `lines.json` and optionally `candidates.json`. The frozen source snapshot and locked interpreter are used throughout. Runs cannot overwrite existing attempts. Reissuing `run` skips sealed completed attempts, including failures, but refuses an interrupted directory missing its result record. A two-hour wall-clock deadline persists across batches; each call has a 120-second timeout. Failures retain their log and partial output. Sustained memory pressure stops the batch. The process lock prevents overlapping batches. Inspect the recorded stop reason before resuming.

After a terminal resource stop, `python3 experiments/action-grounding/run.py close "$GROUNDING"` seals `matrix-status.json` with every completed, failed and unrun cell. The current runner refuses further inference on a closed matrix; register a fresh ID before a retry. Score only the available split and report missing cells separately. Do not treat an interrupted negative control as a successful abstention. No family bootstrap interval is reported with fewer than three families.

If a reporting correction is needed, preserve the original result and use a fresh filename, for example `python3 experiments/action-grounding/score.py score "$GROUNDING" --split development --output development-scores-final.json`. The replay records the reporting source hash and retains the original support judgments; a semantic rubric change would require separately frozen judgments instead.

`calibration.py` checks 13 deliberate evaluator controls. `score.py support` records a key-blind, scoped grammar judgment before `score.py score` opens intended keys. It distinguishes missing/contradicted/uncertain fields, final state, exact evidence identity and duplicate output. Unrecognized paraphrases remain unresolved and produce lower/upper scores. Neither these rules nor an automated model judge establishes general semantic validity. See the plan for the predeclared gates and the required limits on interpretation.

## Check the fixtures

```bash
uv run --no-project python -m unittest discover -s experiments/action-grounding/tests -v
```

Tests check isolated interventions, negative controls, unique evidence, calibration, manifest digests, timeout preservation, failure handling, output confinement, pair denominators and reject-all behavior. They validate the experiment machinery, not a model's understanding of the conversations.

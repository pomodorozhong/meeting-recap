# Recap setups

The search for the best recap setup per memory and time budget. Only step 1 is here so far: making long recaps finish, by trying each candidate fix for the output cut-off (#28) and the evidence loop (#115) with Qwen3.5 9B (`run.py --model`, or `MODEL=` for `run.sh`, checks a fix on the plan's other candidates). Step 1 chose `code-merge+loop-stop+split-retry+line-ids+salvage` (run it with `run.sh REAL AUDIO8 OUT code-merge+loop-stop+split-retry+line-ids+salvage`); steps 2 and 3 are added in a later change. The plan, how to run it and the results are in [the experiment summary](../../docs/experiments/2026-12-01-recap-setups-by-budget.md).

- `setup.sh` syncs the environment and downloads the pinned model (needs the network).
- `run.sh REAL AUDIO8 OUT [FIX ...]` runs the baseline and each fix in its own process, then writes `OUT/scores.json`.
- `run.py` recaps every input under one fix; `lines.py` rebuilds the transcript lines from a pipeline output folder. Both copy what they need from the pipeline, and `tests/experiments/test_recap_setups.py` checks the copies still match.
- `scores.py OUT` rebuilds step 1's table from the saved runs, with no model.

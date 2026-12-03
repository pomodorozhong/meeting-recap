# Recap setups

The search for the best recap setup per memory and time budget. Step 1 made long recaps finish: it tried each candidate fix for the output cut-off (#28) and the evidence loop (#115) with Qwen3.5 9B and chose `code-merge+loop-stop+split-retry+line-ids+salvage`. Step 2 times every setup of a memory budget on hour-long real calls; step 3 is added in a later change. The plan, how to run it and the results are in [the experiment summary](../../docs/experiments/2026-12-01-recap-setups-by-budget.md).

- `setup.sh` syncs the environment and downloads every pinned recap model (needs the network). Step 2 also needs the pipeline set up as its README says: `swift build -c release` of `fluidaudiocli` and `who-diarize`, and `recap.py setup --asr all`.
- `run.sh REAL AUDIO8 OUT [FIX ...]` runs the baseline and each fix in its own process, then writes `OUT/scores.json`.
- `run.py` recaps every input under one fix; `lines.py` rebuilds the transcript lines from a pipeline output folder. Both copy what they need from the pipeline, and `tests/experiments/test_recap_setups.py` checks the copies still match.
- `scores.py OUT` rebuilds step 1's table from the saved runs, with no model.
- `step2.sh REAL OUT [--budget 5|9] [--check]` runs step 2: the pipeline up to the transcript for each recognizer and diarizer of the budget on the timed calls, then each recap setting, each in its own process; `--check` reruns the survivors on the 79-minute call. `step2.py` lists what a budget runs and recaps one pipeline transcript (`run.py`'s `recap()` with a setting: off, thinking, budget or sampled).
- `costs.py OUT --budget GB` builds step 2's table from the saved outputs, with no model: each setup's time scaled to an hour, its peak memory, and the cells it fits. `tests/experiments/test_recap_setups_step2.py` checks it and the settings, whose thinking code and sampling are copied from `experiments/small-recap-models`.

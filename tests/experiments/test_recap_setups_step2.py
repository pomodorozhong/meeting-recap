"""Step 2 of the recap setup search, and run.py's recap settings, with the model replaced by a fake."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SETUPS = ROOT / "experiments/recap-setups"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(SETUPS))  # step2.py and costs.py import lines, run and step2 by name
lines = load("experiments/recap-setups/lines.py", "lines")
run = load("experiments/recap-setups/run.py", "run")
step2 = load("experiments/recap-setups/step2.py", "step2")
costs = load("experiments/recap-setups/costs.py", "costs")
small = load("experiments/small-recap-models/run.py", "small_recap_run_for_step2")
pins = load("experiments/pipelines/whisper-sortformer/pins.py", "pins_for_step2")

NOTES = {"topics": [{"title": "t", "summary": "s", "evidence": ["L1"]}],
         "decisions": [{"text": "d", "evidence": ["L2"]}],
         "action_items": [], "proposals": [], "open_questions": []}
TURNS = [{"speaker_id": "S0", "start_seconds": 0.0, "end_seconds": 2.0, "text": "第一句。"},
         {"speaker_id": "S1", "start_seconds": 5.0, "end_seconds": 7.0, "text": "第二句。"}]
SPEAKERS = {"labels": {"S0": "Speaker A", "S1": "Speaker B"}}


class FakeModel:
    replies = None  # replies to give in turn; else NOTES as JSON
    calls = []

    def __init__(self, name=None):
        self.name = name

    def render(self, prompt, thinking=False):
        return ("T|" if thinking else "N|") + prompt

    def count(self, text):
        return len(text)

    def generate(self, text, max_tokens, stop=None, budget=None, sampling=None):
        FakeModel.calls.append({"max_tokens": max_tokens, "budget": budget, "sampling": sampling,
                                "thinking": text.startswith("T|")})
        reply = FakeModel.replies.pop(0) if FakeModel.replies else json.dumps(NOTES)
        tokens = max_tokens if "CAP" in reply else len(reply) // 4
        return reply, tokens, bool(stop and stop(reply))

    def reset_peak(self):
        pass

    def peak_bytes(self):
        return 3 * 10**9


def transcript_folder(base):
    folder = base / "turbo-q4-who"
    folder.mkdir(parents=True)
    (folder / "turns.json").write_text(json.dumps(TURNS, ensure_ascii=False))
    (folder / "speakers.json").write_text(json.dumps(SPEAKERS))
    return folder


class CopiesMatch(unittest.TestCase):
    def test_settings_match_small_recap_models(self):
        self.assertEqual(run.MODELS, {name: small.MODELS[name] for name in run.MODELS})
        self.assertIn("minicpm5-2b", run.MODELS)
        self.assertEqual(run.SAMPLING, small.SAMPLING)
        for name in ("THINKING_MAX_TOKENS", "THINKING_BUDGET", "BUDGET_MAX_TOKENS", "SEED", "THINK_START",
                     "THINK_END", "THINK_CLOSES"):
            self.assertEqual(getattr(run, name), getattr(small, name), name)
        self.assertTrue(run.capped_in_thinking("<think>x", 100, 100))
        self.assertFalse(run.capped_in_thinking("<think>x</think>{}", 100, 100))
        self.assertTrue(run.capped_in_thinking("x", 100, 100, prompt_open=True))
        self.assertFalse(run.capped_in_thinking("{\"topics\": [", 100, 100))  # never thought: an answer

    def test_cache_limit_matches_the_pipeline(self):
        self.assertEqual(run.MLX_CACHE_LIMIT_BYTES, pins.MLX_CACHE_LIMIT_BYTES)

    def test_budget_forces_the_answer_start(self):
        self.assertEqual(run.forced_close(lambda text: list(text)), list("\n</think>\n\n{"))

    def test_every_step2_setting_is_valid(self):
        for budget in step2.BUDGETS:
            for recognizer, diarizer, model, setting in step2.setups(budget):
                run.check_setting(model, setting)
        self.assertEqual(len(step2.setups(5)), 2 * 11)  # Turbo with two diarizers, eleven recap settings
        # 9 GB: Turbo and full Whisper with two diarizers, Qwen3-ASR with Who only, nineteen recap settings each
        self.assertEqual(len(step2.setups(9)), 5 * 19)
        self.assertEqual({d for r, d, _, _ in step2.setups(9) if r == "qwen3-asr-0.6b"}, {"who"})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            step2.main(["stages", "--budget", "9"])
        self.assertEqual([line for line in out.getvalue().splitlines() if line.startswith("qwen3-asr")],
                         ["qwen3-asr-0.6b who"])

    def test_budget_uses_each_models_tags(self):
        tags = ("<|channel>", "<channel|>", "<think>", "</think>")

        def model(name, whole_tags=True):
            def encode(self, text, **_):  # a special token per tag, as the real tokenizers give; else one per character
                pieces = re.split("(" + "|".join(map(re.escape, tags)) + ")", text) if whole_tags else [text]
                return [p for piece in pieces for p in ([piece] if piece in tags and whole_tags else list(piece))]

            fake = object.__new__(run.Model)
            fake.name, fake.tokenizer = name, type("T", (), {"encode": encode})()
            return fake

        gemma = model("gemma4-e2b").budget(run.THINKING_BUDGET, "<|turn>model\n")
        self.assertEqual((gemma.close_ids, gemma.open_ids, gemma.opened), (["<channel|>"], ["<|channel>"], False))
        self.assertEqual(gemma.force, ["\n", "<channel|>", "\n", "\n", "{"])
        qwen = model("qwen3.5-9b").budget(run.THINKING_BUDGET, "<|im_start|>assistant\n<think>\n")
        self.assertEqual((qwen.close_ids, qwen.opened), (["</think>"], True))
        with self.assertRaises(ValueError):  # a tokenizer that splits Gemma's tags would never see them written
            model("gemma4-e2b", whole_tags=False).budget(run.THINKING_BUDGET, "<|turn>model\n")


class Settings(unittest.TestCase):
    def setUp(self):
        FakeModel.replies, FakeModel.calls = None, []

    def recap(self, model, setting, fixes=("line-ids",)):
        text = ["[00:00:00] Speaker A: 第一句。", "[00:00:05] Speaker B: 第二句。"]
        return run.recap(text, FakeModel(model), list(fixes), model, setting)

    def test_off_is_step_1(self):
        record, notes = self.recap("gemma4-e2b", "off")
        self.assertEqual((record["setting"], record["thinking"], record["decoding"]), ("off", False, "greedy"))
        self.assertEqual(FakeModel.calls[0], {"max_tokens": run.MAX_TOKENS, "budget": None, "sampling": None,
                                              "thinking": False})
        self.assertEqual(notes["decisions"][0]["evidence"], ["00:00:05"])

    def test_budget_and_sampled(self):
        FakeModel.replies = ["<think>plan</think>\n\n" + json.dumps(NOTES)]
        record, notes = self.recap("minicpm5-2b", "budget")
        self.assertEqual((record["thinking_budget"], record["answer_forced"]), (run.THINKING_BUDGET, "{"))
        self.assertEqual(FakeModel.calls[-1]["max_tokens"], run.BUDGET_MAX_TOKENS)
        self.assertEqual(record["status"], "done")
        record, _ = self.recap("spark-x2.6-4b", "sampled-budget")  # #134
        self.assertEqual((record["decoding"], record["thinking_budget"], record["answer_forced"]), ("sampled", 2048, "{"))
        self.assertEqual(FakeModel.calls[-1]["max_tokens"], run.BUDGET_MAX_TOKENS)
        self.assertEqual(FakeModel.calls[-1]["sampling"], run.SAMPLING["spark-x2.6-4b"])
        record, _ = self.recap("lfm3-1.7b", "sampled")
        self.assertEqual((record["decoding"], record["sampling"]), ("sampled", run.SAMPLING["lfm3-1.7b"]))
        self.assertEqual(FakeModel.calls[-1]["max_tokens"], run.THINKING_MAX_TOKENS)

    def test_refusals(self):
        with self.assertRaises(ValueError):
            self.recap("gemma4-e2b", "sampled")  # its card gives no thinking sampling
        with self.assertRaises(ValueError):
            self.recap("gemma4-e2b", "sampled-budget")  # nor sampling with the budget
        record, _ = self.recap("gemma4-e2b", "budget")  # #135: its own tags
        self.assertEqual(record["thinking_budget"], run.THINKING_BUDGET)

    def test_gemma_thinking_channel(self):
        FakeModel.replies = ['<|channel>thought {"draft": 1}<channel|>' + json.dumps(NOTES)]
        record, notes = self.recap("gemma4-e2b", "thinking")
        self.assertEqual(record["status"], "done")
        self.assertEqual(notes["topics"][0]["title"], "t")

    def test_gemma_prompt_open_in_its_own_tags(self):
        class OpenChannel(FakeModel):  # a template that opens Gemma's thinking channel in the prompt
            def render(self, prompt, thinking=False):
                return super().render(prompt, thinking) + ("<|channel>thought\n" if thinking else "")

        FakeModel.replies = ["CAP " + json.dumps(NOTES)]
        record, _ = run.recap(["[00:00:00] Speaker A: 第一句。"], OpenChannel("gemma4-e2b"), ["line-ids"], "gemma4-e2b",
                             "thinking")
        self.assertEqual(record["status"], "failed")
        self.assertTrue(record["replies"][0]["capped_in_thinking"])

    def test_capped_thinking_is_unreadable(self):
        FakeModel.replies = ["<think>CAP " + json.dumps(NOTES)]
        record, notes = self.recap("minicpm5-2b", "sampled", fixes=("line-ids",))
        self.assertEqual(record["status"], "failed")
        self.assertTrue(record["replies"][0]["capped_in_thinking"])

    def test_reply_that_never_thinks_is_an_answer(self):
        # capped with no thinking tags: an answer cut at the cap, so salvage reads it instead of blanking it
        cut = json.dumps(NOTES, indent=1)[:-3] + " CAP"
        FakeModel.replies = [cut]
        record, notes = self.recap("gemma4-e2b", "thinking", fixes=("line-ids", "salvage"))
        self.assertNotIn("capped_in_thinking", record["replies"][0])
        self.assertEqual((record["status"], record["salvaged"]), ("done", 1))
        # and loop-stop reads it from the start
        answer = '{"topics": [{"title": "t", "summary": "s", "evidence": [' + ", ".join(['"L1"'] * 12)
        FakeModel.replies = [answer]
        record, notes = self.recap("gemma4-e2b", "thinking", fixes=("loop-stop", "line-ids"))
        self.assertEqual((record["status"], record["loops_stopped"]), ("done", 1))

    def test_loop_stop_reads_only_the_answer(self):
        looping_thought = "<think>" + ", ".join(['"L1"'] * 12) + "</think>"
        FakeModel.replies = [looping_thought + json.dumps(NOTES)]
        record, _ = self.recap("minicpm5-2b", "sampled", fixes=("loop-stop", "line-ids"))
        self.assertEqual((record["status"], record["loops_stopped"]), ("done", 0))
        answer = '{"topics": [{"title": "t", "summary": "s", "evidence": [' + ", ".join(['"L1"'] * 12)
        FakeModel.replies = ["<think>ok</think>" + answer]
        record, notes = self.recap("minicpm5-2b", "sampled", fixes=("loop-stop", "line-ids"))
        self.assertEqual((record["status"], record["loops_stopped"]), ("done", 1))
        self.assertEqual(notes["topics"][0]["evidence"], ["00:00:00"])


class Step2(unittest.TestCase):
    def setUp(self):
        FakeModel.replies, FakeModel.calls = None, []

    def test_call_numbers_match_step_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp)
            for name in ("b-call", "a-call", "c-call"):
                (real / name).mkdir()
                (real / name / "turns.json").write_text("[]")
            (real / "no-turns").mkdir()
            self.assertEqual({k: v.name for k, v in step2.call_folders(real).items()},
                             {"real-01": "a-call", "real-02": "b-call", "real-03": "c-call"})

    def test_recap_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = transcript_folder(Path(tmp))
            out = Path(tmp) / "recaps" / "minicpm5-2b@budget"
            with contextlib.redirect_stdout(io.StringIO()):
                record = step2.recap_transcript(folder, out, "minicpm5-2b", "budget", FakeModel, str)
            self.assertEqual((record["fix"], record["setting"], record["status"]), (step2.FIX, "budget", "done"))
            self.assertEqual(json.loads((out / "lines.json").read_text())[0], "[00:00:00] Speaker A: 第一句。")
            for name in ("notes.json", "summary.md", "run.json"):
                self.assertTrue((out / name).is_file(), name)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertIsNone(step2.recap_transcript(folder, out, "minicpm5-2b", "budget", FakeModel, str))

    def test_lists(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            step2.main(["stages", "--budget", "5"])
            step2.main(["recaps", "--budget", "5"])
        printed = out.getvalue().splitlines()
        self.assertEqual(printed[:2], ["turbo-q4 who", "turbo-q4 sortformer"])
        self.assertIn("gemma4-e2b thinking", printed)
        self.assertNotIn("spark-x2.6-4b off", printed)


def write_time(path, seconds, footprint):
    path.write_text(f"{seconds:>14.2f} real\n{footprint:>20d}  peak memory footprint\n")


def write_stages(folder, asr_seconds, peak):
    folder.mkdir(parents=True, exist_ok=True)
    stages = {name: {"status": "completed", "seconds": 1.0} for name in costs.PIPELINE_STAGES}
    stages["asr"].update(seconds=asr_seconds, peak_footprint_bytes=peak // 2, mlx_peak_bytes=peak)
    (folder / "stages.json").write_text(json.dumps(stages))


def write_recap(folder, name, seconds, footprint, status="done", dropped=0):
    run_folder = folder / name
    run_folder.mkdir(parents=True, exist_ok=True)
    (run_folder / "run.json").write_text(json.dumps({"status": status, "items": 10, "mlx_peak_bytes": 10**9,
                                                     "evidence": {"evidence_dropped": dropped}}))
    write_time(folder / f"{name}.time", seconds, footprint)


class Costs(unittest.TestCase):
    def make(self, out, calls=step2.CALLS, recap_seconds=600, minicpm_peak=3 * 10**9):
        timed = step2.timed_transcript(5)
        for call in calls:
            base = out / call
            base.mkdir(parents=True)
            (base / "call.json").write_text(json.dumps({"seconds": 3000}))  # 50 minutes
            for diarizer in step2.DIARIZERS:
                write_stages(base / f"turbo-q4-{diarizer}", 115, 4 * 10**9)
            for model, setting in [(m, s) for m in step2.MODELS[5] for s in step2.SETTINGS[m]]:
                peak = minicpm_peak if model == "minicpm5-2b" else 5_100_000_000 if model == "gemma4-e2b" else 2 * 10**9
                status = "failed" if model == "lfm3-1.7b" else "done"
                write_recap(base / "recaps" / timed, f"{model}@{setting}", recap_seconds, peak, status)

    def setup(self, result, *wanted):
        return next(s for s in result["setups"] if s["setup"] == list(wanted))

    def test_scaling_peaks_and_cells(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.make(out)
            result = costs.table(out, 5)
            minicpm = self.setup(result, "turbo-q4", "who", "minicpm5-2b", "off")
            # 4 other stages of 1 s + 115 s recognizer + 600 s recap = 719 s on a 50-minute call
            self.assertEqual(minicpm["worst_minutes_per_hour"], 14.38)
            self.assertEqual(minicpm["peak_bytes"], 4 * 10**9)  # MLX's ASR peak, above its footprint
            self.assertEqual(minicpm["fits"], ["5 GB, 30 min", "9 GB, 30 min"])
            self.assertTrue(minicpm["survives"])
            gemma = self.setup(result, "turbo-q4", "sortformer", "gemma4-e2b", "thinking")
            self.assertEqual(gemma["fits"], ["9 GB, 30 min"])
            self.assertTrue(gemma["survives"] and gemma["kept_by_owner"])
            lfm = self.setup(result, "turbo-q4", "who", "lfm3-1.7b", "sampled")
            self.assertEqual((lfm["all_completed"], lfm["fits"], lfm["survives"]), (False, [], False))
            self.assertEqual(result["cells"]["5 GB, 5 min"], [])

    def test_missing_call_and_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.make(out, calls=step2.CALLS[:3])
            minicpm = self.setup(costs.table(out, 5), "turbo-q4", "who", "minicpm5-2b", "off")
            self.assertEqual((minicpm["missing_calls"], minicpm["fits"]), ([step2.CALLS[3]], []))
            # the check: the 79-minute call, on the setup's own transcript
            base = out / step2.CHECK_CALL
            base.mkdir()
            (base / "call.json").write_text(json.dumps({"seconds": 4740}))
            write_stages(base / "turbo-q4-sortformer", 200, 4 * 10**9)
            write_recap(base / "recaps" / "turbo-q4-sortformer", "minicpm5-2b@off", 900, 5_200_000_000)
            check = self.setup(costs.table(out, 5), "turbo-q4", "sortformer", "minicpm5-2b", "off")["check"]
            self.assertEqual((check["peak_bytes"], check["over_budget"]), (5_200_000_000, True))

    def test_capped_asr_peak(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, capped = Path(tmp) / "out", Path(tmp) / "capped"
            self.make(out, recap_seconds=60)
            for call in step2.CALLS:  # step 2's recognizer peak, mostly MLX's cache
                write_stages(out / call / "turbo-q4-who", 115, 11 * 10**9)
            uncapped = self.setup(costs.table(out, 5), "turbo-q4", "who", "minicpm5-2b", "off")
            self.assertEqual((uncapped["peak_bytes"], uncapped["fits"]), (11 * 10**9, []))
            # capped reruns under the short name for three calls and the step 2 name for the fourth
            for i, call in enumerate(step2.CALLS):
                stages = {"asr": {"status": "completed", "seconds": 999.0, "peak_footprint_bytes": 2 * 10**9,
                                  "mlx_peak_bytes": 1_500_000_000}}
                folder = capped / call / ("turbo" if i else "turbo-q4") / "run"
                folder.mkdir(parents=True)
                (folder / "stages.json").write_text(json.dumps(stages))
            minicpm = self.setup(costs.table(out, 5, [capped]), "turbo-q4", "who", "minicpm5-2b", "off")
            self.assertEqual(minicpm["peak_bytes"], 3 * 10**9)  # now the recap's, above the capped recognizer's 2 GB
            self.assertEqual(minicpm["worst_minutes_per_hour"], uncapped["worst_minutes_per_hour"])  # step 2's time
            self.assertTrue(all(c["asr_capped"] for c in minicpm["calls"].values()))
            self.assertEqual(minicpm["fits"], ["5 GB, 5 min", "5 GB, 30 min", "9 GB, 5 min", "9 GB, 30 min"])
            # the check's survivors take the capped peaks too
            survivors = []
            for folders in ([], ["--capped-asr", str(capped)]):
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed):
                    step2.main(["survivors", str(out), "--budget", "5", *folders])
                survivors.append(printed.getvalue().splitlines())
            self.assertNotIn("turbo-q4 who minicpm5-2b off", survivors[0])
            self.assertIn("turbo-q4 who minicpm5-2b off", survivors[1])


if __name__ == "__main__":
    unittest.main()

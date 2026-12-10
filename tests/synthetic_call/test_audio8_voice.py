"""Check the Audio8 re-voicing setup without loading the model."""
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest

HERE = Path(__file__).resolve().parents[2] / "experiments/synthetic-call"
sys.path.insert(0, str(HERE))
import generate_audio8


class Audio8Voices(unittest.TestCase):
    def test_model_is_pinned_to_a_commit(self):
        model = generate_audio8.provenance()["model"]
        self.assertRegex(model["revision"], r"^[0-9a-f]{40}$")

    def test_every_collection_language_has_a_reference_sentence(self):
        pin = generate_audio8.provenance()
        for voice, language in generate_audio8.references_needed(generate_audio8.SCRIPTS):
            self.assertIn(language, pin["reference_text"], voice)

    def test_each_voice_gets_its_own_reference_per_language(self):
        needed = generate_audio8.references_needed(["handoff", "english-handoff"])
        self.assertEqual(needed, [("aiden", "en"), ("dylan", "zh"), ("emotivoice-1012", "en"),
                                  ("f5-news-female", "zh")])

    def test_cached_references_are_reused_and_f5_uses_its_pinned_clip(self):
        pin = generate_audio8.provenance()
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "dylan-zh.wav").write_bytes(b"cached")
            key = generate_audio8.reference_key("dylan", "zh", pin)
            (folder / "dylan-zh.json").write_text(json.dumps(key))
            original = generate_audio8.reference_path
            generate_audio8.reference_path = lambda reference: Path("f5-reference.wav")
            try:
                references = generate_audio8.render_references(
                    folder, [("dylan", "zh"), ("f5-news-female", "zh")], pin)
            finally:
                generate_audio8.reference_path = original
        self.assertEqual(references["dylan", "zh"], (folder / "dylan-zh.wav", pin["reference_text"]["zh"]))
        f5_text = json.loads((HERE / "reference/f5-voice.json").read_text())["reference"]["text"]
        self.assertEqual(references["f5-news-female", "zh"], (Path("f5-reference.wav"), f5_text))

    def test_a_cached_reference_is_stale_when_its_text_or_seed_changes(self):
        pin = generate_audio8.provenance()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dylan-zh.wav"
            path.write_bytes(b"cached")
            self.assertFalse(generate_audio8.cached(path, generate_audio8.reference_key("dylan", "zh", pin)))
            path.with_suffix(".json").write_text(json.dumps(generate_audio8.reference_key("dylan", "zh", pin)))
            self.assertTrue(generate_audio8.cached(path, generate_audio8.reference_key("dylan", "zh", pin)))
            changed = {**pin, "reference_seed": pin["reference_seed"] + 1}
            self.assertFalse(generate_audio8.cached(path, generate_audio8.reference_key("dylan", "zh", changed)))
            changed = {**pin, "reference_text": {**pin["reference_text"], "zh": "另一句。"}}
            self.assertFalse(generate_audio8.cached(path, generate_audio8.reference_key("dylan", "zh", changed)))

    def test_a_call_is_skipped_only_when_made_with_the_same_settings(self):
        script = generate_audio8.SCRIPTS["handoff"]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            self.assertFalse(generate_audio8.already_generated(folder, script, 7, True))
            (folder / "manifest.json").write_text(json.dumps(
                {"seed": 7, "text_form": generate_audio8.text_form("zh", True)}))
            self.assertTrue(generate_audio8.already_generated(folder, script, 7, True))
            with self.assertRaises(SystemExit):
                generate_audio8.already_generated(folder, script, 8, True)
            with self.assertRaises(SystemExit):
                generate_audio8.already_generated(folder, script, 7, False)


    def test_glue_latin_drops_the_space_beside_chinese_but_not_after_punctuation(self):
        speak = generate_audio8.spoken_text("zh", True, space_latin=True, glue_latin=True)
        self.assertEqual(speak("好，sprint planning 開始。這個 sprint 原本排了 dark mode、登錄閃退。"),
                         "好， sprint planning开始。这个sprint原本排了dark mode、登录闪退。")
        self.assertEqual(speak("分數是 61 分"), "分数是 61 分")
        manifest = {"engine": "audio8", "language": "zh",
                    "text_form": generate_audio8.text_form("zh", True, True, False, True)}
        self.assertEqual(generate_audio8.spoken_text_of(manifest)("這個 sprint 原本"), "这个sprint原本")
        self.assertEqual(generate_audio8.spoken_text("en", False, glue_latin=True)("a b"), "a b")

    def test_picks_give_each_f5_script_its_copy_and_sample(self):
        picks = generate_audio8.read_picks(generate_audio8.PICKS_PATH)
        self.assertEqual((picks["seed"], picks["simplified"], picks["space_latin"], picks["zhe"]), (7, True, True, True))
        self.assertEqual(picks["scripts"]["design"], ({"f5-news-female": "vivian"}, {}, "vivian"))
        self.assertEqual(picks["scripts"]["logistics"], ({"f5-news-female": "serena"}, {}, "serena"))
        self.assertEqual(picks["scripts"]["script"],
                         ({"f5-news-female": "serena"}, {"f5-news-female": "phone-call"}, "serena-phone"))
        self.assertEqual(sorted(picks["scripts"]),
                         ["design", "handoff", "logistics", "onboarding", "scheduling", "script"])

    def test_picks_must_cover_every_script_with_the_voice(self):
        data = json.loads(generate_audio8.PICKS_PATH.read_text(encoding="utf-8"))
        del data["picks"]["handoff"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "picks.json"
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(SystemExit, "handoff has f5-news-female but no pick"):
                generate_audio8.read_picks(path)

    def test_a_v2_picks_file_covers_the_new_scripts_only(self):
        data = json.loads(generate_audio8.PICKS_PATH.read_text(encoding="utf-8"))
        f5 = [name for name, path in generate_audio8.SCRIPTS_V2.items()
              if "f5-news-female" in {s["voice"] for s in json.loads(path.read_text())["speakers"].values()}]
        data.update(collection="v2", picks={name: {"voice": "serena"} for name in f5})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "picks.json"
            path.write_text(json.dumps(data))
            picks = generate_audio8.read_picks(path)
            self.assertEqual(sorted(picks["scripts"]), sorted(f5))
            self.assertEqual(picks["names"], list(generate_audio8.SCRIPTS_V2))
            data["picks"]["handoff"] = {"voice": "serena"}
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(SystemExit, "handoff is not a v2 collection script"):
                generate_audio8.read_picks(path)

    def test_a_picks_file_names_a_known_collection_and_is_used_on_its_own_scripts(self):
        data = json.loads(generate_audio8.PICKS_PATH.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "picks.json"
            path.write_text(json.dumps({**data, "collection": "v3"}))
            with self.assertRaisesRegex(SystemExit, "not \"original\" or \"v2\""):
                generate_audio8.read_picks(path)
            f5 = [name for name, script in generate_audio8.SCRIPTS_V2.items()
                  if "f5-news-female" in {s["voice"] for s in json.loads(script.read_text())["speakers"].values()}]
            path.write_text(json.dumps({**data, "collection": "v2", "picks": {name: {"voice": "serena"} for name in f5}}))
            args = types.SimpleNamespace(picks=path, seed=None, names=["handoff"], out=Path(folder) / "out")
            with self.assertRaisesRegex(SystemExit, "another collection than handoff"):
                generate_audio8.voice_picks(args)

    def test_a_pick_stops_when_its_reference_audio_differs(self):
        import numpy as np
        import soundfile as sf

        picks = generate_audio8.read_picks(generate_audio8.PICKS_PATH)
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder) / "serena-zh.wav"
            sf.write(clip, np.zeros(100, dtype=np.float32), 24000, subtype="FLOAT")
            references = {("serena", "zh"): (clip, "text")}
            with self.assertRaisesRegex(SystemExit, "does not hold the serena sample"):
                generate_audio8.check_pick_reference(picks, "serena", references, "zh")
            picks["pool"]["serena"]["sample_audio_sha256"] = generate_audio8.audio_sha256(clip)
            generate_audio8.check_pick_reference(picks, "serena", references, "zh")


if __name__ == "__main__":
    unittest.main()

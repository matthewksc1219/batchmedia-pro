#!/usr/bin/env python3
"""v1.3.0：安全預設包（可分享、匯入驗證、剔除危險欄位）。"""
import json, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import batch_media as bm  # noqa: E402


class PresetPackTest(unittest.TestCase):
    def test_roundtrip_pack_format(self):
        s = bm.settings_from_preset("phone")
        s.crf = 21
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "pack.json")
            bm.export_settings(s, path, name="機構手機預設", description="720p")
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.assertEqual(data["format"], "batchmedia-preset")
            self.assertEqual(data["schema"], 1)
            self.assertEqual(data["name"], "機構手機預設")
            loaded, meta = bm.import_preset_pack(path)
            self.assertEqual(loaded.preset, "phone")
            self.assertEqual(loaded.crf, 21)
            self.assertEqual(meta["stripped"], [])
            self.assertFalse(meta["legacy"])

    def test_dangerous_fields_stripped_on_export_and_import(self):
        s = bm.settings_from_preset("universal_mp4")
        s.extra_args = "-i /etc/passwd"
        s.watermark_path = "/home/user/secret-logo.png"
        s.overwrite = "overwrite"
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "pack.json")
            bm.export_settings(s, path)
            text = Path(path).read_text(encoding="utf-8")
            self.assertNotIn("/etc/passwd", text)
            self.assertNotIn("secret-logo", text)
            loaded, meta = bm.import_preset_pack(path)
            self.assertEqual(loaded.extra_args, "")
            self.assertEqual(loaded.watermark_path, "")
            self.assertEqual(loaded.overwrite, "rename")
            # 惡意手改嘅舊版檔同樣被剔
            evil = Path(td) / "evil.json"
            evil.write_text(json.dumps({
                "preset": "phone", "extra_args": "-vf movie=/etc/passwd",
                "watermark_path": "/root/x.png", "overwrite": "overwrite",
                "name_template": "../../evil"}), encoding="utf-8")
            loaded2, meta2 = bm.import_preset_pack(str(evil))
            self.assertEqual(loaded2.extra_args, "")
            self.assertEqual(loaded2.overwrite, "rename")
            self.assertEqual(loaded2.name_template, "{name}")
            self.assertTrue(meta2["legacy"])
            for f in ("extra_args", "watermark_path", "overwrite",
                      "name_template"):
                self.assertIn(f, meta2["stripped"])

    def test_invalid_values_rejected_not_guessed(self):
        bad_cases = [
            {"quality": "ultra"}, {"crf": 999}, {"crf": "high"},
            {"parallel": 99}, {"width": -5}, {"rotate": 45},
            {"container": "mp4; rm -rf"}, {"abitrate": "fast"},
            {"crop": "1:2:3"}, {"audio_tracks": "all;evil"},
            {"silence_threshold": "loud"}, {"trim_start": "abc"},
            {"loudnorm": "yes"}, {"speed_factor": 10},
        ]
        for bad in bad_cases:
            with self.assertRaises(ValueError, msg=str(bad)):
                bm.sanitize_settings_dict(bad)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.json"
            p.write_text(json.dumps({"format": "batchmedia-preset",
                                     "schema": 99, "settings": {}}),
                         encoding="utf-8")
            with self.assertRaises(ValueError):
                bm.import_preset_pack(str(p))
            p.write_text("not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                bm.import_preset_pack(str(p))

    def test_unknown_preset_falls_back_with_note(self):
        clean, notes = bm.sanitize_settings_dict({"preset": "nope"})
        self.assertEqual(clean["preset"], "universal_mp4")
        self.assertIn("preset", notes)

    def test_cli_export_import_and_convert_dry_run(self):
        with tempfile.TemporaryDirectory() as td:
            pack = str(Path(td) / "p.json")
            self.assertEqual(bm.cli(["preset-export", pack,
                                     "--preset", "phone",
                                     "--name", "Test"]), 0)
            self.assertEqual(bm.cli(["--lang", "en", "preset-import",
                                     pack]), 0)
            self.assertEqual(bm.cli(["preset-import",
                                     str(Path(td) / "missing.json")]), 2)

    def test_i18n_keys_trilingual(self):
        for key in ("preset_export", "preset_import", "preset_exported",
                    "preset_imported", "preset_stripped", "preset_legacy",
                    "err_preset_pack"):
            for lang in ("zh-Hant", "zh-Hans", "en"):
                self.assertTrue(bm.I18N[lang][key].strip(), (lang, key))
        self.assertEqual(set(bm.I18N["zh-Hant"]), set(bm.I18N["en"]))
        self.assertEqual(set(bm.I18N["zh-Hant"]), set(bm.I18N["zh-Hans"]))


if __name__ == "__main__":
    unittest.main()

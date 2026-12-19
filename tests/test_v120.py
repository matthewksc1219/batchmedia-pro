#!/usr/bin/env python3
"""v1.2.0：三語補齊（工具卡／預檢／錯誤）＋無障礙（字體／高對比／快捷鍵）。"""
import json, os, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import batch_media as bm  # noqa: E402

LANGS = ("zh-Hant", "zh-Hans", "en")


class I18nCompleteTest(unittest.TestCase):
    def test_all_langs_same_keys_no_empty(self):
        base = set(bm.I18N["zh-Hant"])
        self.assertGreaterEqual(len(base), 130)
        for lang in LANGS:
            self.assertEqual(set(bm.I18N[lang]), base, lang)
            for key, val in bm.I18N[lang].items():
                self.assertTrue(val.strip(), f"{lang} {key} 空字串")

    def test_tool_and_preset_cards_trilingual(self):
        for name in bm.TOOLS:
            for lang in LANGS:
                label, desc = bm.tool_text(name, lang)
                self.assertTrue(label and desc, (name, lang))
        for name in bm.PRESETS:
            for lang in LANGS:
                label, desc = bm.preset_text(name, lang)
                self.assertTrue(label and desc, (name, lang))
        self.assertEqual(bm.tool_text("merge", "en")[0], "Merge files")
        self.assertEqual(bm.preset_text("phone", "zh-Hans")[0], "手机")
        # 搜尋跨語言：英文名搵到卡
        self.assertIn("phone", bm.search_presets("Phone"))
        self.assertIn("extract_mp3", bm.search_presets("Extract MP3"))

    def test_friendly_errors_trilingual(self):
        cases = ["合併至少需要 2 個檔案", "變速範圍係 0.5x–2x",
                 "請先揀水印／Logo 圖檔", "來源冇音軌", "未知預設：x",
                 "Permission denied: /root/x", "No space left on device"]
        for msg in cases:
            for lang in LANGS:
                out = bm.friendly_error(msg, lang)
                self.assertTrue(out.strip())
                if lang == "en":
                    self.assertNotIn("合併", out)
        self.assertIn("at least 2", bm.friendly_error(cases[0], "en"))
        # 唔識嘅錯誤保留原文細節
        self.assertIn("weird-42", bm.friendly_error("weird-42", "en"))

    def test_preflight_and_recommend_trilingual(self):
        info = bm.MediaInfo(path="x.mp4", duration=60, width=1920, height=1080,
                            vcodec="h264", acodec="aac", size=10_000_000,
                            video_streams=[{}], audio_streams=[{}])
        for lang in LANGS:
            preset, reason = bm.recommend_preset(info, lang)
            self.assertEqual(preset, "universal_mp4")
            self.assertTrue(reason.strip())
        self.assertIn("any device", bm.recommend_preset(info, "en")[1])
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "clip.mp4"
            # 用 ffmpeg 整一條真合成片做預檢
            import subprocess
            subprocess.run([bm.FFMPEG, "-hide_banner", "-loglevel", "error",
                            "-f", "lavfi", "-i",
                            "testsrc2=size=320x240:rate=25:duration=2",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-y", str(src)], check=True)
            s = bm.settings_from_preset("universal_mp4")
            en = bm.preflight([str(src)], s, td, lang="en")
            self.assertIn("files", en["plain"])
            self.assertIn("recommended", en["report"])
            hans = bm.preflight([str(src)], s, td, lang="zh-Hans")
            self.assertIn("个文件", hans["plain"])
            hant = bm.preflight([str(src)], s, td)
            self.assertIn("個檔案", hant["plain"])


class AccessibilityTest(unittest.TestCase):
    def test_font_scales(self):
        self.assertEqual(bm.scaled_font_size(11, "standard"), 11)
        self.assertGreater(bm.scaled_font_size(11, "large"), 11)
        self.assertGreater(bm.scaled_font_size(11, "extra_large"),
                           bm.scaled_font_size(11, "large"))
        self.assertEqual(bm.scaled_font_size(11, "不存在"), 11)

    def test_high_contrast_meets_wcag(self):
        th = bm.THEMES["high_contrast"]
        # WCAG AA 一般文字 4.5:1；高對比主題要過 AAA 7:1
        self.assertGreaterEqual(bm.contrast_ratio(th["fg"], th["bg"]), 7.0)
        self.assertGreaterEqual(bm.contrast_ratio(th["accent"], th["bg"]), 7.0)
        self.assertGreaterEqual(
            bm.contrast_ratio(th["on_accent"], th["accent"]), 7.0)

    def test_prefs_roundtrip_and_validation(self):
        with tempfile.TemporaryDirectory() as td:
            old = os.environ.get("BATCHMEDIA_UI_PREFS")
            os.environ["BATCHMEDIA_UI_PREFS"] = str(Path(td) / "ui.json")
            try:
                saved = bm.save_ui_prefs(dict(lang="en", mode="advanced",
                                              font_size="extra_large",
                                              high_contrast=True,
                                              evil="x"))
                self.assertNotIn("evil", saved)
                loaded = bm.load_ui_prefs()
                self.assertEqual(loaded, saved)
                # 壞值自動修正，唔崩
                Path(td, "ui.json").write_text(json.dumps(
                    dict(lang="xx", mode="weird", font_size="huge",
                         high_contrast="yes")), encoding="utf-8")
                fixed = bm.load_ui_prefs()
                self.assertEqual(fixed["lang"], "zh-Hant")
                self.assertEqual(fixed["mode"], "normal")
                self.assertEqual(fixed["font_size"], "standard")
            finally:
                if old is None:
                    os.environ.pop("BATCHMEDIA_UI_PREFS", None)
                else:
                    os.environ["BATCHMEDIA_UI_PREFS"] = old

    def test_shortcuts_listed_trilingual(self):
        self.assertGreaterEqual(len(bm.SHORTCUTS), 10)
        for lang in LANGS:
            text = bm.shortcuts_text(lang)
            self.assertIn("Ctrl+O", text)
            self.assertIn("F1", text)
        self.assertIn("Add files", bm.shortcuts_text("en"))

    def test_cli_lang_and_shortcuts(self):
        self.assertEqual(bm.cli(["--lang", "en", "--shortcuts"]), 0)
        self.assertEqual(bm.cli(["--lang", "zh-Hans", "--list-presets"]), 0)


class GuiSmokeTest(unittest.TestCase):
    def test_gui_opens_english_extra_large_high_contrast(self):
        try:
            import tkinter as tk
            probe = tk.Tk(); probe.destroy()
        except Exception:
            self.skipTest("無顯示器（CI 無 X 時跳過，Xvfb 可跑）")
        with tempfile.TemporaryDirectory() as td:
            old = {k: os.environ.get(k) for k in
                   ("BATCHMEDIA_UI_PREFS", "BATCHMEDIA_HISTORY")}
            os.environ["BATCHMEDIA_UI_PREFS"] = str(Path(td) / "ui.json")
            os.environ["BATCHMEDIA_HISTORY"] = str(Path(td) / "h.json")
            bm.save_ui_prefs(dict(lang="en", mode="normal",
                                  font_size="extra_large", high_contrast=True))
            seen = {}
            real_mainloop = tk.Tk.mainloop
            def fake_mainloop(root_self):
                texts = []
                def walk(w):
                    try:
                        texts.append(str(w.cget("text")))
                    except Exception:
                        pass
                    for c in w.winfo_children():
                        walk(c)
                root_self.update_idletasks(); walk(root_self)
                seen["texts"] = texts
                seen["bg"] = str(root_self.cget("background"))
                root_self.destroy()
            tk.Tk.mainloop = fake_mainloop
            try:
                self.assertEqual(bm.run_gui(), 0)
            finally:
                tk.Tk.mainloop = real_mainloop
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            joined = "\n".join(seen["texts"])
            self.assertIn("Accessibility", joined)
            self.assertIn("Merge files", joined)      # 工具卡英文
            self.assertIn("Universal MP4", joined)    # 用途卡英文
            self.assertIn("Preflight", joined)        # 預檢掣英文


if __name__ == "__main__":
    unittest.main()

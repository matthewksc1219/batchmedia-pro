#!/usr/bin/env python3
"""BatchMedia Pro v1.1.0 新功能測試：預檢/推薦/試轉/工具/歷史/自動化。
執行：python3 -m unittest discover -s tests -v
"""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import batch_media as bm  # noqa: E402

FF = bm.FFMPEG


def gen(args, out):
    r = subprocess.run([FF, "-hide_banner", "-nostdin", "-y"] + args + [str(out)],
                       capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]


class V110Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert FF and bm.FFPROBE
        cls.tmp = Path(tempfile.mkdtemp(prefix="batchmedia_v110_"))
        os.environ["BATCHMEDIA_HISTORY"] = str(cls.tmp / "history.json")
        src = cls.tmp / "src"; src.mkdir(); cls.src = src
        gen(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=3",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
             "-f", "lavfi", "-i", "sine=frequency=880:duration=3",
             "-map", "0:v", "-map", "1:a", "-map", "2:a",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-metadata:s:a:0", "language=chi",
             "-metadata:s:a:1", "language=eng"], src / "dual.mp4")
        gen(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=330:duration=2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"],
            src / "a.mp4")
        gen(["-f", "lavfi", "-i", "testsrc2=size=256x144:rate=25:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=550:duration=2",
             "-c:v", "libvpx-vp9", "-b:v", "200k", "-c:a", "libopus"],
            src / "b.webm")
        # 黑邊片
        gen(["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=2",
             "-vf", "pad=320:240:0:30:black",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an"],
            src / "blackbars.mp4")
        # 有靜音段：聲 1s + 靜 1.5s + 聲 1s（影片版）
        gen(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=3.5",
             "-f", "lavfi", "-i",
             "aevalsrc=if(between(t\\,1\\,2.5)\\,0\\,sin(2*PI*440*t)):d=3.5",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-shortest"], src / "silence.mp4")
        gen(["-f", "lavfi", "-i", "sine=frequency=440:duration=2",
             "-c:a", "flac"], src / "song.flac")
        shutil.copy(src / "a.mp4", src / "a_copy.mp4")
        gen(["-f", "lavfi", "-i", "color=c=red:size=80x40:duration=0.1",
             "-frames:v", "1"], src / "logo.png")
        cls.counter = 0

    def outdir(self):
        type(self).counter += 1
        d = self.tmp / f"out{type(self).counter}"; d.mkdir()
        return str(d)

    def settings(self, **kw):
        s = bm.settings_from_preset("universal_mp4")
        for k, v in kw.items():
            setattr(s, k, v)
        return s

    def test_01_preflight_and_dry_run(self):
        s = self.settings()
        pf = bm.preflight([str(self.src / "dual.mp4"),
                           str(self.src / "blackbars.mp4")], s, self.outdir())
        self.assertEqual(len(pf["files"]), 2)
        self.assertGreater(pf["total_est_bytes"], 0)
        self.assertGreater(pf["total_est_seconds"], 0)
        self.assertTrue(pf["space_ok"])
        self.assertIn("預計輸出", pf["plain"])
        hints = " ".join(h for r in pf["files"] for h in r["hints"])
        self.assertIn("黑邊", hints)
        r = subprocess.run([sys.executable, str(ROOT / "batch_media.py"),
                            "convert", str(self.src / "dual.mp4"),
                            "--dry-run", "-o", self.outdir()],
                           capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("預計輸出", r.stdout)

    def test_02_recommend_and_duplicates(self):
        preset, reason = bm.recommend_preset(bm.probe(self.src / "song.flac"))
        self.assertEqual(preset, "audio_flac")
        self.assertTrue(reason)
        preset, _ = bm.recommend_preset(bm.probe(self.src / "dual.mp4"))
        self.assertIn(preset, bm.PRESETS)
        dupes = bm.find_duplicates([str(self.src / "a.mp4"),
                                    str(self.src / "a_copy.mp4"),
                                    str(self.src / "dual.mp4")], "sample")
        self.assertEqual(len(dupes), 1)
        self.assertEqual(len(dupes[0]["files"]), 2)
        dupes_full = bm.find_duplicates([str(self.src / "a.mp4"),
                                         str(self.src / "a_copy.mp4")], "full")
        self.assertEqual(len(dupes_full), 1)
        self.assertEqual(bm.find_duplicates([str(self.src / "a.mp4")], "off"), [])

    def test_03_trial_preview(self):
        result = bm.trial_preview(str(self.src / "dual.mp4"),
                                  self.settings(), self.outdir(), seconds=10)
        self.assertTrue(Path(result["preview"]).exists())
        self.assertGreater(result["estimated_full_bytes"], 0)
        self.assertIn("試轉", result["plain"])

    def test_04_gif_and_contact_sheet(self):
        s = self.settings(gif_fps=10, gif_width=240)
        r = bm.run_tool("gif", [str(self.src / "a.mp4")], self.outdir(), s)
        self.assertTrue(r["verified"], r)
        self.assertTrue(r["outputs"][0].endswith(".gif"))
        self.assertGreater(Path(r["outputs"][0]).stat().st_size, 1000)
        s = self.settings(sheet_cols=3, sheet_rows=2, sheet_width=160)
        r = bm.run_tool("contact_sheet", [str(self.src / "dual.mp4")],
                        self.outdir(), s)
        self.assertTrue(r["verified"], r)
        info = bm.probe(r["outputs"][0])
        self.assertGreaterEqual(info.width, 480)

    def test_05_merge_copy_and_transcode(self):
        s = self.settings()
        r = bm.run_tool("merge", [str(self.src / "a.mp4"),
                                  str(self.src / "a_copy.mp4")],
                        self.outdir(), s)
        self.assertTrue(r["verified"], r)
        self.assertAlmostEqual(bm.probe(r["outputs"][0]).duration, 4, delta=0.6)
        r = bm.run_tool("merge", [str(self.src / "a.mp4"),
                                  str(self.src / "b.webm")],
                        self.outdir(), s)
        self.assertTrue(r["verified"], r)
        self.assertIn("統一轉碼", r["note"])
        self.assertAlmostEqual(bm.probe(r["outputs"][0]).duration, 4, delta=0.6)

    def test_06_split(self):
        s = self.settings(split_seconds=1.2)
        r = bm.run_tool("split", [str(self.src / "dual.mp4")],
                        self.outdir(), s)
        self.assertTrue(r["verified"], r)
        self.assertGreaterEqual(len(r["outputs"]), 2)
        for o in r["outputs"]:
            self.assertGreater(bm.probe(o).duration, 0.3)

    def test_07_remove_silence(self):
        s = self.settings()
        r = bm.run_tool("silence", [str(self.src / "silence.mp4")],
                        self.outdir(), s)
        self.assertTrue(r["verified"], r)
        dur = bm.probe(r["outputs"][0]).duration
        self.assertLess(dur, 3.2)   # 原 3.5s，剪走約 1.5s 靜音
        self.assertGreater(dur, 1.2)

    def test_08_speed_and_watermark(self):
        s = self.settings(speed_factor=2.0)
        r = bm.run_tool("speed", [str(self.src / "dual.mp4")],
                        self.outdir(), s)
        self.assertTrue(r["verified"], r)
        self.assertAlmostEqual(bm.probe(r["outputs"][0]).duration, 1.5, delta=0.4)
        s = self.settings(watermark_path=str(self.src / "logo.png"),
                          watermark_pos="top-left", watermark_opacity=0.6,
                          watermark_scale=0.25)
        r = bm.run_tool("watermark", [str(self.src / "a.mp4")],
                        self.outdir(), s)
        self.assertTrue(r["verified"], r)
        self.assertEqual(bm.probe(r["outputs"][0]).vcodec, "h264")

    def test_09_audio_tracks(self):
        r = bm.run_tool("audio_tracks", [str(self.src / "dual.mp4")],
                        self.outdir(), self.settings())
        self.assertTrue(r["verified"], r)
        self.assertEqual(len(r["outputs"]), 2)
        for o in r["outputs"]:
            self.assertFalse(bm.probe(o).video_streams)

    def test_10_history_and_settings_io(self):
        s = self.settings()
        jobs = [bm.Job(src=str(self.src / "song.flac"),
                       settings=bm.settings_from_preset("audio_mp3"))]
        report = bm.BatchRunner(jobs, self.outdir()).run()
        self.assertEqual(report["done"], 1)
        hist = bm.load_history(10)
        self.assertTrue(any(e["tool"] == "convert" for e in hist), hist)
        self.assertTrue(any(e["tool"] == "gif" for e in bm.load_history(50)))
        path = str(self.tmp / "settings.json")
        bm.export_settings(s, path)
        s2 = bm.import_settings(path)
        self.assertEqual(s2.preset, s.preset)
        self.assertEqual(s2.gif_width, s.gif_width)
        r = subprocess.run([sys.executable, str(ROOT / "batch_media.py"),
                            "history"], capture_output=True, text=True,
                           env={**os.environ})
        self.assertIn("convert", r.stdout)

    def test_11_parallel_retry_verify(self):
        self.assertIn(bm.suggested_parallel(), (1, 2, 3, 4))
        good, _ = bm.verify_output(self.src / "dual.mp4")
        self.assertTrue(good)
        bad = self.tmp / "bad.mp4"; bad.write_bytes(b"junk" * 100)
        good, _ = bm.verify_output(bad)
        self.assertFalse(good)
        # 自訂參數故意寫錯 → 首次失敗 → 安全參數重試成功
        s = self.settings(extra_args="-not_a_real_option_xyz")
        jobs = [bm.Job(src=str(self.src / "a.mp4"), settings=s)]
        report = bm.BatchRunner(jobs, self.outdir()).run()
        self.assertEqual(report["done"], 1, jobs[0].error)
        self.assertTrue(any("重試" in n for n in jobs[0].notes), jobs[0].notes)

    def test_12_automation_pipeline(self):
        out = self.tmp / "auto_out"
        r = subprocess.run([sys.executable, str(ROOT / "automation.py"),
                            "--skip-tests", "--out-dir", str(out)],
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((out / "BatchMediaPro.zip").exists())
        self.assertTrue((out / "BatchMediaPro.zip.sha256").exists())
        manifest = json.loads((out / "upload_manifest.json").read_text())
        self.assertTrue(manifest["utf8"])
        self.assertTrue(manifest["binary"])       # icon/screenshots
        self.assertTrue(manifest["workflow"])     # .github/workflows/build.yml
        self.assertIn("合併報告", (out / "automation_report.md").read_text())
        wf = (ROOT / ".github" / "workflows" / "build.yml").read_text()
        self.assertIn("release-draft-manifest", wf)
        self.assertIn("contents: read", wf)

    def test_13_cli_tools(self):
        out = self.outdir()
        r = subprocess.run([sys.executable, str(ROOT / "batch_media.py"),
                            "gif", str(self.src / "a.mp4"), "-o", out],
                           capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(list(Path(out).glob("*.gif"))), 1)
        out = self.outdir()
        r = subprocess.run([sys.executable, str(ROOT / "batch_media.py"),
                            "speed", str(self.src / "a.mp4"),
                            "--factor", "0.5", "-o", out],
                           capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(list(Path(out).glob("*.mp4"))), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

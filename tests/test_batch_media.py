#!/usr/bin/env python3
"""BatchMedia Pro 自動測試：生成合成素材，實測批量轉檔各功能，ffprobe 驗證輸出。
執行：python3 -m unittest discover -s tests -v
"""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import batch_media as bm  # noqa: E402

FF = bm.FFMPEG

def gen(args, out):
    r = subprocess.run([FF, "-hide_banner", "-nostdin", "-y"] + args + [str(out)],
                       capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]

class BatchMediaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert FF and bm.FFPROBE, "測試需要 FFmpeg"
        cls.tmp = Path(tempfile.mkdtemp(prefix="batchmedia_test_"))
        src = cls.tmp / "src"; src.mkdir()
        cls.src = src
        srt = src / "sub.srt"
        srt.write_text("1\n00:00:00,200 --> 00:00:02,500\n你好，批量轉檔測試\n",
                       encoding="utf-8")
        # H.264 MP4：雙音軌 + 字幕
        gen(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=3",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
             "-f", "lavfi", "-i", "sine=frequency=880:duration=3",
             "-i", str(srt), "-map", "0:v", "-map", "1:a", "-map", "2:a",
             "-map", "3:s", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-c:s", "mov_text",
             "-metadata:s:a:0", "language=chi", "-metadata:s:a:1", "language=eng",
             ], src / "dual.mp4")
        gen(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=330:duration=2",
             "-c:v", "libx265", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-tag:v", "hvc1"], src / "hevc.mkv")
        gen(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=550:duration=2",
             "-c:v", "libvpx-vp9", "-b:v", "300k", "-c:a", "libopus",
             ], src / "clip.webm")
        gen(["-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=660:duration=2",
             "-c:v", "mpeg4", "-c:a", "aac", ], src / "clip.mov")
        for name, codec in (("song.mp3", "libmp3lame"), ("song.flac", "flac"),
                            ("song.wav", "pcm_s16le")):
            gen(["-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                 "-c:a", codec], src / name)
        # 交錯 PAL 25i
        gen(["-f", "lavfi", "-i", "testsrc2=size=720x576:rate=50:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
             "-vf", "tinterlace=interleave_top", "-r", "25",
             "-c:v", "libx264", "-flags", "+ilme+ildct",
             "-x264-params", "tff=1", "-pix_fmt", "yuv420p",
             "-c:a", "aac", ], src / "pal_interlaced.mp4")
        (src / "corrupt.mp4").write_bytes(b"not a real video file" * 100)
        nested = src / "album" / "disc1"; nested.mkdir(parents=True)
        gen(["-f", "lavfi", "-i", "sine=frequency=220:duration=1",
             "-c:a", "flac"], nested / "track.flac")
        cls.counter = 0

    def outdir(self):
        type(self).counter += 1
        d = self.tmp / f"out{self.counter}"
        d.mkdir()
        return d

    def convert(self, files, settings, out=None, rels=None):
        out = out or self.outdir()
        jobs = [bm.Job(src=str(f), rel_dir=(rels[i] if rels else ""),
                       settings=bm.Settings.from_dict(settings.to_dict()))
                for i, f in enumerate(files)]
        report = bm.BatchRunner(jobs, str(out)).run()
        return jobs, report, out

    def test_01_probe_and_codecs(self):
        info = bm.probe(self.src / "dual.mp4")
        self.assertEqual(info.vcodec, "h264")
        self.assertEqual(len(info.audio_streams), 2)
        self.assertEqual(len(info.subtitle_streams), 1)
        self.assertAlmostEqual(info.duration, 3, delta=0.3)
        enc = bm.list_encoders()
        self.assertGreater(len(enc), 100)
        avail = bm.codec_availability()
        self.assertEqual(avail["video"]["h264"], "libx264")

    def test_02_batch_presets_parallel(self):
        s = bm.settings_from_preset("universal_mp4")
        s.parallel = 2
        files = [self.src / n for n in ("dual.mp4", "hevc.mkv", "clip.webm", "clip.mov")]
        jobs, report, out = self.convert(files, s)
        self.assertEqual(report["done"], 4, report)
        for j in jobs:
            info = bm.probe(j.output)
            self.assertEqual(info.vcodec, "h264", j.output)
            self.assertEqual(info.acodec, "aac")
        dual = bm.probe(jobs[0].output)
        self.assertEqual(len(dual.audio_streams), 2)  # 多音軌保留

    def test_03_audio_batch(self):
        s = bm.settings_from_preset("audio_opus")
        files = [self.src / n for n in ("song.mp3", "song.flac", "song.wav")]
        jobs, report, _ = self.convert(files, s)
        self.assertEqual(report["done"], 3, report)
        for j in jobs:
            self.assertEqual(bm.probe(j.output).acodec, "opus")

    def test_04_lossless_copy_mkv(self):
        s = bm.settings_from_preset("mkv_copy")
        jobs, report, _ = self.convert([self.src / "dual.mp4"], s)
        self.assertEqual(report["done"], 1, report)
        info = bm.probe(jobs[0].output)
        self.assertEqual(info.vcodec, "h264")
        self.assertEqual(len(info.audio_streams), 2)
        self.assertEqual(len(info.subtitle_streams), 1)

    def test_05_prores_and_dnxhr(self):
        for preset, codec in (("prores", "prores"), ("dnxhr", "dnxhd")):
            s = bm.settings_from_preset(preset)
            jobs, report, _ = self.convert([self.src / "clip.mov"], s)
            self.assertEqual(report["done"], 1, (preset, report, jobs[0].error))
            self.assertEqual(bm.probe(jobs[0].output).vcodec, codec)

    def test_06_av1_and_vp9(self):
        s = bm.settings_from_preset("av1")
        jobs, report, _ = self.convert([self.src / "clip.mov"], s)
        self.assertEqual(report["done"], 1, (report, jobs[0].error))
        self.assertEqual(bm.probe(jobs[0].output).vcodec, "av1")
        s = bm.settings_from_preset("webm")
        jobs, report, _ = self.convert([self.src / "clip.mov"], s)
        self.assertEqual(report["done"], 1, (report, jobs[0].error))
        info = bm.probe(jobs[0].output)
        self.assertEqual((info.vcodec, info.acodec), ("vp9", "opus"))

    def test_07_extract_audio(self):
        for preset, codec in (("extract_mp3", "mp3"), ("extract_flac", "flac"),
                              ("extract_wav", "pcm_s16le")):
            s = bm.settings_from_preset(preset)
            jobs, report, _ = self.convert([self.src / "dual.mp4"], s)
            self.assertEqual(report["done"], 1, (preset, jobs[0].error))
            info = bm.probe(jobs[0].output)
            self.assertEqual(info.acodec, codec)
            self.assertFalse(info.video_streams)

    def test_08_keep_structure_and_overwrite_skip(self):
        files = bm.collect_files([str(self.src / "album")], recursive=True)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0][1], "disc1")
        s = bm.settings_from_preset("audio_mp3")
        s.keep_structure = True
        out = self.outdir()
        jobs, report, _ = self.convert([files[0][0]], s, out, rels=[files[0][1]])
        self.assertEqual(report["done"], 1)
        self.assertTrue((out / "disc1" / "track.mp3").exists())
        s.overwrite = "skip"
        jobs, report, _ = self.convert([files[0][0]], s, out, rels=[files[0][1]])
        self.assertEqual(jobs[0].status, "跳過")

    def test_09_failure_skipped(self):
        s = bm.settings_from_preset("universal_mp4")
        jobs, report, _ = self.convert(
            [self.src / "corrupt.mp4", self.src / "clip.mov"], s)
        self.assertEqual((report["done"], report["failed"]), (1, 1), report)
        self.assertFalse(list(Path(jobs[1].output).parent.glob("*.part.*")))

    def test_10_target_size_two_pass(self):
        s = bm.settings_from_preset("universal_mp4")
        s.target_mb = 0.25
        jobs, report, _ = self.convert([self.src / "dual.mp4"], s)
        self.assertEqual(report["done"], 1, jobs[0].error)
        size_mb = Path(jobs[0].output).stat().st_size / 1048576
        self.assertLess(size_mb, 0.4)
        self.assertGreater(size_mb, 0.05)

    def test_11_trim_loudnorm_subtitle(self):
        s = bm.settings_from_preset("universal_mp4")
        s.trim_start, s.trim_end = "0.5", "1.5"
        s.loudnorm = True
        jobs, report, _ = self.convert([self.src / "dual.mp4"], s)
        self.assertEqual(report["done"], 1, jobs[0].error)
        self.assertAlmostEqual(bm.probe(jobs[0].output).duration, 1.0, delta=0.35)
        s = bm.settings_from_preset("universal_mp4")
        s.subtitle_mode = "extract"
        jobs, report, out = self.convert([self.src / "dual.mp4"], s)
        self.assertEqual(report["done"], 1, jobs[0].error)
        self.assertTrue((out / "dual.srt").exists())
        s.subtitle_mode = "burn"
        jobs, report, _ = self.convert([self.src / "dual.mp4"], s)
        self.assertEqual(report["done"], 1, jobs[0].error)
        self.assertEqual(len(bm.probe(jobs[0].output).subtitle_streams), 0)

    def test_12_deinterlace_smooth(self):
        info = bm.probe(self.src / "pal_interlaced.mp4")
        s = bm.settings_from_preset("universal_mp4")
        s.deinterlace = True
        jobs, report, _ = self.convert([self.src / "pal_interlaced.mp4"], s)
        self.assertEqual(report["done"], 1, jobs[0].error)
        out = bm.probe(jobs[0].output)
        self.assertGreater(out.fps, 40, f"來源 fps={info.fps} 輸出 fps={out.fps}")

    def test_13_advanced_custom_and_template(self):
        s = bm.settings_from_preset("universal_mp4")
        s.vcodec, s.acodec = "custom:libx264", "custom:libmp3lame"
        s.container = "mkv"
        s.name_template = "{name}_{preset}_{index}"
        s.width, s.height = 320, 180
        jobs, report, _ = self.convert([self.src / "clip.mov"], s)
        self.assertEqual(report["done"], 1, jobs[0].error)
        self.assertIn("universal_mp4_001", Path(jobs[0].output).name)
        info = bm.probe(jobs[0].output)
        self.assertEqual((info.vcodec, info.acodec, info.width),
                         ("h264", "mp3", 240))  # 320x180 框內等比縮放
        # 預設 JSON 往返
        s2 = bm.Settings.from_dict(json.loads(json.dumps(s.to_dict())))
        self.assertEqual(s2.vcodec, "custom:libx264")
        # 指令預覽可建構
        cmd, _ = bm.build_command(s, str(self.src / "clip.mov"), "/tmp/x.mkv",
                                  bm.probe(self.src / "clip.mov"))
        self.assertIn("libx264", cmd)

    def test_14_cli(self):
        out = self.outdir()
        r = subprocess.run([sys.executable, str(ROOT / "batch_media.py"),
                            "convert", str(self.src / "song.wav"),
                            str(self.src / "song.flac"),
                            "--preset", "audio_mp3", "-o", str(out),
                            "--parallel", "2"],
                           capture_output=True, text=True, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(list(out.glob("*.mp3"))), 2)
        r = subprocess.run([sys.executable, str(ROOT / "batch_media.py"),
                            "--list-codecs"], capture_output=True, text=True)
        self.assertIn("libx264", r.stdout)
        r = subprocess.run([sys.executable, str(ROOT / "batch_media.py"),
                            "--probe", str(self.src / "dual.mp4")],
                           capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)["vcodec"], "h264")

    def test_15_watch_folder(self):
        watch = self.tmp / "watch"; watch.mkdir()
        out = self.outdir()
        (watch / "new.wav").write_bytes((self.src / "song.wav").read_bytes())
        s = bm.settings_from_preset("audio_mp3")
        result = bm.watch_folder(str(watch), str(out), s, interval=0.1,
                                 max_rounds=3)
        self.assertEqual(result["done"], 1)
        self.assertTrue((out / "new.mp3").exists())

    def test_16_never_overwrite_source(self):
        s = bm.settings_from_preset("universal_mp4")
        s.overwrite = "overwrite"
        jobs, report, _ = self.convert([self.src / "clip.mov"], s,
                                       out=self.src)
        self.assertEqual(report["done"], 1, jobs[0].error)
        self.assertTrue((self.src / "clip.mov").exists())

if __name__ == "__main__":
    unittest.main(verbosity=2)

#!/usr/bin/env python3
"""update_check 單元測試（mock，唔連網）：semver / skip / snooze / 頻率 / 三語。"""
import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import update_check as uc

def fetcher(version):
    return lambda url: {"version": version, "url": "https://example.invalid/x",
                        "notes": {"zh-Hant": "繁", "zh-Hans": "简", "en": "notes"}}

class UpdateCheckTest(unittest.TestCase):
    def setUp(self):
        self.state = Path(tempfile.mkdtemp()) / "update_check.json"
    def test_semver(self):
        self.assertTrue(uc.is_newer("2.10.0", "2.9.9"))
        self.assertTrue(uc.is_newer("v1.0.1", "1.0.0"))
        self.assertFalse(uc.is_newer("1.0.0", "1.0.0"))
        self.assertFalse(uc.is_newer("0.9.9", "1.0.0"))
        self.assertEqual(uc.parse_version("bad"), (0, 0, 0))
    def test_update_and_uptodate(self):
        r = uc.check("1.0.0", force=True, state_path=self.state, fetcher=fetcher("1.1.0"), now=1000)
        self.assertEqual(r["status"], "update")
        r = uc.check("1.1.0", force=True, state_path=self.state, fetcher=fetcher("1.1.0"), now=2000)
        self.assertEqual(r["status"], "uptodate")
    def test_daily_gate_and_off(self):
        uc.check("1.0.0", state_path=self.state, fetcher=fetcher("1.1.0"), now=100000)
        r = uc.check("1.0.0", state_path=self.state, fetcher=fetcher("1.2.0"), now=100000 + 3600)
        self.assertEqual(r["status"], "deferred")
        uc.set_frequency("off", self.state)
        r = uc.check("1.0.0", state_path=self.state, fetcher=fetcher("1.2.0"), now=100000 + 30 * 86400)
        self.assertEqual(r["status"], "deferred")
    def test_snooze_and_skip(self):
        uc.snooze(self.state, now=5000)
        r = uc.check("1.0.0", state_path=self.state, fetcher=fetcher("1.1.0"), now=5000 + 86400)
        self.assertEqual(r["status"], "deferred")
        uc.skip_version("1.1.0", self.state)
        state = uc.load_state(self.state); state["snooze_until"] = 0; state["last_check"] = 0
        uc.save_state(state, self.state)
        r = uc.check("1.0.0", state_path=self.state, fetcher=fetcher("1.1.0"), now=900000)
        self.assertEqual(r["status"], "skipped")
        r = uc.check("1.0.0", state_path=self.state, fetcher=fetcher("1.2.0"), now=900000 + 90000)
        self.assertEqual(r["status"], "update")
    def test_failure_silent_and_trilingual(self):
        def boom(url): raise OSError("offline")
        r = uc.check("1.0.0", force=True, state_path=self.state, fetcher=boom, now=1)
        self.assertEqual(r["status"], "failed")
        info = {"status": "update", "version": "9.9.9", "current": "1.0.0",
                "url": "https://example.invalid", "notes": {"zh-Hant": "繁", "zh-Hans": "简", "en": "n"}}
        for lang in ("zh-Hant", "zh-Hans", "en", "zh_Hant"):
            self.assertIn("9.9.9", uc.message(info, lang))

if __name__ == "__main__":
    unittest.main()

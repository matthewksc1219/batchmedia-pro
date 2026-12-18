#!/usr/bin/env python3
"""v1.1.1 版面寬鬆化測試：用途分組／搜尋／最近使用（唔刪功能）。"""
import sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import batch_media as bm  # noqa: E402


class LayoutGroupsTest(unittest.TestCase):
    def test_groups_partition_all_presets(self):
        grouped = [n for names in bm.PRESET_GROUPS.values() for n in names]
        self.assertEqual(sorted(grouped), sorted(bm.PRESETS))
        self.assertEqual(len(grouped), len(set(grouped)))  # 無重複
        self.assertEqual(len(bm.PRESETS), 21)

    def test_first_screen_only_common(self):
        visible = bm.visible_presets()  # 預設常用組
        self.assertLessEqual(len(visible), 6)
        self.assertIn("universal_mp4", visible)
        self.assertEqual(len(bm.visible_presets("all")), 21)

    def test_search_finds_across_groups(self):
        self.assertIn("extract_mp3", bm.search_presets("MP3"))
        self.assertIn("audio_mp3", bm.search_presets("mp3"))
        self.assertIn("phone", bm.search_presets("手機"))
        self.assertIn("youtube", bm.search_presets("youtube"))
        self.assertEqual(bm.search_presets("不存在xyz"), [])
        # 搜尋優先過分組
        self.assertEqual(bm.visible_presets("common", "flac"),
                         bm.search_presets("flac"))

    def test_recent_presets_dedup_and_filter(self):
        history = [
            {"settings": {"preset": "audio_flac"}},
            {"settings": {"preset": "universal_mp4"}},
            {"settings": {"preset": "audio_flac"}},
            {"settings": {"preset": "不存在"}},
            {"kind": "tool"},
        ]
        self.assertEqual(bm.recent_presets(history),
                         ["audio_flac", "universal_mp4"])
        self.assertEqual(bm.visible_presets("recent", "", ["phone"]), ["phone"])
        self.assertEqual(bm.visible_presets("recent", "", []), [])

    def test_group_of_and_i18n_keys(self):
        self.assertEqual(bm.preset_group_of("extract_wav"), "extract_audio")
        self.assertEqual(bm.preset_group_of("mkv_copy"), "archive_edit")
        for lang in ("zh-Hant", "zh-Hans", "en"):
            for key in ("search_presets", "group_recent", "group_common",
                        "group_archive_edit", "group_extract_audio",
                        "group_audio_convert", "group_all",
                        "no_preset_found", "no_recent", "preset_hint"):
                self.assertIn(key, bm.I18N[lang], f"{lang} 缺 {key}")


if __name__ == "__main__":
    unittest.main()


class ToolGroupsTest(unittest.TestCase):
    """v1.1.3：工具區分組兩列，8 卡全保留無重複。"""

    def test_tool_groups_partition_all_tools(self):
        grouped = [n for _, names in bm.TOOL_GROUPS for n in names]
        self.assertEqual(sorted(grouped), sorted(bm.TOOLS))
        self.assertEqual(len(grouped), len(set(grouped)))
        self.assertEqual(len(bm.TOOL_GROUPS), 2)
        for _, names in bm.TOOL_GROUPS:
            self.assertEqual(len(names), 4)

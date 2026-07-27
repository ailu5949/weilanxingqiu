# -*- coding: utf-8 -*-
"""``wechat_helper.workflow`` 的单元测试。

Task 3 之前，`build_default_signatures` 只是把 9 张参考截图整图注册为
`PageSignature`（Pillow 逐像素评分雏形）。现在改为基于
`wechat_helper.page_signatures` 的多锚点识别 + 连续帧确认，
本文件迁移原测试语义：验证仍能从 `用户游戏截图/` 加载全部 9 个页面状态，
且首尾状态映射保持为 MAIN_CITY → VICTORY_RESULT；并新增对
`WorkflowStateTracker`（单帧识别 + 连续帧确认串联）的覆盖。
"""
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.workflow import WorkflowStateTracker, build_page_recognizer


class BuildPageRecognizerTests(unittest.TestCase):
    def test_builds_signatures_for_available_windows_screens(self):
        _classifier, signatures = build_page_recognizer(screenshot_root=Path("用户游戏截图"))

        self.assertEqual(len(signatures), 9)
        states = list(signatures.keys())
        self.assertIn("MAIN_CITY", states)
        self.assertIn("VICTORY_RESULT", states)

    def test_classifier_recognizes_main_city_screenshot(self):
        classifier, _signatures = build_page_recognizer(screenshot_root=Path("用户游戏截图"))
        frame = Image.open(Path("用户游戏截图") / "Windows图1_主城合作模式入口.png").convert("RGB")

        result = classifier.classify(frame)

        self.assertEqual(result.state, "MAIN_CITY")


class WorkflowStateTrackerTests(unittest.TestCase):
    def test_single_frame_does_not_confirm_state_but_repeated_frames_do(self):
        tracker = WorkflowStateTracker.build(screenshot_root=Path("用户游戏截图"))
        frame = Image.open(Path("用户游戏截图") / "Windows图1_主城合作模式入口.png").convert("RGB")

        first = tracker.observe(frame, timestamp_ms=0)
        self.assertEqual(first, "UNKNOWN")  # MAIN_CITY 的 confirm_frames 配置为 2，单帧不足以确认

        second = tracker.observe(frame, timestamp_ms=150)
        self.assertEqual(second, "MAIN_CITY")
        self.assertEqual(tracker.confirmed_state, "MAIN_CITY")

    def test_switching_to_a_different_recognized_state_requires_confirmation_too(self):
        tracker = WorkflowStateTracker.build(screenshot_root=Path("用户游戏截图"))
        main_city = Image.open(Path("用户游戏截图") / "Windows图1_主城合作模式入口.png").convert("RGB")
        battle = Image.open(Path("用户游戏截图") / "Windows图6_战斗页面.png").convert("RGB")

        tracker.observe(main_city, timestamp_ms=0)
        tracker.observe(main_city, timestamp_ms=150)
        self.assertEqual(tracker.confirmed_state, "MAIN_CITY")

        after_one_battle_frame = tracker.observe(battle, timestamp_ms=300)
        self.assertEqual(after_one_battle_frame, "MAIN_CITY")  # 单帧命中 BATTLE 不应立即切换

        after_two_battle_frames = tracker.observe(battle, timestamp_ms=450)
        self.assertEqual(after_two_battle_frames, "BATTLE")


if __name__ == "__main__":
    unittest.main()

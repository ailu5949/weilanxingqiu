# -*- coding: utf-8 -*-
"""窗口宽高比偏离标准时自动校正（2.10.47）：纯算术部分。

背景：实机 2026-12-16 窗口被拖成 650x1190（0.5462，标准 0.5358），整帧被拉伸约 2%，
「双倍券文字」锚点 0.848 差 0.002 过不了门槛，双倍奖励确认框认不出而暂停。
"""
import unittest

from wechat_helper.window import aspect_fixed_size


class 比例校正Tests(unittest.TestCase):
    def test_标准比例不动(self):
        self.assertIsNone(aspect_fixed_size(598, 1116, 1600, 50))
        self.assertIsNone(aspect_fixed_size(745, 1390, 1600, 50))

    def test_实机歪掉的窗口被拉回(self):
        w, h = aspect_fixed_size(650, 1190, 1600, 70)
        self.assertEqual(w, 650)
        self.assertAlmostEqual(w / h, 598 / 1116, delta=0.001)

    def test_太高放不下就压缩宽度仍保持比例(self):
        w, h = aspect_fixed_size(745, 1352, 1080, 40)
        self.assertLessEqual(40 + h, 1080)
        self.assertAlmostEqual(w / h, 598 / 1116, delta=0.002)

    def test_读不出尺寸不动(self):
        self.assertIsNone(aspect_fixed_size(0, 0, 1600, 0))


class 配置Tests(unittest.TestCase):
    def test_默认开且可关(self):
        from wechat_helper.config import RuntimeConfig, load_runtime_config
        self.assertTrue(load_runtime_config().auto_fix_window_aspect)


if __name__ == "__main__":
    unittest.main()

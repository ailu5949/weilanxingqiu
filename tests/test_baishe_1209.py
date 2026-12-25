# -*- coding: utf-8 -*-
"""12 月 9 日右侧白蛇实拍姿态：取材自比与旧左侧留出分别验证。

060907 是满星选卡面板，英雄被遮挡，不能从标题推断具体格位/裁取四星模板。
060724 普通战斗帧的右侧格 6、8 分别清楚可数为一、二星，二者均为取材自比。
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from PIL import Image

_ROOT = Path(__file__).resolve().parents[1]
_来源 = "用户游戏截图/白蛇/ScreenShot_2026-12-09_060724_识别补充.png"


class 右侧白蛇实拍Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector
        from wechat_helper.star_detector import StarDetector

        with Image.open(_ROOT / _来源) as source:
            cls.frame = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        cls.board = BoardDetector.build().detect(cls.frame, mirrored=True)
        cls.ids = HeroDetector.build().identify_board(cls.frame, cls.board, mirrored=True)
        cls.stars = StarDetector.build().detect_board(cls.frame, cls.board, cls.ids, mirrored=True)

    def test_取材格身份与星级自比(self):
        from wechat_helper.board_detector import SlotState

        for 格, 星 in ((6, 1), (8, 2)):
            with self.subTest(格=格, 星=星):
                self.assertIs(self.board.slots[格], SlotState.OCCUPIED)
                self.assertEqual(self.ids[格] and self.ids[格].hero, "白蛇")
                self.assertEqual(self.stars[格] and self.stars[格].star, 星)

    def test_同帧其他格不误认白蛇(self):
        for 格, ident in enumerate(self.ids):
            if 格 in (6, 8):
                continue
            with self.subTest(格=格):
                self.assertTrue(ident is None or ident.hero != "白蛇", ident)

    def test_满星面板不混入棋盘取材(self):
        entries = json.loads((_ROOT / "config/星级模板取材.json").read_text(encoding="utf-8"))
        self.assertFalse(any("060907_928" in e["取材截图"] for e in entries))


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""竞技场战斗页的签名不许取会变的东西（加速那颗六边形里写着 ×1／×2）。"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper import page_signatures as ps

_根 = Path(__file__).resolve().parents[1] / "用户游戏截图" / "竞技场对战"


class 战斗页签名Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sigs = ps.load_page_signatures()
        cls.sigs = sigs
        cls.c = ps.AnchorPageClassifier(sigs, ps.build_anchor_matcher(sigs))

    def test_加速x2与加速x1两种画面都认得出(self):
        for 名 in ("战斗画面2-横向棋盘.png", "战斗画面_加速x1_实机被认成未知页.png"):
            with self.subTest(名):
                帧 = Image.open(_根 / 名).convert("RGB").resize((598, 1116))
                self.assertEqual("ARENA_BATTLE", self.c.classify(帧).state)

    def test_没有锚点取加速那颗按钮(self):
        名字 = [a.name for a in self.sigs["ARENA_BATTLE"].anchors]
        self.assertFalse([n for n in 名字 if "加速" in n], 名字)


if __name__ == "__main__":
    unittest.main()

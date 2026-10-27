# -*- coding: utf-8 -*-
"""彩虹17层合作待机页认不出（实机 2026-10-26／27）。

地图滚动后一只宝箱正好压在「友情商店」后面，那个锚点只剩 0.59，原先两个锚点只中一个 →
UNKNOWN，点完「模式选择合作模式卡片」之后一直点未知页边缘空白、进不去。补两个底栏固定的壳
（「概率掉落」四个字、「拥有」标签），四中二。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.page_signatures import AnchorPageClassifier, build_anchor_matcher, load_page_signatures

_样本 = (
    "用户游戏截图/合作待机/彩虹17层_宝箱压住友情商店.png",
    "用户游戏截图/合作待机/实机1026_1619_被认成未知页.png",
    "用户游戏截图/合作待机/实机1027_1607_被认成未知页.png",
    "用户游戏截图/Windows图2_合作模式待机.png",
)


class 地图滚动后的合作待机页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))

    def test_认成合作待机页(self):
        for path in _样本:
            with self.subTest(path=path):
                frame = Image.open(path).convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
                self.assertEqual("COOP_IDLE", self.classifier.classify(frame).state)


if __name__ == "__main__":
    unittest.main()

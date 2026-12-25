# -*- coding: utf-8 -*-
"""没有顶栏和底部导航的领地页（实机 2026-12-05）。

队员进队后「对方进入战斗超时」，游戏把人放回一张**没有 HUD** 的领地页，并且一直停在
那里（二十多分钟）。领地页签名要求底栏两个锚点全中，于是认成 UNKNOWN 而暂停。
三张实机帧都没有参与取材（锚点取自带 HUD 的正常领地页）。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)

_样本 = Path("用户游戏截图/领地页无顶栏")


class 无顶栏领地页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(cls.signatures, build_anchor_matcher(cls.signatures))

    def _classify(self, path):
        return self.classifier.classify(Image.open(path).convert("RGB"))

    def test_三张实机帧都当领地页(self):
        files = sorted(_样本.glob("*.png"))
        self.assertEqual(3, len(files))
        for path in files:
            with self.subTest(path=path.name):
                result = self._classify(path)
                self.assertEqual("MAIN_CITY", result.state)
                self.assertGreaterEqual(result.confidence, 0.88)

    def test_正常领地页仍按三个锚点认(self):
        result = self._classify("用户游戏截图/Windows图1_主城合作模式入口.png")
        self.assertEqual("MAIN_CITY", result.state)
        self.assertEqual(3, len(result.anchor_hits))

    def test_九比十六裁掉标题栏补白之后照样认(self):
        for path in sorted(_样本.glob("*.png")):
            with self.subTest(path=path.name):
                game = Image.open(path).convert("RGB").resize((598, 1116)).crop((0, 50, 598, 1116))
                padded = Image.new("RGB", (598, 1116), (255, 255, 255))
                padded.paste(game, (0, 50))
                self.assertEqual("MAIN_CITY", self.classifier.classify(padded).state)

    def test_指向的页面必须存在(self):
        for signature in self.signatures.values():
            if signature.resolves_to is not None:
                self.assertIn(signature.resolves_to, self.signatures)


if __name__ == "__main__":
    unittest.main()

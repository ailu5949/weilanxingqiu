# -*- coding: utf-8 -*-
"""战斗页左侧那三颗按钮换了顺序（实机 2026-10-26／27）。

原先从上到下是「统计 / 流畅 / 飘字」，现在是「流畅 / 飘字 / 统计」。`BATTLE` 四个锚点
里三个就是这三颗，各自只在原来的位置上找，于是只剩聊天气泡一个中 → UNKNOWN →
宽限 → `pause_unknown_state`，合成、召唤、强化全都不发生（使用者：「合作进去都不动」）。

**不换取材、只放宽这三个锚点的搜索**：每颗按钮自带深色圆底和字，换到别的槽位也
认得出；两种顺序都要认，因为不知道是游戏统一改了还是按账号设置变的。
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

_新顺序 = (
    "用户游戏截图/战斗页面左栏换序/准备阶段_左栏流畅飘字统计_彩虹13层.png",
    "用户游戏截图/战斗页面左栏换序/实机1026_0807_被认成未知页.png",
)
#: 旧顺序的战斗帧，放宽之后必须照样认得出。
_旧顺序 = (
    "用户游戏截图/Windows图6_战斗页面.png",
    "用户游戏截图/死亡骑士/左侧死亡骑士3星.png",
    "用户游戏截图/死亡骑士/右侧死亡骑士4星.png",
)


class 左栏换序Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))

    def _state(self, path: str) -> str:
        return self.classifier.classify(Image.open(path).convert("RGB")).state

    def test_新顺序认成战斗页(self):
        for path in _新顺序:
            with self.subTest(path=path):
                self.assertEqual(self._state(path), "BATTLE")

    def test_旧顺序照样认成战斗页(self):
        for path in _旧顺序:
            if not Path(path).exists():
                continue
            with self.subTest(path=path):
                self.assertEqual(self._state(path), "BATTLE")


if __name__ == "__main__":
    unittest.main()

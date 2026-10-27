# -*- coding: utf-8 -*-
"""合作主路径页面的锚点冗余（2026-10-27 全语料盘点）。

全语料逐锚点打分：认得出的 631 张里 404 张恰好卡在最低命中数上。战斗页「流畅」「飘字」是开关，
打开时底色变金，「飘字图标」155 张战斗帧里 33 张不中。**开关两种样子挂在同一个锚点上**
（`alt_source_images`），命中数上限不变——单独加成两个锚点会让战斗页的命中数涨上去，压过盖在它上面的
英雄详情面板（实测 3 张变身术截图当场被认成战斗页）。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)

#: 「飘字」开着（金底）的战斗帧，原先飘字图标 0.83~0.86。
_飘字开着 = (
    "用户游戏截图/毒液_右侧棋盘_彩虹11层.png",
    "用户游戏截图/三个新英雄/强袭-死亡骑士-妲己/ScreenShot_2026-09-29_205620_605.png",
)
#: 盖在战斗页上的英雄详情面板，不能因为战斗页多认一颗图标就被抢走。
_英雄详情 = (
    "用户游戏截图/三个新英雄/变身术_点了三星死亡骑士.png",
    "用户游戏截图/三个新英雄/变身术_点了天使_实机.png",
    "用户游戏截图/三个新英雄/变身术_点了安妮_实机未认出.png",
)
#: 原先「方案图标」不中而认不出的队员等待页。
_队员等待 = (
    "用户游戏截图/组队当队员/加入队伍后.png",
    "用户游戏截图/组队当队员/彩虹2层当队员已准备.png",
    "用户游戏截图/组队当队员/彩虹2层，队员未准备状态.png",
)


def _frame(path: str) -> Image.Image:
    return Image.open(path).convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)


class 核心页面冗余Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(cls.signatures, build_anchor_matcher(cls.signatures))

    def test_飘字开着时飘字图标照样中(self):
        for path in _飘字开着:
            with self.subTest(path=path):
                detection = self.classifier.classify(_frame(path))
                self.assertEqual("BATTLE", detection.state)
                self.assertIn("飘字图标", detection.anchor_hits)

    def test_英雄详情面板不被战斗页抢走(self):
        for path in _英雄详情:
            with self.subTest(path=path):
                self.assertEqual("HERO_DETAIL", self.classifier.classify(_frame(path)).state)

    def test_战斗页命中数上限不变(self):
        self.assertEqual(4, len(self.signatures["BATTLE"].anchors))

    def test_队员等待页认得出(self):
        for path in _队员等待:
            with self.subTest(path=path):
                self.assertEqual("MEMBER_WAITING", self.classifier.classify(_frame(path)).state)


if __name__ == "__main__":
    unittest.main()

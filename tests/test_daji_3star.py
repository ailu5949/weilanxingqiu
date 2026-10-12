# -*- coding: utf-8 -*-
"""3 星妲己（品字形三个）的星级取材（2026-10-12）。

实机：彩虹13层当队员，右侧格 10 站着 3 星妲己，变身术一直不用。原因是妲己只有
1、2 星的星级模板，那一格「占用却认不出身份」，变身挑格根本看不见它。

**只有这一张取材、没有留出集**——下面那条「读成 3 星」是自比，证明不了别的局。
真正有分量的是另外两条：同帧格 3 的 1 星妲己不许被新模板抢走，以及左侧那两只
留出妲己（`test_three_new_heroes_board`）照旧。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.policy.transform_policy import pick_transform_slot
from wechat_helper.star_detector import StarDetector

_帧路径 = Path("用户游戏截图/妲己/三星_队员侧格10_彩虹13层.png")


class 三星妲己Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detector = StarDetector.build()
        cls.帧 = Image.open(_帧路径).convert("RGB")

    def test_格10联合判定为三星妲己(self) -> None:
        结果 = self.detector.identify(self.帧, 10, mirrored=True)
        self.assertIsNotNone(结果)
        self.assertEqual(("妲己", 3), (结果.hero, 结果.star))

    def test_同帧一星妲己不被新模板抢走(self) -> None:
        结果 = self.detector.detect(self.帧, 3, "妲己", mirrored=True)
        self.assertIsNotNone(结果)
        self.assertEqual(1, 结果.star)

    def test_主C没三星时挑中这一格去变(self) -> None:
        slots = [None] * 12
        slots[3] = ("妲己", 1)
        slots[4] = ("强袭", None)
        slots[10] = ("妲己", 3)
        self.assertEqual(10, pick_transform_slot(slots, "强袭", min_star=3, max_star=4))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

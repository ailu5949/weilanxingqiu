# -*- coding: utf-8 -*-
"""2026-12-20 实机：难度弹框停在半行位置时整屏一行都读不出；彩虹18、19 在小程序窗口上读不出。

- 18:04 那一帧列表偏了 22~29 像素（0.018 的搜索余量够不着）、头尾两行又被弹框裁掉，
  原先「任何一行读不出形态就整屏作废」，于是拖了几十下也勾不上。
- 18:06 那一帧彩虹16~19 都勾上了，但 18、19 只有 0.879／0.883（门槛 0.90），读成 None，
  程序仍判「还差」。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.recruit_detector import RecruitDetector

_DIR = Path(__file__).resolve().parents[1] / "用户游戏截图" / "难度关卡选择"


def _读(名字):
    image = Image.open(_DIR / 名字).convert("RGB").resize((598, 1116))
    return _检测器.detect(image).visible_layers


_检测器 = RecruitDetector.build()


class 半行偏移Tests(unittest.TestCase):
    def test_偏了半行也读得出几行且层名对(self):
        rows = _读("小程序_半行偏移_第5到8层_1220.png")
        names = [row.name for row in rows]
        self.assertGreaterEqual(len(names), 3)
        self.assertTrue(set(names) <= {"第5层", "第6层", "第7层", "第8层"}, names)
        self.assertTrue(all(not row.ticked for row in rows))

    def test_彩虹16到19勾满且层名都读得出(self):
        rows = _读("小程序_彩虹15~19层_1220.png")
        self.assertEqual(
            [(row.name, row.ticked) for row in rows],
            [("彩虹15层", False), ("彩虹16层", True), ("彩虹17层", True),
             ("彩虹18层", True), ("彩虹19层", True)],
        )


if __name__ == "__main__":
    unittest.main()

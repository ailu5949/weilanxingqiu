# -*- coding: utf-8 -*-
"""``wechat_helper.text_recognizer`` 的单元测试，全部用真实截图验证。

字模在运行时从已标注的参考截图裁剪得到（与页面锚点、棋盘台座模板同一套
做法），因此这些用例既验证识别，也验证字模提取本身没有跑偏。

标注来源：截图文件名（`windows图11_战斗页面_银币495`）以及此前逐张核对过的
资源区数值。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.config import load_regions_config
from wechat_helper.text_recognizer import TextRecognizer

REGIONS = load_regions_config()


def _read(path: str, region_name: str):
    return TextRecognizer.build().read_int(Image.open(path), REGIONS[region_name])


class CoinReadingTests(unittest.TestCase):
    def test_reads_495_from_labelled_screenshot(self):
        self.assertEqual(_read("用户游戏截图/windows图11_战斗页面_银币495.png", "银币"), 495)

    def test_reads_three_digit_coin_values(self):
        cases = {
            "英雄/棋盘+英雄/7个英雄_雪姬_1星.png": 201,
            "状态/银币_强化数量不够召唤数量足够强化的银币数量字体红色.png": 264,
            "状态/召唤前_未召唤英雄.png": 300,
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(_read(path, "银币"), expected)

    def test_reads_two_digit_coin_value(self):
        self.assertEqual(_read("状态/银币_强化跟召唤数量都不够字体红色.png", "银币"), 87)


class CostReadingTests(unittest.TestCase):
    def test_reads_upgrade_and_summon_costs(self):
        frame = "英雄/棋盘+英雄/7个英雄_雪姬_1星.png"

        self.assertEqual(_read(frame, "强化费用"), 100)
        self.assertEqual(_read(frame, "召唤费用"), 90)

    def test_reads_white_cost(self):
        frame = "状态/银币_强化数量不够召唤数量足够强化的银币数量字体红色.png"

        self.assertEqual(_read(frame, "召唤费用"), 110)

    def test_reads_red_cost_when_unaffordable(self):
        """买不起时数字变红，仍必须读得出来——否则恰恰在关键时刻失明。

        红字在灰度上比背景暗、白字比背景亮，两者对比极性相反；若用灰度做
        模板匹配，白字字模在红字上会得到强负分而完全读不出。此用例锁住
        「改用二值掩码匹配」这一修复。
        """
        frame = "状态/银币_强化跟召唤数量都不够字体红色.png"

        self.assertEqual(_read(frame, "召唤费用"), 110)

    def test_reads_cost_that_grows_later_in_the_run(self):
        """费用会随局内进度上涨，不能当常量。"""
        self.assertEqual(
            _read("用户游戏截图/windows图11_战斗页面_银币495.png", "召唤费用"), 380
        )


class AbbreviatedValueTests(unittest.TestCase):
    """超过千位会缩写成 `1.1K`，精确值不可得，必须返回 None 而不是猜。"""

    def test_abbreviated_value_returns_none(self):
        value = _read("状态/银币_强化跟召唤数量都足够.png", "银币")

        self.assertIsNone(value)


class UnreadableRegionTests(unittest.TestCase):
    def test_region_without_digits_returns_none(self):
        frame = Image.open("用户游戏截图/Windows图1_主城合作模式入口.png")

        # 主城画面上并没有战斗资源栏，该区域读不出数字。
        self.assertIsNone(TextRecognizer.build().read_int(frame, REGIONS["银币"]))


if __name__ == "__main__":
    unittest.main()

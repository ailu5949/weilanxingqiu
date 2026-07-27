# -*- coding: utf-8 -*-
"""``wechat_helper.resource_detector`` 的单元测试，用真实战斗截图验证。

`状态/银币_*.png` 三张截图的文件名本身就是标注，覆盖了可支付性的三种组合：

- `银币_强化跟召唤数量都足够`（1.1K 银币）
- `银币_强化跟召唤数量都不够字体红色`（87 银币）
- `银币_强化数量不够召唤数量足够强化的银币数量字体红色`（264 银币）

再加一张普通战斗画面（201 银币，两者都买得起）作为对照。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.resource_detector import ResourceDetector

BOTH_AFFORDABLE = "状态/银币_强化跟召唤数量都足够.png"
NEITHER_AFFORDABLE = "状态/银币_强化跟召唤数量都不够字体红色.png"
ONLY_SUMMON_AFFORDABLE = "状态/银币_强化数量不够召唤数量足够强化的银币数量字体红色.png"
IN_BATTLE = "英雄/棋盘+英雄/7个英雄_冰姬_1星.png"


def _detect(path: str):
    return ResourceDetector.build().detect(Image.open(path))


class AffordabilityTests(unittest.TestCase):
    """费用数字变红即表示买不起——这是画面自带的判定，不需要读出数值。"""

    def test_both_affordable(self):
        snapshot = _detect(BOTH_AFFORDABLE)

        self.assertTrue(snapshot.can_afford_upgrade)
        self.assertTrue(snapshot.can_afford_summon)

    def test_neither_affordable(self):
        snapshot = _detect(NEITHER_AFFORDABLE)

        self.assertFalse(snapshot.can_afford_upgrade)
        self.assertFalse(snapshot.can_afford_summon)

    def test_only_summon_affordable(self):
        """文件名标注：强化不够（数字红）、召唤够（数字白）。"""
        snapshot = _detect(ONLY_SUMMON_AFFORDABLE)

        self.assertFalse(snapshot.can_afford_upgrade)
        self.assertTrue(snapshot.can_afford_summon)

    def test_ordinary_battle_frame_affords_both(self):
        snapshot = _detect(IN_BATTLE)

        self.assertTrue(snapshot.can_afford_upgrade)
        self.assertTrue(snapshot.can_afford_summon)


class NumericValueTests(unittest.TestCase):
    """数值经 `TextRecognizer` 读出；读不出时如实返回 None，绝不猜。"""

    def test_reads_coins_and_costs_from_battle_frame(self):
        snapshot = _detect(IN_BATTLE)

        self.assertEqual(snapshot.coins, 201)
        self.assertEqual(snapshot.upgrade_cost, 100)
        self.assertEqual(snapshot.summon_cost, 90)

    def test_abbreviated_coin_value_is_reported_as_unknown(self):
        """银币超过千位显示为 1.1K，精确值不可得——返回 None，而非猜一个数。

        此时可支付性仍然可判（靠颜色），因此「数值未知」不影响主要决策。
        """
        snapshot = _detect(BOTH_AFFORDABLE)

        self.assertIsNone(snapshot.coins)
        self.assertTrue(snapshot.can_afford_summon)
        self.assertTrue(snapshot.can_afford_upgrade)

    def test_reads_red_cost_when_unaffordable(self):
        """买不起时数字变红，数值仍要读得出来。"""
        snapshot = _detect(NEITHER_AFFORDABLE)

        self.assertEqual(snapshot.coins, 87)
        self.assertEqual(snapshot.summon_cost, 110)
        self.assertFalse(snapshot.can_afford_summon)


if __name__ == "__main__":
    unittest.main()

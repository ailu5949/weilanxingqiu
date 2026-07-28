# -*- coding: utf-8 -*-
"""``wechat_helper.upgrade_detector`` 的单元测试，用真实强化选择截图验证。

标注来源：`用户游戏截图/Windows图7_强化选择.png` 上三张卡自左至右分别是
剧毒旋风（暴风）、身强体壮（安妮）、风如刀刃（暴风）。

这张图同时是一个很好的策略验收样本：按 `技能/技能选择优先级.txt`，
风如刀刃排 02、剧毒旋风排 06、身强体壮不在列表，因此应当选**右侧**那张——
选出的卡与位置无关，只由优先级决定。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.config import DEFAULT_SKILL_PRIORITY_PATH
from wechat_helper.policy.skill_policy import choose_skill, load_skill_priorities
from wechat_helper.upgrade_detector import UpgradeCardDetector

UPGRADE_PAGE = "用户游戏截图/Windows图7_强化选择.png"


def _detect():
    return UpgradeCardDetector.build().detect(Image.open(UPGRADE_PAGE))


class CardRecognitionTests(unittest.TestCase):
    def test_recognises_all_three_cards_left_to_right(self):
        cards = _detect()

        self.assertEqual(
            [(c.skill_name, c.hero_name) for c in cards],
            [("剧毒旋风", "暴风"), ("身强体壮", "安妮"), ("风如刀刃", "暴风")],
        )

    def test_card_index_is_zero_based_left_to_right(self):
        cards = _detect()

        self.assertEqual([c.card_index for c in cards], [0, 1, 2])


class PolicyIntegrationTests(unittest.TestCase):
    """识别 → 策略 全链路：选哪张只由优先级决定，与卡片位置无关。"""

    def test_picks_the_highest_priority_card_regardless_of_position(self):
        cards = _detect()
        priorities = load_skill_priorities(DEFAULT_SKILL_PRIORITY_PATH)

        decision = choose_skill(cards, priorities, refresh_used=False)

        self.assertEqual(decision.action, "select")
        self.assertEqual(decision.card_index, 2, msg="风如刀刃排 02，应选右侧那张")

    def test_does_not_refresh_when_a_configured_skill_is_present(self):
        cards = _detect()
        priorities = load_skill_priorities(DEFAULT_SKILL_PRIORITY_PATH)

        decision = choose_skill(cards, priorities, refresh_used=False)

        self.assertNotEqual(decision.action, "refresh")
        self.assertFalse(decision.refresh_used, msg="没刷新就不该把刷新标记置位")


class UnrecognisedCardTests(unittest.TestCase):
    def test_non_upgrade_page_yields_no_cards(self):
        """不是强化选择页时不得硬凑出三张卡——那会让策略对着幻觉做决策。"""
        frame = Image.open("用户游戏截图/Windows图1_主城合作模式入口.png")

        cards = UpgradeCardDetector.build().detect(frame)

        self.assertEqual(cards, [])


if __name__ == "__main__":
    unittest.main()

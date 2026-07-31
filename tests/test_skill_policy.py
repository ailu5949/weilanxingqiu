# -*- coding: utf-8 -*-
"""技能优先级的解析与选卡。

优先级表原先住在 `技能/技能选择优先级*.txt`，现已搬进 `config/用户设置.json`
各角色小节的「技能优先级」数组，因此这里的用例改为直接喂数组。搬家的理由见
`wechat_helper.config.RoleSettings` 的说明——最要紧的一条是：搬之前 `runner.py`
读的是全局那份 TXT，角色各自的表**从来没生效过**。
"""
import unittest

from wechat_helper.config import load_runtime_config
from wechat_helper.policy.skill_policy import (
    SkillChoice,
    SkillPriority,
    choose_skill,
    parse_skill_priorities,
)

#: 一份够用的表：涵盖两个英雄、顺序与真实配置无关，改配置不会波及本文件。
_ENTRIES = (
    "千刃横飞_暴风",
    "风刃摧城_暴风",
    "装甲巨熊_安妮",
    "冰川延滞_雪姬",
)


class ParseTests(unittest.TestCase):
    def test_rank_follows_array_order(self):
        priorities = parse_skill_priorities(_ENTRIES)

        self.assertEqual(priorities[0], SkillPriority(1, "千刃横飞", "暴风"))
        self.assertEqual(priorities[2], SkillPriority(3, "装甲巨熊", "安妮"))
        self.assertEqual(len(priorities), 4)

    def test_empty_array_is_allowed(self):
        """「不主动选任何技能」是个有意义的配置，不该拦。"""
        self.assertEqual(parse_skill_priorities([]), ())

    def test_bad_format_raises_instead_of_being_skipped(self):
        """TXT 时代必须「认不出就跳过」（文件里混着注释）；数组里没有这回事。

        跳过一条写错的条目等于让它悄悄失效，正是这次搬家要消灭的东西。
        """
        for bad in ("千刃横飞", "千刃横飞_暴风_多余", "千刃 横飞_暴风", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    parse_skill_priorities([bad])
                self.assertIn("第 1 条", str(ctx.exception))

    def test_non_string_entry_raises(self):
        with self.assertRaises(ValueError):
            parse_skill_priorities([123])

    def test_duplicate_entry_raises(self):
        """重复条目只有第一条起作用，后一条永远轮不到——不可能是有意为之。"""
        with self.assertRaises(ValueError) as ctx:
            parse_skill_priorities(["甲_暴风", "乙_暴风", "甲_暴风"])

        self.assertIn("第 3 条", str(ctx.exception))

    def test_error_message_carries_the_index(self):
        with self.assertRaises(ValueError) as ctx:
            parse_skill_priorities(["甲_暴风", "坏条目"])

        self.assertIn("第 2 条", str(ctx.exception))


class OrderDecidesPriorityTests(unittest.TestCase):
    """优先级由**数组顺序**决定。上移一条就等于提高它的优先级。"""

    def test_moving_an_entry_up_changes_the_choice(self):
        cards = [
            SkillChoice(skill_name="甲", hero_name="暴风", card_index=0),
            SkillChoice(skill_name="乙", hero_name="暴风", card_index=1),
        ]
        before = parse_skill_priorities(["甲_暴风", "乙_暴风"])
        after = parse_skill_priorities(["乙_暴风", "甲_暴风"])

        self.assertEqual(choose_skill(cards, before, False).card_index, 0)
        self.assertEqual(choose_skill(cards, after, False).card_index, 1)


class ChooseSkillTests(unittest.TestCase):
    def setUp(self):
        self.priorities = parse_skill_priorities(_ENTRIES)

    def test_chooses_highest_priority_skill_regardless_of_card_position(self):
        cards = [
            SkillChoice("冰川延滞", "雪姬", 2),
            SkillChoice("风刃摧城", "暴风", 1),
            SkillChoice("装甲巨熊", "安妮", 0),
        ]

        choice = choose_skill(cards, self.priorities, refresh_used=False)

        self.assertEqual(choice.action, "select")
        self.assertEqual(choice.card_index, 1)
        self.assertFalse(choice.refresh_used)

    def test_refreshes_once_when_no_priority_skill_is_available(self):
        cards = [
            SkillChoice("未知技能A", "未知英雄", 0),
            SkillChoice("未知技能B", "未知英雄", 1),
            SkillChoice("未知技能C", "未知英雄", 2),
        ]

        choice = choose_skill(cards, self.priorities, refresh_used=False)

        self.assertEqual(choice.action, "refresh")
        self.assertIsNone(choice.card_index)
        self.assertTrue(choice.refresh_used)

    def test_selects_left_card_after_refresh_was_used(self):
        cards = [
            SkillChoice("未知技能A", "未知英雄", 0),
            SkillChoice("未知技能B", "未知英雄", 1),
            SkillChoice("未知技能C", "未知英雄", 2),
        ]

        choice = choose_skill(cards, self.priorities, refresh_used=True)

        self.assertEqual(choice.action, "select")
        self.assertEqual(choice.card_index, 0)
        self.assertTrue(choice.refresh_used)


class ShippedConfigTests(unittest.TestCase):
    """出厂配置本身要解析得出来——它是所有实机行为的起点。"""

    def test_both_roles_parse(self):
        config = load_runtime_config()

        for role, settings in config.roles.items():
            with self.subTest(role=role):
                self.assertGreater(len(settings.skill_priorities), 0)
                self.assertEqual(settings.skill_priorities[0].rank, 1)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""兜底选卡优先选认得出的那张（使用者 2026-12-25）。

认得出的卡都不在优先级表里、又不能刷新时，原先固定点左一——而左一可能正是认不出的那张。
"""
import unittest

from wechat_helper.policy.skill_policy import SkillChoice, choose_skill, parse_skill_priorities

_表 = parse_skill_priorities(["甲_英雄", "乙_英雄"])


def _卡(名字, 位置):
    return SkillChoice(skill_name=名字, hero_name="英雄", card_index=位置)


class 兜底选认得出的Tests(unittest.TestCase):
    def test_左一认不出时选认得出的第一张(self):
        决定 = choose_skill([_卡("丙", 1), _卡("丁", 2)], _表, refresh_used=True)
        self.assertEqual((决定.action, 决定.card_index), ("select", 1))

    def test_没有刷新按钮的面板同样(self):
        决定 = choose_skill([_卡("丙", 2)], _表, refresh_used=False, can_refresh=False)
        self.assertEqual((决定.action, 决定.card_index), ("select", 2))

    def test_还能刷新时仍然先刷新(self):
        self.assertEqual(choose_skill([_卡("丙", 1)], _表, refresh_used=False).action, "refresh")

    def test_一张都认不出仍选左一(self):
        self.assertEqual(choose_skill([], _表, refresh_used=True).card_index, 0)


if __name__ == "__main__":
    unittest.main()

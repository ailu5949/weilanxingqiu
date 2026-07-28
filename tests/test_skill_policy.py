import unittest

from wechat_helper.policy.skill_policy import SkillChoice, SkillPriority, choose_skill, load_skill_priorities


class SkillPolicyTests(unittest.TestCase):
    def test_loads_skill_name_and_hero_from_utf8_configuration(self):
        priorities = load_skill_priorities("技能/技能选择优先级.txt")

        self.assertEqual(priorities[0], SkillPriority(1, "千刃横飞", "暴风"))
        self.assertEqual(priorities[10], SkillPriority(11, "装甲巨熊", "安妮"))
        self.assertEqual(len(priorities), 25)

    def test_chooses_highest_priority_skill_regardless_of_card_position(self):
        priorities = load_skill_priorities("技能/技能选择优先级.txt")
        cards = [
            SkillChoice("冰川延滞", "雪姬", 2),
            SkillChoice("风刃摧城", "暴风", 1),
            SkillChoice("装甲巨熊", "安妮", 0),
        ]

        choice = choose_skill(cards, priorities, refresh_used=False)

        self.assertEqual(choice.action, "select")
        self.assertEqual(choice.card_index, 1)
        self.assertFalse(choice.refresh_used)

    def test_refreshes_once_when_no_priority_skill_is_available(self):
        priorities = load_skill_priorities("技能/技能选择优先级.txt")
        cards = [
            SkillChoice("未知技能A", "未知英雄", 0),
            SkillChoice("未知技能B", "未知英雄", 1),
            SkillChoice("未知技能C", "未知英雄", 2),
        ]

        choice = choose_skill(cards, priorities, refresh_used=False)

        self.assertEqual(choice.action, "refresh")
        self.assertIsNone(choice.card_index)
        self.assertTrue(choice.refresh_used)

    def test_selects_left_card_after_refresh_was_used(self):
        priorities = load_skill_priorities("技能/技能选择优先级.txt")
        cards = [
            SkillChoice("未知技能A", "未知英雄", 0),
            SkillChoice("未知技能B", "未知英雄", 1),
            SkillChoice("未知技能C", "未知英雄", 2),
        ]

        choice = choose_skill(cards, priorities, refresh_used=True)

        self.assertEqual(choice.action, "select")
        self.assertEqual(choice.card_index, 0)
        self.assertTrue(choice.refresh_used)


if __name__ == "__main__":
    unittest.main()

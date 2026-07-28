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


class LineOrderPriorityTests(unittest.TestCase):
    """优先级由**行的先后顺序**决定，不由序号决定。

    起因是用户的实际使用体验：原先按序号排序且不许重复，25 条里想把某个技能
    往前挪一位，后面所有序号都得跟着重编一遍。

    改成按行序之后，调整优先级就是把那一行上下移动，序号只作为阅读时的标签。
    现有文件本来就是升序排列，语义完全不变。
    """

    def _write(self, tmp, text):
        from pathlib import Path

        path = Path(tmp) / "优先级.txt"
        path.write_text(text, encoding="utf-8")
        return path

    def test_order_decides_even_when_numbers_disagree(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "09 甲_暴风\n01 乙_暴风\n")

            priorities = load_skill_priorities(path)

        self.assertEqual([p.skill_name for p in priorities], ["甲", "乙"])

    def test_numbers_may_repeat_or_be_omitted(self):
        """序号既不必唯一，也不必存在——它只是标签。"""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "01 甲_暴风\n01 乙_暴风\n丙_暴风\n")

            priorities = load_skill_priorities(path)

        self.assertEqual([p.skill_name for p in priorities], ["甲", "乙", "丙"])

    def test_moving_a_line_up_changes_the_choice(self):
        """把一行上移就等于提高优先级——这正是本次改动要换来的操作方式。"""
        import tempfile

        cards = [
            SkillChoice(skill_name="甲", hero_name="暴风", card_index=0),
            SkillChoice(skill_name="乙", hero_name="暴风", card_index=1),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            before = load_skill_priorities(self._write(tmp, "01 甲_暴风\n02 乙_暴风\n"))
            after = load_skill_priorities(self._write(tmp, "01 乙_暴风\n02 甲_暴风\n"))

        self.assertEqual(choose_skill(cards, before, False).card_index, 0)
        self.assertEqual(choose_skill(cards, after, False).card_index, 1)

# -*- coding: utf-8 -*-
"""洛基与雷神补充技能：真实三选一截图、排序及刷新行为。"""
from pathlib import Path
import json
import unittest

from wechat_helper.policy.skill_policy import SkillChoice, choose_skill, parse_skill_priorities
from wechat_helper.upgrade_detector import UpgradeCardDetector
from tests.test_loki_recognition import frame

ROOT = Path(__file__).resolve().parents[1]

# 每个新技能至少验证取材帧；重复出现的卡另用留出帧检验。
PANELS = {
    3: [(0, "神域羁绊", "洛基"), (2, "契约连接", "洛基")],
    4: [(0, "命运恩泽", "洛基")],
    5: [(1, "雷鸣不绝", "雷神"), (2, "命运时钟", "洛基")],
    6: [(0, "屏障扩散", "洛基"), (1, "雷鸣不绝", "雷神")],
    8: [(0, "诡计之神", "洛基")],
    9: [(2, "神域羁绊", "洛基")],
    11: [(2, "契约连接", "洛基")],
    14: [(1, "屏障扩散", "洛基")],
    15: [(1, "命运恩泽", "洛基")],
    19: [(2, "命运时钟", "洛基")],
    24: [(0, "命运恩泽", "洛基"), (1, "命运时钟", "洛基")],
    30: [(1, "诡术赠礼", "洛基")],
    33: [(0, "神域羁绊", "洛基"), (2, "诡计之神", "洛基")],
    38: [(1, "命运恩泽", "洛基"), (2, "契约连接", "洛基")],
}


class 洛基技能Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = UpgradeCardDetector.build()

    def test_取材与留出面板正确识别(self):
        for number, expected in PANELS.items():
            with self.subTest(frame=number):
                cards = {(c.card_index, c.skill_name, c.hero_name) for c in self.detector.detect(frame(number))}
                for card in expected:
                    self.assertIn(card, cards)

    def test_雷神方案的大招与辅助排序(self):
        for role in ("队长", "队员"):
            with self.subTest(role=role):
                data = json.loads((ROOT / "config" / "方案" / role / "雷神.json").read_text(encoding="utf-8"))
                entries = data["技能优先级"]
                priorities = parse_skill_priorities(entries)
                keys = [f"{p.skill_name}_{p.hero_name}" for p in priorities]
                order = ["风暴战斧_雷神", "命运时钟_洛基", "惊雷炸响_雷神", "屏障扩散_洛基", "神域羁绊_洛基", "命运恩泽_洛基"]
                for key in order:
                    self.assertIn(key, keys)
                indexes = [keys.index(k) for k in order]
                self.assertEqual(sorted(indexes), indexes)
                loki_must = [p.skill_name for p in priorities if p.hero_name == "洛基" and p.must_have]
                self.assertEqual(["命运时钟"], loki_must)
                cards = [SkillChoice("神域羁绊", "洛基", 0), SkillChoice("命运时钟", "洛基", 1), SkillChoice("风暴战斧", "雷神", 2)]
                self.assertEqual(2, choose_skill(cards, priorities, False).card_index)
                self.assertEqual(1, choose_skill(cards[:2], priorities, False).card_index)
                normal = [SkillChoice("天穹支援", "强袭", 0), SkillChoice("惊雷炸响", "雷神", 1), SkillChoice("神域羁绊", "洛基", 2)]
                self.assertEqual(1, choose_skill(normal, priorities, True).card_index)


if __name__ == "__main__":
    unittest.main()

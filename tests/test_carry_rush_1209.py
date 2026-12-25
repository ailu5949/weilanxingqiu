# -*- coding: utf-8 -*-
"""冲三星应推进到三星，不能把已有三星升四星当成捷径。"""
from __future__ import annotations

import unittest
from dataclasses import replace

from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge


class CarryRushTargetTests(unittest.TestCase):
    @staticmethod
    def rules(main_carry="白蛇"):
        return MergeRules(
            main_carry=main_carry,
            merge_priority=("死亡骑士", "天使", "白蛇"),
            heroes={h: HeroMergeRule(min_keep=0) for h in ("死亡骑士", "天使", "白蛇")},
        )

    def decision(self, slots, *, stuck=False, **kwargs):
        return decide_merge(
            slots, self.rules(), heroes_on_board=10 if stuck else 8,
            unlocked_slots=10, board_full=stuck, board_stuck=stuck, **kwargs,
        )

    def test_冲三星优先两星对子而非三星对子(self):
        for stuck in (False, True):
            with self.subTest(stuck=stuck):
                d = self.decision([("死亡骑士", 3)] * 2 + [("天使", 2)] * 2, stuck=stuck)
                self.assertEqual(d.pair, (2, 3), d.reason)

    def test_没有两星对时先合一星而非三星(self):
        d = self.decision([("死亡骑士", 3)] * 2 + [("天使", 1)] * 2)
        self.assertEqual(d.pair, (2, 3), d.reason)

    def test_只剩三星合法对子时照配置合成但不谎报冲三星(self):
        d = self.decision([("死亡骑士", 3)] * 2)
        self.assertEqual(d.pair, (0, 1))
        self.assertNotIn("冲三星", d.reason)

    def test_候选被排除后仍能选其他合法对子(self):
        d = self.decision(
            [("死亡骑士", 3)] * 2 + [("天使", 2)] * 2,
            excluded_pairs=((2, 3),),
        )
        self.assertEqual(d.pair, (0, 1))
        self.assertNotIn("冲三星", d.reason)

    def test_主C已有三星时保留原英雄优先级(self):
        d = self.decision([("死亡骑士", 3)] * 2 + [("天使", 1)] * 2 + [("白蛇", 3)])
        self.assertEqual(d.pair, (0, 1))
        self.assertNotIn("冲三星", d.reason)

    def test_重放060843仍允许二星白蛇升三星(self):
        d = self.decision(
            [("天使", 1), ("天使", 2), ("白蛇", 1), ("天使", 1),
             ("死亡骑士", 3), ("白蛇", 2), ("白蛇", 2)],
            stuck=True, transforms_remaining=0,
        )
        self.assertEqual(d.pair, (5, 6), d.reason)

    def test_重放060846低星被挡时仍可按设置合三星但不能称为冲三星(self):
        rules = self.rules()
        rules = replace(rules, heroes={
            **rules.heroes,
            "白蛇": HeroMergeRule(min_keep=2, merge_only_when_full=True),
        })
        d = decide_merge(
            [("天使", 1), ("哪吒", None), ("白蛇", 1), ("天使", None),
             ("死亡骑士", 3), ("白蛇", 1), ("死亡骑士", 3), ("天使", None)],
            rules, heroes_on_board=9, unlocked_slots=10, board_full=False,
            board_stuck=False, transforms_remaining=0,
        )
        self.assertEqual(d.pair, (4, 6), d.reason)
        self.assertNotIn("冲三星", d.reason)
        self.assertTrue(any("白蛇1星被挡" in why for why in d.rejected), d.rejected)


if __name__ == "__main__":
    unittest.main()

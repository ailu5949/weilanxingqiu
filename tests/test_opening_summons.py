# -*- coding: utf-8 -*-
"""开局要真的召满 5 次才强化：被选卡面板吞掉的那一下不算（使用者 2026-12-27）。"""
from __future__ import annotations

import unittest

from wechat_helper.policy.spend_policy import (
    CAMPAIGN_OPENING_SUMMONS, SUMMON, UPGRADE, SpendPacer, SpendSettings,
)


class 开局召唤计数Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = 0.0
        self.pacer = SpendPacer(SpendSettings(opening_summons=CAMPAIGN_OPENING_SUMMONS),
                                clock=lambda: self.now)

    def _next(self) -> str:
        return self.pacer.decide(can_summon=True, can_upgrade=True, has_empty=True,
                                 below_min=True, carry_present=True)

    def _summon(self, seconds: float = 3.0) -> None:
        self.assertEqual(SUMMON, self._next())
        self.pacer.note(SUMMON)
        self.now += seconds

    def test_面板吞掉的召唤不算(self):
        self._summon(0.7)
        self.pacer.card_shown()
        self.pacer.card_shown()  # 同一块面板的下一帧不能再扣
        for _ in range(5):
            self._summon()
        self.assertEqual(UPGRADE, self._next())

    def test_隔了一阵才弹的面板不扣(self):
        for _ in range(5):
            self._summon()
        self.pacer.card_shown()
        self.assertEqual(UPGRADE, self._next())


if __name__ == "__main__":
    unittest.main()

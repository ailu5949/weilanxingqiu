# -*- coding: utf-8 -*-
"""竞技场挑对手（使用者 2026-10-05 拍板，见 docs/superpowers/specs/2026-10-05-竞技场-design.md）。

- 开了快速战斗：这一批有快速战斗就点（左优先、再右）；没有就换一批，每次匹配最多换 5 次；
  5 次都没有，转入比战力。
- 比战力：先中间、再左侧，点开「确认挑战」看两个数字，对手**不比我高**就打，比我高就取消。
- 中间、左侧都比我高：还能换就换一批；换满 5 次仍都比我高，**打这一批右侧那个**。
- 战力读不出按「比我高」处理——宁可多换一批，也不去打一场打不过的。
- 最右侧那个平时不打（只在最后兜底时打）。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy import arena_policy as ap


def _pick(policy, *, quick_left=False, quick_middle=False, quick_right=False):
    return policy.on_pick_page(
        quick_left=quick_left, quick_middle=quick_middle, quick_right=quick_right)


class 快速战斗Tests(unittest.TestCase):
    def test_有快速战斗就点_左边优先(self):
        p = ap.OpponentPicker(quick_battle=True)
        self.assertEqual(ap.PICK_QUICK_LEFT, _pick(p, quick_left=True, quick_right=True))

    def test_左边没有而中间有_打中间(self):
        p = ap.OpponentPicker(quick_battle=True)
        self.assertEqual(ap.PICK_QUICK_MIDDLE, _pick(p, quick_middle=True, quick_right=True))

    def test_没换满五次_右侧有快速战斗也不点_换一批(self):
        """右侧加分太低（使用者 2026-10-07）：没换满 5 次，不管他有没有快速战斗都不打。"""
        p = ap.OpponentPicker(quick_battle=True)
        for _ in range(5):
            self.assertEqual(ap.PICK_REFRESH, _pick(p, quick_right=True))
            p.on_refreshed()

    def test_换满五次后右侧有快速战斗才点(self):
        p = ap.OpponentPicker(quick_battle=True)
        for _ in range(5):
            p.on_refreshed()
        self.assertEqual(ap.PICK_QUICK_RIGHT, _pick(p, quick_right=True))

    def test_没有就换一批_最多五次(self):
        p = ap.OpponentPicker(quick_battle=True)
        动作 = []
        for _ in range(5):
            动作.append(_pick(p))
            p.on_refreshed()
        self.assertEqual([ap.PICK_REFRESH] * 5, 动作)

    def test_换满五次还没有_转入比战力从中间开始(self):
        p = ap.OpponentPicker(quick_battle=True)
        for _ in range(5):
            _pick(p)
            p.on_refreshed()
        self.assertEqual(ap.PICK_INSPECT_MIDDLE, _pick(p))

    def test_关了快速战斗_有快速战斗按钮也不点(self):
        p = ap.OpponentPicker(quick_battle=False)
        self.assertEqual(ap.PICK_INSPECT_MIDDLE, _pick(p, quick_left=True))


class 比战力Tests(unittest.TestCase):
    def _开始比(self):
        p = ap.OpponentPicker(quick_battle=False)
        self.assertEqual(ap.PICK_INSPECT_MIDDLE, _pick(p))
        return p

    def test_中间不比我高就打(self):
        p = self._开始比()
        self.assertEqual(ap.CONFIRM_FIGHT, p.on_confirm_page(enemy_power=30000, my_power=43384))

    def test_一样高也打(self):
        p = self._开始比()
        self.assertEqual(ap.CONFIRM_FIGHT, p.on_confirm_page(enemy_power=43384, my_power=43384))

    def test_中间比我高就取消_再看左边(self):
        p = self._开始比()
        self.assertEqual(ap.CONFIRM_CANCEL, p.on_confirm_page(enemy_power=55744, my_power=43384))
        self.assertEqual(ap.PICK_INSPECT_LEFT, _pick(p))

    def test_战力读不出按比我高(self):
        p = self._开始比()
        self.assertEqual(ap.CONFIRM_CANCEL, p.on_confirm_page(enemy_power=None, my_power=43384))
        p2 = self._开始比()
        self.assertEqual(ap.CONFIRM_CANCEL, p2.on_confirm_page(enemy_power=30000, my_power=None))

    def test_中间左边都比我高_换一批后从中间重新比(self):
        p = self._开始比()
        p.on_confirm_page(enemy_power=60000, my_power=43384)
        self.assertEqual(ap.PICK_INSPECT_LEFT, _pick(p))
        p.on_confirm_page(enemy_power=60000, my_power=43384)
        self.assertEqual(ap.PICK_REFRESH, _pick(p))
        p.on_refreshed()
        self.assertEqual(ap.PICK_INSPECT_MIDDLE, _pick(p))

    def test_换满五次还是都比我高_打第五批右侧的(self):
        p = self._开始比()
        for 批 in range(6):
            if 批:
                self.assertEqual(ap.PICK_INSPECT_MIDDLE, _pick(p))
            p.on_confirm_page(enemy_power=60000, my_power=43384)
            self.assertEqual(ap.PICK_INSPECT_LEFT, _pick(p))
            p.on_confirm_page(enemy_power=60000, my_power=43384)
            if 批 < 5:
                self.assertEqual(ap.PICK_REFRESH, _pick(p))
                p.on_refreshed()
        self.assertEqual(ap.PICK_INSPECT_RIGHT, _pick(p))
        self.assertEqual(ap.CONFIRM_FIGHT, p.on_confirm_page(enemy_power=99999, my_power=43384))

    def test_快速战斗换满五次后_比战力阶段不再换批_直接兜底右侧(self):
        """换一批的次数是**整次匹配共用**的 5 次：找快速战斗已经用完，比战力时不能再换。"""
        p = ap.OpponentPicker(quick_battle=True)
        for _ in range(5):
            _pick(p)
            p.on_refreshed()
        self.assertEqual(ap.PICK_INSPECT_MIDDLE, _pick(p))
        p.on_confirm_page(enemy_power=60000, my_power=43384)
        self.assertEqual(ap.PICK_INSPECT_LEFT, _pick(p))
        p.on_confirm_page(enemy_power=60000, my_power=43384)
        self.assertEqual(ap.PICK_INSPECT_RIGHT, _pick(p))

    def test_换批之后先看有没有快速战斗(self):
        p = ap.OpponentPicker(quick_battle=True)
        _pick(p)
        p.on_refreshed()
        self.assertEqual(ap.PICK_QUICK_LEFT, _pick(p, quick_left=True))


class 战斗操作Tests(unittest.TestCase):
    """第一期不合成：召唤与强化。买得起召唤就召唤，但连着召唤几次后买得起强化就强化一次，
    免得棋盘满了还一直点召唤（满了游戏只会提示「暂无格子可上阵英雄」）。"""

    def test_都买得起先召唤(self):
        b = ap.BattlePacer()
        self.assertEqual(ap.BATTLE_SUMMON, b.decide(summon_ok=True, upgrade_ok=True))

    def test_召唤买不起就强化(self):
        self.assertEqual(ap.BATTLE_UPGRADE, ap.BattlePacer().decide(summon_ok=False, upgrade_ok=True))

    def test_都买不起就等(self):
        self.assertIsNone(ap.BattlePacer().decide(summon_ok=False, upgrade_ok=False))

    def test_读不出就当买不起(self):
        self.assertIsNone(ap.BattlePacer().decide(summon_ok=None, upgrade_ok=None))

    def test_连着召唤几次就穿插一次强化(self):
        b = ap.BattlePacer()
        动作 = []
        for _ in range(ap.SUMMONS_BEFORE_UPGRADE + 1):
            a = b.decide(summon_ok=True, upgrade_ok=True)
            b.note(a)
            动作.append(a)
        self.assertEqual([ap.BATTLE_SUMMON] * ap.SUMMONS_BEFORE_UPGRADE + [ap.BATTLE_UPGRADE], 动作)


if __name__ == "__main__":
    unittest.main()

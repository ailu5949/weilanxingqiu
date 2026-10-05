# -*- coding: utf-8 -*-
"""竞技场对战的流程（`arena_workflow.ArenaBattleFlow`）。

一轮：主页先开领票面板（能领就领、按设置买票）→ 开始匹配 → 选对手（快速战斗/比战力）→
战斗（召唤/强化）→ 结算返回 → 再开始匹配……直到点开始匹配却跳到领票面板、而面板上
没得领也不买，这一轮结束。
"""
from __future__ import annotations

import unittest

from wechat_helper import arena_workflow as aw
from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.arena_detector import ArenaSnapshot
from wechat_helper.policy.arena_policy import ArenaSettings


class _计数:
    def __init__(self, n=0):
        self.completed = n

    def record_completed(self):
        self.completed += 1


def _flow(**kw):
    设置 = ArenaSettings(enabled=True, **{k: v for k, v in kw.items() if k != "已买"})
    f = aw.ArenaBattleFlow(settings=设置, purchases=_计数(kw.get("已买", 0)))
    f.start_round()
    return f


def _意图(action, state, confidence, point=None):
    return ActionIntent(
        action=action, kind=ActionKind.CLICK_AT if point else ActionKind.CLICK,
        state=state, state_version=1, confidence=confidence, point=point,
    )


def _走(flow, state, snap=None, ok=True):
    intent = flow.step(state, 0.95, snap or ArenaSnapshot(), _意图)
    if intent is not None and ok:
        flow.notify(intent, ActionOutcome.EXECUTED)
    return None if intent is None else intent.action


class 领票Tests(unittest.TestCase):
    def test_进主页先开领票面板(self):
        self.assertEqual(aw.ACTION_OPEN_TICKETS, _走(_flow(), "ARENA"))

    def test_面板上能领就逐行领(self):
        f = _flow()
        _走(f, "ARENA")
        self.assertEqual(aw.ACTION_CLAIM_TICKET[0], _走(f, "ARENA_TICKET_PANEL", ArenaSnapshot(claimable_rows=(0, 2))))

    def test_领完不买就关面板_然后开始匹配(self):
        f = _flow()
        _走(f, "ARENA")
        self.assertEqual(aw.ACTION_CLOSE_TICKETS, _走(f, "ARENA_TICKET_PANEL", ArenaSnapshot(buy_available=True)))
        self.assertEqual(aw.ACTION_START_MATCH, _走(f, "ARENA"))

    def test_开了买票且没买够就买_确定_记账(self):
        计数 = _计数(1)
        f = aw.ArenaBattleFlow(settings=ArenaSettings(enabled=True, buy_tickets_per_day=2), purchases=计数)
        f.start_round()
        _走(f, "ARENA")
        self.assertEqual(aw.ACTION_BUY_TICKET, _走(f, "ARENA_TICKET_PANEL", ArenaSnapshot(buy_available=True)))
        self.assertEqual(aw.ACTION_BUY_CONFIRM, _走(f, "ARENA_BUY_PROMPT"))
        self.assertEqual(2, 计数.completed)

    def test_买够了就不买(self):
        f = _flow(buy_tickets_per_day=2, 已买=2)
        _走(f, "ARENA")
        self.assertEqual(aw.ACTION_CLOSE_TICKETS, _走(f, "ARENA_TICKET_PANEL", ArenaSnapshot(buy_available=True)))

    def test_不是自己点出来的买票框就取消(self):
        f = _flow()
        self.assertEqual(aw.ACTION_BUY_CANCEL, _走(f, "ARENA_BUY_PROMPT"))

    def test_恭喜获得点空白处(self):
        self.assertEqual(aw.ACTION_REWARD_BLANK, _走(_flow(), "MINE_PURCHASE_REWARD"))


class 没票就结束Tests(unittest.TestCase):
    def test_点开始匹配跳到面板_没得领也不买_关掉就结束(self):
        f = _flow()
        _走(f, "ARENA")
        _走(f, "ARENA_TICKET_PANEL")  # 第一次开面板：没得领，关掉
        self.assertEqual(aw.ACTION_START_MATCH, _走(f, "ARENA"))
        self.assertEqual(aw.ACTION_CLOSE_TICKETS, _走(f, "ARENA_TICKET_PANEL"))
        self.assertTrue(f.finished)

    def test_跳到面板时还有得领_领了接着打(self):
        f = _flow()
        _走(f, "ARENA")
        _走(f, "ARENA_TICKET_PANEL")
        _走(f, "ARENA")
        self.assertEqual(aw.ACTION_CLAIM_TICKET[1], _走(f, "ARENA_TICKET_PANEL", ArenaSnapshot(claimable_rows=(1,))))
        self.assertFalse(f.finished)


class 一局Tests(unittest.TestCase):
    def _到选对手(self, **kw):
        f = _flow(**kw)
        _走(f, "ARENA")
        _走(f, "ARENA_TICKET_PANEL")
        _走(f, "ARENA")
        return f

    def test_快速战斗_确定(self):
        f = self._到选对手(quick_battle=True)
        self.assertEqual(aw.ACTION_QUICK[0], _走(f, "ARENA_PICK_OPPONENT", ArenaSnapshot(quick_left=True)))
        self.assertEqual(aw.ACTION_QUICK_CONFIRM, _走(f, "ARENA_QUICK_PROMPT"))

    def test_比战力_低就战斗(self):
        f = self._到选对手(quick_battle=False)
        self.assertEqual(aw.ACTION_OPPONENT["中"], _走(f, "ARENA_PICK_OPPONENT"))
        self.assertEqual(aw.ACTION_CONFIRM_FIGHT, _走(f, "ARENA_CONFIRM", ArenaSnapshot(enemy_power=1, my_power=2)))

    def test_比战力_高就取消(self):
        f = self._到选对手(quick_battle=False)
        _走(f, "ARENA_PICK_OPPONENT")
        self.assertEqual(aw.ACTION_CONFIRM_CANCEL, _走(f, "ARENA_CONFIRM", ArenaSnapshot(enemy_power=9, my_power=2)))
        self.assertEqual(aw.ACTION_OPPONENT["左"], _走(f, "ARENA_PICK_OPPONENT"))

    def test_换一批没真点出去就不算一次(self):
        """门控拒绝那一下根本没发出去——算进 5 次的话，次数会被白白吃掉。"""
        f = self._到选对手(quick_battle=True)
        for _ in range(3):
            self.assertEqual(aw.ACTION_REFRESH, _走(f, "ARENA_PICK_OPPONENT", ok=False))
        self.assertEqual(0, f.picker.refreshes)

    def test_战斗中召唤与强化(self):
        f = self._到选对手()
        self.assertEqual(aw.ACTION_SUMMON, _走(f, "ARENA_BATTLE", ArenaSnapshot(summon_ok=True, upgrade_ok=False)))
        self.assertEqual(aw.ACTION_UPGRADE, _走(f, "ARENA_BATTLE", ArenaSnapshot(summon_ok=False, upgrade_ok=True)))

    def test_胜利点现找的返回(self):
        f = self._到选对手()
        intent = f.step("ARENA_VICTORY", 0.95, ArenaSnapshot(return_point=(420, 950)), _意图)
        self.assertEqual((aw.ACTION_VICTORY_RETURN, (420, 950)), (intent.action, intent.point))

    def test_胜利页找不到返回就点登记的位置(self):
        f = self._到选对手()
        self.assertEqual(aw.ACTION_VICTORY_RETURN_FALLBACK, _走(f, "ARENA_VICTORY"))

    def test_输了两页都点空白处(self):
        f = self._到选对手()
        self.assertEqual(aw.ACTION_DEFEAT_BLANK, _走(f, "ARENA_DEFEAT_SPLASH"))
        self.assertEqual(aw.ACTION_DEFEAT_BLANK, _走(f, "ARENA_DEFEAT"))

    def test_打完回主页接着匹配_每局新开一个挑人状态(self):
        f = self._到选对手(quick_battle=True)
        _走(f, "ARENA_PICK_OPPONENT")  # 换一批
        _走(f, "ARENA_BATTLE", ArenaSnapshot(summon_ok=True))
        _走(f, "ARENA_VICTORY")
        self.assertEqual(aw.ACTION_START_MATCH, _走(f, "ARENA"))
        self.assertEqual(0, f.picker.refreshes)

    def test_一轮打满上限就收手(self):
        f = self._到选对手()
        for _ in range(aw.MAX_BATTLES_PER_ROUND):
            _走(f, "ARENA_BATTLE", ArenaSnapshot())
            _走(f, "ARENA_VICTORY")
            _走(f, "ARENA")
            _走(f, "ARENA_PICK_OPPONENT")
        self.assertTrue(f.finished)


class 禁令Tests(unittest.TestCase):
    def test_投降与不再提醒连动作名都没有(self):
        """与图腾洗炼那个「本次登录不再提醒」同一条：物理上点不到。"""
        import inspect

        源码 = inspect.getsource(aw)
        self.assertNotIn("投降", 源码.replace("「投降」绝不点", ""))
        self.assertNotIn('"本次登录不再提醒"', 源码)


if __name__ == "__main__":
    unittest.main()

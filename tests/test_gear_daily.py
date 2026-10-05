# -*- coding: utf-8 -*-
"""自动强化、自动洗炼各一次（使用者 2026-10-05：「只是为了完成每日任务」）。

页面全部复用图腾洗炼那一套签名——那个功能停用了，但游戏页面一个字没变。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper import gear_daily_workflow as gw


def _意图(action: str, state: str = "EQUIP_ENHANCE", confidence: float = 0.95) -> ActionIntent:
    return ActionIntent(
        action=action, kind=ActionKind.CLICK, state=state, state_version=1, confidence=confidence
    )


class _计数器:
    def __init__(self, completed: int = 0) -> None:
        self.completed = completed

    def record_completed(self) -> None:
        self.completed += 1


def _流程(*, 强化=True, 洗炼=True, 强化计数=None, 洗炼计数=None):
    流 = gw.GearDailyFlow(
        enhance=强化, reforge=洗炼,
        enhance_progress=强化计数 or _计数器(), reforge_progress=洗炼计数 or _计数器(),
    )
    流.start_round()
    return 流


class 待做Tests(unittest.TestCase):
    def test_开着就该去(self):
        self.assertTrue(_流程().pending)

    def test_都关着就不去(self):
        self.assertFalse(_流程(强化=False, 洗炼=False).pending)

    def test_今天都做过了就不去(self):
        self.assertFalse(_流程(强化计数=_计数器(1), 洗炼计数=_计数器(1)).pending)

    def test_只做过一样_还要去做另一样(self):
        self.assertTrue(_流程(强化计数=_计数器(1)).pending)


class 强化Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(洗炼=False, 强化计数=self.计数)

    def _走(self, state):
        return self.flow.step(state, 0.95, _意图)

    def test_强化页上点一次强化(self):
        self.assertEqual(gw.ACTION_ENHANCE, self._走("EQUIP_ENHANCE").action)

    def test_点一下就算做完_不回头看红点(self):
        """使用者拍板「只是为了完成每日任务」。点到金币不够会把金币烧光，
        而每日任务只要一次；回头看红点还要多认金币与红点两样。"""
        self.flow.notify(_意图(gw.ACTION_ENHANCE), ActionOutcome.EXECUTED)

        self.assertEqual(1, self.计数.completed)
        self.assertEqual(gw.ACTION_BACK, self._走("EQUIP_ENHANCE").action)

    def test_从强化页退出去就算这一趟完了(self):
        self.flow.notify(_意图(gw.ACTION_ENHANCE), ActionOutcome.EXECUTED)
        self.flow.notify(_意图(gw.ACTION_BACK, "EQUIP_ENHANCE"), ActionOutcome.EXECUTED)

        self.assertTrue(self.flow.finished)


class 洗炼Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(强化=False, 洗炼计数=self.计数)

    def _走(self, state):
        return self.flow.step(state, 0.95, _意图)

    def _点成(self, action, state):
        self.flow.notify(_意图(action, state), ActionOutcome.EXECUTED)

    def test_强化页上先切到洗炼页签(self):
        self.assertEqual(gw.ACTION_OPEN_REFORGE, self._走("EQUIP_ENHANCE").action)

    def test_洗炼页上点洗炼(self):
        self.assertEqual(gw.ACTION_REFORGE, self._走("EQUIP_REFORGE").action)

    def test_点完还在洗炼页就说明洗成了(self):
        """没弹闸门框＝这一下真洗了。"""
        self._点成(gw.ACTION_REFORGE, "EQUIP_REFORGE")

        self.assertEqual(gw.ACTION_BACK, self._走("EQUIP_REFORGE").action)
        self.assertEqual(1, self.计数.completed)

    def test_闸门框必须先确认一次(self):
        """**不确认就是死循环**：洗炼 → 取消 → 洗炼 → 取消，一分材料都不花
        （图腾洗炼实机 2026-08-18 15:27 刷了一整屏）。"""
        self._点成(gw.ACTION_REFORGE, "EQUIP_REFORGE")

        self.assertEqual(gw.ACTION_CONFIRM_HIT, self._走("REFORGE_HIT_DIALOG").action)

    def test_确认只点一次_再弹出来就是结果框(self):
        self._点成(gw.ACTION_REFORGE, "EQUIP_REFORGE")
        self._走("REFORGE_HIT_DIALOG")
        self._点成(gw.ACTION_CONFIRM_HIT, "REFORGE_HIT_DIALOG")

        意 = self._走("REFORGE_HIT_DIALOG")
        self.assertEqual(gw.ACTION_CANCEL_HIT, 意.action)
        self.assertEqual(1, self.计数.completed)


class 禁令Tests(unittest.TestCase):
    def setUp(self):
        with open(gw.__file__, encoding="utf-8") as f:
            self.源 = f.read()

    def test_替换按钮连动作名都没有(self):
        """它把装备上已有的特效**不可逆**地换掉。"""
        self.assertNotIn('"替换按钮"', self.源)

    def test_本次登录不再提醒连动作名都没有(self):
        """勾上之后闸门框再也不出现，自动洗炼会一路烧到材料见底。"""
        self.assertNotIn('"本次登录不再提醒"', self.源)

    def test_不去读金币也不读红点(self):
        """「点一次就走」用不着它们，少认一样就少一处会坏。"""
        for 词 in ('"金币"', '"红点"'):
            self.assertNotIn(词, self.源)


class 收尾Tests(unittest.TestCase):
    def test_点满预算就收手(self):
        流 = _流程()
        for _ in range(gw.MAX_GEAR_ACTIONS):
            流.notify(_意图(gw.ACTION_ENHANCE), ActionOutcome.EXECUTED)

        self.assertEqual(gw.ACTION_BACK, 流.step("EQUIP_ENHANCE", 0.95, _意图).action)
        self.assertFalse(流.pending)

    def test_没登记坐标就收手(self):
        流 = _流程()
        流.notify(_意图(gw.ACTION_ENHANCE), ActionOutcome.REJECTED_UNREGISTERED_ACTION)

        self.assertFalse(流.pending)

    def test_不做的时候站在这些页上照样要退出去(self):
        流 = _流程(强化=False, 洗炼=False)
        for state, 应 in (
            ("EQUIP_ENHANCE", gw.ACTION_BACK),
            ("EQUIP_REFORGE", gw.ACTION_BACK),
            ("REFORGE_HIT_DIALOG", gw.ACTION_CANCEL_HIT),
        ):
            with self.subTest(页=state):
                self.assertEqual(应, 流.step(state, 0.95, _意图).action)

    def test_别的页面一步都不走(self):
        self.assertIsNone(_流程().step("MAIN_CITY", 0.95, _意图))

    def test_每一页都有退法(self):
        self.assertEqual(gw.GEAR_STATES, set(gw.ESCAPE_ACTIONS))


if __name__ == "__main__":
    unittest.main()

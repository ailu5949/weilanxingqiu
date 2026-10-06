# -*- coding: utf-8 -*-
"""战斗页顶部那颗「准备完成」（跳关机制，游戏 2026-10 更新）。

和部分队友打时，选完技能会先进一个**准备阶段**：顶上一条倒计时胶囊加一颗
「准备完成」，两个玩家名字下面都写着「准备中…」。点了它（或倒计时走完）才真正开打。

使用者 2026-10-06：「进来看到这个界面的时候就点准备完成再合成英雄跟技能」。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.battle_ready_detector import BattleReadyDetector

_准备帧 = Path("用户游戏截图/合作补充/准备完成_倒计时.png")
#: 普通战斗帧——这几张**都不该**认出那颗按钮。
_反例 = (
    "用户游戏截图/Windows图6_战斗页面.png",
    "用户游戏截图/死亡骑士/左侧死亡骑士3星.png",
    "用户游戏截图/死亡骑士/死亡骑士1星2星.png",
    "用户游戏截图/死亡骑士/右侧死亡骑士4星.png",
    "用户游戏截图/死亡骑士/左侧死亡骑士3星4星.png",
    "cache/排查/死亡骑士不合成.png",
)


@unittest.skipUnless(_准备帧.exists(), "缺取材")
class 识别Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = BattleReadyDetector()

    def test_准备阶段认得出来(self):
        self.assertTrue(self.detector.visible(Image.open(_准备帧).convert("RGB")))

    def test_普通战斗帧上认不出来(self):
        """**误判代价不对称**：没看见只是晚点开打（倒计时走完游戏自己会开），
        看错了是在战斗画面上乱点。"""
        for f in _反例:
            if not Path(f).exists():
                continue
            with self.subTest(图=Path(f).name):
                self.assertFalse(self.detector.visible(Image.open(f).convert("RGB")))


class 决策Tests(unittest.TestCase):
    """**排在最前面**：合成、召唤、强化都要先给它让路。"""

    def _引擎(self):
        from wechat_helper.config import TeamMode
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        c = RuntimeController()
        c.start()
        return TeamWorkflowEngine(
            controller=c, team_mode=TeamMode.CAPTAIN_RECRUIT, min_confidence=0.6
        )

    def _快照(self, **kw):
        from wechat_helper.policy.battle_policy import BattleSnapshot

        底 = dict(
            hero_count=8, unlocked_slots=10, occupied_slots=8,
            can_afford_summon=True, can_afford_upgrade=True,
        )
        底.update(kw)
        return BattleSnapshot(**底)

    def test_准备阶段先点准备完成(self):
        from wechat_helper.team_workflow import ACTION_BATTLE_READY

        意图 = self._引擎().step("BATTLE", 0.95, battle=self._快照(ready_prompt=True))

        self.assertIsNotNone(意图)
        self.assertEqual(ACTION_BATTLE_READY, 意图.action)

    def test_它排在合成前面(self):
        """同一帧既能合成又在准备阶段时，先点准备完成。"""
        from wechat_helper.team_workflow import ACTION_BATTLE_READY

        意图 = self._引擎().step(
            "BATTLE", 0.95, battle=self._快照(ready_prompt=True, merge_pair=(0, 1))
        )

        self.assertEqual(ACTION_BATTLE_READY, 意图.action)

    def test_不在准备阶段时不点它(self):
        """**不在准备阶段就一下都不点**：那个位置是战斗画面的上半部分，
        盲点下去可能碰到任何东西。"""
        from wechat_helper.team_workflow import ACTION_BATTLE_READY

        意图 = self._引擎().step(
            "BATTLE", 0.95, battle=self._快照(ready_prompt=False, merge_pair=(0, 1))
        )

        if 意图 is not None:
            self.assertNotEqual(ACTION_BATTLE_READY, 意图.action)

    def test_这一项可缺省_老调用方不受影响(self):
        """`ready_prompt` 不传就是 False，行为与加它之前逐字相同。"""
        self.assertFalse(self._快照().ready_prompt)


if __name__ == "__main__":
    unittest.main()

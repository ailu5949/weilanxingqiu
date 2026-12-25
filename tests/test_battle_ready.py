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

        # 买不起强化：2026-10-28 起招满后有钱会先升级技能（见 test_leishen_play_1028），
        # 这一组测的是「什么时候点准备完成」，所以把升级那一支关掉。
        底 = dict(
            hero_count=8, unlocked_slots=10, occupied_slots=8,
            can_afford_summon=True, can_afford_upgrade=False,
        )
        底.update(kw)
        return BattleSnapshot(**底)

    def test_棋盘招满了就点准备完成(self):
        from wechat_helper.team_workflow import ACTION_BATTLE_READY

        意图 = self._引擎().step(
            "BATTLE", 0.95, battle=self._快照(ready_prompt=True, occupied_slots=10)
        )

        self.assertIsNotNone(意图)
        self.assertEqual(ACTION_BATTLE_READY, 意图.action)

    def test_它排在合成前面(self):
        """同一帧既能合成又在准备阶段时，先点准备完成。"""
        from wechat_helper.team_workflow import ACTION_BATTLE_READY

        意图 = self._引擎().step(
            "BATTLE", 0.95,
            battle=self._快照(ready_prompt=True, merge_pair=(0, 1), occupied_slots=10),
        )

        self.assertEqual(ACTION_BATTLE_READY, 意图.action)

    def test_棋盘没招满且买得起_先铺场再点准备完成(self):
        """使用者 2026-10-09：一看见就点「准备完成」不友好——这一段里银币已经到手、战斗还没开始，
        正是把场面铺满的最好时机。"""
        from wechat_helper.team_workflow import ACTION_SUMMON_FAST

        意图 = self._引擎().step("BATTLE", 0.95, battle=self._快照(ready_prompt=True))

        self.assertEqual(ACTION_SUMMON_FAST, 意图.action)

    def test_买不起召唤就点准备完成(self):
        from wechat_helper.team_workflow import ACTION_BATTLE_READY

        意图 = self._引擎().step(
            "BATTLE", 0.95, battle=self._快照(ready_prompt=True, can_afford_summon=False)
        )

        self.assertEqual(ACTION_BATTLE_READY, 意图.action)

    def test_铺场最多花这么久_到点照点准备完成(self):
        """倒计时读不出，只能按时间兜底，免得铺场铺到倒计时走完。"""
        from wechat_helper.config import TeamMode
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import (
            ACTION_BATTLE_READY,
            ACTION_SUMMON_FAST,
            READY_SUMMON_MAX_SECONDS,
            TeamWorkflowEngine,
        )

        c = RuntimeController()
        c.start()
        时钟 = [100.0]
        引擎 = TeamWorkflowEngine(
            controller=c, team_mode=TeamMode.CAPTAIN_RECRUIT, min_confidence=0.6,
            clock=lambda: 时钟[0],
        )
        快照 = self._快照(ready_prompt=True)

        self.assertEqual(ACTION_SUMMON_FAST, 引擎.step("BATTLE", 0.95, battle=快照).action)
        时钟[0] += READY_SUMMON_MAX_SECONDS + 1
        self.assertEqual(ACTION_BATTLE_READY, 引擎.step("BATTLE", 0.95, battle=快照).action)

    def test_连着召唤英雄数不涨也点准备完成(self):
        """读到的空位是误读时别一直点召唤（与战斗里那道闸同一个数）。"""
        from wechat_helper.team_workflow import ACTION_BATTLE_READY, MAX_POINTLESS_SUMMONS

        引擎 = self._引擎()
        快照 = self._快照(ready_prompt=True)
        引擎.step("BATTLE", 0.95, battle=快照)  # 先记下场上英雄数
        引擎.session.pointless_summons = MAX_POINTLESS_SUMMONS

        意图 = 引擎.step("BATTLE", 0.95, battle=快照)

        self.assertEqual(ACTION_BATTLE_READY, 意图.action)

    def test_铺场召唤的点击后等待更短(self):
        """召唤得快一些：同一份配置下，铺场召唤的等待只有平常的零点几倍。"""
        from wechat_helper.config import load_runtime_config
        from wechat_helper.team_workflow import (
            ACTION_SUMMON,
            ACTION_SUMMON_FAST,
            FAST_SUMMON_DELAY_SCALE,
        )

        config = load_runtime_config()
        import random

        random.seed(1)
        平常 = config.next_post_action_delay_seconds(ACTION_SUMMON)
        random.seed(1)
        铺场 = config.next_post_action_delay_seconds(ACTION_SUMMON_FAST)

        self.assertAlmostEqual(铺场, 平常 * FAST_SUMMON_DELAY_SCALE)

    def test_铺场召唤与平常召唤点的是同一个位置(self):
        from wechat_helper.config import load_regions_config
        from wechat_helper.team_workflow import ACTION_SUMMON, ACTION_SUMMON_FAST

        区域 = load_regions_config()
        self.assertEqual(区域[ACTION_SUMMON], 区域[ACTION_SUMMON_FAST])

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


#: 实机 2026-11-30：点过「准备完成」、队友还没好，按钮变灰写着「等待中…」。
_等待帧 = Path("用户游戏截图/合作补充/准备完成_等待中.png")


class 等待中Tests(unittest.TestCase):
    """使用者 2026-11-30：「点一次就可以了。按钮变成等待中就不需要再点了，这个时候
    可以先做英雄合成」。灰按钮与金按钮形状相同，灰度模板分不开（0.86 对 1.00）。"""

    @classmethod
    def setUpClass(cls):
        cls.detector = BattleReadyDetector()

    def _frame(self, path):
        with Image.open(path) as image:
            return image.convert("RGB")

    def test_灰按钮不算准备按钮(self):
        self.assertFalse(self.detector.visible(self._frame(_等待帧)))

    def test_灰按钮认作等待中(self):
        self.assertTrue(self.detector.waiting(self._frame(_等待帧)))

    def test_金按钮与普通战斗帧都不是等待中(self):
        for path in (_准备帧, Path(_反例[0])):
            with self.subTest(图=path.name):
                self.assertFalse(self.detector.waiting(self._frame(path)))

    def test_等待中先合成_不再点准备(self):
        from wechat_helper.team_workflow import ACTION_BATTLE_READY, ACTION_MERGE

        引擎 = 决策Tests()._引擎()
        引擎._slot_point = lambda index: (10 + index, 20)
        快照 = 决策Tests()._快照(ready_waiting=True, merge_pair=(0, 1), occupied_slots=10)

        for _ in range(3):
            意图 = 引擎.step("BATTLE", 0.95, battle=快照)
            self.assertEqual(ACTION_MERGE, 意图.action)
            self.assertNotEqual(ACTION_BATTLE_READY, 意图.action)

    def test_等待中不放坐骑技能(self):
        """还没开打，坐骑技能是跟着波次放的，这时放了是白放。"""
        from wechat_helper.team_workflow import ACTION_RELEASE_MOUNT

        for waiting, expected in ((True, False), (False, True)):
            with self.subTest(waiting=waiting):
                引擎 = 决策Tests()._引擎()
                引擎._mount_plan = {"幽冥践踏": 1}
                快照 = 决策Tests()._快照(
                    ready_waiting=waiting, mount_skill="幽冥践踏", mount_point=(5, 5),
                    wave=10, occupied_slots=10, can_afford_summon=False)
                意图 = 引擎.step("BATTLE", 0.95, battle=快照)
                self.assertIs(expected, 意图 is not None and 意图.action == ACTION_RELEASE_MOUNT)

    def test_主循环把灰按钮认成等待中(self):
        from tests.test_runner import _config
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        runner = AutomationRunner.build(RuntimeController(), runtime_config=_config(dry_run=True))
        runner._archive = None
        frame = self._frame(_等待帧).resize((598, 1116), Image.LANCZOS)
        battle = runner._detect_battle(frame)

        self.assertFalse(battle.ready_prompt)
        self.assertTrue(battle.ready_waiting)


if __name__ == "__main__":
    unittest.main()

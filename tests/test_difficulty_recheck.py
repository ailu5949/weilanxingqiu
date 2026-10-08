# -*- coding: utf-8 -*-
"""队员路线的难度筛选「确认一次就沿用」（使用者 2026-10-09）。

原先每局都去招募频道打开「选择难度」弹框、读一遍勾选、再关掉——多花几次点击与几秒钟，
而筛选是游戏里的持久设置，不改的话上一局勾好的这一局还在。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import ConfigError, TeamMode
from wechat_helper.policy.member_policy import DifficultyRow, RecruitSnapshot
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import TeamWorkflowEngine


def _引擎(recheck: int) -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        team_mode=TeamMode.MEMBER_JOIN,
        min_confidence=0.6,
        difficulty_layers=("第10层",),
        difficulty_recheck_games=recheck,
    )


def _确认一次(engine: TeamWorkflowEngine) -> None:
    """走完一轮筛选：弹框里目标层已勾 → 关弹框，且关弹框那一下真的执行了。"""
    snap = RecruitSnapshot(
        picker_present=True,
        join_point=(300, 700),
        visible_layers=(DifficultyRow(name="第10层", ticked=True, point=(500, 600)),) * 1,
        scroll_from=(320, 650),
        scroll_to=(320, 850),
    )
    intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snap)
    engine.notify_result(intent, ActionOutcome.EXECUTED)
    assert engine.session.difficulty_filtered


def _打完一局(engine: TeamWorkflowEngine) -> None:
    engine._record_battle_finished()  # noqa: SLF001
    engine._battle_counted = False  # noqa: SLF001 - 下一局开打才会清；这里模拟「新的一局」
    engine.reset_session()


class 复核间隔Tests(unittest.TestCase):
    def test_引擎自己的默认是每局都确认_老调用方不受影响(self):
        engine = _引擎(1)
        _确认一次(engine)
        _打完一局(engine)
        self.assertFalse(engine.session.difficulty_filtered)

    def test_确认过之后沿用_不再每局重来(self):
        engine = _引擎(10)
        _确认一次(engine)
        for _ in range(9):
            _打完一局(engine)
            self.assertTrue(engine.session.difficulty_filtered)

    def test_满了设定的局数就复核一次(self):
        engine = _引擎(3)
        _确认一次(engine)
        for _ in range(2):
            _打完一局(engine)
            self.assertTrue(engine.session.difficulty_filtered)
        _打完一局(engine)  # 第 3 局打完
        self.assertFalse(engine.session.difficulty_filtered)

    def test_零表示只确认一次(self):
        engine = _引擎(0)
        _确认一次(engine)
        for _ in range(50):
            _打完一局(engine)
        self.assertTrue(engine.session.difficulty_filtered)

    def test_复核完又重新开始计数(self):
        engine = _引擎(2)
        _确认一次(engine)
        _打完一局(engine)
        _打完一局(engine)
        self.assertFalse(engine.session.difficulty_filtered)
        _确认一次(engine)
        _打完一局(engine)
        self.assertTrue(engine.session.difficulty_filtered)

    def test_被请离就立刻重新确认(self):
        engine = _引擎(10)
        _确认一次(engine)
        engine._member_in_team = True  # noqa: SLF001
        engine._track_member_kick("RECRUIT_CHANNEL")  # noqa: SLF001
        self.assertFalse(engine.session.difficulty_filtered)

    def test_换角色就重新确认(self):
        engine = _引擎(10)
        _确认一次(engine)
        engine.apply_role(TeamMode.MEMBER_JOIN, skill_priorities=(), mount_plan=None)
        self.assertFalse(engine.session.difficulty_filtered)

    def test_从没确认过时第一局照常确认(self):
        engine = _引擎(10)
        engine.reset_session()
        self.assertFalse(engine.session.difficulty_filtered)

    def test_关弹框那一下被门控拒了不算确认过(self):
        engine = _引擎(10)
        snap = RecruitSnapshot(
            picker_present=True, join_point=(300, 700),
            visible_layers=(DifficultyRow(name="第10层", ticked=True, point=(500, 600)),),
            scroll_from=(320, 650), scroll_to=(320, 850),
        )
        intent = engine.step("RECRUIT_DIFFICULTY_PICKER", 0.95, recruit=snap)
        engine.notify_result(intent, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)
        engine.reset_session()
        self.assertFalse(engine.session.difficulty_filtered)


class 配置Tests(unittest.TestCase):
    def _解析(self, 节):
        from wechat_helper.config import _parse_join_pace

        return _parse_join_pace({"队员": {"抢队节奏": 节}})

    _基 = {"连点几下没进队就歇": 5, "歇多少秒再抢": 20}

    def test_可以不写_默认十局(self):
        self.assertEqual(self._解析(dict(self._基)).difficulty_recheck_games, 10)

    def test_整节缺省也是十局(self):
        from wechat_helper.config import _parse_join_pace

        self.assertEqual(_parse_join_pace({}).difficulty_recheck_games, 10)

    def test_写了就读进来(self):
        self.assertEqual(
            self._解析({**self._基, "难度每几局复核一次": 3}).difficulty_recheck_games, 3
        )

    def test_越界或非整数就报错并用中文名(self):
        for 坏值 in (-1, 1000, True, 2.5, "10"):
            with self.subTest(值=坏值):
                with self.assertRaises(ConfigError) as ctx:
                    self._解析({**self._基, "难度每几局复核一次": 坏值})
                self.assertIn("难度每几局复核一次", str(ctx.exception))


class 每张选卡面板各有一次刷新Tests(unittest.TestCase):
    """使用者 2026-10-09：同一局一连五张面板都写着「当局剩余观看次数 1/1」，而程序整局只刷一次，
    第一张面板之后没有必抢技能也不刷、直接选了。选完卡面板收起就把刷新标记清掉。"""

    def _引擎(self):
        controller = RuntimeController()
        controller.start()
        return TeamWorkflowEngine(
            controller=controller, team_mode=TeamMode.MEMBER_JOIN, min_confidence=0.6
        )

    def test_面板收起后下一张面板还能刷新(self):
        engine = self._引擎()
        engine.step("UPGRADE_SELECTION", 0.95, cards=[])
        engine.session.upgrade_refresh_used = True  # 这一张面板已刷过

        engine.step("BATTLE", 0.95, battle=None)  # 选完卡，回到战斗页

        self.assertFalse(engine.session.upgrade_refresh_used)

    def test_同一张面板里刷新过就不再刷(self):
        """刷新之后面板可能经过 UPGRADE_SELECTION → UNKNOWN → UPGRADE_SELECTION，
        中间那帧认不出不算收起。"""
        engine = self._引擎()
        engine.step("UPGRADE_SELECTION", 0.95, cards=[])
        engine.session.upgrade_refresh_used = True

        engine.step("UNKNOWN", 0.0)
        engine.step("UPGRADE_SELECTION", 0.95, cards=[])

        self.assertTrue(engine.session.upgrade_refresh_used)

    def test_常规面板切到满星面板不算收起(self):
        engine = self._引擎()
        engine.step("UPGRADE_SELECTION", 0.95, cards=[])
        engine.session.upgrade_refresh_used = True

        engine.step("UPGRADE_BONUS_SELECTION", 0.95, cards=[])

        self.assertTrue(engine.session.upgrade_refresh_used)

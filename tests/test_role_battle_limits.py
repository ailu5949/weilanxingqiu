# -*- coding: utf-8 -*-
"""每天最多局数按角色拆成「队长局数」「队员局数」（2026-10-08）。

实机报的是「基本页设了每天最多局数没用」：旧的单个上限只在队长点「挑战」之前查一次，
队员路线（以及接受战斗邀请）从来不查——当队长关着、只开当队员时，它形同虚设。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from wechat_helper.config import TeamMode
from wechat_helper.daily_progress import CombinedProgress, DailyProgress, role_progress_path
from wechat_helper.runner import AutomationRunner

_今天 = lambda: "2026-10-08"  # noqa: E731


class _假进度:
    def __init__(self, 已完成, 上限):
        self.completed = 已完成
        self.limit = 上限

    @property
    def reached_limit(self):
        return bool(self.limit) and self.completed >= self.limit

    def describe(self):
        return f"{self.completed}/{self.limit}"


class _假引擎:
    def __init__(self, 路线, 队长, 队员):
        self.team_mode = 路线
        self._p = {TeamMode.CAPTAIN_RECRUIT: 队长, TeamMode.MEMBER_JOIN: 队员}

    def progress_for(self, 路线):
        return self._p[路线]


class _假控制器:
    def __init__(self):
        self.paused = []

    def pause(self, reason):
        self.paused.append(reason)


def _runner(引擎, *, 能降级=True, 当队长=True) -> AutomationRunner:
    r = object.__new__(AutomationRunner)
    r._engine = 引擎
    r._controller = _假控制器()
    r._can_demote_to_member = 能降级
    r._play_as_captain = 当队长
    r._limit_demoted = False
    r._role_switched = False
    r._pet_mode = False
    r.换过 = []
    r.apply_role = lambda 路线: (r.换过.append(路线), setattr(引擎, "team_mode", 路线))
    return r


class 局数闸Tests(unittest.TestCase):
    def test_启动在首页或主城也能切换到有额度的队员(self):
        for state in ("HOME", "MAIN_CITY"):
            引擎 = _假引擎(TeamMode.CAPTAIN_RECRUIT, _假进度(5, 5), _假进度(0, 5))
            r = _runner(引擎)
            r._check_role_limits(state)
            self.assertEqual([TeamMode.MEMBER_JOIN], r.换过)
            self.assertEqual([], r._controller.paused)

    def test_队长打满且开着当队员_改当队员不暂停(self):
        引擎 = _假引擎(TeamMode.CAPTAIN_RECRUIT, _假进度(5, 5), _假进度(0, 5))
        r = _runner(引擎)

        r._check_role_limits("COOP_IDLE")

        self.assertEqual(r.换过, [TeamMode.MEMBER_JOIN])
        self.assertEqual(r._controller.paused, [])
        self.assertTrue(r._limit_demoted)

    def test_队长打满而没开当队员_继续日常不暂停(self):
        引擎 = _假引擎(TeamMode.CAPTAIN_RECRUIT, _假进度(5, 5), _假进度(0, 5))
        r = _runner(引擎, 能降级=False)

        r._check_role_limits("TEAM_LOBBY_EMPTY")

        self.assertEqual(r.换过, [])
        self.assertEqual(r._controller.paused, [])

    def test_队员打满_继续日常不暂停(self):
        """这正是实机上「设了没用」的那条路：当队长关着、只开当队员。"""
        引擎 = _假引擎(TeamMode.MEMBER_JOIN, _假进度(0, 0), _假进度(3, 3))
        r = _runner(引擎, 当队长=False)

        r._check_role_limits("RECRUIT_CHANNEL")

        self.assertEqual(r._controller.paused, [])

    def test_队长满了队员也满了_继续日常不暂停(self):
        引擎 = _假引擎(TeamMode.CAPTAIN_RECRUIT, _假进度(5, 5), _假进度(2, 2))
        r = _runner(引擎)

        r._check_role_limits("COOP_IDLE")

        self.assertEqual(r.换过, [])
        self.assertEqual(r._controller.paused, [])

    def test_上限为零就是不限制(self):
        引擎 = _假引擎(TeamMode.MEMBER_JOIN, _假进度(0, 0), _假进度(999, 0))
        r = _runner(引擎)

        r._check_role_limits("COOP_IDLE")

        self.assertEqual((r.换过, r._controller.paused), ([], []))

    def test_战斗中与结算页不查_票已经扣了中途走人白赔(self):
        引擎 = _假引擎(TeamMode.MEMBER_JOIN, _假进度(0, 0), _假进度(9, 3))
        r = _runner(引擎)

        for 页 in ("BATTLE", "TEAM_READY", "MEMBER_WAITING", "BATTLE_RESULT_VICTORY"):
            r._check_role_limits(页)

        self.assertEqual(r._controller.paused, [])

    def test_跨天队长局数清零_因局数降成队员的自己转回队长(self):
        引擎 = _假引擎(TeamMode.MEMBER_JOIN, _假进度(0, 5), _假进度(1, 5))
        r = _runner(引擎)
        r._limit_demoted = True

        r._check_role_limits("COOP_IDLE")

        self.assertEqual(r.换过, [TeamMode.CAPTAIN_RECRUIT])
        self.assertFalse(r._limit_demoted)

    def test_合作券不够的降级不会被转回(self):
        引擎 = _假引擎(TeamMode.MEMBER_JOIN, _假进度(0, 5), _假进度(1, 5))
        r = _runner(引擎)
        r._limit_demoted = True
        r._role_switched = True  # 票券那条降级：本次运行内不可逆

        r._check_role_limits("COOP_IDLE")

        self.assertEqual(r.换过, [])


class 按角色计数Tests(unittest.TestCase):
    def test_结算按当前路线记到各自名下(self):
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        with tempfile.TemporaryDirectory() as tmp:
            队长 = DailyProgress(Path(tmp) / "a.json", limit=5, today=_今天)
            队员 = DailyProgress(Path(tmp) / "b.json", limit=5, today=_今天)
            引擎 = TeamWorkflowEngine(
                controller=RuntimeController(),
                team_mode=TeamMode.CAPTAIN_RECRUIT,
                progress_by_role={TeamMode.CAPTAIN_RECRUIT: 队长, TeamMode.MEMBER_JOIN: 队员},
            )
            引擎._record_battle_finished()  # noqa: SLF001
            self.assertEqual((队长.completed, 队员.completed), (1, 0))

            引擎.apply_role(TeamMode.MEMBER_JOIN, skill_priorities=(), mount_plan=None)
            引擎._battle_counted = False  # 下一局开打时才会清；这里模拟「新的一局」
            引擎._record_battle_finished()  # noqa: SLF001
            self.assertEqual((队长.completed, 队员.completed), (1, 1))

    def test_没有按角色拆开时退回单个计数器(self):
        """老的调用方与测试只传 `daily_progress`，行为不变。"""
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        with tempfile.TemporaryDirectory() as tmp:
            单个 = DailyProgress(Path(tmp) / "a.json", limit=5, today=_今天)
            引擎 = TeamWorkflowEngine(controller=RuntimeController(), daily_progress=单个)
            引擎._record_battle_finished()  # noqa: SLF001
            self.assertEqual(单个.completed, 1)
            self.assertIsNone(引擎.progress_for(TeamMode.CAPTAIN_RECRUIT))

    def test_进度文件按角色分开(self):
        self.assertEqual(
            role_progress_path("cache/每日局数.json", "队员"), Path("cache/每日局数_队员.json")
        )

    def test_合并计数只用来给日常绕道对账(self):
        self.assertEqual(CombinedProgress(_假进度(2, 5), _假进度(3, 5)).completed, 5)


class 装配Tests(unittest.TestCase):
    def test_邀请与队员路线数的是同一个队员计数器_上限来自配置(self):
        from wechat_helper.config import load_runtime_config
        from wechat_helper.runtime import RuntimeController

        config = load_runtime_config()
        runner = AutomationRunner.build(RuntimeController(), runtime_config=config)
        team = runner._team_engine()  # noqa: SLF001
        member = team.progress_for(TeamMode.MEMBER_JOIN)
        captain = team.progress_for(TeamMode.CAPTAIN_RECRUIT)

        self.assertIs(runner._engine._invite._daily_progress, member)  # noqa: SLF001
        self.assertEqual(captain.limit, config.captain_battle_limit)
        self.assertEqual(member.limit, config.member_battle_limit)
        self.assertEqual(runner._play_as_captain, config.play_as_captain)  # noqa: SLF001


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""竞技场对战接进日常任务引擎（一条新支线，走同一条进竞技场的路）。

要钉住的几件事：
- 竞技场对战有**自己的**开关与检查间隔；只开它、不开日常任务也能跑，那时矿区／竞技币／
  挂机奖励一样都不顺带做。
- 主页上对战那几下**不吃「领竞技币」那份点击预算**（上限很小，打两局就会耗光、直接走人）。
- 选择对手页左下的返回箭头与矿区那颗**同名**——不能因此把矿区那一趟记成做完。
"""
from __future__ import annotations

import unittest

from wechat_helper import arena_workflow as aw
from wechat_helper.actions import ActionOutcome
from wechat_helper.arena_detector import ArenaSnapshot
from wechat_helper.config import DailyTaskSettings, MineSettings
from wechat_helper.daily_workflow import (
    ACTION_BACK_ARROW,
    ACTION_ENTER_ARENA,
    ACTION_PICK_ARENA_MODE,
    MAX_ARENA_ACTIONS,
    DailyTaskEngine,
)
from wechat_helper.policy.arena_policy import ArenaSettings
from wechat_helper.runtime import RuntimeController

_MINE = MineSettings(auto_mine=True, check_interval_minutes=30, check_every_games=5,
                     auto_buy_compass=False, daily_buy_quantity=0, gem_floor=500)


class _时钟:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _engine(*, daily=True, arena=True, interval=60, clock=None):
    c = RuntimeController()
    c.start()
    return DailyTaskEngine(
        controller=c, settings=DailyTaskSettings(enabled=daily, mine=_MINE),
        arena=ArenaSettings(enabled=arena, interval_minutes=interval, quick_battle=False),
        clock=clock or _时钟(),
    )


def _走(e, state, **kw):
    intent = e.step(state, 0.95, **kw)
    if intent is not None:
        e.notify_result(intent, ActionOutcome.EXECUTED)
    return None if intent is None else intent.action


class 待做Tests(unittest.TestCase):
    def test_开着就要去竞技场(self):
        self.assertTrue(_engine().battle_pending)

    def test_只开竞技场时_矿区等支线都不做(self):
        e = _engine(daily=False)
        self.assertTrue(e.battle_pending)
        self.assertFalse(e.mine_pending)

    def test_关着就不去(self):
        self.assertFalse(_engine(arena=False).battle_pending)

    def test_主城先进竞技场(self):
        e = _engine(daily=False)
        self.assertEqual(ACTION_ENTER_ARENA, _走(e, "MAIN_CITY"))
        self.assertEqual(ACTION_PICK_ARENA_MODE, _走(e, "MODE_SELECT_ARENA"))


class 主页交接Tests(unittest.TestCase):
    def test_主页上交给对战流程(self):
        e = _engine(daily=False)
        self.assertEqual(aw.ACTION_OPEN_TICKETS, _走(e, "ARENA"))

    def test_对战点击不吃领竞技币的预算(self):
        e = _engine(daily=False)
        for _ in range(MAX_ARENA_ACTIONS + 3):
            _走(e, "ARENA")
            _走(e, "ARENA_TICKET_PANEL", arena=ArenaSnapshot(claimable_rows=(0,)))
        self.assertNotEqual(ACTION_BACK_ARROW, _走(e, "ARENA"))

    def test_票打完就离开竞技场_并记下时刻(self):
        时钟 = _时钟()
        e = _engine(daily=False, clock=时钟)
        _走(e, "ARENA")
        _走(e, "ARENA_TICKET_PANEL")
        _走(e, "ARENA")  # 开始匹配
        _走(e, "ARENA_TICKET_PANEL")  # 跳到面板 = 没票，关掉
        self.assertEqual(ACTION_BACK_ARROW, _走(e, "ARENA"))
        self.assertFalse(e.battle_pending)
        self.assertTrue(e.finished)
        时钟.t += 59 * 60
        self.assertFalse(e.battle_due())
        时钟.t += 2 * 60
        self.assertTrue(e.battle_due())

    def test_选对手页的返回箭头不把矿区记成做完(self):
        e = _engine(daily=True)
        e._arena_flow.finished = True
        self.assertTrue(e.mine_pending)
        self.assertEqual(ACTION_BACK_ARROW, _走(e, "ARENA_PICK_OPPONENT"))
        self.assertTrue(e.mine_pending)


class 不在对战时误入Tests(unittest.TestCase):
    def test_按退法退出来(self):
        e = _engine(arena=False)
        self.assertEqual(aw.ACTION_CONFIRM_CANCEL, _走(e, "ARENA_CONFIRM"))
        self.assertEqual(aw.ACTION_CLOSE_TICKETS, _走(e, "ARENA_TICKET_PANEL"))


if __name__ == "__main__":
    unittest.main()


class 配置Tests(unittest.TestCase):
    _全 = {"启用": True, "检查间隔分钟": 60, "快速战斗": True, "每天买票次数": 2, "竞技扫荡": False}

    def _载入(self, 节=None):
        import json
        import tempfile
        from pathlib import Path

        from tests._live_config import live_user_payload
        from wechat_helper.config import load_runtime_config

        payload = live_user_payload()
        payload.pop("竞技场", None)
        if 节 is not None:
            payload["竞技场"] = 节
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "用户设置.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            return load_runtime_config(user_path=path, preset_root=Path("config/方案"))

    def test_整节可缺_等于关(self):
        self.assertEqual(ArenaSettings(), self._载入().arena)
        self.assertFalse(self._载入().arena.enabled)

    def test_写全了照写的来(self):
        self.assertEqual(
            ArenaSettings(enabled=True, interval_minutes=60, quick_battle=True, buy_tickets_per_day=2),
            self._载入(self._全).arena,
        )

    def test_写了就得写全(self):
        from wechat_helper.config import ConfigError

        for 缺 in self._全:
            with self.subTest(缺=缺), self.assertRaises(ConfigError) as 捕获:
                self._载入({k: v for k, v in self._全.items() if k != 缺})
            self.assertIn("竞技场", str(捕获.exception))

    def test_范围(self):
        from wechat_helper.config import ConfigError

        for 键, 坏 in (("检查间隔分钟", 0), ("检查间隔分钟", 1441), ("每天买票次数", -1), ("每天买票次数", 6), ("快速战斗", 1)):
            with self.subTest(键=键, 坏=坏), self.assertRaises(ConfigError) as 捕获:
                self._载入(dict(self._全, **{键: 坏}))
            self.assertIn(键, str(捕获.exception))


class Router接线Tests(unittest.TestCase):
    def _router(self, *, daily):
        from wechat_helper.engine_router import EngineRouter
        from wechat_helper.team_workflow import TeamWorkflowEngine
        from wechat_helper.config import TeamMode

        c = RuntimeController()
        c.start()
        settings = DailyTaskSettings(enabled=daily, mine=_MINE)
        return EngineRouter(
            team_engine=TeamWorkflowEngine(controller=c, team_mode=TeamMode.CAPTAIN_RECRUIT, min_confidence=0.6),
            daily_engine=DailyTaskEngine(controller=c, settings=settings, arena=ArenaSettings(enabled=True)),
            settings=settings, coop_enabled=True, clock=_时钟(),
        )

    def test_只开竞技场_日常引擎也要跑_而且到点(self):
        r = self._router(daily=False)
        self.assertTrue(r._daily_enabled)
        self.assertTrue(r._detour_due())

    def test_竞技场识别结果传得到日常引擎(self):
        from unittest import mock

        r = self._router(daily=False)
        r._detouring = True
        快照 = ArenaSnapshot(claimable_rows=(0,))
        with mock.patch.object(r._daily, "step", wraps=r._daily.step) as 调:
            r.step("ARENA_TICKET_PANEL", 0.95, arena=快照)
        self.assertIs(快照, 调.call_args.kwargs["arena"])


class 自检报告Tests(unittest.TestCase):
    def test_关着就说一句(self):
        from wechat_helper.app import describe_arena

        self.assertEqual(["竞技场：不打"], describe_arena(ArenaSettings(), missing_digits=("2", "6")))

    def test_开着说清设置并点名缺的字模(self):
        from wechat_helper.app import describe_arena

        文本 = "\n".join(describe_arena(
            ArenaSettings(enabled=True, interval_minutes=60, quick_battle=True, buy_tickets_per_day=2),
            missing_digits=("2", "6"),
        ))
        for 片段 in ("每 60 分钟", "快速战斗：开", "每天钻石买票：2 次", "2、6"):
            self.assertIn(片段, 文本)

    def test_报告里放进了竞技场(self):
        from wechat_helper.app import preflight_check

        self.assertIn("arena", preflight_check())

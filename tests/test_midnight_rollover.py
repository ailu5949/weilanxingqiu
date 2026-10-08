"""持续运行跨零点：读计数就刷新，安全接缝重做日常，未知页面不误取消排队任务。"""
import json
from pathlib import Path
import tempfile
import unittest
from dataclasses import replace

from tests.test_engine_router import _settings, _Clock
from wechat_helper.config import CommonSettings, GuildSettings, ClaimSettings
from wechat_helper.daily_progress import DailyProgress
from wechat_helper.daily_workflow import DailyTaskEngine, UNKNOWN_BLANK_FRAMES, MAX_UNKNOWN_BLANKS
from wechat_helper.engine_router import EngineRouter
from wechat_helper.gear_daily_workflow import GearDailyFlow
from wechat_helper.guild_workflow import GuildFlow
from wechat_helper.play_hall_workflow import PlayHallFlow
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import TeamWorkflowEngine


class 跨天Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.day = "2026-10-06"
        self.today = lambda: self.day
        self.clock = _Clock()

    def progress(self, name="计数"):
        progress = DailyProgress(self.root / f"{name}.json", limit=1, today=self.today)
        progress.record_completed()
        return progress

    def test_读取已完成次数就跨天清零_同时更新文件(self):
        progress = self.progress()
        self.day = "2026-10-07"
        self.assertEqual(0, progress.completed)
        self.assertEqual({"日期": "2026-10-07", "已完成": 0},
                         json.loads((self.root / "计数.json").read_text(encoding="utf-8")))

    def test_不用再记一次就能解除昨天的上限(self):
        progress = self.progress()
        self.assertTrue(progress.reached_limit)
        self.day = "2026-10-07"
        self.assertFalse(progress.reached_limit)
        self.assertEqual("0/1", progress.describe())
        progress.record_completed()
        self.assertEqual(1, progress.completed)

    def test_各条每日支线跨天都能重新进入(self):
        hall = PlayHallFlow(planet_mine=True, relic_hunt=True,
                            planet_progress=self.progress("星球"), relic_progress=self.progress("遗迹"))
        gear = GearDailyFlow(enhance=True, reforge=True,
                             enhance_progress=self.progress("强化"), reforge_progress=self.progress("洗炼"))
        guild = GuildFlow(claim_tasks=False, donate=True, bargain=True,
                          donate_progress=self.progress("捐献"), bargain_progress=self.progress("砍价"))
        for flow in (hall, gear, guild):
            flow.start_round()
            self.assertFalse(flow.pending)
        self.day = "2026-10-07"
        for flow in (hall, gear, guild):
            flow.start_round()
            self.assertTrue(flow.pending)

    def engine(self):
        controller = RuntimeController()
        controller.start()
        settings = replace(_settings(auto_mine=False, check_interval_minutes=600,
                                     check_every_games=0),
                           common=CommonSettings(planet_mine_sweep=True, relic_hunt_sweep=True),
                           guild=GuildSettings(claim_tasks=True, donate=True, bargain=True),
                           claims=ClaimSettings(arena_coin=True, idle_reward=True))
        engine = DailyTaskEngine(controller=controller, settings=settings,
                                 clock=self.clock, today=self.today)
        return engine, controller, settings

    def test_新一天不受昨天领奖计时器限制(self):
        engine, _, _ = self.engine()
        engine._guild_flow.give_up("昨天检查结束")
        engine._arena_last_at = engine._idle_last_at = self.clock.now
        self.assertFalse(engine.guild_tasks_due())
        self.day = "2026-10-07"
        engine.reset_round()
        self.assertTrue(engine._guild_flow.pending)
        self.assertTrue(engine._arena_pending)
        self.assertTrue(engine._idle_pending)

    def test_跨天立即在安全接缝检查_无需再等矿鼠间隔(self):
        engine, controller, settings = self.engine()
        engine._guild_flow.give_up("昨天已检查")
        router = EngineRouter(team_engine=TeamWorkflowEngine(controller=controller),
                              daily_engine=engine, settings=settings, coop_enabled=True,
                              clock=self.clock, today=self.today)
        self.assertFalse(router._detour_due())
        self.day = "2026-10-07"
        self.assertTrue(router._detour_due())
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        self.assertTrue(router.detouring)

    def test_昨天开始的绕道今天结束_仍需要新一轮(self):
        engine, controller, settings = self.engine()
        settings = replace(settings, startup_first=True)
        router = EngineRouter(team_engine=TeamWorkflowEngine(controller=controller),
                              daily_engine=engine, settings=settings, coop_enabled=True,
                              clock=self.clock, today=self.today)
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        self.day = "2026-10-07"
        router._end_detour()
        self.assertTrue(router._detour_due())

    def test_国王页面未知不按排队开关猜成遗迹并取消其他任务(self):
        from wechat_helper.actions import ActionOutcome
        engine, _, _ = self.engine()
        engine.step("KING_VIEW", 0.95)
        actions = []
        for _ in range(UNKNOWN_BLANK_FRAMES * (MAX_UNKNOWN_BLANKS + 3)):
            intent = engine.step("UNKNOWN", 0.0)
            if intent:
                actions.append(intent.action)
                engine.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertEqual(["未知页边缘空白", "未知页边缘空白"], actions)
        self.assertTrue(engine._hall_flow.pending)
        self.assertTrue(engine._guild_flow.pending)

    def test_只跑日常时未知页面超过宽限会暂停_保留未完成任务(self):
        from wechat_helper.runtime import RuntimeState
        engine, controller, settings = self.engine()
        router = EngineRouter(team_engine=TeamWorkflowEngine(controller=controller),
                              daily_engine=engine, settings=settings, coop_enabled=False,
                              clock=self.clock, today=self.today)
        router.step("KING_VIEW", 0.95)
        router.step("UNKNOWN", 0.0)
        self.clock.now = 21
        router.step("UNKNOWN", 0.0)
        self.assertEqual(RuntimeState.PAUSED, controller.state)
        self.assertTrue(engine._hall_flow.pending)
        self.assertTrue(engine._guild_flow.pending)


if __name__ == "__main__":
    unittest.main()

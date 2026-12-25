# -*- coding: utf-8 -*-
"""公会领奖按间隔复查；不重做当天捐献、砍价，不在战斗中绕道。"""
import unittest
from dataclasses import replace

from tests.test_guild import _意图, _计数器
from tests.test_engine_router import _settings, _Clock
from wechat_helper.actions import ActionOutcome
from wechat_helper.config import GuildSettings, ConfigError, _parse_guild
from wechat_helper.daily_workflow import DailyTaskEngine
from wechat_helper.engine_router import EngineRouter
from wechat_helper.guild_detector import GuildTasksSnapshot
from wechat_helper.guild_workflow import GuildFlow, ACTION_CLOSE_TASKS
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import TeamWorkflowEngine


class 公会领奖间隔Tests(unittest.TestCase):
    def _flow(self, minutes=120):
        self.clock = _Clock()
        flow = GuildFlow(
            claim_tasks=True, donate=False, bargain=False,
            tasks_progress=_计数器(1), claim_interval_minutes=minutes, clock=self.clock,
        )
        flow.start_round()
        return flow

    def _finish(self, flow):
        empty = GuildTasksSnapshot(claimable=(False,) * 4)
        for _ in range(3):
            intent = flow.step("GUILD_TASKS", 0.95, _意图, tasks=empty)
            flow.notify(intent, ActionOutcome.EXECUTED)
        self.assertEqual(ACTION_CLOSE_TASKS,
                         flow.step("GUILD_TASKS", 0.95, _意图, tasks=empty).action)

    def test_启动即检查_当天旧记录不拦领奖(self):
        self.assertTrue(self._flow().pending)

    def test_一百二十分钟到点再检查(self):
        flow = self._flow()
        self._finish(flow)
        self.clock.now = 7199
        flow.start_round()
        self.assertFalse(flow.pending)
        self.clock.now = 7200
        flow.start_round()
        self.assertTrue(flow.pending)

    def test_自定义间隔在完成检查后起算(self):
        flow = self._flow(5)
        self.clock.now = 100
        self._finish(flow)
        self.clock.now = 399
        flow.start_round()
        self.assertFalse(flow.pending)
        self.clock.now = 400
        flow.start_round()
        self.assertTrue(flow.pending)

    def test_失败也等间隔_避免连续绕道(self):
        flow = self._flow()
        flow.give_up("认不出页面")
        flow.start_round()
        self.assertFalse(flow.pending)
        self.clock.now = 7200
        flow.start_round()
        self.assertTrue(flow.pending)

    def test_当天捐献和砍价不会因为复查领奖重复(self):
        flow = GuildFlow(claim_tasks=True, donate=True, bargain=True,
                         donate_progress=_计数器(1), bargain_progress=_计数器(1))
        flow.start_round()
        self._finish(flow)
        self.assertFalse(flow.pending)

    def test_旧配置缺省两小时_自定义可读取(self):
        data = {"领取任务奖励": True, "每日捐献": False, "美人鱼砍价": False}
        self.assertEqual(120, _parse_guild(data).claim_interval_minutes)
        self.assertEqual(15, _parse_guild({**data, "检查间隔分钟": 15}).claim_interval_minutes)
        for value in (0, -1, True, "120", 1441):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                _parse_guild({**data, "检查间隔分钟": value})

    def test_自检说明区分领奖间隔与每日捐献(self):
        from wechat_helper.app import describe_guild
        text = describe_guild({"领取任务奖励": True, "每日捐献": True,
                               "检查间隔分钟": 45})
        self.assertIn("45", text)
        self.assertIn("分钟", text)
        self.assertIn("每天一次", text)

    def test_矿鼠间隔未到也能触发公会复查_战斗中不会绕道(self):
        clock = _Clock()
        controller = RuntimeController()
        controller.start()
        settings = replace(_settings(check_interval_minutes=600, check_every_games=0),
                           guild=GuildSettings(claim_tasks=True))
        daily = DailyTaskEngine(controller=controller, settings=settings, clock=clock)
        router = EngineRouter(team_engine=TeamWorkflowEngine(controller=controller),
                              daily_engine=daily, settings=settings, clock=clock,
                              coop_enabled=True)
        self._finish(daily._guild_flow)
        router._end_detour()
        clock.now = 7199
        self.assertFalse(router._detour_due())
        clock.now = 7200
        self.assertTrue(router._detour_due())
        router.step("BATTLE", 0.95)
        self.assertFalse(router.detouring)
        controller.start()
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        self.assertTrue(router.detouring)

    def test_公会入口失败也不会立刻再次触发绕道(self):
        from wechat_helper.daily_workflow import MAX_GUILD_ENTRY_ATTEMPTS
        from wechat_helper.guild_workflow import ACTION_ENTER_GUILD
        clock = _Clock()
        settings = replace(_settings(auto_mine=False), guild=GuildSettings(claim_tasks=True))
        controller = RuntimeController()
        controller.start()
        daily = DailyTaskEngine(controller=controller, settings=settings, clock=clock)
        for _ in range(MAX_GUILD_ENTRY_ATTEMPTS):
            intent = daily.step("MAIN_CITY", 0.95)
            self.assertEqual(ACTION_ENTER_GUILD, intent.action)
            daily.notify_result(intent, ActionOutcome.EXECUTED)
        daily.step("MAIN_CITY", 0.95)
        self.assertFalse(daily.guild_tasks_due())
        clock.now = 7200
        self.assertTrue(daily.guild_tasks_due())


if __name__ == "__main__":
    unittest.main()


class 收工不丢公会Tests(unittest.TestCase):
    """实机 2026-12-19：挂机奖励做完、从首页回领地页那一下把整轮收了，公会没轮到，
    而公会计时器一直到点，于是每回合作待机页就再绕一趟，合作模式一局都打不成。"""

    def test_公会还挂着时不收工(self):
        clock = _Clock()
        settings = replace(_settings(), guild=GuildSettings(claim_tasks=True))
        controller = RuntimeController()
        daily = DailyTaskEngine(controller=controller, settings=settings, clock=clock)
        daily.reset_round()
        self.assertTrue(daily._guild_pending)
        daily._arena_pending = daily._battle_pending = False
        daily._mine_pending = daily._idle_pending = False
        daily._gear_pending = daily._hall_pending = daily._feed_pending = False
        daily._finish_if_nothing_left()
        self.assertFalse(daily._finished)
        daily._guild_pending = False
        daily._finish_if_nothing_left()
        self.assertTrue(daily._finished)

    def test_绕道结束时公会仍到点则重新计时_不立刻再绕(self):
        clock = _Clock()
        controller = RuntimeController()
        controller.start()
        settings = replace(_settings(check_interval_minutes=600, check_every_games=0),
                           guild=GuildSettings(claim_tasks=True))
        daily = DailyTaskEngine(controller=controller, settings=settings, clock=clock)
        router = EngineRouter(team_engine=TeamWorkflowEngine(controller=controller),
                              daily_engine=daily, settings=settings, clock=clock,
                              coop_enabled=True)
        self.assertTrue(daily.guild_tasks_due())
        router._end_detour()
        self.assertFalse(daily.guild_tasks_due())

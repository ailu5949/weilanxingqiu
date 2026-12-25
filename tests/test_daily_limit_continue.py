# -*- coding: utf-8 -*-
"""每日合作局数满后不暂停，保留日常周期并在额度恢复后继续合作。"""
from pathlib import Path
import tempfile
import unittest

from wechat_helper.config import DailyTaskSettings, MineSettings, ClaimSettings, TeamMode
from wechat_helper.daily_progress import DailyProgress
from wechat_helper.daily_workflow import DailyTaskEngine
from wechat_helper.engine_router import EngineRouter
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import TeamWorkflowEngine, ACTION_ENTER_COOP_MODE, ACTION_BACK_ARROW
from wechat_helper.policy.mine_policy import MineBadge


class DailyLimitContinueTests(unittest.TestCase):
    def make(self, *, mode=TeamMode.MEMBER_JOIN, mine=True, claims=False, enabled=True):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.day = "2026-11-13"
        progress = DailyProgress(Path(self.tmp.name) / "count.json", limit=1, today=lambda: self.day)
        progress.record_completed()
        controller = RuntimeController()
        controller.start()
        settings = DailyTaskSettings(
            enabled=enabled, mine=MineSettings(auto_mine=mine, check_interval_minutes=30,
                check_every_games=5, auto_buy_compass=False, daily_buy_quantity=0, gem_floor=500),
            claims=ClaimSettings(arena_coin=claims, idle_reward=claims),
        )
        team = TeamWorkflowEngine(controller=controller, team_mode=mode, daily_progress=progress)
        self.time = 0.
        daily = DailyTaskEngine(controller=controller, settings=settings, clock=lambda: self.time)
        router = EngineRouter(
            team_engine=team, daily_engine=daily, settings=settings,
            coop_enabled=True, controller=controller, clock=lambda: self.time,
        )
        return router, team, daily, controller, progress

    def test_队长队员满额都退回日常而不继续开队(self):
        for mode in (TeamMode.CAPTAIN_RECRUIT, TeamMode.MEMBER_JOIN):
            router, team, daily, controller, _ = self.make(mode=mode)
            intent = router.step("COOP_IDLE", .95)
            self.assertIsNotNone(intent)
            self.assertEqual(ACTION_BACK_ARROW, intent.action)
            self.assertEqual((intent.state, intent.state_version), (router.current_state, router.state_version))
            intent = router.step("MAIN_CITY", .95, badge=MineBadge.ORE)
            self.assertIsNotNone(intent)
            self.assertNotEqual(ACTION_ENTER_COOP_MODE, intent.action)
            self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_只开竞技币和挂机奖励也会转入日常(self):
        router, _, daily, controller, _ = self.make(mine=False, claims=True)
        router.step("COOP_IDLE", .95)
        self.assertTrue(router._daily_only)
        self.assertIsNotNone(router.step("MAIN_CITY", .95))
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_满额时日常做完仍按间隔再次检查(self):
        router, _, daily, _, _ = self.make()
        router.step("COOP_IDLE", .95)
        daily._finished = True
        router._startup_round_pending = False
        router._last_check_at = self.time
        self.time += 31 * 60
        router.step("MAIN_CITY", .95, badge=MineBadge.ORE)
        self.assertFalse(daily.finished)
        self.assertTrue(router._daily_only)

    def test_没有日常也不能全局暂停或继续匹配(self):
        router, _, _, controller, _ = self.make(mine=False, claims=False, enabled=False)
        for state in ("COOP_IDLE", "RECRUIT_CHANNEL", "HOME", "MAIN_CITY"):
            self.assertIsNone(router.step(state, .95))
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_跨天自动恢复合作(self):
        router, _, _, controller, _ = self.make()
        router.step("COOP_IDLE", .95)
        self.day = "2026-11-14"
        intent = router.step("MAIN_CITY", .95)
        self.assertFalse(router._daily_only)
        self.assertEqual(ACTION_ENTER_COOP_MODE, intent.action)
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_接受邀请不能绕过额度_跨天后恢复(self):
        from unittest.mock import Mock
        router, _, _, controller, _ = self.make()
        invite = Mock()
        invite.step.return_value = None
        router._invite = invite
        router._accept_battle_invite = True
        router._play_as_captain = False
        router.step("MAIN_CITY", .95)
        invite.step.assert_not_called()
        self.day = "2026-11-14"
        router.step("MAIN_CITY", .95)
        invite.step.assert_called_once()
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_满额后启动首轮只做一次_不反复重置日常(self):
        from unittest.mock import patch
        router, _, daily, _, _ = self.make()
        router._startup_round_pending = True
        with patch.object(daily, "reset_round", wraps=daily.reset_round) as reset:
            router.step("COOP_IDLE", .95)
            daily._finished = True
            router.step("MAIN_CITY", .95)
            self.assertEqual(1, reset.call_count)
            self.assertFalse(router._startup_round_pending)

    def test_满额时已进入的战斗和结算照常完成(self):
        from wechat_helper.policy.battle_policy import BattleSnapshot
        router, _, _, controller, _ = self.make()
        battle = BattleSnapshot(hero_count=7, unlocked_slots=7, occupied_slots=7,
            can_afford_summon=False, can_afford_upgrade=True)
        intent = router.step("BATTLE", .95, battle=battle)
        self.assertEqual("强化按钮", intent.action)
        self.assertIsNotNone(router.step("FAILURE_RESULT", .95))
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_准备页满额退出到日常而不是挑战或暂停(self):
        for state in ("TEAM_READY", "MEMBER_WAITING", "RECRUIT_CHANNEL", "RECRUIT_DIFFICULTY_PICKER"):
            router, _, _, controller, _ = self.make()
            intent = router.step(state, .95)
            self.assertIsNotNone(intent)
            self.assertNotIn(intent.action, {"挑战按钮", "加入按钮", "队员准备"})
            self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_队长准备挑战到上限也不暂停(self):
        _, team, _, controller, _ = self.make(mode=TeamMode.CAPTAIN_RECRUIT)
        self.assertIsNone(team.step("TEAM_READY", .95))
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_直接使用队员引擎也不能越额抢队(self):
        _, team, _, controller, _ = self.make()
        self.assertIsNone(team.step("COOP_IDLE", .95))
        intent = team.step("RECRUIT_CHANNEL", .95)
        self.assertEqual(ACTION_BACK_ARROW, intent.action)
        self.assertIs(controller.state, RuntimeState.RUNNING)


if __name__ == "__main__":
    unittest.main()

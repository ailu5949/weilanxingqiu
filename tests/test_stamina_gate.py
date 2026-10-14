# -*- coding: utf-8 -*-
"""体力这道闸接进三条进副本的路：当队长、当队员、接受战斗邀请。

三条都消耗体力，都要过这道闸（使用者拍板 2026-08-07）。漏掉任何一条，
「体力不够就不打」都会从侧门漏掉；邀请那条尤其值得说——它限时，接了却因
体力不足进不去等于白点。

闸门位置选在**点下去要花体力之前那一下**：

    队长   TEAM_LOBBY_EMPTY  不开邀请窗（免得招来队友却打不了）
           TEAM_READY        不点挑战
    队员   COOP_IDLE         不进招募频道，停在待机页等（那里是绕道接缝）
           RECRUIT_CHANNEL   不点加入，退回待机页
    邀请   挂件 / 弹框        不去接

**没接体力计数器时一切照旧**——直接构造引擎的老测试与老调用方不该因此改行为。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import TeamMode
from wechat_helper.policy.stamina_policy import StaminaTracker
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import (
    ACTION_JOIN_TEAM,
    ACTION_OPEN_INVITE_LIST,
    ACTION_START_BATTLE,
    TeamWorkflowEngine,
)


class _Clock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def _tracker(points: int | None, clock=None) -> StaminaTracker:
    tracker = StaminaTracker(clock=clock or (lambda: 0.0))
    if points is not None:
        tracker.observe(points)
    return tracker


def _engine(*, stamina=None, team_mode=TeamMode.CAPTAIN_RECRUIT, clock=None, **kwargs):
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        clock=clock or _Clock(),
        team_mode=team_mode,
        min_confidence=0.88,
        stamina=stamina,
        **kwargs,
    ), controller


class 队长路线Tests(unittest.TestCase):
    def test_体力不够就不开邀请窗(self):
        """招来了队友却打不了，浪费的是别人的时间。"""
        engine, _ = _engine(stamina=_tracker(19))

        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIsNone(intent)

    def test_体力够就照常开(self):
        engine, _ = _engine(stamina=_tracker(20))

        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_OPEN_INVITE_LIST)

    def test_体力不够不暂停(self):
        """等体力是常态不是异常，暂停等于每次都要人工按 F8。"""
        engine, controller = _engine(stamina=_tracker(0))

        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_攒够了就自己接着打(self):
        from wechat_helper.policy.stamina_policy import RECOVER_SECONDS_PER_POINT

        clock = _Clock()
        engine, _ = _engine(stamina=_tracker(19, clock), clock=clock)
        self.assertIsNone(engine.step("TEAM_LOBBY_EMPTY", confidence=0.95))

        clock.advance(RECOVER_SECONDS_PER_POINT)

        self.assertIsNotNone(engine.step("TEAM_LOBBY_EMPTY", confidence=0.95))


class 没接计数器时一切照旧Tests(unittest.TestCase):
    def test_不传体力就不拦(self):
        engine, _ = _engine(stamina=None)

        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIsNotNone(intent)

    def test_一次都没读到过也不拦(self):
        engine, _ = _engine(stamina=_tracker(None))

        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIsNotNone(intent)


class 这一局领不领双倍在匹配那一刻定Tests(unittest.TestCase):
    """结算页读不到体力（实测 0/4），留到那时只能靠推算。

    使用者拍板：体力在 20~39 之间时**照常打**，只是这一局不领双倍
    ——20 点就能打一局，凭什么因为领不了双倍而整局放弃。
    """

    def _play_to_victory(self, points: int):
        engine, _ = _engine(stamina=_tracker(points), claim_double_reward=True)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)
        return engine

    def test_够四十就领(self):
        engine = self._play_to_victory(40)

        self.assertTrue(engine.session.double_reward_affordable)

    def test_只有二十几就跳过双倍_但照样打(self):
        engine = self._play_to_victory(25)

        self.assertFalse(engine.session.double_reward_affordable)

    def test_跳过双倍那一局仍然进得去(self):
        engine, _ = _engine(stamina=_tracker(25), claim_double_reward=True)

        intent = engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

        self.assertIsNotNone(intent, "20~39 这一段必须照常打")


class 队员路线Tests(unittest.TestCase):
    def test_体力不够就不点加入_退回待机页等(self):
        """实机 2026-10-13 夜里：体力用光后一整夜停在招募频道干等，日常任务一次都没做
        ——招募频道不是绕道的接缝。"""
        from wechat_helper.daily_workflow import ACTION_BACK_ARROW
        from wechat_helper.recruit_detector import RecruitSnapshot

        engine, _ = _engine(
            stamina=_tracker(19), team_mode=TeamMode.MEMBER_JOIN, difficulty_layers=("第10层",)
        )
        snapshot = RecruitSnapshot(picker_present=True, join_point=(100, 200))

        intent = engine.step("RECRUIT_CHANNEL", confidence=0.95, recruit=snapshot)

        self.assertEqual(ACTION_BACK_ARROW, intent.action, "也不该先去开难度弹框")

    def test_体力不够在待机页停着_不进招募频道(self):
        engine, controller = _engine(stamina=_tracker(19), team_mode=TeamMode.MEMBER_JOIN)

        self.assertIsNone(engine.step("COOP_IDLE", confidence=0.95))
        self.assertIs(controller.state, RuntimeState.RUNNING)

    def test_体力不够在聊天其他频道也退出来(self):
        from wechat_helper.daily_workflow import ACTION_BACK_ARROW

        engine, _ = _engine(stamina=_tracker(19), team_mode=TeamMode.MEMBER_JOIN)

        intent = engine.step("CHAT_OTHER_CHANNEL", confidence=0.95)

        self.assertEqual(ACTION_BACK_ARROW, intent.action)

    def test_体力恢复了待机页照常去抢队(self):
        from wechat_helper.policy.stamina_policy import RECOVER_SECONDS_PER_POINT
        from wechat_helper.team_workflow import ACTION_OPEN_CHAT

        clock = _Clock()
        engine, _ = _engine(stamina=_tracker(19, clock), clock=clock,
                            team_mode=TeamMode.MEMBER_JOIN)
        self.assertIsNone(engine.step("COOP_IDLE", confidence=0.95))

        clock.advance(RECOVER_SECONDS_PER_POINT)

        self.assertEqual(ACTION_OPEN_CHAT, engine.step("COOP_IDLE", confidence=0.95).action)

    def test_体力够就照常抢队(self):
        from wechat_helper.recruit_detector import RecruitSnapshot

        engine, _ = _engine(
            stamina=_tracker(20), team_mode=TeamMode.MEMBER_JOIN, difficulty_layers=()
        )
        snapshot = RecruitSnapshot(picker_present=False, join_point=(100, 200))

        intent = engine.step("RECRUIT_CHANNEL", confidence=0.95, recruit=snapshot)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_JOIN_TEAM)


class 开局当场记账Tests(unittest.TestCase):
    """队员进战斗后要过好几分钟才会再经过读得到体力的页面。

    中间还按旧读数判断的话，会以为还够、又去抢一局。
    """

    def test_进战斗就扣二十(self):
        tracker = _tracker(45)
        engine, _ = _engine(stamina=tracker)

        engine.step("BATTLE", confidence=0.95)

        self.assertEqual(tracker.verdict().points, 25)

    def test_同一局停留多帧只扣一次(self):
        tracker = _tracker(45)
        engine, _ = _engine(stamina=tracker)

        for _ in range(5):
            engine.step("BATTLE", confidence=0.95)

        self.assertEqual(tracker.verdict().points, 25)

    def test_一局之内来回进出战斗页也只扣一次(self):
        """**这是实机 2026-08-10 那次的病根。**

        一局里的页面本来就在 `BATTLE ↔ 强化选卡 ↔ 宝箱` 之间来回走，每一次
        **回到**战斗页 `state != self._current_state` 都成立。只防「同一页的
        连续帧」是不够的：一局强化十几次，就按十几局扣，实测把真实的百来点
        体力一路夹到 0，程序从此判定「体力不够」，而恢复只有每 6 分钟 1 点
        ——人补满了体力也没用，下一局照样再夹一次。
        """
        tracker = _tracker(200)
        engine, _ = _engine(stamina=tracker)

        engine.step("BATTLE", confidence=0.95)
        for _ in range(6):
            engine.step("UPGRADE_SELECTION", confidence=0.95)
            engine.step("BATTLE", confidence=0.95)
            engine.step("BOSS_CHEST", confidence=0.95)
            engine.step("BATTLE", confidence=0.95)

        self.assertEqual(tracker.verdict().points, 180)

    def test_下一局重新扣(self):
        """一局只扣一次，但**下一局要重新扣**——不然这道账从第二局起就停了。

        新一局的判据用「离开结算段落」那一刻的 `reset_session`，与
        「本局已发过招募」那些幂等标记同一个信号。
        """
        tracker = _tracker(200)
        engine, _ = _engine(stamina=tracker)

        engine.step("BATTLE", confidence=0.95)
        engine.step("VICTORY_RESULT", confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)
        engine.step("BATTLE", confidence=0.95)

        self.assertEqual(tracker.verdict().points, 160)

    def test_领了双倍再扣二十(self):
        from wechat_helper.team_workflow import ACTION_CLAIM_DOUBLE_REWARD

        tracker = _tracker(45)
        engine, _ = _engine(stamina=tracker, claim_double_reward=True)
        engine.step("BATTLE", confidence=0.95)
        intent = engine._make_intent(ACTION_CLAIM_DOUBLE_REWARD, "VICTORY_RESULT", 0.95)

        engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(tracker.verdict().points, 5)


class 结算页跟着匹配时的结论走Tests(unittest.TestCase):
    """体力不够领双倍时跳过它，但**副本照打**——这是使用者拍板的那一条。"""

    def _victory_intent(self, points: int):
        from wechat_helper.policy.result_policy import ResultSnapshot

        engine, _ = _engine(stamina=_tracker(points), claim_double_reward=True)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)   # 这一刻定下这一局的打算
        snapshot = ResultSnapshot(double_reward_point=(174, 1049), back_point=(435, 1048))
        return engine.step("VICTORY_RESULT", confidence=0.95, result=snapshot)

    def test_够四十就去领双倍(self):
        from wechat_helper.team_workflow import ACTION_CLAIM_DOUBLE_REWARD

        self.assertEqual(self._victory_intent(40).action, ACTION_CLAIM_DOUBLE_REWARD)

    def test_只有二十几就直接返回(self):
        from wechat_helper.team_workflow import ACTION_RETURN_TO_LOBBY

        self.assertEqual(self._victory_intent(25).action, ACTION_RETURN_TO_LOBBY)

    def test_没接计数器时照旧领(self):
        from wechat_helper.team_workflow import ACTION_CLAIM_DOUBLE_REWARD
        from wechat_helper.policy.result_policy import ResultSnapshot

        engine, _ = _engine(stamina=None, claim_double_reward=True)
        snapshot = ResultSnapshot(double_reward_point=(174, 1049), back_point=(435, 1048))

        intent = engine.step("VICTORY_RESULT", confidence=0.95, result=snapshot)

        self.assertEqual(intent.action, ACTION_CLAIM_DOUBLE_REWARD)


if __name__ == "__main__":
    unittest.main()


class 邀请那条路也要过闸Tests(unittest.TestCase):
    """三条进副本的路一起管（使用者拍板）。

    漏掉邀请这条的话，「体力不够就不打」会从侧门漏掉；而且邀请**限时**，
    接了却因体力不足进不去等于白点。判据与「今日局数已满」一模一样——
    那一条早就在这里了，体力只是同类的第二条。
    """

    def _engine(self, points):
        from wechat_helper.invite_workflow import InviteEngine

        return InviteEngine(clock=lambda: 0.0, stamina=_tracker(points))

    def _snapshot(self):
        from wechat_helper.invite_detector import InviteSnapshot

        return InviteSnapshot(widget_present=True, widget_point=(500, 500))

    def test_体力不够就不去接(self):
        intent = self._engine(19).step(
            "COOP_IDLE", confidence=0.95, snapshot=self._snapshot()
        )

        self.assertIsNone(intent)

    def test_体力够就照常接(self):
        intent = self._engine(20).step(
            "COOP_IDLE", confidence=0.95, snapshot=self._snapshot()
        )

        self.assertIsNotNone(intent)

    def test_没接计数器时照旧(self):
        from wechat_helper.invite_workflow import InviteEngine

        intent = InviteEngine(clock=lambda: 0.0).step(
            "COOP_IDLE", confidence=0.95, snapshot=self._snapshot()
        )

        self.assertIsNotNone(intent)


class 等体力时日常任务照常按间隔做Tests(unittest.TestCase):
    """使用者 2026-10-14：开着合作模式、体力用光后，一直在合作页面等，日常任务
    （竞技币、挖矿）不按设定的间隔去做。等体力不是在匹配或战斗中，不该一直等。"""

    def test_队员等体力停在待机页_到点就绕道去做日常(self):
        from wechat_helper.daily_workflow import ACTION_BACK_ARROW, DAILY_STATES
        from wechat_helper.engine_router import EngineRouter
        from tests.test_orphan_state import _假引擎, _设置

        clock = _Clock()
        engine, controller = _engine(stamina=_tracker(0, clock), clock=clock,
                                     team_mode=TeamMode.MEMBER_JOIN)
        router = EngineRouter(
            team_engine=engine,
            daily_engine=_假引擎("日常", DAILY_STATES),
            settings=_设置(enabled=True),
            coop_enabled=True,
            clock=clock,
            controller=controller,
        )
        # 从招募频道退回待机页，停着等。
        self.assertEqual(ACTION_BACK_ARROW, router.step("RECRUIT_CHANNEL", 0.95).action)
        self.assertIsNone(router.step("COOP_IDLE", 0.95))
        self.assertFalse(router.detouring)

        clock.advance(31 * 60)  # 过了「检查间隔分钟」30

        intent = router.step("COOP_IDLE", 0.95)
        self.assertEqual(ACTION_BACK_ARROW, intent.action)
        self.assertTrue(router.detouring, "体力不够在待机页等着时，到点就该去做日常")

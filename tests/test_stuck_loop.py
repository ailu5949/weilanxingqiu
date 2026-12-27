# -*- coding: utf-8 -*-
"""同一页连点、画面不变 —— router 统一兜底（使用者 2026-10-13）。

2.10.18 的雇佣弹框卡死暴露出：各条支线的点击上限各写各的、覆盖不全。使用者原话
「识别不出的时候要有容错机制」「很多功能都是如此」。所以在 router 这一层加一道
**不依赖各支线自己记得写上限**的保险：

- 同一个认得出的页面上，`STUCK_WINDOW_SECONDS` 内**真正点出去**
  `STUCK_CLICKS` 下（任何动作都算——卡死常常是两颗按钮来回点），就判卡住；
- 判卡住后 router 自己先点「未知页边缘空白」，再点这一页登记的退法（没有就左下
  返回箭头），这两下**不回填**给任何引擎；
- 同一页救了 `MAX_STUCK_RESCUES` 轮还在原地，才 `pause_stuck_loop`；
- 战斗那一族、竞技场战斗、登录页、等队友那两页、认不出的页面不管；拖动不算点；
  门控拒绝不算点。
"""
from __future__ import annotations

import unittest

from wechat_helper import engine_router as er
from wechat_helper.actions import ACTION_UNKNOWN_EDGE_BLANK, ActionIntent, ActionKind, ActionOutcome
from wechat_helper.daily_workflow import ACTION_BACK_ARROW, DAILY_STATES
from wechat_helper.engine_router import EngineRouter
from wechat_helper.misc_workflow import MISC_STATES
from wechat_helper.pause_reasons import PAUSE_REASONS
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import TEAM_STATES

from tests.test_orphan_state import _假引擎, _设置


class _钟:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _路由():
    controller = RuntimeController()
    controller.start()
    钟 = _钟()
    team = _假引擎("队伍", TEAM_STATES)
    daily = _假引擎("日常", DAILY_STATES)
    router = EngineRouter(
        team_engine=team,
        daily_engine=daily,
        misc_engine=_假引擎("杂项", MISC_STATES),
        settings=_设置(enabled=False),
        coop_enabled=True,
        clock=钟,
        controller=controller,
    )
    return router, team, 钟, controller


def _连点(router, 钟, state, 次数, *, 间隔=1.0, kind=ActionKind.CLICK,
         outcome=ActionOutcome.EXECUTED):
    """每一帧让引擎出一下，并按给定结果回填。返回最后一帧 router 交出的意图。"""
    last = None
    for _ in range(次数):
        钟.t += 间隔
        intent = router.step(state, 0.95)
        last = intent
        if intent is None:
            continue
        if kind is not ActionKind.CLICK:
            intent = ActionIntent(
                action=intent.action, kind=kind, state=intent.state,
                state_version=intent.state_version, confidence=intent.confidence,
                reason=intent.reason,
            )
        router.notify_result(intent, outcome)
    return last


class 同一页连点要换路Tests(unittest.TestCase):
    def test_连点满上限后先点空白处再点退路且不回填给引擎(self):
        router, team, 钟, controller = _路由()
        _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS)
        回填数 = len(team.回填)

        钟.t += 1
        第一下 = router.step("COOP_IDLE", 0.95)
        self.assertEqual(ACTION_UNKNOWN_EDGE_BLANK, 第一下.action)
        self.assertEqual(("COOP_IDLE", 第一下.state_version),
                         (router.current_state, router.state_version))
        router.notify_result(第一下, ActionOutcome.EXECUTED)

        钟.t += 1
        第二下 = router.step("COOP_IDLE", 0.95)
        self.assertEqual(ACTION_BACK_ARROW, 第二下.action)
        router.notify_result(第二下, ActionOutcome.EXECUTED)

        self.assertEqual(回填数, len(team.回填), "router 自己的那两下不许回填给引擎")
        钟.t += 1
        self.assertEqual("队伍的动作", router.step("COOP_IDLE", 0.95).action,
                         "两下救完交回引擎")
        self.assertEqual("start", controller.last_action)

    def test_有登记退法的页面用它自己的退法(self):
        # 国王页的左下角是底栏「商城」，盲点返回箭头会走进商城。
        self.assertEqual(er._ESCAPE_ACTIONS["KING_VIEW"], er._stuck_exit_action("KING_VIEW"))
        self.assertEqual(ACTION_BACK_ARROW, er._stuck_exit_action("NO_SUCH_PAGE"))

    def test_点得慢不算卡住(self):
        router, _, 钟, _ = _路由()
        _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS + 10,
              间隔=er.STUCK_WINDOW_SECONDS / (er.STUCK_CLICKS - 5))
        钟.t += 1
        self.assertEqual("队伍的动作", router.step("COOP_IDLE", 0.95).action)

    def test_拖动与门控拒绝都不算点(self):
        router, _, 钟, _ = _路由()
        _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS, kind=ActionKind.DRAG)
        _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS,
              outcome=ActionOutcome.REJECTED_COOLDOWN)
        钟.t += 1
        self.assertEqual("队伍的动作", router.step("COOP_IDLE", 0.95).action)

    def test_没登记坐标一直被拒也要换路(self):
        """这一下永远点不出去，与「点了没反应」一样要有出路。"""
        router, _, 钟, _ = _路由()
        _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS,
              outcome=ActionOutcome.REJECTED_UNREGISTERED_ACTION)
        钟.t += 1
        self.assertEqual(ACTION_UNKNOWN_EDGE_BLANK, router.step("COOP_IDLE", 0.95).action)

    def test_战斗与等队友的页面不管(self):
        for 页 in ("BATTLE", "BOSS_CHEST", "TEAM_READY", "MEMBER_WAITING"):
            with self.subTest(页=页):
                router, _, 钟, _ = _路由()
                _连点(router, 钟, 页, er.STUCK_CLICKS * 2)
                钟.t += 1
                self.assertEqual("队伍的动作", router.step(页, 0.95).action)

    def test_离开那一页救援作废(self):
        router, _, 钟, _ = _路由()
        _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS)
        钟.t += 1
        self.assertEqual("队伍的动作", router.step("TEAM_LOBBY_EMPTY", 0.95).action)
        钟.t += 1
        self.assertEqual("队伍的动作", router.step("COOP_IDLE", 0.95).action)

    def test_两颗按钮来回点也算同一页卡住(self):
        """雇佣弹框那次正是「选白银 ↔ 一键雇佣」来回点，只数同一个动作会漏。"""
        router, _, 钟, _ = _路由()
        for i in range(er.STUCK_CLICKS):
            钟.t += 1
            intent = router.step("COOP_IDLE", 0.95)
            if i % 2:
                intent = ActionIntent(
                    action="另一颗", kind=ActionKind.CLICK, state=intent.state,
                    state_version=intent.state_version, confidence=intent.confidence,
                    reason="",
                )
            router.notify_result(intent, ActionOutcome.EXECUTED)
        钟.t += 1
        self.assertEqual(ACTION_UNKNOWN_EDGE_BLANK, router.step("COOP_IDLE", 0.95).action)

    def test_救满几轮仍在原地才暂停(self):
        router, _, 钟, controller = _路由()
        for 轮 in range(er.MAX_STUCK_RESCUES):
            _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS)
            for _ in range(2):
                钟.t += 1
                救 = router.step("COOP_IDLE", 0.95)
                self.assertNotEqual("队伍的动作", 救.action, f"第 {轮 + 1} 轮应当先救")
                router.notify_result(救, ActionOutcome.EXECUTED)
            self.assertEqual("start", controller.last_action)
        _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS)
        self.assertEqual("pause_stuck_loop", controller.last_action)

    def test_隔得久的救援轮次重新算(self):
        router, _, 钟, controller = _路由()
        for _ in range(er.MAX_STUCK_RESCUES + 2):
            _连点(router, 钟, "COOP_IDLE", er.STUCK_CLICKS)
            for _ in range(2):
                钟.t += 1
                router.notify_result(router.step("COOP_IDLE", 0.95), ActionOutcome.EXECUTED)
            钟.t += er.STUCK_RESCUE_RESET_SECONDS + 1
        self.assertEqual("start", controller.last_action)

    def test_暂停原因有中文说明(self):
        self.assertIn("pause_stuck_loop", PAUSE_REASONS)


if __name__ == "__main__":
    unittest.main()

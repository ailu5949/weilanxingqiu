# -*- coding: utf-8 -*-
"""「购买周卡后可使用双倍奖励」弹框：点「取消」，本次运行不再点双倍。

实机 2026-12-31 13:21:38 点了结算页「双倍奖励」，弹出的不是双倍券确认框而是
这一张；没有页面签名，13:22 `pause_unknown_state`。**它的「确认」可能走到付费，
绝不能点。** 只有这一张取材，没有留出集。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper import engine_router, frame_profile
from wechat_helper.config import TeamMode
from wechat_helper.policy.result_policy import ResultSnapshot
from wechat_helper.actions import ActionOutcome
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_CANCEL_WEEKLY_CARD,
    ACTION_CLAIM_DOUBLE_REWARD,
    ACTION_CONFIRM_DOUBLE_REWARD,
    ACTION_RETURN_TO_LOBBY,
    FINISH_IN_PLACE_STATES,
    MEMBER_IN_TEAM_STATES,
    TeamWorkflowEngine,
)
from wechat_helper.workflow import build_page_recognizer

_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"
_SHOT = _ROOT / "周卡提示_购买周卡后可使用双倍.png"
_STATE = "DOUBLE_REWARD_WEEKLY_CARD"


def _frame() -> Image.Image:
    return Image.open(_SHOT).convert("RGB")


class 认页面Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.分类器, cls.签名 = build_page_recognizer()

    def test_认成周卡提示(self):
        self.assertEqual(self.分类器.classify(_frame()).state, _STATE)

    def test_九比十六补白边之后也认得出(self):
        帧 = _frame()
        裁 = 帧.crop((0, 47, 帧.width, 帧.height))
        补 = frame_profile.normalize_916(裁).resize((598, 1116), Image.LANCZOS)

        self.assertEqual(self.分类器.classify(补).state, _STATE)

    def test_真的双倍券确认框不受影响(self):
        for name in ("双倍1.png", "双倍2_598x1116.png"):
            帧 = Image.open(_ROOT / name).convert("RGB").resize((598, 1116), Image.LANCZOS)
            self.assertEqual(self.分类器.classify(帧).state, "DOUBLE_REWARD_CONFIRM", name)

    def test_别的截图都不会判成它(self):
        误 = [
            p.name for p in sorted(_ROOT.rglob("*.png"))
            if p != _SHOT
            and self.分类器.classify(Image.open(p).convert("RGB")).state == _STATE
        ]
        self.assertEqual(误, [])


def _engine(mode=TeamMode.CAPTAIN_RECRUIT):
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller, clock=lambda: 0.0, team_mode=mode,
        claim_double_reward=True, min_confidence=0.88,
    )


_有按钮 = ResultSnapshot(double_reward_point=(150, 1050), back_point=(430, 1045))


class 引擎Tests(unittest.TestCase):
    def test_两条路线都点取消(self):
        for mode in (TeamMode.CAPTAIN_RECRUIT, TeamMode.MEMBER_JOIN):
            intent = _engine(mode).step(_STATE, confidence=0.95)
            self.assertEqual(intent.action, ACTION_CANCEL_WEEKLY_CARD, mode)
            self.assertNotEqual(intent.action, ACTION_CONFIRM_DOUBLE_REWARD)

    def test_关掉之后照常返回(self):
        engine = _engine()
        claim = engine.step("VICTORY_RESULT", confidence=0.95, result=_有按钮)
        # 点赞不在这张快照里，第一下就是双倍。
        self.assertEqual(claim.action, ACTION_CLAIM_DOUBLE_REWARD)
        engine.notify_result(claim, ActionOutcome.EXECUTED)
        engine.step(_STATE, confidence=0.95)

        intent = engine.step("VICTORY_RESULT", confidence=0.95, result=_有按钮)

        self.assertEqual(intent.action, ACTION_RETURN_TO_LOBBY)

    def test_下一局也不再点双倍(self):
        engine = _engine()
        engine.step(_STATE, confidence=0.95)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)
        engine.step("BATTLE", confidence=0.95)

        intent = engine.step("VICTORY_RESULT", confidence=0.95, result=_有按钮)

        self.assertEqual(intent.action, ACTION_RETURN_TO_LOBBY)

    def test_还算在同一局里(self):
        self.assertIn(_STATE, FINISH_IN_PLACE_STATES)
        self.assertIn(_STATE, MEMBER_IN_TEAM_STATES)

        class 记账本:
            completed = 0
            reached_limit = False

            def record_completed(self):
                self.completed += 1

            def describe(self):
                return ""

        controller = RuntimeController()
        controller.start()
        本 = 记账本()
        engine = TeamWorkflowEngine(
            controller=controller, clock=lambda: 0.0, daily_progress=本,
            claim_double_reward=True, min_confidence=0.88,
        )
        for state in ("VICTORY_RESULT", _STATE, "VICTORY_RESULT", "TEAM_LOBBY_EMPTY"):
            engine.step(state, confidence=0.95, result=ResultSnapshot())

        self.assertEqual(本.completed, 1)


class 坐标Tests(unittest.TestCase):
    def test_落点在取消按钮上_离确认很远(self):
        x, y, w, h = _区域(ACTION_CANCEL_WEEKLY_CARD)
        cx, cy = (x + w / 2) * 598, (y + h / 2) * 1116

        self.assertTrue(80 < cx < 267 and 611 < cy < 679, (cx, cy))

    def test_router_不会对它盲点别处(self):
        self.assertNotIn(_STATE, engine_router._ESCAPE_ACTIONS)


def _区域(name):
    import json

    path = Path(__file__).resolve().parents[1] / "config" / "regions.json"
    return json.loads(path.read_text(encoding="utf-8"))[name]


if __name__ == "__main__":
    unittest.main()

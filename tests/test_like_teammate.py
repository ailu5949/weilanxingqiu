# -*- coding: utf-8 -*-
"""结算页给队友点赞（合作、保卫宠物）：点一下，等 3 秒再返回。"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import TeamMode
from wechat_helper.policy.result_policy import ResultSnapshot
from wechat_helper.result_detector import ResultDetector
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_LIKE_TEAMMATE,
    ACTION_RETURN_TO_LOBBY,
    LIKE_SETTLE_SECONDS,
    TeamWorkflowEngine,
)

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图"


class _Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


def _engine(clock, mode=TeamMode.MEMBER_JOIN, **kw) -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(controller=controller, clock=clock, team_mode=mode,
                              min_confidence=0.6, **kw)


class 识别Tests(unittest.TestCase):
    def test_合作与保卫宠物结算页都找得到大拇指(self) -> None:
        detector = ResultDetector()
        for name, expected in (
            ("Windows图9_胜利结算.png", (531, 465)),
            ("34766dd208cdc05439fc99399ed2298b.png", (601, 517)),
        ):
            with self.subTest(name):
                frame = Image.open(_SHOTS / name).convert("RGB")
                point = detector.detect(frame).like_point
                self.assertIsNotNone(point)
                self.assertLessEqual(abs(point[0] - expected[0]), 4)
                self.assertLessEqual(abs(point[1] - expected[1]), 4)

    def test_非结算页读不出(self) -> None:
        for name in ("彩虹2层当队员已准备.png", "加入队伍后.png"):
            frame = Image.open(_SHOTS / "组队当队员" / name).convert("RGB")
            self.assertIsNone(ResultDetector().detect(frame).like_point)


class 流程Tests(unittest.TestCase):
    def _run(self, state: str, mode: TeamMode) -> None:
        clock = _Clock()
        engine = _engine(clock, mode)
        snap = ResultSnapshot(back_point=(400, 1000), like_point=(531, 465))
        first = engine.step(state, 0.95, result=snap)
        self.assertEqual(ACTION_LIKE_TEAMMATE, first.action)
        self.assertEqual((531, 465), first.point)
        # 门控拒绝：没点出去，下一帧还要点
        engine.notify_result(first, ActionOutcome.REJECTED_COOLDOWN)
        again = engine.step(state, 0.95, result=snap)
        self.assertEqual(ACTION_LIKE_TEAMMATE, again.action)
        engine.notify_result(again, ActionOutcome.EXECUTED)
        clock.now += LIKE_SETTLE_SECONDS - 1
        self.assertIsNone(engine.step(state, 0.95, result=snap))
        clock.now += 2
        back = engine.step(state, 0.95, result=snap)
        self.assertEqual(ACTION_RETURN_TO_LOBBY, back.action)

    def test_队员胜利页(self) -> None:
        self._run("VICTORY_RESULT", TeamMode.MEMBER_JOIN)

    def test_队长胜利页(self) -> None:
        self._run("VICTORY_RESULT", TeamMode.CAPTAIN_RECRUIT)

    def test_失败页同样点赞后再返回(self) -> None:
        self._run("FAILURE_RESULT", TeamMode.MEMBER_JOIN)

    def test_没有大拇指就直接返回(self) -> None:
        engine = _engine(_Clock())
        back = engine.step("VICTORY_RESULT", 0.95, result=ResultSnapshot(back_point=(400, 1000)))
        self.assertEqual(ACTION_RETURN_TO_LOBBY, back.action)

    def test_可以关掉(self) -> None:
        engine = _engine(_Clock(), like_teammate=False)
        snap = ResultSnapshot(back_point=(400, 1000), like_point=(531, 465))
        self.assertEqual(ACTION_RETURN_TO_LOBBY, engine.step("VICTORY_RESULT", 0.95, result=snap).action)


if __name__ == "__main__":
    unittest.main()

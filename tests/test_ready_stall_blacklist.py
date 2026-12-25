# -*- coding: utf-8 -*-
"""队员准备好后队长 30 秒不开战：退队，并 10 分钟内不再进这支队伍（队伍黑名单）。

没有中文 OCR，「这支队伍」用招募列表里那一行名字区域的灰度指纹认。
聊天发问号那一半没做（缺聊天窗截图），见 CLAUDE.md。
"""
from __future__ import annotations

import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import TeamMode
from wechat_helper.policy.member_policy import (
    JoinCandidate,
    MemberWaitingSnapshot,
    ReadyButton,
    RecruitSnapshot,
)
from wechat_helper.recruit_detector import RecruitDetector
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_blacklist import TeamBlacklist, name_crop
from wechat_helper.team_workflow import (
    ACTION_JOIN_TEAM,
    ACTION_LEAVE_TEAM,
    READY_STALL_SECONDS,
    TeamWorkflowEngine,
)

_ROOT = Path(__file__).resolve().parents[1]
_FRAME = _ROOT / "用户游戏截图" / "组队当队员" / "聊天窗_招募频道.png"


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _engine(clock) -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        clock=clock,
        team_mode=TeamMode.MEMBER_JOIN,
        min_confidence=0.6,
        difficulty_layers=(),
    )


def _waiting(button: ReadyButton) -> MemberWaitingSnapshot:
    return MemberWaitingSnapshot(button=button, button_point=(280, 940))


class 指纹Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.frame = Image.open(_FRAME).convert("RGB")
        cls.snapshot = RecruitDetector.build().detect(cls.frame)

    def test_列表里每个完整的加入都带名字指纹(self) -> None:
        cands = self.snapshot.join_candidates
        self.assertGreaterEqual(len(cands), 2)
        self.assertEqual(cands[0].point, self.snapshot.join_point)
        self.assertEqual(self.snapshot.join_point, RecruitDetector.build()._join_point(self.frame))  # noqa: SLF001
        # 从下往上
        ys = [c.point[1] for c in cands]
        self.assertEqual(sorted(ys, reverse=True), ys)
        for c in cands:
            self.assertIsNotNone(c.name_crop)

    def test_同一行对得上_别的行对不上(self) -> None:
        cands = self.snapshot.join_candidates
        黑 = TeamBlacklist(clock=_Clock(), seconds=600)
        self.assertTrue(黑.add(cands[0].name_crop))
        self.assertTrue(黑.contains(cands[0].name_crop))
        for other in cands[1:]:
            self.assertFalse(黑.contains(other.name_crop))

    def test_列表滚动几像素同一行仍对得上(self) -> None:
        cands = self.snapshot.join_candidates
        黑 = TeamBlacklist(clock=_Clock(), seconds=600)
        黑.add(cands[1].name_crop)
        x, y = cands[1].point
        for dy in (-3, 3):
            shifted = name_crop(self.frame, (x, y + dy))
            self.assertTrue(黑.contains(shifted), msg=f"偏移 {dy}")

    def test_到期失效(self) -> None:
        clock = _Clock()
        黑 = TeamBlacklist(clock=clock, seconds=600)
        crop = self.snapshot.join_candidates[0].name_crop
        黑.add(crop)
        clock.now += 599
        self.assertTrue(黑.contains(crop))
        clock.now += 2
        self.assertFalse(黑.contains(crop))

    def test_空白取不到指纹_不会进黑名单(self) -> None:
        blank = Image.new("RGB", (561, 1040), (240, 235, 220))
        self.assertIsNone(name_crop(blank, (340, 600)))
        黑 = TeamBlacklist(clock=_Clock())
        self.assertFalse(黑.add(None))
        self.assertFalse(黑.contains(None))


class 超时退队Tests(unittest.TestCase):
    def test_已准备后30秒没开战就退队(self) -> None:
        clock = _Clock()
        engine = _engine(clock)
        snap = _waiting(ReadyButton.CANCEL_READY)
        self.assertIsNone(engine.step("MEMBER_WAITING", 0.95, member_waiting=snap))
        clock.now += READY_STALL_SECONDS - 1
        self.assertIsNone(engine.step("MEMBER_WAITING", 0.95, member_waiting=snap))
        clock.now += 2
        intent = engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        self.assertEqual(ACTION_LEAVE_TEAM, intent.action)

    def test_非彩虹层的等待队长同样计时(self) -> None:
        clock = _Clock()
        engine = _engine(clock)
        snap = _waiting(ReadyButton.WAITING_CAPTAIN)
        engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        clock.now += READY_STALL_SECONDS + 1
        intent = engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        self.assertEqual(ACTION_LEAVE_TEAM, intent.action)

    def test_还没准备时不计时(self) -> None:
        clock = _Clock()
        engine = _engine(clock)
        snap = _waiting(ReadyButton.READY)
        engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        clock.now += 300
        intent = engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        self.assertNotEqual(ACTION_LEAVE_TEAM, getattr(intent, "action", None))

    def test_队长开战了就不退(self) -> None:
        clock = _Clock()
        engine = _engine(clock)
        snap = _waiting(ReadyButton.CANCEL_READY)
        engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        clock.now += 20
        engine.step("BATTLE", 0.95)
        clock.now += 20
        engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)  # 下一次等待重新起算
        clock.now += 20
        self.assertIsNone(engine.step("MEMBER_WAITING", 0.95, member_waiting=snap))

    def test_认不出按钮不起算也不清零(self) -> None:
        clock = _Clock()
        engine = _engine(clock)
        snap = _waiting(ReadyButton.CANCEL_READY)
        engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        clock.now += 20
        engine.step("MEMBER_WAITING", 0.95, member_waiting=MemberWaitingSnapshot())
        clock.now += 15
        intent = engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        self.assertEqual(ACTION_LEAVE_TEAM, intent.action)


class 黑名单流程Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        frame = Image.open(_FRAME).convert("RGB")
        cls.candidates = RecruitDetector.build().detect(frame).join_candidates

    def _recruit(self) -> RecruitSnapshot:
        c = self.candidates
        return RecruitSnapshot(
            picker_present=False, join_point=c[0].point, join_candidates=c
        )

    def test_退队拉黑后10分钟内跳过这一行再进_到期恢复(self) -> None:
        clock = _Clock()
        engine = _engine(clock)
        first = engine.step("RECRUIT_CHANNEL", 0.95, recruit=self._recruit())
        self.assertEqual(ACTION_JOIN_TEAM, first.action)
        self.assertEqual(self.candidates[0].point, first.point)
        engine.notify_result(first, ActionOutcome.EXECUTED)

        snap = _waiting(ReadyButton.CANCEL_READY)
        engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        clock.now += READY_STALL_SECONDS + 1
        leave = engine.step("MEMBER_WAITING", 0.95, member_waiting=snap)
        self.assertEqual(ACTION_LEAVE_TEAM, leave.action)
        engine.notify_result(leave, ActionOutcome.EXECUTED)

        clock.now += 5
        again = engine.step("RECRUIT_CHANNEL", 0.95, recruit=self._recruit())
        self.assertEqual(ACTION_JOIN_TEAM, again.action)
        self.assertEqual(self.candidates[1].point, again.point)  # 跳过了被拉黑的最底下那行

        clock.now += 600
        later = engine.step("RECRUIT_CHANNEL", 0.95, recruit=self._recruit())
        self.assertEqual(self.candidates[0].point, later.point)

    def test_列表里只剩黑名单队伍时不点(self) -> None:
        clock = _Clock()
        engine = _engine(clock)
        for c in self.candidates:
            engine._blacklist.add(c.name_crop)  # noqa: SLF001
        self.assertIsNone(engine.step("RECRUIT_CHANNEL", 0.95, recruit=self._recruit()))

    def test_没有候选的手搓快照仍按join_point点(self) -> None:
        engine = _engine(_Clock())
        snap = RecruitSnapshot(picker_present=False, join_point=(300, 700))
        intent = engine.step("RECRUIT_CHANNEL", 0.95, recruit=snap)
        self.assertEqual((300, 700), intent.point)


if __name__ == "__main__":
    unittest.main()

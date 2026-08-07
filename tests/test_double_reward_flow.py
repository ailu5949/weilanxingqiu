# -*- coding: utf-8 -*-
"""领双倍奖励的两页：确认弹框 →「已获得奖励」页 → 返回。

## 为什么会有这两页

点了结算页那颗「双倍奖励」之后并**不是**直接发奖：先弹一个「提示」框
（额外消耗 1 张队员双倍券，取消／确认），点确认才跳到「已获得奖励」那一屏，
那一屏底部还有一颗自己的「返回」。

这两页此前整个不在签名表里，于是实机 2026-08-07 04:55 是这样的：

    INFO 04:55:37 动作「双倍奖励按钮」结果：executed
    INFO 04:55:39 页面状态：UNKNOWN（置信度 0.000）
    WARN 04:55:59 已暂停：认不出当前页面（pause_unknown_state）

**开了双倍奖励就必然每局停一次**，与「彩虹层结算页认不出」是同一类：
识别缺一页，整条流水线断在那儿。

## 计数只能记一笔

原先「离开结算页」＝一局结束，而现在离开结算页只是走到确认框。如果按
状态逐个算，一局会被记成三笔（离开胜利页、离开确认框、离开奖励页），
`每天最多局数` 直接缩水成三分之一。所以判据改成「离开整个**结算段落**」，
另有一道 `_battle_counted` 防重复——页面切换途中蹦出一帧 UNKNOWN 是常态，
只靠「离开分组」拦不住那种。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.actions import ActionKind, ActionOutcome
from wechat_helper.config import TeamMode
from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.policy.result_policy import ResultSnapshot
from wechat_helper.result_detector import ResultDetector
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import (
    ACTION_CONFIRM_DOUBLE_REWARD,
    ACTION_RETURN_TO_LOBBY,
    TeamWorkflowEngine,
)
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_ROOT = Path("用户游戏截图")
#: 点了「双倍奖励」之后弹出的「提示」框。
_CONFIRM_SHOT = "双倍1.png"
#: 点了「确认」之后的「已获得奖励」页。
_CLAIMED_SHOT = "双倍2.png"


def _frame(name: str) -> Image.Image:
    with Image.open(_ROOT / name) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


def _classifier() -> AnchorPageClassifier:
    signatures = load_page_signatures()
    return AnchorPageClassifier(signatures, build_anchor_matcher(signatures))


class 双倍两页要认得出Tests(unittest.TestCase):
    """认不出的后果就是实机那次：点完双倍就 UNKNOWN，20 秒后暂停。"""

    def test_两张图各判成自己那一页(self):
        classifier = _classifier()

        for name, expected in (
            (_CONFIRM_SHOT, "DOUBLE_REWARD_CONFIRM"),
            (_CLAIMED_SHOT, "DOUBLE_REWARD_CLAIMED"),
        ):
            with self.subTest(截图=name):
                self.assertEqual(classifier.classify(_frame(name)).state, expected)

    def test_别的结算页不许被判成这两页(self):
        """三种结算版式都长着同一条金色横幅，认错就会去点不存在的「确认」。"""
        classifier = _classifier()
        others = (
            "Windows图9_胜利结算.png",
            "胜利结算_双倍奖励用完.png",
            "彩虹关卡胜利结算，需要先开宝箱.png",
            "战斗失败.png",
        )

        for name in others:
            with self.subTest(截图=name):
                self.assertNotIn(
                    classifier.classify(_frame(name)).state,
                    {"DOUBLE_REWARD_CONFIRM", "DOUBLE_REWARD_CLAIMED"},
                )


class 奖励页的返回点得中Tests(unittest.TestCase):
    """「返回」在这一页居中偏左，与版式 A 差将近半屏——照登记坐标点不中。"""

    def test_量出来的落点落在按钮里(self):
        frame = _frame(_CLAIMED_SHOT)

        point = ResultDetector().detect(frame).back_point

        self.assertIsNotNone(point, "「返回」认不出来，这一页就没有出路了")
        # 按钮在 561×1040 上是 (204,948)~(365,1005)，换算到参考尺度。
        left, right = 204 / 561 * 598, 365 / 561 * 598
        top, bottom = 948 / 1040 * 1116, 1005 / 1040 * 1116
        self.assertTrue(
            left <= point[0] <= right and top <= point[1] <= bottom,
            f"落点 {point} 不在返回按钮 ({left:.0f},{top:.0f})~({right:.0f},{bottom:.0f}) 里",
        )


class 确认按钮点得中Tests(unittest.TestCase):
    """「确认」是固定坐标，而它左边并排就是「取消」——滑过去就是白跑一趟。

    这条证明不了游戏会接受这一下，只证明它落在「确认」上而不是「取消」上；
    真正的验收在实机（与 `MineEntryPointTests` 的定位一样）。
    """

    def test_登记坐标落在确认按钮上_且不在取消上(self):
        from wechat_helper.config import load_regions_config

        region = load_regions_config()["双倍确认按钮"]
        center = (region.x + region.width / 2, region.y + region.height / 2)

        # 561×1040 上量出来的：确认 (312,570)~(485,630)、取消 (73,570)~(250,630)。
        确认 = (312 / 561, 570 / 1040, 485 / 561, 630 / 1040)
        取消 = (73 / 561, 570 / 1040, 250 / 561, 630 / 1040)

        def 落在(box):
            l, t, r, b = box
            return l <= center[0] <= r and t <= center[1] <= b

        self.assertTrue(落在(确认), f"落点 {center} 不在「确认」按钮里")
        self.assertFalse(落在(取消), f"落点 {center} 落到「取消」上了")


class _记账本:
    """只数「记了几笔」的假计数器。"""

    def __init__(self) -> None:
        self.completed = 0

    def record_completed(self) -> None:
        self.completed += 1

    def describe(self) -> str:
        return f"{self.completed}/20"

    @property
    def reached_limit(self) -> bool:
        return False


class _时钟:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value

    def advance(self, delta: float) -> None:
        self.value += delta


def _engine(progress=None, clock=None):
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        clock=clock or _时钟(),
        team_mode=TeamMode.CAPTAIN_RECRUIT,
        claim_double_reward=True,
        daily_progress=progress,
        min_confidence=0.88,
    )


class 确认弹框要点确认Tests(unittest.TestCase):
    def test_产生点确认的意图(self):
        engine = _engine()

        intent = engine.step("DOUBLE_REWARD_CONFIRM", confidence=0.95)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_CONFIRM_DOUBLE_REWARD)


class 奖励页要点返回Tests(unittest.TestCase):
    def test_用量出来的坐标点返回(self):
        engine = _engine()
        snapshot = ResultSnapshot(back_point=(303, 1047))

        intent = engine.step("DOUBLE_REWARD_CLAIMED", confidence=0.95, result=snapshot)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_RETURN_TO_LOBBY)
        self.assertIs(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (303, 1047))


class 一局只记一笔Tests(unittest.TestCase):
    """三页走完只能记一笔，否则「每天最多局数」缩水成三分之一。"""

    def _走完一局(self, engine, 途经未知页: bool) -> None:
        路线 = ["VICTORY_RESULT", "DOUBLE_REWARD_CONFIRM", "DOUBLE_REWARD_CLAIMED"]
        for state in 路线:
            engine.step(state, confidence=0.95, result=ResultSnapshot())
            if 途经未知页:
                # 页面切换途中蹦一帧 UNKNOWN 是常态，实机日志里到处都是。
                engine.step("UNKNOWN", confidence=0.0)
        engine.step("TEAM_LOBBY_EMPTY", confidence=0.95)

    def test_一路顺畅时记一笔(self):
        progress = _记账本()
        engine = _engine(progress)

        self._走完一局(engine, 途经未知页=False)

        self.assertEqual(progress.completed, 1)

    def test_中间蹦出未知页也只记一笔(self):
        progress = _记账本()
        engine = _engine(progress, clock=_时钟())

        self._走完一局(engine, 途经未知页=True)

        self.assertEqual(progress.completed, 1)

    def test_下一局照样记得上(self):
        """防重复的标记必须在新一局开打时清掉，否则以后一笔都记不上。"""
        progress = _记账本()
        engine = _engine(progress)

        self._走完一局(engine, 途经未知页=False)
        engine.step("BATTLE", confidence=0.95)
        self._走完一局(engine, 途经未知页=False)

        self.assertEqual(progress.completed, 2)


class 领了双倍才走这两页Tests(unittest.TestCase):
    """没开双倍时结算页直接返回，这两页压根不该出现——但出现了也要走得出去。"""

    def test_没开双倍也认得出奖励页并返回(self):
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller,
            clock=_时钟(),
            team_mode=TeamMode.CAPTAIN_RECRUIT,
            claim_double_reward=False,
            min_confidence=0.88,
        )

        intent = engine.step("DOUBLE_REWARD_CLAIMED", confidence=0.95)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_RETURN_TO_LOBBY)


class 队员路线也要走这两页Tests(unittest.TestCase):
    """两条路线的结算段落完全一致，漏接队员那一支就是当队员时每局停一次。"""

    def test_队员在确认框上也点确认(self):
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller,
            clock=_时钟(),
            team_mode=TeamMode.MEMBER_JOIN,
            claim_double_reward=True,
            min_confidence=0.88,
        )

        intent = engine.step("DOUBLE_REWARD_CONFIRM", confidence=0.95)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_CONFIRM_DOUBLE_REWARD)


class 幂等标记Tests(unittest.TestCase):
    def test_确认按钮被拒时下一帧重试(self):
        engine = _engine()

        first = engine.step("DOUBLE_REWARD_CONFIRM", confidence=0.95)
        engine.notify_result(first, ActionOutcome.REJECTED_COOLDOWN)
        second = engine.step("DOUBLE_REWARD_CONFIRM", confidence=0.95)

        self.assertEqual(second.action, ACTION_CONFIRM_DOUBLE_REWARD)


if __name__ == "__main__":
    unittest.main()

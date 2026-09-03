# -*- coding: utf-8 -*-
"""合作待机页读不出体力**不算异常**——那一页有一条已知会盖住数字的横幅。

## 由来（实机 2026-08-24，打包版 1.2.0）

使用者停在**彩虹5层**的合作待机页，顶栏那个鸡腿数字被「本层波数 12波」那条
横幅整个盖住，于是每一轮都留一张「顶栏数字读不出」的现场帧并打一条 WARN。

**行为本身是对的**：读不出按「够用」处理（判错最多白点一次匹配，而判成「不够」
会让程序彻底不打副本），读数又由 `StaminaTracker` 跨页记着。坏的只是那条告警
——它把一个**有已知良性成因**的状况报成了需要人去查的异常。

## 为什么不是整页停读

仓库里那张 `Windows图2_合作模式待机.png` 在同一页上读得出 4820，有测试钉着。
横幅只在有「本层波数」的层上出现，整页停读会把没横幅时的读数一起丢掉——而那
是队长路线上「点下去要花体力」之前最早的一个读数点。

其余三页照旧留档：它们没有这条已知成因，读不出就是真的该查。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.runner import AutomationRunner
from wechat_helper.runtime import RuntimeController
from wechat_helper.workflow import PageDetectionResult


class _Tracker:
    def __init__(self, state: str) -> None:
        self.confirmed_state = state
        self.last_detection = PageDetectionResult(
            state=state, confidence=0.95, anchor_hits={}
        )

    def observe(self, frame, timestamp_ms: float) -> str:
        return self.confirmed_state


class _读不出的体力:
    def read(self, frame):
        return None


class _空识别器:
    def detect(self, frame):
        return None


class _Archive:
    def __init__(self) -> None:
        self.notes: list[tuple[str, str]] = []

    def note(self, kind, frame, detail) -> None:
        self.notes.append((kind, detail))

    def new_round(self) -> None:
        """每局每类只留一张，边界由 runner 在回大厅那一下调。这里不关心。"""

    def release(self, kind) -> None:
        """技能卡那一类的节流是「每次强化面板出现一张」，由 runner 在离开
        `UPGRADE_STATES` 那一下松闩（2026-08-28 加）。这里不关心，但**必须存在**
        ——替身缺一个方法，红的是一批与体力横幅毫无关系的用例。
        """


class _Engine:
    def __init__(self, state: str) -> None:
        self.current_state = state
        self.state_version = 1

    def step(self, state, confidence, *args, **kwargs):
        return None

    def notify_result(self, intent, outcome) -> None:  # pragma: no cover
        pass


class _体力:
    def observe(self, points) -> None:  # pragma: no cover
        pass


def _tick(state: str) -> _Archive:
    controller = RuntimeController()
    controller.start()
    archive = _Archive()
    runner = AutomationRunner(
        controller=controller,
        tracker=_Tracker(state),
        engine=_Engine(state),
        executor=None,
        stamina_detector=_读不出的体力(),
        # 这几页各自还会去问别的识别器；这里都给个「什么都没看见」的桩，
        # 免得测试在与体力无关的地方炸。
        detector=_空识别器(),
        member_waiting_detector=_空识别器(),
        result_detector=_空识别器(),
        stamina=_体力(),
        anomaly_archive=archive,
    )
    runner.tick(Image.new("RGB", (598, 1116), (10, 10, 10)), 1000.0)
    return archive


class 留档Tests(unittest.TestCase):
    def test_合作待机页读不出不留档(self):
        """已知成因：彩虹层那条「本层波数」横幅盖住了顶栏。"""
        self.assertEqual([], _tick("COOP_IDLE").notes)

    def test_别的页面读不出照样留档(self):
        """那三页没有这条已知成因，读不出就是真的该查——**别把这道口子开大**。"""
        for state in ("TEAM_LOBBY_EMPTY", "TEAM_READY", "MEMBER_WAITING"):
            with self.subTest(state=state):
                self.assertEqual(1, len(_tick(state).notes))


if __name__ == "__main__":
    unittest.main()

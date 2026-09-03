# -*- coding: utf-8 -*-
"""技能卡认不出：**每次面板出现留一张**，而不是每局一张、也不是每帧一张。

## 使用者的要求（2026-08-26）

「英雄识别问题每局截一次，技能卡识别每次发现就截。」英雄那一类本来就是每局一张，
所以这里只改技能卡。

## 为什么是「每次面板出现」而不是「每帧」

强化面板不是一闪而过：它停在屏幕上直到程序点掉某张卡。正常 1~2 帧，但点击被门控
挡下时（窗口失焦、冷却没到）能停十几帧，那会把**同一个面板**存成十几张几乎一样的
图。而按类滚动上限一满就删最旧的——**重复的会把真正不同的那些挤掉**，恰好毁掉这个
功能存在的意义（它就是为了「事后能看到当时那一帧」而建的）。

所以判据是「离开强化面板再回来」才算下一次：同一个面板停多少帧都只留一张。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.anomaly_archive import (
    MAX_PER_CATEGORY,
    AnomalyArchive,
    HERO,
    SKILL_CARD,
    STAR,
    TOP_BAR_NUMBER,
)


def _frame():
    return Image.new("RGB", (598, 1116), (10, 10, 10))


class 留档模块Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._root = Path(tempfile.mkdtemp())
        self._archive = AnomalyArchive(root=self._root)

    def test_同一次面板只留一张(self) -> None:
        first = self._archive.note(SKILL_CARD, _frame(), "第一帧")
        second = self._archive.note(SKILL_CARD, _frame(), "同一个面板的下一帧")

        self.assertIsNotNone(first)
        self.assertIsNone(second, "同一个面板停多少帧都只留一张")

    def test_松了闩就能再留(self) -> None:
        """`release()` 由调用方在**离开强化面板**那一刻给。"""
        self._archive.note(SKILL_CARD, _frame(), "上一个面板")
        self._archive.release(SKILL_CARD)

        self.assertIsNotNone(self._archive.note(SKILL_CARD, _frame(), "新的面板"))

    def test_松闩不影响别的类(self) -> None:
        """英雄那一类仍然是每局一张——松技能卡的闩不该把它一起松掉。"""
        self._archive.note(HERO, _frame(), "第一次")
        self._archive.release(SKILL_CARD)

        self.assertIsNone(self._archive.note(HERO, _frame(), "同一局的第二次"))

    def test_技能卡的滚动上限最大(self) -> None:
        """它是唯一「补一张图就能永久解决」的一类，样本值钱：每个新技能至少要两张
        （一张建模板、一张留出验证），而一局可能撞上好几个不同的新技能。"""
        self.assertGreater(MAX_PER_CATEGORY[SKILL_CARD], MAX_PER_CATEGORY[HERO])

    def test_已知常态那两类留得最少(self) -> None:
        """**星级与英雄那两类会永远顶着上限**：星级未知率实测约 12.5%、彩虹层格 0
        布景每局都触发，两者都是**已知且预期内**的现象，多留几十张现场帧没有价值，
        只会让 `cache/` 长期占着几十兆。留 10 张够看趋势。
        """
        for 类别 in (HERO, STAR):
            with self.subTest(类别=类别):
                self.assertLessEqual(MAX_PER_CATEGORY[类别], 10)

    def test_每一类都登记了上限(self) -> None:
        """漏登记的那一类会悄悄退回默认值，而默认值是按别的类定的。"""
        for 类别 in (SKILL_CARD, HERO, STAR, TOP_BAR_NUMBER):
            self.assertIn(类别, MAX_PER_CATEGORY)


class _Tracker:
    def __init__(self) -> None:
        self.confirmed_state = "UPGRADE_SELECTION"
        self.last_detection = None

    def observe(self, frame, timestamp_ms: float) -> str:
        from wechat_helper.workflow import PageDetectionResult

        self.last_detection = PageDetectionResult(
            state=self.confirmed_state, confidence=0.95, anchor_hits={}
        )
        return self.confirmed_state


class _一张都认不出:
    def detect(self, frame):
        return []


class _Engine:
    def __init__(self) -> None:
        self.current_state = "UPGRADE_SELECTION"
        self.state_version = 1

    def step(self, state, confidence, *args, **kwargs):
        return None

    def notify_result(self, intent, outcome) -> None:  # pragma: no cover
        pass


class 主循环里的粒度Tests(unittest.TestCase):
    """**这一层才是使用者真正看得见的行为**：模块那几条只说明闩能松，
    说明不了 runner 到底在什么时候松它。"""

    def setUp(self) -> None:
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        controller.start()
        self._tracker = _Tracker()
        self._root = Path(tempfile.mkdtemp())
        self._runner = AutomationRunner(
            controller=controller,
            tracker=self._tracker,
            detector=None,
            engine=_Engine(),
            executor=None,
            card_detector=_一张都认不出(),
            anomaly_archive=AnomalyArchive(root=self._root),
        )

    def _tick(self, state: str) -> None:
        self._tracker.confirmed_state = state
        self._runner.tick(_frame(), 1000.0)

    def _张数(self) -> int:
        return len(list((self._root / SKILL_CARD).glob("*.png")))

    def test_同一个面板停几帧只留一张(self) -> None:
        self._tick("UPGRADE_SELECTION")
        self._tick("UPGRADE_SELECTION")
        self._tick("UPGRADE_SELECTION")

        self.assertEqual(1, self._张数())

    def test_离开面板再回来就再留一张(self) -> None:
        """这就是「每次发现就截取」的实际含义。"""
        self._tick("UPGRADE_SELECTION")
        self._tick("BATTLE")
        self._tick("UPGRADE_SELECTION")

        self.assertEqual(2, self._张数())

    def test_满星面板算同一类(self) -> None:
        """两种强化面板（常规／满星）是同一件事，来回切不该各留一张。"""
        self._tick("UPGRADE_SELECTION")
        self._tick("UPGRADE_BONUS_SELECTION")

        self.assertEqual(1, self._张数())


class 显式上限Tests(unittest.TestCase):
    def test_传了就以传的为准(self) -> None:
        """**「设了没生效」是本项目反复吃亏的形态**（配置写了却被写死值盖掉那几次）。

        `MAX_PER_CATEGORY` 是**默认**，不是不可覆盖的规则：调用方显式传了数，
        就该按它来。这一条是加那张表时当场发现的——两条老测试立刻红了。
        """
        import tempfile
        from pathlib import Path as _P

        root = _P(tempfile.mkdtemp())
        archive = AnomalyArchive(root=root, max_per_category=1)
        for _ in range(3):
            archive.note(SKILL_CARD, _frame(), "x")
            archive.release(SKILL_CARD)

        self.assertEqual(1, len(list((root / SKILL_CARD).glob("*.png"))))


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""矿区底部那颗按钮的坐标也必须换算回实际客户区。

## 由来（实机 2026-08-24，打包版 1.2.0）

使用者的客户区是 **623x1166**（参考尺度的 1.04 倍），日志里连着六行
`动作「一键收矿」结果：executed`，而鼠标**落在按钮上方一点**、一次都没点中。

`runner._on_frame` 里，别的快照——招募、邀请、结算、兑换商店、队员等待页、洗炼
那几个——**全都**走了 `_scale_point`，唯独矿区那一行是
`mine = self._mine_detector.detect(frame)`，直接把参考尺度的坐标当客户区坐标用了。
按钮在 y≈1000 附近，1.04 倍的差就是**偏上约 45 像素**，正好落在按钮外沿上。

## 这是同一个 bug 的第三次发作

`_scale_result_points` 那段注释记的是第二次（彩虹层宝箱 `chest_point_left/right`
漏换算，每张留档拍到的都是没开的箱子）。三次的表现一模一样：**点击照常
`executed`**，旁边换算过的坐标又都点得中，所以看日志完全看不出来。

客户区正好等于参考尺度时 `_scale_point` 是恒等变换——这正是它能潜伏这么久的
原因：开发机与早先的实机都在 598x1116 附近。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.policy.mine_policy import MineAction, MineSnapshot
from wechat_helper.runner import AutomationRunner
from wechat_helper.runtime import RuntimeController
from wechat_helper.workflow import PageDetectionResult

_MINE_HOME = "MINE_HOME"
#: 参考尺度下的按钮位置——底栏正上方，与实机那颗气泡同一带。
_REFERENCE_POINT = (299, 1000)


class _Tracker:
    def __init__(self) -> None:
        self.confirmed_state = _MINE_HOME
        self.last_detection = PageDetectionResult(
            state=_MINE_HOME, confidence=0.95, anchor_hits={}
        )

    def observe(self, frame, timestamp_ms: float) -> str:
        return self.confirmed_state


class _MineDetector:
    def detect(self, frame):
        return MineSnapshot(button=MineAction.COLLECT, button_point=_REFERENCE_POINT)


class _Engine:
    """只记下拿到的矿区快照——这条线上真正要验的就是它。"""

    def __init__(self) -> None:
        self.seen: list = []
        self.current_state = _MINE_HOME
        self.state_version = 1

    def step(self, state, confidence, *args, **kwargs):
        self.seen.append(kwargs.get("mine"))
        return None

    def notify_result(self, intent, outcome) -> None:  # pragma: no cover
        pass


def _runner(engine, mine_detector):
    controller = RuntimeController()
    controller.start()
    return AutomationRunner(
        controller=controller,
        tracker=_Tracker(),
        detector=None,
        engine=engine,
        mine_detector=mine_detector,
        executor=None,
    )


class 矿区按钮坐标Tests(unittest.TestCase):
    def _tick(self, size):
        engine = _Engine()
        runner = _runner(engine, _MineDetector())
        runner.tick(Image.new("RGB", size, (10, 10, 10)), 1000.0)
        return engine.seen[-1]

    def test_客户区比参考尺度大时要换算(self):
        """实机那台就是这一档：623x1166。"""
        snapshot = self._tick((623, 1166))

        # 299 * 623/598 = 311.5 → 312（`round` 是四舍六入五取偶，中点取偶数）；
        # 1000 * 1166/1116 = 1044.8 → 1045。
        self.assertEqual((312, 1045), snapshot.button_point)

    def test_客户区正好是参考尺度时原样不动(self):
        """恒等变换那一支——它正是这个 bug 潜伏这么久的原因。"""
        snapshot = self._tick((598, 1116))

        self.assertEqual(_REFERENCE_POINT, snapshot.button_point)

    def test_认不出按钮时不炸(self):
        """`button_point` 为 None 是常态（底栏没有这颗按钮 = 这一轮没事可做）。"""
        class _空的:
            def detect(self, frame):
                return MineSnapshot(button=None, button_point=None)

        engine = _Engine()
        runner = _runner(engine, _空的())
        runner.tick(Image.new("RGB", (623, 1166), (10, 10, 10)), 1000.0)

        self.assertIsNone(engine.seen[-1].button_point)


if __name__ == "__main__":
    unittest.main()

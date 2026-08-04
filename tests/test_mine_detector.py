# -*- coding: utf-8 -*-
"""矿区按钮与主城气泡的识别，全部拿实机截图跑。

两处判据都带**领先阈值**，与 `UpgradeCardDetector._match` 同一条：分最高还不够，
还要比次高分领先够多。没有这道门槛时，两张共用同一块背景的脸会在 0.83 对 0.85
这种差距上抖着选错，而选错的后果是点了本不该点的按钮。

主城气泡有**四种图标**（矿石、白银罗盘、黄金罗盘、彩虹探测仪），使用者给的四张
「样式」截图正是它们。只登记一张模板的话，另外三种会被当成「没有气泡」，表现是
明明有空坑却永远不进去——程序照跑、日志安静。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.mine_detector import MainCityBadgeDetector, MineDetector
from wechat_helper.policy.mine_policy import MineAction, MineBadge

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图" / "矿鼠之家"


def _frame(name: str) -> Image.Image:
    with Image.open(_SHOTS / name) as image:
        return image.convert("RGB")


class MineButtonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = MineDetector()

    def test_有待收的矿认出收矿按钮(self):
        snapshot = self.detector.detect(_frame("有没有收的矿，需要一键收矿.png"))

        self.assertIs(snapshot.button, MineAction.COLLECT)

    def test_有空坑认出雇佣按钮(self):
        for name in (
            "有没有采的矿.png",
            "有闲置没有开采的矿，需要一键雇佣.png",
            "有空闲坑位没有采矿的页面，下面一键雇佣可快速采集.png",
        ):
            with self.subTest(截图=name):
                self.assertIs(self.detector.detect(_frame(name)).button, MineAction.HIRE)

    def test_都在挖时认不出任何按钮(self):
        """7 个矿都在挖，底栏根本没有这颗按钮——这是「没事可做」，不是识别失败。"""
        snapshot = self.detector.detect(_frame("ScreenShot_2026-07-29_021324_358.png"))

        self.assertIsNone(snapshot.button)
        self.assertIsNone(snapshot.button_point)

    def test_按钮坐标落在底部正中(self):
        """坐标错了会点到别处去，而「点了没反应」这种症状最难往坐标上想。"""
        with Image.open(_SHOTS / "有没有收的矿，需要一键收矿.png") as image:
            width, height = image.size
        snapshot = self.detector.detect(_frame("有没有收的矿，需要一键收矿.png"))

        x, y = snapshot.button_point
        self.assertTrue(0.40 < x / width < 0.60, f"横向落在 {x / width:.3f}")
        self.assertTrue(0.80 < y / height < 0.92, f"纵向落在 {y / height:.3f}")


class MainCityBadgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = MainCityBadgeDetector()

    def test_矿石气泡表示有采完的矿(self):
        badge = self.detector.detect(_frame("有矿已经采集完了.png"))

        self.assertIs(badge, MineBadge.ORE)

    def test_四种罗盘图标都算有空坑(self):
        """使用者给的四张「样式」是四种不同的气泡图标，含义都是「可以雇佣」。

        只认其中一种的话，另外三种会被当成没有气泡：明明有空坑却永远不进去，
        而且不会有任何一处报错。
        """
        for name in (
            "有矿空着没采（样式1）.png",
            "有矿空着没采（样式2）.png",
            "有矿空着没采（样式2-1）.png",
            "有矿空着没采（样式2-2）.png",
        ):
            with self.subTest(截图=name):
                self.assertIs(self.detector.detect(_frame(name)), MineBadge.COMPASS)

    def test_没有气泡就是没事可做(self):
        for name in ("矿未采集完.png", "ScreenShot_2026-07-29_021140_445.png"):
            with self.subTest(截图=name):
                self.assertIs(self.detector.detect(_frame(name)), MineBadge.NONE)

    def test_气泡位置上那个雪人不会被当成气泡(self):
        """没有气泡时那块地方是个雪人，实测它对各模板能打到 0.73 分——
        阈值定得松一点点就会天天误报「有矿可收」，白跑一趟。"""
        self.assertIs(self.detector.detect(_frame("矿未采集完.png")), MineBadge.NONE)


if __name__ == "__main__":
    unittest.main()

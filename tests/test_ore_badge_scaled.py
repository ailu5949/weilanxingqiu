# -*- coding: utf-8 -*-
"""主城矿石气泡会弹跳放大、数字也会变：整块模板认不出时靠水晶图标多尺度找。

实机 2026-10-09 22:11：矿里有 310 个晶体，气泡比取材大 1.45 倍，整块模板只有 0.606，
被判成没有气泡，这一轮整个跳过矿区。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.mine_detector import MainCityBadgeDetector
from wechat_helper.policy.mine_policy import MineBadge

_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"
_矿 = _ROOT / "矿鼠之家"


def _帧(p: Path) -> Image.Image:
    return Image.open(p).convert("RGB").resize((598, 1116))


class 矿石气泡放大Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.det = MainCityBadgeDetector()

    def test_放大的x310气泡认得出(self):
        self.assertIs(MineBadge.ORE, self.det.detect(_帧(_矿 / "主城_矿石气泡放大_x310.png")))

    def test_老的矿石气泡照样认得出(self):
        for 名 in ("主城_有矿待收气泡.png", "有矿已经采集完了.png"):
            with self.subTest(名):
                self.assertIs(MineBadge.ORE, self.det.detect(_帧(_矿 / 名)))

    def test_没有气泡的主城不会被当成有矿(self):
        for 名 in ("有矿空着没采（样式1）.png", "有矿空着没采（样式2）.png"):
            with self.subTest(名):
                self.assertIsNot(MineBadge.ORE, self.det.detect(_帧(_矿 / 名)))

    def test_别的页面都不会读成矿石(self):
        for p in (_ROOT / "测试").glob("*.png"):
            if p.name == "ScreenShot_2026-08-05_224928_731.png":
                continue  # 这张本来就是有矿待收的主城
            with self.subTest(p.name):
                self.assertIsNot(MineBadge.ORE, self.det.detect(_帧(p)))


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""「矿鼠之家入口」那一下点在**建筑**上，不是点在那块牌子上。

实机日志里这一下发出去了、结果 executed，人却还站在主城；隔了三帧程序判成
「没矿可做」收工，而矿里正躺着 1891 个待收的晶体。把坐标画到截图上就看明白了：
区域 `[0.085, 0.51, 0.18, 0.032]` 正好框住「矿鼠之家」那块**文字牌**，真正的
建筑（戴着黄头盔的矿鼠 + 矿坑）整个在它下面约 50 像素处。

这一类错误不会报错，也没有任何自动手段能发现——点击发得出去、门控放行、
日志写着 executed，只是游戏那边什么都没发生。所以拿两张**不同**的主城截图
互相验证：模板从 `Windows图1`（598×1116，参考尺度原生）裁，拿使用者那张
561×1040 的实拍当留出集。两张都得让点落在建筑里面、落在牌子外面。

**这条测试证明不了游戏会接受这一下**——它只证明这一下落在建筑上而不是牌子上。
真正的验收在实机。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.daily_workflow import ACTION_ENTER_MINE
from wechat_helper.runner import REFERENCE_CLIENT_SIZE
from wechat_helper.vision import Region

_ROOT = Path(__file__).resolve().parents[1]

#: 模板取自这张（参考尺度原生，不必缩放）。
_TEMPLATE_SHOT = _ROOT / "用户游戏截图" / "Windows图1_主城合作模式入口.png"
#: 留出集：使用者 2026-08-05 22:49 的实拍，561×1040，图标上挂着「x1891」矿石气泡。
#: 那一轮的日志正是「点了入口却没进去」。
_HELD_OUT_SHOT = _ROOT / "用户游戏截图" / "矿鼠之家" / "主城_有矿待收气泡.png"

#: 曾经的坐标——「矿鼠之家」那块文字牌。留在这里是为了**断言点不再落回它上面**，
#: 不是为了记录历史：牌子与建筑上下相邻，改坐标时很容易又滑回去。
_BANNER_REGION = Region(0.085, 0.51, 0.18, 0.032)


def _region(name: str) -> Region:
    with (_ROOT / "config" / "regions.json").open(encoding="utf-8") as handle:
        left, top, width, height = json.load(handle)[name]
    return Region(left, top, width, height)


def _load(path: Path) -> Image.Image:
    with Image.open(path) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


def _center(region: Region, width: int, height: int) -> tuple[int, int]:
    left, top, right, bottom = region.to_pixels(width, height)
    return (left + right) // 2, (top + bottom) // 2


class MineEntryPointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.region = _region(ACTION_ENTER_MINE)
        cls.template_frame = _load(_TEMPLATE_SHOT)
        cls.held_out = _load(_HELD_OUT_SHOT)

        left, top, right, bottom = cls.region.to_pixels(*REFERENCE_CLIENT_SIZE)
        cls.matcher = TemplateMatcher()
        cls.matcher.register("矿鼠之家建筑", cls.template_frame.crop((left, top, right, bottom)))

        left, top, right, bottom = _BANNER_REGION.to_pixels(*REFERENCE_CLIENT_SIZE)
        cls.matcher.register("矿鼠之家牌子", cls.template_frame.crop((left, top, right, bottom)))

    def _locate(self, key: str, region: Region, frame: Image.Image):
        detection = self.matcher.match_tolerant(
            frame, key, region, threshold=0.0, padding=0.06
        )
        self.assertIsNotNone(detection, f"{key} 在这张图上根本找不到")
        return detection

    def test_点落在建筑上_两张截图都是(self):
        """建筑在两张图上相差 4 像素，点必须落在**两张**的匹配框里。

        只验取材那张是循环论证——模板就是从那一格裁的，自比必然满分。
        """
        for name, frame in (("取材图", self.template_frame), ("留出图", self.held_out)):
            with self.subTest(name):
                detection = self._locate("矿鼠之家建筑", self.region, frame)
                self.assertGreaterEqual(detection.score, 0.95)

                x, y = _center(self.region, frame.width, frame.height)
                left, top, right, bottom = detection.box

                self.assertTrue(
                    left <= x <= right and top <= y <= bottom,
                    f"{name}：点 {(x, y)} 落在建筑框 {detection.box} 外面",
                )

    def test_点不再落在那块牌子上(self):
        """牌子与建筑上下紧挨着，改坐标时最容易犯的错就是又滑回牌子上。"""
        for name, frame in (("取材图", self.template_frame), ("留出图", self.held_out)):
            with self.subTest(name):
                detection = self._locate("矿鼠之家牌子", _BANNER_REGION, frame)
                _left, _top, _right, bottom = detection.box
                _x, y = _center(self.region, frame.width, frame.height)

                self.assertGreater(y, bottom, f"{name}：点又落回牌子上了")


if __name__ == "__main__":
    unittest.main()

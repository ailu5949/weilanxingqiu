# -*- coding: utf-8 -*-
"""2026-12-16 使用者两张实机帧。

1. 085005：窗口被拉成 649x1190 的双倍奖励确认框，缩回参考尺度后必须认得出。
2. 231823：雷神新技能「电光四射」没有卡片模板（不是皮肤问题：认卡只比标题条，
   美术图不参与）。同一帧里毒气攻心、圣羽增持原本就认得出。
   **电光四射只有这一张取材，自比而已，没有留出集。**
"""
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.page_signatures import (
    AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
)
from wechat_helper.upgrade_detector import UpgradeCardDetector

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图"


def _ref(name: str) -> Image.Image:
    return Image.open(_SHOTS / name).convert("RGB").resize((598, 1116), Image.LANCZOS)


class 双倍确认框拉伸Tests(unittest.TestCase):
    def test_649x1190拉伸帧认得出(self):
        sigs = load_page_signatures()
        c = AnchorPageClassifier(sigs, build_anchor_matcher(sigs))
        r = c.classify(_ref("ScreenShot_2026-12-16_085005_317.png"))
        self.assertEqual(r.state, "DOUBLE_REWARD_CONFIRM")


class 电光四射Tests(unittest.TestCase):
    def test_三张卡都认得出(self):
        cards = UpgradeCardDetector.build().detect(_ref("ScreenShot_2026-12-16_231823_692.png"))
        got = {c.card_index: c.skill_name for c in cards}
        self.assertEqual(got, {0: "毒气攻心", 1: "电光四射", 2: "圣羽增持"})


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# 缩放兜底：选卡面板弹出时整张卡有几个百分点的缩放，原尺度只能对到 0.88~0.90。
# ---------------------------------------------------------------------------
import cv2
import numpy as np

from wechat_helper import upgrade_detector as U


class 缩放兜底Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.det = UpgradeCardDetector.build()

    def _帧(self, factor: float) -> Image.Image:
        """把 12-16 那张稳定面板整体缩放后居中贴回，模拟弹出动画里的缩放。"""
        base = _ref("ScreenShot_2026-12-16_231823_692.png")
        arr = np.asarray(base)
        small = cv2.resize(arr, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
        canvas = np.zeros_like(arr)
        h, w = small.shape[:2]
        # 以卡片区域中心为不动点缩放，等价于卡片自己放大／缩小
        cx, cy = 299, 520
        x0, y0 = int(cx - cx * factor), int(cy - cy * factor)
        canvas[:] = arr
        ys, xs = max(0, y0), max(0, x0)
        canvas[ys:ys + h - (ys - y0), xs:xs + w - (xs - x0)] = small[ys - y0:, xs - x0:][
            : canvas.shape[0] - ys, : canvas.shape[1] - xs
        ]
        return Image.fromarray(canvas)

    def test_轻微缩放后仍认得出且不认错(self):
        for factor in (0.96, 1.04):
            got = {c.card_index: c.skill_name for c in self.det.detect(self._帧(factor))}
            for index, name in {0: "毒气攻心", 1: "电光四射", 2: "圣羽增持"}.items():
                # 认得出就必须是对的；认不出可以，认错不行
                self.assertIn(got.get(index, name), (name,), f"factor={factor} 卡{index}")

    def test_没有模板的新技能不会被缩放兜底认错(self):
        det = UpgradeCardDetector(
            templates=tuple(t for t in self.det._templates if t.skill_name != "电光四射"),
            regions=self.det._regions,
        )
        got = {c.card_index: c.skill_name for c in det.detect(_ref("ScreenShot_2026-12-16_231823_692.png"))}
        self.assertNotIn(1, got)

    def test_原尺度认得出的结果不被兜底改写(self):
        got = {c.card_index: c.skill_name for c in self.det.detect(_ref("ScreenShot_2026-12-16_231823_692.png"))}
        self.assertEqual(got, {0: "毒气攻心", 1: "电光四射", 2: "圣羽增持"})

    def test_兜底门槛比原尺度严(self):
        self.assertGreater(U.SCALED_MIN_SCORE, U.DEFAULT_MATCH_THRESHOLD)
        self.assertGreater(U.SCALED_MIN_MARGIN, 0)


# ---------------------------------------------------------------------------
# 雷神新皮肤（白发冰蓝）：身份靠高分门槛，不过原版的颜色闸。
# 取材：战斗帧 231201 格4（1星）、231622 格2（2星）、各再一份在 样本2/。
# 留出格（没参与取材）：231201 格6、231622 格8、234523 格8。
# ---------------------------------------------------------------------------
from wechat_helper.board_detector import slot_region_for
from wechat_helper.hero_detector import HeroDetector, SKIN_MIN_SCORE, looks_like_leishen
import numpy as np

_SKIN = _SHOTS / "雷神新皮肤"


def _战斗帧(name: str) -> Image.Image:
    return Image.open(_SKIN / f"战斗帧_20261216_{name}.png").convert("RGB")


class 雷神新皮肤Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hd = HeroDetector.build()

    def test_新皮肤过不了原版颜色闸(self):
        """这正是需要单独放行的原因；若哪天它过得了，这条要重新评估。"""
        rgb = np.asarray(_战斗帧("231201"))
        self.assertFalse(looks_like_leishen(rgb, slot_region_for(4, mirrored=True)))

    def test_留出格认成雷神(self):
        for name, slot in (("231201", 6), ("231622", 8), ("234523", 8)):
            h = self.hd.identify(_战斗帧(name), slot_region_for(slot, mirrored=True))
            self.assertIsNotNone(h, f"{name} 格{slot}")
            self.assertEqual(h.hero, "雷神")
            self.assertGreaterEqual(h.score, SKIN_MIN_SCORE)

    def test_别的英雄格不被新皮肤模板抢走(self):
        """同一批战斗帧上、不是新皮肤雷神的右侧格：身份不许变成雷神。"""
        for name, slots in (("231201", (2, 5, 7, 8, 9, 10)), ("231622", (5, 6, 7, 10))):
            for slot in slots:
                h = self.hd.identify(_战斗帧(name), slot_region_for(slot, mirrored=True))
                self.assertFalse(h is not None and h.hero == "雷神", f"{name} 格{slot} → {h}")

    def test_空格与布景不被认成雷神(self):
        for name in ("231201", "231622", "234523"):
            for slot in (0, 1, 3, 11):
                h = self.hd.identify(_战斗帧(name), slot_region_for(slot, mirrored=True))
                self.assertFalse(h is not None and h.hero == "雷神", f"{name} 格{slot}")

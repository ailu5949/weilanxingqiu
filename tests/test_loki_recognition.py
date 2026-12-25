# -*- coding: utf-8 -*-
"""11 月 4 日洛基与绿圈回归；格号从 0 数，左右分别检测。

取材帧与留出帧在素材说明中单独登记。这里既验证直接身份，也验证 runner
实际使用的占用恢复、星级识别链路，避免只测裁图自比。
"""
from pathlib import Path
import json
import unittest

from PIL import Image

from wechat_helper.board_detector import BoardDetector, recover_occupied_slots, slot_region_for
from wechat_helper.hero_detector import HeroDetector
from wechat_helper.hero_detector import looks_like_leishen
import numpy as np
from wechat_helper.runner import AutomationRunner
from wechat_helper.star_detector import StarDetector

ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图" / "洛基雷神1104"
FRAMES = tuple(ROOT / name for name in json.loads((ROOT / "帧索引.json").read_text(encoding="utf-8")))


def frame(number):
    with Image.open(FRAMES[number]) as source:
        return source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)


class 洛基识别Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hero = HeroDetector.build()
        cls.star = StarDetector.build()
        cls.board = BoardDetector.build()

    def slots(self, number, mirrored=False, runner=None):
        image = frame(number)
        board = recover_occupied_slots(
            image, self.board.detect(image, mirrored=mirrored), self.star, mirrored=mirrored,
        )
        if runner is None:
            runner = self.new_runner()
        return runner._board_slots(image, board, mirrored=mirrored)

    def new_runner(self):
        runner = AutomationRunner.__new__(AutomationRunner)
        runner._hero_detector = self.hero
        runner._star_detector = self.star
        runner._slot_identities = {}
        runner._note_scenery_slots = lambda *args: None
        runner._archive_board_anomalies = lambda *args: None
        return runner

    def test_洛基各星级真实取材可读(self):
        for number, slot, star in [(17, 5, 1), (12, 4, 2), (29, 6, 3), (35, 10, 4)]:
            with self.subTest(frame=number, slot=slot):
                self.assertEqual(("洛基", star), self.slots(number)[slot])

    def test_洛基未取材格仍可读(self):
        for number, slot, star in [(34, 8, 1), (34, 4, 2), (36, 10, 4)]:
            with self.subTest(frame=number, slot=slot):
                self.assertEqual(("洛基", star), self.slots(number)[slot])

    def test_绿圈下旧英雄身份仍正确(self):
        cases = [
            (12, False, 5, "妲己"), (12, False, 6, "雷神"),
            (12, False, 9, "死亡骑士"), (12, True, 4, "雷神"),
            (12, True, 5, "雷神"), (12, True, 10, "死亡骑士"),
            (17, True, 6, "妲己"), (17, True, 9, "妲己"),
            (31, True, 6, "雷神"), (34, True, 7, "死亡骑士"),
            (35, False, 9, "雷神"), (36, False, 9, "雷神"),
        ]
        for number, mirrored, slot, expected in cases:
            with self.subTest(frame=number, mirrored=mirrored, slot=slot):
                observed = self.slots(number, mirrored)[slot]
                self.assertIsNotNone(observed)
                self.assertEqual(expected, observed[0])

    def test_绿圈跨帧后雷神一二星仍能参与配对(self):
        runner = self.new_runner()
        self.slots(35, runner=runner)
        # 36 格9绿圈遮住金发，单帧星级不足门槛；身份正确才能沿用上一帧。
        slots = self.slots(36, runner=runner)
        self.assertEqual(("雷神", 2), slots[6])
        self.assertEqual(("雷神", 1), slots[9])
        self.assertEqual(("雷神", 1), slots[11])

    def test_绿圈不会挤掉雷神颜色资格(self):
        self.assertTrue(looks_like_leishen(np.array(frame(36)), slot_region_for(9)))

    def test_大招遮挡帧允许未知但不能猜错(self):
        # 37 的洛基 4 星换了攻击姿态，和 35/36 整格相似度仅 0.30/0.36。
        # 原有雷神在这些格子同样读不出星级，不能为凑覆盖率降低阈值。
        slots = self.slots(37)
        for index, expected, star in [(6, "雷神", 2), (9, "雷神", 1), (10, "洛基", 4), (11, "雷神", 1)]:
            with self.subTest(slot=index):
                if slots[index] is not None:
                    self.assertEqual(expected, slots[index][0])
                    self.assertIn(slots[index][1], (None, star))

    def test_运行取材只打包轻量棋盘(self):
        manifest = ROOT.parents[1] / "config" / "星级模板取材.json"
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        paths = {entry["取材截图"] for entry in entries if "洛基雷神1104" in entry["取材截图"]}
        self.assertEqual(5, len(paths))
        for name in paths:
            self.assertIn("/星级取材/", name)
        self.assertLess(sum((ROOT.parents[1] / name).stat().st_size for name in paths), 1_000_000)

    def test_轻量取材保留全部定位搜索像素(self):
        manifest = ROOT.parents[1] / "config" / "星级模板取材.json"
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        sources = {(entry["取材截图"], bool(entry.get("镜像", False))) for entry in entries if "洛基雷神1104" in entry["取材截图"]}
        for name, mirrored in sorted(sources):
            with self.subTest(source=name, mirrored=mirrored):
                with Image.open(ROOT / Path(name).name) as source:
                    original = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
                with Image.open(ROOT.parents[1] / name) as source:
                    reduced = source.convert("RGB")
                for index in range(12):
                    left, top, right, bottom = slot_region_for(index, mirrored=mirrored).to_pixels(598, 1116)
                    pad_x, pad_y = int((right-left) * self.star._padding), int((bottom-top) * self.star._padding)
                    box = (left-pad_x, top-pad_y, right+pad_x, bottom+pad_y)
                    self.assertTrue(np.array_equal(np.array(original.crop(box)), np.array(reduced.crop(box))))


if __name__ == "__main__":
    unittest.main()

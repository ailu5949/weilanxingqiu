# -*- coding: utf-8 -*-
"""白蛇（2026-11-30）：技能卡、棋盘身份、星级取材。

素材与梳理见 `用户游戏截图/白蛇/说明.txt`。格位与星级是把格框画在放大图上逐格数出来的。
**所有白蛇样本都在左侧棋盘**；右侧棋盘靠镜像模板，没有实机样本，这里不断言。4 星没有样本。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from PIL import Image

_ROOT = Path(__file__).resolve().parents[1]
_DIR = _ROOT / "用户游戏截图" / "白蛇"
_P = "ScreenShot_2026-11-30_"
_SIZE = (598, 1116)

_技能 = (
    "蛇行无声", "水漫金山", "白蛇吐信", "身形渐长", "蜿蜒伸展", "真身显露",
    "与日俱增", "生生不息", "妖气发", "汹涌而至", "毒气攻心",
)
#: 整帧上白蛇卡的真值：(帧, 卡位, 技能)。
_卡 = (
    ("182716_985", 0, "蛇行无声"), ("182843_598", 0, "水漫金山"),
    ("182857_321", 0, "白蛇吐信"), ("182857_321", 1, "身形渐长"),
    ("182919_805", 1, "蜿蜒伸展"), ("183004_712", 0, "真身显露"),
    ("183336_521", 0, "水漫金山"), ("183402_800", 1, "蛇行无声"),
    ("183427_743", 0, "蜿蜒伸展"), ("183433_984", 0, "白蛇吐信"),
    ("183444_675", 0, "真身显露"), ("183453_773", 1, "与日俱增"),
    ("183602_428", 0, "真身显露"), ("183751_716", 0, "妖气发"),
    ("183803_392", 0, "水漫金山"), ("183803_392", 1, "汹涌而至"),
    ("183809_118", 0, "水漫金山"), ("183809_118", 2, "蛇行无声"),
    ("183906_279", 2, "真身显露"), ("183941_419", 1, "身形渐长"),
    ("184002_161", 2, "蜿蜒伸展"), ("184018_736", 0, "蛇行无声"),
    ("184018_736", 1, "真身显露"), ("184028_377", 1, "妖气发"),
    ("184028_377", 2, "白蛇吐信"), ("184037_571", 0, "水漫金山"),
    ("184037_571", 1, "蛇行无声"), ("184101_717", 2, "毒气攻心"),
    ("184148_266", 0, "生生不息"), ("184148_266", 2, "与日俱增"),
    ("184249_291", 0, "生生不息"), ("184249_291", 2, "白蛇吐信"),
)

#: 左侧棋盘上的白蛇格：帧 → {格位: 星级}。
_白蛇格 = {
    "182738_237": {7: 2},
    "182744_738": {7: 2},
    "182801_125": {6: 2, 7: 2},
    "182816_437": {3: 2, 6: 2, 7: 2},
    "182820_664": {3: 2, 6: 2, 7: 2},
    "182911_353": {3: 2, 7: 1},
    "182938_457": {3: 2, 7: 1, 10: 1},
    "183051_853": {11: 1},
    "183137_071": {1: 3},
    "183141_576": {1: 3},
    "183152_050": {1: 3, 8: 1},
    "183259_577": {6: 1},
    "183347_723": {3: 2, 7: 3},
    "183352_063": {3: 2, 7: 3},
    "183534_911": {4: 1, 6: 2},
    "183543_997": {4: 1, 5: 2, 6: 2},
    "183622_026": {4: 1, 5: 2, 6: 3},
    "183637_197": {4: 1, 5: 2, 6: 3},
}


#: 已知认不出（不是认错）：2 星白蛇正中间盖着一块晶体特效。没有为它补模板。
_认不出 = {("182938_457", 3)}

#: **没参与任何取材**、星级读得对的格子。读不出就会红。
_留出星级 = {
    ("182744_738", 7): 2, ("182801_125", 6): 2, ("182820_664", 3): 2,
    ("182820_664", 6): 2, ("182820_664", 7): 2, ("183051_853", 11): 1,
    ("183141_576", 1): 3, ("183152_050", 8): 1, ("183352_063", 3): 2,
    ("183534_911", 6): 2, ("183543_997", 6): 2,
}

#: 卡片模板各从这一帧裁（自比），其余出现是留出验证。
_卡取材 = {
    ("184018_736", 0), ("183803_392", 0), ("182857_321", 0), ("182857_321", 1),
    ("182919_805", 1), ("183004_712", 0), ("183453_773", 1), ("184148_266", 0),
    ("183751_716", 0), ("183803_392", 1), ("184101_717", 2),
}


def _帧(名: str) -> Image.Image:
    path = _DIR / f"{_P}{名}.png"
    assert path.exists(), path
    return Image.open(path).convert("RGB").resize(_SIZE, Image.LANCZOS)


class 技能卡Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from wechat_helper.upgrade_detector import UpgradeCardDetector

        cls.detector = UpgradeCardDetector.build()

    def test_十一个技能都有卡片模板(self):
        have = {p.name.rsplit("_", 1)[0] for p in (_ROOT / "技能" / "提取卡片" / "白蛇").glob("*.png")}
        # 本测试覆盖 11 月 30 日那批素材；后续新增技能由对应批次回归覆盖。
        self.assertTrue(set(_技能).issubset(have), set(_技能) - have)

    def test_有两处以上出现的技能都有留出样本(self):
        """汹涌而至、毒气攻心各只有一份样本，只做过自比。"""
        留出 = {技能 for 名, 位, 技能 in _卡 if (名, 位) not in _卡取材}
        self.assertEqual(set(_技能) - 留出, {"汹涌而至", "毒气攻心"})

    def test_整帧上的白蛇卡全部认对(self):
        结果 = {}
        for 名, 位, 技能 in _卡:
            if 名 not in 结果:
                结果[名] = {
                    c.card_index: f"{c.skill_name}_{c.hero_name}"
                    for c in self.detector.detect(_帧(名))
                }
            with self.subTest(帧=名, 卡位=位, 技能=技能):
                self.assertEqual(结果[名].get(位), f"{技能}_白蛇")


class 棋盘Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector
        from wechat_helper.star_detector import StarDetector

        board_detector, hero, stars = BoardDetector.build(), HeroDetector.build(), StarDetector.build()
        cls.帧 = {}
        for 名 in _白蛇格:
            frame = _帧(名)
            board = board_detector.detect(frame)
            ids = hero.identify_board(frame, board)
            cls.帧[名] = (board, ids, stars.detect_board(frame, board, ids))

    def _每格(self):
        for 名, 格子 in _白蛇格.items():
            for 格, 星 in 格子.items():
                yield 名, 格, 星

    def test_白蛇格都是占用(self):
        from wechat_helper.board_detector import SlotState

        for 名, 格, _星 in self._每格():
            with self.subTest(帧=名, 格=格):
                self.assertIs(self.帧[名][0].slots[格], SlotState.OCCUPIED)

    def test_白蛇格都认成白蛇(self):
        for 名, 格, 星 in self._每格():
            ident = self.帧[名][1][格]
            if (名, 格) in _认不出:
                continue
            with self.subTest(帧=名, 格=格, 星=星):
                self.assertEqual(ident and ident.hero, "白蛇", ident)

    def test_星级绝不读错(self):
        for 名, 格, 星 in self._每格():
            got = self.帧[名][2][格]
            with self.subTest(帧=名, 格=格, 星=星):
                self.assertTrue(got is None or got.star == 星, got)

    def test_留出格的星级读得出(self):
        for (名, 格), 星 in _留出星级.items():
            got = self.帧[名][2][格]
            with self.subTest(帧=名, 格=格, 星=星):
                self.assertEqual(got and got.star, 星, got)

    def test_别的格子不会被认成白蛇(self):
        """同一批帧左侧的其余占用格（雷神、洛基、妲己、天使）。"""
        for 名, (_board, ids, _stars) in self.帧.items():
            for 格, ident in enumerate(ids):
                if 格 in _白蛇格[名]:
                    continue
                with self.subTest(帧=名, 格=格):
                    self.assertTrue(ident is None or ident.hero != "白蛇", ident)

    def test_旧截图里没有红发的格子不会被认成白蛇(self):
        """灰度模板在这两格拿到 0.45~0.48，格内红发占比是 0——靠颜色闸挡住。"""
        from wechat_helper.hero_detector import HeroDetector, slot_region_for

        hero = HeroDetector.build()
        for 路径, 格, 右 in (
            ("哪吒/哪吒新皮（青鸾掠影1-2-3星）2.png.png", 7, False),
            ("抖音窗口1113/ScreenShot_2026-11-13_154618_510.png", 5, True),
        ):
            frame = Image.open(_ROOT / "用户游戏截图" / 路径).convert("RGB")
            ident = hero.identify(frame, slot_region_for(格, mirrored=右))
            with self.subTest(路径=路径, 格=格):
                self.assertTrue(ident is None or ident.hero != "白蛇", ident)

    def test_星级取材覆盖一到三星(self):
        entries = json.loads((_ROOT / "config" / "星级模板取材.json").read_text(encoding="utf-8"))
        self.assertEqual({e["星级"] for e in entries if e["英雄"] == "白蛇"}, {1, 2, 3})


if __name__ == "__main__":
    unittest.main()

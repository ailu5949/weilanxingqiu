# -*- coding: utf-8 -*-
"""雷神（2026-10-08）：技能卡、精灵身份、星级取材，以及它逼出来的棋盘「未解锁」误判。

素材与梳理见 `用户游戏截图/雷神/说明.txt`。**哪些验证过、哪些没验证，那份说明里写得很清楚**；
这里的断言只钉「验证过的」，没留出样本的（6 个只有一份样本的技能、3/4 星）不假装验证过。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

_ROOT = Path(__file__).resolve().parents[1]
_DIR = _ROOT / "用户游戏截图" / "雷神"
_P = "ScreenShot_2026-10-08_"

#: 每张选卡整帧三个卡位上的技能（左/中/右），按画面逐张读出来的真值。
_卡 = {
    "174258_766": ("浮游连携_强袭", "职业控制_雪姬", "电弧贯体_雷神"),
    "174314_550": ("万电齐出_雷神", "收放由心_雷神", "惊雷炸响_雷神"),
    "174352_477": ("浮游连携_强袭", "千狐魅影_妲己", "双雷并落_雷神"),
    "174406_463": ("收放由心_雷神", "流星坠落_天使", "雷声再起_雷神"),
    "174431_028": ("风暴战斧_雷神", "分裂强化_强袭", "多束齐射_强袭"),
    "174450_692": ("雷球环绕_雷神", "神力初显_雷神", "万电齐出_雷神"),
    "174749_203": ("摄魂之力_妲己", "粒子增幅_强袭", "神力初显_雷神"),
    "174756_787": ("光矢协同_天使", "狐灵惑心_妲己", "收放由心_雷神"),
    "174904_592": ("千狐魅影_妲己", "神圣契约_天使", "如臂使指_雷神"),
    "174942_721": ("神圣契约_天使", "九尾爱心_妲己", "风暴战斧_雷神"),
    "175023_971": ("雷球环绕_雷神", "狐灵惑心_妲己", "爆炸范围_妲己"),
    "175525_497": ("风暴战斧_雷神", "雷球环绕_雷神", "狐尾爱心_妲己"),
    "175623_554": ("陨星刻印_天使", "雷球连环_雷神", "风暴战斧_雷神"),
    "175633_905": ("万电齐出_雷神", "高能供给_强袭", "爆炸范围_妲己"),
    "175643_935": ("如臂使指_雷神", "奥术连奏_天使", "流星坠落_天使"),
    "175655_869": ("风暴战斧_雷神", "光矢协同_天使", "奥术连奏_天使"),
    "175707_849": ("传导共振_强袭", "雷球过载_雷神", "奥术连奏_天使"),
    "175717_645": ("神力初显_雷神", "回风珠返_妲己", "粒子增幅_强袭"),
}

#: 战斗帧上已知的雷神格（右侧棋盘）：(文件, 格位, 星级)。
_雷神格 = (
    ("174342_224", 8, 1), ("174342_224", 9, 1),
    ("174504_409", 8, 1), ("174504_409", 9, 2), ("174504_409", 10, 1), ("174504_409", 4, 4),
    ("174541_754", 8, 1), ("174541_754", 9, 2), ("174541_754", 10, 1), ("174541_754", 4, 4),
    ("174824_132", 5, 1), ("174824_132", 8, 2), ("174824_132", 9, 2),
    ("175003_628", 5, 1), ("175003_628", 6, 3), ("175003_628", 8, 2),
    ("175510_309", 4, 1), ("175510_309", 10, 2),
    ("175608_343", 2, 1), ("175608_343", 9, 3), ("175608_343", 10, 2),
)
#: 同一批战斗帧上确定不是雷神的右侧格（妲己、天使）。
_别人格 = (("174824_132", 7), ("174824_132", 11), ("175510_309", 7), ("175510_309", 9))
#: 右侧棋盘上露出水面的未解锁格（0/1/3 号位）。
_未解锁格 = tuple(
    (f, s) for f in ("174824_132", "175003_628", "175510_309", "175608_343") for s in (0, 1, 3)
)
_战斗帧 = sorted({f for f, _s, _st in _雷神格})


def _帧(名: str) -> Image.Image:
    path = _DIR / f"{_P}{名}.png"
    assert path.exists(), path
    return Image.open(path).convert("RGB")


class 技能卡Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from wechat_helper.upgrade_detector import UpgradeCardDetector

        cls.detector = UpgradeCardDetector.build()

    def test_雷神现有技能卡都有模板(self):
        names = {
            "电弧贯体", "万电齐出", "收放由心", "惊雷炸响", "双雷并落", "雷声再起",
            "风暴战斧", "雷球环绕", "神力初显", "如臂使指", "雷球连环", "雷球过载", "雷鸣不绝",
        }
        have = {p.name.rsplit("_", 1)[0] for p in (_ROOT / "技能" / "提取卡片" / "雷神").glob("*.png")}
        self.assertEqual(have, names | {"雷威震世", "电光四射"})  # 电光四射：2026-12-16 补

    def test_十八张整帧的三个卡位全部认对(self):
        """54 个卡位，其中 41 个没参与取材。认错一张（尤其是被别的英雄的卡抢走）就会红。"""
        for 名, 期望 in _卡.items():
            got = {
                c.card_index: f"{c.skill_name}_{c.hero_name}"
                for c in self.detector.detect(_帧(名))
            }
            for k, name in enumerate(期望):
                with self.subTest(帧=名, 卡位=k):
                    self.assertEqual(got.get(k), name)


class 棋盘与身份Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector

        cls.board = BoardDetector.build()
        cls.hero = HeroDetector.build()
        cls.boards = {}
        for 名 in _战斗帧:
            frame = _帧(名)
            snap = cls.board.detect(frame, mirrored=True)
            cls.boards[名] = (frame, snap, cls.hero.identify_board(frame, snap, mirrored=True))

    def test_雷神的鲜艳光效不会把格子判成未解锁(self):
        """整格饱和度 75~123 与水面 96.6~110.9 重叠，靠暖色亮像素占比分开。"""
        from wechat_helper.board_detector import SlotState

        for 名, s, _st in _雷神格:
            with self.subTest(帧=名, 格=s):
                self.assertIs(self.boards[名][1].slots[s], SlotState.OCCUPIED)

    def test_真正的未解锁格仍然是未解锁(self):
        from wechat_helper.board_detector import SlotState

        for 名, s in _未解锁格:
            with self.subTest(帧=名, 格=s):
                self.assertIs(self.boards[名][1].slots[s], SlotState.LOCKED)

    def test_已知雷神格都认成雷神(self):
        for 名, s, st in _雷神格:
            ident = self.boards[名][2][s]
            with self.subTest(帧=名, 格=s, 星=st):
                self.assertIsNotNone(ident)
                self.assertEqual(ident.hero, "雷神")

    def test_妲己与天使的格子不会被认成雷神(self):
        for 名, s in _别人格:
            ident = self.boards[名][2][s]
            with self.subTest(帧=名, 格=s):
                self.assertTrue(ident is None or ident.hero != "雷神")

    def test_星级要么读对要么读不出_绝不读错(self):
        """读成错的星级会让合成配错对；读不出只是这一格不参与配对。"""
        from wechat_helper.star_detector import StarDetector

        stars = StarDetector.build()
        for 名, s, st in _雷神格:
            frame, snap, ids = self.boards[名]
            got = stars.detect_board(frame, snap, ids, mirrored=True)[s]
            with self.subTest(帧=名, 格=s, 星=st):
                self.assertTrue(got is None or got.star == st, got)

    def test_雷神单独定了门槛(self):
        from wechat_helper.hero_detector import HERO_MATCH_THRESHOLDS

        self.assertGreaterEqual(HERO_MATCH_THRESHOLDS["雷神"], 0.62)

    def test_星级取材覆盖四个星级(self):
        import json

        entries = json.loads((_ROOT / "config" / "星级模板取材.json").read_text(encoding="utf-8"))
        self.assertEqual({e["星级"] for e in entries if e["英雄"] == "雷神"}, {1, 2, 3, 4})


class 左侧棋盘Tests(unittest.TestCase):
    """2026-10-09 使用者：新截图里左侧队友的雷神皮肤与自己的一样，左侧也可以当样本。

    左侧棋盘（当队长时是自己的）朝右，身份模板与星级取材各取了一份（1 星 idx1、2 星 idx8、
    3 星 idx5；星级取材 3 星另有 idx2、idx4）。**没有留出集**：同一帧里 3 星品字形的 idx2 与
    idx7 灰度分只有 0.49 / 0.42，识别不出来——只钉「认出来的不读错」。
    """

    _帧名 = "ScreenShot_2026-10-09_020709_812.png"
    _格 = {0: 1, 1: 1, 4: 3, 5: 3, 8: 2, 11: 1}

    @classmethod
    def setUpClass(cls) -> None:
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector
        from wechat_helper.star_detector import StarDetector

        cls.frame = Image.open(_DIR / cls._帧名).convert("RGB")
        board = BoardDetector.build().detect(cls.frame, mirrored=False)
        cls.ids = HeroDetector.build().identify_board(cls.frame, board, mirrored=False)
        cls.stars = StarDetector.build().detect_board(cls.frame, board, cls.ids, mirrored=False)

    def test_左侧的雷神格认成雷神_星级不读错(self):
        for 格, 星 in self._格.items():
            with self.subTest(格=格):
                ident = self.ids[格]
                self.assertIsNotNone(ident)
                self.assertEqual(ident.hero, "雷神")
                got = self.stars[格]
                self.assertTrue(got is None or got.star == 星, got)

    def test_左侧别的英雄不会被认成雷神(self):
        """3 号位（紫色小狐）、6 号位（深色大形态）、9、10 号位（蓝白）都不是雷神。"""
        for 格 in (3, 6, 9, 10):
            with self.subTest(格=格):
                ident = self.ids[格]
                self.assertTrue(ident is None or ident.hero != "雷神", ident)


if __name__ == "__main__":
    unittest.main()

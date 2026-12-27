# -*- coding: utf-8 -*-
"""主线历史关卡的画面读数。`留出_*.png` 没有参与取材（模板来自录像的其他帧）。"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper import page_signatures as ps
from wechat_helper.campaign_board import CampaignDetector, SLOT_CENTERS, same_level

_图 = Path(__file__).resolve().parents[1] / "用户游戏截图"
_样本 = _图 / "历史关卡"
_骑, _天, _幻, _妲, _蛇 = "死亡骑士", "天使", "幻天使", "妲己", "白蛇"

#: 人工看图标的；没列出的格子当时被特效盖住或还没开出来，必须读成 None。
_棋盘 = {
    "留出_234506": {0: (_骑, 1), 1: (_骑, 1), 3: (_妲, 1), 4: (_蛇, 1), 5: (_幻, 1), 6: (_骑, 1), 12: (_骑, 1)},
    "留出_234712": {0: (_骑, 2), 2: (_天, 1), 3: (_妲, 1), 4: (_蛇, 1), 6: (_骑, 2), 12: (_骑, 1)},
    "留出_235042": {0: (_妲, 1), 1: (_骑, 1), 2: (_骑, 1), 3: (_骑, 2), 4: (_蛇, 1), 5: (_骑, 3),
                   6: (_蛇, 1), 12: (_天, 1)},
    "留出_235142": {0: (_蛇, 1), 1: (_天, 3), 2: (_妲, 2), 3: (_蛇, 3), 4: (_蛇, 1), 5: (_骑, 3),
                   6: (_蛇, 1), 12: (_天, 2), 13: (_蛇, 1)},
}


def _开(name: str, 根: Path = _样本) -> Image.Image:
    return Image.open(根 / f"{name}.png").convert("RGB")


class 读数Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = CampaignDetector.build()

    def test_留出帧上的英雄与星级(self):
        for name, 应有 in _棋盘.items():
            with self.subTest(name):
                slots = self.d.battle(_开(name)).slots
                self.assertEqual(应有, {i: s for i, s in enumerate(slots) if s is not None})

    def test_开出来的格子都站着人时_地板不算空格(self):
        """实战帧：上排没开出来的那一格被特效扫过，曾被读成空格，于是满了还一直点召唤。"""
        self.assertFalse(self.d.battle(_开("留出_满格时地板像空格")).has_empty)

    def test_开局底排七格都是空的_上排不算空(self):
        b = self.d.battle(_开("战斗_355_开局"))
        self.assertEqual(("empty",) * 7, b.states[:7])
        self.assertNotIn("empty", b.states[7:])
        self.assertTrue(b.has_empty)
        self.assertEqual(0, b.hero_count)
        self.assertEqual(len(SLOT_CENTERS), len(b.slots))

    def test_费用红字就是买不起(self):
        self.assertFalse(self.d.battle(_开("留出_234620")).can_afford_summon)
        b = self.d.battle(_开("留出_235042"))
        self.assertEqual((True, False), (b.can_afford_summon, b.can_afford_upgrade))

    def test_有红点的宝箱才能领(self):
        for name, state, 数 in (
            ("选关列表_满血宝箱待领", "CAMPAIGN_LIST", 1), ("选关列表_357", "CAMPAIGN_LIST", 0),
            ("关卡详情_356_两个宝箱待领", "CAMPAIGN_INFO", 2), ("关卡详情_356", "CAMPAIGN_INFO", 0),
        ):
            with self.subTest(name):
                self.assertEqual(数, len(self.d.page(_开(name), state).chest_points))

    def test_详情页最右宝箱的落点避开合作邀请挂件(self):
        """浮着的「合作邀请」左沿在 x≈456，点宝箱正中会点进邀请弹框（实机 2026-12-27）。"""
        points = self.d.page(_开("关卡详情_356_两个宝箱待领"), "CAMPAIGN_INFO").chest_points
        self.assertTrue(points)
        self.assertTrue(all(x <= 440 for x, _ in points), points)

    def test_三星妲己认得出(self):
        """实机 2026-12-27：主线模板缺 3 星妲己，三组 3 星认不出或读成 2 星，永远不合。第 3 格取材，第 11 格留出；第 6 格是 2 星。"""
        slots = self.d.battle(_开("战斗_519_三星妲己")).slots
        for 格, 星 in ((3, 3), (11, 3), (6, 2)):
            with self.subTest(格=格):
                self.assertEqual(("妲己", 星), slots[格 - 1])

    def test_实机读出波次_两颗机关上下位置互换也认得(self):
        """实机 2026-12-28：斜杠只高 2 像素，波次整行读不出；爆燃在上、时钟在下，按固定位置认反了。"""
        盘 = self.d.battle(_开("战斗_519_三星妲己"))
        self.assertEqual((6, (49, 693), (49, 781)), (盘.wave, 盘.fire_point, 盘.clock_point))
        盘 = self.d.battle(_开("战斗_第5波_只剩爆燃"))
        self.assertEqual((5, (49, 781), None), (盘.wave, 盘.fire_point, 盘.clock_point))

    def test_红色箱体不是红点(self):
        """实机 2026-12-27：269 关第二个宝箱是红色的、血量没达成，曾被当成红点去点，弹出说明框后认不出而暂停。"""
        self.assertEqual((), self.d.page(_开("选关列表_红宝箱未达成"), "CAMPAIGN_LIST").chest_points)

    def test_同一关与下一关分得开(self):
        def mark(name):
            return self.d.page(_开(name), "CAMPAIGN_LIST").level_mark

        self.assertTrue(same_level(mark("留出_选关列表_356"), mark("留出_选关列表_356")))
        self.assertFalse(same_level(mark("留出_选关列表_356"), mark("选关列表_357")))
        self.assertTrue(same_level(None, mark("选关列表_357")), "读不到就当同一关：宁可早停")

    def test_首页三条横线随关卡名左右移也找得到(self):
        """取材是 472 关那张；另一个号是第 2 关，名字短，图标靠右约 16 像素。"""
        另一号 = _开("ScreenShot_2026-11-13_154618_510", _图 / "抖音窗口1113")
        x, y = self.d.page(另一号, "HOME").entry_point
        self.assertTrue(abs(x - 194) <= 3 and abs(y - 309) <= 3, (x, y))
        没有图标 = _开("01首页底部中间的国王图标点击进入国王视角", _图 / "装备洗炼")
        self.assertIsNone(self.d.page(没有图标, "HOME").entry_point)


class 页面签名Tests(unittest.TestCase):
    def test_各页各认各的(self):
        sigs = ps.load_page_signatures()
        c = ps.AnchorPageClassifier(sigs, ps.build_anchor_matcher(sigs))
        for name, state in (
            ("关卡详情_356_两个宝箱待领", "CAMPAIGN_INFO"),  # 说明气泡盖住了一个标题
            ("恭喜获得_盖在详情页_356", "CAMPAIGN_REWARD"),
            ("留出_恭喜获得_盖在详情页", "CAMPAIGN_REWARD"),
            ("留出_恭喜获得_盖在列表", "CAMPAIGN_REWARD"),
            ("留出_选关列表_356", "CAMPAIGN_LIST"),
            ("留出_235108", "CAMPAIGN_BATTLE"),
            ("选卡_大招", "UPGRADE_SELECTION"),
            ("选卡_额外技能", "UPGRADE_BONUS_SELECTION"),
            ("胜利_355", "DOUBLE_REWARD_CLAIMED"),
            ("首页_三条横线入口", "HOME"),
            ("首页_472_体力750", "HOME"),
            ("主线失败_472", "MAIN_DEFEAT"),
        ):
            with self.subTest(name):
                self.assertEqual(state, c.classify(_开(name)).state)


if __name__ == "__main__":
    unittest.main()

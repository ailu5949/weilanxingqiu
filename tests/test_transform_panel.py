# -*- coding: utf-8 -*-
"""点「变身术」之前按详情面板的立绘核对是不是打算变的那个英雄。

使用者 2026-12-27：主C被变掉「是不能接受的」。棋盘认错一次就会把主C点开，
面板左上角的立绘是另一条独立的证据。
"""
import unittest
from pathlib import Path

from PIL import Image

from tests.test_campaign_workflow import _台, _盘, SLOT_CENTERS
from wechat_helper.policy.battle_policy import MergeRules
from wechat_helper.policy.transform_policy import (
    HeroDetailSnapshot, TransformSettings, panel_disagrees,
)
from wechat_helper.team_workflow import (
    ACTION_CLOSE_HERO_DETAIL, ACTION_PICK_HERO, ACTION_TRANSFORM,
)
from wechat_helper.transform_detector import TransformButtonDetector

_根 = Path(__file__).resolve().parents[1] / "用户游戏截图"
_认得 = frozenset({"死亡骑士", "天使", "青蛇"})


def _面板(hero, button=(300, 700)):
    return HeroDetailSnapshot(button, hero=hero, known=_认得)


class 判据Tests(unittest.TestCase):
    def test_面板是别人就不对(self):
        self.assertTrue(panel_disagrees(_面板("天使"), "青蛇"))

    def test_本该认得出却认不出也不对(self):
        # 打算变青蛇，面板却谁都不像——多半是白蛇（没有它的立绘）。
        self.assertTrue(panel_disagrees(_面板(None), "青蛇"))

    def test_对得上或没有那个英雄的立绘就放行(self):
        self.assertFalse(panel_disagrees(_面板("青蛇"), "青蛇"))
        self.assertFalse(panel_disagrees(_面板(None), "妲己"))
        self.assertFalse(panel_disagrees(HeroDetailSnapshot((1, 2)), "青蛇"))
        self.assertFalse(panel_disagrees(None, "青蛇"))


class 立绘识别Tests(unittest.TestCase):
    def test_实拍面板认得出是谁(self):
        识别 = TransformButtonDetector.build()
        for 图, 英雄 in (
            ("历史关卡/英雄详情_472_变身术.png", "死亡骑士"),
            ("历史关卡/英雄详情_青蛇.png", "青蛇"),
            ("三个新英雄/变身术_点了天使_实机.png", "天使"),
            ("三个新英雄/变身术_点了安妮_实机未认出.png", "安妮"),
        ):
            with self.subTest(图):
                详情 = 识别.detect(Image.open(_根 / 图).convert("RGB"))
                self.assertEqual(英雄, 详情.hero)
                self.assertIn(英雄, 详情.known)


class 主线核对Tests(unittest.TestCase):
    def _台(self):
        台 = _台(规则=MergeRules(main_carry="白蛇", merge_priority=("青蛇", "死亡骑士")))
        台.e._transform = TransformSettings(per_battle=2, max_star=4, min_star=3)
        return 台

    def _盘(self):
        return _盘({0: ("白蛇", 3), 1: ("死亡骑士", 3), 2: ("青蛇", 3)}, 召唤=False, 强化=False)

    def _点开(self, 台):
        台.走("CAMPAIGN_BATTLE", battle=self._盘())
        return 台.走("CAMPAIGN_BATTLE", battle=self._盘())

    def test_面板立绘不是打算变的那个_关掉不花次数(self):
        台 = self._台()
        self.assertEqual(SLOT_CENTERS[2], self._点开(台).point)
        动作 = [台.名("HERO_DETAIL", detail=_面板(None)) for _ in range(3)]
        self.assertNotIn(ACTION_TRANSFORM, 动作)
        self.assertIn(ACTION_CLOSE_HERO_DETAIL, 动作)
        self.assertEqual(0, 台.e.transforms_used)

    def test_对不上的那一格本局不再点_改变别的(self):
        台 = self._台()
        self._点开(台)
        for _ in range(3):
            台.走("HERO_DETAIL", detail=_面板(None))
        点 = [i for i in (台.走("CAMPAIGN_BATTLE", battle=self._盘()) for _ in range(3))
              if i and i.action == ACTION_PICK_HERO]
        self.assertEqual(SLOT_CENTERS[1], 点[0].point)

    def test_立绘对得上照常变身(self):
        台 = self._台()
        self._点开(台)
        变 = 台.走("HERO_DETAIL", detail=_面板("青蛇"))
        self.assertEqual(ACTION_TRANSFORM, 变.action)
        self.assertEqual(1, 台.e.transforms_used)

    def test_一次没成不放弃整局_第二次没成才放弃(self):
        台 = self._台()
        动作 = [台.名("CAMPAIGN_BATTLE", battle=self._盘()) for _ in range(30)]
        self.assertEqual(2, 动作.count(ACTION_PICK_HERO))


if __name__ == "__main__":
    unittest.main()

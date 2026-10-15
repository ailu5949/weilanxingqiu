# -*- coding: utf-8 -*-
"""「请选择」面板上没有刷新按钮时，不许去点刷新（使用者 2026-10-16）。

使用者指着竞技场战斗里的「请选择」：没有刷新按钮。查下来合作模式也一样常见——
`cache/待处理/技能卡认不出/` 里 257 张 `UPGRADE_SELECTION` 有 208 张刷新那两个锚点一个
都没中（例：彩虹12层那几张）。原先 `UPGRADE_SELECTION` 一律 `can_refresh=True`，
想刷新时就去点登记的刷新坐标，而那个位置是战场——会点到英雄、弹出详情面板。

现在 runner 把「认成 `UPGRADE_SELECTION`、刷新锚点一个都没中」改写成
`UPGRADE_SELECTION_NO_REFRESH`；引擎在那一页上想刷新时先等
`UPGRADE_REFRESH_WAIT_FRAMES` 帧（按钮可能比卡晚一点画出来），还是没有就照优先级选。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.config import TeamMode
from wechat_helper.policy.skill_policy import SkillChoice, parse_skill_priorities
from wechat_helper.runtime import RuntimeController
from wechat_helper import team_workflow as tw

_截图 = Path(__file__).resolve().parents[1] / "用户游戏截图"


def _命中(相对路径: str):
    from wechat_helper.workflow import build_page_recognizer

    分类器, _ = build_page_recognizer()
    帧 = Image.open(_截图 / 相对路径).convert("RGB").resize((598, 1116))
    return 分类器.classify(帧)


class 刷新锚点Tests(unittest.TestCase):
    def test_竞技场那张没有刷新锚点(self):
        结果 = _命中("竞技场对战/战斗中选技能_没有刷新按钮.png")
        self.assertEqual("UPGRADE_SELECTION", 结果.state)
        self.assertFalse(set(结果.anchor_hits) & tw.UPGRADE_REFRESH_ANCHORS)

    def test_有刷新按钮的那张认得出刷新锚点(self):
        结果 = _命中("Windows图7_强化选择.png")
        self.assertEqual("UPGRADE_SELECTION", 结果.state)
        self.assertTrue(set(结果.anchor_hits) & tw.UPGRADE_REFRESH_ANCHORS)

    def test_锚点名字与签名对得上(self):
        from wechat_helper.page_signatures import load_page_signatures

        名字 = {a.name for a in load_page_signatures()["UPGRADE_SELECTION"].anchors}
        self.assertLessEqual(tw.UPGRADE_REFRESH_ANCHORS, 名字)


def _引擎():
    控 = RuntimeController()
    控.start()
    return tw.TeamWorkflowEngine(
        controller=控, team_mode=TeamMode.MEMBER_JOIN, min_confidence=0.88,
        skill_priorities=parse_skill_priorities(["甲_某英雄", "乙_某英雄"]),
    )


# 三张都不在表里 → 有刷新时会刷新。
_卡 = [SkillChoice(skill_name=n, hero_name="别人", card_index=i) for i, n in enumerate("丙丁戊")]


class 没有刷新按钮就不点刷新Tests(unittest.TestCase):
    def test_先等几帧_还没有就照优先级选(self):
        引擎 = _引擎()
        for _ in range(tw.UPGRADE_REFRESH_WAIT_FRAMES):
            self.assertIsNone(引擎.step(tw.UPGRADE_NO_REFRESH_STATE, 0.95, cards=_卡))
        intent = 引擎.step(tw.UPGRADE_NO_REFRESH_STATE, 0.95, cards=_卡)
        self.assertIn(intent.action, tw.ACTION_UPGRADE_CARDS)
        self.assertNotEqual(tw.ACTION_REFRESH_UPGRADE, intent.action)

    def test_等的时候刷新按钮出来了就照常刷新(self):
        引擎 = _引擎()
        self.assertIsNone(引擎.step(tw.UPGRADE_NO_REFRESH_STATE, 0.95, cards=_卡))
        intent = 引擎.step("UPGRADE_SELECTION", 0.95, cards=_卡)
        self.assertEqual(tw.ACTION_REFRESH_UPGRADE, intent.action)

    def test_本来就不想刷新时不等(self):
        引擎 = _引擎()
        有表里的 = [SkillChoice(skill_name="甲", hero_name="某英雄", card_index=1)]
        intent = 引擎.step(tw.UPGRADE_NO_REFRESH_STATE, 0.95, cards=有表里的)
        self.assertEqual(tw.ACTION_UPGRADE_CARDS[1], intent.action)

    def test_它也算战斗那一族(self):
        self.assertIn(tw.UPGRADE_NO_REFRESH_STATE, tw.TEAM_STATES)
        self.assertIn(tw.UPGRADE_NO_REFRESH_STATE, tw.FINISH_IN_PLACE_STATES)


if __name__ == "__main__":
    unittest.main()


class 下一张面板重新等Tests(unittest.TestCase):
    def test_选完一张之后下一张照样先等(self):
        引擎 = _引擎()
        for _ in range(tw.UPGRADE_REFRESH_WAIT_FRAMES + 1):
            引擎.step(tw.UPGRADE_NO_REFRESH_STATE, 0.95, cards=_卡)
        self.assertIsNone(引擎.step(tw.UPGRADE_NO_REFRESH_STATE, 0.95, cards=_卡))

# -*- coding: utf-8 -*-
"""矿鼠之家的纯逻辑决策：这一帧点什么、要不要去看一眼。不含任何图像识别代码。

整段的核心只有一句：**跟着底部那颗按钮走**。

实机截图 `ScreenShot_2026-07-29_021324` 证明了这颗按钮就是页面内的权威——7 个矿
都在挖的时候，底栏根本没有它，只剩「返回/好友/日志」。而 `有没有收的矿…` 与
`有闲置没有开采的矿…` 两张图里，同一个位置分别是「一键收矿」和「一键雇佣」。
"""
from __future__ import annotations

import unittest

from wechat_helper.config import MineSettings
from wechat_helper.policy.mine_policy import (
    MineAction,
    MineBadge,
    MineSnapshot,
    detour_due,
    next_mine_action,
    should_visit_mine,
)


def _settings(**kwargs) -> MineSettings:
    base = dict(
        auto_mine=True,
        check_interval_minutes=30,
        check_every_games=5,
        auto_buy_compass=False,
        daily_buy_quantity=0,
        gem_floor=500,
    )
    base.update(kwargs)
    return MineSettings(**base)


class NextMineActionTests(unittest.TestCase):
    """矿区页面这一帧点什么。"""

    def test_认出收矿按钮就点它(self):
        snapshot = MineSnapshot(button=MineAction.COLLECT, button_point=(280, 890))

        self.assertIs(next_mine_action(snapshot), MineAction.COLLECT)

    def test_认出雇佣按钮就点它(self):
        snapshot = MineSnapshot(button=MineAction.HIRE, button_point=(280, 890))

        self.assertIs(next_mine_action(snapshot), MineAction.HIRE)

    def test_底栏没按钮就离开(self):
        """7 个矿都在挖时按钮根本不出现，那就是「这一轮没事可做」。"""
        snapshot = MineSnapshot(button=None, button_point=None)

        self.assertIs(next_mine_action(snapshot), MineAction.LEAVE)

    def test_不预先编排先收后雇(self):
        """只有空坑、没有待收矿时必须直接雇佣。

        使用者的描述是「一键收矿，然后一键开采」，照字面把顺序写死的话，
        这个局面（截图 `有闲置没有开采的矿，需要一键雇佣`）会卡住——等一个
        永远不会出现的收矿按钮。顺序不用写：收完矿坑位空出来，按钮自己会变。
        """
        snapshot = MineSnapshot(button=MineAction.HIRE, button_point=(280, 890))

        self.assertIsNot(next_mine_action(snapshot), MineAction.LEAVE)
        self.assertIs(next_mine_action(snapshot), MineAction.HIRE)


class ShouldVisitMineTests(unittest.TestCase):
    """主城那个气泡决定要不要进去。"""

    def test_矿石气泡要进去(self):
        self.assertTrue(should_visit_mine(badge=MineBadge.ORE, auto_mine=True))

    def test_罗盘气泡要进去(self):
        self.assertTrue(should_visit_mine(badge=MineBadge.COMPASS, auto_mine=True))

    def test_没有气泡就不进去(self):
        self.assertFalse(should_visit_mine(badge=MineBadge.NONE, auto_mine=True))

    def test_自动采矿关掉时任何气泡都不进去(self):
        for badge in (MineBadge.NONE, MineBadge.COMPASS, MineBadge.ORE):
            with self.subTest(badge=badge):
                self.assertFalse(should_visit_mine(badge=badge, auto_mine=False))


class DetourDueTests(unittest.TestCase):
    """两个触发条件是「或」不是「且」——任一到点就该去看一眼。"""

    def test_到点就该绕道(self):
        self.assertTrue(
            detour_due(elapsed_seconds=30 * 60, games_since=0, settings=_settings())
        )

    def test_够局数也该绕道(self):
        self.assertTrue(
            detour_due(elapsed_seconds=0.0, games_since=5, settings=_settings())
        )

    def test_两个都不够就不绕道(self):
        self.assertFalse(
            detour_due(elapsed_seconds=60.0, games_since=1, settings=_settings())
        )

    def test_按局数填零时只看时间(self):
        settings = _settings(check_every_games=0)

        self.assertFalse(
            detour_due(elapsed_seconds=60.0, games_since=999, settings=settings)
        )
        self.assertTrue(
            detour_due(elapsed_seconds=30 * 60, games_since=0, settings=settings)
        )

    def test_自动采矿关掉时永远不绕道(self):
        settings = _settings(auto_mine=False)

        self.assertFalse(
            detour_due(elapsed_seconds=99999.0, games_since=999, settings=settings)
        )


if __name__ == "__main__":
    unittest.main()

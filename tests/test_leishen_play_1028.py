# -*- coding: utf-8 -*-
"""雷神合作打法（使用者 2026-10-28）。

1. 准备阶段（跳关）：棋盘招满后，有钱就先升级技能，再点「准备完成」；
2. 雷神要合时**从最低星合起**，哪怕主C还没有 3 星（冲三星对它不适用）；
3. 雷神全连着时**只动链条末端的**，不动拿掉就会断开的中间那个；
4. 主C攒够（场上 ≥ 数量、其中有一个 ≥ 星级）就**谁都不合**——空格招满，钱全留给升级。
   僵局也不破例：够了就不需要再开新格子。变身术照常用。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.battle_policy import (
    BattleSnapshot, HeroMergeRule, MergeRules, choose_battle_action, decide_merge,
)
from wechat_helper.policy.board_geometry import largest_group

# 格位（从上到下）：0 / 1 2 / 3 4 / 5 6 7 / 8 9 10 / 11。左列 1-3-5-8 上下相邻。


def _盘(**格) -> list:
    slots = [None] * 12
    for k, v in 格.items():
        slots[int(k[1:])] = v
    return slots


def _雷神规则(**多) -> MergeRules:
    return MergeRules(
        heroes={
            "雷神": HeroMergeRule(
                max_star=4, min_keep=5, merge_only_when_full=True,
                need_connected=True, relax_keep_when_stuck=True,
            ),
        },
        default_hero=HeroMergeRule(min_keep=0),
        merge_priority=("安妮", "雷神"),
        main_carry="雷神",
        **多,
    )


class 几何Tests(unittest.TestCase):
    def test_最大相连块(self):
        self.assertEqual(4, largest_group({1, 3, 5, 8}))
        self.assertEqual(1, largest_group({1, 8}))
        self.assertEqual(0, largest_group(set()))
        self.assertEqual(2, largest_group({1, 3, 7}))


class 雷神从最低星合起Tests(unittest.TestCase):
    def test_僵局里冲三星也先合低星雷神(self):
        # 坐满 7/7、没有别的能合；雷神 1 星一对、2 星一对，主C还没 3 星。
        slots = _盘(
            s0=("雷神", 2), s2=("雷神", 1), s7=("雷神", 2), s11=("雷神", 1),
            s1=("安妮", 1), s3=("剑仙", 2), s5=("暴风", 3),
        )
        d = decide_merge(slots, _雷神规则(), heroes_on_board=7, unlocked_slots=7)
        self.assertEqual((2, 11), d.pair)

    def test_别的英雄仍按冲三星先合高星(self):
        slots = _盘(
            s0=("安妮", 1), s2=("安妮", 1), s7=("剑仙", 2), s11=("剑仙", 2),
            s1=("雷神", 1),
        )
        d = decide_merge(slots, _雷神规则(), heroes_on_board=5, unlocked_slots=8)
        self.assertEqual((7, 11), d.pair)


class 只动链条末端Tests(unittest.TestCase):
    def test_四个雷神连成一串_不动中间的(self):
        # 1-3-5-8 一条竖线，全是 1 星；拿掉 3 与 5 会断成两截。
        slots = _盘(
            s1=("雷神", 1), s3=("雷神", 1), s5=("雷神", 1), s8=("雷神", 1),
            s0=("剑仙", 2), s2=("暴风", 3), s4=("天使", 2),
        )
        d = decide_merge(slots, _雷神规则(), heroes_on_board=7, unlocked_slots=7)
        self.assertIn(d.pair, {(1, 3), (1, 8), (5, 8)})

    def test_不相连的仍然最先动(self):
        slots = _盘(
            s1=("雷神", 1), s3=("雷神", 1), s5=("雷神", 1), s11=("雷神", 1),
            s0=("雷神", 1), s2=("暴风", 3), s4=("天使", 2),
        )
        # 0-1-3-5 一串，11 孤立：挑 11 与一个末端（0 或 5），不碰 1、3。
        d = decide_merge(slots, _雷神规则(), heroes_on_board=7, unlocked_slots=7)
        self.assertIn(11, d.pair)
        self.assertTrue({0, 5} & set(d.pair))


class 主C攒够后停合Tests(unittest.TestCase):
    _够 = dict(carry_enough_count=5, carry_enough_star=3)

    def _够了的盘(self):
        return _盘(
            s1=("雷神", 3), s3=("雷神", 1), s5=("雷神", 1), s8=("雷神", 2), s9=("雷神", 1),
            s0=("安妮", 1), s2=("安妮", 1),
        )

    def test_够了就谁都不合(self):
        d = decide_merge(self._够了的盘(), _雷神规则(**self._够), heroes_on_board=7, unlocked_slots=8)
        self.assertIsNone(d.pair)
        self.assertIn("攒够", d.reason)

    def test_僵局也不破例(self):
        d = decide_merge(self._够了的盘(), _雷神规则(**self._够), heroes_on_board=7, unlocked_slots=7)
        self.assertIsNone(d.pair)

    def test_够了以后坐满就升级技能(self):
        snap = BattleSnapshot(
            hero_count=7, unlocked_slots=7, occupied_slots=7,
            can_afford_summon=True, can_afford_upgrade=True, merge_pair=None,
        )
        self.assertEqual("upgrade", choose_battle_action(snap))

    def test_数量不够照常合(self):
        slots = self._够了的盘()
        slots[9] = None
        d = decide_merge(slots, _雷神规则(**self._够), heroes_on_board=6, unlocked_slots=8)
        self.assertEqual((0, 2), d.pair)

    def test_星级不够照常合(self):
        slots = self._够了的盘()
        slots[1] = ("雷神", 2)
        d = decide_merge(slots, _雷神规则(**self._够), heroes_on_board=7, unlocked_slots=8)
        self.assertEqual((0, 2), d.pair)

    def test_星级读不出的雷神也算数量(self):
        slots = self._够了的盘()
        slots[9] = ("雷神", None)
        d = decide_merge(slots, _雷神规则(**self._够), heroes_on_board=7, unlocked_slots=8)
        self.assertIsNone(d.pair)

    def test_没配就不介入(self):
        d = decide_merge(self._够了的盘(), _雷神规则(), heroes_on_board=7, unlocked_slots=8)
        self.assertEqual((0, 2), d.pair)


class 配置Tests(unittest.TestCase):
    def _读(self, 节):
        from wechat_helper.config import _parse_merge_rules
        return _parse_merge_rules({"场上英雄数下限": 5, "合成优先级": [], "英雄": {}, "主C": "雷神", **节})

    def test_可以不写(self):
        r = self._读({})
        self.assertEqual((0, 0), (r.carry_enough_count, r.carry_enough_star))

    def test_写了就读进来(self):
        r = self._读({"主C攒够后停合": {"数量": 5, "星级": 3}})
        self.assertEqual((5, 3), (r.carry_enough_count, r.carry_enough_star))

    def test_范围不对用中文名报错(self):
        from wechat_helper.config import ConfigError
        for 坏 in ({"数量": 13, "星级": 3}, {"数量": 5, "星级": 5}, {"数量": "5", "星级": 3}, [5, 3]):
            with self.subTest(坏=坏), self.assertRaisesRegex(ConfigError, "主C攒够后停合"):
                self._读({"主C攒够后停合": 坏})


class 准备阶段升级技能Tests(unittest.TestCase):
    def _引擎(self):
        from wechat_helper.config import TeamMode
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        c = RuntimeController()
        c.start()
        return TeamWorkflowEngine(controller=c, team_mode=TeamMode.MEMBER_JOIN, min_confidence=0.6)

    def _快照(self, **kw):
        底 = dict(
            hero_count=10, unlocked_slots=10, occupied_slots=10,
            can_afford_summon=True, can_afford_upgrade=True, ready_prompt=True,
        )
        底.update(kw)
        return BattleSnapshot(**底)

    def test_招满后有钱先升级技能(self):
        from wechat_helper.team_workflow import ACTION_OPEN_UPGRADE

        意图 = self._引擎().step("BATTLE", 0.95, battle=self._快照())
        self.assertEqual(ACTION_OPEN_UPGRADE, 意图.action)

    def test_没招满先召唤(self):
        from wechat_helper.team_workflow import ACTION_SUMMON_FAST

        意图 = self._引擎().step("BATTLE", 0.95, battle=self._快照(occupied_slots=8, hero_count=8))
        self.assertEqual(ACTION_SUMMON_FAST, 意图.action)

    def test_钱不够升级就点准备完成(self):
        from wechat_helper.team_workflow import ACTION_BATTLE_READY

        意图 = self._引擎().step("BATTLE", 0.95, battle=self._快照(can_afford_upgrade=False))
        self.assertEqual(ACTION_BATTLE_READY, 意图.action)

    def test_到点照点准备完成(self):
        from wechat_helper import team_workflow as tw

        引擎 = self._引擎()
        时刻 = [100.0]
        引擎._clock = lambda: 时刻[0]
        引擎.step("BATTLE", 0.95, battle=self._快照())
        时刻[0] += tw.READY_SUMMON_MAX_SECONDS + 1
        意图 = 引擎.step("BATTLE", 0.95, battle=self._快照())
        self.assertEqual(tw.ACTION_BATTLE_READY, 意图.action)


try:
    import PySide6  # noqa: F401

    HAS_QT = True
except ImportError:  # pragma: no cover
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 界面Tests(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        from tests.test_ui_mount import _role_presets, _temp_user_config
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_coop import CoopPage

        QApplication.instance() or QApplication([])
        self._presets = _role_presets()
        self._presets["队员"]["英雄合成规则"]["主C攒够后停合"] = {"数量": 5, "星级": 3}
        self._presets["队长"]["英雄合成规则"].pop("主C攒够后停合", None)
        self._page = CoopPage(load_document(_temp_user_config()), self._presets)

    def tearDown(self) -> None:
        self._page.deleteLater()
        from PySide6.QtCore import QEvent as _QEvent
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.sendPostedEvents(None, _QEvent.Type.DeferredDelete)

    def test_显示方案里的值(self) -> None:
        队员 = self._page.role_section("队员")
        self.assertEqual((5, 3), (队员._enough_count.value(), 队员._enough_star.value()))
        self.assertEqual(0, self._page.role_section("队长")._enough_count.value())

    def test_改了写回_改成不用就删掉这一项(self) -> None:
        from wechat_helper.config import _parse_merge_rules

        队员 = self._page.role_section("队员")
        队员._enough_star.setValue(4)
        self.assertEqual({"数量": 5, "星级": 4}, 队员._rules()["主C攒够后停合"])
        self.assertEqual(4, _parse_merge_rules(队员._rules()).carry_enough_star)
        队员._enough_count.setValue(0)
        self.assertNotIn("主C攒够后停合", 队员._rules())


if __name__ == "__main__":
    unittest.main()

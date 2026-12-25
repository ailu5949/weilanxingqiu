# -*- coding: utf-8 -*-
"""「出现几星后停合」与「主C／冲三星」（使用者 2026-09-30 拍板）。

由来是强袭：**同一时刻只有星级最高的那一个强袭会攻击**，其余强袭的星级不重要、
数量才重要。所以场上一旦有了 3 星强袭，就不该再合任何强袭——而现有四项表达不出
「出现过 3 星之后」这个条件：
- `最高星级` 管的是单个能到几星，2+2→3 照样会再合出第二个 3 星；
- `总星级上限` 靠星级之和，而未激活的强袭星级常常读不出（按 0 计），会系统性地放行。

另一条游戏规则：**第一个 3 星不是主C时，第二个合出来的 3 星一定是主C**。于是在
主C还没有 3 星之前优先合 2 星升 3 星，其次合 1 星，而不是按英雄优先级。
已有 3 星的对子升到的是 4 星，不会为了冲三星而提前。主C有 3 星就回到平常排序。
"""
from __future__ import annotations

import unittest

from tests.test_config import _VALID_RUNTIME_PAYLOAD, _load_payload, _valid_preset
from wechat_helper.config import ConfigError
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge

_不满 = {"heroes_on_board": 8, "unlocked_slots": 10, "board_full": False, "board_stuck": False}
_僵局 = {"heroes_on_board": 8, "unlocked_slots": 8, "board_full": True, "board_stuck": True}


class 出现几星后停合Tests(unittest.TestCase):
    _规则 = MergeRules(heroes={"强袭": HeroMergeRule(min_keep=0, stop_after_star=3)})

    def test_场上有三星就不再合(self) -> None:
        d = decide_merge([("强袭", 3), ("强袭", 1), ("强袭", 1)], self._规则, **_不满)
        self.assertIsNone(d.pair, d.reason)
        self.assertTrue(any("出现3星后停合" in r for r in d.rejected), d.rejected)

    def test_还没有三星时照常合(self) -> None:
        d = decide_merge([("强袭", 2), ("强袭", 1), ("强袭", 1)], self._规则, **_不满)
        self.assertEqual((1, 2), d.pair)

    def test_星级读不出的不算出现过(self) -> None:
        """未激活强袭常常读不出星级；读不出就不能当成「已经有 3 星」。"""
        d = decide_merge([("强袭", None), ("强袭", 1), ("强袭", 1)], self._规则, **_不满)
        self.assertEqual((1, 2), d.pair)

    def test_僵局破例与盲合都守住它(self) -> None:
        """它挡的是不可逆的后果，与「最少保留」等同列——僵局也不许碾过去。"""
        明 = decide_merge(
            [("强袭", 3), ("强袭", 1), ("强袭", 1), ("海王", 4)], self._规则, **_僵局
        )
        self.assertNotEqual((1, 2), 明.pair, 明.reason)
        盲 = decide_merge(
            [("强袭", 3), ("强袭", None), ("强袭", None), ("海王", 4)], self._规则, **_僵局
        )
        self.assertNotEqual((1, 2), 盲.pair, 盲.reason)

    def test_零表示不限(self) -> None:
        d = decide_merge(
            [("强袭", 3), ("强袭", 1), ("强袭", 1)],
            MergeRules(heroes={"强袭": HeroMergeRule(min_keep=0)}),
            **_不满,
        )
        self.assertEqual((1, 2), d.pair)


class 主C冲三星Tests(unittest.TestCase):
    _顺序 = ("妲己", "天使", "强袭")

    def _规则(self, 主C: str) -> MergeRules:
        零保留 = HeroMergeRule(min_keep=0)
        return MergeRules(
            heroes={h: 零保留 for h in self._顺序},
            merge_priority=self._顺序,
            main_carry=主C,
        )

    def test_主C还没三星时先合高星(self) -> None:
        """优先级上妲己在前，但天使那一对是 2 星——冲三星时先合它。"""
        d = decide_merge(
            [("妲己", 1), ("妲己", 1), ("天使", 2), ("天使", 2)], self._规则("强袭"), **_不满
        )
        self.assertEqual((2, 3), d.pair, d.reason)
        self.assertIn("冲三星", d.reason)

    def test_主C有了三星就回到平常的排序(self) -> None:
        d = decide_merge(
            [("妲己", 1), ("妲己", 1), ("天使", 2), ("天使", 2), ("强袭", 3)],
            self._规则("强袭"),
            **_不满,
        )
        self.assertEqual((0, 1), d.pair, d.reason)
        self.assertNotIn("冲三星", d.reason)

    def test_没设主C时行为不变(self) -> None:
        d = decide_merge(
            [("妲己", 1), ("妲己", 1), ("天使", 2), ("天使", 2)], self._规则(""), **_不满
        )
        self.assertEqual((0, 1), d.pair, d.reason)

    def test_同星级之间仍按合成优先级(self) -> None:
        d = decide_merge(
            [("天使", 2), ("天使", 2), ("妲己", 2), ("妲己", 2)], self._规则("强袭"), **_不满
        )
        self.assertEqual((2, 3), d.pair, d.reason)


class 配置解析Tests(unittest.TestCase):
    @staticmethod
    def _加载(**改动):
        preset = _valid_preset("队长")
        rules = preset["英雄合成规则"]
        英雄改动 = 改动.pop("英雄", None)
        if 英雄改动 is not None:
            rules["英雄"] = 英雄改动
        rules.update(改动)
        return _load_payload(
            _VALID_RUNTIME_PAYLOAD.copy(), presets={"队长": preset}
        ).roles["队长"].merge_rules

    @staticmethod
    def _英雄(**额外):
        base = {"最高星级": 4, "最少保留": 1, "总星级上限": 0, "棋盘未满不合成": False}
        base.update(额外)
        return base

    def test_不写停合就是不限(self) -> None:
        """老方案文件里没有这一项，升级后必须照常读得进来。"""
        rules = self._加载(英雄={"强袭": self._英雄()})
        self.assertEqual(0, rules.for_hero("强袭").stop_after_star)

    def test_读得到停合(self) -> None:
        rules = self._加载(英雄={"强袭": self._英雄(出现几星后停合=3)})
        self.assertEqual(3, rules.for_hero("强袭").stop_after_star)

    def test_停合取值越界报错(self) -> None:
        for bad in (-1, 5, "3", True):
            with self.subTest(取值=bad):
                with self.assertRaises(ConfigError):
                    self._加载(英雄={"强袭": self._英雄(出现几星后停合=bad)})

    def test_主C可缺省也读得到(self) -> None:
        self.assertEqual("", self._加载().main_carry)
        self.assertEqual("强袭", self._加载(主C="强袭").main_carry)

    def test_主C必须是字符串(self) -> None:
        for bad in (1, ["强袭"], None):
            with self.subTest(取值=bad):
                with self.assertRaises(ConfigError):
                    self._加载(主C=bad)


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
        self._presets["队员"]["英雄合成规则"]["主C"] = "强袭"
        self._page = CoopPage(load_document(_temp_user_config()), self._presets)

    def tearDown(self) -> None:
        self._page.deleteLater()
        # deleteLater 只是排队：不刷掉就每个用例漏一个活窗口，后面的用例越跑越慢。
        from PySide6.QtCore import QEvent as _QEvent
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.sendPostedEvents(None, _QEvent.Type.DeferredDelete)

    def test_主C下拉框显示方案里的值(self) -> None:
        self.assertEqual("强袭", self._page.role_section("队员")._main_carry.currentText())
        self.assertEqual("（不用）", self._page.role_section("队长")._main_carry.currentText())

    def test_改成不用会写回空串(self) -> None:
        section = self._page.role_section("队员")
        section._main_carry.setCurrentText("（不用）")
        self.assertEqual("", section._rules()["主C"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

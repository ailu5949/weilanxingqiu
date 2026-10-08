# -*- coding: utf-8 -*-
"""逐英雄的「需要相连」开关（使用者 2026-10-08）。

雷神的电弧只在**相连**（上下左右相邻）时才有，越多相连越好。所以开着它的英雄，
已经相连的个体合成／变身的优先级放到最低——先合、先变不相连的，相连排在星级
与合成优先级之前；实在只剩相连的才动它们。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules, decide_merge
from wechat_helper.policy.board_geometry import POSITIONS, connected_indexes, neighbours
from wechat_helper.policy.transform_policy import pick_transform_slot

# 格位号（右侧棋盘从上到下）：
#   0
#   1 2
#   3 4
#   5 6 7      ← 8 在 5 正下方、9 在 6 正下方、10 在 7 正下方
#   8 9 10
#     11       ← 11 在 9 正下方。0 与 11 在空盘上都是孤立的
_雷 = ("雷神", 1)
_空 = None


def _盘(**格) -> list:
    slots = [None] * 12
    for k, v in 格.items():
        slots[int(k[1:])] = v
    return slots


def _规则(**英雄) -> MergeRules:
    # default_hero 的「最少保留」放到 0：这里测的是排序，不是保留数。
    return MergeRules(
        heroes=英雄, merge_priority=("雷神", "安妮"), default_hero=HeroMergeRule(min_keep=0)
    )


class 几何Tests(unittest.TestCase):
    def test_格位坐标与棋盘检测那份一致(self):
        from wechat_helper.board_detector import CANDIDATE_SLOTS

        self.assertEqual(POSITIONS, tuple(CANDIDATE_SLOTS))

    def test_上下左右相邻_斜向不算(self):
        self.assertEqual(set(neighbours(6)), {4, 7, 5, 9})  # 中列：上 4、下 9、左 5、右 7
        self.assertNotIn(3, neighbours(6))
        self.assertEqual(set(neighbours(0)), {1})

    def test_只有旁边还有同英雄才算相连(self):
        slots = _盘(s5=_雷, s6=_雷, s11=_雷)
        self.assertEqual(connected_indexes(slots, "雷神"), frozenset({5, 6}))

    def test_星级读不出的同英雄也算连着(self):
        slots = _盘(s5=("雷神", None), s6=("雷神", 2))
        self.assertEqual(connected_indexes(slots, "雷神"), frozenset({5, 6}))


class 合成Tests(unittest.TestCase):
    def test_开着相连_先合不相连的那一对(self):
        """雷神 5/6 相连、0 与 11 孤立。同星级四个里先挑两个孤立的（0、11）。"""
        slots = _盘(s5=_雷, s6=_雷, s0=_雷, s11=_雷)
        d = decide_merge(slots, _规则(雷神=HeroMergeRule(need_connected=True)))
        self.assertEqual(set(d.pair), {0, 11})
        self.assertIn("挑的是不相连的两个", d.reason)

    def test_没开相连时与从前一样_按下标(self):
        slots = _盘(s5=_雷, s6=_雷, s0=_雷, s11=_雷)
        d = decide_merge(slots, _规则())
        self.assertEqual(d.pair, (0, 5))  # 按下标：0、5 是前两个

    def test_相连排在英雄优先级之前(self):
        """雷神优先级最高，但它的两个都是相连的；安妮一对不相连——先合安妮。"""
        slots = _盘(s5=_雷, s6=_雷, s0=("安妮", 1), s11=("安妮", 1))
        d = decide_merge(slots, _规则(雷神=HeroMergeRule(need_connected=True)))
        self.assertEqual(set(d.pair), {0, 11})

    def test_相连排在星级之前(self):
        """1 星雷神孤立一对，2 星雷神相连一对：先合 1 星（平常是低星优先，这里是同一结论，
        所以反过来再测一遍——孤立的 2 星对压过相连的 1 星对）。"""
        slots = _盘(s0=("雷神", 2), s11=("雷神", 2), s5=_雷, s6=_雷)
        d = decide_merge(slots, _规则(雷神=HeroMergeRule(need_connected=True)))
        self.assertEqual(set(d.pair), {0, 11})  # 孤立的 2 星对，而不是相连的 1 星对

    def test_只剩相连的也还是会合_说明理由(self):
        slots = _盘(s5=_雷, s6=_雷)
        d = decide_merge(slots, _规则(雷神=HeroMergeRule(min_keep=0, need_connected=True)))
        self.assertEqual(set(d.pair), {5, 6})
        self.assertIn("已没有不相连的可合", d.reason)

    def test_别的英雄不受影响(self):
        slots = _盘(s5=("安妮", 1), s6=("安妮", 1))
        d = decide_merge(slots, _规则(雷神=HeroMergeRule(need_connected=True)))
        self.assertEqual(set(d.pair), {5, 6})
        self.assertNotIn("相连", d.reason)


class 变身术Tests(unittest.TestCase):
    def _pick(self, slots, **kw):
        return pick_transform_slot(
            slots, "强袭", min_star=3, max_star=3, priority=("雷神", "安妮"), **kw
        )

    def test_先变不相连的(self):
        slots = _盘(s5=("雷神", 3), s6=("雷神", 3), s11=("雷神", 3))
        self.assertEqual(self._pick(slots, need_connected=["雷神"]), 11)

    def test_相连排在星级与优先级之前(self):
        """相连的 3 星雷神 与 孤立的 3 星安妮：安妮优先级更靠后本来就先变；
        再把安妮换成孤立的 3 星雷神之外的情形——孤立者先变，哪怕优先级靠前。"""
        slots = _盘(s5=("雷神", 3), s6=("雷神", 3), s11=("安妮", 3))
        self.assertEqual(self._pick(slots, need_connected=["雷神"]), 11)

    def test_只有相连的时照样会变(self):
        slots = _盘(s5=("雷神", 3), s6=("雷神", 3))
        self.assertIn(self._pick(slots, need_connected=["雷神"]), (5, 6))

    def test_没传时与从前一样(self):
        slots = _盘(s5=("雷神", 3), s6=("雷神", 3), s11=("安妮", 3))
        # 优先级「从后往前变」：安妮排在雷神后面，先变安妮
        self.assertEqual(self._pick(slots), 11)


class 配置Tests(unittest.TestCase):
    def _parse(self, extra):
        from wechat_helper.config import _parse_hero_rule

        base = {"最高星级": 4, "最少保留": 0, "总星级上限": 0, "棋盘未满不合成": False}
        return _parse_hero_rule("雷神", {**base, **extra})

    def test_可以不写_默认关(self):
        self.assertFalse(self._parse({}).need_connected)

    def test_写了就读进来(self):
        self.assertTrue(self._parse({"需要相连": True}).need_connected)

    def test_不是布尔就报错并用中文名(self):
        from wechat_helper.config import ConfigError

        with self.assertRaises(ConfigError) as ctx:
            self._parse({"需要相连": "是"})
        self.assertIn("需要相连", str(ctx.exception))


class 界面Tests(unittest.TestCase):
    def test_每个英雄一行都有相连开关_且写回配置(self):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:  # pragma: no cover
            self.skipTest("没装 PySide6")
        from wechat_helper.ui.widget_hero_rules import FIELD_NEED_CONNECTED, HeroRulesTable

        QApplication.instance() or QApplication([])
        rules = {"英雄": {}}
        table = HeroRulesTable(rules)
        self.addCleanup(table.deleteLater)
        hero = "雷神"
        self.assertIn(hero, table._rows)  # noqa: SLF001
        table._rows[hero]["connect"].setChecked(True)  # noqa: SLF001

        self.assertTrue(rules["英雄"][hero][FIELD_NEED_CONNECTED])
        # 从灰行转成真实小节时四项一起写，配置仍然合法
        from wechat_helper.config import _parse_hero_rule

        self.assertTrue(_parse_hero_rule(hero, rules["英雄"][hero]).need_connected)



class 僵局放宽最少保留Tests(unittest.TestCase):
    """逐英雄开关「僵局放宽最少保留」（使用者 2026-10-09）。

    剑仙、强袭数量一到就出战斗力，「最少保留」是它们的全部意义，僵局里也不该合掉（宁可卡住，
    2026-09-06 拍板）；雷神的优先级是相连、星级、数量，棋盘坐满而格子没开满时，为开格子合掉它
    是值得的——实机上雷神配了「最少保留=3」、场上只有 3 个、棋盘只开了 7 格且坐满，整局卡死。
    """

    _满 = dict(heroes_on_board=4, unlocked_slots=4)

    def _决策(self, **规则):
        slots = [("雷神", 1), ("雷神", 1), ("雷神", 1), ("海王", 2)]
        return decide_merge(
            slots,
            MergeRules(
                heroes={"雷神": HeroMergeRule(min_keep=3, **规则)},
                default_hero=HeroMergeRule(min_keep=0),
            ),
            **self._满,
        )

    def test_默认关_僵局里最少保留照旧守着(self):
        d = self._决策()
        self.assertIsNone(d.pair, d.reason)
        self.assertIn("最少保留", d.reason)

    def test_打开后僵局里让位于开格子(self):
        d = self._决策(relax_keep_when_stuck=True)
        self.assertEqual(d.pair, (0, 1), d.reason)
        self.assertTrue(d.forced)
        self.assertIn("破例", d.reason)

    def test_不是僵局时照样守着最少保留(self):
        """放宽只管僵局：棋盘没坐满时「最少保留」仍然挡着。"""
        slots = [("雷神", 1), ("雷神", 1), ("雷神", 1), None]
        d = decide_merge(
            slots,
            MergeRules(
                heroes={"雷神": HeroMergeRule(min_keep=3, relax_keep_when_stuck=True)},
                default_hero=HeroMergeRule(min_keep=0),
            ),
            heroes_on_board=3,
            unlocked_slots=4,
        )
        self.assertIsNone(d.pair, d.reason)

    def test_放宽的只是最少保留_最高星级照样守着(self):
        slots = [("雷神", 3), ("雷神", 3), ("海王", 2), ("雪姬", 1)]
        d = decide_merge(
            slots,
            MergeRules(
                heroes={"雷神": HeroMergeRule(max_star=3, min_keep=0, relax_keep_when_stuck=True)},
            ),
            **self._满,
        )
        self.assertIsNone(d.pair, d.reason)

    def test_盲拖也跟着放宽(self):
        slots = [("雷神", None), ("雷神", None), ("海王", 4), ("雪姬", 4)]
        d = decide_merge(
            slots,
            MergeRules(heroes={"雷神": HeroMergeRule(min_keep=3, relax_keep_when_stuck=True)}),
            **self._满,
        )
        self.assertEqual(d.pair, (0, 1), d.reason)

    def test_配置里可以不写_写了就读进来(self):
        from wechat_helper.config import ConfigError, _parse_hero_rule

        base = {"最高星级": 4, "最少保留": 3, "总星级上限": 0, "棋盘未满不合成": False}
        self.assertFalse(_parse_hero_rule("雷神", dict(base)).relax_keep_when_stuck)
        self.assertTrue(
            _parse_hero_rule("雷神", {**base, "僵局放宽最少保留": True}).relax_keep_when_stuck
        )
        with self.assertRaises(ConfigError) as ctx:
            _parse_hero_rule("雷神", {**base, "僵局放宽最少保留": 1})
        self.assertIn("僵局放宽最少保留", str(ctx.exception))

    def test_界面里有这个开关(self):
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:  # pragma: no cover
            self.skipTest("没装 PySide6")
        from wechat_helper.ui.widget_hero_rules import FIELD_RELAX_KEEP, HeroRulesTable

        QApplication.instance() or QApplication([])
        rules = {"英雄": {}}
        table = HeroRulesTable(rules)
        self.addCleanup(table.deleteLater)
        table._rows["雷神"]["relax"].setChecked(True)  # noqa: SLF001
        self.assertTrue(rules["英雄"]["雷神"][FIELD_RELAX_KEEP])

if __name__ == "__main__":
    unittest.main()

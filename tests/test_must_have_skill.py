# -*- coding: utf-8 -*-
"""必抢技能：打了标记的技能值得花掉本局唯一那次刷新去找它。

## 它解决什么

强化选卡原来只有一条规则：三张卡里排名最靠前的那张会被选中；**只有三张都不在
表里时**才刷新。于是「我最想要的那个技能」和「我勉强能接受的那个技能」在程序
眼里完全一样——只要三张里蹦出来一个排名第 20 的，那次刷新机会就再也用不掉了，
而排第 1 的那个这一局根本没机会出现。

标记把这件事说出来：**打了标 = 值得为它刷一次**。

## 存法：给条目加 `★` 前缀，不另开一个键

    "技能优先级": ["★风如刀刃_暴风", "千刃横飞_暴风", "冰核爆炸_雪姬"]

理由是**标记跟着条目走**。另开一个 `必抢技能` 数组的话，两处得同步：在界面上
把一条拖走、删掉、或者换个角色，另一份不跟着改就会留下一个「标了一个已经不在
表里的技能」的悬空引用——而它的表现是每局白烧一次刷新，日志安静。这与
`config.MERGE_PRIORITY_LEGACY_KEY` 那次「两个名字都写时静默取一个」是同一类。

**老条目一个字都不用改**：正则里那个 `★` 是可选的，没打标的条目解析结果与从前
逐字相同，现有方案文件照常读得进来。

## 三条不变式（下面每一条都各有用例钉着）

1. **打了标的压过普通顺序**——哪怕它排在表底。这是标记的全部意义。
2. **一张都没认出来时仍然不刷新**。刷新是「这三张我都不想要」才该用的手段，
   而这里是**不知道**它们是什么，换一批同样读不出的卡是白白花掉本局唯一一次
   机会。这条闸原来就有，加标记不许把它拆掉。
3. **满星额外技能面板（`can_refresh=False`）永远不产生刷新意图**。那一页没有
   刷新按钮，点在一个不存在的按钮上什么都不会发生，流程会原地卡住。

## 认得出的卡里没有标记的，就算刷

三张里只认出两张、两张都没打标时**照刷**。剩下那张有可能正是打了标的那个，
但认不出的卡本来就**选不了**（`choose_skill` 只能按位置产出动作，它没有办法
知道第三张是什么），所以「认不出」在这里只能等同于「不是它」。这与
`upgrade_detector` 那句「认不出的常见原因是模板库里没有这个技能，而那是永久的」
是同一个立场。

## 打了标却没有卡片模板 = 每局白烧一次刷新

普通条目缺模板只是「永远轮不到」（`skill_catalog.entries_without_templates`
早就在报了）；打了标的缺模板要糟一档——它**每局都会触发一次刷新**去找一个
永远认不出来的东西。所以 `--check` 与诊断页把这一类单独拎出来说，而不是混在
原来那 14 条里。
"""
from __future__ import annotations

import unittest

from wechat_helper.policy.skill_policy import (
    MUST_HAVE_MARK,
    SkillChoice,
    SkillPriority,
    choose_skill,
    format_skill_entry,
    parse_skill_priorities,
    split_skill_entry,
)


def _卡(skill: str, hero: str, index: int) -> SkillChoice:
    return SkillChoice(skill_name=skill, hero_name=hero, card_index=index)


class 解析Tests(unittest.TestCase):
    def test_没打标的条目解析结果与从前逐字相同(self) -> None:
        """向后兼容是这个存法能成立的前提：现有方案文件不做任何迁移。"""
        (item,) = parse_skill_priorities(["千刃横飞_暴风"])

        self.assertEqual(("千刃横飞", "暴风", 1), (item.skill_name, item.hero_name, item.rank))
        self.assertFalse(item.must_have)

    def test_前缀星号解析成必抢(self) -> None:
        (item,) = parse_skill_priorities([f"{MUST_HAVE_MARK}千刃横飞_暴风"])

        self.assertEqual(("千刃横飞", "暴风"), (item.skill_name, item.hero_name))
        self.assertTrue(item.must_have)

    def test_标记不进技能名(self) -> None:
        """技能名要拿去和卡片模板文件名比，混进一个 ★ 就永远匹配不上。"""
        (item,) = parse_skill_priorities([f"{MUST_HAVE_MARK}千刃横飞_暴风"])

        self.assertNotIn(MUST_HAVE_MARK, item.skill_name)
        self.assertNotIn(MUST_HAVE_MARK, item.hero_name)

    def test_星号只能在最前面(self) -> None:
        """夹在名字中间的 ★ 一律报错，不许悄悄当成名字的一部分。

        放行的话「千刃★横飞_暴风」会被当成一个谁也认不出的技能名，配了不生效
        而且不报错——正是这个项目一路在消灭的那种失效。
        """
        for bad in ("千刃★横飞_暴风", "千刃横飞_暴★风", "千刃横飞_暴风★"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_skill_priorities([bad])

    def test_打标与没打标的同一条算重复(self) -> None:
        """去重看的是技能身份，与标没标无关：两条只有第一条起作用。"""
        with self.assertRaises(ValueError) as ctx:
            parse_skill_priorities(["千刃横飞_暴风", f"{MUST_HAVE_MARK}千刃横飞_暴风"])

        self.assertIn("第 2 条", str(ctx.exception))

    def test_拆与拼是一对互逆(self) -> None:
        for entry, key, marked in (
            ("千刃横飞_暴风", "千刃横飞_暴风", False),
            (f"{MUST_HAVE_MARK}千刃横飞_暴风", "千刃横飞_暴风", True),
        ):
            with self.subTest(entry=entry):
                self.assertEqual((key, marked), split_skill_entry(entry))
                self.assertEqual(entry, format_skill_entry(key, marked))


class 选卡Tests(unittest.TestCase):
    """`千刃横飞` 打了标但排在**最后**——普通顺序会选 `装甲巨熊`。"""

    def setUp(self) -> None:
        self.priorities = parse_skill_priorities(
            ["装甲巨熊_安妮", "冰川延滞_雪姬", f"{MUST_HAVE_MARK}千刃横飞_暴风"]
        )

    def test_打了标的压过普通顺序(self) -> None:
        decision = choose_skill(
            [_卡("装甲巨熊", "安妮", 0), _卡("千刃横飞", "暴风", 2)],
            self.priorities,
            refresh_used=False,
        )

        self.assertEqual(("select", 2), (decision.action, decision.card_index))
        self.assertFalse(decision.refresh_used, "选中不该消耗刷新机会")

    def test_没出现就刷新_哪怕别的卡在表里(self) -> None:
        """**这一条是整个功能**：老逻辑在这里会直接选 `装甲巨熊`、永不刷新。"""
        decision = choose_skill(
            [_卡("装甲巨熊", "安妮", 0), _卡("冰川延滞", "雪姬", 1)],
            self.priorities,
            refresh_used=False,
        )

        self.assertEqual(("refresh", None, True), (decision.action, decision.card_index, decision.refresh_used))

    def test_两种刷新的理由必须分开说(self) -> None:
        """一个是照设计走、一个多半是表配窄了或缺模板，行动完全不同。

        共用一句话会把排查引偏——与 `pause_orphan_state` 和 `pause_unknown_state`
        必须分开说是同一条。理由里带上必抢技能的名字，是因为「配了个没有卡片模板
        的必抢技能」的现场证据就是这一行每局出现一次。
        """
        必抢没出现 = choose_skill(
            [_卡("装甲巨熊", "安妮", 0)], self.priorities, refresh_used=False
        )
        全不在表里 = choose_skill(
            [_卡("御剑", "剑仙", 0)],
            parse_skill_priorities(["装甲巨熊_安妮"]),
            refresh_used=False,
        )

        self.assertIn("千刃横飞_暴风", 必抢没出现.reason)
        self.assertNotEqual(必抢没出现.reason, 全不在表里.reason)
        self.assertTrue(全不在表里.reason)

    def test_选中时不带刷新理由(self) -> None:
        decision = choose_skill(
            [_卡("千刃横飞", "暴风", 0)], self.priorities, refresh_used=False
        )

        self.assertEqual("", decision.reason)

    def test_刷过之后退回老逻辑(self) -> None:
        """每局只有一次机会。刷完还是没等到，就在表里挑最靠前的那张。"""
        decision = choose_skill(
            [_卡("装甲巨熊", "安妮", 0), _卡("冰川延滞", "雪姬", 1)],
            self.priorities,
            refresh_used=True,
        )

        self.assertEqual(("select", 0), (decision.action, decision.card_index))

    def test_刷过之后打了标的出现了照样优先(self) -> None:
        decision = choose_skill(
            [_卡("装甲巨熊", "安妮", 0), _卡("千刃横飞", "暴风", 1)],
            self.priorities,
            refresh_used=True,
        )

        self.assertEqual(("select", 1), (decision.action, decision.card_index))

    def test_多个标记时按表里的先后挑(self) -> None:
        """「多个都行」是使用者拍板的。同时出现两个打标的，靠顺序分胜负。"""
        priorities = parse_skill_priorities(
            [f"{MUST_HAVE_MARK}冰川延滞_雪姬", "装甲巨熊_安妮", f"{MUST_HAVE_MARK}千刃横飞_暴风"]
        )

        decision = choose_skill(
            [_卡("千刃横飞", "暴风", 0), _卡("冰川延滞", "雪姬", 2)],
            priorities,
            refresh_used=False,
        )

        self.assertEqual(("select", 2), (decision.action, decision.card_index))

    def test_多个标记里出现任意一个就不刷新(self) -> None:
        priorities = parse_skill_priorities(
            [f"{MUST_HAVE_MARK}冰川延滞_雪姬", f"{MUST_HAVE_MARK}千刃横飞_暴风"]
        )

        decision = choose_skill(
            [_卡("千刃横飞", "暴风", 1)], priorities, refresh_used=False
        )

        self.assertEqual("select", decision.action)

    def test_一张都没认出来时仍然不刷新(self) -> None:
        """**加标记不许把这道闸拆掉。** 这里是「不知道它们是什么」，不是「都不想要」。"""
        decision = choose_skill([], self.priorities, refresh_used=False)

        self.assertEqual(("select", 0, False), (decision.action, decision.card_index, decision.refresh_used))

    def test_满星额外技能面板绝不刷新(self) -> None:
        """那一页没有刷新按钮，点下去什么都不会发生，流程原地卡住。

        而且 `refresh_used` 必须原样回填——满星面板压根没用掉本局那次机会。
        """
        decision = choose_skill(
            [_卡("装甲巨熊", "安妮", 0)],
            self.priorities,
            refresh_used=False,
            can_refresh=False,
        )

        self.assertEqual(("select", 0, False), (decision.action, decision.card_index, decision.refresh_used))

    def test_一条标记都没配时行为与从前一模一样(self) -> None:
        """没人用这个功能的话，这套代码在决策上必须是透明的。"""
        普通 = parse_skill_priorities(["冰川延滞_雪姬", "装甲巨熊_安妮"])

        表里有 = choose_skill(
            [_卡("冰川延滞", "雪姬", 1)], 普通, refresh_used=False
        )
        表里没有 = choose_skill(
            [_卡("御剑", "剑仙", 0)], 普通, refresh_used=False
        )

        self.assertEqual(("select", 1), (表里有.action, 表里有.card_index))
        self.assertEqual("refresh", 表里没有.action)


class 最好一张排在后半段Tests(unittest.TestCase):
    """使用者 2026-10-09：认得出的最好一张也排在表的后半段，就先刷新。"""

    def test_后半段先刷新_刷过就选(self) -> None:
        表 = parse_skill_priorities(["甲_乙", "丙_乙", "丁_乙", "戊_乙"])
        卡 = [_卡("戊", "乙", 1)]

        先 = choose_skill(卡, 表, refresh_used=False)
        后 = choose_skill(卡, 表, refresh_used=True)

        self.assertEqual("refresh", 先.action)
        self.assertEqual(("select", 1), (后.action, 后.card_index))

    def test_前半段直接选(self) -> None:
        表 = parse_skill_priorities(["甲_乙", "丙_乙", "丁_乙", "戊_乙"])

        self.assertEqual(
            "select", choose_skill([_卡("丙", "乙", 2)], 表, refresh_used=False).action
        )

    def test_满星面板不刷(self) -> None:
        表 = parse_skill_priorities(["甲_乙", "丙_乙", "丁_乙", "戊_乙"])

        d = choose_skill([_卡("戊", "乙", 1)], 表, refresh_used=False, can_refresh=False)

        self.assertEqual(("select", 1), (d.action, d.card_index))


class 缺卡片模板Tests(unittest.TestCase):
    """打了标却没有卡片模板 = 每局白烧一次刷新，比普通条目缺模板糟一档。"""

    def test_条目带着标记也认得出有没有模板(self) -> None:
        """`skill_catalog` 拿条目字符串去比模板文件名，标记必须先摘掉。

        不摘的话打了标的条目**每一条都会被报成「缺卡片模板」**——一个确信的错答，
        而使用者会照着去补一张本来就有的图。
        """
        from wechat_helper.skill_catalog import (
            entries_without_templates,
            scan_card_templates,
        )

        有模板 = scan_card_templates()[0]

        self.assertEqual((), entries_without_templates([f"{MUST_HAVE_MARK}{有模板}"]))

    def test_有模板未进优先级不会被标记搅乱(self) -> None:
        from wechat_helper.skill_catalog import (
            scan_card_templates,
            templates_not_configured,
        )

        全部 = scan_card_templates()

        剩下 = templates_not_configured([f"{MUST_HAVE_MARK}{key}" for key in 全部])

        self.assertEqual((), 剩下)

    def test_check_把必抢缺模板单独拎出来说(self) -> None:
        """混在原来那 14 条里的话，「每局白烧一次刷新」这件事没人看得见。"""
        from wechat_helper.app import preflight_check

        report = preflight_check()

        self.assertIn("必抢技能", report)
        self.assertIn("必抢技能缺卡片模板", report)
        for role in report["技能优先级条数"]:
            self.assertIn(role, report["必抢技能"])
            self.assertIn(role, report["必抢技能缺卡片模板"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

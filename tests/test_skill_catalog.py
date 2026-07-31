# -*- coding: utf-8 -*-
"""技能目录，以及「配了却永远选不上」这个静默失效的出口。

强化面板认卡靠 `技能/提取卡片/{英雄}/{技能名}_{英雄名}.png` 这些卡片模板。
`UpgradeCardDetector._match` 对库里没有的技能返回 `None`（且刻意有「领先幅度」门槛，
防止拿一个相近技能的名字去查优先级、选出本不该选的卡）。

于是**优先级 TXT 里配了一个没有卡片模板的技能，那一条永远轮不到**：程序照跑、日志
安静，只是那张卡每次都被判成「认不出」。这与难度层缺字模是同一类失效——而实测量级
大得多：出厂的两份优先级各 25 条，其中 14 条没有模板。

`upgrade_detector` 的模块说明本来就写着「认不出的常见原因是模板库里没有这个技能，
而这是永久的」。本模块把这句话变成一个可以查、可以在界面上看见的东西。

**权威是卡片模板目录本身，不是另建一份清单。** 与难度层不同：难度层的层名是游戏事实、
除了字模没有别的来源，所以需要一份手工维护的 JSON；技能则是「有模板才可能被选中」，
模板目录既是权威也自维护，另建清单只会多一处会漂移的东西。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from wechat_helper import skill_catalog
from wechat_helper.skill_catalog import SkillStatus

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ShippedTemplatesTests(unittest.TestCase):
    """出厂卡片模板的实际情况。这些断言用「至少」而不是精确值——补模板是常态。"""

    def setUp(self):
        self.keys = skill_catalog.scan_card_templates()

    def test_finds_the_shipped_card_templates(self):
        self.assertGreaterEqual(len(self.keys), 24)

    def test_every_key_is_skill_underscore_hero(self):
        for key in self.keys:
            with self.subTest(key=key):
                self.assertEqual(key.count("_"), 1)
                skill, hero = key.split("_")
                self.assertTrue(skill and hero)

    def test_keys_are_sorted_for_a_stable_interface(self):
        """目录遍历顺序不保证一致；不排序的话两次打开界面列表次序可能不同。"""
        self.assertEqual(list(self.keys), sorted(self.keys))

    def test_groups_by_hero(self):
        grouped = skill_catalog.skills_by_hero()

        self.assertIn("暴风", grouped)
        self.assertIn("千刃横飞_暴风", grouped["暴风"])
        # 每个技能只出现在自己英雄那一组里。
        for hero, keys in grouped.items():
            for key in keys:
                self.assertTrue(key.endswith(f"_{hero}"), f"{key} 归到了 {hero} 组")


class MissingTemplateTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        (self.root / "暴风").mkdir()
        (self.root / "暴风" / "千刃横飞_暴风.png").write_bytes(b"")

    def tearDown(self):
        self._dir.cleanup()

    def test_entry_with_a_template_is_selectable(self):
        self.assertIs(
            skill_catalog.classify_skill("千刃横飞_暴风", card_root=self.root),
            SkillStatus.SELECTABLE,
        )

    def test_entry_without_a_template_is_flagged(self):
        """没有模板的技能配了也选不上，界面必须标出来而不是让人以为它在生效。"""
        self.assertIs(
            skill_catalog.classify_skill("混天绫_哪吒", card_root=self.root),
            SkillStatus.NO_TEMPLATE,
        )

    def test_lists_the_entries_that_can_never_be_chosen(self):
        missing = skill_catalog.entries_without_templates(
            ("千刃横飞_暴风", "混天绫_哪吒", "冰核巨化_雪姬"), card_root=self.root
        )

        self.assertEqual(missing, ("混天绫_哪吒", "冰核巨化_雪姬"))

    def test_keeps_the_configured_order(self):
        """报告里的顺序要和 TXT 里一致，方便对着文件逐行核对。"""
        missing = skill_catalog.entries_without_templates(
            ("乙_未知", "甲_未知"), card_root=self.root
        )

        self.assertEqual(missing, ("乙_未知", "甲_未知"))

    def test_missing_card_root_degrades_instead_of_raising(self):
        """模板目录不存在时返回空目录、不抛异常。

        它只是界面的参考数据；真正因为缺模板而失败的是 `UpgradeCardDetector.build`，
        那里该报错。这里抛异常只会让配置界面打不开。
        """
        with self.assertLogs("wechat_helper.skill_catalog", level="WARNING"):
            keys = skill_catalog.scan_card_templates(card_root=self.root / "不存在")

        self.assertEqual(keys, ())


class UnconfiguredTemplateTests(unittest.TestCase):
    """反方向的缺口：有卡片模板、认得出，但没写进优先级表。

    这一类**不是错误**，是使用者的选择——所以只提示、不告警。但值得说出来：它们
    不需要任何新素材，把名字加进表里就能用；而出厂配置里整个「河掌柜」都属于这一类，
    也就是说河掌柜的卡认得出、却永远不会被主动选中。

    与「配了但没模板」刚好互补，两边合起来才说得清「表里这些能不能用、库里那些用没用上」。
    """

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.root = Path(self._dir.name)
        (self.root / "暴风").mkdir()
        for name in ("千刃横飞_暴风", "风起云涌_暴风"):
            (self.root / "暴风" / f"{name}.png").write_bytes(b"")

    def tearDown(self):
        self._dir.cleanup()

    def test_lists_templates_that_are_not_in_the_priority_table(self):
        unused = skill_catalog.templates_not_configured(
            ("千刃横飞_暴风",), card_root=self.root
        )

        self.assertEqual(unused, ("风起云涌_暴风",))

    def test_returns_empty_when_every_template_is_configured(self):
        unused = skill_catalog.templates_not_configured(
            ("千刃横飞_暴风", "风起云涌_暴风"), card_root=self.root
        )

        self.assertEqual(unused, ())

    def test_result_is_sorted_for_a_stable_report(self):
        unused = skill_catalog.templates_not_configured((), card_root=self.root)

        self.assertEqual(list(unused), sorted(unused))

    def test_the_two_gaps_are_complementary_on_the_shipped_assets(self):
        """出厂素材上跑一遍，确认两个缺口算的是不同方向的东西。"""
        from wechat_helper.config import load_runtime_config

        entries = tuple(
            f"{item.skill_name}_{item.hero_name}"
            for item in load_runtime_config().roles["队长"].skill_priorities
        )
        missing = set(skill_catalog.entries_without_templates(entries))
        unused = set(skill_catalog.templates_not_configured(entries))

        self.assertEqual(missing & unused, set(), "同一条不可能既配了又没配")
        # 「配了的」减去「配了但没模板的」，应当正好是「配了且有模板的」，
        # 而它与「没配的模板」合起来就是全部模板。
        self.assertEqual(
            (set(entries) - missing) | unused,
            set(skill_catalog.scan_card_templates()),
        )


# 原先这里有 `PriorityFileTests` 与 `WritePriorityFileTests`，守着优先级 TXT 的读写
# （含「注释头逐字节保留」）。技能表搬进 `用户设置.json` 之后那两个函数已删除，
# 顺序的读写归 `config.py` 与配置界面管，用例在 `tests/test_skill_policy.py`。


if __name__ == "__main__":
    unittest.main()

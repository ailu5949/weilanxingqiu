# -*- coding: utf-8 -*-
"""配置界面「机关技能」子页签：勾选技能、调城墙血量阈值，写进方案的「机关技能」一节。

两个技能都没勾 = 整节删掉（配置里「整节可缺 = 不用」）。写出来的内容必须能被
`config._parse_mechanism_plan` 读回去。
"""
from __future__ import annotations

import unittest

from tests.test_ui_mount import HAS_QT, _app, _role_presets, _temp_user_config


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 机关技能页签Tests(unittest.TestCase):
    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_coop import CoopPage

        _app()
        self._presets = _role_presets()
        for preset in self._presets.values():
            preset.pop("机关技能", None)
        self._page = CoopPage(load_document(_temp_user_config()), self._presets)

    def tearDown(self) -> None:
        self._page.deleteLater()
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication

        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_两个角色都有这一页(self):
        for role in ("队长", "队员"):
            tabs = self._page.role_section(role).sub_tabs()
            self.assertIn("机关技能", [tabs.tabText(i) for i in range(tabs.count())])

    def test_没配时全不勾(self):
        c = self._page.role_section("队员").mechanism_controls()
        self.assertFalse(any(sw.isChecked() for sw in c["switch"].values()))

    def test_勾选并改阈值写进方案且能被配置解析(self):
        from wechat_helper.config import _parse_mechanism_plan

        section = self._page.role_section("队员")
        c = section.mechanism_controls()
        c["switch"]["定格时钟"].setChecked(True)
        c["below"]["定格时钟"].setValue(50)
        c["drop"]["定格时钟"].setValue(8)
        c["guard"].setValue(30)
        saved = section._preset["机关技能"]
        self.assertEqual(saved["定格时钟"], {"城墙血量低于": 0.5, "十秒内掉血超过": 0.08})
        self.assertNotIn("爆燃改装", saved)
        plan = _parse_mechanism_plan(saved, "测试")
        self.assertAlmostEqual(plan.rules["定格时钟"].hp_below, 0.5)
        self.assertEqual(plan.opening_guard, 30.0)

    def test_全取消勾选就删掉整节(self):
        section = self._page.role_section("队长")
        c = section.mechanism_controls()
        c["switch"]["爆燃改装"].setChecked(True)
        self.assertIn("机关技能", section._preset)
        c["switch"]["爆燃改装"].setChecked(False)
        self.assertNotIn("机关技能", section._preset)

    def test_读已有方案时回填(self):
        presets = self._presets
        presets["队员"]["机关技能"] = {
            "开局保护秒数": 12,
            "爆燃改装": {"城墙血量低于": 0.9, "十秒内掉血超过": 0.05},
        }
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_coop import CoopPage

        page = CoopPage(load_document(_temp_user_config()), presets)
        try:
            c = page.role_section("队员").mechanism_controls()
            self.assertTrue(c["switch"]["爆燃改装"].isChecked())
            self.assertFalse(c["switch"]["定格时钟"].isChecked())
            self.assertEqual(c["below"]["爆燃改装"].value(), 90)
            self.assertEqual(c["drop"]["爆燃改装"].value(), 5)
            self.assertEqual(c["guard"].value(), 12)
        finally:
            page.deleteLater()


if __name__ == "__main__":
    unittest.main()

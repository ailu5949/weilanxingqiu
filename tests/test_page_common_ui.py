# -*- coding: utf-8 -*-
"""配置界面「通用」页（用户设置「日常任务 → 通用」一节）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests._live_config import live_user_payload

try:  # pragma: no cover
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


def _文档(节=None):
    from wechat_helper.config_io import load_document

    payload = live_user_payload()
    payload.setdefault("日常任务", {}).pop("通用", None)
    if 节 is not None:
        payload["日常任务"]["通用"] = 节
    path = Path(tempfile.mkdtemp()) / "用户设置.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return load_document(path)


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 通用页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _页(self, 节=None):
        from wechat_helper.ui.page_common import CommonPage

        self.doc = _文档(节)
        页 = CommonPage(self.doc)
        self.addCleanup(页.deleteLater)
        return 页

    def test_没有这一节时显示默认值_且不往配置里写(self):
        页 = self._页()
        self.assertEqual((False,) * 4, 页.values())
        self.assertNotIn("通用", self.doc.data.get("日常任务", {}))

    def test_读出配置里的值(self):
        节 = {"星球矿场扫荡": True, "遗迹夺宝扫荡": False,
              "自动强化一次": False, "自动洗炼一次": True}
        self.assertEqual((True, False, False, True), self._页(节).values())

    def test_拨一项就把整节写全_并算未保存(self):
        页 = self._页()
        收到 = []
        页.changed.connect(lambda: 收到.append(1))
        页.set_planet_mine(True)

        self.assertEqual(
            {"星球矿场扫荡": True, "遗迹夺宝扫荡": False,
             "自动强化一次": False, "自动洗炼一次": False},
            self.doc.data["日常任务"]["通用"],
        )
        self.assertEqual(1, len(收到))

    def test_每一项都写得回去(self):
        页 = self._页()
        页.set_relic_hunt(True)
        页.set_enhance_once(True)
        页.set_reforge_once(True)
        节 = self.doc.data["日常任务"]["通用"]
        self.assertEqual(
            (True, True, True),
            (节["遗迹夺宝扫荡"], 节["自动强化一次"], 节["自动洗炼一次"]),
        )

    def test_改完能用真解析器存下去(self):
        from wechat_helper.config_io import save_document

        页 = self._页()
        页.set_planet_mine(True)
        save_document(self.doc)

    def test_通用是日常任务页里的一个子页签(self):
        """**2026-10-06 从左侧导航挪进来**（使用者）：这几样跟着日常任务那一趟走，
        配置也住在「日常任务」那一节里面——放成同级菜单会让人以为它是另一条流水线。"""
        from wechat_helper.ui import main_window

        self.assertNotIn("common", [k for k, _ in main_window._NAV_ITEMS])

    def test_日常任务默认展示通用页签(self):
        from wechat_helper.ui.page_daily import DailyPage
        page = DailyPage(_文档())
        self.addCleanup(page.deleteLater)
        self.assertEqual("通用", page._sub_tabs.tabText(0))
        self.assertIs(page.common_page(), page._sub_tabs.currentWidget())


if __name__ == "__main__":
    unittest.main()

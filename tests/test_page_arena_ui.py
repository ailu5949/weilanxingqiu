# -*- coding: utf-8 -*-
"""配置界面「竞技场」页（用户设置「竞技场」一节）。"""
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
    payload.pop("竞技场", None)
    if 节 is not None:
        payload["竞技场"] = 节
    path = Path(tempfile.mkdtemp()) / "用户设置.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return load_document(path)


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 竞技场页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _页(self, 节=None):
        from wechat_helper.ui.page_arena import ArenaPage

        self.doc = _文档(节)
        页 = ArenaPage(self.doc)
        self.addCleanup(页.deleteLater)
        return 页

    def test_没有这一节时显示默认值_且不往配置里写(self):
        页 = self._页()
        self.assertEqual((False, 60, True, 0), 页.values())
        self.assertNotIn("竞技场", self.doc.data)

    def test_读出配置里的值(self):
        节 = {"启用": True, "检查间隔分钟": 30, "快速战斗": False, "每天买票次数": 2, "竞技扫荡": False}
        self.assertEqual((True, 30, False, 2), self._页(节).values())

    def test_拨一项就把整节写全_并算未保存(self):
        页 = self._页()
        收到 = []
        页.changed.connect(lambda: 收到.append(1))
        页.set_enabled(True)
        self.assertEqual(
            {"启用": True, "检查间隔分钟": 60, "快速战斗": True, "每天买票次数": 0, "竞技扫荡": False},
            self.doc.data["竞技场"],
        )
        self.assertEqual(1, len(收到))

    def test_每一项都写得回去(self):
        页 = self._页()
        页.set_interval(15)
        页.set_quick_battle(False)
        页.set_buy_per_day(3)
        self.assertEqual((15, False, 3), (
            self.doc.data["竞技场"]["检查间隔分钟"], self.doc.data["竞技场"]["快速战斗"],
            self.doc.data["竞技场"]["每天买票次数"],
        ))

    def test_竞技扫荡置灰(self):
        """待实现：开了也不生效，所以界面上不让开。"""
        self.assertFalse(self._页().sweep_switch().isEnabled())

    def test_改完能用真解析器存下去(self):
        from wechat_helper.config_io import save_document

        页 = self._页()
        页.set_enabled(True)
        save_document(self.doc)

    def test_导航里竞技场排在日常任务那一组后面(self):
        """日常任务 → 通用 → 竞技场：前两个是同一趟绕道的两部分（「通用」那几样
        跟着日常任务走、配置也住在它那一节里），竞技场是另一条流水线。"""
        from wechat_helper.ui import main_window

        键 = [k for k, _ in main_window._NAV_ITEMS]
        self.assertLess(键.index("daily"), 键.index("arena"))
        self.assertLess(键.index("common"), 键.index("arena"))


if __name__ == "__main__":
    unittest.main()

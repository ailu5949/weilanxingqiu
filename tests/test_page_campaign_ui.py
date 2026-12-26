# -*- coding: utf-8 -*-
"""配置界面「主线关卡」页（用户设置「历史关卡」一节）。"""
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


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 主线关卡页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _页(self, 节=None):
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_campaign import CampaignPage

        payload = live_user_payload()
        if 节 is not None:
            payload["历史关卡"] = 节
        path = Path(tempfile.mkdtemp()) / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.doc = load_document(path)
        页 = CampaignPage(self.doc)
        self.addCleanup(页.deleteLater)
        return 页

    def test_没有这一节时显示默认值_且不往配置里写(self):
        页 = self._页()
        self.assertEqual((False, 3, 0), (页._enabled.isChecked(), 页._attempts.value(), 页._battles.value()))
        self.assertNotIn("历史关卡", self.doc.data)

    def test_拨一项就把整节写全_三项都写得回去_并算未保存(self):
        页 = self._页()
        收到 = []
        页.changed.connect(lambda: 收到.append(1))
        页._enabled.setChecked(True)
        缺省 = {"领取双倍奖励": False, "宠物第几波全放": 0}
        self.assertEqual({"启用": True, "推图方式": "历史关卡", "每关最多打几次": 3, "最多打几局": 0, **缺省},
                         self.doc.data["历史关卡"])
        页._attempts.setValue(5)
        页._battles.setValue(9)
        self.assertEqual({"启用": True, "推图方式": "历史关卡", "每关最多打几次": 5, "最多打几局": 9, **缺省},
                         self.doc.data["历史关卡"])
        self.assertEqual(3, len(收到))

    def test_选推主线写进配置(self):
        页 = self._页()
        页._mode.setCurrentText("主线")
        self.assertEqual("主线", self.doc.data["历史关卡"]["推图方式"])

    def test_选用哪份方案写进配置并能存下去(self):
        from wechat_helper.config_io import save_document

        页 = self._页()
        self.assertEqual("跟随合作模式", 页._scheme.currentText())
        页._scheme.setCurrentText("队长")
        self.assertEqual("队长", self.doc.data["历史关卡"]["使用方案"])
        save_document(self.doc)

    def test_机关宠物与双倍写进配置并能存下去(self):
        from wechat_helper.config import load_runtime_config
        from wechat_helper.config_io import save_document

        页 = self._页()
        页._double.setChecked(True)
        页._pet.setValue(4)
        when, wave = 页._skills["定格时钟"]
        when.setCurrentText("按波次")
        wave.setValue(5)
        页._skills["爆燃改装"][0].setCurrentText("怪物靠近城墙8格")
        节 = self.doc.data["历史关卡"]
        self.assertEqual((True, 4, {"时机": "按波次", "第几波": 5}, "怪物靠近城墙8格"),
                         (节["领取双倍奖励"], 节["宠物第几波全放"], 节["定格时钟"], 节["爆燃改装"]["时机"]))
        save_document(self.doc)

    def test_改完能用真解析器存下去(self):
        from wechat_helper.config_io import save_document

        self._页({"启用": False, "每关最多打几次": 2, "最多打几局": 1})._enabled.setChecked(True)
        save_document(self.doc)

    def test_导航里有这一页(self):
        from wechat_helper.ui import main_window

        self.assertIn("主线关卡", [t for _, t in main_window._NAV_ITEMS])


if __name__ == "__main__":
    unittest.main()

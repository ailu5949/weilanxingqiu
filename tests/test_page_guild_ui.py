# -*- coding: utf-8 -*-
"""配置界面「工会任务」页（用户设置「工会任务」一节）。"""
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
    payload.pop("工会任务", None)
    if 节 is not None:
        payload["工会任务"] = 节
    path = Path(tempfile.mkdtemp()) / "用户设置.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return load_document(path)


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 工会任务页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _页(self, 节=None):
        from wechat_helper.ui.page_guild import GuildPage

        self.doc = _文档(节)
        页 = GuildPage(self.doc)
        self.addCleanup(页.deleteLater)
        return 页

    def test_没有这一节时显示默认值_且不往配置里写(self):
        页 = self._页()
        self.assertEqual((False, False, False), 页.values())
        self.assertNotIn("工会任务", self.doc.data)

    def test_读出配置里的值(self):
        节 = {"领取任务奖励": True, "每日捐献": False, "美人鱼砍价": True}
        self.assertEqual((True, False, True), self._页(节).values())

    def test_拨一项就把整节写全_并算未保存(self):
        页 = self._页()
        收到 = []
        页.changed.connect(lambda: 收到.append(1))
        页.set_claim_tasks(True)

        self.assertEqual(
            {"领取任务奖励": True, "每日捐献": False, "美人鱼砍价": False, "砍价时间": 0,
             "检查间隔分钟": 120,
             "迷宫寻宝": {"领取任务奖励": False, "领取礼包": False, "检查间隔分钟": 120}},
            self.doc.data["工会任务"],
        )
        self.assertEqual(1, len(收到))

    def test_迷宫寻宝三项写得回去_且不污染外层键(self):
        页 = self._页()
        页.set_maze(True, True, 60)
        节 = self.doc.data["工会任务"]
        self.assertEqual(
            {"领取任务奖励": True, "领取礼包": True, "检查间隔分钟": 60}, 节["迷宫寻宝"])
        self.assertFalse(any(k.startswith("迷宫:") for k in 节))
        页.reload_from_document()
        self.assertEqual((True, True, 60), 页.maze_values())

    def test_每一项都写得回去(self):
        页 = self._页()
        页.set_donate(True)
        页.set_bargain(True)
        节 = self.doc.data["工会任务"]
        self.assertEqual((True, True), (节["每日捐献"], 节["美人鱼砍价"]))

    def test_领奖检查间隔可读取修改并保存(self):
        from wechat_helper.config_io import save_document
        page = self._页({"领取任务奖励": True, "每日捐献": False, "美人鱼砍价": False,
                         "检查间隔分钟": 45})
        self.assertEqual(45, page.claim_interval_value())
        page.set_claim_interval(120)
        self.assertEqual(120, self.doc.data["工会任务"]["检查间隔分钟"])
        save_document(self.doc)

    def test_改完能用真解析器存下去(self):
        from wechat_helper.config_io import save_document

        页 = self._页()
        页.set_bargain(True)
        save_document(self.doc)

    def test_导航里工会任务与日常任务同级_排在它那一组后面(self):
        """使用者 2026-10-05 指定：**同级菜单**，不是日常任务的子项。"""
        from wechat_helper.ui import main_window

        键 = [k for k, _ in main_window._NAV_ITEMS]
        self.assertIn("guild", 键)
        self.assertLess(键.index("daily"), 键.index("guild"))

    def test_砍价时间选得出来也写得回去(self):
        """使用者 2026-10-06：砍价是公会里所有人一起砍，砍得越晚价格越低，
        所以要能把自己这一刀留到晚上。"""
        页 = self._页()
        页.set_bargain_hour(20)

        self.assertEqual(20, 页.bargain_hour())
        self.assertEqual(20, self.doc.data["工会任务"]["砍价时间"])

    def test_选单里有立即购买与一到二十四点(self):
        页 = self._页()
        self.assertEqual(0, 页.bargain_hour(), "默认是立即购买")
        页.set_bargain_hour(24)
        self.assertEqual(24, 页.bargain_hour())

    def test_钻石捐献要在界面上说清楚(self):
        """**自动花钻石的开关必须当面说**，不能只写在配置文件的说明里。"""
        from wechat_helper.ui import page_guild

        with open(page_guild.__file__, encoding="utf-8") as f:
            源 = f.read()
        self.assertIn("钻石", 源)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""被顶号之后重新登录：页面识别、引擎流程、配置、界面接线。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper import page_signatures as ps
from wechat_helper.actions import ActionOutcome
from wechat_helper.policy.relogin_policy import ReloginSettings
from wechat_helper.relogin_workflow import (
    ACTION_CLOSE_ANNOUNCEMENT,
    ACTION_CONFIRM_KICKED,
    ACTION_ENTER_GAME,
    ENTER_WAIT_SECONDS,
    MAX_ENTER_CLICKS,
    ReloginEngine,
)
from wechat_helper.runtime import RuntimeController, RuntimeState

_样本 = Path(__file__).resolve().parents[1] / "用户游戏截图" / "顶号重连"


class _钟:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _引擎(enabled=True, minutes=10):
    钟 = _钟()
    控 = RuntimeController()
    控.start()
    return ReloginEngine(controller=控, settings=ReloginSettings(enabled, minutes), clock=钟), 钟, 控


def _走(e, state):
    i = e.step(state, 0.95)
    if i is not None:
        e.notify_result(i, ActionOutcome.EXECUTED)
    return i


class 页面识别Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sigs = ps.load_page_signatures()
        cls.c = ps.AnchorPageClassifier(sigs, ps.build_anchor_matcher(sigs))

    def test_三张样本各认各的(self):
        for 名, 状态 in (("被顶号提示", "KICKED_OFFLINE"), ("登录页公告", "LOGIN_ANNOUNCEMENT"),
                        ("登录页进入游戏", "LOGIN_PAGE")):
            with self.subTest(名):
                r = self.c.classify(Image.open(_样本 / f"{名}.png").convert("RGB"))
                self.assertEqual(状态, r.state)
                self.assertGreaterEqual(r.confidence, 0.88)

    def test_公告弹框不会被当成登录页(self):
        r = self.c.classify(Image.open(_样本 / "登录页公告.png").convert("RGB"))
        self.assertNotEqual("LOGIN_PAGE", r.state)


class 引擎流程Tests(unittest.TestCase):
    def test_没开时暂停并说明(self):
        e, _钟_, 控 = _引擎(enabled=False)
        self.assertIsNone(e.step("KICKED_OFFLINE", 0.95))
        self.assertIs(RuntimeState.PAUSED, 控.state)
        self.assertEqual("pause_relogin_off", 控.last_action)

    def test_等够分钟数才点确定(self):
        e, 钟, _ = _引擎(minutes=10)
        self.assertIsNone(_走(e, "KICKED_OFFLINE"))
        钟.t = 599
        self.assertIsNone(_走(e, "KICKED_OFFLINE"))
        钟.t = 601
        self.assertEqual(ACTION_CONFIRM_KICKED, _走(e, "KICKED_OFFLINE").action)

    def test_零分钟立刻点(self):
        e, _, _ = _引擎(minutes=0)
        self.assertEqual(ACTION_CONFIRM_KICKED, _走(e, "KICKED_OFFLINE").action)

    def test_等待期间一帧认不出不重置计时(self):
        e, 钟, _ = _引擎(minutes=10)
        _走(e, "KICKED_OFFLINE")
        钟.t = 300
        e.idle("UNKNOWN")
        钟.t = 601
        self.assertIsNotNone(_走(e, "KICKED_OFFLINE"))

    def test_回到游戏里计时清掉(self):
        e, 钟, _ = _引擎(minutes=10)
        _走(e, "KICKED_OFFLINE")
        e.idle("MAIN_CITY")
        钟.t = 601
        self.assertIsNone(_走(e, "KICKED_OFFLINE"))  # 重新起算

    def test_公告点空白处_进入游戏最多三下且隔开(self):
        e, 钟, _ = _引擎()
        self.assertEqual(ACTION_CLOSE_ANNOUNCEMENT, _走(e, "LOGIN_ANNOUNCEMENT").action)
        点 = []
        for _ in range(10):
            i = _走(e, "LOGIN_PAGE")
            if i:
                点.append(i.action)
            钟.t += ENTER_WAIT_SECONDS + 0.1
        self.assertEqual([ACTION_ENTER_GAME] * MAX_ENTER_CLICKS, 点)

    def test_一直停在登录页就暂停(self):
        e, 钟, 控 = _引擎()
        for _ in range(MAX_ENTER_CLICKS):
            _走(e, "LOGIN_PAGE")
            钟.t += ENTER_WAIT_SECONDS + 0.1
        e.step("LOGIN_PAGE", 0.95)
        self.assertIs(RuntimeState.PAUSED, 控.state)

    def test_点击的间隔内不重复点(self):
        e, 钟, _ = _引擎()
        _走(e, "LOGIN_PAGE")
        钟.t += 3
        self.assertIsNone(e.step("LOGIN_PAGE", 0.95))


class 配置Tests(unittest.TestCase):
    def test_落点登记且在合理位置(self):
        j = json.loads((Path(__file__).resolve().parents[1] / "config" / "regions.json").read_text(encoding="utf-8"))
        x, y, w, h = j["登录公告关闭空白处"]
        self.assertTrue(y + h / 2 < 0.12)  # 在公告弹框（顶 0.145）之上
        x, y, w, h = j["登录进入游戏"]
        self.assertTrue(0.77 < y + h / 2 < 0.82)

    def test_解析(self):
        from wechat_helper.config import ConfigError, _parse_relogin

        self.assertEqual(ReloginSettings(), _parse_relogin(None))
        self.assertEqual(ReloginSettings(True, 5), _parse_relogin({"启用": True, "等待分钟": 5}))
        for 坏 in ({"启用": True}, {"启用": 1, "等待分钟": 5}, {"启用": True, "等待分钟": -1}):
            with self.subTest(坏), self.assertRaises(ConfigError):
                _parse_relogin(坏)


try:
    from PySide6.QtWidgets import QApplication

    _HAS_QT = True
except Exception:  # pragma: no cover
    _HAS_QT = False


@unittest.skipUnless(_HAS_QT, "没装 PySide6")
class 界面Tests(unittest.TestCase):
    def test_拨开关与分钟写进配置并发changed(self):
        from PySide6.QtCore import QEvent
        from tests._live_config import write_pinned_user_config
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_basic import BasicPage

        QApplication.instance() or QApplication([])
        路径 = write_pinned_user_config(Path(tempfile.mkdtemp()) / "用户设置.json")
        文档 = load_document(路径)
        文档.data.pop("顶号重连", None)
        页 = BasicPage(文档)
        收到 = []
        页.changed.connect(lambda: 收到.append(1))
        self.assertEqual((False, 10), 页.relogin_values())
        页.set_relogin_enabled(True)
        页.set_relogin_minutes(3)
        self.assertEqual({"启用": True, "等待分钟": 3}, 文档.data["顶号重连"])
        self.assertTrue(收到)
        页.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    unittest.main()

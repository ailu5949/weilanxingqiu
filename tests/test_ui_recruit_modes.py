# -*- coding: utf-8 -*-
"""配置界面里的「招募方式」子页签：队长这一轮用哪几种方式招人。

**只画在队长页签**——队员是去抢别人开好的队，没有「怎么招人」这回事，
与「队长页签不显示难度层数」是对称的一条。

这一节住在**用户设置的角色小节**里（`合作模式 → 队长 → 招募方式`），不在方案
文件里：它不是「怎么打」而是「怎么找人」，换打法方案不该换掉招募方式。

好友名单来自公共库 `friend_catalog`，界面不自己扫 `好友/` 目录——另扫一遍的话，
哪天改了取名规则就会出现「程序认得出、界面列不出」这种对不上的状态。
"""
from __future__ import annotations

import inspect
import shutil
import tempfile
import unittest
from pathlib import Path

from tests._live_config import write_pinned_user_config

try:  # pragma: no cover - 装没装 Qt 是环境差异，不是分支
    from PySide6.QtWidgets import QApplication

    HAS_QT = True
except ImportError:  # pragma: no cover
    HAS_QT = False

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _app():
    return QApplication.instance() or QApplication([])


def _role_presets() -> dict[str, dict]:
    import json

    from wechat_helper.config import DEFAULT_PRESET_ROOT

    return {
        role: json.loads(
            (DEFAULT_PRESET_ROOT / role / "默认方案.json").read_text(encoding="utf-8")
        )
        for role in ("队长", "队员")
    }


def _temp_user_config() -> Path:
    tmp = Path(tempfile.mkdtemp())
    # **不是 shutil.copy**：直接抄那份文件会把使用者当天拨的三个功能开关一起
    # 抄进来，而整节关掉时 Qt 会把那一页的子控件全判成 `isEnabled()==False`。
    write_pinned_user_config(tmp / "用户设置.json")
    return tmp / "用户设置.json"


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 招募方式页签Tests(unittest.TestCase):
    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_coop import CoopPage

        _app()
        self._presets = _role_presets()
        self._doc = load_document(_temp_user_config())
        self._page = CoopPage(self._doc, self._presets)

    def tearDown(self) -> None:
        self._page.deleteLater()
        # deleteLater 只是排队：不刷掉就每个用例漏一个活窗口，后面的用例越跑越慢。
        from PySide6.QtCore import QEvent as _QEvent
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.sendPostedEvents(None, _QEvent.Type.DeferredDelete)

    def _titles(self, role: str) -> list[str]:
        tabs = self._page.role_section(role).sub_tabs()
        return [tabs.tabText(i) for i in range(tabs.count())]

    def _modes(self) -> dict:
        return self._doc.data["合作模式"]["队长"]["招募方式"]

    def test_只有队长有这一页(self):
        """队员是去抢别人开好的队，没有「怎么招人」这回事。"""
        self.assertIn("招募方式", self._titles("队长"))
        self.assertNotIn("招募方式", self._titles("队员"))

    def test_排在最前面(self):
        """与队员的「难度层数」对称：这是队长最常改的一项。"""
        self.assertEqual(self._titles("队长")[0], "招募方式")

    def test_四个开关都在(self):
        switches = self._page.role_section("队长").recruit_switches()

        self.assertEqual(
            sorted(switches),
            sorted(["公开招募", "工会招募", "好友招募", "指定好友招募"]),
        )

    def test_拨开关会写进用户设置(self):
        switches = self._page.role_section("队长").recruit_switches()

        switches["工会招募"].setChecked(True)

        self.assertTrue(self._modes()["工会招募"])

    def test_名字框写进用户设置(self):
        section = self._page.role_section("队长")

        section.friend_name_edit().setCurrentText("少艾")

        self.assertEqual(self._modes()["指定好友"], "少艾")

    def test_名字框跟着开关解灰(self):
        """**「解灰」和「接线」是两件事**——兑换黄金罗盘那三项就是只解灰没接
        connect，整组静默失效过。这条盯解灰，上一条盯接线。

        **要先把「当队长」打开**：角色关着时整块 body 是置灰的，而 `isEnabled()`
        返回的是级联后的状态——不先打开的话，这条测的就成了「整块置灰」，
        与名字框自己的解灰无关。
        """
        self._page.set_role_enabled("队长", True)
        section = self._page.role_section("队长")
        switches = section.recruit_switches()

        switches["指定好友招募"].setChecked(False)
        disabled = section.friend_name_edit().isEnabled()
        switches["指定好友招募"].setChecked(True)
        enabled = section.friend_name_edit().isEnabled()

        self.assertFalse(disabled)
        self.assertTrue(enabled)

    def test_名单来自公共库(self):
        """有图的好友都要列出来供选择，免得手打错一个字就永远匹配不上。"""
        from wechat_helper.friend_catalog import available_friends

        combo = self._page.role_section("队长").friend_name_edit()
        listed = [combo.itemText(i) for i in range(combo.count())]

        for name in available_friends():
            self.assertIn(name, listed)

    def test_全关时给出提示(self):
        section = self._page.role_section("队长")
        for switch in section.recruit_switches().values():
            switch.setChecked(False)

        self.assertIn("至少", section.recruit_hint())

    def test_名字没有图时提示补图(self):
        """配了却没有图 = 那一项永远轮不到，而且不报错。"""
        section = self._page.role_section("队长")
        section.recruit_switches()["指定好友招募"].setChecked(True)

        section.friend_name_edit().setCurrentText("根本没有这个人")

        self.assertIn("好友/", section.recruit_hint())


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 界面不许自己扫素材目录Tests(unittest.TestCase):
    def test_好友名单走公共库(self):
        from wechat_helper.ui import page_coop

        source = inspect.getsource(page_coop)

        self.assertIn("friend_catalog", source)
        self.assertNotIn("好友/*.png", source)
        self.assertNotIn("AssetCatalog(", source)

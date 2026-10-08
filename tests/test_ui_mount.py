# -*- coding: utf-8 -*-
"""配置界面里的「坐骑技能」子页签：哪个技能在第几波放。

**画在角色页签里**，与技能优先级、难度层数并列——它属于方案（这个角色怎么打），
不是账号级设置。四个坐骑本身是账号的，但「第几波放」是打法：冲榜与蹭车想放的
时机不一样。

**技能名单来自公共库**（`game_catalog.mount_skills`），界面不自己扫素材目录——
另扫一遍的话，哪天改了取名规则就会出现「程序认得出、界面列不出」这种对不上的
状态（有扫源码的测试守着 `AssetCatalog(`，这里是同一条约定）。
"""
from __future__ import annotations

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
class MountTabTests(unittest.TestCase):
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

    def test_both_roles_have_a_mount_tab(self):
        """两个角色都有。坐骑是账号的，但波次各配各的。"""
        for role in ("队长", "队员"):
            with self.subTest(role):
                self.assertIn("坐骑技能", self._titles(role))

    def test_lists_every_mount_skill_from_the_catalog(self):
        from wechat_helper.game_catalog import mount_skills

        section = self._page.role_section("队员")

        self.assertEqual(sorted(section.mount_spins()), sorted(mount_skills()))

    def test_setting_a_wave_writes_the_preset(self):
        section = self._page.role_section("队员")

        section.mount_spins()["幽冥践踏"].setValue(4)

        self.assertEqual(self._presets["队员"]["坐骑技能波次"]["幽冥践踏"], 4)

    def test_zero_means_never_release_and_drops_the_key(self):
        """0 是「不放」，写进去的是**删掉这一条**而不是存一个 0。

        存 0 的话配置里会留下一条「第 0 波放」——那个波次不存在，`config.py`
        会当场报错，而使用者只是在界面上把它调回了不放。
        """
        section = self._page.role_section("队员")
        section.mount_spins()["幽冥践踏"].setValue(4)

        section.mount_spins()["幽冥践踏"].setValue(0)

        self.assertNotIn("幽冥践踏", self._presets["队员"]["坐骑技能波次"])

    def test_reload_shows_what_the_preset_says(self):
        self._presets["队员"]["坐骑技能波次"] = {"喜从天降": 7}
        section = self._page.role_section("队员")

        section.reload_from_document()

        self.assertEqual(section.mount_spins()["喜从天降"].value(), 7)
        self.assertEqual(section.mount_spins()["幽冥践踏"].value(), 0)

    def test_says_out_loud_when_nothing_is_planned(self):
        """一条都没配 = 整局不放技能。这是个有后果的状态，必须在界面上说出来
        ——否则「我明明配了坐骑」和「我没配」长得一模一样。"""
        self._presets["队员"]["坐骑技能波次"] = {}
        section = self._page.role_section("队员")
        section.reload_from_document()

        self.assertIn("不放", section.mount_summary())


if __name__ == "__main__":
    unittest.main()

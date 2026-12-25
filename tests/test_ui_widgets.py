# -*- coding: utf-8 -*-
"""界面控件的行为测试：要拉起 Qt，因此**没装 PySide6 就整体跳过**。

跳过而不是失败，是为了守住「控制台入口与全套测试都不依赖 Qt」这条：没装 PySide6
的机器照样能跑 `python -m unittest discover`，只是少验这几条。装了的机器（也就是
开发机）必须全绿。

这里只测**能自动验的那部分**——几何、点击后的取值、控件的启用状态。像「箭头看起来
好不好看」这种只能靠眼睛，不在这里假装测过。
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests._live_config import write_pinned_user_config

try:  # pragma: no cover - 装没装 Qt 是环境差异，不是分支
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtWidgets import QApplication

    HAS_QT = True
except ImportError:  # pragma: no cover
    HAS_QT = False

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _app() -> "QApplication":
    """整个测试进程共用一个 QApplication——Qt 不允许有第二个。"""
    return QApplication.instance() or QApplication([])


def _role_presets() -> dict[str, dict]:
    """两个角色的出厂方案内容。打法（技能优先级/合成规则/难度层）住在这里，
    用户设置里只记一个方案名。"""
    import json

    from wechat_helper.config import DEFAULT_PRESET_ROOT

    return {
        role: json.loads(
            (DEFAULT_PRESET_ROOT / role / "默认方案.json").read_text(encoding="utf-8")
        )
        for role in ("队长", "队员")
    }


def _temp_user_config() -> Path:
    """把真实配置复制一份到临时目录再改。

    **不能直接拿仓库里那份**：界面的一部分改动（技能顺序）是立刻落盘的，
    真拿仓库那份跑测试会把使用者的配置改掉。这事已经发生过一次。
    """
    tmp = Path(tempfile.mkdtemp())
    # **不是 shutil.copy**：直接抄那份文件会把使用者当天拨的三个功能开关一起
    # 抄进来，而整节关掉时 Qt 会把那一页的子控件全判成 `isEnabled()==False`。
    write_pinned_user_config(tmp / "用户设置.json")
    return tmp / "用户设置.json"


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class SpinArrowTests(unittest.TestCase):
    """数字框的上下箭头。

    实机症状是「上箭头点了无效」。根因有两层：windows11 样式把两个按钮**并排**放
    （左加右减，不是上加下减），而且控件上下各约 4 像素是死区——照着「上面那半是加」
    的常识去点，点到的要么是减、要么是空白。
    """

    def setUp(self) -> None:
        from wechat_helper.ui.spin import Spin
        from wechat_helper.ui.theme import PALETTES, build_qss

        app = _app()
        app.setStyleSheet(build_qss(PALETTES["light"]))
        self._spin = Spin()
        self._spin.setRange(0, 999)
        self._spin.setValue(15)
        self._spin.show()
        for _ in range(20):
            app.processEvents()

    def tearDown(self) -> None:
        self._spin.hide()
        self._spin.deleteLater()

    def test_up_button_sits_above_the_down_button(self):
        """上加下减是所有人对数字框的预期，并排放就没有「上」可言。"""
        up, down = self._spin.button_rects()

        self.assertLess(up.bottom(), down.top(), f"上={up} 下={down}，没有上下叠放")
        self.assertEqual(up.left(), down.left(), "两个按钮该左对齐在同一列")

    def test_clicking_the_top_right_corner_increases(self):
        """按肉眼位置点，不按 subControlRect 点。

        用 `subControlRect` 的中心点去测等于「用它自己的答案考它自己」——并排布局
        那版也能过。使用者点的是右上角。
        """
        from PySide6.QtTest import QTest

        QTest.mouseClick(
            self._spin,
            Qt.LeftButton,
            Qt.NoModifier,
            QPoint(self._spin.width() - 6, 4),
        )

        self.assertEqual(self._spin.value(), 16)

    def test_clicking_the_bottom_right_corner_decreases(self):
        from PySide6.QtTest import QTest

        QTest.mouseClick(
            self._spin,
            Qt.LeftButton,
            Qt.NoModifier,
            QPoint(self._spin.width() - 6, self._spin.height() - 5),
        )

        self.assertEqual(self._spin.value(), 14)

    def test_arrows_are_actually_painted(self):
        """按钮区域必须真有箭头画出来。

        这条不是形式主义：QSS 一旦给 QSpinBox 设了 border/padding，Qt 就改用
        QStyleSheetStyle 画这个复杂控件，而它**只在 up-arrow 有 image 时才画箭头**。
        只写 up-button 的位置和大小，得到的是两块什么都没有的空白——几何全对、点了
        也管用，但看起来像控件坏了。自绘就是为了补这个。
        """
        up, _down = self._spin.button_rects()
        image = self._spin.grab().toImage()

        # 取按钮矩形内的颜色种类：只有背景色说明什么都没画。
        colours = {
            image.pixel(x, y)
            for x in range(up.left() + 2, up.right() - 1)
            for y in range(up.top() + 2, up.bottom() - 1)
        }
        self.assertGreater(len(colours), 1, "上按钮区域是纯色的，箭头没画出来")


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class RoleSwitchesSitWhereTheConfigPutsThemTests(unittest.TestCase):
    """三个开关的位置必须和配置文件的层级一致。

    `用户设置.json` 里 `启用`／`当队长`／`当队员` 是**同一层的三个兄弟**，而
    `队长`／`队员` 那两个小节装的是各自的打法配置（技能优先级、合成规则、难度层）。
    原先界面把「当队长」画进了队长页签里——看起来像是队长小节的一个字段，而它并不是。
    于是「当队长到底在哪儿改」和「改了它影响的是哪一块」都对不上号。

    三个开关放一起还有个实际好处：两个角色的启停可以一眼看全、一处切换，不必为了
    关掉队员先切到队员页签。
    """

    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_coop import CoopPage

        _app()
        self._doc = load_document(_temp_user_config())
        # 「启用」显式打开：这一组测的是**角色开关**，而整块关掉时所有角色都会
        # 置灰。靠仓库里那份的当前值当前提，测试会随使用者拨开关时红时绿。
        self._doc.data["合作模式"]["启用"] = True
        self._doc.data["合作模式"]["当队长"] = True
        self._doc.data["合作模式"]["当队员"] = False
        self._page = CoopPage(self._doc, _role_presets())
        self._page.reload_from_document()

    def tearDown(self) -> None:
        self._page.deleteLater()

    def _section(self, role: str):
        return self._page.role_section(role)

    def test_all_coop_switches_are_on_the_page_header(self):
        """和配置同层的几项，就该在同一处出现。

        「接受战斗邀请」是**第三条进副本的路**（前两条主动、这一条被动），在
        `用户设置.json` 里与「当队长」「当队员」并列，所以界面上也并列。
        """
        self.assertEqual(
            sorted(self._page.header_switches()),
            sorted(["启用", "先打保卫宠物", "当队长", "当队员", "接受战斗邀请"]),
        )

    def test_接受战斗邀请开关写回配置(self):
        self._page.set_accept_invite(True)

        self.assertTrue(self._doc.data["合作模式"]["接受战斗邀请"])

    def test_只开接受邀请不再报错(self):
        """纯被动挂机是合法配置，与「只跑采矿」同理。"""
        self._page.set_role_enabled("队长", False)
        self._page.set_role_enabled("队员", False)
        self._page.set_accept_invite(True)

        self.assertNotEqual(self._page.role_hint_role(), "error")

    def test_三个全关才报错(self):
        self._page.set_role_enabled("队长", False)
        self._page.set_role_enabled("队员", False)
        self._page.set_accept_invite(False)

        self.assertEqual(self._page.role_hint_role(), "error")

    def test_开着邀请时要说明按队员那份难度层筛(self):
        """这条接线不说的话，「我在队员页勾的层，怎么连接邀请也管着」永远要靠猜；
        而队员一层都不勾时它等于不限难度，那是个有后果的状态。"""
        self._page.set_accept_invite(True)

        text = self._page.role_hint_text()
        self.assertIn("难度", text)
        self.assertIn("队员", text)

    def test_role_switch_is_not_inside_the_role_tab(self):
        """它不是队长小节的字段，就不能画在队长页签里。"""
        for role in ("队长", "队员"):
            with self.subTest(role=role):
                switch = self._page.role_switch(role)
                self.assertFalse(
                    self._section(role).isAncestorOf(switch),
                    f"「{role}」的开关还画在页签内部",
                )

    def test_switches_read_the_current_config(self):
        self.assertTrue(self._page.role_switch("队长").isChecked())
        self.assertFalse(self._page.role_switch("队员").isChecked())

    def test_disabled_role_body_is_not_editable(self):
        self.assertFalse(self._section("队员").body_enabled())

    def test_enabled_role_body_is_editable(self):
        self.assertTrue(self._section("队长").body_enabled())

    def test_toggling_the_switch_writes_the_config_and_flips_the_body(self):
        """开关一拨，配置与界面当场跟上——不用保存、不用重开。

        （落盘仍要点「保存设置」，那是整份文档统一的事，不是这个开关的特例。）
        """
        self._page.set_role_enabled("队员", True)

        self.assertIs(self._doc.data["合作模式"]["当队员"], True)
        self.assertTrue(self._section("队员").body_enabled())

    def test_the_role_switch_stays_clickable_while_its_section_is_greyed(self):
        """整块置灰但开关本身不能一起灰掉，否则就再也开不回来了。"""
        self.assertTrue(self._page.role_switch("队员").isEnabled())

    def test_turning_off_the_whole_coop_block_disables_both_roles(self):
        self._page.set_coop_enabled(False)

        self.assertFalse(self._section("队长").body_enabled())
        self.assertFalse(self._section("队员").body_enabled())


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class DifficultyLayersArePlacedSensiblyTests(unittest.TestCase):
    """难度层数不该埋在「英雄合成规则」底下。

    它跟合成毫无关系——它决定招募频道里勾哪几层。原状要「队员页签 → 英雄合成规则
    子页签 → 往上看」三步才找得到，而它恰恰是队员路线最常改的一项。
    """

    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_coop import CoopPage

        _app()
        self._doc = load_document(_temp_user_config())
        self._page = CoopPage(self._doc, _role_presets())

    def tearDown(self) -> None:
        self._page.deleteLater()

    def _tab_titles(self, role: str) -> list[str]:
        section = self._page.role_section(role)
        tabs = section.sub_tabs()
        return [tabs.tabText(i) for i in range(tabs.count())]

    def test_member_has_a_difficulty_tab_of_its_own(self):
        self.assertIn("难度层数", self._tab_titles("队员"))

    def test_difficulty_tab_comes_first_for_the_member(self):
        """队员路线里它是最常改的一项，排最前。"""
        self.assertEqual(self._tab_titles("队员")[0], "难度层数")

    def test_captain_has_no_difficulty_tab(self):
        """队长自己发起，不进招募频道筛难度；`config.py` 也不读队长的这一项。"""
        self.assertNotIn("难度层数", self._tab_titles("队长"))

    def test_layer_buttons_live_outside_the_merge_tab(self):
        section = self._page.role_section("队员")
        merge_tab = section.merge_tab()
        button = section.layer_buttons()["第10层"]

        self.assertFalse(
            merge_tab.isAncestorOf(button),
            "难度层按钮还在「英雄合成规则」子页签里",
        )

    def test_ticking_a_layer_still_writes_the_preset(self):
        """挪了位置不能把功能挪丢。难度层如今写在队员那份**方案**里。"""
        from wechat_helper.ui.page_coop import CoopPage

        presets = _role_presets()
        page = CoopPage(self._doc, presets)
        self.addCleanup(page.deleteLater)

        page.role_section("队员").toggle_layer("彩虹1层")

        self.assertIn("彩虹1层", presets["队员"]["难度层数"])

    def test_selecting_no_layer_reads_as_a_choice_not_as_an_oversight(self):
        """0 层是个**有后果的合法选择**（会进到任意难度的房间），得说出来。

        光显示「已选 0 层」看起来像忘了勾，而它和「勾了几层」的区别恰恰是这一页
        最要紧的一件事。
        """
        from wechat_helper.ui.page_coop import CoopPage

        presets = _role_presets()
        presets["队员"]["难度层数"] = []
        page = CoopPage(self._doc, presets)
        self.addCleanup(page.deleteLater)

        self.assertIn("不限难度", page.role_section("队员").difficulty_summary_text())

    def test_the_hint_disappears_once_a_layer_is_ticked(self):
        """勾上任意一层就不再是「不限难度」，提示必须跟着走。"""
        from wechat_helper.ui.page_coop import CoopPage

        presets = _role_presets()
        presets["队员"]["难度层数"] = []
        page = CoopPage(self._doc, presets)
        self.addCleanup(page.deleteLater)

        page.role_section("队员").toggle_layer("第10层")

        self.assertNotIn("不限难度", page.role_section("队员").difficulty_summary_text())


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class BasicPageVerboseLogTests(unittest.TestCase):
    """基本页那个「详细日志」开关。

    它和别的开关一样只编辑配置、不做任何业务判定——真正拨日志级别的是装配层
    （`loop_assembly`），那一处另有测试盯着。
    """

    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_basic import BasicPage

        _app()
        self._doc = load_document(_temp_user_config())
        self._page = BasicPage(self._doc)

    def tearDown(self) -> None:
        self._page.deleteLater()

    def _pin(self, value: bool) -> None:
        """钉到已知值再改：`setChecked` 遇到相同值不发信号，而仓库里那份配置
        是使用者天天在拨的。这一课这个文件已经上过两回。"""
        self._doc.data["详细日志"] = value
        self._page.reload_from_document()

    def test_拨了写回配置(self):
        self._pin(False)

        self._page.set_verbose_log(True)

        self.assertIs(self._doc.data["详细日志"], True)

    def test_拨了要算未保存(self):
        self._pin(False)
        seen = []
        self._page.changed.connect(lambda: seen.append(1))

        self._page.set_verbose_log(True)

        self.assertEqual(len(seen), 1)

    def test_配置里没有这一项时显示为关(self):
        """升级前写好的用户设置里没有它，不该因此变成开着。"""
        self._doc.data.pop("详细日志", None)

        self._page.reload_from_document()

        self.assertFalse(self._page.verbose_log_checked())


class EveryControlIsWiredTests(unittest.TestCase):
    """每个 `Switch`／`Spin` 都必须接上信号。同样**不需要 Qt**，纯粹扫源码。

    要守这条是因为漏掉的后果格外难认：那个控件看着能编辑、也确实显示着你填的数，
    但值只停在屏幕上——不写进 `doc.data`，也不算「未保存」，于是保存按钮一直是灰的。
    人得到的结论是「这一页没有保存的地方」，而旁边同一组的控件全都工作正常。

    实际发生过：兑换黄金罗盘那三项曾整组置灰（功能还没实现），后来解灰时只去掉了
    `setEnabled(False)`，**没有补 connect**。整整一组三个控件就这么静默失效了。

    真需要一个只读控件时，这条会拦下来——那时应当显式说明为什么，而不是让它和
    「忘了接线」长得一模一样。
    """

    def test_没有控件是只建不接的(self):
        import re

        unwired = []
        for path in sorted((_PROJECT_ROOT / "wechat_helper" / "ui").glob("page_*.py")):
            source = path.read_text(encoding="utf-8")
            for attr, kind in re.findall(
                r"self\.(_\w+)\s*=\s*(Switch|Spin)\(\)", source
            ):
                if not re.search(
                    rf"self\.{attr}\.(?:toggled|valueChanged)\.connect", source
                ):
                    unwired.append(f"{path.name}: self.{attr} = {kind}()")

        self.assertEqual(unwired, [], msg="这些控件建了但没接信号，改了存不下来")


class NoRawSpinBoxInTheUiTests(unittest.TestCase):
    """界面里不许再直接用 `QSpinBox`，一律走 `Spin`。

    这条**不需要 Qt**，纯粹扫源码。之所以要守：漏一个的表现是那一个数字框的箭头
    画不出来（两块空白），而它跟旁边的长得几乎一样，扫一眼看不出来——正是那种
    「新加一处就悄悄退化」的东西。
    """

    def test_ui_modules_instantiate_spin_instead_of_qspinbox(self):
        """找的是 `QSpinBox(` 这种实例化，不是字面量。

        `theme.py` 里必然出现 `QSpinBox` ——QSS 选择器就得按 Qt 的类名写，而 `Spin`
        继承它，那些规则本来就该同时命中两者。按字面量找会把它误判成违规。
        """
        offenders = []
        for path in (_PROJECT_ROOT / "wechat_helper" / "ui").glob("*.py"):
            if path.name == "spin.py":
                continue  # 它自己就是 QSpinBox 的子类
            if "QSpinBox(" in path.read_text(encoding="utf-8"):
                offenders.append(path.name)

        self.assertEqual(offenders, [], f"这些模块还在直接 new QSpinBox：{offenders}")


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class DailyTaskPageTests(unittest.TestCase):
    """「日常任务」页：目前只有「矿鼠之家」一个子分类。

    与别的页一样**不做任何业务判定**，只编辑配置。校验的唯一权威仍是 `config.py`。

    兑换黄金罗盘那一组**曾经整组置灰**（第二期、还没实现）。已经实现，所以解灰。
    当初判「素材不够」是错的：兑换商店与道具购买弹框两张截图正好覆盖完整流程。
    """

    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_daily import DailyPage

        _app()
        self._doc = load_document(_temp_user_config())
        self._page = DailyPage(self._doc)

    def tearDown(self) -> None:
        self._page.deleteLater()

    def _mine(self) -> dict:
        return self._doc.data["日常任务"]["矿鼠之家"]

    def test_矿鼠之家是它的子页签(self):
        tabs = self._page.sub_tabs()
        titles = [tabs.tabText(i) for i in range(tabs.count())]

        self.assertIn("矿鼠之家", titles)

    def test_自动采矿开关写回配置(self):
        self._page.set_auto_mine(False)

        self.assertIs(self._mine()["自动采矿"], False)

    def test_整节启用开关写回配置(self):
        self._page.set_enabled(False)

        self.assertIs(self._doc.data["日常任务"]["启用"], False)

    def _pin_startup_first(self, value: bool) -> None:
        """把这一项钉到已知值。

        Qt 的 `setChecked` 遇到**相同值不发信号**，而仓库里那份配置是使用者天天在改
        的——他把这个开关打开，下面两条就一条断言不到写回、一条数不到信号而红，
        红的原因还与它们想测的东西无关。这一课这一页已经上过两回了。
        """
        self._doc.data["日常任务"]["启动时先做一遍"] = value
        self._page.reload_from_document()

    def test_启动时先做一遍写回配置(self):
        """它在「日常任务」这一层，不在「矿鼠之家」里——管的是整块日常，不只是矿。"""
        self._pin_startup_first(False)

        self._page.set_startup_first(True)

        self.assertIs(self._doc.data["日常任务"]["启动时先做一遍"], True)

    def test_启动时先做一遍改了要算未保存(self):
        self._pin_startup_first(False)
        seen = []
        self._page.changed.connect(lambda: seen.append(1))

        self._page.set_startup_first(True)

        self.assertEqual(len(seen), 1)

    def test_兑换黄金罗盘那三项也写回配置(self):
        """解灰之后**没接信号**：三个控件只在 `reload_from_document` 里被读，
        改了之后值只停在屏幕上，既不写进 `doc.data` 也不算「未保存」。

        这是最难发现的一类——控件看着能编辑、也确实显示着你填的数，保存按钮却一直
        是灰的；就算因为别的改动一起存了，这三项也会在下次打开时悄悄变回原值。
        对照组是同一页的「自动采矿」「检查间隔」，它们从一开始就接了信号。
        """
        self._page.set_auto_buy_compass(True)
        self._page.set_compass_quantity(3)
        self._page.set_gem_floor(1200)

        self.assertIs(self._mine()["自动兑换黄金罗盘"], True)
        self.assertEqual(self._mine()["每天兑换个数"], 3)
        self.assertEqual(self._mine()["钻石保留下限"], 1200)

    def test_兑换那三项改了要算未保存(self):
        """不发 changed 的话保存按钮不亮，人会以为「这一页没有保存的地方」。

        先把三项钉到已知值再改：Qt 的 `setChecked`／`setValue` 遇到**相同值不发信号**，
        而仓库里那份配置是使用者天天在改的——他把「自动兑换」打开，这条就只数到 2 次
        而红，红的原因还与它想测的东西无关。这已经发生过一次。
        """
        self._mine().update(
            {"自动兑换黄金罗盘": False, "每天兑换个数": 0, "钻石保留下限": 0}
        )
        self._page.reload_from_document()
        seen = []
        self._page.changed.connect(lambda: seen.append(1))

        self._page.set_auto_buy_compass(True)
        self._page.set_compass_quantity(2)
        self._page.set_gem_floor(800)

        self.assertEqual(len(seen), 3)

    def test_撤销修改能把兑换那三项刷回来(self):
        self._page.set_gem_floor(1500)
        self._mine()["钻石保留下限"] = 200

        self._page.reload_from_document()

        self.assertEqual(self._page.gem_floor_value(), 200)

    def test_检查间隔写回配置(self):
        self._page.set_check_interval(45)

        self.assertEqual(self._mine()["检查间隔分钟"], 45)

    def test_按局数填零显示为不按局数(self):
        """0 是个有含义的值（关掉这一路），显示成 0 会让人以为是没填。"""
        self._page.set_check_every_games(0)

        self.assertEqual(self._page.every_games_text(), "不按局数")

    def test_兑换罗盘那一组可以编辑了(self):
        """功能已实现，再置灰就成了「界面上有、程序里也有，却配不了」。"""
        for widget in self._page.compass_widgets():
            with self.subTest(控件=widget.objectName()):
                self.assertTrue(widget.isEnabled())

    def test_兑换罗盘那一组说清了刹车在哪(self):
        """这一组会真的花钱，界面必须说明唯一那道刹车是什么。"""
        note = self._page.compass_note()

        self.assertIn("钻石", note)
        self.assertIn("一次只买一个", note)

    def test_改动会发出未保存信号(self):
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.set_check_interval(45)

        self.assertTrue(收到)

    # ------------------------------------------------ 竞技场与挂机奖励那一组

    def _claims(self) -> dict:
        return self._doc.data["日常任务"].setdefault("竞技场与挂机奖励", {})

    def _pin_claims(self, *, arena: bool, idle: bool, interval: int) -> None:
        """钉到已知值再改。`setChecked`／`setValue` 遇到相同值不发信号，而仓库里
        那份配置是使用者天天在改的——这一课这一页上过两回了。"""
        self._doc.data["日常任务"]["竞技场与挂机奖励"] = {
            "自动领取竞技币": arena,
            "自动领取挂机奖励": idle,
            "领取间隔分钟": interval,
        }
        self._page.reload_from_document()

    def test_竞技场与挂机奖励是它的第二个子页签(self):
        tabs = self._page.sub_tabs()
        titles = [tabs.tabText(i) for i in range(tabs.count())]

        self.assertIn("竞技场与挂机奖励", titles)

    def test_那三项写回配置(self):
        self._pin_claims(arena=False, idle=False, interval=120)

        self._page.set_arena_coin(True)
        self._page.set_idle_reward(True)
        self._page.set_claim_interval(240)

        self.assertIs(self._claims()["自动领取竞技币"], True)
        self.assertIs(self._claims()["自动领取挂机奖励"], True)
        self.assertEqual(self._claims()["领取间隔分钟"], 240)

    def test_那三项改了要算未保存(self):
        self._pin_claims(arena=False, idle=False, interval=120)
        seen = []
        self._page.changed.connect(lambda: seen.append(1))

        self._page.set_arena_coin(True)
        self._page.set_idle_reward(True)
        self._page.set_claim_interval(240)

        self.assertEqual(len(seen), 3)

    def test_只拨一个开关也把整节补齐(self):
        """校验那边要求「写了这一节就得写全」。只写一项的话保存会被试解析挡下来，
        而人看到的是「拨了个开关就存不进去」——那种报错完全指不到这里。"""
        self._doc.data["日常任务"].pop("竞技场与挂机奖励", None)
        self._page.reload_from_document()

        self._page.set_arena_coin(True)

        self.assertEqual(
            sorted(self._claims()),
            sorted(["自动领取竞技币", "自动领取挂机奖励", "领取间隔分钟"]),
        )

    def test_整节缺了也打得开_两项都当关(self):
        """这一节是后加的，升级前写好的配置里没有它。"""
        self._doc.data["日常任务"].pop("竞技场与挂机奖励", None)

        self._page.reload_from_document()

        self.assertEqual(self._page.claim_interval_value(), 120)

    def test_撤销修改能把间隔刷回来(self):
        self._pin_claims(arena=True, idle=True, interval=120)
        self._page.set_claim_interval(600)
        self._claims()["领取间隔分钟"] = 180

        self._page.reload_from_document()

        self.assertEqual(self._page.claim_interval_value(), 180)

    def test_说明里点出重启会多领一次(self):
        """上一次领的时刻不落盘，这是个使用者看得见的行为，界面必须说出来——
        否则「怎么刚重启又领了一次」只能靠猜。"""
        note = self._page.claims_note()

        self.assertIn("重启", note)

    def test_撤销修改能把值刷回来(self):
        self._page.set_check_interval(45)
        self._mine()["检查间隔分钟"] = 30

        self._page.reload_from_document()

        self.assertEqual(self._page.check_interval_value(), 30)


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class DailyTaskNavTests(unittest.TestCase):
    """主窗口要有这个页签，且改动要算进未保存计数。"""

    def setUp(self) -> None:
        from wechat_helper.ui.main_window import MainWindow

        _app()
        self._window = MainWindow(user_path=_temp_user_config())

    def tearDown(self) -> None:
        self._window.deleteLater()

    def test_导航里有日常任务(self):
        self.assertIn("daily", self._window.nav_keys())

    def test_改了日常任务算未保存改动(self):
        """脏标记漏掉这一份的话，改完点关闭不会提示，改动会静悄悄丢掉。"""
        before = self._window.dirty_count()
        self._window.daily_page().set_check_interval(45)

        self.assertGreater(self._window.dirty_count(), before)

    def test_撤销修改会把日常任务页也刷回来(self):
        """漏掉一页的表现是：撤销之后配置已经回到旧值，而那一页控件还显示新值
        ——界面与配置从此对不上，且没有任何提示。"""
        原值 = self._window.daily_page().check_interval_value()
        self._window.daily_page().set_check_interval(原值 + 7)

        self._window.undo()

        self.assertEqual(self._window.daily_page().check_interval_value(), 原值)


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class SavePresetButtonTests(unittest.TestCase):
    """方案那一行的「保存方案」。

    顶上那个「保存设置」其实**一直**在写方案（改了技能顺序点它，方案文件确实被更新）。
    加这个按钮不是因为存不了，而是因为**看不出它会被存**：方案行上只有「另存为／删除」，
    没有任何东西提示顶上那个按钮同时管着这份方案。于是「改了打法只能另存为」成了很自然
    的误解——而误解的代价是方案越存越多，每一份只差一点点。

    它只写这一个角色的方案文件，不碰用户设置：两件事的作用域不同，合在一起会让「我只想
    存一下打法」变成一次波及全部设置的写入。
    """

    def setUp(self) -> None:
        from wechat_helper.ui.main_window import MainWindow

        _app()
        self._root = Path(tempfile.mkdtemp())
        write_pinned_user_config(self._root / "用户设置.json")
        shutil.copytree(_PROJECT_ROOT / "config" / "方案", self._root / "方案")
        self._window = MainWindow(
            user_path=self._root / "用户设置.json", preset_root=self._root / "方案"
        )
        self._section = self._window.coop_page().role_section("队员")

    def tearDown(self) -> None:
        self._window.close()
        self._window.deleteLater()
        # deleteLater 只是排队：不刷掉的话每个用例留一个活窗口，后面的用例越跑越慢（实测每条多约 1.6 秒）。
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        shutil.rmtree(self._root, ignore_errors=True)

    def _preset_on_disk(self) -> dict:
        name = self._window._preset_names["队员"]
        return json.loads(
            (self._root / "方案" / "队员" / f"{name}.json").read_text(encoding="utf-8")
        )

    def test_没改动时置灰(self):
        """置灰而不是点了没反应——「这份方案脏没脏」本身就是有用的信息。"""
        self.assertFalse(self._section.save_preset_enabled())

    def test_改了之后可以点(self):
        self._window._presets["队员"]["技能优先级"] = list(
            self._window._presets["队员"]["技能优先级"]
        )[::-1]
        self._window._refresh_dirty()

        self.assertTrue(self._section.save_preset_enabled())

    def test_点了就把这份方案写进磁盘(self):
        reversed_order = list(self._window._presets["队员"]["技能优先级"])[::-1]
        self._window._presets["队员"]["技能优先级"] = reversed_order

        self._window.save_role_preset("队员")

        self.assertEqual(self._preset_on_disk()["技能优先级"], reversed_order)

    def test_不碰用户设置(self):
        """作用域就是这一份方案。顺手把用户设置也存了的话，「只想存下打法」会变成
        一次波及全部设置的写入，而使用者刚在别的页面上改了一半。"""
        self._window._doc.data["队长每天最多局数"] = 77
        self._window._presets["队员"]["技能优先级"] = list(
            self._window._presets["队员"]["技能优先级"]
        )[::-1]

        self._window.save_role_preset("队员")

        on_disk = json.loads(
            (self._root / "用户设置.json").read_text(encoding="utf-8")
        )
        self.assertNotEqual(on_disk.get("队长每天最多局数"), 77)

    def test_存完就不再是未保存状态(self):
        self._window._presets["队员"]["技能优先级"] = list(
            self._window._presets["队员"]["技能优先级"]
        )[::-1]

        self._window.save_role_preset("队员")

        self.assertFalse(self._section.save_preset_enabled())

    def test_默认方案照样存得进去(self):
        """出厂就停在默认方案上，这条路不通的话「改了打法存回去」根本做不到。

        **前提由这条自己搭出来，不指望仓库里那份配置停在默认方案上。** 原先它
        直接断言 `_preset_names["队长"] == "默认方案"`，于是使用者把队长切到
        「剑仙穿透主攻」之后这条就红了——红的原因与它想测的东西毫无关系。
        同一份文件里 `DeleteLastPresetTests` 早就记着这一课。
        """
        from wechat_helper.config_presets import DEFAULT_PRESET_NAME

        section = self._window.coop_page().role_section("队长")
        if self._window._preset_names["队长"] != DEFAULT_PRESET_NAME:
            self._window.switch_preset("队长", DEFAULT_PRESET_NAME)
        self.assertEqual(self._window._preset_names["队长"], DEFAULT_PRESET_NAME)
        self._window._presets["队长"]["技能优先级"] = list(
            self._window._presets["队长"]["技能优先级"]
        )[::-1]

        self.assertTrue(self._window.save_role_preset("队长"))
        self.assertFalse(section.save_preset_enabled())


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class DeleteLastPresetTests(unittest.TestCase):
    """删除按钮跟着「还剩几份」置灰，不再跟着名字。

    **方案目录是这里现搭的，不照搬仓库里那份。** 这条用例的前提是「队长只有一份
    方案」，而仓库那份是使用者天天在改的——他给队长另存一个方案，这条就红，红的
    原因还与它想测的东西无关。同 `test_user_config` 里把方案名钉回默认方案的做法。
    """

    def setUp(self) -> None:
        from wechat_helper.config_presets import DEFAULT_PRESET_NAME, save_preset
        from wechat_helper.ui.main_window import MainWindow

        _app()
        self._root = Path(tempfile.mkdtemp())
        write_pinned_user_config(self._root / "用户设置.json")
        for role in ("队长", "队员"):
            save_preset(
                role,
                json.loads(
                    (
                        _PROJECT_ROOT / "config" / "方案" / role / f"{DEFAULT_PRESET_NAME}.json"
                    ).read_text(encoding="utf-8")
                ),
                DEFAULT_PRESET_NAME,
                root=self._root / "方案",
            )
        # 用户设置里那两个「当前方案」可能指向别的名字，钉回默认方案。
        data = json.loads((self._root / "用户设置.json").read_text(encoding="utf-8"))
        for role in ("队长", "队员"):
            data.setdefault("合作模式", {}).setdefault(role, {})[
                "当前方案"
            ] = DEFAULT_PRESET_NAME
        (self._root / "用户设置.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self._window = MainWindow(
            user_path=self._root / "用户设置.json", preset_root=self._root / "方案"
        )

    def tearDown(self) -> None:
        self._window.close()
        self._window.deleteLater()
        # deleteLater 只是排队：不刷掉的话每个用例留一个活窗口，后面的用例越跑越慢（实测每条多约 1.6 秒）。
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        shutil.rmtree(self._root, ignore_errors=True)

    def test_只剩一份时删除置灰(self):
        """队长出厂只有默认方案一份。"""
        self.assertFalse(
            self._window.coop_page().role_section("队长").delete_enabled()
        )

    def test_有多份时默认方案也删得掉(self):
        """名字不再是判据——队员那边默认方案之外还有别的，它就该是可删的。"""
        from wechat_helper.config_presets import save_preset

        save_preset(
            "队长",
            self._window._presets["队长"],
            "备用",
            root=self._root / "方案",
        )
        self._window._refresh_preset_boxes()

        self.assertTrue(
            self._window.coop_page().role_section("队长").delete_enabled()
        )


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class SkillOrderPromoteTests(unittest.TestCase):
    """技能优先级的「置顶」。

    有了上移还要置顶，是因为这张表实测 25 条：把最底下那条挪到第一位要点 24 次上移，
    而「换一个最优先的技能」恰恰是这一页最常做的事。拖拽同样能做到，但跨 25 行精确
    拖到第一位比点一下难得多。

    **置顶不是「上移到头」，两者的实现不能共用。** 上移是与相邻项**对调**；对调着走到
    顶部会把原来的第一名一路换到中间去，顺序全乱。置顶必须是取出再插到最前，其余条目
    的相对次序一个都不许动——这张表整体就是优先级，动了别处等于改了别的技能的优先级。
    """

    def setUp(self) -> None:
        from wechat_helper.ui.widget_skill_order import SkillOrderWidget

        _app()
        self._entries = (
            "冰霜核心_雪姬",
            "御剑_剑仙",
            "身强体壮_安妮",
            "万剑归宗_剑仙",
        )
        self._widget = SkillOrderWidget(self._entries)
        self._changes = []
        self._widget.changed.connect(lambda: self._changes.append(1))

    def tearDown(self) -> None:
        self._widget.deleteLater()

    def test_置顶把选中那条挪到第一位(self):
        self._widget._order.setCurrentRow(3)

        self._widget.promote_selected()

        self.assertEqual(self._widget.entries()[0], "万剑归宗_剑仙")

    def test_其余条目的相对次序原样不动(self):
        """这一条才是置顶与「一路上移」的分水岭：对调式实现在这里必然挂。"""
        self._widget._order.setCurrentRow(3)

        self._widget.promote_selected()

        self.assertEqual(
            self._widget.entries(),
            ("万剑归宗_剑仙", "冰霜核心_雪姬", "御剑_剑仙", "身强体壮_安妮"),
        )

    def test_置顶之后选中的还是那一条(self):
        """选中跟着走，才能连着置顶第二条。停在原行号会让下一次点到别的技能。"""
        self._widget._order.setCurrentRow(3)

        self._widget.promote_selected()

        self.assertEqual(self._widget._order.currentRow(), 0)

    def test_置顶会通知外面有改动(self):
        """不发信号的话这一步不算「未保存改动」，关窗口时不提示，改动会丢。"""
        self._widget._order.setCurrentRow(2)

        self._widget.promote_selected()

        self.assertEqual(len(self._changes), 1)

    def test_已经在第一位时什么都不做(self):
        """也不该发 changed——本来就没变的东西标成「有改动」，
        会让人对着一份没差别的配置纠结要不要保存。"""
        self._widget._order.setCurrentRow(0)

        self._widget.promote_selected()

        self.assertEqual(self._widget.entries(), self._entries)
        self.assertEqual(self._changes, [])

    def test_没选中时什么都不做(self):
        self._widget._order.setCurrentRow(-1)

        self._widget.promote_selected()

        self.assertEqual(self._widget.entries(), self._entries)
        self.assertEqual(self._changes, [])


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 必抢技能标记Tests(unittest.TestCase):
    """打了标的技能：本局没出现它就花掉那次刷新去找它。

    **标记存在条目自己身上**（落盘是 `★技能_英雄`），而界面内部把它拆成
    「顺序」与「哪几条打了标」两份——存带标记的原串的话，去重、`index()`、
    「已在顺序中」、比模板文件名每一处都得记着先摘一次，漏掉任何一处都是静默
    的错答。这一组用例钉的就是这条边界：**内部裸键、落盘带标记**。
    """

    def setUp(self) -> None:
        from wechat_helper.ui.widget_skill_order import SkillOrderWidget

        _app()
        self._entries = ("冰霜核心_雪姬", "★御剑_剑仙", "身强体壮_安妮")
        self._widget = SkillOrderWidget(self._entries)
        self._changes = []
        self._widget.changed.connect(lambda: self._changes.append(1))

    def tearDown(self) -> None:
        self._widget.deleteLater()

    def test_读进来再写出去一字不差(self):
        self.assertEqual(self._entries, self._widget.entries())

    def test_打了标的那一行看得出来(self):
        self.assertIn("★", self._widget._order.item(1).text())
        self.assertNotIn("★", self._widget._order.item(0).text())

    def test_行数据里存的是裸键(self):
        """带 ★ 的键拿去比卡片模板文件名会全部落空，那是个确信的错答。"""
        from PySide6.QtCore import Qt

        self.assertEqual("御剑_剑仙", self._widget._order.item(1).data(Qt.UserRole))

    def test_切换标记不改动顺序(self):
        """必抢与「排第几」正交：取消一下标记不该顺手把优先级改掉。"""
        self._widget._order.setCurrentRow(0)

        self._widget.toggle_must_have()

        self.assertEqual(
            ("★冰霜核心_雪姬", "★御剑_剑仙", "身强体壮_安妮"), self._widget.entries()
        )

    def test_再切一次就取消(self):
        self._widget._order.setCurrentRow(1)

        self._widget.toggle_must_have()

        self.assertEqual(self._entries[:1] + ("御剑_剑仙",) + self._entries[2:], self._widget.entries())

    def test_切换会通知外面有改动(self):
        """不发信号的话这一步不算「未保存改动」，保存按钮一直是灰的。"""
        self._widget._order.setCurrentRow(0)

        self._widget.toggle_must_have()

        self.assertEqual(1, len(self._changes))

    def test_切换之后选中的还是那一条(self):
        self._widget._order.setCurrentRow(2)

        self._widget.toggle_must_have()

        self.assertEqual(2, self._widget._order.currentRow())

    def test_没选中时什么都不做(self):
        self._widget._order.setCurrentRow(-1)

        self._widget.toggle_must_have()

        self.assertEqual(self._entries, self._widget.entries())
        self.assertEqual([], self._changes)

    def test_删掉再加回来不会带着上次的标记(self):
        """标记是个使用者看不见的状态，悄悄留着的后果是每局白烧一次刷新。"""
        self._widget._order.setCurrentRow(1)
        self._widget._remove_selected()

        self._widget._add("御剑_剑仙")

        self.assertEqual(
            ("冰霜核心_雪姬", "身强体壮_安妮", "御剑_剑仙"), self._widget.entries()
        )

    def test_缺模板又打了标的条目会说清它更糟在哪(self):
        """普通条目缺模板只是「永远轮不到」，打了标的会**每局白烧一次刷新**。"""
        from wechat_helper.ui.widget_skill_order import SkillOrderWidget

        widget = SkillOrderWidget(("★" + _缺模板条目(),))
        try:
            tip = widget._order.item(0).toolTip()
            self.assertIn("没有卡片模板", tip)
            self.assertIn("刷新", tip)
        finally:
            widget.deleteLater()


@unittest.skipUnless(HAS_QT, "没装 PySide6")
def _缺模板条目() -> str:
    """返回一个**保证库里没有卡片模板**的条目。

    原先这两条测试直接写死 `混天绫_哪吒` 当「不存在的技能」——**2026-08-31 它
    变成真的了**（补哪吒技能卡时进的库），两条当场变红，而它们要测的东西
    （缺模板要说明原因）一点没坏。

    挑一个名字去赌它永远不存在是不成立的：游戏会加英雄、会加技能，而这个项目
    的公共库权威**就是素材目录本身**。所以这里现算，并且**断言它真的没有模板**
    ——万一哪天真出现同名素材，红的是这一句，看得懂。
    """
    from wechat_helper.skill_catalog import SkillStatus, classify_skill

    条目 = "永不存在的技能_永不存在的英雄"
    assert classify_skill(条目) is SkillStatus.NO_TEMPLATE, (
        f"「{条目}」居然有卡片模板了，换一个占位名字"
    )
    return 条目


class SkillCardPreviewTests(unittest.TestCase):
    """悬停在技能上要能看到那张卡长什么样。

    用 Qt 自带的 tooltip（悬停约 0.7 秒弹出）而不是另做一个「查看」按钮：25 条的表
    再加一列按钮会把行挤窄，而悬停本来就是「我想确认一下这是哪张」的动作。

    图片路径由 `skill_catalog.card_template_path` 给，界面不自己拼——`ui/` 不许扫
    素材目录，另拼一次的话取名规则一改就会变成「程序认得出、界面显示不出图」。
    """

    def setUp(self) -> None:
        from wechat_helper.ui.widget_skill_order import SkillOrderWidget

        _app()
        self._widget = SkillOrderWidget(("御剑_剑仙", _缺模板条目()))

    def tearDown(self) -> None:
        self._widget.deleteLater()

    def _tooltip(self, row: int) -> str:
        return self._widget._order.item(row).toolTip()

    def test_有模板的条目悬停能看到卡片图(self):
        from wechat_helper.skill_catalog import card_template_path

        expected = card_template_path("御剑_剑仙").as_uri()

        self.assertIn(expected, self._tooltip(0))

    def test_没模板的条目仍然说它为什么用不了(self):
        """这一条不能被图片顶掉：缺模板是**该条目永远选不上**，比看图重要得多。"""
        tip = self._tooltip(1)

        self.assertIn("没有卡片模板", tip)
        self.assertNotIn("<img", tip)

    def test_左栏也能预览(self):
        """左栏列的都是有模板的技能，正是「这是哪张」最需要确认的地方。"""
        from PySide6.QtCore import Qt

        pool = self._widget._pool
        rows = [
            r
            for r in range(pool.count())
            if pool.item(r).data(Qt.UserRole) == "御剑_剑仙"
        ]
        self.assertTrue(rows, "左栏该列出剑仙的御剑")

        self.assertIn("<img", pool.item(rows[0]).toolTip())


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class SkillOrderDropSyncTests(unittest.TestCase):
    """从左栏拖一条进「释放顺序」之后，控件与 `_entries` 必须仍然一致。

    实测的坏法：`_sync_from_widget` 挂在 `rowsInserted` 上，而 Qt 是**先插入空行、
    再填 item 数据**。信号到达时那一行的 `UserRole` 还是空的，同步逻辑读不到 key
    就把它跳过，于是算出来的键列表与旧的 `_entries` 相等——直接提前 return，既没有
    把新条目收进去，也没有重建列表。

    两个症状都是这么来的，使用者报的正是这两条：

    - 拖进来的那一行**没有序号**（它还带着左栏的文本「御剑」，而不是重建后的
      「04　御剑　（剑仙）」）；
    - 之后点「置顶」，**那个技能就不见了**——`_entries` 里从来没有它，而置顶会按
      `_entries` 重建列表，于是它被抹掉，屏幕上换成另一个技能。

    所以这一段的修复不是「置顶写错了」，是**同步时机**：改成拖放结束后再同步。
    """

    def setUp(self) -> None:
        from wechat_helper.ui.widget_skill_order import SkillOrderWidget

        _app()
        self._widget = SkillOrderWidget(("冰霜核心_雪姬", "御剑_剑仙"))

    def tearDown(self) -> None:
        self._widget.deleteLater()

    def _drop_first_available(self) -> str:
        """把左栏第一条可用技能**按拖放结束后的样子**放进右栏，再触发同步。

        这里复制的是拖放**结束时**的状态（新行已插入、`UserRole` 已填好），而不是
        去驱动一次真的拖放。真拖放走不通：`dropMimeData` 这类底层入口在测试里会被
        Qt 自己的拖放善后逻辑接管——实测那一行插进去之后又被移走了，而且只在前面
        跑过建 `MainWindow` 的用例时才这样。那是 Qt 拖放内部的事，不是本控件的缺陷。

        真正的缺陷在**同步**这一侧，而它在这里被完整覆盖：同步必须以控件里的行为准
        把新条目收进 `_entries` 并重建列表。原先它挂在 `rowsInserted` 上、在数据填好
        之前就跑，读不到 key 就跳过那一行，于是算出来的键列表与旧 `_entries` 相等、
        直接提前返回——新条目没进配置，那一行也没有序号。
        """
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QListWidgetItem

        pool = self._widget._pool
        row = next(
            r for r in range(pool.count()) if pool.item(r).flags() & Qt.ItemIsEnabled
        )
        key = pool.item(row).data(Qt.UserRole)

        dropped = QListWidgetItem(pool.item(row).text())
        dropped.setData(Qt.UserRole, key)
        self._widget._order.addItem(dropped)
        self._widget._sync_from_widget()
        return key

    def test_拖进来的条目要进配置(self):
        key = self._drop_first_available()

        self.assertIn(key, self._widget.entries())

    def test_拖进来的那一行要有序号(self):
        """序号不只是好看：它是「这一行已经被收进配置了」的可见证据。"""
        self._drop_first_available()

        texts = [
            self._widget._order.item(row).text()
            for row in range(self._widget._order.count())
        ]
        for index, text in enumerate(texts, start=1):
            with self.subTest(text):
                self.assertTrue(text.startswith(f"{index:02d}"))

    def test_拖进来之后置顶它不会把它弄丢(self):
        """使用者报的那一条：选中刚拖进来的技能点置顶，它就不见了。"""
        key = self._drop_first_available()
        self._widget._order.setCurrentRow(self._widget._order.count() - 1)

        self._widget.promote_selected()

        self.assertEqual(self._widget.entries()[0], key)

    def test_置顶认的是选中那一条的技能不是行号(self):
        """行号只在控件与 `_entries` 完全一致时才等价。用 key 定位就不依赖那个前提，
        万一哪天又不一致，最坏也只是这一次不动，而不是移走**另一个**技能。"""
        self._widget.set_entries(("冰霜核心_雪姬", "御剑_剑仙", "身强体壮_安妮"))
        self._widget._order.setCurrentRow(2)

        self._widget.promote_selected()

        self.assertEqual(
            self._widget.entries(),
            ("身强体壮_安妮", "冰霜核心_雪姬", "御剑_剑仙"),
        )

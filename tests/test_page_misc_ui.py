# -*- coding: utf-8 -*-
"""配置界面「杂项任务」页。

**每个控件都必须接上信号**，不只是解灰——「解灰」和「接线」是两件事。漏掉的
后果格外难认：控件看着能编辑、也确实显示着你填的值，但值只停在屏幕上，
保存按钮一直是灰的，人得到的结论是「这一页没有保存的地方」。
兑换黄金罗盘那三项就这么静默失效过一次。

**`ui/` 不许自己扫素材目录**：界面另扫一遍的话，哪天改了取名规则就会出现
「程序认得出、界面列不出」这种对不上的状态。
"""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from tests._live_config import live_user_payload

try:  # pragma: no cover - 装没装 Qt 是环境差异，不是分支
    from PySide6.QtWidgets import QApplication

    HAS_QT = True
except ImportError:  # pragma: no cover
    HAS_QT = False

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PAGE_SOURCE = _PROJECT_ROOT / "wechat_helper" / "ui" / "page_misc.py"


def _app():
    return QApplication.instance() or QApplication([])


def _temp_user_config() -> Path:
    """把真实配置复制一份到临时目录再改，并**去掉「杂项任务」那一节**。

    复制是因为界面的一部分改动会立刻落盘，真拿仓库那份跑会把使用者的配置改掉。

    **去掉那一节则是这一整组用例的输入前提**：它们测的全是「这一节还不存在时，
    页面怎么把它建出来」——不产生半吊子对象、勾了哪几个位置就写哪几个、改了
    算不算未保存。留着使用者自己那一节的话，页面一打开六个位置就全是勾上的，
    于是「勾两个 → 应该只有两个」当场就错。

    这正是 CLAUDE.md 那条「**测试不许挂在使用者的配置选择上**」：使用者
    2026-08-13 在界面上打开图腾洗炼、勾满六个部位之后，这一组一次红了 9 条，
    而那既不是回归也不是配置错误。用来验证逻辑的**输入**要写在测试里，不能
    从使用者当前拨成什么去读。
    """
    tmp = Path(tempfile.mkdtemp())
    # **另外两条流水线的开关也要钉回出厂姿势**（`live_user_payload()`）：摘掉
    # 「杂项任务」之后，使用者若恰好把合作模式与日常任务也关着，就凑成了
    # 「三条全关」——`config.py` 拒绝这种配置，于是保存那几条用例报的是
    # 「程序没有任何事情可做」，与被测的东西毫无关系（实机 2026-08-18 12:57）。
    payload = live_user_payload()
    payload.pop("杂项任务", None)
    path = tmp / "用户设置.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# 图腾洗炼已停用（`config.TOTEM_REFORGE_RETIRED`，2026-10-03）。这一组测的是
# **洗炼机制本身**——它没删、哪天要恢复只翻那个常量——所以整个模块临时拨回 False。
# 「停用后一律按关」由 `tests/test_reforge_retired.py` 钉着。
_停用补丁 = []


def setUpModule() -> None:
    from unittest import mock

    # **顺序有讲究：先 page_misc、后 config。** 反过来的话 page_misc 会在 config
    # 已被拨成 False 之后才第一次 import，把 False 当成「原值」记下，模块结束时
    # 恢复的也是 False——后面的用例看到的就是一个没停用的页面。
    for 目标 in ("wechat_helper.ui.page_misc.TOTEM_REFORGE_RETIRED", "wechat_helper.config.TOTEM_REFORGE_RETIRED"):
        补丁 = mock.patch(目标, False)
        补丁.start()
        _停用补丁.append(补丁)


def tearDownModule() -> None:
    while _停用补丁:
        _停用补丁.pop().stop()


class 不扫素材目录Tests(unittest.TestCase):
    """扫源码，不需要 Qt。"""

    def test_不自己扫装备特效目录(self):
        源码 = _PAGE_SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("装备特效", 源码)
        self.assertNotIn("glob(", 源码)

    def test_特效名单来自公共库(self):
        源码 = _PAGE_SOURCE.read_text(encoding="utf-8")
        self.assertIn("effect_catalog", 源码)


class 控件接线Tests(unittest.TestCase):
    """扫源码：每个 Switch / Spin / 复选框都要出现在某个 connect 里。"""

    def test_每个控件都接了信号(self):
        源码 = _PAGE_SOURCE.read_text(encoding="utf-8")
        建了 = set(
            re.findall(
                r"self\.(_[A-Za-z0-9_]+)\s*=\s*(?:Switch|Spin|QCheckBox|QRadioButton)\(",
                源码,
            )
        )
        接了 = set(re.findall(r"self\.(_[A-Za-z0-9_]+)\.[a-zA-Z]+\.connect\(", 源码))
        self.assertEqual(建了 - 接了, set(), "这些控件建了但没接信号")

    def test_不直接new_QSpinBox(self):
        源码 = _PAGE_SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("QSpinBox(", 源码)


class 置灰不当错误Tests(unittest.TestCase):
    def test_缺模板用noTemplate属性而不是disabled(self):
        # 停用不是出错，两者不能共用一种外观。整块置灰（关掉图腾洗炼开关）会让
        # 每一个正常值都套上错误色——难度层标签就这么误报过一次。
        源码 = _PAGE_SOURCE.read_text(encoding="utf-8")
        self.assertIn("noTemplate", 源码)


# ------------------------------------------------------------------ Qt 行为测试


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class MiscPageTests(unittest.TestCase):
    """真的建出窗口，逐控件核对读写与信号。"""

    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_misc import MiscPage

        _app()
        self._doc = load_document(_temp_user_config())
        self._page = MiscPage(self._doc)

    def tearDown(self) -> None:
        self._page.deleteLater()
        # deleteLater 只是排队：不刷掉就每个用例漏一个活窗口，后面的用例越跑越慢。
        from PySide6.QtCore import QEvent as _QEvent
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.sendPostedEvents(None, _QEvent.Type.DeferredDelete)

    def _section(self) -> dict:
        return self._doc.data.get("杂项任务", {})

    def _reforge(self) -> dict:
        return self._section().get("图腾洗炼", {})

    # ---------------------------------------------------------- 打开就该干净

    def test_配置里没有这一节时_打开页面不产生半吊子对象(self):
        """这是本页最容易踩的坑：`doc.data.setdefault(...)` 只要在 `reload_from_document`
        里被调用一次，就会往配置里留下一个不完整的「杂项任务」/「图腾洗炼」对象——
        那个对象比缺失更糟：解析器一看到对象存在就要求写全，「一个字段都没碰过」反而
        会在保存时报错。

        输入由 `_temp_user_config()` 造出来（那一节被摘掉），**不是读使用者当前
        配了什么**——原先这条叫「真实配置里没有这一节」，而使用者一旦在界面上把
        图腾洗炼打开，它就红了。"""
        self.assertNotIn("杂项任务", self._doc.data)

    def test_打开后仍然能用真解析器存下去(self):
        """不碰任何控件、直接走一次真正的保存流程（`config_io.save_document` 内部
        用的就是 `load_runtime_config` 试解析），必须成功——这是「界面不做校验，
        校验的唯一权威是 config.py」这条的最直接验收。失败时 `save_document`
        抛 `ConfigError`，让它直接冒出来即可让测试失败并带上原因。"""
        from wechat_helper.config_io import save_document

        save_document(self._doc)

    # ---------------------------------------------------------------- 总开关

    def test_总开关写回配置(self):
        self._page.set_enabled(True)

        self.assertIs(self._section()["启用"], True)

    def test_总开关改了要算未保存(self):
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.set_enabled(True)

        self.assertEqual(len(收到), 1)

    def test_关掉总开关时下层整块置灰(self):
        self._page.set_enabled(False)

        self.assertFalse(self._page.body_widget().isEnabled())

    def test_开总开关时下层能编辑(self):
        self._page.set_enabled(True)

        self.assertTrue(self._page.body_widget().isEnabled())

    # -------------------------------------------------------------- 洗炼开关

    def test_图腾洗炼开关写回配置(self):
        self._page.set_reforge_enabled(True)

        self.assertIs(self._reforge()["启用"], True)

    def test_图腾洗炼开关改了要算未保存(self):
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.set_reforge_enabled(True)

        self.assertEqual(len(收到), 1)

    def test_关掉洗炼开关时位置目标判定整块置灰(self):
        self._page.set_reforge_enabled(False)

        self.assertFalse(self._page.reforge_body_widget().isEnabled())

    def test_只拨洗炼开关也把四项一起补齐(self):
        """校验要求「写了图腾洗炼就得写全四项」，只写「启用」的话保存会被试解析
        挡下来，人看到的会是「拨了个开关就存不进去」。"""
        self._page.set_reforge_enabled(True)

        self.assertEqual(
            sorted(self._reforge()),
            sorted(["启用", "洗炼位置", "洗炼目标", "目标判定"]),
        )

    # ---------------------------------------------------------------- 洗炼位置

    def test_勾选洗炼位置写回配置(self):
        self._page.set_slot("项链", True)
        self._page.set_slot("戒指", True)

        self.assertEqual(self._reforge()["洗炼位置"], ["项链", "戒指"])

    def test_洗炼位置按固定顺序写回_与勾选先后无关(self):
        """顺序即执行顺序，由游戏底部图标从左到右定死，不能按「先勾哪个」来。"""
        self._page.set_slot("铠甲", True)
        self._page.set_slot("项链", True)

        self.assertEqual(self._reforge()["洗炼位置"], ["项链", "铠甲"])

    def test_取消勾选洗炼位置也写回配置(self):
        self._page.set_slot("项链", True)
        self._page.set_slot("项链", False)

        self.assertEqual(self._reforge()["洗炼位置"], [])

    def test_洗炼位置改了要算未保存(self):
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.set_slot("项链", True)

        self.assertEqual(len(收到), 1)

    def test_六个洗炼位置都在(self):
        from wechat_helper.config import REFORGE_SLOTS

        for name in REFORGE_SLOTS:
            with self.subTest(位置=name):
                self._page.set_slot(name, True)
                self.assertTrue(self._page.slot_checked(name))

    # ---------------------------------------------------------------- 洗炼目标

    def test_勾选洗炼目标写回配置(self):
        self._page.set_target("银币装", True)

        self.assertEqual(self._reforge()["洗炼目标"], ["银币装"])

    def test_洗炼目标改了要算未保存(self):
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.set_target("银币装", True)

        self.assertEqual(len(收到), 1)

    def test_四个洗炼目标都在(self):
        from wechat_helper.config import REFORGE_TARGETS

        for name in REFORGE_TARGETS:
            with self.subTest(目标=name):
                self._page.set_target(name, True)
                self.assertTrue(self._page.target_checked(name))

    def test_图腾装缺模板标了noTemplate属性(self):
        box = self._page.target_checkbox("图腾装")

        self.assertTrue(box.property("noTemplate"))

    def test_银币装有模板不标noTemplate(self):
        box = self._page.target_checkbox("银币装")

        self.assertFalse(box.property("noTemplate"))

    def test_数条数的两个目标不标noTemplate(self):
        """「两条属性」「三条属性」数的是徽章条数，和名字模板无关，
        不该被误判成缺模板。"""
        for name in ("两条属性", "三条属性"):
            with self.subTest(目标=name):
                box = self._page.target_checkbox(name)
                self.assertFalse(box.property("noTemplate"))

    # ---------------------------------------------------------------- 目标判定

    def test_默认是任一满足(self):
        self.assertFalse(self._page.match_all_selected())

    def test_切到同时满足写回配置(self):
        self._page.set_match_all(True)

        self.assertEqual(self._reforge()["目标判定"], "同时满足")

    def test_切回任一满足写回配置(self):
        self._page.set_match_all(True)
        self._page.set_match_all(False)

        self.assertEqual(self._reforge()["目标判定"], "任一满足")

    def test_目标判定改了要算未保存(self):
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.set_match_all(True)

        self.assertEqual(len(收到), 1)

    # -------------------------------------------------------------- 红字提示

    def test_一个位置都不勾时显示提示(self):
        self._page.set_reforge_enabled(True)

        self.assertIn("位置", self._page.warning_text())

    def test_一个目标都不勾时显示提示(self):
        self._page.set_reforge_enabled(True)

        self.assertIn("目标", self._page.warning_text())

    def test_都勾了提示消失(self):
        self._page.set_slot("项链", True)
        self._page.set_target("银币装", True)

        self.assertEqual(self._page.warning_text(), "")

    # -------------------------------------------------------------- 撤销/重读

    def test_reload会把控件刷回doc_data的值(self):
        self._doc.data["杂项任务"] = {
            "启用": True,
            "图腾洗炼": {
                "启用": True,
                "洗炼位置": ["戒指", "靴子"],
                "洗炼目标": ["图腾装"],
                "目标判定": "同时满足",
            },
        }

        self._page.reload_from_document()

        self.assertTrue(self._page.slot_checked("戒指"))
        self.assertTrue(self._page.slot_checked("靴子"))
        self.assertFalse(self._page.slot_checked("项链"))
        self.assertTrue(self._page.target_checked("图腾装"))
        self.assertTrue(self._page.match_all_selected())

    def test_reload后再存也能通过真解析器(self):
        """连着「读进来一份已经启用的配置」这条路也要能存回去。"""
        from wechat_helper.config_io import save_document

        self._doc.data["杂项任务"] = {
            "启用": True,
            "图腾洗炼": {
                "启用": True,
                "洗炼位置": ["项链"],
                "洗炼目标": ["银币装"],
                "目标判定": "任一满足",
            },
        }
        self._page.reload_from_document()

        save_document(self._doc)

    def test_说明数组保存后原样保留(self):
        """「说明」数组是文档本身，不是可再生数据，读写时必须原样搬运。"""
        from wechat_helper.config_io import DESCRIPTION_KEY, save_document

        原说明 = self._doc.data.get(DESCRIPTION_KEY)
        self._page.set_enabled(True)

        save_document(self._doc)

        重读 = self._doc.data.get(DESCRIPTION_KEY)
        self.assertEqual(重读, 原说明)


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class MiscPageNavTests(unittest.TestCase):
    """主窗口要有这个页签，且改动要算进未保存计数（与日常任务同一套坑）。"""

    def setUp(self) -> None:
        from wechat_helper.ui.main_window import MainWindow

        _app()
        self._window = MainWindow(user_path=_temp_user_config())

    def tearDown(self) -> None:
        self._window.deleteLater()
        # deleteLater 只是排队：不刷掉就每个用例漏一个活窗口，后面的用例越跑越慢。
        from PySide6.QtCore import QEvent as _QEvent
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.sendPostedEvents(None, _QEvent.Type.DeferredDelete)

    def test_导航里有杂项任务(self):
        self.assertIn("misc", self._window.nav_keys())

    def test_杂项任务夹在日常任务与运行日志之间(self):
        keys = self._window.nav_keys()
        # 日常任务之后、运行日志之前；中间可以夹别的流水线页（工会任务、竞技场）。
        self.assertGreater(
            keys.index("misc"), keys.index("daily"),
            "放在合作模式下面会让人以为它是合作模式的一部分",
        )
        self.assertEqual(keys.index("log"), keys.index("misc") + 1)

    def test_改了杂项任务算未保存改动(self):
        before = self._window.dirty_count()

        self._window.misc_page().set_enabled(True)

        self.assertGreater(self._window.dirty_count(), before)

    def test_撤销修改会把杂项任务页也刷回来(self):
        """漏掉这一页的表现是：撤销之后配置已经回到旧值，而控件还显示新值
        ——界面与配置从此对不上，且没有任何提示。"""
        原值 = self._window.misc_page().enabled_checked()
        self._window.misc_page().set_enabled(not 原值)

        self._window.undo()

        self.assertEqual(self._window.misc_page().enabled_checked(), 原值)


if __name__ == "__main__":
    unittest.main()

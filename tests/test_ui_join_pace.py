# -*- coding: utf-8 -*-
"""配置界面：抢队节奏那两个数字框。

两条项目里反复吃亏的纪律在这里都适用：

- **数字框必须用 `ui/spin.py` 的 `Spin`**（Windows 11 样式把加减按钮并排放、
  QSS 一介入就不画箭头，有扫源码的测试守着）；
- **每个 `Spin` 都必须接上信号**。漏掉的后果格外难认：控件看着能编辑、也确实
  显示着你填的数，但值只停在屏幕上——不写进 `doc.data`、也不算「未保存」，
  于是保存按钮一直是灰的，人得到的结论是「这一页没有保存的地方」。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests._live_config import write_pinned_user_config

try:
    from PySide6.QtWidgets import QApplication  # noqa: F401

    HAS_QT = True
except Exception:  # pragma: no cover
    HAS_QT = False


def _app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _role_presets() -> dict:
    from wechat_helper.config import DEFAULT_PRESET_ROOT

    return {
        role: json.loads(
            (DEFAULT_PRESET_ROOT / role / "默认方案.json").read_text(encoding="utf-8")
        )
        for role in ("队长", "队员")
    }


def _temp_user_config() -> Path:
    tmp = Path(tempfile.mkdtemp())
    path = write_pinned_user_config(tmp / "用户设置.json")
    # **把这一节摘掉**：这一组测的是「它还不存在时页面怎么把它建出来」，
    # 拿使用者当前配了什么当输入的话，测的就成了使用者的选择。
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["合作模式"]["队员"].pop("抢队节奏", None)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 抢队节奏Tests(unittest.TestCase):
    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_coop import CoopPage

        _app()
        self._doc = load_document(_temp_user_config())
        self._page = CoopPage(self._doc, _role_presets())

    def tearDown(self) -> None:
        self._page.deleteLater()
        # deleteLater 只是排队：不刷掉就每个用例漏一个活窗口，后面的用例越跑越慢。
        from PySide6.QtCore import QEvent as _QEvent
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.sendPostedEvents(None, _QEvent.Type.DeferredDelete)

    def _节(self) -> dict:
        return self._doc.data["合作模式"]["队员"].get("抢队节奏", {})

    def test_两个框都在(self) -> None:
        self.assertIsNotNone(self._page.join_attempts_spin())
        self.assertIsNotNone(self._page.join_rest_spin())

    def test_改次数写进配置(self) -> None:
        self._page.join_attempts_spin().setValue(12)

        self.assertEqual(12, self._节()["连点几下没进队就歇"])

    def test_难度复核框默认十局_改了写进配置_并发出changed信号(self) -> None:
        """使用者 2026-10-09：难度筛选确认过一次就沿用，每隔几局复核一次。"""
        self.assertEqual(10, self._page.difficulty_recheck_spin().value())
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.difficulty_recheck_spin().setValue(3)

        self.assertEqual(3, self._节()["难度每几局复核一次"])
        self.assertTrue(收到)
        # 整节一起写：必填的两项不能因此丢掉
        self.assertLessEqual({"连点几下没进队就歇", "歇多少秒再抢"}, set(self._节()))

    def test_改秒数写进配置(self) -> None:
        self._page.join_rest_spin().setValue(8)

        self.assertEqual(8, self._节()["歇多少秒再抢"])

    def test_一改就发出changed信号(self) -> None:
        """`MainWindow` 靠这个信号重算「未保存 N 处」并解灰保存按钮。
        不发的话控件看着能编辑，人却找不到保存的地方。"""
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.join_attempts_spin().setValue(12)

        self.assertTrue(收到, "改了值必须发 changed")

    def test_只拨一个也把整节写全(self) -> None:
        """校验那边要求「写了这一节就得写全」。只写一项的话保存会被试解析挡下来，
        而人看到的是「拨了个数就存不进去」——那种报错完全指不到这里。
        """
        self._page.join_attempts_spin().setValue(12)

        # 必填的两项一个都不能少（第三项「点击速度」是可缺省的，写不写都行）。
        self.assertLessEqual({"连点几下没进队就歇", "歇多少秒再抢"}, set(self._节()))

    def test_缺这一节时按出厂值显示(self) -> None:
        """页面不能显示 0——那会让人以为「配的就是 0」，而实际跑的是出厂值。"""
        from wechat_helper.team_workflow import JOIN_RETRY_SECONDS, MAX_JOIN_ATTEMPTS

        self.assertEqual(MAX_JOIN_ATTEMPTS, self._page.join_attempts_spin().value())
        self.assertEqual(int(JOIN_RETRY_SECONDS), self._page.join_rest_spin().value())


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class 点击速度Tests(unittest.TestCase):
    def setUp(self) -> None:
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_coop import CoopPage

        _app()
        self._doc = load_document(_temp_user_config())
        self._page = CoopPage(self._doc, _role_presets())

    def tearDown(self) -> None:
        self._page.deleteLater()
        # deleteLater 只是排队：不刷掉就每个用例漏一个活窗口，后面的用例越跑越慢。
        from PySide6.QtCore import QEvent as _QEvent
        from PySide6.QtWidgets import QApplication as _QApp
        _QApp.sendPostedEvents(None, _QEvent.Type.DeferredDelete)

    def _节(self) -> dict:
        return self._doc.data["合作模式"]["队员"].get("抢队节奏", {})

    def test_三个档都有(self) -> None:
        self.assertEqual(("快", "中", "慢"), tuple(self._page.join_speed_buttons()))

    def test_缺这一项时选中中档(self) -> None:
        """页面不能一个都不选——那样人看不出当前跑的是哪一档。"""
        选中 = [名 for 名, 钮 in self._page.join_speed_buttons().items() if 钮.isChecked()]

        self.assertEqual(["中"], 选中)

    def test_点一下就写进配置(self) -> None:
        self._page.join_speed_buttons()["快"].setChecked(True)

        self.assertEqual("快", self._节()["点击速度"])

    def test_改了要发changed(self) -> None:
        收到 = []
        self._page.changed.connect(lambda: 收到.append(1))

        self._page.join_speed_buttons()["慢"].setChecked(True)

        self.assertTrue(收到, "改了值必须发 changed，否则保存按钮一直是灰的")

    def test_写的时候整节都在(self) -> None:
        """只写「点击速度」一项的话校验会拒（那一节要求前两项写全）。"""
        self._page.join_speed_buttons()["快"].setChecked(True)

        self.assertEqual(
            {"连点几下没进队就歇", "歇多少秒再抢", "点击速度", "难度每几局复核一次"},
            set(self._节()),
        )


if __name__ == "__main__":
    unittest.main()

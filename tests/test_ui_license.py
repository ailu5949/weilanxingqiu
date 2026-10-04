# -*- coding: utf-8 -*-
"""授权页与 F8 门控。

## 界面上必须有的三样（spec 前台 2）

级别（月卡/季卡…）、到期日、机器码。**机器码要能一键复制**——指纹全变时客服
要靠它手工绑定，而让使用者用鼠标去选一串 64 位十六进制是不现实的。

## Qt 的坑：`isEnabled()` 会受父控件影响

`CLAUDE.md` 记着这一条（2026-08-18 一次红了 16 条）：整节被 `setEnabled(False)`
时，子控件的 `isEnabled()` 也返回 False。所以测「这个按钮该不该能点」时，
要确认父控件是启用的。

## 时钟必须能注入

计划里那条「还剩 12 天」没有给页面注入时钟，于是断言 `"12" in 文本` **只在
2026-09-03 当天成立**——次日就是 11 天。那不是「测试写错了」这么简单：一条
只在某一天绿的测试，会在一次与它毫无关系的改动之后变红，而排查会从最近的
提交找起，那里什么都没有。所以 `LicensePage` 收一个 `clock`。
"""
from __future__ import annotations

import datetime as dt
import re
import unittest

try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - 没装 Qt 的机器跳过
    QApplication = None

from wechat_helper.license import state

UTC = dt.timezone.utc
现在 = dt.datetime(2026, 9, 3, 12, 0, tzinfo=UTC)
到期 = 现在 + dt.timedelta(days=12)


def _决定(status, reason="", payload=None):
    return state.Decision(status, reason, payload)


_有效 = _决定(
    state.LicenseStatus.有效, "授权有效",
    {"tier": "月卡", "expires_at": 到期.isoformat(),
     "code": "XLZS-AAAA-BBBB-CCCC", "machine_id": "M1"},
)


def _本地日期(时刻: dt.datetime) -> str:
    """把 UTC 时刻换成**本机时区**那一天。

    页面显示的必须是使用者日历上的那一天，所以这里也按本机时区算——写死
    `2026-09-15` 的话，这条测试在 UTC+13 以东的机器上会失败，而失败的样子
    与「代码坏了」一模一样。
    """
    return 时刻.astimezone().strftime("%Y-%m-%d")


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 授权页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _页(self, 决定):
        from wechat_helper.ui.page_license import LicensePage

        class _假门:
            def refresh(self, purpose):
                return 决定

            def activate(self, code):
                return 决定

        页 = LicensePage(_假门(), fingerprint_text="ABC123", clock=lambda: 现在)
        self.addCleanup(页.deleteLater)
        return 页

    def test_有效时显示级别与到期日(self):
        页 = self._页(_有效)
        页.apply(_有效)
        文本 = 页.摘要文本()

        self.assertIn("月卡", 文本)
        self.assertIn(_本地日期(到期), 文本)

    def test_到期日按_年_月_日_排(self):
        """「9/15」这种写法在中国与美国读出来是两个日子。"""
        页 = self._页(_有效)
        页.apply(_有效)

        self.assertRegex(页.摘要文本(), r"\d{4}-\d{2}-\d{2}")

    def test_有效时显示还剩几天(self):
        """只给日期的话，使用者要自己掐指头算——而续费提醒正是靠这个数。"""
        页 = self._页(_有效)
        页.apply(_有效)

        self.assertIn("12", 页.摘要文本())

    def test_刚买的三十天卡就显示三十天_不是二十九(self):
        """**每一单都会发生的信任问题。**

        30 天卡在激活那一刻还剩 29.9999 天，向下取整是 29——买家刚付完钱，
        第一眼看到「月卡 · 还剩 29 天」。

        上面那条 `test_有效时显示还剩几天` 验不到它：那里的到期日是**整 12 天**，
        向上向下取整得数一样，「有没有零头」这一维恰好从没变过。这是本分支第六次
        撞上同一形态——与「已获得奖励」页三张取材图碰巧全是六行是同一课。
        """
        刚买 = _决定(
            state.LicenseStatus.有效, "授权有效",
            {"tier": "月卡",
             "expires_at": (现在 + dt.timedelta(days=30) - dt.timedelta(seconds=1)).isoformat()},
        )
        页 = self._页(刚买)
        页.apply(刚买)

        self.assertIn("30", 页.摘要文本().split("还剩")[-1], f"少给了一天：{页.摘要文本()}")

    def test_最后不到一天时显示一天_不是零天(self):
        """向上取整的另一头。显示「还剩 0 天」而卡其实还能用，人会以为已经废了。"""
        快没了 = _决定(
            state.LicenseStatus.有效, "授权有效",
            {"tier": "月卡", "expires_at": (现在 + dt.timedelta(hours=3)).isoformat()},
        )
        页 = self._页(快没了)
        页.apply(快没了)

        self.assertIn("1", 页.摘要文本().split("还剩")[-1])

    def test_还剩几天是按注入的时钟算的(self):
        """把时钟往前拨三天，剩余天数就该跟着变——否则那个数是写死的。"""
        from wechat_helper.ui.page_license import LicensePage

        class _假门:
            def refresh(self, purpose):
                return _有效

            def activate(self, code):
                return _有效

        页 = LicensePage(
            _假门(), fingerprint_text="ABC", clock=lambda: 现在 + dt.timedelta(days=3)
        )
        self.addCleanup(页.deleteLater)
        页.apply(_有效)

        self.assertIn("9", 页.摘要文本())
        self.assertNotIn("12", 页.摘要文本().split("还剩")[-1])

    def test_已经过了到期时刻也不显示负数(self):
        """页面手里拿的是**上一次**算出来的结论，而时钟一直在走。

        窗口开着过了到期那一刻（下一次心跳还没到），剩余天数就会变成 −1，
        而「还剩 -1 天」是一句谁也解释不了的话。夹到 0 才说得通。
        """
        过期了 = _决定(
            state.LicenseStatus.有效, "授权有效",
            {"tier": "月卡", "expires_at": (现在 - dt.timedelta(days=3)).isoformat()},
        )
        页 = self._页(过期了)
        页.apply(过期了)
        尾巴 = 页.摘要文本().split("还剩")[-1]

        self.assertNotIn("-", 尾巴, f"显示了负的剩余天数：{页.摘要文本()}")
        self.assertIn("0", 尾巴)

    def test_到期日按本机时区算_不是_UTC(self):
        """载荷里是 UTC，而使用者关心的是**自己日历上**的那一天。

        两者只在一天里的某几个小时不同，所以这条要**按本机时区现造一个
        「UTC 那天」与「本地那天」不一样的时刻**——写死一个时刻的话，这条断言
        在半数时区里退化成一句空话（实测本机 UTC+8 时，用 12:00 那个时刻，
        把 `astimezone()` 整个删掉测试照样绿）。
        """
        偏移 = dt.datetime.now().astimezone().utcoffset()
        if not 偏移:
            self.skipTest("本机就在 UTC 上，这条区分不出来")
        # 东半球取当天将尽，西半球取当天刚起——两边都会跨到另一个本地日期。
        时刻 = dt.datetime(2026, 9, 15, 23, 30 if 偏移 > dt.timedelta(0) else 0, tzinfo=UTC)
        if 偏移 < dt.timedelta(0):
            时刻 = dt.datetime(2026, 9, 15, 0, 30, tzinfo=UTC)
        d = _决定(
            state.LicenseStatus.有效, "授权有效",
            {"tier": "月卡", "expires_at": 时刻.isoformat()},
        )
        页 = self._页(d)
        页.apply(d)

        self.assertIn(_本地日期(时刻), 页.摘要文本())
        self.assertNotIn(时刻.strftime("%Y-%m-%d"), 页.摘要文本(), "显示的是 UTC 那一天")

    def test_未激活时输入框可用_而且不显示假的到期日(self):
        d = _决定(state.LicenseStatus.未激活, "请输入激活码")
        页 = self._页(d)
        页.apply(d)

        self.assertTrue(页._输入框.isEnabled())
        self.assertTrue(页.isEnabled(), "父控件被禁用时子控件的 isEnabled 也是 False")
        self.assertNotIn("到期", 页.摘要文本())

    def test_失效时把原因原样显示出来(self):
        """状态机已经把话写好了，界面再编一句会出现两种说法。"""
        d = _决定(state.LicenseStatus.失效, "这张卡已经在别的电脑上激活了")
        页 = self._页(d)
        页.apply(d)

        self.assertIn("别的电脑", 页.摘要文本())

    def test_宽限中要把还能用多久说出来(self):
        """这句话是状态机算好的，界面照搬——断网时它是使用者唯一的信息。"""
        d = _决定(state.LicenseStatus.宽限中, "暂时联不上授权服务器，还能继续使用约 21 小时")
        页 = self._页(d)
        页.apply(d)

        self.assertIn("21", 页.摘要文本())

    def test_机器码能一键复制(self):
        页 = self._页(_有效)

        页._复制机器码()

        self.assertEqual(QApplication.clipboard().text(), "ABC123")

    def test_apply_会发信号(self):
        """底栏靠这个信号跟着一起更新，漏了的话底栏永远停在启动那一刻。"""
        页 = self._页(_有效)
        收到 = []
        页.授权变化.connect(收到.append)

        页.apply(_有效)

        self.assertEqual([d.status for d in 收到], [state.LicenseStatus.有效])

    def test_点激活会把输入框里的卡密交给门(self):
        from wechat_helper.ui.page_license import LicensePage

        记 = []

        class _假门:
            def refresh(self, purpose):
                return _有效

            def activate(self, code):
                记.append(code)
                return _有效

        页 = LicensePage(_假门(), fingerprint_text="ABC", clock=lambda: 现在)
        self.addCleanup(页.deleteLater)
        页._输入框.setText("  xlzs-aaaa-bbbb-cccc  ")

        页._点激活()

        self.assertEqual(记, ["XLZS-AAAA-BBBB-CCCC"], "两头的空格要去掉、小写要转大写")

    def test_没有门时是源码模式_不逼人激活(self):
        from wechat_helper.ui.page_license import LicensePage

        页 = LicensePage(None, fingerprint_text="ABC", clock=lambda: 现在)
        self.addCleanup(页.deleteLater)

        self.assertIn("源码模式", 页.摘要文本())
        self.assertFalse(页._激活按钮.isEnabled())


class 门控Tests(unittest.TestCase):
    """F8 门控是纯判断，不需要 Qt。"""

    def test_有效与宽限中可以启动(self):
        from wechat_helper.ui.page_license import 可以启动

        self.assertTrue(可以启动(_决定(state.LicenseStatus.有效)))
        self.assertTrue(可以启动(_决定(state.LicenseStatus.宽限中)))

    def test_未激活与失效不可启动(self):
        from wechat_helper.ui.page_license import 可以启动

        self.assertFalse(可以启动(_决定(state.LicenseStatus.未激活)))
        self.assertFalse(可以启动(_决定(state.LicenseStatus.失效)))

    def test_源码模式下门控恒放行(self):
        """开发时不该被授权拦住——与 `gate.enabled()` 是同一条纪律。"""
        from wechat_helper.ui.page_license import 可以启动

        self.assertTrue(可以启动(None))


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 底栏Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _栏(self):
        from wechat_helper.ui.runbar import RunBar

        栏 = RunBar()
        self.addCleanup(栏.deleteLater)
        return 栏

    def test_说得出授权状态(self):
        栏 = self._栏()

        栏.show_license("月卡 · 到期 2026-09-15", ok=True)

        self.assertIn("月卡", 栏.license_text())

    def test_不能启动时用错误色(self):
        """与热键注册失败那条同一路数：底栏是挂机时唯一还看得见的地方。"""
        栏 = self._栏()

        栏.show_license("授权已到期", ok=False)

        self.assertEqual(栏._license.property("role"), "error")

    def test_源码模式下不占地方(self):
        """空文本就整个藏起来，别在底栏留一段空白。"""
        栏 = self._栏()

        栏.show_license("", ok=True)

        self.assertFalse(栏._license.isVisible() and 栏.license_text())


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 主窗口Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import tempfile
        from pathlib import Path

        from tests._live_config import write_pinned_user_config
        from wechat_helper.ui.main_window import MainWindow

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        路径 = write_pinned_user_config(Path(self.tmp.name) / "用户设置.json")
        self._window = MainWindow(user_path=路径)
        self.addCleanup(self._window.deleteLater)

    def test_导航第一位是授权(self):
        """它是使用者打开软件第一件要处理的事；排在后面会让人以为软件坏了。"""
        self.assertEqual(self._window.nav_keys()[0], "license")

    def test_源码模式下按_F8_不会被授权拦住(self):
        """全套手工验证都得先激活一次的话，开发根本没法做。"""
        from wechat_helper.ui.page_license import 可以启动

        self.assertTrue(可以启动(self._window._license_decision))

    def test_装配层没打包时不建门(self):
        """`gate.enabled()` 为假就传 `None`——不建的话它会去联网。"""
        self.assertIsNone(self._window._license_gate)


if __name__ == "__main__":
    unittest.main()


_续费网址 = (
    "https://item.taobao.com/item.htm?id=1083334389729&mi_id=0000NcC_1CY2s9ur2K7FryJXV-v3NOKaJCQHStOpSz24OUY"
    "&spm=a21xtw.29178619.0.0&xxc=shop&skuId=6301052715520"
)


@unittest.skipIf(QApplication is None, "没装 PySide6")
class 立即续费Tests(unittest.TestCase):
    """使用者 2026-10-04：到期日后面放一个「立即续费」，点了打开店铺页。

    打包版里**一直显示**（有效、宽限、到期、还没激活都在）——到期前也可能想续，没激活
    的人同样需要一个买卡的入口。打开网页交给系统默认浏览器，程序自己不联网
    （「只有授权模块能 import 网络栈」那条照旧成立）。
    """

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _页(self, gate=True):
        from wechat_helper.ui.page_license import LicensePage

        class _假门:
            def refresh(self, purpose):
                return _有效

            def activate(self, code):
                return _有效

        self.打开过 = []
        页 = LicensePage(
            _假门() if gate else None, fingerprint_text="ABC123", clock=lambda: 现在,
            open_url=self.打开过.append,
        )
        self.addCleanup(页.deleteLater)
        return 页

    def test_网址就是使用者给的那一个(self):
        from wechat_helper.ui.page_license import 续费网址

        self.assertEqual(_续费网址, 续费网址)

    def test_按钮写着立即续费_紧跟在到期日那一行(self):
        页 = self._页()
        页.apply(_有效)

        self.assertEqual("立即续费", 页.续费按钮().text())
        self.assertIs(页.续费按钮().parentWidget(), 页.摘要标签().parentWidget())

    def test_点了就打开店铺页(self):
        页 = self._页()
        页.续费按钮().click()

        self.assertEqual([_续费网址], self.打开过)

    def test_各种授权状态下都显示(self):
        页 = self._页()
        for 决定 in (
            _有效,
            _决定(state.LicenseStatus.宽限中, "联不上服务器", _有效.payload),
            _决定(state.LicenseStatus.失效, "这张卡已经到期了"),
            _决定(state.LicenseStatus.未激活, "还没有激活"),
        ):
            with self.subTest(status=决定.status.name):
                页.apply(决定)
                self.assertFalse(页.续费按钮().isHidden())

    def test_源码模式不显示(self):
        """源码模式没有授权这回事，放个续费按钮只会让人困惑。"""
        self.assertTrue(self._页(gate=False).续费按钮().isHidden())

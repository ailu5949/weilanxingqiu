# -*- coding: utf-8 -*-
"""验证命令行参数不能进入无授权控制台，以及未激活时的 F8 门控。"""
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from wechat_helper import app

try:
    from PySide6.QtWidgets import QApplication, QPushButton
    HAS_QT = True
except ImportError:
    HAS_QT = False


class PackagedEntryTests(unittest.TestCase):
    def test_无效参数不能进入无授权控制台(self):
        for argv in (["--"], [""], ["--unknown"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), \
                    patch.object(app, "run_resident") as resident:
                with self.assertRaises(SystemExit) as caught:
                    app.main(argv)
                self.assertEqual(caught.exception.code, 2)
            resident.assert_not_called()

    @unittest.skipUnless(HAS_QT, "没装 PySide6")
    def test_界面参数只能进入带授权的界面(self):
        with patch.object(app, "ensure_user_config"), \
                patch.object(app, "run_resident") as resident, \
                patch("wechat_helper.ui.__main__.main", return_value=19) as gui:
            self.assertEqual(app.main(["--gui"]), 19)
        resident.assert_not_called()
        gui.assert_called_once_with()

    def test_源码模式保留控制台运行入口(self):
        with patch("wechat_helper.paths.is_frozen", return_value=False), \
                patch.object(app, "ensure_user_config"), \
                patch.object(app, "run_resident", return_value=71) as resident:
            self.assertEqual(app.main([]), 71)
        resident.assert_called_once_with()


@unittest.skipUnless(HAS_QT, "没装 PySide6")
class UnactivatedWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_无卡密无缓存时按F8不能启动工作线程(self):
        from tests._live_config import write_pinned_user_config
        from wechat_helper.license.fingerprint import Fingerprint
        from wechat_helper.license.gate import LicenseGate
        from wechat_helper.license.state import LicenseStatus
        from wechat_helper.license.store import LicenseStore
        from wechat_helper.runtime import RuntimeState
        from wechat_helper.ui.main_window import MainWindow

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            gate = LicenseGate(
                client=None, store=LicenseStore(root / "授权.json"),
                fingerprint=Fingerprint(board="test", disk="test", guid="test"),
                app_version="test",
            )
            user_path = write_pinned_user_config(root / "用户设置.json")
            with patch("wechat_helper.license.gate.build_default", return_value=gate), \
                    patch("wechat_helper.ui.white_entry.make_white_button",
                          side_effect=lambda: QPushButton("白蛇推荐")):
                window = MainWindow(user_path=user_path)
            try:
                self.assertIsNone(window._config_error())
                with patch.object(window, "_start_worker") as start_worker:
                    window.toggle_start_pause()
                self.assertIs(window._license_decision.status, LicenseStatus.未激活)
                self.assertIs(window._controller.state, RuntimeState.STOPPED)
                self.assertEqual(window._current, "license")
                start_worker.assert_not_called()
            finally:
                window.deleteLater()

    def test_打包版不出现白蛇推荐入口(self) -> None:
        from unittest.mock import patch
        import tempfile
        from tests._live_config import write_pinned_user_config
        from wechat_helper.ui.main_window import MainWindow

        with tempfile.TemporaryDirectory() as folder:
            user_path = write_pinned_user_config(Path(folder) / "用户设置.json")
            with patch("wechat_helper.ui.main_window.sys.frozen", True, create=True):
                window = MainWindow(user_path=user_path)
            try:
                self.assertIsNone(window._white_button)
            finally:
                window.deleteLater()

    def test_打包版没有控制台常驻入口(self) -> None:
        from unittest.mock import patch
        from wechat_helper import app

        with patch("wechat_helper.paths.is_frozen", return_value=True):
            self.assertEqual(app.run_resident(), 2)

    def test_到期弹窗带立即购买并打开浏览器(self) -> None:
        import tempfile
        from unittest.mock import patch
        from license_protocol import errors
        from tests._live_config import write_pinned_user_config
        from wechat_helper.license.state import Decision, LicenseStatus
        from wechat_helper.ui.main_window import MainWindow
        from PySide6.QtWidgets import QMessageBox

        with tempfile.TemporaryDirectory() as folder:
            user_path = write_pinned_user_config(Path(folder) / "用户设置.json")
            window = MainWindow(user_path=user_path)
            try:
                d = Decision(LicenseStatus.失效, "x", error_code=errors.EXPIRED)
                with patch("wechat_helper.ui.page_license._系统浏览器打开") as opened:
                    window._prompt_renew(d)
                    box = window._renew_box
                    self.assertIsNotNone(box)
                    buy = [b for b in box.buttons() if b.text() == "立即购买"][0]
                    buy.click()
                    opened.assert_called_once()
                    self.assertIn("taobao.com", opened.call_args[0][0])
                window._renew_box = None
                window._prompt_renew(Decision(LicenseStatus.失效, "x", error_code=errors.KICKED))
                self.assertIsNone(window._renew_box)
            finally:
                if window._renew_box is not None:
                    window._renew_box.close()
                window.deleteLater()


if __name__ == "__main__":
    unittest.main()

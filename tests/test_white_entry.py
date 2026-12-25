import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from wechat_helper.ui import white_entry

class EntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        local = patch.object(white_entry, "LOCAL_TOOL", Path("missing-test-tool.exe"))
        local.start()
        self.addCleanup(local.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = white_entry.QSettings(str(Path(folder.name) / "test.ini"), white_entry.QSettings.IniFormat)
        stub = patch.object(white_entry, "settings", return_value=settings)
        stub.start()
        self.addCleanup(stub.stop)

    def test_routes(self):
        white_entry.settings().setValue("auto_follow", False)
        button = white_entry.make_white_button()
        self.assertEqual(button.text(), '白蛇推荐')
        with patch.object(white_entry, 'launch') as start:
            for action in button.menu().actions():
                if not action.isSeparator() and not action.isCheckable():
                    action.trigger()
            self.assertEqual([c.args[1] for c in start.call_args_list], ['wechat', 'androws', 'book', 'edit-wechat', 'edit-androws'])
        button.deleteLater()

    def test_missing(self):
        with patch.object(white_entry, 'ENTRY', Path('missing-observer.pyw')), patch.object(white_entry.QMessageBox, 'warning') as warn:
            white_entry.launch(None, 'wechat')
            warn.assert_called_once()

    def test_external_only(self):
        with patch.object(white_entry, 'ENTRY', Path(__file__).resolve()), patch.object(white_entry, 'QProcess') as proc, patch.object(white_entry, 'pythonw', return_value='pythonw.exe'):
            proc.startDetached.return_value = (True, 123)
            white_entry.launch(None, 'androws')
            self.assertEqual(proc.startDetached.call_args.args[1], [str(Path(__file__).resolve()), 'androws'])

    def test_joint_startup(self):
        for games, opened, wanted in [
            ({}, set(), ['wechat']), ({}, {'androws'}, []),
            ({'androws': 2}, set(), ['androws']),
            ({'wechat': 1, 'androws': 2}, {'wechat'}, ['androws']),
        ]:
            with patch.object(white_entry, 'scan_windows', return_value=(games, opened)), patch.object(white_entry, 'launch') as start:
                button = white_entry.make_white_button()
                self.assertTrue(button.menu().actions()[0].isChecked())
                self.app.processEvents()
                button.monitor.poll()
                self.assertEqual([c.args[1] for c in start.call_args_list], wanted)
                button.monitor.timer.stop()
                button.deleteLater()

    def test_saved_switch_and_startup(self):
        white_entry.settings().setValue("auto_follow", False)
        with patch.object(white_entry, 'scan_windows', return_value=({'wechat': 1}, set())), patch.object(white_entry, 'launch') as start:
            button = white_entry.make_white_button()
            switch = button.menu().actions()[0]
            self.assertFalse(switch.isChecked())
            switch.trigger()
            start.assert_called_once_with(button, 'wechat')
            button.deleteLater()
            second = white_entry.make_white_button()
            self.assertTrue(second.menu().actions()[0].isChecked())
            second.monitor.poll()
            self.assertEqual(start.call_count, 2)
            second.menu().actions()[0].trigger()
            self.assertFalse(second.monitor.timer.isActive())
            self.assertFalse(white_entry.settings().value('auto_follow', type=bool))
            second.deleteLater()

    def test_two_channels_and_restarts(self):
        white_entry.settings().setValue("auto_follow", False)
        button = white_entry.make_white_button()
        games = {}
        opened = set()
        with patch.object(white_entry, 'scan_windows', return_value=(games, opened)), patch.object(white_entry, 'launch') as start:
            button.menu().actions()[0].trigger()
            start.assert_called_once_with(button, 'wechat')
            start.reset_mock()
            games.update(wechat=11, androws=22)
            opened.add('wechat')
            button.monitor.poll()
            button.monitor.poll()
            start.assert_called_once_with(button, 'androws')
            opened.clear()
            button.monitor.poll()
            self.assertEqual(start.call_count, 1)
            games['wechat'] = 33
            button.monitor.poll()
            self.assertEqual(start.call_args.args[1], 'wechat')
            button.menu().actions()[0].trigger()
            games['androws'] = 44
            button.monitor.poll()
            self.assertEqual(start.call_count, 2)
        button.deleteLater()

    def test_paths(self):
        classify = white_entry.classify
        self.assertEqual(classify(r'C:\Tencent\xwechat\xplugin\plugins\RadiumWMPF\WeChatAppEx.exe'), 'wechat')
        self.assertEqual(classify(r'E:\Tencent\Androws\WmpfRuntime\5.10.7300.414\runtime\WeChatAppEx.exe'), 'androws')
        for path in ('', 'WeChatAppEx.exe', r'C:\tmp\WeChatAppEx.exe', r'C:\Tencent\Androws\WmpfRuntime\other.exe'):
            self.assertIsNone(classify(path))

    def test_portable_companion(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "白蛇推荐.exe"
            exe.touch()
            with patch.object(white_entry.sys, "frozen", True, create=True), patch.object(white_entry, "BUNDLED", exe), patch.object(white_entry, "QProcess") as proc, patch.object(white_entry, "pythonw", side_effect=AssertionError):
                proc.startDetached.return_value = (True, 123)
                white_entry.launch(None, "edit-wechat")
                proc.startDetached.assert_called_once_with(str(exe), ["edit-wechat"], str(exe.parent))

    def test_project_local_exe(self):
        exe = Path(__file__).resolve()
        with patch.object(white_entry, 'LOCAL_TOOL', exe), patch.dict(os.environ, {'WHITE_REA_HOME': ''}), patch.object(white_entry, 'QProcess') as proc, patch.object(white_entry, 'pythonw', side_effect=AssertionError):
            proc.startDetached.return_value = (True, 123)
            white_entry.launch(None, 'wechat')
            proc.startDetached.assert_called_once_with(str(exe), ['wechat'], str(exe.parent))

    def test_companion_titles(self):
        for name, host in [('微信','wechat'),('应用宝','androws')]:
            for suffix in ['', ' · v2.10.44', ' · v3.0.1']:
                self.assertEqual(white_entry.companion_channel('白蛇推荐 · '+name+suffix),host)
        for title in ['白蛇推荐 · 微信设置','白蛇推荐 · 微信 · v123','白蛇 · 技能图鉴 · v2.10.44']:
            self.assertIsNone(white_entry.companion_channel(title))

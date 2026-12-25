"""抖音把游戏名绘在自有顶栏中，Win32标题实际为“小游戏”。"""
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image

from wechat_helper import window


class DouyinWindowTests(unittest.TestCase):
    def find(self, windows, titles=("永远的蔚蓝星球", "雷电模拟器"), paths=None):
        # hwnd -> (系统标题, PID, 是否可见)
        with patch.object(window, "user32") as api:
            api.EnumWindows.side_effect = lambda callback, _: [callback(hwnd, 0) for hwnd in windows]
            api.IsWindowVisible.side_effect = lambda hwnd: windows[hwnd][2]
            api.GetWindowTextLengthW.side_effect = lambda hwnd: len(windows[hwnd][0])
            def text(hwnd, buffer, size):
                buffer.value = windows[hwnd][0]
            api.GetWindowTextW.side_effect = text
            def pid(hwnd, output):
                output._obj.value = windows[hwnd][1]
            api.GetWindowThreadProcessId.side_effect = pid
            with patch.object(window, "window_process_path", create=True,
                    side_effect=lambda hwnd: (paths or {}).get(hwnd, "")):
                return window.find_window_by_title(titles)

    def test_游戏名配置不改也能找到同进程抖音小游戏(self):
        self.assertEqual(2, self.find({1: ("抖音", 100, True), 2: ("小游戏", 100, True)}))

    def test_抖音主窗口隐藏后仍能认领可见小游戏(self):
        self.assertEqual(2, self.find({1: ("抖音", 100, False), 2: ("小游戏", 100, True)}))

    def test_不选其他进程的同名窗口(self):
        self.assertEqual(3, self.find({1: ("小游戏", 200, True), 2: ("抖音", 100, True), 3: ("小游戏", 100, True)}))
        self.assertIsNone(self.find({1: ("小游戏", 200, True), 2: ("抖音", 100, True)}))

    def test_配置中的现有窗口优先级不变(self):
        self.assertEqual(4, self.find({1: ("抖音", 100, True), 2: ("小游戏", 100, True), 4: ("永远的蔚蓝星球", 300, True)}))
        self.assertEqual(4, self.find({1: ("抖音", 100, True), 2: ("小游戏", 100, True), 4: ("雷电模拟器", 300, True)}))

    def test_小游戏隐藏或没有启用本游戏时不回退(self):
        windows = {1: ("抖音", 100, True), 2: ("小游戏", 100, False)}
        self.assertIsNone(self.find(windows))
        self.assertIsNone(self.find({1: ("抖音", 100, True), 2: ("小游戏", 100, True)}, titles=("雷电模拟器",)))

    def test_抖音小游戏独立进程仍可找到(self):
        self.assertEqual(2, self.find(
            {1: ("抖音", 100, True), 2: ("小游戏", 200, True)},
            paths={2: r"D:\Apps\douyin\douyin.exe"}))

    def test_没有抖音主窗口时通过程序文件确认(self):
        self.assertEqual(2, self.find({2: ("小游戏", 200, True)},
            paths={2: r"C:\Users\admin\Apps\Douyin.exe"}))

    def test_不能将浏览器小游戏或查询失败当抖音(self):
        for path in (r"C:\Chrome\chrome.exe", "", r"C:\Other\not-douyin.exe"):
            self.assertIsNone(self.find({2: ("小游戏", 200, True)}, paths={2: path}))

    def test_标题带渠道后缀时也能按程序身份确认(self):
        self.assertEqual(2, self.find({2: ("抖音小游戏", 200, True)},
            paths={2: r"D:\Apps\douyin.exe"}))

    def test_失败日志给出实际候选标题和程序(self):
        with self.assertLogs("wechat_helper.window", level="WARNING") as captured:
            self.assertIsNone(self.find({2: ("小游戏", 200, True)},
                paths={2: r"C:\Other\unknown.exe"}))
        text = "\n".join(captured.output)
        self.assertIn("小游戏", text)
        self.assertIn("unknown.exe", text)


class DouyinScreenshotTests(unittest.TestCase):
    def test_当前抖音实机图在小程序规格下识别为首页(self):
        from wechat_helper.workflow import WorkflowStateTracker
        path = Path("用户游戏截图/抖音窗口1113/ScreenShot_2026-11-13_154618_510.png")
        with Image.open(path) as source:
            image = source.convert("RGB").resize((598, 1116), Image.Resampling.LANCZOS)
        tracker = WorkflowStateTracker.build()
        tracker.observe(image, 0)
        self.assertEqual("HOME", tracker.observe(image, 150))


class ProcessPathTests(unittest.TestCase):
    def test_查询成功及失败都释放进程句柄(self):
        for success in (True, False):
            with self.subTest(success=success), patch.object(window, "user32") as api, patch.object(window.ctypes, "windll") as dll:
                def pid(hwnd, output):
                    output._obj.value = 123
                api.GetWindowThreadProcessId.side_effect = pid
                kernel = dll.kernel32
                kernel.OpenProcess.return_value = 0x100000001
                def query(handle, flags, buffer, size):
                    buffer.value = r"D:\Apps\douyin.exe"
                    return success
                kernel.QueryFullProcessImageNameW.side_effect = query
                result = window.window_process_path(1)
                self.assertEqual(r"D:\Apps\douyin.exe" if success else "", result)
                kernel.OpenProcess.assert_called_once_with(0x1000, False, 123)
                kernel.CloseHandle.assert_called_once_with(0x100000001)

    def test_权限不足返回未知而不继续查询(self):
        with patch.object(window, "user32") as api, patch.object(window.ctypes, "windll") as dll:
            def pid(hwnd, output):
                output._obj.value = 123
            api.GetWindowThreadProcessId.side_effect = pid
            dll.kernel32.OpenProcess.return_value = None
            self.assertEqual("", window.window_process_path(1))
            dll.kernel32.QueryFullProcessImageNameW.assert_not_called()
            dll.kernel32.CloseHandle.assert_not_called()


if __name__ == "__main__":
    unittest.main()

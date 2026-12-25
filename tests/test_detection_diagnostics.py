"""异常日志应可排查，且不能反复刷屏或改变识别结论。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from PIL import Image


class CaptureDiagnosticTests(unittest.TestCase):
    def step(self, capture, find=lambda title: 123):
        from wechat_helper.capture_loop import CaptureLoopStep
        from wechat_helper.runtime import RuntimeController
        controller = RuntimeController()
        controller.start()
        return CaptureLoopStep(controller=controller, find_window=find, capture=capture,
            tick=lambda *a: None, ensure_foreground=lambda h: True,
            window_titles=("永远的蔚蓝星球", "雷电模拟器"), focus_game_window=False)

    def test_截图异常带句柄和类型且连续故障只记一次(self):
        step = self.step(Mock(side_effect=OSError("capture failed")))
        with self.assertLogs("wechat_helper.capture_loop", level="WARNING") as captured:
            for _ in range(4):
                step.run_once()
        self.assertEqual(1, len(captured.output))
        self.assertIn("hwnd=123", captured.output[0])
        self.assertIn("OSError", captured.output[0])

    def test_窗口缺失记录配置_恢复后可再次记录故障(self):
        from wechat_helper.runtime import RuntimeState
        find = Mock(side_effect=[None, 123, None])
        step = self.step(lambda h: Image.new("RGB", (598, 1116)), find)
        with self.assertLogs("wechat_helper.capture_loop", level="INFO") as captured:
            step.run_once()
            self.assertIs(step._controller.state, RuntimeState.PAUSED)
            step._controller.start()
            step.run_once()
            step.run_once()
        text = "\n".join(captured.output)
        self.assertIn("窗口未找到", text)
        self.assertIn("雷电模拟器", text)
        self.assertIn("窗口恢复", text)

    def test_诊断回调失败不影响采集和识别(self):
        step = self.step(lambda h: Image.new("RGB", (598, 1116)))
        step._window_diagnostic = Mock(side_effect=OSError("metadata denied"))
        step._tick = Mock()
        with self.assertLogs("wechat_helper.capture_loop", level="INFO") as captured:
            step.run_once()
        step._tick.assert_called_once()
        self.assertIn("metadata denied", "\n".join(captured.output))

    def test_同一窗口的环境日志只在首次记录(self):
        step = self.step(lambda h: Image.new("RGB", (598, 1116)))
        step._window_diagnostic = Mock(return_value="标题=小游戏 原始客户区=564x1058")
        with self.assertLogs("wechat_helper.capture_loop", level="INFO") as captured:
            for _ in range(4):
                step.run_once()
        self.assertEqual(1, len(captured.output))
        step._window_diagnostic.assert_called_once_with(123)


class PageDiagnosticTests(unittest.TestCase):
    def test_单锚点不足时报告缺失项且不额外扫描(self):
        from wechat_helper.page_signatures import AnchorPageClassifier, AnchorSpec, PageStateSignature
        from wechat_helper.cv_matcher import Detection
        from wechat_helper.vision import Region
        anchors = tuple(AnchorSpec(n, Region(0, 0, .1, .1), "unused.png") for n in ("开始挑战", "领地导航"))
        signature = PageStateSignature("HOME", anchors, .6, 2, 2, 4000)
        matcher = Mock()
        matcher.match_tolerant.side_effect = [Detection("HOME::开始挑战", .9, (0, 0, 10, 10)), None]
        classifier = AnchorPageClassifier({"HOME": signature}, matcher)
        self.assertEqual("UNKNOWN", classifier.classify(Image.new("RGB", (100, 100))).state)
        diagnostic = getattr(classifier, "diagnostic_lines", lambda: [])()
        text = "\n".join(diagnostic)
        self.assertIn("HOME", text)
        self.assertIn("1/2", text)
        self.assertIn("领地导航", text)
        self.assertEqual(2, matcher.match_tolerant.call_count)

    def test_暂停现场诊断与截图一起留档(self):
        from tests.test_runner import UnknownPageCaptureTests, _running_controller, _frame
        with tempfile.TemporaryDirectory() as tmp:
            runner = UnknownPageCaptureTests()._runner_with_cache(_running_controller(), Path(tmp))
            with self.assertLogs("wechat_helper.runner", level="WARNING") as captured:
                runner.tick(_frame(), 1000)
            self.assertIn("页面识别诊断", "\n".join(captured.output))
            png = next(Path(tmp).glob("*.png"))
            text = png.with_suffix(".txt").read_text(encoding="utf-8")
            self.assertIn("UNKNOWN", text)
            self.assertIn("598x1116", text)

    def test_滚动清理同时移除旧截图的诊断文字(self):
        import os
        from tests.test_runner import UnknownPageCaptureTests, _running_controller, _frame
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old.png"
            Image.new("RGB", (20, 20)).save(old)
            old.with_suffix(".txt").write_text("old", encoding="utf-8")
            os.utime(old, (0, 0))
            runner = UnknownPageCaptureTests()._runner_with_cache(_running_controller(), root)
            runner._max_unknown_captures = 1
            runner.tick(_frame(), 1000)
            self.assertFalse(old.exists())
            self.assertFalse(old.with_suffix(".txt").exists())
            self.assertEqual(1, len(list(root.glob("*.txt"))))


if __name__ == "__main__":
    unittest.main()

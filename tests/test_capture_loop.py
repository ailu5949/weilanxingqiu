# -*- coding: utf-8 -*-
"""主循环每帧的行为：**暂停后不得再截图**。

这是一条「坏了也不报错」的性质——真要退化成暂停期间继续抓帧，程序照样跑、
日志照样安静，只是白白占着 CPU、不断产生缓存文件、还会反复把游戏窗口抢到
前台。主循环此前完全没有测试覆盖，把每帧的循环体抽出来正是为了能守住它。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.capture_loop import CaptureLoopStep
from wechat_helper.runtime import RuntimeController, RuntimeState


class _Recorder:
    def __init__(self):
        self.captures = 0
        self.focus_calls = 0
        self.ticks = 0

    def capture(self, hwnd):
        self.captures += 1
        return Image.new("RGB", (598, 1116))

    def focus(self, hwnd):
        self.focus_calls += 1
        return True

    def tick(self, frame, timestamp_ms):
        self.ticks += 1
        return None


def _step(recorder, controller, *, focus_game_window=True):
    return CaptureLoopStep(
        controller=controller,
        find_window=lambda title: 100,
        capture=recorder.capture,
        tick=recorder.tick,
        ensure_foreground=recorder.focus,
        window_title="永远的蔚蓝星球",
        focus_game_window=focus_game_window,
    )


class PausedLoopTests(unittest.TestCase):
    def test_running_captures_a_frame(self):
        recorder = _Recorder()
        controller = RuntimeController()
        controller.start()

        _step(recorder, controller).run_once()

        self.assertEqual((recorder.captures, recorder.ticks), (1, 1))

    def test_paused_captures_nothing(self):
        recorder = _Recorder()
        controller = RuntimeController()
        controller.start()
        controller.pause("pause_daily_limit_reached")
        step = _step(recorder, controller)

        for _ in range(10):
            step.run_once()

        self.assertEqual(recorder.captures, 0, msg="暂停后不该再抓帧、不该再产生缓存")
        self.assertEqual(recorder.ticks, 0)

    def test_paused_does_not_grab_focus(self):
        """暂停时还去抢前台，会在使用者做别的事情时不断把游戏窗口弹出来。"""
        recorder = _Recorder()
        controller = RuntimeController()
        controller.start()
        controller.pause("pause_daily_limit_reached")
        step = _step(recorder, controller)

        for _ in range(10):
            step.run_once()

        self.assertEqual(recorder.focus_calls, 0)

    def test_stopped_captures_nothing(self):
        recorder = _Recorder()
        controller = RuntimeController()

        _step(recorder, controller).run_once()

        self.assertEqual(recorder.captures, 0)
        self.assertIs(controller.state, RuntimeState.STOPPED)

    def test_resuming_captures_again(self):
        """暂停只是停手，不是终止——F8 恢复后必须照常工作。"""
        recorder = _Recorder()
        controller = RuntimeController()
        controller.start()
        controller.pause("pause_manual")
        step = _step(recorder, controller)
        step.run_once()

        controller.start()
        step.run_once()

        self.assertEqual(recorder.captures, 1)

    def test_missing_window_pauses_without_capturing(self):
        recorder = _Recorder()
        controller = RuntimeController()
        controller.start()
        step = CaptureLoopStep(
            controller=controller,
            find_window=lambda title: None,
            capture=recorder.capture,
            tick=recorder.tick,
            ensure_foreground=recorder.focus,
            window_title="永远的蔚蓝星球",
            focus_game_window=True,
        )

        step.run_once()

        self.assertEqual(recorder.captures, 0)
        self.assertIs(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_game_window_not_found")

    def test_tick_exception_pauses_instead_of_killing_the_thread(self):
        """工作线程绝不能崩——崩了整个程序就静默失联了。"""
        recorder = _Recorder()
        controller = RuntimeController()
        controller.start()

        def boom(frame, timestamp_ms):
            raise RuntimeError("识别炸了")

        step = _step(recorder, controller)
        step._tick = boom  # noqa: SLF001

        step.run_once()

        self.assertIs(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_tick_error")

    def test_focus_switch_can_be_turned_off(self):
        recorder = _Recorder()
        controller = RuntimeController()
        controller.start()

        _step(recorder, controller, focus_game_window=False).run_once()

        self.assertEqual(recorder.focus_calls, 0)
        self.assertEqual(recorder.captures, 1)


if __name__ == "__main__":
    unittest.main()

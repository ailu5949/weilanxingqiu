# -*- coding: utf-8 -*-
"""主循环每帧的行为：**暂停后不得再截图**。

这是一条「坏了也不报错」的性质——真要退化成暂停期间继续抓帧，程序照样跑、
日志照样安静，只是白白占着 CPU、不断产生缓存文件、还会反复把游戏窗口抢到
前台。主循环此前完全没有测试覆盖，把每帧的循环体抽出来正是为了能守住它。
"""
from __future__ import annotations

import unittest

from PIL import Image

from unittest import mock

from wechat_helper.capture_loop import MEMORY_WARN_INTERVAL_MS, CaptureLoopStep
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
        window_titles="永远的蔚蓝星球",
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
            window_titles="永远的蔚蓝星球",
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


class 截图失败不能把线程带走Tests(unittest.TestCase):
    """`ImageGrab.grab` 会抛 `OSError: screen grab failed`，而它曾在 try 外面。

    实机 2026-08-07 12:19:58：

        WARN 暂时无法把游戏窗口切到前台……当前前台窗口是 （无前台窗口）
        ERRO 工作线程异常退出
        OSError: screen grab failed

    锁屏、切用户、显示器休眠、UAC 弹框都会让整个桌面暂时抓不到图。`run_once`
    早就有一圈「工作线程绝不能崩」的兜底，但那圈 `try` 是从 `_tick` 才开始的，
    **`_capture` 在它外面**——于是异常一路窜到工作线程，`while` 循环随之退出，
    线程就此消失。表现是「界面还显示运行中，但什么都不再发生」，比崩掉更难查。

    **不暂停，继续重试。** 这与「找不到游戏窗口」是两回事：那边是游戏关了，
    自己不会回来，停下来才对；这边是桌面临时抓不到，人解锁之后自己就好了，
    而挂机的前提正是人不在电脑前。判据与 `ensure_foreground` 一模一样——
    它遇到抢不到前台时也是记一条、接着试。
    """

    class _会炸的截图:
        def __init__(self, 炸几次: int) -> None:
            self.剩余 = 炸几次
            self.次数 = 0

        def __call__(self, hwnd):
            self.次数 += 1
            if self.剩余 > 0:
                self.剩余 -= 1
                raise OSError("screen grab failed")
            return Image.new("RGB", (598, 1116))

    def _step_with(self, capture, controller):
        recorder = _Recorder()
        step = _step(recorder, controller)
        step._capture = capture  # noqa: SLF001
        return step, recorder

    def test_截图抛异常时不往外抛(self):
        controller = RuntimeController()
        controller.start()
        step, _ = self._step_with(self._会炸的截图(1), controller)

        self.assertIsNone(step.run_once())

    def test_不暂停_下一帧还会再试(self):
        controller = RuntimeController()
        controller.start()
        capture = self._会炸的截图(3)
        step, recorder = self._step_with(capture, controller)

        for _ in range(4):
            step.run_once()

        self.assertIs(controller.state, RuntimeState.RUNNING)
        self.assertEqual(capture.次数, 4, "暂停了就不会再试第四帧")
        self.assertEqual(recorder.ticks, 1, "第四帧抓到了图，就该照常识别")

    def test_连着失败只记一条日志(self):
        """每帧刷一行的话，人回来看到的是几千行同样的话，真正的线索被冲掉。"""
        controller = RuntimeController()
        controller.start()
        step, _ = self._step_with(self._会炸的截图(5), controller)

        with self.assertLogs("wechat_helper.capture_loop", level="WARNING") as logs:
            for _ in range(5):
                step.run_once()

        self.assertEqual(len(logs.records), 1, f"记了 {len(logs.records)} 条")

    def test_恢复之后再失败要重新记(self):
        """闩不复位的话，第二段故障就彻底静默了——那才是最难查的形态。"""
        controller = RuntimeController()
        controller.start()
        capture = self._会炸的截图(1)
        step, _ = self._step_with(capture, controller)

        with self.assertLogs("wechat_helper.capture_loop", level="WARNING") as logs:
            step.run_once()          # 失败，记一条
            step.run_once()          # 好了
            capture.剩余 = 1
            step.run_once()          # 又失败，要再记一条

        self.assertEqual(len(logs.records), 2, f"记了 {len(logs.records)} 条")


class 找窗口和切前台也不许把线程带走Tests(unittest.TestCase):
    """截图之外还剩两处在兜底圈外，而它们都在调 ctypes。

    这一条是**纵深防御**，不是又发现了一个实机 bug：截图那次已经证明
    「`run_once` 里漏一句没兜住 = 工作线程静默消失」，而剩下这两句同样会抛。
    两个入口（控制台与配置界面）各自的 `while` 都包在一个 `try` 里，
    任何漏网异常都会让循环整个退出，表现是「界面显示运行中但什么都不发生」。

    与截图那支的处理**刻意不同**：截图失败是可预期的临时状态（锁屏），
    继续重试；这两处抛异常属于意料之外，暂停并记 `pause_tick_error`
    ——留下线索比硬撑重要。
    """

    def _step(self, controller, **overrides):
        recorder = _Recorder()
        step = _step(recorder, controller)
        for name, value in overrides.items():
            setattr(step, f"_{name}", value)
        return step

    def test_找窗口抛异常时暂停而不是崩(self):
        controller = RuntimeController()
        controller.start()

        def boom(title):
            raise OSError("ctypes 炸了")

        step = self._step(controller, find_window=boom)

        self.assertIsNone(step.run_once())
        self.assertIs(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_tick_error")

    def test_切前台抛异常时暂停而不是崩(self):
        controller = RuntimeController()
        controller.start()

        def boom(hwnd):
            raise OSError("ctypes 炸了")

        step = self._step(controller, ensure_foreground=boom)

        self.assertIsNone(step.run_once())
        self.assertIs(controller.state, RuntimeState.PAUSED)


class 内存不足不能把整晚挂机停掉Tests(unittest.TestCase):
    """`MemoryError` 与「意料之外的异常」是两回事，不能共用 `pause_tick_error`。

    实机 2026-08-11 14:09:40：

        ERRO 处理画面时发生异常：Unable to allocate 1.91 MiB for an array
             with shape (1116, 598, 3) and data type uint8

    查下来**不是本程序占太多**：那一刻它自己只有 948 MB，而整台机器的提交量
    是 60.4/61.6 GB（98.1%），洞在内核分页池——32.3 GB，正常量的三十倍。
    物理内存当时还空着 12.6 GB，64 位进程连 1.91 MiB 都分配不出来，只可能是
    撞上了提交上限。

    **不暂停，继续重试**，判据与截图失败那支一致：这是整台机器的临时状态，
    别的进程退出就缓过来了，而挂机的前提正是人不在电脑前——暂停等于整晚白挂。

    与截图那支**刻意不同的两点**：

    - 先 `gc.collect()` 再放手。崩的那一刻提交余量基本归零，而失败的分配只要
      1.91 MiB——**这种边缘状态下，本程序自己吐出几十兆是有可能救回来的**。
    - **不是只记一条，而是每隔 `MEMORY_WARN_INTERVAL_MS` 再记一次。** 截图那边
      闩死是对的（人解锁就好了），这边不然：内核泄漏不会自愈，一条闩死之后
      日志就是一片空白，而它解释的正是「接下来几小时什么都不会发生」。
    """

    class _会炸的一段:
        """炸 `炸几次` 次 `MemoryError`，之后正常。"""

        def __init__(self, 炸几次: int) -> None:
            self.剩余 = 炸几次
            self.次数 = 0

        def _炸一下(self) -> None:
            self.次数 += 1
            if self.剩余 > 0:
                self.剩余 -= 1
                raise MemoryError("Unable to allocate 1.91 MiB for an array")

    class _会炸的识别(_会炸的一段):
        def __call__(self, frame, timestamp_ms):
            self._炸一下()
            return None

    class _会炸的截图(_会炸的一段):
        def __call__(self, hwnd):
            self._炸一下()
            return Image.new("RGB", (598, 1116))

    class _会炸的找窗口(_会炸的一段):
        def __call__(self, title):
            self._炸一下()
            return 100

    def _step(self, controller, *, now_ms=0.0, **overrides):
        recorder = _Recorder()
        self.当前时刻 = now_ms
        step = CaptureLoopStep(
            controller=controller,
            find_window=lambda title: 100,
            capture=recorder.capture,
            tick=recorder.tick,
            ensure_foreground=recorder.focus,
            window_titles="永远的蔚蓝星球",
            focus_game_window=True,
            clock=lambda: self.当前时刻,
        )
        for name, value in overrides.items():
            setattr(step, f"_{name}", value)
        return step, recorder

    def test_识别时内存不足不暂停_下一帧还会再试(self):
        controller = RuntimeController()
        controller.start()
        tick = self._会炸的识别(3)
        step, _ = self._step(controller, tick=tick)

        for _ in range(4):
            step.run_once()

        self.assertIs(controller.state, RuntimeState.RUNNING, "暂停等于整晚白挂")
        self.assertEqual(tick.次数, 4, "暂停了就不会再试第四帧")

    def test_内存不足时会先回收一次(self):
        controller = RuntimeController()
        controller.start()
        step, _ = self._step(controller, tick=self._会炸的识别(1))

        with mock.patch("wechat_helper.capture_loop.gc.collect") as collect:
            step.run_once()

        collect.assert_called_once()

    def test_间隔之内只记一条(self):
        """每帧刷一行的话，人回来看到几千行同样的话，真正的线索被冲掉。"""
        controller = RuntimeController()
        controller.start()
        step, _ = self._step(controller, tick=self._会炸的识别(5))

        with self.assertLogs("wechat_helper.capture_loop", level="WARNING") as logs:
            for _ in range(5):
                step.run_once()

        self.assertEqual(len(logs.records), 1, f"记了 {len(logs.records)} 条")

    def test_间隔到了要再记一条(self):
        """一条闩死之后日志一片空白，而内核泄漏不会自愈——这正是最难查的形态。"""
        controller = RuntimeController()
        controller.start()
        step, _ = self._step(controller, tick=self._会炸的识别(99))

        with self.assertLogs("wechat_helper.capture_loop", level="WARNING") as logs:
            step.run_once()
            self.当前时刻 += MEMORY_WARN_INTERVAL_MS - 1
            step.run_once()
            self.当前时刻 += 1
            step.run_once()

        self.assertEqual(len(logs.records), 2, f"记了 {len(logs.records)} 条")

    def test_缓过来了要说一句_之后再不足重新记(self):
        controller = RuntimeController()
        controller.start()
        tick = self._会炸的识别(1)
        step, _ = self._step(controller, tick=tick)

        with self.assertLogs("wechat_helper.capture_loop", level="INFO") as logs:
            step.run_once()          # 不足，记一条 WARNING
            step.run_once()          # 缓过来了，记一条 INFO
            tick.剩余 = 1
            step.run_once()          # 又不足，间隔还没到但闩已复位，要再记一条

        级别 = [record.levelname for record in logs.records]
        self.assertEqual(级别, ["WARNING", "INFO", "WARNING"], f"实际是 {级别}")

    def test_截图时内存不足记的是内存那条_不是截不到图(self):
        """两种成因要采取的行动完全不同：一个等系统缓过来，一个等人解锁。"""
        controller = RuntimeController()
        controller.start()
        step, _ = self._step(controller, capture=self._会炸的截图(1))

        with self.assertLogs("wechat_helper.capture_loop", level="WARNING") as logs:
            step.run_once()

        self.assertNotIn("截不到图", logs.records[0].getMessage())
        self.assertIn("内存", logs.records[0].getMessage())

    def test_找窗口时内存不足也不暂停(self):
        """同一种系统状态，不该因为先在哪一句分配失败而得出不同处置。

        那两句抛别的异常仍然暂停（`pause_tick_error`）——变的只是 `MemoryError`
        这一类，理由是它与「ctypes 意料之外地炸了」根本不是一回事。
        """
        controller = RuntimeController()
        controller.start()
        find = self._会炸的找窗口(1)
        step, recorder = self._step(controller, find_window=find)

        step.run_once()
        step.run_once()

        self.assertIs(controller.state, RuntimeState.RUNNING)
        self.assertEqual(recorder.ticks, 1, "第二帧该照常干活")

    def test_别的异常照旧暂停(self):
        """这次改的只是 `MemoryError` 一类，纵深防御那条不能被顺手拆掉。"""
        controller = RuntimeController()
        controller.start()

        def boom(frame, timestamp_ms):
            raise RuntimeError("识别炸了")

        step, _ = self._step(controller, tick=boom)

        step.run_once()

        self.assertIs(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_tick_error")


if __name__ == "__main__":
    unittest.main()

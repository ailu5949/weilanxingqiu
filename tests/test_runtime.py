import logging
import unittest

from wechat_helper.runtime import RuntimeController, RuntimeState, START_HOTKEY, STOP_HOTKEY


class RuntimeTests(unittest.TestCase):
    def test_default_hotkeys_avoid_reserved_f12(self):
        self.assertEqual(START_HOTKEY, 0x77)
        self.assertEqual(STOP_HOTKEY, 0x78)

    def test_f12_toggles_between_stopped_and_running(self):
        controller = RuntimeController()

        self.assertEqual(controller.state, RuntimeState.STOPPED)
        controller.toggle()
        self.assertEqual(controller.state, RuntimeState.RUNNING)
        controller.toggle()
        self.assertEqual(controller.state, RuntimeState.STOPPED)

    def test_unknown_screen_pauses_instead_of_clicking(self):
        controller = RuntimeController()
        controller.start()

        controller.handle_detected_state(RuntimeState.UNKNOWN)

        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(controller.last_action, "pause_unknown_state")

    def test_stop_clears_pending_action(self):
        controller = RuntimeController()
        controller.start()
        controller.last_action = "click_cooperation_mode"

        controller.stop()

        self.assertEqual(controller.state, RuntimeState.STOPPED)
        self.assertIsNone(controller.last_action)


class PauseLoggingTests(unittest.TestCase):
    """任何一次暂停都必须留下原因。

    「宁可暂停不盲点」是整套设计的核心，但暂停若不说明原因，使用者只能
    看到程序不动，无法区分正常保护（没票、队友没来）与识别故障（模板没
    匹配上）。把日志放在 `pause` 本身，可以保证无论谁调用都不会静默。
    """

    def test_pause_reason_is_logged(self):
        controller = RuntimeController()
        controller.start()

        with self.assertLogs("wechat_helper.runtime", level=logging.WARNING) as captured:
            controller.pause("pause_no_challenge_ticket")

        self.assertTrue(
            any("pause_no_challenge_ticket" in line for line in captured.output),
            msg=f"暂停原因未出现在日志中：{captured.output}",
        )

    def test_repeated_identical_pause_logs_only_once(self):
        """同一原因持续暂停时只记一次，避免每帧刷屏把有效信息淹没。"""
        controller = RuntimeController()
        controller.start()

        with self.assertLogs("wechat_helper.runtime", level=logging.WARNING) as captured:
            for _ in range(5):
                controller.pause("pause_unknown_state")

        self.assertEqual(len(captured.output), 1, msg=captured.output)

    def test_changed_pause_reason_is_logged_again(self):
        controller = RuntimeController()
        controller.start()

        with self.assertLogs("wechat_helper.runtime", level=logging.WARNING) as captured:
            controller.pause("pause_unknown_state")
            controller.pause("pause_low_confidence")

        self.assertEqual(len(captured.output), 2, msg=captured.output)

    def test_pause_after_resume_is_logged_again(self):
        """恢复运行后再次暂停属于新事件，即便原因相同也要记录。"""
        controller = RuntimeController()
        controller.start()

        with self.assertLogs("wechat_helper.runtime", level=logging.WARNING) as captured:
            controller.pause("pause_unknown_state")
            controller.start()
            controller.pause("pause_unknown_state")

        self.assertEqual(len(captured.output), 2, msg=captured.output)


if __name__ == "__main__":
    unittest.main()

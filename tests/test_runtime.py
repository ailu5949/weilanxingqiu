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


if __name__ == "__main__":
    unittest.main()

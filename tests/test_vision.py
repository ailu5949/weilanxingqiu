import unittest

from wechat_helper.vision import ActionGate, Region


class VisionTests(unittest.TestCase):
    def test_normalized_region_converts_to_fixed_game_window_pixels(self):
        region = Region(0.5, 0.25, 0.25, 0.1)

        self.assertEqual(region.to_pixels(598, 1062), (299, 265, 448, 371))

    def test_action_gate_rejects_clicks_for_unknown_state(self):
        gate = ActionGate({"COOP_IDLE": (350, 980)})

        self.assertFalse(gate.can_click("UNKNOWN"))
        self.assertTrue(gate.can_click("COOP_IDLE"))


if __name__ == "__main__":
    unittest.main()

import unittest
from pathlib import Path

from wechat_helper.workflow import build_default_signatures


class WorkflowTests(unittest.TestCase):
    def test_builds_signatures_for_available_windows_screens(self):
        signatures = build_default_signatures(Path("用户游戏截图"))

        self.assertEqual(len(signatures), 9)
        self.assertEqual(signatures[0].state, "MAIN_CITY")
        self.assertEqual(signatures[-1].state, "VICTORY_RESULT")


if __name__ == "__main__":
    unittest.main()

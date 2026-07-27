import unittest
from pathlib import Path

from wechat_helper.app import build_asset_summary


class AppTests(unittest.TestCase):
    def test_builds_summary_without_requiring_complete_templates(self):
        summary = build_asset_summary(Path("英雄"), Path("技能/技能选择优先级.txt"))

        self.assertEqual(summary["skill_priority_count"], 25)
        self.assertGreaterEqual(summary["hero_template_count"], 6)
        self.assertGreaterEqual(summary["board_reference_count"], 5)


if __name__ == "__main__":
    unittest.main()

import unittest
from pathlib import Path

from wechat_helper.app import build_asset_summary


class AssetSummaryTests(unittest.TestCase):
    def test_builds_summary_without_requiring_complete_templates(self):
        summary = build_asset_summary(Path("英雄"), Path("技能/技能选择优先级.txt"))

        self.assertEqual(summary["skill_priority_count"], 25)
        self.assertGreaterEqual(summary["hero_template_count"], 6)
        self.assertGreaterEqual(summary["board_reference_count"], 5)


class PreflightTests(unittest.TestCase):
    """`--check` 必须把**生产装配**真的跑一遍，否则它检查的不是将要启动的东西。

    起因：`--check` 原先只统计英雄模板与技能配置，而星级模板清单
    （`config/星级模板取材.json`）是按路径引用 9 张棋盘截图的——路径失效、
    截图被移动，只有实机启动时才会炸。起飞前检查就该在这里拦住。
    """

    def test_preflight_builds_the_production_runner(self):
        from wechat_helper.app import preflight_check

        report = preflight_check()

        self.assertTrue(report["runner_ok"], msg=report.get("runner_error", ""))

    def test_preflight_reports_star_template_coverage(self):
        from wechat_helper.app import preflight_check

        report = preflight_check()

        self.assertEqual(report["star_class_total"], 16)
        self.assertGreaterEqual(report["star_class_covered"], 14)

    def test_preflight_surfaces_the_settings_that_decide_safety(self):
        """dry_run 与客户区尺寸是这次实机验证的全部重点，必须打出来。"""
        from wechat_helper.app import preflight_check

        report = preflight_check()

        self.assertIn("dry_run", report)
        self.assertEqual(len(report["client_size"]), 2)


if __name__ == "__main__":
    unittest.main()

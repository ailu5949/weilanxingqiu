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


class CheckCommandTests(unittest.TestCase):
    """`--check` 必须**整条命令**跑通，而不只是 `preflight_check()` 返回字典。

    起因：`6cfb2f0` 规整配置时删掉了 `report["post_action_delay_range_ms"]` 的
    赋值，却留着下面读它的那一行。`preflight_check()` 的三条测试全绿，命令本身
    却每次都以 `KeyError` 退出——报告的**生产方与消费方之间**没有任何东西守着，
    而这正是「各部件单测全绿、接起来却不工作」的老毛病。

    坏了整整四次提交没被发现，还有一个原因：核实时用的是 `--check | tail`，
    管道把退出码和 stderr 上的 traceback 一起吞了。因此这条测试**断言返回码**，
    不看输出好不好看。
    """

    def _run_check(self) -> tuple[int, str]:
        import contextlib
        import io

        from wechat_helper.app import main

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--check"])
        return code, buffer.getvalue()

    def test_check_command_exits_zero(self):
        code, output = self._run_check()

        self.assertEqual(code, 0, msg=output)

    def test_check_command_prints_every_section_of_the_report(self):
        """打到一半就崩会让人以为「没打出来的那几项不存在」，比直接报错更误导。"""
        _code, output = self._run_check()

        for section in ("素材检查", "星级模板", "dry_run", "英雄合成规则",
                        "今日局数", "点击后等待", "主循环装配"):
            self.assertIn(section, output)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""`--check` 要把坐骑技能这一段的两类静默失效说出来。

与技能卡片那两类完全对应：

- **配了却没有图标模板**——那个技能永远认不出，于是永远放不出去，程序照跑、
  日志安静。游戏加坐骑时会出现（配置先写、模板后补）；
- **有模板却没配波次**——认得出但不会主动放。这不是错误而是选择，只提示。

`config.parse_role_preset` 刻意不把前者当成配置错误（报错会让程序起不来），
代价就是它必须在这里被点名。这一条与「难度层缺字模」「技能缺卡片模板」是
同一套约定。
"""
from __future__ import annotations

import unittest


class MountCheckTests(unittest.TestCase):
    def test_preflight_reports_which_mount_skills_have_icons(self):
        from wechat_helper.app import preflight_check

        report = preflight_check()

        self.assertEqual(
            sorted(report["坐骑技能清单"]),
            ["仙人天降", "喜从天降", "幽冥践踏", "雄鹦出击"],
        )

    def test_preflight_flags_a_planned_skill_with_no_icon(self):
        from wechat_helper.app import mount_plan_gaps

        missing, unused = mount_plan_gaps({"还没出的坐骑": 3}, ("幽冥践踏",))

        self.assertEqual(missing, ("还没出的坐骑",))

    def test_preflight_lists_icons_that_are_not_planned(self):
        from wechat_helper.app import mount_plan_gaps

        missing, unused = mount_plan_gaps({"幽冥践踏": 3}, ("幽冥践踏", "喜从天降"))

        self.assertEqual(missing, ())
        self.assertEqual(unused, ("喜从天降",))

    def test_an_empty_plan_reports_every_icon_as_unplanned(self):
        """一条都没配就是功能没启用——四个技能全都列出来，别让人以为它在跑。"""
        from wechat_helper.app import mount_plan_gaps

        missing, unused = mount_plan_gaps({}, ("幽冥践踏", "喜从天降"))

        self.assertEqual(missing, ())
        self.assertEqual(unused, ("幽冥践踏", "喜从天降"))

    def test_the_report_carries_the_plan_for_each_role(self):
        from wechat_helper.app import preflight_check

        report = preflight_check()

        self.assertEqual(sorted(report["坐骑技能波次"]), ["队员", "队长"])


if __name__ == "__main__":
    unittest.main()

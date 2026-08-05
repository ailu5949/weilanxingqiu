# -*- coding: utf-8 -*-
"""方案里的「坐骑技能波次」：哪个坐骑技能在第几波放。

**为什么进方案而不是用户设置**：坐骑本身是账号级的（四个坐骑、顺序在「国王
皮肤设置」里定死，队长队员共用），但「第几波放」是**打法**——冲榜和蹭车想放
的时机不一样。方案装的正是「这个角色怎么打」，与技能优先级、合成规则同一类。

**这一节可以缺**，缺了等于一条都不放。理由是**向后兼容**：使用者手上已经存了
若干份方案文件，把它设成必填，程序升级后就直接起不来了。这与「英雄合成规则里
列了某个英雄就必须写全四项」不冲突——那条管的是**同一节内部**不许半吊子
（只写一半、剩下的悄悄取默认，会让「这个英雄到底怎么设的」需要同时记住默认值
才拼得出来），而整节缺席的含义是明确的：这个功能不用。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from wechat_helper.config import ConfigError, parse_role_preset


def _preset(role: str = "队员") -> dict:
    return json.loads(
        (Path("config/方案") / role / "默认方案.json").read_text(encoding="utf-8")
    )


class MountPlanParsingTests(unittest.TestCase):
    def test_a_preset_without_the_section_releases_nothing(self):
        data = _preset()
        data.pop("坐骑技能波次", None)

        self.assertEqual(parse_role_preset(data, "队员").mount_plan, {})

    def test_reads_the_planned_wave_for_each_skill(self):
        data = _preset()
        data["坐骑技能波次"] = {"幽冥践踏": 3, "喜从天降": 6}

        plan = parse_role_preset(data, "队员").mount_plan

        self.assertEqual(plan, {"幽冥践踏": 3, "喜从天降": 6})

    def test_an_empty_section_is_allowed(self):
        data = _preset()
        data["坐骑技能波次"] = {}

        self.assertEqual(parse_role_preset(data, "队员").mount_plan, {})

    def test_rejects_a_non_object_section(self):
        data = _preset()
        data["坐骑技能波次"] = ["幽冥践踏"]

        with self.assertRaises(ConfigError) as caught:
            parse_role_preset(data, "队员")
        self.assertIn("坐骑技能波次", str(caught.exception))

    def test_rejects_a_wave_that_is_not_a_positive_integer(self):
        """波次从 1 起算。0 或负数没有对应的游戏状态，写了就是写错了。"""
        for bad in (0, -1, "三", 2.5, None):
            with self.subTest(bad):
                data = _preset()
                data["坐骑技能波次"] = {"幽冥践踏": bad}
                with self.assertRaises(ConfigError) as caught:
                    parse_role_preset(data, "队员")
                self.assertIn("幽冥践踏", str(caught.exception))

    def test_rejects_a_blank_skill_name(self):
        data = _preset()
        data["坐骑技能波次"] = {"  ": 3}

        with self.assertRaises(ConfigError):
            parse_role_preset(data, "队员")

    def test_an_unknown_skill_name_is_not_a_config_error(self):
        """认不出的技能名**不报错**，与「没有卡片模板的技能」同一条处理方式。

        游戏日后加坐骑时，模板还没补而配置先写上了是正常的中间状态；报错会让
        程序起不来。代价是它静默失效，所以 `--check` 与配置界面必须点名说出来
        ——那两处的守护测试在各自的模块里。
        """
        data = _preset()
        data["坐骑技能波次"] = {"还没出的坐骑": 3}

        self.assertEqual(
            parse_role_preset(data, "队员").mount_plan, {"还没出的坐骑": 3}
        )


if __name__ == "__main__":
    unittest.main()

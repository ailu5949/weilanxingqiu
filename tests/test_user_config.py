# -*- coding: utf-8 -*-
"""配置分成两份：系统参数与用户设置。

`config/runtime.json` 里原先混着两类东西——**装好就别动的**（窗口标题、热键、
置信度阈值、缓存策略）和**打游戏时经常改的**（合成规则、每天局数、要不要真点）。
改错前者会让程序跑不起来，而为了调后者又不得不天天打开同一个文件。

拆开之后：

- `config/runtime.json`——系统参数，英文键，一般不用碰；
- `config/用户设置.json`——用户设置，中文键，自带「说明」，日常只改这一份。

两边合起来仍然装进同一个 `RuntimeConfig`，调用方无感。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wechat_helper.config import (
    DEFAULT_RUNTIME_CONFIG_PATH,
    DEFAULT_USER_CONFIG_PATH,
    ConfigError,
    load_runtime_config,
)


def _payloads():
    system = json.loads(DEFAULT_RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))
    user = json.loads(DEFAULT_USER_CONFIG_PATH.read_text(encoding="utf-8"))
    return system, user


def _load(system: dict, user: dict):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "runtime.json").write_text(
            json.dumps(system, ensure_ascii=False), encoding="utf-8"
        )
        (root / "用户设置.json").write_text(
            json.dumps(user, ensure_ascii=False), encoding="utf-8"
        )
        return load_runtime_config(root / "runtime.json", user_path=root / "用户设置.json")


class ConfigSplitTests(unittest.TestCase):
    def test_both_files_exist_and_load(self):
        config = load_runtime_config()

        self.assertEqual(config.window_title, "永远的蔚蓝星球")
        self.assertIsInstance(config.dry_run, bool)
        self.assertTrue(config.merge_rules.heroes)

    def test_user_file_carries_the_explanatory_note(self):
        """「说明」必须留着——这一份是给人读的，JSON 没有注释语法。"""
        _system, user = _payloads()

        self.assertTrue(user["说明"])

    def test_system_file_no_longer_holds_user_settings(self):
        """用户设置不该同时留在系统文件里，否则改了哪份生效说不清。"""
        system, _user = _payloads()

        for key in ("dry_run", "英雄合成规则", "每天最多局数"):
            self.assertNotIn(key, system)

    def test_user_settings_reach_the_config(self):
        system, user = _payloads()
        user["演练模式"] = True
        user["每天最多局数"] = 7

        config = _load(system, user)

        self.assertTrue(config.dry_run)
        self.assertEqual(config.daily_battle_limit, 7)

    def test_missing_user_file_is_reported_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            system, _user = _payloads()
            (root / "runtime.json").write_text(
                json.dumps(system, ensure_ascii=False), encoding="utf-8"
            )

            with self.assertRaises(ConfigError) as ctx:
                load_runtime_config(root / "runtime.json", user_path=root / "用户设置.json")

        self.assertIn("用户设置", str(ctx.exception))

    def test_missing_user_setting_is_reported_with_its_chinese_name(self):
        """报错要用使用者在文件里看到的那个名字，不是内部字段名。"""
        system, user = _payloads()
        del user["每天最多局数"]

        with self.assertRaises(ConfigError) as ctx:
            _load(system, user)

        self.assertIn("每天最多局数", str(ctx.exception))

    def test_delay_range_is_a_pair_in_the_user_file(self):
        system, user = _payloads()
        user["点击后等待毫秒"] = {"最短": 900, "最长": 1200}

        config = _load(system, user)

        self.assertEqual(
            (config.post_action_delay_min_ms, config.post_action_delay_max_ms), (900, 1200)
        )

    def test_reversed_delay_range_is_rejected(self):
        system, user = _payloads()
        user["点击后等待毫秒"] = {"最短": 1500, "最长": 800}

        with self.assertRaises(ConfigError):
            _load(system, user)


if __name__ == "__main__":
    unittest.main()

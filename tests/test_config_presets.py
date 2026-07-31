# -*- coding: utf-8 -*-
"""打法方案：每个角色一套，另存、加载、删除，以及默认方案的保护。

纯逻辑，不拉 Qt。界面只负责把按钮接到这些函数上。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wechat_helper.config import ConfigError, DEFAULT_PRESET_ROOT, load_runtime_config
from wechat_helper.config_presets import (
    DEFAULT_PRESET_NAME,
    MAX_NAME_LENGTH,
    delete_preset,
    is_protected,
    list_presets,
    load_preset,
    preset_path,
    save_preset,
    validate_preset_name,
    validate_role,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _shipped(role: str) -> dict:
    path = DEFAULT_PRESET_ROOT / role / f"{DEFAULT_PRESET_NAME}.json"
    return json.loads(path.read_text(encoding="utf-8"))


class RoleValidationTests(unittest.TestCase):
    """角色名也要拼进路径，放行任意字符串等于允许凭空造目录。"""

    def test_accepts_the_two_roles(self):
        self.assertEqual(validate_role("队长"), "队长")
        self.assertEqual(validate_role("队员"), "队员")

    def test_rejects_anything_else(self):
        for bad in ("队伍", "", "../队长", "captain"):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_role(bad)


class NameValidationTests(unittest.TestCase):
    def test_accepts_chinese_names(self):
        self.assertEqual(validate_preset_name("第12层冲榜"), "第12层冲榜")

    def test_trims_surrounding_whitespace(self):
        self.assertEqual(validate_preset_name("  稳健蹭车  "), "稳健蹭车")

    def test_rejects_empty(self):
        for bad in ("", "   ", "\t"):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_preset_name(bad)

    def test_rejects_path_separators(self):
        for bad in ("../跑掉", "子目录/方案", r"子目录\方案"):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_preset_name(bad)

    def test_rejects_windows_illegal_characters(self):
        for bad in ("问号?", "星号*", "冒号:", "竖线|", '引号"'):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_preset_name(bad)

    def test_rejects_reserved_device_names(self):
        for bad in ("CON", "con", "NUL", "COM1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_preset_name(bad)

    def test_rejects_trailing_dot(self):
        with self.assertRaises(ConfigError):
            validate_preset_name("方案.")

    def test_rejects_overlong_name(self):
        with self.assertRaises(ConfigError) as ctx:
            validate_preset_name("长" * (MAX_NAME_LENGTH + 1))

        self.assertIn(str(MAX_NAME_LENGTH), str(ctx.exception))

    def test_error_says_what_is_wrong(self):
        with self.assertRaises(ConfigError) as ctx:
            validate_preset_name("带?号")

        self.assertIn("?", str(ctx.exception))


class RolesAreIndependentTests(unittest.TestCase):
    """两个角色各有各的方案，同名也互不干扰。"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"

    def test_same_name_under_two_roles_are_different_files(self):
        save_preset("队长", _shipped("队长"), "冲榜", root=self.root)
        save_preset("队员", _shipped("队员"), "冲榜", root=self.root)

        self.assertNotEqual(
            preset_path("队长", "冲榜", root=self.root),
            preset_path("队员", "冲榜", root=self.root),
        )

    def test_listing_one_role_does_not_show_the_others(self):
        save_preset("队长", _shipped("队长"), "只有队长有", root=self.root)

        self.assertIn("只有队长有", list_presets("队长", root=self.root))
        self.assertNotIn("只有队长有", list_presets("队员", root=self.root))

    def test_deleting_one_role_leaves_the_other(self):
        save_preset("队长", _shipped("队长"), "冲榜", root=self.root)
        save_preset("队员", _shipped("队员"), "冲榜", root=self.root)

        delete_preset("队长", "冲榜", root=self.root)

        self.assertFalse(preset_path("队长", "冲榜", root=self.root).exists())
        self.assertTrue(preset_path("队员", "冲榜", root=self.root).is_file())


class SaveAndLoadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"

    def test_round_trip_keeps_everything_including_descriptions(self):
        data = _shipped("队员")

        save_preset("队员", data, "蹭车", root=self.root)
        restored = load_preset("队员", "蹭车", root=self.root)

        self.assertEqual(restored, data)
        self.assertIn("说明", restored)
        self.assertIn("技能优先级", restored)
        self.assertIn("难度层数", restored)

    def test_a_captain_preset_needs_no_difficulty_layers(self):
        """队长自己发起，不进招募频道筛难度——逼他填一个不会被读的值没有意义。"""
        data = _shipped("队长")

        self.assertNotIn("难度层数", data)
        save_preset("队长", data, "随便", root=self.root)  # 不抛异常即通过

    def test_a_member_preset_without_layers_is_refused(self):
        data = _shipped("队员")
        del data["难度层数"]

        with self.assertRaises(ConfigError) as ctx:
            save_preset("队员", data, "缺层", root=self.root)

        self.assertIn("难度层数", str(ctx.exception))
        self.assertFalse(preset_path("队员", "缺层", root=self.root).exists())

    def test_refuses_to_save_an_unloadable_preset(self):
        """存一份自己都载不回来的方案，要等「切过去 → 启动」之后才发作。"""
        data = _shipped("队长")
        data["技能优先级"] = ["这条格式不对"]

        with self.assertRaises(ConfigError):
            save_preset("队长", data, "坏的", root=self.root)

        self.assertFalse(preset_path("队长", "坏的", root=self.root).exists())

    def test_saving_creates_the_role_directory(self):
        self.assertFalse(self.root.exists())

        save_preset("队长", _shipped("队长"), "新的", root=self.root)

        self.assertTrue(preset_path("队长", "新的", root=self.root).is_file())

    def test_loading_a_missing_preset_names_the_role(self):
        with self.assertRaises(ConfigError) as ctx:
            load_preset("队员", "没存过", root=self.root)

        self.assertIn("队员", str(ctx.exception))

    def test_overwriting_an_existing_preset_is_allowed(self):
        data = _shipped("队长")
        save_preset("队长", data, "冲榜", root=self.root)
        changed = json.loads(json.dumps(data))
        changed["英雄合成规则"]["场上英雄数下限"] = 7

        save_preset("队长", changed, "冲榜", root=self.root)

        self.assertEqual(
            load_preset("队长", "冲榜", root=self.root)["英雄合成规则"]["场上英雄数下限"],
            7,
        )


class ListingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"

    def test_missing_directory_lists_nothing_and_creates_nothing(self):
        self.assertEqual(list_presets("队长", root=self.root), ())
        self.assertFalse(self.root.exists())

    def test_default_preset_always_comes_first(self):
        data = _shipped("队长")
        for name in ("甲方案", "乙方案"):
            save_preset("队长", data, name, root=self.root)
        path = preset_path("队长", DEFAULT_PRESET_NAME, root=self.root)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        self.assertEqual(list_presets("队长", root=self.root)[0], DEFAULT_PRESET_NAME)

    def test_others_are_sorted(self):
        data = _shipped("队长")
        for name in ("丙", "甲", "乙"):
            save_preset("队长", data, name, root=self.root)

        self.assertEqual(
            list(list_presets("队长", root=self.root)), sorted(["丙", "甲", "乙"])
        )


class DefaultPresetIsProtectedTests(unittest.TestCase):
    """默认方案是「改坏了一定回得去」的那一份，因此不可删、不可覆盖。"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"
        for role in ("队长", "队员"):
            path = preset_path(role, DEFAULT_PRESET_NAME, root=self.root)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(_shipped(role), ensure_ascii=False), encoding="utf-8"
            )

    def test_is_protected_only_for_the_default(self):
        self.assertTrue(is_protected(DEFAULT_PRESET_NAME))
        self.assertFalse(is_protected("随便一个"))

    def test_cannot_be_deleted(self):
        for role in ("队长", "队员"):
            with self.subTest(role=role):
                with self.assertRaises(ConfigError):
                    delete_preset(role, DEFAULT_PRESET_NAME, root=self.root)
                self.assertTrue(
                    preset_path(role, DEFAULT_PRESET_NAME, root=self.root).is_file()
                )

    def test_cannot_be_overwritten(self):
        """能被自己覆盖掉的兜底等于没有兜底。"""
        before = load_preset("队长", DEFAULT_PRESET_NAME, root=self.root)
        changed = json.loads(json.dumps(before))
        changed["英雄合成规则"]["场上英雄数下限"] = 11

        with self.assertRaises(ConfigError):
            save_preset("队长", changed, DEFAULT_PRESET_NAME, root=self.root)

        self.assertEqual(
            load_preset("队长", DEFAULT_PRESET_NAME, root=self.root), before
        )

    def test_can_still_be_loaded(self):
        """保护的是「不许改」，不是「不许用」——重置就靠加载它。"""
        self.assertIn(
            "英雄合成规则", load_preset("队员", DEFAULT_PRESET_NAME, root=self.root)
        )

    def test_can_be_copied_under_another_name(self):
        data = load_preset("队长", DEFAULT_PRESET_NAME, root=self.root)
        data["英雄合成规则"]["场上英雄数下限"] = 3

        save_preset("队长", data, "我的方案", root=self.root)

        self.assertEqual(
            load_preset("队长", "我的方案", root=self.root)["英雄合成规则"][
                "场上英雄数下限"
            ],
            3,
        )
        self.assertNotEqual(
            load_preset("队长", DEFAULT_PRESET_NAME, root=self.root)["英雄合成规则"][
                "场上英雄数下限"
            ],
            3,
        )


class ShippedPresetsTests(unittest.TestCase):
    """仓库里两份默认方案必须真的能载入——它们是兜底，坏了就没有兜底了。"""

    def test_both_roles_have_a_shipped_default(self):
        for role in ("队长", "队员"):
            with self.subTest(role=role):
                path = DEFAULT_PRESET_ROOT / role / f"{DEFAULT_PRESET_NAME}.json"
                self.assertTrue(path.is_file(), msg=f"出厂默认方案不存在：{path}")

    def test_the_shipped_config_resolves_both_role_presets(self):
        config = load_runtime_config()

        for role, settings in config.roles.items():
            with self.subTest(role=role):
                self.assertGreater(len(settings.skill_priorities), 0)
        self.assertEqual(config.roles["队长"].difficulty_layers, ())
        self.assertGreater(len(config.roles["队员"].difficulty_layers), 0)


if __name__ == "__main__":
    unittest.main()

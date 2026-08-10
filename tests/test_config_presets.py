# -*- coding: utf-8 -*-
"""打法方案：每个角色一套，另存、加载、删除，以及「至少留一份」那条兜底。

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
    can_delete,
    delete_preset,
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
        # 「最后一份不许删」是按角色算的，所以队长得先有第二份才删得动第一份。
        # 队员那边仍然只有一份——这正好验证了那条规则不会跨角色误伤。
        save_preset("队长", _shipped("队长"), "备用", root=self.root)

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


class DefaultPresetIsJustAnotherPresetTests(unittest.TestCase):
    """`默认方案` **可以覆盖**（使用者拍板）。

    原先它不可覆盖也不可删除，理由是「改坏之后唯一一定回得去的那一份」。实际用下来
    这条挡的是正常操作：出厂时两个角色都停在它上面，于是「改了技能顺序想存回去」这件
    最平常的事直接做不到，而当时的表现极其难懂——保存是**整体**中止的，队长卡在默认
    方案上会连带队员的方案和全部用户设置一起存不进去，弹框标题还写着另一个角色的名字。

    兜底改由**「不许删掉最后一份」**来守（见 `LastPresetCannotBeDeletedTests`）。这比
    按名字特判更贴题：真正要防的是「一个角色一份方案都不剩」，而不是「那份恰好叫默认
    方案的不能动」。想留一份干净的出厂配置，另存一个名字即可——那本来就是方案的用法。
    """

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"
        for role in ("队长", "队员"):
            path = preset_path(role, DEFAULT_PRESET_NAME, root=self.root)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(_shipped(role), ensure_ascii=False), encoding="utf-8"
            )

    def test_不再有名字上的特权(self):
        """能不能删只看还剩几份。两份都在时，出厂名那份和别的一样删得动。"""
        save_preset("队长", _shipped("队长"), "备用", root=self.root)

        self.assertTrue(can_delete("队长", DEFAULT_PRESET_NAME, root=self.root))
        self.assertTrue(can_delete("队长", "备用", root=self.root))

    def test_可以覆盖(self):
        changed = json.loads(
            json.dumps(load_preset("队长", DEFAULT_PRESET_NAME, root=self.root))
        )
        changed["英雄合成规则"]["场上英雄数下限"] = 11

        save_preset("队长", changed, DEFAULT_PRESET_NAME, root=self.root)

        self.assertEqual(
            load_preset("队长", DEFAULT_PRESET_NAME, root=self.root)["英雄合成规则"][
                "场上英雄数下限"
            ],
            11,
        )

    def test_覆盖同样要先过校验(self):
        """放开保护不等于放开校验：存一份自己都载不回来的方案毫无意义。"""
        broken = json.loads(
            json.dumps(load_preset("队长", DEFAULT_PRESET_NAME, root=self.root))
        )
        broken["英雄合成规则"]["场上英雄数下限"] = "很多"

        with self.assertRaises(ConfigError):
            save_preset("队长", broken, DEFAULT_PRESET_NAME, root=self.root)

        self.assertEqual(
            load_preset("队长", DEFAULT_PRESET_NAME, root=self.root)["英雄合成规则"][
                "场上英雄数下限"
            ],
            _shipped("队长")["英雄合成规则"]["场上英雄数下限"],
        )

    def test_还剩别的方案时删得掉(self):
        save_preset("队长", _shipped("队长"), "备用", root=self.root)

        delete_preset("队长", DEFAULT_PRESET_NAME, root=self.root)

        self.assertFalse(preset_path("队长", DEFAULT_PRESET_NAME, root=self.root).is_file())


class LastPresetCannotBeDeletedTests(unittest.TestCase):
    """一个角色至少得留一份方案。

    这是替代「默认方案不可删」的那条兜底。删到一份不剩时，配置里那个「当前方案」名
    指向一个不存在的文件，界面只能退化成一份空方案——空方案连校验都过不了，等于把
    使用者推进一个自己爬不出来的坑。
    """

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"
        save_preset("队长", _shipped("队长"), DEFAULT_PRESET_NAME, root=self.root)

    def test_最后一份删不掉(self):
        with self.assertRaises(ConfigError):
            delete_preset("队长", DEFAULT_PRESET_NAME, root=self.root)

        self.assertTrue(preset_path("队长", DEFAULT_PRESET_NAME, root=self.root).is_file())

    def test_名字叫什么都一样(self):
        """守的是「剩几份」，不是「叫什么」——出厂名早就可能被改掉了。"""
        save_preset("队长", _shipped("队长"), "我的打法", root=self.root)
        delete_preset("队长", DEFAULT_PRESET_NAME, root=self.root)

        with self.assertRaises(ConfigError):
            delete_preset("队长", "我的打法", root=self.root)


class DefaultPresetStillWorksAsAStartingPointTests(unittest.TestCase):
    """放开保护改的是「能不能改它」，没改「它还是不是那份起点」。"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"
        for role in ("队长", "队员"):
            save_preset(role, _shipped(role), DEFAULT_PRESET_NAME, root=self.root)

    def test_can_still_be_loaded(self):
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
        # 「难度层数」只属于队员，这是**结构**不是使用者的选择，所以照旧断言。
        self.assertEqual(config.roles["队长"].difficulty_layers, ())
        # 队员那份**只断言类型，不断言非空**：一层都不勾 = 不限难度，是明确
        # 支持的合法配置（见 CLAUDE.md）。原先写的是 `assertGreater(len(...), 0)`，
        # 使用者 2026-08-10 把层全取消之后它就红了——而那既不是回归也不是配置
        # 错误，正是「测试挂在使用者的选择上」那一类噪声。
        self.assertIsInstance(config.roles["队员"].difficulty_layers, tuple)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""配置方案：另存、加载、删除，以及默认方案的保护。

这一层是纯逻辑，不拉 Qt。界面只负责把按钮接到这些函数上。
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from wechat_helper.config import ConfigError
from wechat_helper.config_presets import (
    DEFAULT_PRESET_NAME,
    MAX_NAME_LENGTH,
    delete_preset,
    ensure_default_preset,
    is_protected,
    list_presets,
    load_preset,
    preset_path,
    save_preset,
    validate_preset_name,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SHIPPED = _PROJECT_ROOT / "config" / "用户设置.json"


class NameValidationTests(unittest.TestCase):
    def test_accepts_chinese_names(self):
        self.assertEqual(validate_preset_name("第12层冲榜"), "第12层冲榜")

    def test_trims_surrounding_whitespace(self):
        self.assertEqual(validate_preset_name("  稳健挂机  "), "稳健挂机")

    def test_rejects_empty(self):
        for bad in ("", "   ", "\t"):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_preset_name(bad)

    def test_rejects_path_separators(self):
        """名字直接拼进文件名，带分隔符就能写到目录外面去。"""
        for bad in ("../跑掉", "子目录/方案", r"子目录\方案"):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_preset_name(bad)

    def test_rejects_windows_illegal_characters(self):
        for bad in ('问号?', '星号*', '冒号:', '竖线|', '引号"'):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_preset_name(bad)

    def test_rejects_reserved_device_names(self):
        """取名 CON 会造出一个打不开的文件，而报错莫名其妙。"""
        for bad in ("CON", "con", "NUL", "COM1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigError):
                    validate_preset_name(bad)

    def test_rejects_trailing_dot(self):
        """Windows 会静默吃掉结尾的点，存进去的名字和显示的对不上。"""
        with self.assertRaises(ConfigError):
            validate_preset_name("方案.")

    def test_rejects_overlong_name(self):
        with self.assertRaises(ConfigError) as ctx:
            validate_preset_name("长" * (MAX_NAME_LENGTH + 1))

        self.assertIn(str(MAX_NAME_LENGTH), str(ctx.exception))

    def test_error_says_what_is_wrong(self):
        """只说「不合法」的话，使用者只能一个字一个字试。"""
        with self.assertRaises(ConfigError) as ctx:
            validate_preset_name("带?号")

        self.assertIn("?", str(ctx.exception))


class SaveAndLoadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"
        self.data = json.loads(_SHIPPED.read_text(encoding="utf-8"))

    def test_round_trip_keeps_everything_including_descriptions(self):
        """方案是整份快照，「说明」块和技能优先级都要在。"""
        save_preset(self.data, "冲榜", root=self.root)

        restored = load_preset("冲榜", root=self.root)

        self.assertEqual(restored, self.data)
        self.assertIn("说明", restored)
        self.assertIn("技能优先级", restored["合作模式"]["队长"])

    def test_skill_order_travels_with_the_preset(self):
        """搬进 JSON 之前存的是 TXT 路径，快照根本带不走技能顺序。"""
        self.data["合作模式"]["队长"]["技能优先级"] = ["甲_暴风", "乙_暴风"]
        save_preset(self.data, "改过技能", root=self.root)

        restored = load_preset("改过技能", root=self.root)

        self.assertEqual(
            restored["合作模式"]["队长"]["技能优先级"], ["甲_暴风", "乙_暴风"]
        )

    def test_saving_creates_the_directory(self):
        self.assertFalse(self.root.exists())

        save_preset(self.data, "新的", root=self.root)

        self.assertTrue(preset_path("新的", root=self.root).is_file())

    def test_refuses_to_save_an_unloadable_preset(self):
        """存一份自己都载不回来的方案毫无意义，且要三步之后才发作。"""
        broken = json.loads(_SHIPPED.read_text(encoding="utf-8"))
        del broken["演练模式"]

        with self.assertRaises(ConfigError):
            save_preset(broken, "坏的", root=self.root)

        self.assertFalse(preset_path("坏的", root=self.root).exists())

    def test_loading_a_missing_preset_raises(self):
        with self.assertRaises(ConfigError):
            load_preset("没存过", root=self.root)

    def test_loading_broken_json_raises_with_the_name(self):
        self.root.mkdir(parents=True)
        (self.root / "坏json.json").write_text("{ 不是 json", encoding="utf-8")

        with self.assertRaises(ConfigError) as ctx:
            load_preset("坏json", root=self.root)

        self.assertIn("坏json", str(ctx.exception))

    def test_overwriting_an_existing_preset_is_allowed(self):
        save_preset(self.data, "冲榜", root=self.root)
        changed = json.loads(json.dumps(self.data))
        changed["每天最多局数"] = 7

        save_preset(changed, "冲榜", root=self.root)

        self.assertEqual(load_preset("冲榜", root=self.root)["每天最多局数"], 7)


class ListingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"
        self.data = json.loads(_SHIPPED.read_text(encoding="utf-8"))

    def test_missing_directory_lists_nothing_and_creates_nothing(self):
        """列方案是只读动作，不该有副作用。"""
        self.assertEqual(list_presets(root=self.root), ())
        self.assertFalse(self.root.exists())

    def test_default_preset_always_comes_first(self):
        for name in ("甲方案", "乙方案"):
            save_preset(self.data, name, root=self.root)
        ensure_default_preset(root=self.root, source=_SHIPPED)

        self.assertEqual(list_presets(root=self.root)[0], DEFAULT_PRESET_NAME)

    def test_others_are_sorted(self):
        for name in ("丙", "甲", "乙"):
            save_preset(self.data, name, root=self.root)

        self.assertEqual(list(list_presets(root=self.root)), sorted(["丙", "甲", "乙"]))


class DefaultPresetIsProtectedTests(unittest.TestCase):
    """默认方案是「改坏了一定回得去」的那一份，因此不可删、不可覆盖。"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"
        self.data = json.loads(_SHIPPED.read_text(encoding="utf-8"))
        ensure_default_preset(root=self.root, source=_SHIPPED)

    def test_is_protected_only_for_the_default(self):
        self.assertTrue(is_protected(DEFAULT_PRESET_NAME))
        self.assertFalse(is_protected("随便一个"))

    def test_cannot_be_deleted(self):
        with self.assertRaises(ConfigError):
            delete_preset(DEFAULT_PRESET_NAME, root=self.root)

        self.assertTrue(preset_path(DEFAULT_PRESET_NAME, root=self.root).is_file())

    def test_cannot_be_overwritten(self):
        """能被自己覆盖掉的兜底等于没有兜底。"""
        before = load_preset(DEFAULT_PRESET_NAME, root=self.root)
        changed = json.loads(json.dumps(before))
        changed["每天最多局数"] = 999

        with self.assertRaises(ConfigError):
            save_preset(changed, DEFAULT_PRESET_NAME, root=self.root)

        self.assertEqual(load_preset(DEFAULT_PRESET_NAME, root=self.root), before)

    def test_can_still_be_loaded(self):
        """保护的是「不许改」，不是「不许用」——重置就靠加载它。"""
        self.assertIn("合作模式", load_preset(DEFAULT_PRESET_NAME, root=self.root))

    def test_can_be_copied_under_another_name(self):
        """想改默认方案的做法是另存一个新名字。"""
        data = load_preset(DEFAULT_PRESET_NAME, root=self.root)
        data["每天最多局数"] = 3

        save_preset(data, "我的方案", root=self.root)

        self.assertEqual(load_preset("我的方案", root=self.root)["每天最多局数"], 3)
        self.assertNotEqual(
            load_preset(DEFAULT_PRESET_NAME, root=self.root)["每天最多局数"], 3
        )


class EnsureDefaultPresetTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "方案"

    def test_creates_it_from_the_current_settings(self):
        path = ensure_default_preset(root=self.root, source=_SHIPPED)

        self.assertIsNotNone(path)
        self.assertEqual(
            load_preset(DEFAULT_PRESET_NAME, root=self.root),
            json.loads(_SHIPPED.read_text(encoding="utf-8")),
        )

    def test_does_not_overwrite_an_existing_one(self):
        self.root.mkdir(parents=True)
        target = self.root / f"{DEFAULT_PRESET_NAME}.json"
        target.write_text('{"我是":"原来那份"}', encoding="utf-8")

        ensure_default_preset(root=self.root, source=_SHIPPED)

        self.assertEqual(load_preset(DEFAULT_PRESET_NAME, root=self.root), {"我是": "原来那份"})

    def test_returns_none_instead_of_raising_when_the_source_is_unreadable(self):
        """补兜底是锦上添花，不该因为它失败而让界面打不开。"""
        missing = Path(tempfile.mkdtemp()) / "不存在.json"

        self.assertIsNone(ensure_default_preset(root=self.root, source=missing))


class ShippedDefaultPresetTests(unittest.TestCase):
    """仓库里那份默认方案必须真的能载入——它是兜底，坏了就没有兜底了。"""

    def test_the_shipped_default_preset_parses(self):
        from wechat_helper.config import load_runtime_config
        from wechat_helper.config_presets import DEFAULT_PRESET_DIR

        path = DEFAULT_PRESET_DIR / f"{DEFAULT_PRESET_NAME}.json"
        self.assertTrue(path.is_file(), msg=f"出厂默认方案不存在：{path}")

        tmp = Path(tempfile.mkdtemp()) / "用户设置.json"
        shutil.copy(path, tmp)
        load_runtime_config(user_path=tmp)  # 不抛异常即通过


if __name__ == "__main__":
    unittest.main()

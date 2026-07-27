# -*- coding: utf-8 -*-
"""配置模块（wechat_helper.config）的单元测试。

覆盖内容：
1. `config/runtime.json` 能以 UTF-8 被 `json.load` 正确读出中文窗口标题；
2. 默认热键为 F8（启动/暂停）与 F9（停止）；
3. `dry_run` 默认必须为 True；
4. `config/regions.json` 中所有区域坐标均落在 0.0～1.0 范围内，且包含需求列出的关键区域；
5. 非法配置（超出范围、格式错误）会抛出携带中文说明的 ConfigError；
6. `CaptureConfig` 数据类的默认值与由 RuntimeConfig 构建的转换逻辑；
7. 技能优先级文件的启动校验（复用 policy.skill_policy 的解析器）。
"""
import json
import tempfile
import unittest
from pathlib import Path

from wechat_helper.config import (
    DEFAULT_REGIONS_CONFIG_PATH,
    DEFAULT_RUNTIME_CONFIG_PATH,
    DEFAULT_SKILL_PRIORITY_PATH,
    CaptureConfig,
    ConfigError,
    RuntimeConfig,
    build_capture_config,
    load_regions_config,
    load_runtime_config,
    validate_skill_priorities,
)
from wechat_helper.vision import Region

# 需求中明确列出的必须包含的区域（覆盖各功能分组，逐一校验存在性）。
REQUIRED_REGION_KEYS = [
    "主城合作模式入口",
    "合作模式开始挑战",
    "组队邀请入口",
    "发布招募",
    "一键邀请",
    "挑战按钮",
    "队友区域",
    "请离按钮",
    "英雄格子_01",
    "英雄格子_02",
    "英雄格子_03",
    "英雄格子_04",
    "英雄格子_05",
    "英雄格子_06",
    "英雄格子_07",
    "英雄格子_08",
    "英雄格子_09",
    "英雄格子_10",
    "英雄格子_11",
    "英雄格子_12",
    "银币",
    "召唤费用",
    "强化费用",
    "召唤按钮",
    "强化按钮",
    "强化卡片_左",
    "强化卡片_中",
    "强化卡片_右",
    "宝箱区域",
    "奖励滚动区域",
    "胜利按钮",
    "失败按钮",
    "返回按钮",
]


class RuntimeConfigJsonTests(unittest.TestCase):
    """直接验证 config/runtime.json 文件本身的 UTF-8 可读性与取值。"""

    def test_runtime_json_is_utf8_and_contains_chinese_window_title(self):
        with DEFAULT_RUNTIME_CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)

        self.assertEqual(data["window_title"], "永远的蔚蓝星球")

    def test_runtime_json_default_hotkeys_are_f8_and_f9(self):
        with DEFAULT_RUNTIME_CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)

        self.assertEqual(data["start_hotkey"], "F8")
        self.assertEqual(data["stop_hotkey"], "F9")

    def test_runtime_json_dry_run_defaults_to_true(self):
        with DEFAULT_RUNTIME_CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)

        self.assertIs(data["dry_run"], True)


class LoadRuntimeConfigTests(unittest.TestCase):
    """验证 load_runtime_config 加载、类型转换与默认路径行为。"""

    def test_loads_default_runtime_config_into_dataclass(self):
        config = load_runtime_config()

        self.assertIsInstance(config, RuntimeConfig)
        self.assertEqual(config.window_title, "永远的蔚蓝星球")
        self.assertEqual(config.client_size, (598, 1062))
        self.assertEqual(config.start_hotkey, "F8")
        self.assertEqual(config.stop_hotkey, "F9")
        self.assertEqual(config.capture_interval_ms, 150)
        self.assertAlmostEqual(config.min_state_confidence, 0.88)
        self.assertEqual(config.cache_dir, Path("cache"))
        self.assertTrue(config.save_error_screenshots)
        self.assertEqual(config.max_error_screenshots, 100)
        self.assertTrue(config.dry_run)

    def test_missing_field_raises_config_error_with_chinese_message(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "runtime.json"
            payload = {
                "window_title": "永远的蔚蓝星球",
                "client_size": [598, 1062],
                "start_hotkey": "F8",
                "stop_hotkey": "F9",
                # 缺少 capture_interval_ms 等字段
            }
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError) as ctx:
                load_runtime_config(bad_path)
            self.assertIn("缺少", str(ctx.exception))

    def test_confidence_out_of_range_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "runtime.json"
            payload = {
                "window_title": "永远的蔚蓝星球",
                "client_size": [598, 1062],
                "start_hotkey": "F8",
                "stop_hotkey": "F9",
                "capture_interval_ms": 150,
                "min_state_confidence": 1.5,
                "cache_dir": "cache",
                "save_error_screenshots": True,
                "max_error_screenshots": 100,
                "dry_run": True,
            }
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError) as ctx:
                load_runtime_config(bad_path)
            self.assertIn("0.0～1.0", str(ctx.exception))

    def test_identical_hotkeys_raise_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "runtime.json"
            payload = {
                "window_title": "永远的蔚蓝星球",
                "client_size": [598, 1062],
                "start_hotkey": "F8",
                "stop_hotkey": "F8",
                "capture_interval_ms": 150,
                "min_state_confidence": 0.88,
                "cache_dir": "cache",
                "save_error_screenshots": True,
                "max_error_screenshots": 100,
                "dry_run": True,
            }
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError):
                load_runtime_config(bad_path)


class LoadRegionsConfigTests(unittest.TestCase):
    """验证 config/regions.json 的加载、范围校验与关键区域完整性。"""

    def test_all_regions_are_within_unit_range(self):
        regions = load_regions_config()

        self.assertGreater(len(regions), 0)
        for name, region in regions.items():
            self.assertIsInstance(region, Region)
            self.assertGreaterEqual(region.x, 0.0, msg=f"{name} 的 x 越界")
            self.assertLessEqual(region.x, 1.0, msg=f"{name} 的 x 越界")
            self.assertGreaterEqual(region.y, 0.0, msg=f"{name} 的 y 越界")
            self.assertLessEqual(region.y, 1.0, msg=f"{name} 的 y 越界")
            self.assertGreaterEqual(region.width, 0.0, msg=f"{name} 的 width 越界")
            self.assertGreaterEqual(region.height, 0.0, msg=f"{name} 的 height 越界")
            self.assertLessEqual(region.x + region.width, 1.0 + 1e-6, msg=f"{name} 超出右边界")
            self.assertLessEqual(region.y + region.height, 1.0 + 1e-6, msg=f"{name} 超出下边界")

    def test_required_region_keys_are_present(self):
        regions = load_regions_config()

        for key in REQUIRED_REGION_KEYS:
            self.assertIn(key, regions, msg=f"缺少必须的区域：{key}")

    def test_hero_slot_regions_cover_all_twelve_slots(self):
        regions = load_regions_config()
        hero_slot_keys = [name for name in regions if name.startswith("英雄格子_")]

        self.assertEqual(len(hero_slot_keys), 12)

    def test_out_of_range_region_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "regions.json"
            payload = {"测试区域": [0.5, 0.5, 0.8, 0.8]}
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError) as ctx:
                load_regions_config(bad_path)
            self.assertIn("测试区域", str(ctx.exception))

    def test_negative_coordinate_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "regions.json"
            payload = {"测试区域": [-0.1, 0.1, 0.2, 0.2]}
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError):
                load_regions_config(bad_path)

    def test_malformed_region_shape_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "regions.json"
            payload = {"测试区域": [0.1, 0.1, 0.2]}
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError):
                load_regions_config(bad_path)


class CaptureConfigTests(unittest.TestCase):
    """验证截图缓存配置数据类及其与 RuntimeConfig 的转换关系。"""

    def test_capture_config_defaults_match_specification(self):
        capture_config = CaptureConfig()

        self.assertEqual(capture_config.interval_ms, 150)
        self.assertFalse(capture_config.save_frames)
        self.assertTrue(capture_config.save_error_frames)
        self.assertEqual(capture_config.cache_dir, Path("cache"))
        self.assertEqual(capture_config.max_error_frames, 100)

    def test_capture_config_is_frozen(self):
        capture_config = CaptureConfig()
        with self.assertRaises(Exception):
            capture_config.interval_ms = 200  # type: ignore[misc]

    def test_build_capture_config_from_runtime_config(self):
        runtime_config = load_runtime_config()

        capture_config = build_capture_config(runtime_config)

        self.assertEqual(capture_config.interval_ms, runtime_config.capture_interval_ms)
        self.assertEqual(capture_config.save_error_frames, runtime_config.save_error_screenshots)
        self.assertEqual(capture_config.cache_dir, runtime_config.cache_dir)
        self.assertEqual(capture_config.max_error_frames, runtime_config.max_error_screenshots)

    def test_build_capture_config_supports_absolute_cache_dir(self):
        runtime_config = load_runtime_config()
        absolute_dir = Path("C:/temp/wechat_helper_cache") if Path("C:/").exists() else Path("/tmp/wechat_helper_cache")
        runtime_config_with_absolute_cache = RuntimeConfig(
            **{**runtime_config.__dict__, "cache_dir": absolute_dir}
        )

        capture_config = build_capture_config(runtime_config_with_absolute_cache)

        self.assertEqual(capture_config.cache_dir, absolute_dir)


class SkillPriorityStartupValidationTests(unittest.TestCase):
    """验证技能优先级文件的启动校验：重复序号、缺失英雄名、非法格式。"""

    def test_existing_priority_file_passes_validation(self):
        priorities = validate_skill_priorities(DEFAULT_SKILL_PRIORITY_PATH)

        self.assertEqual(len(priorities), 25)

    def test_duplicate_rank_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "priorities.txt"
            bad_path.write_text(
                "01 千刃横飞_暴风\n01 风如刀刃_暴风\n",
                encoding="utf-8",
            )

            with self.assertRaises(ConfigError) as ctx:
                validate_skill_priorities(bad_path)
            self.assertIn("重复序号", str(ctx.exception))

    def test_missing_hero_name_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "priorities.txt"
            bad_path.write_text("01 千刃横飞\n", encoding="utf-8")

            with self.assertRaises(ConfigError):
                validate_skill_priorities(bad_path)

    def test_illegal_format_line_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "priorities.txt"
            bad_path.write_text("01_千刃横飞_暴风\n", encoding="utf-8")

            with self.assertRaises(ConfigError):
                validate_skill_priorities(bad_path)


if __name__ == "__main__":
    unittest.main()

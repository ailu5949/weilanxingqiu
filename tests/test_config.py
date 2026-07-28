# -*- coding: utf-8 -*-
"""配置模块（wechat_helper.config）的单元测试。

覆盖内容：
1. `config/runtime.json` 能以 UTF-8 被 `json.load` 正确读出中文窗口标题；
2. 默认热键为 F8（启动/暂停）与 F9（停止）；
3. `dry_run` 默认必须为 True；
4. `config/regions.json` 中所有区域坐标均落在 0.0～1.0 范围内，且包含需求列出的关键区域；
5. 非法配置（超出范围、格式错误）会抛出携带中文说明的 ConfigError；
6. `CaptureConfig` 数据类的默认值与由 RuntimeConfig 构建的转换逻辑；
7. 技能优先级文件的启动校验（复用 policy.skill_policy 的解析器）；
8. config.py 的严格校验正则与 skill_policy.py 的宽松解析正则之间的交叉一致性
   （两套正则并存，语义必须保持同步，避免“校验通过但解析结果不一致”）。
"""
import json
import tempfile
import unittest
from pathlib import Path

from wechat_helper.actions import FORBIDDEN_CLICK_ACTIONS
from wechat_helper.config import (
    DEFAULT_REGIONS_CONFIG_PATH,
    DEFAULT_RUNTIME_CONFIG_PATH,
    DEFAULT_SKILL_PRIORITY_PATH,
    CaptureConfig,
    ConfigError,
    RuntimeConfig,
    TeamMode,
    _STRICT_PRIORITY_LINE_PATTERN,
    build_capture_config,
    load_regions_config,
    load_runtime_config,
    validate_skill_priorities,
)
from wechat_helper.policy.skill_policy import _PRIORITY_LINE_PATTERN, load_skill_priorities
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
    "己方棋盘区域",
    "英雄格子_01",
    "英雄格子_02",
    "英雄格子_03",
    "英雄格子_04",
    "英雄格子_05",
    "英雄格子_06",
    "英雄格子_07",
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
    "双倍奖励按钮",
    "返回按钮",
]


def _valid_runtime_payload() -> dict:
    """一份各字段均合法的运行时配置，供「只改坏一个字段」的用例复用。

    **直接读真实的 `config/runtime.json`，不在这里另抄一份。** 抄一份的代价
    已经付过三次了：每次新增配置项，这里都会因为漏字段而让一批无关用例失败，
    报出的还是「缺少必填字段」这种与用例本身毫无关系的错误。真实配置本就必须
    保持合法（另有用例直接验证它），拿它当基准既省事又不会脱节。
    """
    import json

    from wechat_helper.config import DEFAULT_RUNTIME_CONFIG_PATH

    return json.loads(DEFAULT_RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))


#: 兼容既有用例的写法；每次取值都重新读取，避免用例之间互相污染。
class _PayloadProxy(dict):
    def copy(self) -> dict:  # noqa: D102 - 既有用例统一用 .copy() 取副本
        return _valid_runtime_payload()


_VALID_RUNTIME_PAYLOAD = _PayloadProxy(_valid_runtime_payload())


def _load_payload(payload: dict):
    """把配置载荷写到临时文件再走正常加载路径，确保校验逻辑真的被执行到。"""
    import json
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp_dir:
        path = Path(tmp_dir) / "runtime.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return load_runtime_config(path)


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

    def test_runtime_json_declares_dry_run_explicitly(self):
        """`dry_run` 必须显式写在配置里，不允许靠省略去继承某个默认值。

        这里**不再断言它必须为真**。真点是本工具的目的，用户核对完点击坐标后
        关掉演练模式是正当操作；把「配置里必须是 true」写进测试，等于用测试
        禁止工具做它该做的事。真正该守的安全底线是**代码层的默认值**——见
        `test_actions.py` 中「构造 ActionExecutor 时不传 dry_run 则不发送真实
        点击」那条：那是防止有人漏传参数，与用户的显式选择是两回事。
        """
        with DEFAULT_RUNTIME_CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)

        self.assertIn("dry_run", data)
        self.assertIsInstance(data["dry_run"], bool)


class LoadRuntimeConfigTests(unittest.TestCase):
    """验证 load_runtime_config 加载、类型转换与默认路径行为。"""

    def test_loads_default_runtime_config_into_dataclass(self):
        """断言契约与取值范围，不逐个写死默认值。

        阈值、间隔这类参数会随实测调整（`min_state_confidence` 就因实机标定
        从 0.88 降到了 0.60）。把它们的当前值写进断言，只会让每次正当的调参
        都顺带改一遍测试，而测试本身并没有验证任何东西。
        """
        config = load_runtime_config()

        self.assertIsInstance(config, RuntimeConfig)
        self.assertEqual(config.window_title, "永远的蔚蓝星球")
        self.assertEqual(config.start_hotkey, "F8")
        self.assertEqual(config.stop_hotkey, "F9")
        self.assertEqual(config.cache_dir, Path("cache"))

        width, height = config.client_size
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)
        self.assertGreater(config.capture_interval_ms, 0)
        self.assertTrue(0.0 <= config.min_state_confidence <= 1.0)
        self.assertGreater(config.max_error_screenshots, 0)
        self.assertIsInstance(config.save_error_screenshots, bool)

    def test_action_executor_defaults_to_dry_run_when_not_told_otherwise(self):
        """安全底线在**代码默认值**上：漏传 dry_run 时绝不能变成真点。

        用户在核对完点击坐标后把配置里的 `dry_run` 关掉是正当操作，因此不再
        断言配置文件的取值；但任何程序化构造若忘了传这个参数，都必须落到
        「不发送真实输入」这一侧。
        """
        import inspect

        from wechat_helper.actions import ActionExecutor

        default = inspect.signature(ActionExecutor.__init__).parameters["dry_run"].default

        self.assertIs(default, True)

    def test_configured_client_size_keeps_the_game_aspect_ratio(self):
        """客户区尺寸必须落在游戏固定的宽高比上（实测 0.5355~0.5362）。

        配置值曾是 598x1062（比值 0.563），与实际窗口比例对不上——若据此
        调整窗口会把画面压扁，所有模板随之失效。
        """
        width, height = load_runtime_config().client_size

        self.assertAlmostEqual(width / height, 0.5358, delta=0.005)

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
            payload = dict(_VALID_RUNTIME_PAYLOAD, min_state_confidence=1.5)
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError) as ctx:
                load_runtime_config(bad_path)
            self.assertIn("0.0～1.0", str(ctx.exception))

    def test_team_mode_defaults_to_captain_recruit_in_shipped_config(self):
        config = load_runtime_config()

        self.assertIs(config.team_mode, TeamMode.CAPTAIN_RECRUIT)

    def test_unknown_team_mode_raises_config_error_listing_supported_values(self):
        """组队路线是单选参数：填了未支持的值必须启动即失败，不能悄悄跑成别的路线。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "runtime.json"
            payload = dict(_VALID_RUNTIME_PAYLOAD, team_mode="join_public")
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError) as ctx:
                load_runtime_config(bad_path)

            message = str(ctx.exception)
            self.assertIn("team_mode", message)
            self.assertIn(TeamMode.CAPTAIN_RECRUIT.value, message)

    def test_missing_team_mode_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "runtime.json"
            payload = {k: v for k, v in _VALID_RUNTIME_PAYLOAD.items() if k != "team_mode"}
            bad_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

            with self.assertRaises(ConfigError) as ctx:
                load_runtime_config(bad_path)
            self.assertIn("team_mode", str(ctx.exception))

    def test_identical_hotkeys_raise_config_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            bad_path = Path(tmp_dir) / "runtime.json"
            payload = dict(_VALID_RUNTIME_PAYLOAD, start_hotkey="F8", stop_hotkey="F8")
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

    def test_only_the_initial_seven_hero_slots_are_fixed(self):
        """只有开局固定的 7 格可以写死坐标，第 8~12 格不行。

        开局固定 7 格（顶部 1 格 + 中间两行各 3 格）；此后每召唤 5 次随机
        解锁 1 格（`slot_unlocked = min(7 + summon_count // 5, 12)`），
        解锁位置随机，因此不存在「第 8 格固定在某坐标」这回事——它们必须
        在 `己方棋盘区域` 内动态检测。
        """
        regions = load_regions_config()

        fixed_slot_keys = sorted(name for name in regions if name.startswith("英雄格子_"))

        self.assertEqual(fixed_slot_keys, [f"英雄格子_{i:02d}" for i in range(1, 8)])

    def test_cost_labels_sit_inside_their_buttons(self):
        """费用数字是按钮自身的一部分（按钮底部的小胶囊），必须落在按钮区域内。

        这条结构不变量能挡住一类实际发生过的错误：费用区域被标到按钮上方的
        空白处，识别出来永远是背景。
        """
        regions = load_regions_config()

        for cost_name, button_name in (("强化费用", "强化按钮"), ("召唤费用", "召唤按钮")):
            with self.subTest(cost=cost_name):
                cost, button = regions[cost_name], regions[button_name]
                self.assertGreaterEqual(cost.x, button.x)
                self.assertGreaterEqual(cost.y, button.y)
                self.assertLessEqual(cost.x + cost.width, button.x + button.width)
                self.assertLessEqual(cost.y + cost.height, button.y + button.height)

    def test_summon_and_upgrade_buttons_do_not_overlap(self):
        regions = load_regions_config()
        upgrade, summon = regions["强化按钮"], regions["召唤按钮"]

        self.assertLess(
            upgrade.x + upgrade.width, summon.x, msg="强化与召唤按钮区域重叠，必有一个标错"
        )

    def test_coin_region_sits_above_the_action_buttons(self):
        """银币显示在战斗画面中上部的胶囊里，不在底部按钮行，也不在屏幕顶端。"""
        regions = load_regions_config()

        coin, summon = regions["银币"], regions["召唤按钮"]

        self.assertGreater(coin.y, 0.5, msg="银币不在屏幕顶部")
        self.assertLess(coin.y + coin.height, summon.y, msg="银币应在操作按钮上方")

    def test_forbidden_buttons_are_never_registered_as_click_points(self):
        """禁止点击的按钮可以有区域坐标（用于识别），但不能进点击点表。

        区域配置本身只是「画面上哪块地方是什么」，识别双倍奖励按钮是合理
        需求；真正的防线是这些动作名绝不出现在 `ActionExecutor` 的坐标表里，
        由 `ActionExecutor.__init__` 在启动时拒绝。这里锁住命名一致性：
        区域名与禁令名必须对得上，否则禁令会因改名而失效。
        """
        regions = load_regions_config()

        for action in FORBIDDEN_CLICK_ACTIONS:
            with self.subTest(action=action):
                self.assertIn(
                    action, regions, msg=f"禁令动作「{action}」在区域配置中找不到同名区域"
                )

    def test_initial_hero_slots_lie_inside_own_board_region(self):
        """开局 7 格必须全部落在己方棋盘区域内，否则两者必有一个标错。"""
        regions = load_regions_config()
        board = regions["己方棋盘区域"]

        for index in range(1, 8):
            slot = regions[f"英雄格子_{index:02d}"]
            with self.subTest(slot=index):
                self.assertGreaterEqual(slot.x, board.x)
                self.assertGreaterEqual(slot.y, board.y)
                self.assertLessEqual(slot.x + slot.width, board.x + board.width)
                self.assertLessEqual(slot.y + slot.height, board.y + board.height)

    def test_own_board_region_stays_on_left_half(self):
        """己方棋盘区域必须完全落在画面左半边，绝不覆盖右侧队友棋盘。"""
        region = load_regions_config()["己方棋盘区域"]

        self.assertLessEqual(
            region.x + region.width, 0.5, msg="己方棋盘区域越过中线，会扫到右侧队友棋盘"
        )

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

    def test_repeated_numbers_are_allowed_because_order_decides(self):
        """序号只是标签，重复不再是错误——优先级由行的先后顺序决定。

        原先要求序号唯一，导致 25 条里往前挪一条就得把后面全部重编，实际
        用起来很难受。改为按行序之后，调整优先级就是上下移动整行。
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "priorities.txt"
            path.write_text("01 千刃横飞_暴风\n01 风如刀刃_暴风\n", encoding="utf-8")

            priorities = validate_skill_priorities(path)

        self.assertEqual([p.skill_name for p in priorities], ["千刃横飞", "风如刀刃"])

    def test_leftover_numbers_are_tolerated_in_any_order(self):
        """旧格式残留的序号不影响运行，**顺序乱了也不能报错**。

        曾经加过一条「序号必须升序」的校验，用意是防止有人改数字却以为生效。
        但它恰恰废掉了要支持的操作——把某一行往前移之后，数字必然乱序，
        据此报错等于禁止用户调整顺序。序号已从随包文件中取消；仍留着的只当
        标签忽略，并在日志里提示可以删掉。
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "priorities.txt"
            path.write_text("05 千刃横飞_暴风\n02 风如刀刃_暴风\n", encoding="utf-8")

            priorities = validate_skill_priorities(path)

        self.assertEqual([p.skill_name for p in priorities], ["千刃横飞", "风如刀刃"])

    def test_the_shipped_file_has_no_numbers_left(self):
        """随包的技能表不该再带序号——留着只会让人以为它需要维护。"""
        raw = DEFAULT_SKILL_PRIORITY_PATH.read_text(encoding="utf-8-sig")
        numbered = [
            line
            for line in raw.splitlines()
            if line.strip() and not line.startswith("#") and line.strip()[0].isdigit()
        ]

        self.assertEqual(numbered, [])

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


class PriorityRegexCrossConsistencyTests(unittest.TestCase):
    """交叉一致性测试：确保 config.py 的严格校验正则与
    policy/skill_policy.py 的宽松解析正则语义保持同步。

    两套正则并存的风险是：一套负责“启动前主动报错”，一套负责“实际解析”，
    如果它们分歧，会出现“严格校验判定合法，但宽松解析器解析出不同结果
    （甚至静默跳过）”的隐患，且不会有任何测试失败去暴露它。本测试类
    直接比较两个正则对象本身、对样本行的匹配结果，以及对真实
    `技能/技能选择优先级.txt` 全文件的解析结果，防止未来任一处正则被
    单独修改而未同步更新另一处。
    """

    # 合法样本：正常写法 + 常见空白变体（多空格/制表符），
    # 两套正则都必须匹配成功，且捕获出完全相同的 (序号, 技能名, 英雄名)。
    LEGAL_SAMPLE_LINES = [
        "01 千刃横飞_暴风",
        "25 巨躯增幅_安妮",
        "01  千刃横飞_暴风",  # 序号与技能名之间有多个空格
        "01\t千刃横飞_暴风",  # 使用制表符分隔
        "01 千刃横飞_暴风  ",  # 行尾多余空格（strip 后应仍匹配）
        "9 风驰电掣_暴风",  # 不补零的个位数序号
    ]

    # 非法样本：以数字开头但格式不合法，两套正则各自 match() 都必须返回
    # None（宽松解析器据此静默跳过该行，严格校验据此主动报错——行为不同，
    # 但对“是否匹配”这一底层判定必须一致，否则说明两个正则已经分歧）。
    ILLEGAL_SAMPLE_LINES = [
        "01_千刃横飞_暴风",  # 序号与技能名之间缺少空白分隔
        "01 千刃横飞",  # 缺少下划线与英雄名
        "01 _暴风",  # 技能名为空
        "01 千刃横飞_",  # 英雄名为空
    ]

    def test_strict_and_loose_patterns_share_identical_source(self):
        """两处正则的源字符串必须逐字相同，这是最直接的一致性保证。"""
        self.assertEqual(_STRICT_PRIORITY_LINE_PATTERN.pattern, _PRIORITY_LINE_PATTERN.pattern)

    def test_legal_sample_lines_agree_between_strict_and_loose_patterns(self):
        for line in self.LEGAL_SAMPLE_LINES:
            with self.subTest(line=line):
                strict_match = _STRICT_PRIORITY_LINE_PATTERN.match(line.strip())
                loose_match = _PRIORITY_LINE_PATTERN.match(line.strip())

                self.assertIsNotNone(strict_match, msg=f"严格正则应匹配合法行：{line!r}")
                self.assertIsNotNone(loose_match, msg=f"宽松正则应匹配合法行：{line!r}")
                self.assertEqual(
                    strict_match.groups(),
                    loose_match.groups(),
                    msg=f"两套正则对同一合法行捕获出不同分组：{line!r}",
                )

    def test_illegal_sample_lines_rejected_by_both_patterns(self):
        for line in self.ILLEGAL_SAMPLE_LINES:
            with self.subTest(line=line):
                strict_match = _STRICT_PRIORITY_LINE_PATTERN.match(line.strip())
                loose_match = _PRIORITY_LINE_PATTERN.match(line.strip())

                self.assertIsNone(strict_match, msg=f"严格正则不应匹配非法行：{line!r}")
                self.assertIsNone(loose_match, msg=f"宽松正则不应匹配非法行：{line!r}")

    def test_real_priority_file_is_line_by_line_consistent(self):
        """用真实的技能优先级文件全文逐行跑一遍双向一致性。

        条目不再以数字开头（序号已取消），因此改用「含下划线且非注释」来
        识别条目行。
        """
        raw_text = DEFAULT_SKILL_PRIORITY_PATH.read_text(encoding="utf-8-sig")
        digit_led_line_count = 0

        for raw_line in raw_text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "_" not in line:
                continue  # 说明文字（标题、刷新规则等），两套正则都不处理
            digit_led_line_count += 1

            strict_match = _STRICT_PRIORITY_LINE_PATTERN.match(line)
            loose_match = _PRIORITY_LINE_PATTERN.match(line)

            self.assertIsNotNone(strict_match, msg=f"真实文件中的合法行未被严格正则匹配：{line!r}")
            self.assertIsNotNone(loose_match, msg=f"真实文件中的合法行未被宽松正则匹配：{line!r}")
            self.assertEqual(
                strict_match.groups(),
                loose_match.groups(),
                msg=f"真实文件中同一行的两套正则捕获结果不一致：{line!r}",
            )

        self.assertGreater(digit_led_line_count, 0, msg="真实技能优先级文件应至少包含一条条目行")

    def test_real_priority_file_parses_identically_via_both_entry_points(self):
        """严格校验入口与宽松解析入口对真实文件必须产出完全相同的结果。"""
        validated = validate_skill_priorities(DEFAULT_SKILL_PRIORITY_PATH)
        parsed = load_skill_priorities(DEFAULT_SKILL_PRIORITY_PATH)

        self.assertEqual(validated, parsed)
        self.assertEqual(len(validated), 25)


class HeroMaxStarConfigTests(unittest.TestCase):
    """按英雄设定「最高合到几星」。

    战斗中的合成结果是随机的：两个 3 星安妮不一定合出 4 星安妮，也可能合出
    4 星的别的英雄。对于不想要 4 星的英雄，停在 3 星比赌一把更划算。
    未列出的英雄沿用默认上限 4 星。
    """

    def test_real_config_has_the_key(self):
        config = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH)

        self.assertIsInstance(config.hero_max_star, dict)

    def test_reads_per_hero_caps(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_max_star"] = {"安妮": 3}

        config = _load_payload(payload)

        self.assertEqual(config.hero_max_star, {"安妮": 3})

    def test_empty_mapping_is_valid_and_means_all_default(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_max_star"] = {}

        self.assertEqual(_load_payload(payload).hero_max_star, {})

    def test_star_out_of_range_is_rejected(self):
        for bad in (0, 5, -1):
            with self.subTest(星级=bad):
                payload = _VALID_RUNTIME_PAYLOAD.copy()
                payload["hero_max_star"] = {"安妮": bad}
                with self.assertRaises(ConfigError):
                    _load_payload(payload)

    def test_non_integer_star_is_rejected(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_max_star"] = {"安妮": "三星"}

        with self.assertRaises(ConfigError):
            _load_payload(payload)


class HeroMinKeepConfigTests(unittest.TestCase):
    """在场最少保留几个。

    合成消耗 2 个、产出 1 个，且产出的可能是别的英雄——只有两个雪姬时把它们
    合掉，场上可能一个雪姬都不剩。默认每个英雄保留 1 个，设 0 表示不必保留。
    """

    def test_real_config_has_the_key(self):
        config = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH)

        self.assertIsInstance(config.hero_min_keep, dict)

    def test_reads_per_hero_reservations(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_min_keep"] = {"雪姬": 1, "暴风": 0}

        config = _load_payload(payload)

        self.assertEqual(config.hero_min_keep, {"雪姬": 1, "暴风": 0})

    def test_zero_is_allowed(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_min_keep"] = {"雪姬": 0}

        self.assertEqual(_load_payload(payload).hero_min_keep, {"雪姬": 0})

    def test_negative_is_rejected(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_min_keep"] = {"雪姬": -1}

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_more_than_the_board_can_hold_is_rejected(self):
        """棋盘一共 12 格，保留数超过它等于「这个英雄永远不能合成」，多半是写错了。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_min_keep"] = {"雪姬": 13}

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_non_integer_is_rejected(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_min_keep"] = {"雪姬": "一个"}

        with self.assertRaises(ConfigError):
            _load_payload(payload)


class MinHeroesBeforeMergeConfigTests(unittest.TestCase):
    """场上英雄总数不够时不合成。

    与 `hero_min_keep` 管的是两件事：那条防某个英雄被合没了，这条防「开局
    场面还很薄的时候急着合成」。默认 0（不限制）。
    """

    def test_real_config_has_the_key(self):
        config = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH)

        self.assertIsInstance(config.min_heroes_before_merge, int)

    def test_reads_the_threshold(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["min_heroes_before_merge"] = 6

        self.assertEqual(_load_payload(payload).min_heroes_before_merge, 6)

    def test_zero_is_allowed(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["min_heroes_before_merge"] = 0

        self.assertEqual(_load_payload(payload).min_heroes_before_merge, 0)

    def test_negative_is_rejected(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["min_heroes_before_merge"] = -1

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_more_than_the_board_can_hold_is_rejected(self):
        """棋盘一共 12 格，门槛超过它就永远合不成了，多半是写错。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["min_heroes_before_merge"] = 13

        with self.assertRaises(ConfigError):
            _load_payload(payload)


class HeroMaxTotalStarConfigTests(unittest.TestCase):
    """英雄总星级上限：该英雄各个体星级之和到顶就不再合它。

    场上 3 个 3 星暴风 + 1 个 1 星暴风 = 10 星。配置 10 星时不再合暴风。
    与 `hero_max_star` 分工不同：那条限制单个能到几星，这条限制整体投入。
    0 表示不限制。
    """

    def test_real_config_has_the_key(self):
        config = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH)

        self.assertIsInstance(config.hero_max_total_star, dict)

    def test_reads_per_hero_budgets(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_max_total_star"] = {"暴风": 10}

        self.assertEqual(_load_payload(payload).hero_max_total_star, {"暴风": 10})

    def test_zero_is_allowed_and_means_no_budget(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_max_total_star"] = {"暴风": 0}

        self.assertEqual(_load_payload(payload).hero_max_total_star, {"暴风": 0})

    def test_negative_is_rejected(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_max_total_star"] = {"暴风": -1}

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_beyond_a_full_board_of_four_stars_is_rejected(self):
        """12 格全放 4 星也只有 48 星，超过它的上限永远够不着，多半写错了。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_max_total_star"] = {"暴风": 49}

        with self.assertRaises(ConfigError):
            _load_payload(payload)


class HeroMergePriorityConfigTests(unittest.TestCase):
    """棋盘锁死时的强制合成顺序。"""

    def test_real_config_has_the_key(self):
        config = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH)

        self.assertIsInstance(config.hero_merge_priority, tuple)

    def test_reads_the_order(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_merge_priority"] = ["雪姬", "安妮"]

        self.assertEqual(_load_payload(payload).hero_merge_priority, ("雪姬", "安妮"))

    def test_empty_list_is_allowed(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_merge_priority"] = []

        self.assertEqual(_load_payload(payload).hero_merge_priority, ())

    def test_duplicate_hero_is_rejected(self):
        """同一个英雄写两遍，第二次永远不会生效——多半是漏删了。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_merge_priority"] = ["雪姬", "雪姬"]

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_non_string_entry_is_rejected(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["hero_merge_priority"] = ["雪姬", 3]

        with self.assertRaises(ConfigError):
            _load_payload(payload)


class PostActionDelayRangeTests(unittest.TestCase):
    """点击后的等待改成一个区间，每次在区间内随机取值。

    固定 1000 毫秒意味着每两次点击之间的间隔完全一致，这种规律性本身就是
    「非人操作」的特征。改成区间后节奏自然波动，且不影响任何判定逻辑——
    等待只是让界面稳定下来，等多等少都不会改变决策。
    """

    def test_real_config_declares_a_range(self):
        config = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH)

        self.assertLess(config.post_action_delay_min_ms, config.post_action_delay_max_ms)

    def test_min_greater_than_max_is_rejected(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["post_action_delay_min_ms"] = 1500
        payload["post_action_delay_max_ms"] = 800

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_equal_bounds_are_allowed_for_a_fixed_delay(self):
        """两端相等等于关掉波动，保留这条路便于排查问题时固定节奏。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["post_action_delay_min_ms"] = 1000
        payload["post_action_delay_max_ms"] = 1000

        config = _load_payload(payload)

        self.assertEqual(config.post_action_delay_min_ms, 1000)
        self.assertEqual(config.post_action_delay_max_ms, 1000)

    def test_negative_bound_is_rejected(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["post_action_delay_min_ms"] = -1

        with self.assertRaises(ConfigError):
            _load_payload(payload)

    def test_next_delay_stays_inside_the_range(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["post_action_delay_min_ms"] = 800
        payload["post_action_delay_max_ms"] = 1600
        config = _load_payload(payload)

        samples = [config.next_post_action_delay_seconds() for _ in range(200)]

        self.assertTrue(all(0.8 <= value <= 1.6 for value in samples), msg=f"越界：{samples}")

    def test_next_delay_actually_varies(self):
        """随机化的全部意义就在这里——每次都一样等于没改。"""
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["post_action_delay_min_ms"] = 800
        payload["post_action_delay_max_ms"] = 1600
        config = _load_payload(payload)

        samples = {config.next_post_action_delay_seconds() for _ in range(50)}

        self.assertGreater(len(samples), 10, msg=f"取值几乎不变：{sorted(samples)}")

    def test_equal_bounds_give_a_fixed_delay(self):
        payload = _VALID_RUNTIME_PAYLOAD.copy()
        payload["post_action_delay_min_ms"] = 1000
        payload["post_action_delay_max_ms"] = 1000
        config = _load_payload(payload)

        self.assertEqual({config.next_post_action_delay_seconds() for _ in range(20)}, {1.0})


if __name__ == "__main__":
    unittest.main()

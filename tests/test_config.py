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
from wechat_helper.policy.battle_policy import HeroMergeRule, MergeRules
from wechat_helper.config import (
    DEFAULT_REGIONS_CONFIG_PATH,
    DEFAULT_RUNTIME_CONFIG_PATH,
    CaptureConfig,
    ConfigError,
    RuntimeConfig,
    TeamMode,
    build_capture_config,
    load_regions_config,
    load_runtime_config,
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


def _valid_user_payload() -> dict:
    """真实的用户设置副本；与系统配置一样，直接读真文件而不是另抄一份。"""
    from tests._live_config import live_user_payload

    # 方案名钉回「默认方案」：那份文件是使用者天天在改的，见 `tests._live_config`。
    return live_user_payload()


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


class _UserPayloadProxy(dict):
    def copy(self) -> dict:  # noqa: D102
        return _valid_user_payload()


_VALID_USER_PAYLOAD = _UserPayloadProxy(_valid_user_payload())


def _valid_preset(role: str) -> dict:
    """真实的出厂方案副本。理由同上：拿真文件当基准，不另抄一份。"""
    import json

    from wechat_helper.config import DEFAULT_PRESET_ROOT

    return json.loads(
        (DEFAULT_PRESET_ROOT / role / "默认方案.json").read_text(encoding="utf-8")
    )


def _load_payload(
    payload: dict,
    user_payload: dict | None = None,
    presets: dict[str, dict] | None = None,
):
    """把三份配置写到临时目录再走正常加载路径，确保校验逻辑真的被执行到。

    配置分三层：「系统参数」`runtime.json`、「用户设置」`用户设置.json`、以及每个
    角色的打法方案 `方案/{角色}/{名字}.json`。只关心其中一层的用例把另外两层留空
    即可，它们会用真实文件的内容。

    `presets` 传 `{"队长": {...}}` 即可只改队长那份，队员仍用出厂方案。
    """
    import json
    import tempfile
    from pathlib import Path

    from wechat_helper.config import ROLE_NAMES

    with tempfile.TemporaryDirectory() as tmp_dir:
        root = Path(tmp_dir)
        path = root / "runtime.json"
        user_path = root / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        user = user_payload if user_payload is not None else _valid_user_payload()
        user_path.write_text(json.dumps(user, ensure_ascii=False), encoding="utf-8")

        preset_root = root / "方案"
        for role in ROLE_NAMES:
            content = (presets or {}).get(role) or _valid_preset(role)
            # 固定写成「默认方案」，**不跟着用户设置里那个「当前方案」走**——
            # 跟着走会让「方案不存在」那类用例永远测不到（helper 顺手把文件造出来了）。
            target = preset_root / role / "默认方案.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")

        return load_runtime_config(path, user_path=user_path, preset_root=preset_root)


class RuntimeConfigJsonTests(unittest.TestCase):
    """直接验证 config/runtime.json 文件本身的 UTF-8 可读性与取值。"""

    def test_runtime_json_is_utf8_and_contains_chinese_window_title(self):
        """`window_title` 现在是个数组（两条跑法：微信小程序 / 安卓模拟器）。

        **小程序那条必须排第一**：它是全部模板的取材来源，两个都开着时该用它。
        字符串那种老写法仍然合法，见 `tests/test_window_config.py`。
        """
        with DEFAULT_RUNTIME_CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)

        self.assertEqual(data["window_title"][0], "永远的蔚蓝星球")

    def test_runtime_json_default_hotkeys_are_f8_and_f9(self):
        with DEFAULT_RUNTIME_CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)

        self.assertEqual(data["start_hotkey"], "F8")
        self.assertEqual(data["stop_hotkey"], "F9")

    def test_user_config_declares_dry_run_explicitly(self):
        """`dry_run` 必须显式写在配置里，不允许靠省略去继承某个默认值。

        这里**不再断言它必须为真**。真点是本工具的目的，用户核对完点击坐标后
        关掉演练模式是正当操作；把「配置里必须是 true」写进测试，等于用测试
        禁止工具做它该做的事。真正该守的安全底线是**代码层的默认值**——见
        `test_actions.py` 中「构造 ActionExecutor 时不传 dry_run 则不发送真实
        点击」那条：那是防止有人漏传参数，与用户的显式选择是两回事。
        """
        from wechat_helper.config import DEFAULT_USER_CONFIG_PATH

        with DEFAULT_USER_CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)

        self.assertIn("演练模式", data)
        self.assertIsInstance(data["演练模式"], bool)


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
        self.assertEqual(config.window_titles[0], "永远的蔚蓝星球")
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

    def test_the_shipped_config_resolves_to_a_supported_route(self):
        """**不钉具体是哪条路线**——那一项使用者随时会改，钉住等于每次切换角色

        都要顺手改测试，改着改着就没人在乎它红不红了。这里只保证它解析得出一个
        受支持的取值。
        """
        config = load_runtime_config()

        self.assertIn(config.team_mode, tuple(TeamMode))

    def test_the_route_is_not_configured_in_the_system_file(self):
        """组队路线改由「当队长/当队员」两个开关决定，系统参数里不再保留。

        原先 `team_mode` 只在这份文件里，而两个开关在用户设置里另存两个字段，
        中间没有连线——把「当队员」打开跑的仍是队长路线，且毫无提示。两处都能
        配就一定会有说不清以哪边为准的那天，所以这一项整个搬走而不是两边同步。
        """
        self.assertNotIn("team_mode", _VALID_RUNTIME_PAYLOAD)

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


# 原先这里有两组用例：`SkillPriorityStartupValidationTests`（技能优先级 TXT 的启动
# 校验）与 `PriorityRegexCrossConsistencyTests`（config 与 skill_policy 两份正则不许
# 分歧）。技能表搬进 `用户设置.json` 之后，两组都失去了对象——TXT 没有了，正则也只
# 剩一份（`skill_policy.SKILL_ENTRY_PATTERN`）。新的解析用例在
# `tests/test_skill_policy.py`，配置层的报错用例在 `tests/test_user_config.py`。


class 队长招募方式Tests(unittest.TestCase):
    """四个开关不互斥、至少开一个；整节可缺（= 只开公开招募）。

    公开招募在邀请窗的「推荐」页签（发布招募 + 一键邀请），另外三种都在
    「好友」页签（公会招募 / 一键邀请 / 逐行的邀请）。
    """

    @staticmethod
    def _load(modes):
        user = _valid_user_payload()
        if modes is None:
            user["合作模式"]["队长"].pop("招募方式", None)
        else:
            user["合作模式"]["队长"]["招募方式"] = modes
        return _load_payload(_VALID_RUNTIME_PAYLOAD.copy(), user_payload=user)

    def test_整节可缺时只开公开招募(self):
        """升级前写好的配置文件必须还能起来——与「坐骑技能波次可整节缺」同一条。"""
        modes = self._load(None).roles["队长"].recruit_modes

        self.assertTrue(modes.public)
        self.assertFalse(modes.guild or modes.friends or modes.named_friend)

    def test_四种可以同时开(self):
        modes = self._load({
            "公开招募": True, "工会招募": True, "好友招募": True,
            "指定好友招募": True, "指定好友": "少艾",
        }).roles["队长"].recruit_modes

        self.assertTrue(modes.public and modes.guild and modes.friends)
        self.assertEqual(modes.friend_name, "少艾")

    def test_四个全关就报错(self):
        with self.assertRaises(ConfigError) as caught:
            self._load({"公开招募": False, "工会招募": False,
                        "好友招募": False, "指定好友招募": False, "指定好友": ""})

        self.assertIn("招募方式", str(caught.exception))

    def test_指定好友开着却没填名字就报错(self):
        """这是漏填，不是「我就要不限」——与难度层「写了 [] 才算表达」相反。"""
        with self.assertRaises(ConfigError) as caught:
            self._load({"公开招募": False, "工会招募": False, "好友招募": False,
                        "指定好友招募": True, "指定好友": "  "})

        self.assertIn("指定好友", str(caught.exception))

    def test_名字没有对应图不报错(self):
        """缺素材是警告不是错误——与缺卡片模板的技能、缺字模的难度层一致。"""
        modes = self._load({"公开招募": True, "工会招募": False, "好友招募": False,
                            "指定好友招募": True, "指定好友": "根本没有这个人"}
                           ).roles["队长"].recruit_modes

        self.assertEqual(modes.friend_name, "根本没有这个人")

    def test_要切好友页签吗(self):
        只公开 = self._load({"公开招募": True, "工会招募": False, "好友招募": False,
                          "指定好友招募": False, "指定好友": ""}).roles["队长"].recruit_modes
        带工会 = self._load({"公开招募": True, "工会招募": True, "好友招募": False,
                          "指定好友招募": False, "指定好友": ""}).roles["队长"].recruit_modes

        self.assertFalse(只公开.needs_friends_tab)
        self.assertTrue(带工会.needs_friends_tab)

    def test_队员没有这一节(self):
        self.assertIsNone(self._load(None).roles["队员"].recruit_modes)


class 合成规则要跟着当前角色走Tests(unittest.TestCase):
    """`RuntimeConfig.merge_rules` 必须是**当前生效角色**那一套。

    它一度写死成队长（`user["roles"]["队长"].merge_rules`），注释里挂着一句
    「队员路线尚未接入」——可队员路线早就上线了，而技能优先级与坐骑波次都已经
    按 `team_mode` 取角色（`runner.py` 那两处），唯独合成规则漏了。

    实机后果：当队员时整局用的是**队长**的合成规则，队员方案里的每个英雄设置
    统统不生效，而且**日志会照着队长那份印**，配置改了没反应也看不出原因。
    实测 2026-08-06 09:29 的日志里剑仙写着「最少保留=1」——那是没列出该英雄
    时的默认值，队员方案当时配的是 2。

    与「`runner.py` 实际读的是全局那份技能优先级、角色各自的从来没生效过」
    是同一个 bug 的第二次发作：**按角色拆开的配置，装配层必须逐项接线，
    漏掉一项时校验照过、日志照样安静。**
    """

    @staticmethod
    def _config(*, as_member: bool):
        user = _valid_user_payload()
        user["合作模式"]["当队长"] = not as_member
        user["合作模式"]["当队员"] = as_member
        captain = _valid_preset("队长")
        captain["英雄合成规则"]["场上英雄数下限"] = 3
        member = _valid_preset("队员")
        member["英雄合成规则"]["场上英雄数下限"] = 8
        return _load_payload(
            _VALID_RUNTIME_PAYLOAD.copy(),
            user_payload=user,
            presets={"队长": captain, "队员": member},
        )

    def test_member_uses_the_member_preset(self):
        config = self._config(as_member=True)

        self.assertEqual(config.merge_rules.min_heroes_on_board, 8)
        self.assertEqual(config.merge_rules, config.roles["队员"].merge_rules)

    def test_captain_uses_the_captain_preset(self):
        config = self._config(as_member=False)

        self.assertEqual(config.merge_rules.min_heroes_on_board, 3)
        self.assertEqual(config.merge_rules, config.roles["队长"].merge_rules)

    def test_the_active_role_matches_the_team_mode(self):
        """角色选择只能有一份权威——三处各写一遍 `if MEMBER_JOIN` 正是漏接的由来。"""
        for as_member in (True, False):
            config = self._config(as_member=as_member)
            with self.subTest(as_member=as_member):
                self.assertEqual(
                    config.merge_rules,
                    config.roles[config.active_role].merge_rules,
                )


class MergeRulesConfigTests(unittest.TestCase):
    """「英雄合成规则」一节：五项设置收成一组，逐个英雄一块。

    原先是五个平铺的顶层键（hero_max_star / hero_min_keep / hero_max_total_star
    / hero_merge_priority / min_heroes_before_merge），看不出哪些属于同一组，
    也没地方写清楚它们之间的优先级。现在收进一个带「说明」的小节。
    """

    def _rules(self, **overrides):
        """改队长那份**方案**里的合成规则并加载，读回来的也是队长那份。

        合成规则先按角色拆开（队长偏辅助、队员偏输出），后来又随角色的打法一起
        搬进 `config/方案/{角色}/{名字}.json`——用户设置里如今只记一个方案名。
        本组用例只验证解析与校验本身，改哪个角色都一样，取队长。

        **取 `roles["队长"]` 而不是 `merge_rules`。** 后者是「当前生效角色」
        那一套（见 `合成规则要跟着当前角色走Tests`），而当前角色由**使用者真实的
        用户设置**决定——他现在当队员，于是改队长的方案在那里读不到，本组用例
        会因为一件与解析毫无关系的事整片变红。
        """
        preset = _valid_preset("队长")
        # `drop=(...)` 先删后加：出厂方案里已经写着「合成优先级」，验旧名与
        # 「压根没配」这两种情况时必须先把它拿掉，否则新名恒在、永远走不到那一支。
        for key in overrides.pop("drop", ()):
            preset["英雄合成规则"].pop(key, None)
        preset["英雄合成规则"].update(overrides)
        return _load_payload(
            _VALID_RUNTIME_PAYLOAD.copy(), presets={"队长": preset}
        ).roles["队长"].merge_rules

    @staticmethod
    def _hero(**overrides):
        base = {"最高星级": 4, "最少保留": 1, "总星级上限": 0, "棋盘未满不合成": False}
        base.update(overrides)
        return base

    def test_real_config_parses(self):
        rules = load_runtime_config(DEFAULT_RUNTIME_CONFIG_PATH).merge_rules

        self.assertIsInstance(rules, MergeRules)
        self.assertTrue(rules.heroes, msg="真实配置应当逐个英雄写清楚")

    def test_real_config_keeps_the_explanatory_note(self):
        """「说明」必须留在配置里——这套规则之间有优先级，光看字段名看不出来。"""
        import json

        from wechat_helper.config import DEFAULT_USER_CONFIG_PATH

        data = json.loads(DEFAULT_USER_CONFIG_PATH.read_text(encoding="utf-8"))

        self.assertTrue(data["合作模式"]["说明"], msg="合作模式这一节本身也要有说明")
        for role in ("队长", "队员"):
            with self.subTest(角色=role):
                # 合成规则随打法搬进了方案文件，说明块也要跟着搬。
                preset = _valid_preset(role)
                self.assertTrue(preset["说明"], msg="方案本身要有说明")
                self.assertTrue(preset["英雄合成规则"]["说明"])

    def test_reads_every_field_of_a_hero(self):
        rules = self._rules(
            英雄={"暴风": self._hero(最高星级=3, 最少保留=2, 总星级上限=10, 棋盘未满不合成=True)}
        )

        self.assertEqual(
            rules.for_hero("暴风"),
            HeroMergeRule(max_star=3, min_keep=2, max_total_star=10, merge_only_when_full=True),
        )

    def test_unlisted_hero_falls_back_to_the_whole_default_group(self):
        rules = self._rules(英雄={})

        self.assertEqual(rules.for_hero("没配过的英雄"), HeroMergeRule())

    def test_reads_the_floor_and_the_merge_priority(self):
        rules = self._rules(场上英雄数下限=6, 合成优先级=["雪姬", "暴风"])

        self.assertEqual(rules.min_heroes_on_board, 6)
        self.assertEqual(rules.merge_priority, ("雪姬", "暴风"))

    def test_the_old_key_still_loads(self):
        """它原先叫「僵局合成顺序」（那时只在僵局里生效）。使用者手上已有若干份
        方案文件，改名不该让程序升级后直接起不来。"""
        rules = self._rules(drop=("合成优先级",), 僵局合成顺序=["雪姬", "暴风"])

        self.assertEqual(rules.merge_priority, ("雪姬", "暴风"))

    def test_the_new_key_wins_and_says_so(self):
        """**两个都写时不能静默取一个**：改了旧名却不生效这件事没有任何提示，
        而人会以为自己改的那份在跑。"""
        with self.assertLogs("wechat_helper.config", level="WARNING") as caught:
            rules = self._rules(合成优先级=["暴风"], 僵局合成顺序=["雪姬"])

        self.assertEqual(rules.merge_priority, ("暴风",))
        self.assertIn("僵局合成顺序", "".join(caught.output))

    def test_missing_key_means_no_priority(self):
        """没配就是没配——那时退回「先合低星」，不是报错。"""
        rules = self._rules(drop=("合成优先级", "僵局合成顺序"))

        self.assertEqual(rules.merge_priority, ())

    def test_partially_written_hero_is_rejected(self):
        """列了英雄就必须写全四项。

        半吊子状态（只写一半、剩下的悄悄取默认）比写全麻烦不了多少，却会让
        「这个英雄到底怎么设的」需要同时记住默认值才拼得出来。
        """
        with self.assertRaises(ConfigError):
            self._rules(英雄={"暴风": {"最高星级": 3}})

    def test_unknown_setting_name_is_rejected(self):
        """写错设置名会静默失效，报错比默默不生效有用。"""
        with self.assertRaises(ConfigError):
            self._rules(英雄={"暴风": self._hero(最高星级=3) | {"最高星级数": 3}})

    def test_out_of_range_values_are_rejected(self):
        cases = [
            ("最高星级", 0),
            ("最高星级", 5),
            ("最少保留", -1),
            ("最少保留", 13),
            ("总星级上限", -1),
            ("总星级上限", 49),
        ]
        for field_name, bad in cases:
            with self.subTest(设置=field_name, 取值=bad):
                with self.assertRaises(ConfigError):
                    self._rules(英雄={"暴风": self._hero(**{field_name: bad})})

    def test_switch_must_be_a_boolean(self):
        with self.assertRaises(ConfigError):
            self._rules(英雄={"暴风": self._hero(棋盘未满不合成="是")})

    def test_floor_out_of_range_is_rejected(self):
        for bad in (-1, 13):
            with self.subTest(取值=bad):
                with self.assertRaises(ConfigError):
                    self._rules(场上英雄数下限=bad)

    def test_duplicate_in_the_merge_priority_is_rejected(self):
        with self.assertRaises(ConfigError):
            self._rules(合成优先级=["雪姬", "雪姬"])

    def test_non_string_in_the_merge_priority_is_rejected(self):
        with self.assertRaises(ConfigError):
            self._rules(合成优先级=["雪姬", 3])

    def test_the_error_names_the_key_the_user_actually_wrote(self):
        """写旧名的人看到「合成优先级 必须是…」会找不到地方改。"""
        with self.assertRaises(ConfigError) as caught:
            self._rules(drop=("合成优先级",), 僵局合成顺序=["雪姬", 3])

        self.assertIn("僵局合成顺序", str(caught.exception))


class PostActionDelayRangeTests(unittest.TestCase):
    """点击后的等待是一个区间，每次在区间内随机取值。

    固定值意味着每两次点击之间的间隔完全一致，这种规律性本身就是「非人操作」
    的特征。随机化不影响任何判定——等待只是让界面稳定下来，等多等少都不会
    改变决策。两端相等即关掉波动，排查问题时想固定节奏仍然可以。
    """

    def _load(self, **delay):
        user = _VALID_USER_PAYLOAD.copy()
        user["点击后等待毫秒"] = delay
        return _load_payload(_VALID_RUNTIME_PAYLOAD.copy(), user)

    def test_real_config_declares_a_range(self):
        config = load_runtime_config()

        self.assertLessEqual(config.post_action_delay_min_ms, config.post_action_delay_max_ms)

    def test_min_greater_than_max_is_rejected(self):
        with self.assertRaises(ConfigError):
            self._load(最短=1500, 最长=800)

    def test_equal_bounds_are_allowed_for_a_fixed_delay(self):
        config = self._load(最短=1000, 最长=1000)

        self.assertEqual(
            (config.post_action_delay_min_ms, config.post_action_delay_max_ms), (1000, 1000)
        )

    def test_negative_bound_is_rejected(self):
        with self.assertRaises(ConfigError):
            self._load(最短=-1, 最长=1600)

    def test_next_delay_stays_inside_the_range(self):
        config = self._load(最短=800, 最长=1600)

        samples = [config.next_post_action_delay_seconds() for _ in range(200)]

        self.assertTrue(all(0.8 <= value <= 1.6 for value in samples), msg=f"越界：{samples}")

    def test_next_delay_actually_varies(self):
        """随机化的全部意义就在这里——每次都一样等于没改。"""
        config = self._load(最短=800, 最长=1600)

        samples = {config.next_post_action_delay_seconds() for _ in range(50)}

        self.assertGreater(len(samples), 10, msg=f"取值几乎不变：{sorted(samples)}")

    def test_equal_bounds_give_a_fixed_delay(self):
        config = self._load(最短=1000, 最长=1000)

        self.assertEqual({config.next_post_action_delay_seconds() for _ in range(20)}, {1.0})


if __name__ == "__main__":
    unittest.main()

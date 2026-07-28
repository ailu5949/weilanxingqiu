# -*- coding: utf-8 -*-
"""配置加载与校验模块。

本模块负责：

- 从 ``config/runtime.json`` 加载运行时配置（窗口标题、热键、截图间隔、
  置信度阈值、截图缓存策略、`dry_run` 演练开关等），并做严格的格式与
  取值范围校验；
- 从 ``config/regions.json`` 加载所有界面区域的相对坐标（取值范围
  ``0.0～1.0``），并校验其合法性；
- 提供 ``CaptureConfig`` 数据类描述截图缓存参数，并支持由
  ``RuntimeConfig`` 派生构建；
- 复用 ``wechat_helper.policy.skill_policy.load_skill_priorities`` 对
  ``技能/技能选择优先级.txt`` 做启动前校验（重复序号、缺失英雄名、
  非法格式），不重复实现解析逻辑。

所有配置文件均要求 UTF-8 编码；读取时显式指定 ``encoding="utf-8"``，
校验失败时抛出携带中文说明的 :class:`ConfigError` 异常，便于在
Windows 环境下直接定位问题。
"""
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import json
import logging
import random
import re

from wechat_helper.policy.battle_policy import (
    BOARD_SLOT_COUNT,
    DEFAULT_MAX_STAR,
    DEFAULT_MIN_HEROES_ON_BOARD,
    DEFAULT_MIN_KEEP,
)
from wechat_helper.policy.skill_policy import SkillPriority, load_skill_priorities
from wechat_helper.vision import Region


class ConfigError(Exception):
    """配置文件校验失败时抛出的异常，异常信息始终为中文说明。"""


def _project_root() -> Path:
    """返回项目根目录（`wechat_helper` 包所在目录的上一级）。"""
    return Path(__file__).resolve().parents[1]


# 默认配置文件路径，均相对于项目根目录，调用方也可传入自定义路径覆盖。
DEFAULT_RUNTIME_CONFIG_PATH = _project_root() / "config" / "runtime.json"
DEFAULT_REGIONS_CONFIG_PATH = _project_root() / "config" / "regions.json"
DEFAULT_SKILL_PRIORITY_PATH = _project_root() / "技能" / "技能选择优先级.txt"


class TeamMode(Enum):
    """组队路线：整条自动化流程走哪一种组队方式（单选）。

    当前实现的是 `CAPTAIN_RECRUIT`——自己当队长，进合作模式后开新队伍、
    发布招募并一键邀请，等野队队友加入后发起挑战（见
    `wechat_helper.team_workflow.TeamWorkflowEngine`）。

    这是若干可能路线中的一条。将来若要支持别的路线（例如加入他人已开的
    队伍、与固定好友组队），在此枚举中新增成员，并在 `TeamWorkflowEngine`
    的路线分派处补上对应实现即可；未实现的取值不会被配置校验放行，
    因此不存在「配了一个模式却悄悄跑成另一条流程」的情况。
    """

    #: 自己当队长，招募野区队友。
    CAPTAIN_RECRUIT = "captain_recruit"


@dataclass(frozen=True)
class RuntimeConfig:
    """运行时配置：窗口信息、热键、截图、置信度、组队路线与各项行为开关。

    **所有面向用户的可调参数都集中在这里**，不散落到各模块的默认值中——
    将来做可视化界面时，UI 只需绑定这一个数据类即可枚举出全部可配置项。
    各检测器内部的算法阈值（模板匹配分数线等）不属于此列：那些是实现细节，
    调错会直接让识别失效，不应暴露给使用者。
    """

    window_title: str
    client_size: tuple[int, int]
    start_hotkey: str
    stop_hotkey: str
    capture_interval_ms: int
    min_state_confidence: float
    cache_dir: Path
    save_error_screenshots: bool
    max_error_screenshots: int
    dry_run: bool
    team_mode: TeamMode
    #: 胜利结算是否领取双倍奖励。默认 False——它会额外消耗每日次数，
    #: 且可能需要观看广告，属于用户自行决定的行为。
    claim_double_reward: bool
    #: 发出邀请后等待队友的上限（秒），超时暂停交由人工处理。
    invite_timeout_seconds: float
    #: 宝箱页两次「点空白处关闭」之间的间隔（秒）。
    chest_retry_seconds: float
    #: 同一动作两次点击之间的最小间隔（秒），防止连点。
    action_cooldown_seconds: float
    #: 启动时是否把游戏窗口调整到 `client_size`。**默认关闭**。
    #:
    #: 微信小程序窗口**保持固定宽高比、但每次启动大小不同**（实测四次为
    #: 598×1116、600×1119、600×1120、603×1125，宽高比 0.5358~0.5362，
    #: 差异在 0.1% 以内即取整误差）。相对坐标本身完全不受尺寸影响，因此
    #: 归一化不是运行的必要条件，只是让模板匹配工作在与取材相同的尺度上。
    #:
    #: **默认关闭的原因**：当前 `client_size` 为 598×1062，比值 0.563，与实测
    #: 的 0.536 对不上；照它去调窗口，要么被窗口的宽高比约束拒绝，要么真把
    #: 画面压扁——后者会让所有模板失效。而 `client_size` 到底该填多少，取决于
    #: `GetClientRect` 是否包含那条标题栏，这只能实机测出来。等首帧自检报出
    #: 真实尺寸、`client_size` 据此改正之后，再打开本开关才有意义。
    normalize_window_size: bool
    #: 启动（按下启动热键）时是否把游戏窗口切到前台。默认开启。
    #:
    #: 启动热键通常是在终端里按的，此时键盘焦点还在终端上，而点击是发到屏幕
    #: 坐标的——前台门控会把第一个动作挡下来，日志只说「窗口不在前台」，而
    #: 使用者看着游戏就在眼前，很容易以为是误判（「置顶」只是画在最上层，与
    #: 持有焦点是两回事）。主动切一次可以省去这一步人工操作。
    #:
    #: 切换可能被系统拒绝（Windows 不允许后台进程随意抢焦点），届时会如实
    #: 告警并提示手动点击，而不是假装已经切好。
    focus_game_window: bool
    #: 页面认不出时，等待多久才暂停（秒）。
    #:
    #: 页面切换必然经过认不出的画面——加载页、过场动画、弹窗淡入。宽限期内
    #: **照样不产生任何动作**（看不懂的画面上永远不点），只是不停掉流程。
    #: 实测点完「开始挑战」后 0.49 秒截图，拍到的还是加载中的画面，当帧暂停
    #: 就等于每换一次页都要人工按 F8 恢复。置 0 恢复「立刻暂停」的旧行为。
    unknown_grace_seconds: float
    #: 成功执行一个动作后等待多久再抓下一帧（毫秒），**每次在区间内随机取值**。
    #:
    #: 等待本身的作用：点击会让画面进入切换过程，立刻截图只会拍到中间态——
    #: 既浪费一次识别，又容易把过场误判成未知页面。等界面稳定下来再看，
    #: 和人的操作节奏一致。
    #:
    #: 之所以是区间而不是定值：固定值意味着每两次点击的间隔完全一致，这种
    #: 规律性本身就是「非人操作」的特征。随机化不影响任何判定——等待只是让
    #: 界面稳定，等多等少都不改变决策，因此这是一处零风险的改动。
    #: 两端取相等即可关掉波动（排查问题时想固定节奏很有用）。
    post_action_delay_min_ms: int
    post_action_delay_max_ms: int
    #: 按英雄设定「最高合到几星」，未列出的英雄用 `battle_policy.DEFAULT_MAX_STAR`（4）。
    #:
    #: 战斗中的合成结果是随机的：两个 3 星安妮不一定合出 4 星安妮，也可能
    #: 合出 4 星的别的英雄。对于不想要 4 星的英雄，把上限设成 3 让它停在
    #: 3 星，比赌一把更划算——资源留给真正想堆的英雄。设成 1 等于该英雄
    #: 完全不参与合成。
    hero_max_star: dict[str, int]
    #: 按英雄设定「在场最少保留几个」，未列出的英雄用
    #: `battle_policy.DEFAULT_MIN_KEEP`（1）。
    #:
    #: 同样源于「合成结果随机」：合成消耗 2 个、产出 1 个，而产出的可能是
    #: 别的英雄。手上只有两个雪姬时把它们合掉，场上很可能一个雪姬都不剩。
    #: 因此判据按最坏情况算——`在场数量 - 2 >= 保留数` 才允许合成，也就是说
    #: 默认（保留 1 个）下同种英雄要有 3 个才谈得上合。设成 0 表示不必保留。
    hero_min_keep: dict[str, int]
    #: 场上英雄总数低于此值时一律不合成，默认 `battle_policy.DEFAULT_MIN_HEROES_ON_BOARD`（0，不限制）。
    #:
    #: 与 `hero_min_keep` 管的是两件事：那条防某个英雄被合没了，这条防
    #: 「开局场面还很薄的时候急着合成」——合成会让场上少一个英雄，人少时
    #: 合掉一对，总输出反而更弱。
    min_heroes_before_merge: int
    #: 按英雄「总星级上限」——该英雄各个体星级之和。0 或未列出表示不限制。
    #:
    #: 例：场上 3 个 3 星暴风 + 1 个 1 星暴风 = 10 星；配置暴风 10 星后，
    #: 只要当前总星级 ≥ 10 就不再合成暴风（别的英雄合出来的暴风也一并保留）。
    #: 与 `hero_max_star` 分工不同：那条限制**单个**能到几星，这条限制该英雄的
    #: **整体投入**，可以「允许 4 星，但总共只占 10 星的份额」。
    hero_max_total_star: dict[str, int]
    #: 棋盘锁死时的强制合成顺序，排在前面的先合；未列出的英雄排在最后。
    #:
    #: 只在「棋盘坐满且格子没开满 12」时生效——那时不合成就再也召唤不了，
    #: 而上面各项限制恰恰可能把所有合成都堵死，必须有一条能压过它们的规则。
    #: 常规局面不看这个顺序，走「先合低星」。
    hero_merge_priority: tuple[str, ...]

    def next_post_action_delay_seconds(self) -> float:
        """取一次「点击后等待多久」（秒），在配置区间内随机。

        两端相等时恒定返回该值，因此想固定节奏只需把 min/max 设成一样。
        """
        return random.randint(self.post_action_delay_min_ms, self.post_action_delay_max_ms) / 1000.0


@dataclass(frozen=True)
class CaptureConfig:
    """截图缓存配置接口。

    `cache_dir` 既可以是相对路径（相对于程序运行目录），也可以是绝对路径。
    """

    interval_ms: int = 150
    save_frames: bool = False
    save_error_frames: bool = True
    cache_dir: Path = Path("cache")
    max_error_frames: int = 100


# 合法热键格式：字母 F 加数字（例如 F1～F24），仅校验格式本身，
# 是否与系统保留键（如 F12）冲突由运行时逻辑另行处理。
_HOTKEY_PATTERN = re.compile(r"^F([1-9]|1[0-9]|2[0-4])$")

_RUNTIME_CONFIG_REQUIRED_KEYS = (
    "window_title",
    "client_size",
    "start_hotkey",
    "stop_hotkey",
    "capture_interval_ms",
    "min_state_confidence",
    "cache_dir",
    "save_error_screenshots",
    "max_error_screenshots",
    "dry_run",
    "team_mode",
    "claim_double_reward",
    "invite_timeout_seconds",
    "chest_retry_seconds",
    "action_cooldown_seconds",
    "normalize_window_size",
    "focus_game_window",
    "unknown_grace_seconds",
    "post_action_delay_min_ms",
    "post_action_delay_max_ms",
    "hero_max_star",
    "hero_min_keep",
    "min_heroes_before_merge",
    "hero_max_total_star",
    "hero_merge_priority",
)


def _is_number(value: object) -> bool:
    """判断值是否为 int/float，且排除 bool（Python 中 bool 是 int 子类）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _load_json_utf8(path: Path, description: str) -> object:
    """以 UTF-8 编码加载 JSON 文件，失败时抛出中文说明的 ConfigError。"""
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError as exc:
        raise ConfigError(f"{description}文件不存在：{path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{description}文件不是合法的 JSON：{path}，原因：{exc}") from exc


def load_runtime_config(path: str | Path = DEFAULT_RUNTIME_CONFIG_PATH) -> RuntimeConfig:
    """加载并校验 `config/runtime.json`，返回 :class:`RuntimeConfig`。

    校验失败（缺字段、类型错误、取值越界等）时抛出 :class:`ConfigError`。
    """
    config_path = Path(path)
    data = _load_json_utf8(config_path, "运行时配置")

    if not isinstance(data, dict):
        raise ConfigError(f"运行时配置文件根节点必须是 JSON 对象：{config_path}")

    missing_keys = [key for key in _RUNTIME_CONFIG_REQUIRED_KEYS if key not in data]
    if missing_keys:
        raise ConfigError(f"运行时配置缺少必填字段：{', '.join(missing_keys)}")

    window_title = data["window_title"]
    if not isinstance(window_title, str) or not window_title.strip():
        raise ConfigError("运行时配置中的 window_title 必须是非空字符串")

    client_size = data["client_size"]
    if (
        not isinstance(client_size, list)
        or len(client_size) != 2
        or not all(_is_positive_int(value) for value in client_size)
    ):
        raise ConfigError("运行时配置中的 client_size 必须是两个正整数 [宽, 高]")

    start_hotkey = data["start_hotkey"]
    stop_hotkey = data["stop_hotkey"]
    for field_name, hotkey_value in (("start_hotkey", start_hotkey), ("stop_hotkey", stop_hotkey)):
        if not isinstance(hotkey_value, str) or not _HOTKEY_PATTERN.match(hotkey_value):
            raise ConfigError(
                f"运行时配置中的 {field_name} 必须是形如 F8 的功能键名称（F1～F24），当前值：{hotkey_value!r}"
            )
    if start_hotkey == stop_hotkey:
        raise ConfigError("运行时配置中的 start_hotkey 与 stop_hotkey 不能相同")

    capture_interval_ms = data["capture_interval_ms"]
    if not _is_positive_int(capture_interval_ms):
        raise ConfigError("运行时配置中的 capture_interval_ms 必须是正整数（毫秒）")

    min_state_confidence = data["min_state_confidence"]
    if not _is_number(min_state_confidence) or not (0.0 <= float(min_state_confidence) <= 1.0):
        raise ConfigError("运行时配置中的 min_state_confidence 必须在 0.0～1.0 之间")

    cache_dir = data["cache_dir"]
    if not isinstance(cache_dir, str) or not cache_dir.strip():
        raise ConfigError("运行时配置中的 cache_dir 必须是非空字符串路径（可为相对或绝对路径）")

    save_error_screenshots = data["save_error_screenshots"]
    if not isinstance(save_error_screenshots, bool):
        raise ConfigError("运行时配置中的 save_error_screenshots 必须是布尔值")

    max_error_screenshots = data["max_error_screenshots"]
    if not _is_positive_int(max_error_screenshots):
        raise ConfigError("运行时配置中的 max_error_screenshots 必须是正整数")

    dry_run = data["dry_run"]
    if not isinstance(dry_run, bool):
        raise ConfigError("运行时配置中的 dry_run 必须是布尔值")

    claim_double_reward = data["claim_double_reward"]
    if not isinstance(claim_double_reward, bool):
        raise ConfigError("运行时配置中的 claim_double_reward 必须是布尔值")

    normalize_window_size = data["normalize_window_size"]
    if not isinstance(normalize_window_size, bool):
        raise ConfigError("运行时配置中的 normalize_window_size 必须是布尔值")

    focus_game_window = data["focus_game_window"]
    if not isinstance(focus_game_window, bool):
        raise ConfigError("运行时配置中的 focus_game_window 必须是布尔值")

    unknown_grace_seconds = data["unknown_grace_seconds"]
    if not _is_number(unknown_grace_seconds) or float(unknown_grace_seconds) < 0:
        raise ConfigError("运行时配置中的 unknown_grace_seconds 必须是非负数（秒）")

    hero_max_total_star = data["hero_max_total_star"]
    if not isinstance(hero_max_total_star, dict):
        raise ConfigError("运行时配置中的 hero_max_total_star 必须是「英雄名: 总星级」的对象")
    # 上界取「12 格全放 4 星」：再高的上限永远够不着，等于不限制，多半是写错了。
    max_conceivable_total = BOARD_SLOT_COUNT * DEFAULT_MAX_STAR
    for hero, total in hero_max_total_star.items():
        if not isinstance(hero, str) or not hero.strip():
            raise ConfigError("运行时配置中的 hero_max_total_star 存在空的英雄名")
        if (
            not isinstance(total, int)
            or isinstance(total, bool)
            or not (0 <= total <= max_conceivable_total)
        ):
            raise ConfigError(
                f"运行时配置中的 hero_max_total_star[{hero}]={total!r} 必须是 "
                f"0~{max_conceivable_total} 的整数（0 表示不限制）"
            )

    hero_merge_priority = data["hero_merge_priority"]
    if not isinstance(hero_merge_priority, list) or not all(
        isinstance(item, str) and item.strip() for item in hero_merge_priority
    ):
        raise ConfigError("运行时配置中的 hero_merge_priority 必须是英雄名字符串数组")
    if len(set(hero_merge_priority)) != len(hero_merge_priority):
        raise ConfigError(
            "运行时配置中的 hero_merge_priority 存在重复的英雄名——"
            "重复项永远轮不到，多半是漏删了"
        )

    min_heroes_before_merge = data["min_heroes_before_merge"]
    if (
        not isinstance(min_heroes_before_merge, int)
        or isinstance(min_heroes_before_merge, bool)
        or not (0 <= min_heroes_before_merge <= BOARD_SLOT_COUNT)
    ):
        raise ConfigError(
            f"运行时配置中的 min_heroes_before_merge 必须是 0~{BOARD_SLOT_COUNT} 的整数"
            "（0 表示不限制）"
        )

    delay_bounds = {}
    for field_name in ("post_action_delay_min_ms", "post_action_delay_max_ms"):
        value = data[field_name]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ConfigError(f"运行时配置中的 {field_name} 必须是非负整数（毫秒）")
        delay_bounds[field_name] = value
    if delay_bounds["post_action_delay_min_ms"] > delay_bounds["post_action_delay_max_ms"]:
        raise ConfigError(
            "运行时配置中的 post_action_delay_min_ms 不得大于 post_action_delay_max_ms"
            "（两者相等表示固定延迟、不做波动）"
        )

    hero_max_star = data["hero_max_star"]
    if not isinstance(hero_max_star, dict):
        raise ConfigError("运行时配置中的 hero_max_star 必须是「英雄名: 星级」的对象")
    for hero, star in hero_max_star.items():
        if not isinstance(hero, str) or not hero.strip():
            raise ConfigError("运行时配置中的 hero_max_star 存在空的英雄名")
        if not isinstance(star, int) or isinstance(star, bool) or not (1 <= star <= DEFAULT_MAX_STAR):
            raise ConfigError(
                f"运行时配置中的 hero_max_star[{hero}]={star!r} 必须是 1~{DEFAULT_MAX_STAR} 的整数"
            )

    hero_min_keep = data["hero_min_keep"]
    if not isinstance(hero_min_keep, dict):
        raise ConfigError("运行时配置中的 hero_min_keep 必须是「英雄名: 保留数量」的对象")
    for hero, keep in hero_min_keep.items():
        if not isinstance(hero, str) or not hero.strip():
            raise ConfigError("运行时配置中的 hero_min_keep 存在空的英雄名")
        # 上界取棋盘总格数：保留数超过它，该英雄永远凑不够「多出两个」，
        # 等于把它彻底排除在合成之外——那是 hero_max_star 该表达的意思，
        # 出现在这里几乎一定是写错了，报错比默默不合成更有用。
        if not isinstance(keep, int) or isinstance(keep, bool) or not (0 <= keep <= BOARD_SLOT_COUNT):
            raise ConfigError(
                f"运行时配置中的 hero_min_keep[{hero}]={keep!r} 必须是 0~{BOARD_SLOT_COUNT} 的整数"
                "（0 表示不必保留）"
            )

    seconds_fields = {}
    for field_name in ("invite_timeout_seconds", "chest_retry_seconds", "action_cooldown_seconds"):
        value = data[field_name]
        if not _is_number(value) or float(value) <= 0:
            raise ConfigError(f"运行时配置中的 {field_name} 必须是正数（秒）")
        seconds_fields[field_name] = float(value)

    supported_modes = [mode.value for mode in TeamMode]
    try:
        team_mode = TeamMode(data["team_mode"])
    except ValueError as exc:
        raise ConfigError(
            f"运行时配置中的 team_mode 取值不受支持：{data['team_mode']!r}，"
            f"目前支持：{'、'.join(supported_modes)}"
        ) from exc

    return RuntimeConfig(
        window_title=window_title,
        client_size=(int(client_size[0]), int(client_size[1])),
        start_hotkey=start_hotkey,
        stop_hotkey=stop_hotkey,
        capture_interval_ms=capture_interval_ms,
        min_state_confidence=float(min_state_confidence),
        cache_dir=Path(cache_dir),
        save_error_screenshots=save_error_screenshots,
        max_error_screenshots=max_error_screenshots,
        dry_run=dry_run,
        team_mode=team_mode,
        claim_double_reward=claim_double_reward,
        normalize_window_size=normalize_window_size,
        focus_game_window=focus_game_window,
        unknown_grace_seconds=float(unknown_grace_seconds),
        hero_max_star=dict(hero_max_star),
        hero_min_keep=dict(hero_min_keep),
        min_heroes_before_merge=min_heroes_before_merge,
        hero_max_total_star=dict(hero_max_total_star),
        hero_merge_priority=tuple(hero_merge_priority),
        **delay_bounds,
        **seconds_fields,
    )


def load_regions_config(path: str | Path = DEFAULT_REGIONS_CONFIG_PATH) -> dict[str, Region]:
    """加载并校验 `config/regions.json`，返回 ``{区域名: Region}``。

    每个区域必须是 ``[x, y, width, height]`` 四元数组，取值范围
    ``0.0～1.0``，且 ``x + width``、``y + height`` 不能超过 1.0。
    """
    config_path = Path(path)
    data = _load_json_utf8(config_path, "区域配置")

    if not isinstance(data, dict) or not data:
        raise ConfigError(f"区域配置文件必须是非空的键值对象：{config_path}")

    regions: dict[str, Region] = {}
    for name, value in data.items():
        if not isinstance(value, list) or len(value) != 4:
            raise ConfigError(f"区域「{name}」必须是包含 4 个数值的数组 [x, y, width, height]")

        x, y, width, height = value
        for field_name, field_value in (("x", x), ("y", y), ("width", width), ("height", height)):
            if not _is_number(field_value):
                raise ConfigError(f"区域「{name}」的 {field_name} 必须是数字")
            if not (0.0 <= float(field_value) <= 1.0):
                raise ConfigError(f"区域「{name}」的 {field_name}={field_value} 超出 0.0～1.0 范围")

        if x + width > 1.0 + 1e-6:
            raise ConfigError(f"区域「{name}」的 x + width = {x + width} 超出画面右边界")
        if y + height > 1.0 + 1e-6:
            raise ConfigError(f"区域「{name}」的 y + height = {y + height} 超出画面下边界")

        regions[name] = Region(float(x), float(y), float(width), float(height))

    return regions


def build_capture_config(runtime_config: RuntimeConfig, *, save_frames: bool = False) -> CaptureConfig:
    """由 :class:`RuntimeConfig` 派生出 :class:`CaptureConfig`。

    `save_frames`（是否保存每一帧截图）在 `runtime.json` 中未提供对应字段，
    默认关闭，调用方可按需通过关键字参数开启。
    """
    return CaptureConfig(
        interval_ms=runtime_config.capture_interval_ms,
        save_frames=save_frames,
        save_error_frames=runtime_config.save_error_screenshots,
        cache_dir=runtime_config.cache_dir,
        max_error_frames=runtime_config.max_error_screenshots,
    )


# 技能优先级文件中，形如「01 千刃横飞_暴风」的合法条目行的严格格式。
# 捕获分组（序号/技能名/英雄名）必须与
# wechat_helper/policy/skill_policy.py 中的模块级 _PRIORITY_LINE_PATTERN
# （load_skill_priorities 使用的宽松解析正则）语义保持一致：本处用于
# 主动发现格式错误（不匹配则报错），对方用于实际解析（不匹配则静默
# 跳过）。两者一旦分歧会出现“校验通过但解析结果不一致”的隐患，一致性由
# tests/test_config.py::PriorityRegexCrossConsistencyTests 交叉校验，
# 修改任一处正则时必须同步跑该测试。
_STRICT_PRIORITY_LINE_PATTERN = re.compile(r"^(?:(\d+)\s+)?([^_\s]+)_([^_\s]+)$")


def validate_skill_priorities(path: str | Path = DEFAULT_SKILL_PRIORITY_PATH) -> list[SkillPriority]:
    """启动前校验技能优先级文件，返回解析结果。

    校验规则：

    - 条目格式为「技能名称_英雄名称」，行首序号可选；
    - 空行、`#` 注释、含冒号或括号的说明文字直接跳过；
    - **不需要序号**。优先级由行的先后顺序决定，调整就是上下移动整行；
    - 行首若仍带着旧格式的数字，会被当作标签忽略，并在日志里提示可以删掉。
      **不检查数字是否升序**——恰恰相反：把某一行往前移之后数字必然乱序，
      若据此报错就等于亲手废掉了「移动行即可调整顺序」这件事。

    校验通过后复用 :func:`wechat_helper.policy.skill_policy.load_skill_priorities`
    完成实际解析，避免重复实现解析逻辑。
    """
    priority_path = Path(path)
    try:
        raw_text = priority_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise ConfigError(f"技能优先级文件不存在：{priority_path}") from exc

    from wechat_helper.policy.skill_policy import _COMMENT_PUNCTUATION

    numbers: list[int] = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or _COMMENT_PUNCTUATION.search(line):
            continue  # 空行、注释或带标点的说明文字（标题、刷新规则等），跳过
        if not line[0].isdigit() and "_" not in line:
            continue  # 既不以序号开头也不含下划线，是整行说明而非条目
        # 反过来，**以数字开头或含下划线就必须是合法条目**——否则像
        # 「01 千刃横飞」这种漏写英雄名的行会被静默跳过，配了却不生效。

        match = _STRICT_PRIORITY_LINE_PATTERN.match(line)
        if not match:
            raise ConfigError(
                f"技能优先级文件格式非法，应为“技能名称_英雄名称”（行首序号可选）：{line!r}"
            )

        rank_text, _skill_name, _hero_name = match.groups()
        if rank_text is not None:
            numbers.append(int(rank_text))

    if numbers:
        logging.getLogger(__name__).info(
            "技能优先级文件里还留着 %d 个行首序号。它们不参与排序（优先级看行的先后顺序），"
            "可以直接删掉；留着也不影响运行。",
            len(numbers),
        )

    return load_skill_priorities(priority_path)

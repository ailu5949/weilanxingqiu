# -*- coding: utf-8 -*-
"""动作调度与安全门控模块。

本模块是**所有自动点击的唯一出口**：`WorkflowEngine`（Task 5+）等上层
逻辑只负责根据当前已确认的页面状态产生“动作意图”
（:class:`ActionIntent`：应该点哪个按钮/拖动哪里/等待多久），不直接移动
鼠标；真正是否执行、何时执行、要不要真的发送鼠标输入，全部由
:class:`ActionExecutor` 统一把关。

执行前依次检查（任一不满足即拒绝执行，绝不"盲点"）：

1. 运行状态必须是 `RuntimeState.RUNNING`（`wechat_helper.runtime`）；
2. 页面状态确认：`UNKNOWN` 状态一律拒绝点击；动作意图携带的
   `state`/`state_version` 必须与 `ActionExecutor.confirm_state` 记录的
   "当前已确认状态"完全一致，否则视为过期意图直接丢弃（例如画面已经
   跳转到下一页，但动作还没来得及执行）；
3. 点击动作的目标必须已在 `click_points` 中登记坐标——复用
   `wechat_helper.vision.ActionGate` 的"是否登记"判定逻辑，而不是重新
   实现一遍；
4. 置信度必须不低于 `min_confidence`；
5. 同一动作在 `cooldown_seconds` 冷却期内不得重复执行；
6. 游戏窗口必须存在且处于前台（找不到窗口 / 不在前台都会让
   `RuntimeController` 暂停并记录原因）。

全部检查通过后，若 `dry_run=True`（默认，来自 `config/runtime.json`），
则只记录一条 `DRY_RUN` 日志，绝不调用真实的点击/拖动函数；`dry_run=False`
时才会调用注入的 `click`/`drag` 函数发送真实输入。等待动作
（`ActionKind.WAIT`）不涉及鼠标硬件事件，`dry_run` 不影响其执行。拖动的
真实合成实现要到 Task 8 才接入——在此之前即便 `dry_run=False`，只要没有
注入 `drag` 函数，也一律视同 `DRY_RUN`，只记录日志、不冒充"已执行"。

执行过程中的任何异常都会被捕获、转换为 `ActionOutcome.ERROR`，并让
`RuntimeController` 暂停（"宁可暂停不可盲点"），同时按配置决定是否调用
异常截图钩子（见 `make_error_screenshot_hook`）。

依赖注入设计：窗口查找/前台判断/点击/拖动/等待函数、时钟
（默认 `time.monotonic`）全部作为构造参数注入，单元测试因此可以完全不
依赖真实鼠标硬件、真实窗口或真实 `time.sleep`（见 `tests/test_actions.py`）。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable
import logging
import time

from PIL import Image

from wechat_helper.config import DEFAULT_RUNTIME_CONFIG_PATH, RuntimeConfig, load_runtime_config
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.vision import ActionGate
from wechat_helper.window import (
    capture_client,
    click_client_point,
    describe_foreground_window,
    find_window_by_title,
)

logger = logging.getLogger(__name__)


class ActionKind(Enum):
    """动作意图的类型：点击 / 拖动 / 等待。"""

    CLICK = "click"
    #: 坐标由意图自己携带的点击。
    #:
    #: `CLICK` 的坐标一律从 `click_points` 查表，好处是坐标只有一处来源；但
    #: 有些目标**没有固定位置**可登记——招募频道里最底部那个「加入」按钮随
    #: 列表滚动上下移动，难度弹框里某一层的复选框位置随拖动而变。这类目标
    #: 只能由视觉层现场定位、把坐标放进意图里。
    #:
    #: 安全性不因此放松：禁止清单（`请离按钮` 等）的检查在动作类型之前进行，
    #: 对所有类型一视同仁；跳过的只有"必须事先登记坐标"这一条——那条对自带
    #: 坐标的动作本来就无从谈起。
    CLICK_AT = "click_at"
    DRAG = "drag"
    WAIT = "wait"


class ActionOutcome(Enum):
    """`ActionExecutor.execute` 的执行结果。

    只有 `EXECUTED` 表示真的发送了真实输入（点击/拖动/等待）；`DRY_RUN`
    表示通过了全部安全门控但因为演练模式未发送真实鼠标输入；其余均表示
    被安全门控拦截，或执行过程中发生了异常。
    """

    EXECUTED = "executed"
    DRY_RUN = "dry_run"
    REJECTED_NOT_RUNNING = "rejected_not_running"
    REJECTED_UNKNOWN_STATE = "rejected_unknown_state"
    REJECTED_STALE_INTENT = "rejected_stale_intent"
    REJECTED_UNREGISTERED_ACTION = "rejected_unregistered_action"
    REJECTED_LOW_CONFIDENCE = "rejected_low_confidence"
    REJECTED_COOLDOWN = "rejected_cooldown"
    REJECTED_WINDOW_LOST_FOCUS = "rejected_window_lost_focus"
    REJECTED_FORBIDDEN_ACTION = "rejected_forbidden_action"
    ERROR = "error"


#: **任何配置下都禁止**自动点击的动作。
#:
#: 目前没有。`请离按钮` 曾列在这里（2026-12-22 之前），但「队友进来超过 30 秒
#: 没准备就请离」是使用者要的功能（彩虹层队员不准备队长就开不了局），
#: 列进禁令等于该功能从未真正点出去——日志每帧刷「被拒绝」。
ALWAYS_FORBIDDEN_CLICK_ACTIONS: frozenset[str] = frozenset()

#: **默认禁止、但可由配置显式开启**的动作。
#:
#: `双倍奖励按钮` 会额外消耗每日次数，默认不点（胜利结算只点「返回」）；
#: 但用户有时确实想领双倍，因此由 `config/runtime.json` 的
#: `claim_double_reward` 决定，见 :func:`resolve_forbidden_actions`。
OPTIONAL_CLICK_ACTIONS = frozenset({"双倍奖励按钮"})

#: 默认（未开启任何可选动作时）的禁止清单。
#:
#: 之所以要有禁令这层、而不是只靠调用方自觉不产生这些意图：
#: `config/regions.json` 曾把 `胜利按钮`/`失败按钮` 两个名字无害的区域标定在
#: 「双倍奖励」按钮上，一旦有人把区域表整体当作点击点表登记，就会在结算页误点。
#: 禁令与坐标表分离，可以拦住这类命名误导。
FORBIDDEN_CLICK_ACTIONS = ALWAYS_FORBIDDEN_CLICK_ACTIONS | OPTIONAL_CLICK_ACTIONS


def resolve_forbidden_actions(*, claim_double_reward: bool) -> frozenset[str]:
    """按配置算出本次运行实际生效的禁止清单。

    开启「领取双倍奖励」只放开双倍奖励这一项，`请离` 在任何配置下都仍然禁止——
    两者的危险性完全不同，不能因为放开一个就连带放开另一个。
    """
    if claim_double_reward:
        return ALWAYS_FORBIDDEN_CLICK_ACTIONS
    return FORBIDDEN_CLICK_ACTIONS


@dataclass(frozen=True)
class ActionIntent:
    """一次动作意图：描述"应该做什么"，由上层（WorkflowEngine 等）产生。

    `state` 与 `state_version` 合起来标识"产生该意图时"已确认的页面状态
    快照。`ActionExecutor` 执行前会用这两个字段与 `confirm_state` 记录的
    "当前已确认状态"比较，任一不一致都视为过期意图，直接丢弃不执行——
    这是"状态切换后旧动作立即失效"的核心机制。

    点击动作的目标坐标不在意图里携带，而是执行时从 `ActionExecutor`
    构造时传入的 `click_points`（`动作名 -> 客户区坐标`）中查找，避免
    坐标出现两处来源、彼此不一致的风险。拖动动作的起止坐标通常是动态
    计算出来的（例如棋盘格位置随决策变化），因此仍由 `drag_from`/
    `drag_to` 显式携带。
    """

    action: str
    kind: ActionKind
    state: str
    state_version: int
    confidence: float = 1.0
    reason: str = ""
    drag_from: tuple[int, int] | None = None
    drag_to: tuple[int, int] | None = None
    #: `ActionKind.CLICK_AT` 的目标坐标（客户区像素）。其余类型不使用。
    point: tuple[int, int] | None = None
    wait_seconds: float = 0.0


#: 动作日志最多保留多少条。
#:
#: 这是个**常驻**程序，无界增长的列表就是内存泄漏。实测跑 3000 帧后进程多出
#: 6353 个存活对象、850 KB 内存；按 150 毫秒一帧折算约 6.8 MB/小时，通宵挂机
#: 会累积到几十兆。更麻烦的是存活对象数一直涨，GC 每次都要多扫一遍，程序会
#: 越跑越慢。
#:
#: 日志条目持有 `ActionIntent` 的引用，因此这条上限同时挡住了两处增长——
#: 意图对象本身也跟着一起释放了。
#:
#: 取 200：生产代码只读最近一条（`runner` 取 `log[-1].detail` 说明这次为什么
#: 被拒），留两百条足够人工回看一段时间内发生了什么，也就几十 KB。
MAX_ACTION_LOG_ENTRIES = 200


@dataclass(frozen=True)
class ActionLogEntry:
    """一条动作日志：无论意图被拒绝还是真正执行，都会记录一条。"""

    timestamp: float
    intent: ActionIntent
    outcome: ActionOutcome
    detail: str = ""


def _default_is_window_foreground(hwnd: int) -> bool:
    """默认的前台窗口判断：比较 Win32 `GetForegroundWindow()` 与目标句柄。

    本模块顶部已 `from wechat_helper.window import ...`，而 `window.py`
    在模块级就会访问 `ctypes.windll`，所以导入 `actions` 模块本身早已
    要求运行环境是 Windows——这里把 `import ctypes` 放在函数体内部，
    单纯是因为这是本模块唯一用到 `ctypes` 的地方，没有必要在模块顶部
    额外引入一个只给这一个函数用的导入；不是为了延迟到"真正调用时"才
    满足 Windows 前提（单元测试始终注入假的 `is_window_foreground`，
    根本不会执行到这里）。
    """
    import ctypes

    return ctypes.windll.user32.GetForegroundWindow() == hwnd


def make_error_screenshot_hook(
    capture: Callable[[int], Image.Image],
    cache_dir: str | Path,
    max_error_screenshots: int,
) -> Callable[[ActionIntent, BaseException, int | None], None]:
    """构建一个默认的异常截图保存钩子，供 `ActionExecutor` 在动作执行异常时调用。

    钩子行为：

    - 若调用时 `hwnd` 为 `None`（例如窗口早已不存在），直接跳过，不产生文件；
    - 否则调用 `capture(hwnd)` 截取当前客户区画面，保存到
      `cache_dir/errors/<纳秒时间戳>_<动作名>.png`；
    - 每次保存后按修改时间清理最旧的文件，使 `errors` 目录下的文件数不
      超过 `max_error_screenshots`（对应 `config/runtime.json` 的
      `max_error_screenshots` 字段），避免异常截图无限膨胀占满磁盘。
    """
    directory = Path(cache_dir) / "errors"

    def hook(intent: ActionIntent, exc: BaseException, hwnd: int | None) -> None:
        if hwnd is None:
            return
        directory.mkdir(parents=True, exist_ok=True)
        filename = f"{time.time_ns()}_{intent.action}.png"
        image = capture(hwnd)
        image.save(directory / filename)

        existing = sorted(directory.glob("*.png"), key=lambda item: item.stat().st_mtime)
        overflow = len(existing) - max_error_screenshots
        for stale_path in existing[: max(0, overflow)]:
            stale_path.unlink(missing_ok=True)

    return hook



#: 未知页面只允许关英雄详情的战场空白处与用户授权的上边缘恢复点。
#: （值与 `team_workflow.ACTION_CLOSE_HERO_DETAIL` 相同，有测试钉着）。
#:
#: 使用者 2026-10-04 拍板：点了英雄准备变身之后详情面板认不出时，点空白处关掉它，
#: 而不是等 20 秒暂停、一局停死。放行它是安全的：那个点在两块棋盘中间的通道上，
#: 落在战斗页上什么都不会发生；而且引擎只在「刚点了英雄」之后、每局最多发一次。
#: 置信度门槛对它同样不适用（认不出的页面置信度就是 0）。别的门控照旧。
ACTION_UNKNOWN_EDGE_BLANK = "未知页边缘空白"
UNKNOWN_STATE_SAFE_ACTIONS = frozenset({"英雄详情空白处", ACTION_UNKNOWN_EDGE_BLANK})

class ActionExecutor:
    """动作执行器：唯一允许真正触发鼠标输入的组件，统一处理安全门控。

    构造参数里的窗口查找/前台判断/点击/拖动/等待函数与时钟均可注入，
    生产环境默认接入 `wechat_helper.window` 与 `time` 模块的真实实现，
    单元测试则注入假函数与假时钟（见 `tests/test_actions.py`）。
    """

    def __init__(
        self,
        *,
        controller: RuntimeController,
        click_points: dict[str, tuple[int, int]],
        window_titles: str | tuple[str, ...],
        find_window: Callable[[str], int | None] = find_window_by_title,
        is_window_foreground: Callable[[int], bool] | None = None,
        click: Callable[[int, int, int], None] = click_client_point,
        drag: Callable[[int, int, int, int, int], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        dry_run: bool = True,
        min_confidence: float,
        cooldown_seconds: float = 0.5,
        forbidden_actions: frozenset[str] = FORBIDDEN_CLICK_ACTIONS,
        save_error_screenshots: bool = False,
        on_error: Callable[[ActionIntent, BaseException, int | None], None] | None = None,
        cooldown_for_intent: Callable[[ActionIntent], float] | None = None,
    ) -> None:
        forbidden = forbidden_actions & click_points.keys()
        if forbidden:
            # 启动即失败，而不是等到结算页真的点下去才发现配置写错了。
            raise ValueError(
                f"禁止点击的动作不得登记坐标：{'、'.join(sorted(forbidden))}"
            )

        self._controller = controller
        self._click_points = dict(click_points)
        self._gate = ActionGate(self._click_points)
        self._window_titles = window_titles
        self._find_window = find_window
        self._is_window_foreground = is_window_foreground or _default_is_window_foreground
        self._click = click
        self._drag = drag
        self._sleep = sleep
        self._clock = clock
        self._dry_run = dry_run
        self._min_confidence = min_confidence
        self._cooldown_seconds = cooldown_seconds
        self._cooldown_for_intent = cooldown_for_intent
        self._forbidden_actions = forbidden_actions
        self._save_error_screenshots = save_error_screenshots
        self._on_error = on_error

        self._confirmed_state = UNKNOWN_STATE
        self._confirmed_version = -1
        self._last_action_time: dict[str, float] = {}
        # 用定长队列而不是列表：满了自动丢最旧的一条，不需要任何清理逻辑，
        # 也不可能忘记清理。
        self._log: deque[ActionLogEntry] = deque(maxlen=MAX_ACTION_LOG_ENTRIES)

    @classmethod
    def build(
        cls,
        controller: RuntimeController,
        click_points: dict[str, tuple[int, int]],
        *,
        runtime_config: RuntimeConfig | None = None,
        runtime_config_path: str | Path = DEFAULT_RUNTIME_CONFIG_PATH,
        capture: Callable[[int], Image.Image] = capture_client,
        **overrides: object,
    ) -> "ActionExecutor":
        """按 `config/runtime.json` 组装生产环境用的 `ActionExecutor`。

        `dry_run`、`window_titles`、`save_error_screenshots`、`min_confidence`
        （默认复用 `min_state_confidence`）均读取自 `RuntimeConfig`
        （`wechat_helper.config.load_runtime_config`）；
        若 `save_error_screenshots` 为真且调用方未显式传入 `on_error`，
        自动接入 `make_error_screenshot_hook` 构建的默认截图钩子。
        其余构造参数可通过 `**overrides` 覆盖（供测试注入假依赖）。
        """
        config = runtime_config if runtime_config is not None else load_runtime_config(runtime_config_path)
        effective_cooldown = overrides.get("cooldown_seconds", config.action_cooldown_seconds)
        params: dict[str, object] = dict(
            controller=controller,
            click_points=click_points,
            window_titles=config.window_titles,
            dry_run=config.dry_run,
            save_error_screenshots=config.save_error_screenshots,
            # 复用页面状态判定阈值作为动作置信度门槛的默认值，调用方仍可用
            # **overrides 显式覆盖（例如为某个动作单独设置更高的阈值）。
            min_confidence=config.min_state_confidence,
            forbidden_actions=resolve_forbidden_actions(
                claim_double_reward=config.claim_double_reward
            ),
            cooldown_seconds=config.action_cooldown_seconds,
            cooldown_for_intent=lambda intent: config.action_cooldown_for(
                intent.action, intent.state, default_seconds=effective_cooldown,
            ),
        )
        if config.save_error_screenshots and "on_error" not in overrides:
            params["on_error"] = make_error_screenshot_hook(
                capture, config.cache_dir, config.max_error_screenshots
            )
        params.update(overrides)
        return cls(**params)

    @property
    def log(self) -> tuple[ActionLogEntry, ...]:
        """完整的动作日志（含被拒绝的意图），按执行顺序排列。"""
        return tuple(self._log)

    @property
    def dry_run(self) -> bool:
        return self._dry_run

    def confirm_state(self, state: str, version: int) -> None:
        """记录"当前已确认"的页面状态及其版本号。

        应由上层每次页面状态确认发生变化时调用（版本号单调递增），
        `execute` 会用它判断传入的 `ActionIntent` 是否已经过期。
        """
        self._confirmed_state = state
        self._confirmed_version = version

    def update_click_points(self, click_points: dict[str, tuple[int, int]]) -> None:
        """替换点击坐标表。客户区尺寸变化时由装配层重算后传入。

        仍然经过与构造时相同的禁止动作校验——坐标来源变了，禁令不能跟着松。
        """
        forbidden = sorted(set(click_points) & self._forbidden_actions)
        if forbidden:
            raise ValueError(f"禁止自动点击的动作不得登记坐标：{'、'.join(forbidden)}")
        self._click_points = dict(click_points)

    def execute(self, intent: ActionIntent) -> ActionOutcome:
        """执行一次动作意图，返回执行结果；全过程绝不抛出异常。"""
        outcome, detail, hwnd = self._check_gates(intent)
        if outcome is not None:
            self._append_log(intent, outcome, detail)
            return outcome

        # 全部安全门控已通过：无论 dry_run、真实执行还是执行异常，都要记
        # 冷却时间戳，避免因演练/异常而被反复重试导致冷却机制失效。
        self._last_action_time[intent.action] = self._clock()

        # 拖动的真实合成实现要到 Task 8 才接入（`drag=None`）——在此之前一律
        # 视同 dry_run，只记录日志，不冒充"已执行"。
        drag_not_yet_implemented = intent.kind is ActionKind.DRAG and self._drag is None
        if intent.kind in (ActionKind.CLICK, ActionKind.CLICK_AT, ActionKind.DRAG) and (
            self._dry_run or drag_not_yet_implemented
        ):
            detail = (
                "拖动尚未接入真实合成实现，仅记录日志"
                if drag_not_yet_implemented and not self._dry_run
                else "dry_run 模式，未发送真实输入"
            )
            self._append_log(intent, ActionOutcome.DRY_RUN, detail)
            return ActionOutcome.DRY_RUN

        try:
            self._perform(intent, hwnd)
        except Exception as exc:  # noqa: BLE001 - 任何异常都必须转为暂停，不能让工作线程崩溃
            self._handle_exception(intent, exc, hwnd)
            return ActionOutcome.ERROR

        self._append_log(intent, ActionOutcome.EXECUTED, "")
        return ActionOutcome.EXECUTED

    def _check_gates(self, intent: ActionIntent) -> tuple[ActionOutcome | None, str, int | None]:
        """依次执行全部安全门控；返回 `(拦截结果或 None, 说明, 窗口句柄)`。

        `拦截结果` 为 `None` 表示全部通过，此时会一并返回已确认存在的
        窗口句柄，供 `_perform` 直接使用，避免重复查找窗口。
        """
        # 硬性禁令排在所有门控之前：它与运行状态、页面、置信度都无关，
        # 且要保证日志记下的是「禁止动作」这个真实原因。
        if intent.action in self._forbidden_actions:
            detail = f"动作「{intent.action}」属于禁止自动点击的按钮"
            return ActionOutcome.REJECTED_FORBIDDEN_ACTION, detail, None

        if self._controller.state is not RuntimeState.RUNNING:
            return ActionOutcome.REJECTED_NOT_RUNNING, "运行状态非 RUNNING，跳过动作", None

        保底放行 = intent.state == UNKNOWN_STATE and intent.action in UNKNOWN_STATE_SAFE_ACTIONS
        if intent.state == UNKNOWN_STATE and not 保底放行:
            return ActionOutcome.REJECTED_UNKNOWN_STATE, "页面状态未知，禁止点击", None

        if intent.state != self._confirmed_state or intent.state_version != self._confirmed_version:
            detail = (
                f"动作意图已过期（意图状态 {intent.state}@{intent.state_version}，"
                f"当前确认状态 {self._confirmed_state}@{self._confirmed_version}）"
            )
            return ActionOutcome.REJECTED_STALE_INTENT, detail, None

        if intent.kind is ActionKind.CLICK and not self._gate.can_click(intent.action):
            return ActionOutcome.REJECTED_UNREGISTERED_ACTION, f"动作「{intent.action}」未登记坐标", None

        if intent.confidence < self._min_confidence and not 保底放行:
            return ActionOutcome.REJECTED_LOW_CONFIDENCE, "置信度低于阈值", None

        last_time = self._last_action_time.get(intent.action)
        cooldown = self._cooldown_for_intent(intent) if self._cooldown_for_intent is not None else self._cooldown_seconds
        if last_time is not None and (self._clock() - last_time) < cooldown:
            return ActionOutcome.REJECTED_COOLDOWN, f"动作「{intent.action}」处于冷却期", None

        hwnd = self._find_window(self._window_titles)
        if hwnd is None:
            self._controller.pause("pause_game_window_not_found")
            return ActionOutcome.REJECTED_WINDOW_LOST_FOCUS, "找不到游戏窗口", None
        if not self._is_window_foreground(hwnd):
            self._controller.pause("pause_window_not_foreground")
            # 必须说清楚是谁占着焦点：只说「不在前台」时，使用者看着游戏就在
            # 眼前，很容易以为是误判。常见情形是从终端按启动热键，焦点还在终端。
            detail = f"游戏窗口不在前台，当前前台窗口是 {describe_foreground_window()}"
            return ActionOutcome.REJECTED_WINDOW_LOST_FOCUS, detail, None

        return None, "", hwnd

    def _perform(self, intent: ActionIntent, hwnd: int) -> None:
        """真正发送输入（点击/拖动）或等待；只在通过全部门控且非 dry_run 时调用。"""
        if intent.kind is ActionKind.CLICK:
            point = self._click_points[intent.action]  # 门控阶段已确认存在
            self._click(hwnd, point[0], point[1])
        elif intent.kind is ActionKind.CLICK_AT:
            if intent.point is None:
                raise ValueError(f"点击动作「{intent.action}」缺少坐标")
            self._click(hwnd, intent.point[0], intent.point[1])
        elif intent.kind is ActionKind.DRAG:
            if intent.drag_from is None or intent.drag_to is None:
                raise ValueError(f"拖动动作「{intent.action}」缺少起止坐标")
            # 走到这里说明 self._drag 一定不是 None——`execute` 已经把
            # "尚无真实拖动实现"的情形当作 DRY_RUN 提前返回了。
            assert self._drag is not None
            self._drag(hwnd, intent.drag_from[0], intent.drag_from[1], intent.drag_to[0], intent.drag_to[1])
        elif intent.kind is ActionKind.WAIT:
            self._sleep(intent.wait_seconds)
        else:  # pragma: no cover - ActionKind 为枚举，理论上不会到达
            raise ValueError(f"未知动作类型：{intent.kind}")

    def _handle_exception(self, intent: ActionIntent, exc: BaseException, hwnd: int | None) -> None:
        logger.warning("执行动作「%s」时发生异常：%s", intent.action, exc)
        if self._save_error_screenshots and self._on_error is not None:
            try:
                self._on_error(intent, exc, hwnd)
            except Exception as hook_exc:  # noqa: BLE001 - 截图钩子失败不应掩盖原始异常处理流程
                logger.warning("保存异常截图钩子执行失败：%s", hook_exc)
        self._controller.pause("pause_action_exception")
        self._append_log(intent, ActionOutcome.ERROR, str(exc))

    def _append_log(self, intent: ActionIntent, outcome: ActionOutcome, detail: str) -> None:
        self._log.append(ActionLogEntry(timestamp=self._clock(), intent=intent, outcome=outcome, detail=detail))

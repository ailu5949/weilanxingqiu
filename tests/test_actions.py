# -*- coding: utf-8 -*-
"""``wechat_helper.actions`` 的单元测试。

覆盖 :class:`~wechat_helper.actions.ActionExecutor` 作为“所有自动点击唯一
出口”的安全门控职责：

- 未知状态（UNKNOWN）不能点击；
- 状态切换后旧动作意图（携带过期的状态版本号）被丢弃；
- 同一动作在冷却期内不重复执行，冷却期过后可再次执行；
- 窗口找不到 / 不在前台时暂停运行并拒绝执行；
- ``dry_run=True`` 时绝不发送真实点击/拖动输入，只记录动作日志。

以及职责描述中提到但未在核心测试清单中列出的补充点：运行状态门控、
置信度门控、未注册动作门控、等待动作、拖动动作（含无真实拖动实现时的
占位日志）、执行异常处理与截图钩子、动作日志、以及 `ActionExecutor.build`
从 `RuntimeConfig` 读取 `dry_run`/`save_error_screenshots` 的组装逻辑。

所有测试均通过依赖注入使用假窗口函数、假时钟、假点击/拖动/等待函数，
绝不进行任何真实的鼠标点击或 `time.sleep`。
"""
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from wechat_helper.actions import (
    FORBIDDEN_CLICK_ACTIONS,
    resolve_forbidden_actions,
    ActionExecutor,
    ActionIntent,
    ActionKind,
    ActionOutcome,
    make_error_screenshot_hook,
)
from wechat_helper.config import RuntimeConfig, TeamMode
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.runtime import RuntimeController, RuntimeState


class _FakeClock:
    """可手动推进的假时钟，避免测试依赖真实系统时间或真实 sleep。"""

    def __init__(self, start: float = 0.0):
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, delta: float) -> None:
        self.value += delta


class _FakeWindow:
    """可控制“找不到窗口 / 非前台”场景的假窗口环境。"""

    def __init__(self, hwnd: int | None = 100, foreground: bool = True):
        self.hwnd = hwnd
        self.foreground = foreground
        self.find_calls: list[str] = []
        self.foreground_calls: list[int] = []

    def find_window(self, title: str) -> int | None:
        self.find_calls.append(title)
        return self.hwnd

    def is_foreground(self, hwnd: int) -> bool:
        self.foreground_calls.append(hwnd)
        return self.foreground


class _FakeClicker:
    """记录调用参数、绝不触发真实鼠标事件的假点击函数。"""

    def __init__(self):
        self.calls: list[tuple[int, int, int]] = []

    def __call__(self, hwnd: int, x: int, y: int) -> None:
        self.calls.append((hwnd, x, y))


class _FakeDragger:
    def __init__(self, raise_error: bool = False):
        self.calls: list[tuple[int, int, int, int, int]] = []
        self._raise_error = raise_error

    def __call__(self, hwnd: int, x1: int, y1: int, x2: int, y2: int) -> None:
        if self._raise_error:
            raise OSError("模拟拖动失败")
        self.calls.append((hwnd, x1, y1, x2, y2))


class _FakeSleeper:
    """记录调用参数、绝不真实阻塞的假等待函数。"""

    def __init__(self):
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def _build_executor(
    controller: RuntimeController,
    *,
    clock: _FakeClock | None = None,
    window: _FakeWindow | None = None,
    clicker=None,
    dragger=None,
    sleeper: _FakeSleeper | None = None,
    dry_run: bool = False,
    cooldown_seconds: float = 1.0,
    min_confidence: float = 0.5,
    click_points: dict | None = None,
    **overrides,
) -> tuple[ActionExecutor, dict]:
    """按约定的假依赖组装 ActionExecutor，返回 (executor, 依赖字典) 便于断言。"""
    clock = clock or _FakeClock()
    window = window or _FakeWindow()
    clicker = clicker if clicker is not None else _FakeClicker()
    sleeper = sleeper or _FakeSleeper()
    executor = ActionExecutor(
        controller=controller,
        click_points=click_points if click_points is not None else {"confirm_button": (10, 20)},
        window_titles="永远的蔚蓝星球",
        find_window=window.find_window,
        is_window_foreground=window.is_foreground,
        click=clicker,
        drag=dragger,
        sleep=sleeper,
        clock=clock,
        dry_run=dry_run,
        min_confidence=min_confidence,
        cooldown_seconds=cooldown_seconds,
        **overrides,
    )
    return executor, {"clock": clock, "window": window, "clicker": clicker, "sleeper": sleeper}


def _running_controller() -> RuntimeController:
    controller = RuntimeController()
    controller.start()
    return controller


def _click_intent(*, action: str = "confirm_button", state: str = "MAIN_CITY", version: int = 1, confidence: float = 0.99) -> ActionIntent:
    return ActionIntent(
        action=action, kind=ActionKind.CLICK, state=state, state_version=version, confidence=confidence,
    )


class UnknownStateRejectionTests(unittest.TestCase):
    def test_unknown_state_intent_is_rejected_without_clicking(self):
        controller = _running_controller()
        executor, env = _build_executor(controller)
        executor.confirm_state(UNKNOWN_STATE, version=1)

        outcome = executor.execute(_click_intent(state=UNKNOWN_STATE, version=1))

        self.assertEqual(outcome, ActionOutcome.REJECTED_UNKNOWN_STATE)
        self.assertEqual(env["clicker"].calls, [])


class StaleIntentTests(unittest.TestCase):
    def test_state_change_discards_stale_action_intent(self):
        controller = _running_controller()
        executor, env = _build_executor(controller)
        executor.confirm_state("MAIN_CITY", version=1)
        stale_intent = _click_intent(state="MAIN_CITY", version=1)

        # 状态在动作真正执行前已经切换到新版本（例如画面已跳转到下一页）。
        executor.confirm_state("BATTLE", version=2)
        outcome = executor.execute(stale_intent)

        self.assertEqual(outcome, ActionOutcome.REJECTED_STALE_INTENT)
        self.assertEqual(env["clicker"].calls, [])

    def test_matching_state_and_version_executes_normally(self):
        controller = _running_controller()
        executor, env = _build_executor(controller)
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.EXECUTED)
        self.assertEqual(env["clicker"].calls, [(100, 10, 20)])


class CooldownTests(unittest.TestCase):
    def test_same_action_within_cooldown_is_not_repeated(self):
        controller = _running_controller()
        clock = _FakeClock(start=0.0)
        executor, env = _build_executor(controller, clock=clock, cooldown_seconds=1.0)
        executor.confirm_state("MAIN_CITY", version=1)
        intent = _click_intent(state="MAIN_CITY", version=1)

        first_outcome = executor.execute(intent)
        clock.advance(0.3)  # 仍在冷却期内
        second_outcome = executor.execute(intent)

        self.assertEqual(first_outcome, ActionOutcome.EXECUTED)
        self.assertEqual(second_outcome, ActionOutcome.REJECTED_COOLDOWN)
        self.assertEqual(env["clicker"].calls, [(100, 10, 20)])

    def test_action_repeats_once_cooldown_elapses(self):
        controller = _running_controller()
        clock = _FakeClock(start=0.0)
        executor, env = _build_executor(controller, clock=clock, cooldown_seconds=1.0)
        executor.confirm_state("MAIN_CITY", version=1)
        intent = _click_intent(state="MAIN_CITY", version=1)

        executor.execute(intent)
        clock.advance(1.5)  # 超过冷却时长
        third_outcome = executor.execute(intent)

        self.assertEqual(third_outcome, ActionOutcome.EXECUTED)
        self.assertEqual(len(env["clicker"].calls), 2)


class WindowFocusTests(unittest.TestCase):
    def test_window_not_found_pauses_and_rejects(self):
        controller = _running_controller()
        window = _FakeWindow(hwnd=None)
        executor, env = _build_executor(controller, window=window)
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(env["clicker"].calls, [])

    def test_window_not_foreground_pauses_and_rejects(self):
        controller = _running_controller()
        window = _FakeWindow(hwnd=100, foreground=False)
        executor, env = _build_executor(controller, window=window)
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(env["clicker"].calls, [])


class DryRunTests(unittest.TestCase):
    def test_dry_run_does_not_send_real_click(self):
        controller = _running_controller()
        executor, env = _build_executor(controller, dry_run=True)
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.DRY_RUN)
        self.assertEqual(env["clicker"].calls, [])
        self.assertEqual(len(executor.log), 1)
        self.assertEqual(executor.log[0].outcome, ActionOutcome.DRY_RUN)


class NotRunningTests(unittest.TestCase):
    def test_stopped_controller_rejects_without_touching_window(self):
        controller = RuntimeController()  # 未 start()，默认 STOPPED
        executor, env = _build_executor(controller)
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.REJECTED_NOT_RUNNING)
        self.assertEqual(env["window"].find_calls, [])
        self.assertEqual(env["clicker"].calls, [])

    def test_paused_controller_also_rejects(self):
        controller = _running_controller()
        controller.pause("pause_unknown_state")
        executor, env = _build_executor(controller)
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.REJECTED_NOT_RUNNING)
        self.assertEqual(env["clicker"].calls, [])


class ConfidenceTests(unittest.TestCase):
    def test_low_confidence_is_rejected(self):
        controller = _running_controller()
        executor, env = _build_executor(controller, min_confidence=0.9)
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1, confidence=0.5))

        self.assertEqual(outcome, ActionOutcome.REJECTED_LOW_CONFIDENCE)
        self.assertEqual(env["clicker"].calls, [])


class UnregisteredActionTests(unittest.TestCase):
    def test_click_action_without_registered_point_is_rejected(self):
        controller = _running_controller()
        executor, env = _build_executor(controller, click_points={})
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.REJECTED_UNREGISTERED_ACTION)
        self.assertEqual(env["clicker"].calls, [])


class OptionalDoubleRewardTests(unittest.TestCase):
    """「双倍奖励」是**可配置**的禁令，不是永久禁令。

    默认关闭（胜利结算只点返回），但用户有时确实想领双倍，因此由
    `config/runtime.json` 的 `claim_double_reward` 决定。与之相对，
    「请离」会把队友踢出队伍，任何配置下都不允许点。
    """

    def test_double_reward_is_forbidden_by_default(self):
        self.assertIn("双倍奖励按钮", resolve_forbidden_actions(claim_double_reward=False))

    def test_double_reward_is_allowed_when_switched_on(self):
        self.assertNotIn("双倍奖励按钮", resolve_forbidden_actions(claim_double_reward=True))

    def test_kick_is_allowed_for_not_ready_teammate_feature(self):
        """队友不准备就请离是使用者要的功能，任何配置下都不在禁令里。"""
        self.assertNotIn("请离按钮", resolve_forbidden_actions(claim_double_reward=True))
        self.assertNotIn("请离按钮", resolve_forbidden_actions(claim_double_reward=False))

    def test_executor_accepts_double_reward_click_point_when_allowed(self):
        controller = _running_controller()
        clicks: list = []

        executor = ActionExecutor(
            controller=controller,
            click_points={"双倍奖励按钮": (10, 20)},
            forbidden_actions=resolve_forbidden_actions(claim_double_reward=True),
            window_titles="永远的蔚蓝星球",
            find_window=lambda title: 100,
            is_window_foreground=lambda hwnd: True,
            click=lambda hwnd, x, y: clicks.append((x, y)),
            dry_run=False,
            min_confidence=0.5,
        )
        executor.confirm_state("VICTORY_RESULT", version=1)

        outcome = executor.execute(
            _click_intent(action="双倍奖励按钮", state="VICTORY_RESULT", version=1)
        )

        self.assertEqual(outcome, ActionOutcome.EXECUTED)
        self.assertEqual(clicks, [(10, 20)])


class ForbiddenActionTests(unittest.TestCase):
    """绝对禁止点击的按钮：即便所有门控都放行，也必须被拦下。

    「请离」会把队友踢出队伍，「双倍奖励」会额外消耗次数——两者都不属于
    自动流程，且都曾因区域配置命名误导而险些成为可点击目标（`胜利按钮`
    实际指向双倍奖励），因此在执行器层面做成硬性禁令，而不是依赖调用方
    自觉不产生这些意图。
    """

    def test_forbidden_action_is_rejected_before_any_other_gate(self):
        """禁令必须排在最前：拒绝原因是「禁止动作」而非「未登记坐标」。"""
        for action in sorted(FORBIDDEN_CLICK_ACTIONS):
            with self.subTest(action=action):
                controller = _running_controller()
                executor, env = _build_executor(controller)
                executor.confirm_state("VICTORY_RESULT", version=1)

                outcome = executor.execute(
                    _click_intent(action=action, state="VICTORY_RESULT", version=1)
                )

                self.assertEqual(outcome, ActionOutcome.REJECTED_FORBIDDEN_ACTION)
                self.assertEqual(env["clicker"].calls, [])

    def test_forbidden_action_rejection_is_recorded_in_log(self):
        controller = _running_controller()
        executor, _env = _build_executor(controller)
        executor.confirm_state("TEAM_READY", version=1)

        executor.execute(_click_intent(action="双倍奖励按钮", state="TEAM_READY", version=1))

        entry = executor.log[-1]
        self.assertEqual(entry.outcome, ActionOutcome.REJECTED_FORBIDDEN_ACTION)
        self.assertIn("双倍奖励按钮", entry.detail)

    def test_registering_forbidden_action_as_click_point_raises(self):
        controller = _running_controller()

        with self.assertRaises(ValueError) as ctx:
            _build_executor(controller, click_points={"双倍奖励按钮": (10, 20)})

        self.assertIn("双倍奖励按钮", str(ctx.exception))

    def test_normal_actions_are_unaffected(self):
        controller = _running_controller()
        executor, env = _build_executor(controller, click_points={"返回按钮": (10, 20)})
        executor.confirm_state("VICTORY_RESULT", version=1)

        outcome = executor.execute(
            _click_intent(action="返回按钮", state="VICTORY_RESULT", version=1)
        )

        self.assertEqual(outcome, ActionOutcome.EXECUTED)
        self.assertEqual(env["clicker"].calls, [(100, 10, 20)])


class WaitActionTests(unittest.TestCase):
    def test_wait_action_invokes_injected_sleep_not_click(self):
        controller = _running_controller()
        executor, env = _build_executor(controller)
        executor.confirm_state("MAIN_CITY", version=1)
        intent = ActionIntent(
            action="wait_for_animation",
            kind=ActionKind.WAIT,
            state="MAIN_CITY",
            state_version=1,
            confidence=0.99,
            wait_seconds=0.4,
        )  # WAIT 不是按钮，无需在 click_points 中注册。

        outcome = executor.execute(intent)

        self.assertEqual(outcome, ActionOutcome.EXECUTED)
        self.assertEqual(env["sleeper"].calls, [0.4])
        self.assertEqual(env["clicker"].calls, [])


class DragActionTests(unittest.TestCase):
    def test_drag_action_invokes_injected_drag_function(self):
        controller = _running_controller()
        dragger = _FakeDragger()
        executor, env = _build_executor(controller, dragger=dragger)
        executor.confirm_state("MAIN_CITY", version=1)
        intent = ActionIntent(
            action="place_hero",
            kind=ActionKind.DRAG,
            state="MAIN_CITY",
            state_version=1,
            confidence=0.99,
            drag_from=(10, 10),
            drag_to=(50, 50),
        )

        outcome = executor.execute(intent)

        self.assertEqual(outcome, ActionOutcome.EXECUTED)
        self.assertEqual(dragger.calls, [(100, 10, 10, 50, 50)])

    def test_drag_action_without_drag_function_logs_only(self):
        controller = _running_controller()
        executor, env = _build_executor(controller, dragger=None)
        executor.confirm_state("MAIN_CITY", version=1)
        intent = ActionIntent(
            action="place_hero",
            kind=ActionKind.DRAG,
            state="MAIN_CITY",
            state_version=1,
            confidence=0.99,
            drag_from=(10, 10),
            drag_to=(50, 50),
        )

        outcome = executor.execute(intent)

        # 尚无真实拖动合成实现（Task 8 之前）：视同 dry_run，只记录日志。
        self.assertEqual(outcome, ActionOutcome.DRY_RUN)
        self.assertEqual(env["clicker"].calls, [])

    def test_dry_run_drag_does_not_invoke_drag_function(self):
        controller = _running_controller()
        dragger = _FakeDragger()
        executor, env = _build_executor(controller, dragger=dragger, dry_run=True)
        executor.confirm_state("MAIN_CITY", version=1)
        intent = ActionIntent(
            action="place_hero",
            kind=ActionKind.DRAG,
            state="MAIN_CITY",
            state_version=1,
            confidence=0.99,
            drag_from=(10, 10),
            drag_to=(50, 50),
        )

        outcome = executor.execute(intent)

        self.assertEqual(outcome, ActionOutcome.DRY_RUN)
        self.assertEqual(dragger.calls, [])


class ExceptionHandlingTests(unittest.TestCase):
    def test_click_exception_pauses_and_invokes_error_hook(self):
        controller = _running_controller()

        def failing_click(hwnd, x, y):
            raise OSError("模拟点击失败")

        error_calls = []

        def on_error(intent, exc, hwnd):
            error_calls.append((intent.action, str(exc), hwnd))

        executor, env = _build_executor(
            controller, clicker=failing_click, save_error_screenshots=True, on_error=on_error,
        )
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.ERROR)
        self.assertEqual(controller.state, RuntimeState.PAUSED)
        self.assertEqual(len(error_calls), 1)
        self.assertEqual(error_calls[0][0], "confirm_button")

    def test_error_hook_not_invoked_when_save_error_screenshots_disabled(self):
        controller = _running_controller()

        def failing_click(hwnd, x, y):
            raise OSError("模拟点击失败")

        error_calls = []

        executor, env = _build_executor(
            controller,
            clicker=failing_click,
            save_error_screenshots=False,
            on_error=lambda intent, exc, hwnd: error_calls.append(1),
        )
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.ERROR)
        self.assertEqual(error_calls, [])


class MinConfidenceRequiredTests(unittest.TestCase):
    """`min_confidence` 是全局强制的安全约束，不允许"不传参 = 不校验置信度"。

    直接构造 `ActionExecutor`（不经过 `ActionExecutor.build`）时必须显式
    传入 `min_confidence`；省略它应当立刻报错，而不是静默退化为 0.0
    （即"任意低置信度都放行"）。
    """

    def test_constructing_without_min_confidence_raises_instead_of_silently_permissive(self):
        controller = _running_controller()
        window = _FakeWindow()
        clicker = _FakeClicker()

        with self.assertRaises(TypeError):
            ActionExecutor(
                controller=controller,
                click_points={"confirm_button": (10, 20)},
                window_titles="永远的蔚蓝星球",
                find_window=window.find_window,
                is_window_foreground=window.is_foreground,
                click=clicker,
                # 故意不传 min_confidence。
            )


class ActionLogTests(unittest.TestCase):
    def test_log_records_every_attempt_including_rejections(self):
        controller = _running_controller()
        executor, env = _build_executor(controller)
        executor.confirm_state(UNKNOWN_STATE, version=0)
        executor.execute(_click_intent(state=UNKNOWN_STATE, version=0))

        executor.confirm_state("MAIN_CITY", version=1)
        executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(len(executor.log), 2)
        self.assertEqual(executor.log[0].outcome, ActionOutcome.REJECTED_UNKNOWN_STATE)
        self.assertEqual(executor.log[1].outcome, ActionOutcome.EXECUTED)


class BuildFactoryTests(unittest.TestCase):
    def test_build_reads_dry_run_and_window_titles_from_runtime_config(self):
        controller = _running_controller()
        # 从真实配置派生，只改本用例关心的字段——手抄一份字段清单已经三次
        # 因新增配置项而让无关用例失败，报的还是「缺少必填字段」。
        import dataclasses

        from wechat_helper.config import load_runtime_config

        runtime_config = dataclasses.replace(
            load_runtime_config(),
            window_titles="永远的蔚蓝星球",
            dry_run=True,
            max_error_screenshots=10,
            min_state_confidence=0.88,
        )
        window = _FakeWindow()
        clicker = _FakeClicker()
        executor = ActionExecutor.build(
            controller,
            {"confirm_button": (10, 20)},
            runtime_config=runtime_config,
            find_window=window.find_window,
            is_window_foreground=window.is_foreground,
            click=clicker,
            clock=_FakeClock(),
        )
        executor.confirm_state("MAIN_CITY", version=1)

        outcome = executor.execute(_click_intent(state="MAIN_CITY", version=1))

        self.assertEqual(outcome, ActionOutcome.DRY_RUN)  # runtime_config.dry_run = True
        self.assertEqual(clicker.calls, [])
        self.assertEqual(window.find_calls, ["永远的蔚蓝星球"])


class ErrorScreenshotHookTests(unittest.TestCase):
    def test_hook_saves_screenshot_and_prunes_old_files_beyond_max(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            captures = {"count": 0}

            def fake_capture(hwnd: int) -> Image.Image:
                captures["count"] += 1
                return Image.new("RGB", (4, 4), color=(255, 0, 0))

            hook = make_error_screenshot_hook(fake_capture, cache_dir, max_error_screenshots=2)
            intent = _click_intent()

            hook(intent, RuntimeError("boom"), 100)
            hook(intent, RuntimeError("boom"), 100)
            hook(intent, RuntimeError("boom"), 100)

            saved = list((cache_dir / "errors").glob("*.png"))
            self.assertEqual(len(saved), 2)  # 超过 max_error_screenshots 的旧文件已被清理
            self.assertEqual(captures["count"], 3)

    def test_hook_without_hwnd_does_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            hook = make_error_screenshot_hook(
                lambda hwnd: Image.new("RGB", (2, 2)), cache_dir, max_error_screenshots=5
            )
            intent = _click_intent()

            hook(intent, RuntimeError("boom"), None)

            self.assertFalse((cache_dir / "errors").exists())


if __name__ == "__main__":
    unittest.main()


class ActionLogIsBoundedTests(unittest.TestCase):
    """动作日志必须有上限——常驻程序里无界增长就是内存泄漏。

    实测：跑 3000 帧后进程多出 6353 个存活对象、850 KB 内存，两处增长点
    （`team_workflow._make_intent` 与 `actions` 的日志追加）其实是同一个根因——
    日志条目持有 `ActionIntent` 的引用，日志不清理，意图对象也就永远不释放。

    按 150 毫秒一帧折算约 6.8 MB/小时，通宵挂机会累积到几十兆；更麻烦的是存活
    对象数一直涨，GC 每次都要多扫一遍，程序会越跑越慢。

    生产代码只读最近一条（`runner` 取 `log[-1].detail`），保留全部历史没有用处。
    """

    def _executor(self, **overrides):
        params = dict(
            controller=_running_controller(),
            click_points={"主城合作模式入口": (10, 20)},
            window_titles="永远的蔚蓝星球",
            find_window=lambda title: 1,
            is_window_foreground=lambda hwnd: True,
            click=lambda hwnd, x, y: None,
            dry_run=True,
            min_confidence=0.5,
            cooldown_seconds=0.0,
        )
        params.update(overrides)
        return ActionExecutor(**params)

    def test_log_stops_growing_past_the_cap(self):
        from wechat_helper.actions import MAX_ACTION_LOG_ENTRIES

        executor = self._executor()
        executor.confirm_state("MAIN_CITY", 1)

        for _ in range(MAX_ACTION_LOG_ENTRIES + 500):
            executor.execute(
                ActionIntent(
                    action="主城合作模式入口",
                    kind=ActionKind.CLICK,
                    state="MAIN_CITY",
                    state_version=1,
                    confidence=0.9,
                )
            )

        self.assertEqual(len(executor.log), MAX_ACTION_LOG_ENTRIES)

    def test_the_most_recent_entry_is_kept(self):
        """裁掉的必须是旧的——`runner` 靠 `log[-1]` 说明这次为什么被拒。"""
        from wechat_helper.actions import MAX_ACTION_LOG_ENTRIES

        executor = self._executor()
        executor.confirm_state("MAIN_CITY", 1)
        for _ in range(MAX_ACTION_LOG_ENTRIES + 10):
            executor.execute(
                ActionIntent(
                    action="主城合作模式入口",
                    kind=ActionKind.CLICK,
                    state="MAIN_CITY",
                    state_version=1,
                    confidence=0.9,
                )
            )

        # 换一个会被拒的意图，它必须出现在末尾
        executor.execute(
            ActionIntent(
                action="没登记坐标的动作",
                kind=ActionKind.CLICK,
                state="MAIN_CITY",
                state_version=1,
                confidence=0.9,
            )
        )

        self.assertEqual(executor.log[-1].intent.action, "没登记坐标的动作")

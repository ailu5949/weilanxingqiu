# -*- coding: utf-8 -*-
"""主循环装配：把 controller 装成一个可以反复调 `run_once()` 的 `CaptureLoopStep`。

**为什么单独成一个模块：** 控制台入口（`app.run_resident`）与配置界面都要跑
同一套主循环。装配逻辑留在 `run_resident()` 里的话，界面势必抄一份，于是就有
两份会各自漂移的装配。漂移的表现是「界面里能跑、命令行里不能」——两边看起来
都在跑同一个程序，差异藏在装配细节里，极难查。

本模块**不含**热键、消息循环与线程：那些各入口不同（控制台用 Win32 消息循环，
界面用 Qt 事件循环），也确实依赖 Windows、不适合单测。
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import time

from wechat_helper.actions import ActionOutcome
from wechat_helper.capture_loop import CaptureLoopStep
from wechat_helper.config import RuntimeConfig, load_runtime_config
from wechat_helper.log_detail import set_verbose
from wechat_helper.runner import AutomationRunner
from wechat_helper.runtime import RuntimeController
from wechat_helper.frame_profile import PROFILE_916
from wechat_helper.window import (
    ForegroundKeeper,
    capture_client,
    describe_capture_environment,
    find_window_by_title,
    set_client_insets,
    set_frame_profile,
)

#: 表示「确实发出了输入或通过了全部门控」的结果——只有这类才需要等界面稳定。
#:
#: 放在这里而不是各入口自己留一份：控制台的 worker 与界面的工作线程都靠它决定
#: 点完要不要等，两份判定必然漂移。演练模式（DRY_RUN）也算，因为演练的意义就是
#: 预演真实运行，节奏不同就预演不准。
EXECUTED_OUTCOMES = frozenset({ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN})

logger = logging.getLogger(__name__)

#: 多久看一次窗口比例（秒）。
ASPECT_CHECK_SECONDS = 20.0


def normalize_window(hwnd: int, target: tuple[int, int]) -> None:
    """把游戏窗口调整到配置的客户区尺寸，并**回读实际结果**记入日志。

    微信小程序窗口每次启动大小都不同（实测 598×1116 ~ 603×1125），但宽高比
    恒定。相对坐标本就不受尺寸影响，归一化只是让模板匹配工作在与取材相同的
    尺度上，顺便把「尺寸」这个变量从排查里消掉。

    **绝不假设设置成功**：窗口可能有最小尺寸、可能强制保持宽高比、也可能被
    DPI 缩放改写。因此调整后立刻回读，实际值与目标不符时如实告警——否则
    「已调整」这条日志会掩盖真正的问题。调整失败也只告警不中断：尺寸不是
    运行的必要条件，相对坐标本来就能应付。
    """
    from wechat_helper.window import resize_client

    try:
        actual = resize_client(hwnd, target[0], target[1])
    except OSError as exc:
        logging.warning("调整窗口尺寸失败（不影响继续运行）：%s", exc)
        return

    if tuple(actual) == tuple(target):
        logging.info("已把游戏窗口调整到 %sx%s", actual[0], actual[1])
        return
    logging.warning(
        "窗口尺寸调整未完全生效：目标 %sx%s，实际 %sx%s。"
        "该窗口可能有最小尺寸限制或强制保持宽高比——相对坐标不受影响，"
        "但若比例也变了，模板匹配可能变差",
        target[0], target[1], actual[0], actual[1],
    )


@dataclass(frozen=True)
class AssembledLoop:
    """装配结果。

    `runner` 与 `config` 一并交出来是因为调用方还要用它们——控制台要打组队路线
    与 dry_run 告警，界面要显示今日局数、演练模式标签与当前角色。
    """

    step: CaptureLoopStep
    runner: AutomationRunner
    config: RuntimeConfig


def build_capture_step(controller: RuntimeController) -> AssembledLoop:
    """装配主循环的一帧。

    配置或素材有问题时照 `load_runtime_config` / `AutomationRunner.build` 抛出
    异常（`ConfigError` 等），由调用方决定怎么报——控制台要退出，界面要显示在
    页面上并保持窗口可用。
    """
    runner = AutomationRunner.build(controller)
    runtime_config = load_runtime_config()
    # **日志开关只在这一处拨。** 两个入口（控制台、配置界面）各拨一次的话，迟早
    # 出现「界面里安静、命令行里刷屏」——而那种不一致查起来毫无头绪。
    set_verbose(runtime_config.verbose_log)
    # **客户区内边距也只在这一处拨**，与上面那个日志开关同一条理由。它管的是
    # 「模拟器自己那圈壳要裁掉多少」，而截图、点击、拖动三条路全都经过
    # `window.get_client_bounds`——设在这里就不可能有哪一条漏掉。
    set_client_insets(runtime_config.client_insets)
    # **画面规格同理只在这一处拨**：截图补边与点击减边都在 `window` 里按它算。
    set_frame_profile(runtime_config.frame_profile)
    九比十六 = runtime_config.frame_profile == PROFILE_916

    size_checked = False
    inset_probed = False
    foreground_keeper = ForegroundKeeper()

    def _probe_inset(hwnd) -> bool:
        """首帧量一次模拟器那圈壳，量到就当场装上。返回**是否装上了**。

        只在「这个窗口没配内边距」时做——配了就以配置为准，自动量出来的东西
        绝不覆盖人手填的数。判据与采信条件见 `chrome_inset`：几何与像素两条
        独立判据都成立才用，对不上就不裁、由 `check_client_size` 照旧告警。
        """
        from wechat_helper.chrome_inset import measure_top_chrome
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE
        from wechat_helper.window import get_window_title, inset_for_title

        title = get_window_title(hwnd)
        if not title or inset_for_title(title) != (0, 0, 0, 0):
            return False
        if 九比十六:
            return _probe_app_shell(hwnd, title)
        with capture_client(hwnd, apply_insets=False) as raw:
            measured = measure_top_chrome(raw, REFERENCE_CLIENT_SIZE)
        if measured.inset is None:
            logger.debug("没有自动裁边：%s", measured.reason)
            return False
        set_client_insets({**runtime_config.client_insets, title: measured.inset})
        # **走结果通道**：它解释的是「从这一帧起，画面被裁掉了一条」——那是
        # 会影响每一次点击的事。顺便把该固化进配置的那一行印出来，免得每次
        # 启动都重量一遍（量不出来的那一天，人才知道原来该填什么）。
        logger.info(
            "自动裁掉了窗口「%s」顶部的壳：%s。"
            '固化进 config/runtime.json 的写法："client_inset": { "%s": %s }',
            title, measured.reason, title, list(measured.inset),
        )
        return True

    def _probe_app_shell(hwnd, title: str) -> bool:
        """9:16 应用窗口：量那个软件自己的壳（顶栏 + 右侧工具栏），量到就装上。

        **每次启动都量，不写死**：顶栏 40、工具栏约 45 像素是一台电脑上的数，屏幕缩放
        不同就跟着变。量不出来（软件换了样子）也照样跑，只是不裁——补边仍然做，
        日志说清楚，人看 `--window` 的自检图就知道裁对没有。
        """
        from wechat_helper.frame_profile import measure_app_shell

        with capture_client(hwnd, apply_insets=False) as raw:
            inset = measure_app_shell(raw)
        if inset is None:
            logger.warning(
                "画面规格是 9:16，但没量出窗口「%s」的顶栏／工具栏，这一次不裁边；"
                "画面不对的话跑一下 `--window` 看自检图", title,
            )
            return False
        set_client_insets({**runtime_config.client_insets, title: inset})
        logger.info(
            "9:16 应用窗口：裁掉了窗口「%s」的壳 [左, 上, 右, 下] = %s，"
            "并在上方补白边回到标准比例", title, list(inset),
        )
        return True

    def _first_frame_check(frame) -> None:
        """首帧自检客户区尺寸——尺寸不符会让所有相对坐标整体偏移。"""
        nonlocal size_checked
        if not size_checked:
            runner.check_client_size(frame.size)
            size_checked = True

    aspect_checked_at = [-1e9]

    def _keep_aspect(hwnd) -> None:
        """窗口比例歪了就拉回来（2.10.47）。**只管小程序窗口**：9:16 应用窗口与模拟器
        的壳不是游戏区，按它们的客户区去调会把窗口硬拉变形。每 `ASPECT_CHECK_SECONDS`
        秒看一次，调整失败只告警不中断。"""
        if not runtime_config.auto_fix_window_aspect or 九比十六 or runtime_config.normalize_window_size:
            return
        now = time.monotonic()
        if now - aspect_checked_at[0] < ASPECT_CHECK_SECONDS:
            return
        aspect_checked_at[0] = now
        from wechat_helper.window import fit_client_aspect, get_client_bounds, get_window_title, inset_for_title

        try:
            title = get_window_title(hwnd)
            if not title or inset_for_title(title) != (0, 0, 0, 0):
                return
            _b = get_client_bounds(hwnd)
            before = (_b.width, _b.height)
            actual = fit_client_aspect(hwnd)
        except Exception as exc:  # noqa: BLE001 —— 调窗口失败不能拖垮主循环
            logger.warning("自动校正窗口比例失败（不影响继续运行）：%s", exc)
            return
        if actual is not None:
            logger.info(
                "游戏窗口宽高比偏离标准，已自动校正：%sx%s → %sx%s（比例 %.4f，标准 0.5358）",
                before[0], before[1], actual[0], actual[1], actual[0] / actual[1],
            )

    def _capture(hwnd):
        nonlocal inset_probed
        # 9:16 应用窗口**不调窗口大小**：调成 598x1116 的客户区等于把那个软件的窗口
        # 硬拉成小程序的比例，壳与游戏区一起变形。
        if not size_checked and runtime_config.normalize_window_size and not 九比十六:
            normalize_window(hwnd, runtime_config.client_size)
        _keep_aspect(hwnd)
        if not inset_probed:
            # 量壳要在首帧自检**之前**，否则第一帧报的是没裁的尺寸，
            # 而那条告警恰恰是「比例不对」——自己把自己修好了还在喊。
            inset_probed = True
            _probe_inset(hwnd)
        # `capture_client` 是上下文管理器；这里取出图像交给 CaptureLoopStep，
        # 由它在用完后关闭（见其 `finally` 分支）。
        with capture_client(hwnd) as frame:
            return frame.copy()

    step = CaptureLoopStep(
        controller=controller,
        find_window=find_window_by_title,
        capture=_capture,
        tick=runner.tick,
        ensure_foreground=foreground_keeper.ensure,
        window_titles=runtime_config.window_titles,
        focus_game_window=runtime_config.focus_game_window,
        on_frame=_first_frame_check,
        window_diagnostic=describe_capture_environment,
    )
    return AssembledLoop(step=step, runner=runner, config=runtime_config)

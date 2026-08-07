# -*- coding: utf-8 -*-
"""主循环的一帧：找窗口 → 切前台 → 截图 → 交给 `AutomationRunner.tick`。

这段逻辑原先内联在 `app.py` 的 worker 闭包里，完全没有测试覆盖——而它承载着
一条**坏了也不报错**的性质：

    **不是 RUNNING 就什么都不做。**

真要退化成暂停期间继续抓帧，程序照样跑、日志照样安静，只是白白占着 CPU、
不断产生缓存文件，还会反复把游戏窗口抢到前台（使用者正在做别的事时尤其烦人）。
抽成一个可注入依赖的小类，就是为了让这条性质有测试守着。

`app.py` 仍然负责热键、消息循环与线程——那些确实依赖 Windows，不适合单测。
"""
from __future__ import annotations

from typing import Callable
import logging

from PIL import Image

from wechat_helper.runtime import RuntimeController, RuntimeState

logger = logging.getLogger(__name__)


class CaptureLoopStep:
    """执行主循环的一帧。依赖全部以可调用对象注入，便于无 Windows 环境测试。"""

    def __init__(
        self,
        *,
        controller: RuntimeController,
        find_window: Callable[[str], int | None],
        capture: Callable[[int], Image.Image],
        tick: Callable[[Image.Image, float], object],
        ensure_foreground: Callable[[int], bool],
        window_title: str,
        focus_game_window: bool,
        on_frame: Callable[[Image.Image], None] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._controller = controller
        self._find_window = find_window
        self._capture = capture
        self._tick = tick
        self._ensure_foreground = ensure_foreground
        self._window_title = window_title
        self._focus_game_window = focus_game_window
        #: 首帧自检等一次性钩子；由装配层提供，本类不关心它做什么。
        self._on_frame = on_frame
        #: 这一段截图故障说过了没有。**每帧刷一行的话，人回来看到的是几千行
        #: 同样的话，真正的线索被冲掉**；而闩不复位的话，第二段故障就彻底静默了。
        self._capture_warned = False
        import time

        self._clock = clock or (lambda: time.monotonic() * 1000.0)

    def run_once(self) -> object | None:
        """跑一帧，返回 `tick` 的结果；非 RUNNING 时**什么都不做**并返回 ``None``。

        「什么都不做」包含三件事：不截图、不切前台、不识别。少做任何一件，
        暂停就不再是真正的暂停。
        """
        if self._controller.state is not RuntimeState.RUNNING:
            return None

        # 找窗口与切前台都在调 ctypes，一样会抛。**纵深防御**：截图那次已经
        # 证明「`run_once` 里漏一句没兜住 = 工作线程静默消失」，而两个入口的
        # `while` 都包在一个 `try` 里，漏网异常会让循环整个退出。
        #
        # 这里的处置与截图那支**刻意不同**：截图失败是可预期的临时状态（锁屏），
        # 继续重试；这两处抛异常属于意料之外，暂停并留下线索比硬撑重要。
        try:
            hwnd = self._find_window(self._window_title)
            if hwnd is None:
                self._controller.pause("pause_game_window_not_found")
                return None

            if self._focus_game_window:
                self._ensure_foreground(hwnd)
        except Exception as exc:  # noqa: BLE001 - 工作线程绝不能崩
            self._controller.pause("pause_tick_error")
            logger.exception("找窗口或切前台时发生异常：%s", exc)
            return None

        try:
            frame = self._capture(hwnd)
        except Exception as exc:  # noqa: BLE001 - 工作线程绝不能崩
            # `ImageGrab.grab` 会抛 `OSError: screen grab failed`：锁屏、切用户、
            # 显示器休眠、UAC 弹框都会让整个桌面暂时抓不到图。这一句原先在下面
            # 那圈 try **外面**，于是异常一路窜到工作线程，`while` 循环随之退出、
            # 线程就此消失（实机 2026-08-07 12:19:58）。表现是「界面还显示运行中，
            # 但什么都不再发生」——比崩掉更难查，那时连一条线索都没有。
            #
            # **不暂停，继续重试。** 与「找不到游戏窗口」是两回事：那边是游戏
            # 关了、自己不会回来，停下来才对；这边是桌面临时抓不到，人解锁之后
            # 自己就好了，而挂机的前提正是人不在电脑前。同一段故障只记一条，
            # 恢复后复位——判据与 `window.ForegroundKeeper` 抢不到前台时一模一样。
            if not self._capture_warned:
                self._capture_warned = True
                logger.warning(
                    "这一帧截不到图（%s），会继续重试。锁屏、切换用户、显示器休眠或"
                    "弹出 UAC 时都会这样，桌面回来就自动恢复——不暂停，也不用管它",
                    exc,
                )
            return None
        if self._capture_warned:
            self._capture_warned = False
            logger.info("截图恢复正常")

        try:
            if self._on_frame is not None:
                self._on_frame(frame)
            return self._tick(frame, self._clock())
        except Exception as exc:  # noqa: BLE001 - 工作线程绝不能崩
            # 崩了整个程序就静默失联：线程没了，主循环还在等热键，使用者只会
            # 看到「按 F8 没反应」。暂停并记原因，至少留下线索。
            self._controller.pause("pause_tick_error")
            logger.exception("处理画面时发生异常：%s", exc)
            return None
        finally:
            close = getattr(frame, "close", None)
            if close is not None:
                close()

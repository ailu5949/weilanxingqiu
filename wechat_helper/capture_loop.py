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
import gc
import logging
import time

from PIL import Image

from wechat_helper.runtime import RuntimeController, RuntimeState

logger = logging.getLogger(__name__)

#: 内存不足时隔多久再喊一次。**这一支刻意不像截图那支闩死**：截图失败闩死是对的
#: （人解锁桌面就好了），而内存耗尽可能是内核泄漏，根本不会自愈——一条闩死之后
#: 日志就是一片空白，而它解释的正是「接下来几小时什么都不会发生」。
MEMORY_WARN_INTERVAL_MS = 5 * 60 * 1000


class FramePerf:
    """每一帧的耗时统计，定期在日志里说一句（排查「客户电脑很卡、点了没反应」用）。

    **只记账和说话，不影响任何决策。** 每 `REPORT_EVERY` 帧一条 INFO：截图、识别+决策
    的平均与最慢耗时。平均每帧超过 `SLOW_FRAME_SECONDS` 时另打一条 WARNING（每次启动
    只打一次）——配置差的电脑上游戏帧率低、点击容易被漏掉，那时第一该看的就是这个数。
    """

    REPORT_EVERY = 100
    SLOW_FRAME_SECONDS = 1.5

    def __init__(self) -> None:
        self._n = 0
        self._cap = 0.0
        self._tick = 0.0
        self._worst = 0.0
        self._warned = False

    def note(self, capture_seconds: float, tick_seconds: float) -> None:
        self._n += 1
        self._cap += capture_seconds
        self._tick += tick_seconds
        self._worst = max(self._worst, capture_seconds + tick_seconds)
        if self._n < self.REPORT_EVERY:
            return
        n = self._n
        cap, tick, worst = self._cap / n, self._tick / n, self._worst
        self._n, self._cap, self._tick, self._worst = 0, 0.0, 0.0, 0.0
        logger.info(
            "性能：近 %s 帧平均 截图 %.0f ms、识别+决策 %.0f ms，最慢一帧 %.0f ms",
            n, cap * 1000, tick * 1000, worst * 1000,
        )
        if not self._warned and cap + tick > self.SLOW_FRAME_SECONDS:
            self._warned = True
            logger.warning(
                "本机处理一帧平均要 %.1f 秒，电脑偏慢：游戏帧率低时点击容易被漏掉。"
                "可以降低模拟器／游戏画质与分辨率、关掉别的占资源的程序，"
                "或在 runtime.json 里调大截图间隔",
                cap + tick,
            )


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
        window_titles: str | tuple[str, ...],
        focus_game_window: bool,
        on_frame: Callable[[Image.Image], None] | None = None,
        clock: Callable[[], float] | None = None,
        window_diagnostic: Callable[[int], str] | None = None,
    ) -> None:
        self._controller = controller
        self._find_window = find_window
        self._capture = capture
        self._tick = tick
        self._ensure_foreground = ensure_foreground
        self._window_titles = window_titles
        self._focus_game_window = focus_game_window
        #: 首帧自检等一次性钩子；由装配层提供，本类不关心它做什么。
        self._on_frame = on_frame
        self._window_diagnostic = window_diagnostic
        self._window_missing = False
        self._last_window_hwnd = None
        #: 这一段截图故障说过了没有。**每帧刷一行的话，人回来看到的是几千行
        #: 同样的话，真正的线索被冲掉**；而闩不复位的话，第二段故障就彻底静默了。
        self._capture_warned = False
        self._perf = FramePerf()
        #: 上一次为「内存不足」记日志的时刻（毫秒）；`None` = 当前不在这段故障里。
        #: 与 `_capture_warned` 是布尔闩不同，这里要记时刻——见
        #: `MEMORY_WARN_INTERVAL_MS` 上面那段。
        self._memory_warned_at: float | None = None
        import time

        self._clock = clock or (lambda: time.monotonic() * 1000.0)

    def _describe_window(self, hwnd: int) -> str:
        if self._window_diagnostic is None:
            return "未装配窗口环境诊断"
        try:
            return self._window_diagnostic(hwnd)
        except Exception as exc:  # 诊断失败不能改变主循环行为
            return f"窗口环境诊断失败：{type(exc).__name__}: {exc}"

    def _note_memory_pressure(self, exc: BaseException) -> None:
        """内存不足：先回收一次，再按间隔记一条——**不暂停**。

        为什么值得先 `gc.collect()`：撞上提交上限的那一刻余量基本归零，而失败的
        分配往往只有一两兆（实机是 1.91 MiB），**本程序自己吐出几十兆就有可能
        救回这一帧**。能吐多少取决于有没有循环引用攒着，所以这是「有枣没枣打一杆」，
        不是「清一下就好了」——真正的洞多半在本程序之外。
        """
        gc.collect()
        now = self._clock()
        last = self._memory_warned_at
        if last is not None and now - last < MEMORY_WARN_INTERVAL_MS:
            return
        self._memory_warned_at = now
        logger.warning(
            "内存不足，这一帧作废（%s）。已回收一次、会继续重试，不暂停。"
            "注意这多半**不是本程序占太多**——去看任务管理器→性能→内存→「已提交」，"
            "撞上上限时物理内存往往还空着一大截；系统缓过来就自动恢复",
            exc,
        )

    def _clear_memory_pressure(self) -> None:
        """这一帧整个跑通了，说明缓过来了；闩复位，下一段故障才不会静默。"""
        if self._memory_warned_at is None:
            return
        self._memory_warned_at = None
        logger.info("内存恢复正常")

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
            hwnd = self._find_window(self._window_titles)
            if hwnd is None:
                if not self._window_missing:
                    logger.warning("窗口未找到：配置标题=%s；本帧未截图、未执行鼠标操作", self._window_titles)
                    self._window_missing = True
                self._controller.pause("pause_game_window_not_found")
                return None

            if self._window_missing:
                logger.info("窗口恢复：hwnd=%s；%s", hwnd, self._describe_window(hwnd))
                self._window_missing = False
            elif hwnd != self._last_window_hwnd and self._window_diagnostic is not None:
                logger.info("窗口采集环境：%s", self._describe_window(hwnd))
            self._last_window_hwnd = hwnd

            if self._focus_game_window:
                self._ensure_foreground(hwnd)
        except MemoryError as exc:
            # 内存不足与「ctypes 意料之外地炸了」根本不是一回事：**同一种系统
            # 状态，不该因为先在哪一句分配失败而得出不同处置**。
            self._note_memory_pressure(exc)
            return None
        except Exception as exc:  # noqa: BLE001 - 工作线程绝不能崩
            self._controller.pause("pause_tick_error")
            logger.exception("找窗口或切前台时发生异常：配置标题=%s；%s", self._window_titles, exc)
            return None

        began = time.perf_counter()
        try:
            frame = self._capture(hwnd)
        except MemoryError as exc:
            # 帧本身就是 1.91 MiB 的那个数组，这一句正是最容易先撞上的分配点。
            # **不能落到下面那支**：「截不到图」要人去解锁桌面，「内存不足」要等
            # 系统缓过来，两种成因要采取的行动完全不同，共用一句话会把排查引偏。
            self._note_memory_pressure(exc)
            return None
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
                    "这一帧截不到图：hwnd=%s；%s: %s；%s。会继续重试。"
                    "锁屏、切换用户、显示器休眠或弹出 UAC 时都会这样，桌面回来就自动恢复——不暂停",
                    hwnd, type(exc).__name__, exc, self._describe_window(hwnd),
                )
            return None
        if self._capture_warned:
            self._capture_warned = False
            logger.info("截图恢复正常")

        captured = time.perf_counter()
        try:
            if self._on_frame is not None:
                self._on_frame(frame)
            result = self._tick(frame, self._clock())
            self._perf.note(captured - began, time.perf_counter() - captured)
        except MemoryError as exc:
            # 实机 2026-08-11 14:09:40 就死在这里（`page_signatures.classify` →
            # `pil_to_gray_ndarray` → `np.array`）。查下来**不是本程序占太多**：
            # 它自己只有 948 MB，而整台机器的提交量是 60.4/61.6 GB，洞在内核分页池
            # （32.3 GB，正常量的三十倍）。物理内存当时还空着 12.6 GB——64 位进程
            # 连 1.91 MiB 都分配不出来，只可能是撞上了提交上限。
            #
            # **不暂停**：那是整台机器的临时状态，别的进程退出就缓过来了，而挂机的
            # 前提正是人不在电脑前，暂停等于整晚白挂。
            self._note_memory_pressure(exc)
            return None
        except Exception as exc:  # noqa: BLE001 - 工作线程绝不能崩
            # 崩了整个程序就静默失联：线程没了，主循环还在等热键，使用者只会
            # 看到「按 F8 没反应」。暂停并记原因，至少留下线索。
            self._controller.pause("pause_tick_error")
            logger.exception("处理画面时发生异常：%s", exc)
            return None
        else:
            self._clear_memory_pressure()
            return result
        finally:
            close = getattr(frame, "close", None)
            if close is not None:
                close()

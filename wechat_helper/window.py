from dataclasses import dataclass
import ctypes
from ctypes import wintypes
from pathlib import Path
from typing import Callable, Iterable, Sequence

import logging

from PIL import Image, ImageGrab
from wechat_helper.version import __version__


user32 = ctypes.windll.user32


@dataclass(frozen=True)
class ClientBounds:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

logger = logging.getLogger(__name__)


def enable_dpi_awareness() -> str:
    """声明本进程 DPI 感知，返回实际生效的级别（用于日志）。

    **不声明的后果是整套识别都会失效**，而且失效方式很隐蔽。默认情况下
    Python 进程是 DPI 不感知的，Windows 会对它做「显示器虚拟化」：

    - `GetClientRect` 返回的是**逻辑像素**（真实值 ÷ 缩放比），
    - `ImageGrab` 跟着抓到一张**降采样过的画面**。

    实测在 125% 缩放下，真实 602×1125 的窗口被报成 482×900——不只是尺寸小了
    20%，画面细节本身也被压掉了一部分，锚点模板（按真实分辨率裁取）比搜索区
    还大，匹配直接失败，表现为「页面状态 UNKNOWN、置信度 0.000」。

    必须在任何窗口查询或截图之前调用，且**只在进程启动时调用一次**——DPI
    感知级别一旦设定就不能再改（重复调用会返回 `E_ACCESSDENIED`，这不是错误，
    说明已经设过了）。

    三级回退按可用性从新到旧：`SetProcessDpiAwarenessContext`（Win10 1703+）→
    `SetProcessDpiAwareness`（Win8.1+）→ `SetProcessDPIAware`（Vista+）。
    全部失败时返回 ``"unaware"``——调用方应当据此告警而不是当作正常，
    因为此时所有识别都不可信。
    """
    # -4 = DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per_monitor_v2"
    except AttributeError:
        pass

    try:
        # 2 = PROCESS_PER_MONITOR_DPI_AWARE
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return "per_monitor"
    except (AttributeError, OSError):
        pass

    try:
        if user32.SetProcessDPIAware():
            return "system"
    except AttributeError:
        pass

    return "unaware"


def pick_window(
    titles: str | Sequence[str], windows: Iterable[tuple[int, str]]
) -> int | None:
    """从 `(hwnd, 标题)` 里挑一个，**按 `titles` 的先后定优先级**。

    纯函数，独立于 Win32——`find_window_by_title` 负责枚举，判定放在这里才测得了。

    **优先级不能按枚举顺序**：`EnumWindows` 给的是 z 序，随便点一下别的窗口就会
    变。两条跑法（微信小程序、安卓模拟器）都开着时必须有个确定的答案，否则
    「今天抓到哪一个」全看运气，而抓错的那个宽高比完全不同、整套识别当场失效。

    匹配仍是**子串**：雷电多开时标题会带实例名（「雷电模拟器-2」）。空串会命中
    任何窗口，所以这里显式跳过——配置层本来就挡着它，这是第二道。
    """
    if isinstance(titles, str):
        titles = (titles,)
    候选 = [(hwnd, text) for hwnd, text in windows]
    for title in titles:
        if not title:
            continue
        for hwnd, text in 候选:
            if title in text:
                return hwnd
    return None


def find_window_by_title(title: str | Sequence[str]) -> int | None:
    """按标题找可见窗口；抖音小游戏通过同PID或程序文件身份回退。"""
    windows: list[tuple[int, str]] = []
    douyin_processes: set[int] = set()
    mini_windows: list[tuple[int, int]] = []
    mini_titles: dict[int, str] = {}
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        visible = bool(user32.IsWindowVisible(hwnd))
        if visible and buffer.value:
            windows.append((hwnd, buffer.value))
        # 抖音把游戏名画在客户区，Win32只读到“小游戏”。主窗口可能已隐藏，
        # 仍可通过同PID确认归属；不把所有浏览器/其他程序的“小游戏”一概接进来。
        if buffer.value == "抖音" or "小游戏" in buffer.value:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                if buffer.value == "抖音":
                    douyin_processes.add(pid.value)
                elif visible:
                    mini_windows.append((hwnd, pid.value))
                    mini_titles[hwnd] = buffer.value
        return True

    user32.EnumWindows(callback_type(callback), 0)
    matched = pick_window(title, windows)
    if matched is not None:
        return matched
    titles = (title,) if isinstance(title, str) else title
    if "永远的蔚蓝星球" in titles:
        same_process = next((hwnd for hwnd, pid in mini_windows if pid in douyin_processes), None)
        if same_process is not None:
            return same_process
        # Chromium应用可将小游戏放到独立进程，也可能关闭主窗口而保留游戏。
        # 只查询可执行文件路径，不读进程内存；查询失败不能放行任意同名窗口。
        paths = {hwnd: window_process_path(hwnd) for hwnd, _ in mini_windows}
        identified = next((hwnd for hwnd, _ in mini_windows
                           if Path(paths[hwnd]).name.casefold() == "douyin.exe"), None)
        if identified is not None:
            return identified
        candidates = "；".join(
            f"「{mini_titles[hwnd]}」 PID={pid} 程序={paths[hwnd] or '无法查询'}"
            for hwnd, pid in mini_windows
        ) or "没有可见的小游戏候选窗口"
        logger.warning(
            "窗口查找诊断：版本=%s；配置=%s；抖音主窗口PID=%s；%s。"
            "请确认游戏已打开，保留此行以核对实际标题和程序",
            __version__, "、".join(titles), sorted(douyin_processes), candidates,
        )
    return None


def window_process_path(hwnd: int) -> str:
    """查询窗口所属程序路径；权限不足或进程退出时返回空串。"""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def describe_capture_environment(hwnd: int) -> str:
    """只读窗口元数据，供首次获取窗口或截图失败时记录。"""
    parts = [f"版本={__version__} hwnd={hwnd}"]
    try:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, name, len(name))
        parts.append(f"标题={get_window_title(hwnd)!r} PID={pid.value} 类名={name.value!r}")
        parts.append(f"程序={window_process_path(hwnd) or '无法查询'}")
    except Exception as exc:
        parts.append(f"身份查询失败={type(exc).__name__}: {exc}")
    try:
        raw = get_client_bounds(hwnd, apply_insets=False)
        cropped = get_client_bounds(hwnd)
        parts.append(f"原始客户区=({raw.left},{raw.top}) {raw.width}x{raw.height}；裁后={cropped.width}x{cropped.height}")
        parts.append(f"画面规格={frame_profile()} 内边距={inset_for_title(get_window_title(hwnd))}")
        parts.append(f"最小化={is_window_minimized(hwnd)} 前台={describe_foreground_window()}")
    except Exception as exc:
        parts.append(f"客户区查询失败={type(exc).__name__}: {exc}")
    try:
        parts.append(f"DPI={user32.GetDpiForWindow(hwnd)}")
    except (AttributeError, OSError):
        parts.append("DPI=无法查询")
    return "；".join(parts)


#: 各窗口标题对应的客户区内边距 `(左, 上, 右, 下)`，由装配层在启动时设一次。
#:
#: **为什么是模块级的一份，而不是参数**：截图、点击、拖动三条路都要用同一个数，
#: 而它们的调用点散在 `actions.py`、`runner.py`、`loop_assembly.py` 三个模块里。
#: 做成参数就得逐处接线，**漏一处的表现是「截图裁了、点击没裁」——整体偏移一个
#: 标题栏的高度，而点击照常 `executed`、日志一个字都看不出来**。本项目在
#: 「量出来的坐标要换算回实际客户区」这件事上已经这么栽过三次。现在三条路全都
#: 经过 `get_client_bounds`，裁剪只做在那一处。
#:
#: **按标题分别配**：微信小程序那条路一个像素都不能裁（裁了就把现在好好的坐标
#: 弄坏），模拟器那条要裁掉它自己的壳。一份全局数值表达不了这件事。
_client_insets: dict[str, tuple[int, int, int, int]] = {}


def set_client_insets(
    insets: dict[str, tuple[int, int, int, int]]
) -> dict[str, tuple[int, int, int, int]]:
    """设定各窗口的客户区内边距，**返回上一份**（便于测试复位）。"""
    global _client_insets
    previous = _client_insets
    _client_insets = {
        str(title): (int(a), int(b), int(c), int(d))
        for title, (a, b, c, d) in insets.items()
    }
    return previous


def client_insets() -> dict[str, tuple[int, int, int, int]]:
    """当前这份内边距表（副本）。"""
    return dict(_client_insets)


def inset_for_title(title: str) -> tuple[int, int, int, int]:
    """按窗口标题子串挑内边距；没配就是一个像素都不裁。"""
    for configured, inset in _client_insets.items():
        if configured and configured in title:
            return inset
    return (0, 0, 0, 0)


def apply_inset(
    bounds: ClientBounds, inset: tuple[int, int, int, int]
) -> ClientBounds:
    """把客户区往里收一圈，得到「只剩游戏画面」的那块矩形。"""
    left, top, right, bottom = inset
    result = ClientBounds(
        left=bounds.left + left,
        top=bounds.top + top,
        right=bounds.right - right,
        bottom=bounds.bottom - bottom,
    )
    if result.width <= 0 or result.height <= 0:
        # 空矩形会一路走到截图那一步才炸（`ImageGrab` 报的是别的话），
        # 在这里报错指得明白得多。
        raise ValueError(
            f"客户区内边距 {inset} 把画面裁没了："
            f"{bounds.width}x{bounds.height} → {result.width}x{result.height}"
        )
    return result


#: 画面规格（`frame_profile.PROFILES`）。「9:16应用窗口」时截图在游戏区上方补一条白边、
#: 点击与拖动把 y 减回去——**补边只做在这一处**，与内边距同一条不变式：截图、点击、
#: 拖动三条路各算各的，迟早一条漏掉，而漏掉的表现是点击照常 `executed` 却整体偏一条。
_frame_profile = "小程序窗口"


def set_frame_profile(profile: str) -> str:
    """设定画面规格，**返回上一份**（便于测试复位）。"""
    from wechat_helper.frame_profile import PROFILES

    global _frame_profile
    if profile not in PROFILES:
        raise ValueError(f"画面规格只能是 {'、'.join(PROFILES)} 之一，收到的是 {profile!r}")
    previous, _frame_profile = _frame_profile, profile
    return previous


def frame_profile() -> str:
    return _frame_profile


def _virtual_pad(bounds: ClientBounds) -> int:
    """当前规格下，虚拟画面在游戏区上方补了多少像素（小程序窗口恒为 0）。"""
    from wechat_helper.frame_profile import PROFILE_916, top_pad

    if _frame_profile != PROFILE_916:
        return 0
    return top_pad(bounds.width, bounds.height)


def _to_screen(bounds: ClientBounds, x: int, y: int) -> tuple[int, int]:
    """虚拟画面上的点 → 屏幕坐标。落在补出来的白边里就拒绝（那块屏幕上是别的东西）。"""
    from wechat_helper.frame_profile import to_game_point

    point = to_game_point(x, y, pad=_virtual_pad(bounds))
    if point is None:
        raise ValueError(
            f"点 ({x}, {y}) 落在 9:16 画面上方补出来的白边里，屏幕上对应的不是游戏画面，不点"
        )
    return bounds.left + point[0], bounds.top + point[1]


def get_window_title(hwnd: int) -> str:
    """读取窗口标题，失败时返回空串——这是诊断用的，不该因此中断流程。"""
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def describe_foreground_window() -> str:
    """描述当前前台窗口，用于「窗口不在前台」被拒时说明到底是谁占着焦点。

    只说「不在前台」对使用者毫无帮助——游戏明明看得见，很容易以为是误判。
    实际上「置顶」只是画在最上层，而前台指的是**持有键盘焦点**的窗口；
    从终端按下启动热键时，焦点往往还在终端上。把标题打出来，这件事一眼就清楚。
    """
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "（无前台窗口）"
    title = get_window_title(hwnd)
    return f"「{title}」" if title else f"（无标题窗口 hwnd={hwnd}）"


def is_window_minimized(hwnd: int) -> bool:
    """窗口是不是最小化的。

    最小化时 `GetClientRect` 报的是个没有意义的小矩形（实测 144x20），据此量
    出来的宽高比、内边距全都不作数。窗口自检要先说这一句——不然人会对着
    「宽高比 7.2000」去查分辨率。
    """
    return bool(hwnd) and bool(user32.IsIconic(hwnd))


def is_window_foreground(hwnd: int) -> bool:
    """该窗口是否持有键盘焦点（即处于前台）。

    注意「置顶」与「前台」是两回事：置顶只是画在最上层，前台指的是持有键盘
    焦点。点击是发到屏幕坐标的，只有前台窗口才会收到。
    """
    return bool(hwnd) and user32.GetForegroundWindow() == hwnd


class ForegroundKeeper:
    """把游戏窗口保持在前台：掉了就切回来。

    原先是「启动时切一次」的一次性闩锁——切成功之后就再也不管了。实机上
    使用者中途切到别的窗口，之后每个动作都被前台门控拒绝，日志如实说了
    「窗口不在前台」，但程序不会自己切回来，只能人工点一下。提示是对的，
    但**只提示不恢复**等于把一件程序能做的事推给了人。

    两条刻意的行为：

    - **已经在前台就什么都不做**，不反复调 `SetForegroundWindow` 去抢焦点；
    - **切换失败不放弃**。系统会阻止后台进程随意抢焦点，失败往往只是时机
      问题（比如那一刻系统正在切换焦点）。但告警**每轮只发一次**——日志
      噪音本身就会导致误判，这一点已经栽过。恢复成功后再次丢焦点算新的
      一轮，会重新告警。

    依赖以可调用对象注入，便于无 Windows 环境测试。
    """

    def __init__(self, *, is_foreground=None, focus=None, describe_foreground=None):
        self._is_foreground = is_foreground or is_window_foreground
        self._focus = focus or focus_window
        self._describe = describe_foreground or describe_foreground_window
        #: 本轮是否已经告过警；恢复成功后清零。
        self._warned = False

    def ensure(self, hwnd: int) -> bool:
        """确保窗口在前台，返回**当前是否确实在前台**。"""
        if self._is_foreground(hwnd):
            self._warned = False
            return True
        if self._focus(hwnd):
            self._warned = False
            logger.info("已把游戏窗口切到前台")
            return True
        if not self._warned:
            self._warned = True
            logger.warning(
                "暂时无法把游戏窗口切到前台（系统会阻止后台进程抢焦点），会继续重试。"
                "若动作一直被 rejected_window_lost_focus 拒绝，手动点一下游戏窗口即可"
                "——当前前台窗口是 %s",
                self._describe(),
            )
        return False


def focus_window(hwnd: int) -> bool:
    """把窗口切到前台，返回是否**确实**成功。

    `SetForegroundWindow` 在调用进程不是前台进程时经常被系统拒绝（防止程序
    互相抢焦点），且**失败时不一定返回假**。因此这里不看它的返回值，而是
    调用后回读 `GetForegroundWindow` 核实——不核实就等于把「可能没切过去」
    当成了「已经切过去」。

    被最小化的窗口先还原：最小化状态下切前台不会真正显示出来。
    """
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    return user32.GetForegroundWindow() == hwnd


def get_client_bounds(hwnd: int, *, apply_insets: bool = True) -> ClientBounds:
    """客户区在屏幕上的矩形，**已经按 `_client_insets` 裁掉了窗口自己的壳**。

    截图、点击、拖动三条路全都经过这里——裁剪只做在这一处，它们才不可能各裁各的。

    `apply_insets=False` 只给窗口自检用（`--window` 要报「裁之前多大」）；
    **别在别处关它**，那等于绕开上面那条不变式。
    """
    client_rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
        raise OSError("无法读取微信游戏客户区")
    point = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(point)):
        raise OSError("无法换算微信游戏客户区坐标")
    bounds = ClientBounds(
        left=point.x,
        top=point.y,
        right=point.x + client_rect.right,
        bottom=point.y + client_rect.bottom,
    )
    if not apply_insets:
        return bounds
    return apply_inset(bounds, inset_for_title(get_window_title(hwnd)))


def suggest_inset(
    client: tuple[int, int], reference: tuple[int, int]
) -> tuple[int, int, int, int] | None:
    """按「壳只在顶部」这个假设，反推该设多少上边距；反推不出来时返回 ``None``。

    模拟器的壳最常见的就是顶上那条标签栏（雷电、MuMu 都是），而游戏画面本身
    的宽高比是固定的。于是宽度不动、把高度减到 `宽 ÷ 参考比值`，差出来的就是
    标题栏。

    **反推不出来的情形要如实说 ``None``**：画面比应有的还矮（左右也有壳、或者
    模拟器分辨率本身就设错了）时，硬给一个数会把人引向「照着填就好了」，而那
    只会把画面裁得更不对。那时该去改模拟器的分辨率，不是加边距。
    """
    width, height = client
    target_height = round(width * reference[1] / reference[0])
    top = height - target_height
    if top <= 0:
        return None
    return (0, top, 0, 0)


def window_size_for_client(
    window: tuple[int, int], client: tuple[int, int], target: tuple[int, int]
) -> tuple[int, int]:
    """由「当前窗口尺寸、当前客户区尺寸、目标客户区尺寸」算出应设的窗口尺寸。

    窗口尺寸与客户区尺寸之差就是边框与标题栏占掉的部分。这段是纯算术，单独
    拆出来是为了能脱离 Windows 测试——`resize_client` 的其余部分全是 Win32
    调用，无从验证。
    """
    return (
        target[0] + (window[0] - client[0]),
        target[1] + (window[1] - client[1]),
    )


#: 标准画面宽高比（参考尺度 598×1116）。
REFERENCE_ASPECT = 598 / 1116
#: 偏差超过它才纠正。窗口宽高比实测会在 0.5358 附近小范围抖动，不值得为 0.1% 去动窗口。
ASPECT_TOLERANCE = 0.004


def aspect_fixed_size(
    width: int, height: int, screen_height: int, top: int, *, ratio: float = REFERENCE_ASPECT,
    tolerance: float = ASPECT_TOLERANCE,
) -> tuple[int, int] | None:
    """客户区宽高比偏离标准时，算出该设成多大；不用动返回 ``None``。纯算术，可脱离 Windows 测。

    **保持宽度、改高度**（宽度是使用者摆的，高度才是歪的）。若新高度超出屏幕下沿，
    就反过来按可用高度压缩宽度，仍保持标准比例——比例对才是目的，大小无所谓
    （识别统一缩放到 598×1116）。
    """
    if width <= 0 or height <= 0 or abs(width / height - ratio) <= tolerance:
        return None
    new_height = round(width / ratio)
    available = screen_height - top - 8
    if new_height > available > 200:
        new_height = available
        width = round(new_height * ratio)
    return width, new_height


def fit_client_aspect(hwnd: int) -> tuple[int, int] | None:
    """把游戏窗口客户区拉回标准宽高比。改了返回新的客户区尺寸，没动（或做不到）返回 ``None``。

    最小化、读不出尺寸时不动。**回读实际结果**：窗口可能有最小尺寸或被系统改写，
    调用方据返回值如实记日志。
    """
    if is_window_minimized(hwnd):
        return None
    bounds = get_client_bounds(hwnd)
    target = aspect_fixed_size(
        bounds.width, bounds.height, user32.GetSystemMetrics(1), bounds.top
    )
    if target is None:
        return None
    return resize_client(hwnd, target[0], target[1])


def resize_client(hwnd: int, width: int, height: int) -> tuple[int, int]:
    """把窗口调整到指定的**客户区**尺寸，返回调整后实际得到的客户区尺寸。

    **返回实际值而不是假定成功**：窗口可能有最小尺寸限制、可能强制保持宽高比、
    也可能被系统 DPI 缩放改写。调用方必须据实际返回值判断，不能假设设置生效。
    """
    window_rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(window_rect)):
        raise OSError("无法读取微信游戏窗口矩形")
    bounds = get_client_bounds(hwnd)

    outer = (
        window_rect.right - window_rect.left,
        window_rect.bottom - window_rect.top,
    )
    target = window_size_for_client(outer, (bounds.width, bounds.height), (width, height))
    user32.MoveWindow(
        hwnd, window_rect.left, window_rect.top, target[0], target[1], True
    )

    updated = get_client_bounds(hwnd)
    return updated.width, updated.height


def capture_client(hwnd: int, *, apply_insets: bool = True) -> Image.Image:
    """截客户区。`apply_insets=False` 只给「量壳有多厚」用（那一步要看未裁的画面，
    所以也不补边）。9:16 规格下在上方补白边回到标准比例（`frame_profile`）。"""
    bounds = get_client_bounds(hwnd, apply_insets=apply_insets)
    image = ImageGrab.grab(
        bbox=(bounds.left, bounds.top, bounds.right, bounds.bottom),
        include_layered_windows=True,
    )
    if not apply_insets:
        return image
    from wechat_helper.frame_profile import pad_top

    return pad_top(image, _virtual_pad(bounds))


#: 点击前后的停顿（秒）。「移到位置 → 立刻按下 → 立刻抬起」在一部分模拟器／手游助手
#: 里会被当成没有悬停、没有停留的一下而吃掉（点击照常 `executed`，游戏什么都没发生）。
#: 先到位、停一下再按，按住一小会儿再抬，与真人一下的节奏接近。
# 配置差、帧率低的电脑上游戏每帧才采一次输入，按下到抬起不足一帧的点击会整个漏掉，
# 所以按住时间取 0.12 秒（约 8 帧/秒也采得到）；一次点击多花不到 0.2 秒，而点击间隔本来是秒级。
CLICK_HOVER_SECONDS = 0.06
CLICK_HOLD_SECONDS = 0.12

#: 同一个「盖在上面的窗口」只告警一次，免得每帧刷屏。
_cover_warned: set[str] = set()


def _root_window_at(sx: int, sy: int) -> int:
    """屏幕点 (sx, sy) 最上层窗口的顶层窗口句柄；取不到返回 0。"""
    point = wintypes.POINT(int(sx), int(sy))
    top = user32.WindowFromPoint(point)
    return int(user32.GetAncestor(top, 2) or top or 0)  # 2 = GA_ROOT


def _warn_if_covered(hwnd: int, sx: int, sy: int) -> None:
    """点击点上方盖着别的窗口时说一声（只说一次）。

    **游戏窗口浮在最上层不等于点击点上没有东西盖着**：录屏浮层、别的置顶小窗、
    透明的悬浮球都可能拦住鼠标，而那种情况下点击照常 `executed`、游戏收不到，
    日志上一个字都看不出来——这一句就是为「点了没反应」留的线索。
    诊断本身绝不能影响点击，所以整个包在 try 里。
    """
    try:
        top = _root_window_at(sx, sy)
        mine = int(user32.GetAncestor(hwnd, 2) or hwnd)
        if not top or top == mine:
            return
        title = get_window_title(top) or f"句柄 {top}"
        if title in _cover_warned:
            return
        _cover_warned.add(title)
        logger.warning(
            "点击点 (%s, %s) 上方盖着别的窗口「%s」，游戏很可能收不到这一下；"
            "把它挪开或关掉（点击仍会照常发出）",
            sx, sy, title,
        )
    except Exception:  # noqa: BLE001 - 诊断不能影响点击
        return


def _process_elevation(pid: int | None) -> bool | None:
    """进程是不是以管理员身份运行。`pid=None` 查自己；查不到（被拒绝等）返回 None。"""
    try:
        # 64 位下句柄是指针宽度，不声明类型会被截成 32 位整数，OpenProcessToken 直接失败。
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        advapi32.OpenProcessToken.argtypes = (
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
        )
        advapi32.GetTokenInformation.argtypes = (
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        )
        handle = kernel32.GetCurrentProcess() if pid is None else kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(handle, 0x0008, ctypes.byref(token)):
            return None
        elevated = wintypes.DWORD(0)
        size = wintypes.DWORD(0)
        ok = advapi32.GetTokenInformation(
            token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(size)
        )
        return bool(elevated.value) if ok else None
    except Exception:  # noqa: BLE001 - 诊断不能影响点击
        return None


_input_path_checked = False


def describe_input_environment(hwnd: int) -> str:
    """第一次点击前说一句「点击要走的路是什么样的」，客户那边出问题时对着它排查。

    包括：助手与游戏进程谁是管理员、DPI 感知与窗口所在屏幕的缩放、显示器个数、
    游戏窗口是否置顶、窗口与客户区矩形、当前前台窗口。每一项都是排查「点击照常
    executed、游戏却没反应」时要先排除的东西。
    """
    parts: list[str] = []
    try:
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        parts.append(f"助手管理员={_process_elevation(None)}、游戏管理员={_process_elevation(int(pid.value))}")
    except Exception:  # noqa: BLE001
        pass
    try:
        dpi = user32.GetDpiForWindow(hwnd)
        parts.append(f"窗口 DPI={dpi}（缩放 {round(dpi / 96 * 100)}%）")
        parts.append(f"显示器 {user32.GetSystemMetrics(80)} 个")  # SM_CMONITORS
    except Exception:  # noqa: BLE001
        pass
    try:
        topmost = bool(user32.GetWindowLongW(hwnd, -20) & 0x8)  # WS_EX_TOPMOST
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        bounds = get_client_bounds(hwnd)
        parts.append(f"游戏置顶={topmost}")
        parts.append(
            f"窗口 ({rect.left},{rect.top})-({rect.right},{rect.bottom})、"
            f"客户区 ({bounds.left},{bounds.top}) {bounds.width}x{bounds.height}"
        )
        parts.append(f"前台窗口={describe_foreground_window()}")
    except Exception:  # noqa: BLE001
        pass
    return "点击环境：" + "；".join(parts)


def check_input_path(hwnd: int) -> list[str]:
    """第一次点击前查一遍「点击为什么可能发不进去」，返回要告警的话（可能为空）。

    **点击照常 `executed` 而游戏毫无反应，换一台电脑就复现**，常见成因是 Windows 的
    界面特权隔离（UIPI）：游戏／模拟器以管理员身份运行而助手没有，系统会**静默丢弃**
    助手发出的鼠标事件，截图却照样截得到、识别照样对——所以「识别全对、点击全无效」。
    """
    notes: list[str] = []
    try:
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        mine = _process_elevation(None)
        theirs = _process_elevation(int(pid.value))
        if mine is False and theirs is True:
            notes.append(
                "游戏窗口以管理员身份运行，而助手不是：Windows 会静默丢弃助手发出的鼠标点击。"
                "请右键助手 →「以管理员身份运行」，或让游戏／模拟器不要用管理员运行"
            )
        elif mine is False and theirs is None:
            notes.append(
                "读不到游戏进程的权限信息（多半是它以管理员身份运行）：若点击一直没有效果，"
                "请右键助手 →「以管理员身份运行」再试"
            )
    except Exception:  # noqa: BLE001
        return notes
    return notes


_cursor_warned = False


def _detail_click(hwnd: int, x: int, y: int, sx: int, sy: int) -> None:
    """每一次点击的明细（只在「详细日志」打开时才看得见）：虚拟点 → 屏幕点、点击点最上层是谁。"""
    try:
        from wechat_helper.log_detail import detail

        top = _root_window_at(sx, sy)
        mine = int(user32.GetAncestor(hwnd, 2) or hwnd)
        detail(
            "点击明细：画面点 (%s, %s) → 屏幕 (%s, %s)；该点最上层窗口=%s%s",
            x, y, sx, sy, get_window_title(top) or top, "（就是游戏）" if top == mine else "（不是游戏！）",
        )
    except Exception:  # noqa: BLE001
        return


def _warn_if_cursor_moved(sx: int, sy: int) -> None:
    """鼠标没有真的到目标点（多显示器缩放不一致、被安全软件拦截……）就说一次。"""
    global _cursor_warned
    if _cursor_warned:
        return
    try:
        now = wintypes.POINT()
        if not user32.GetCursorPos(ctypes.byref(now)):
            return
        if abs(now.x - int(sx)) > 2 or abs(now.y - int(sy)) > 2:
            _cursor_warned = True
            logger.warning(
                "鼠标没有移到目标点：要去 (%s, %s)，实际在 (%s, %s)。多半是多显示器缩放比例不同，"
                "或有安全软件拦截了模拟鼠标；点击会落在别处",
                sx, sy, now.x, now.y,
            )
    except Exception:  # noqa: BLE001
        return


def click_client_point(hwnd: int, x: int, y: int) -> None:
    import time

    bounds = get_client_bounds(hwnd)
    # 先换算再按：落在补边里的点在这一步就抛错，鼠标一下都不动。
    sx, sy = _to_screen(bounds, x, y)
    global _input_path_checked
    if not _input_path_checked:
        _input_path_checked = True
        logger.info("%s", describe_input_environment(hwnd))
        for note in check_input_path(hwnd):
            logger.warning("%s", note)
    user32.SetCursorPos(sx, sy)
    time.sleep(CLICK_HOVER_SECONDS)
    _warn_if_cursor_moved(sx, sy)
    _warn_if_covered(hwnd, sx, sy)
    _detail_click(hwnd, x, y, sx, sy)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(CLICK_HOLD_SECONDS)
    user32.mouse_event(0x0004, 0, 0, 0, 0)


#: 拖动过程中的插值步数与每步间隔（秒）。
#:
#: 直接「按下 → 瞬移 → 抬起」在很多游戏里不会被识别成拖动——它们靠鼠标移动
#: 消息判断玩家是否在拖，一步到位就没有中间消息。因此分若干步平滑移动。
DRAG_STEPS = 12
DRAG_STEP_SECONDS = 0.012

#: 抬起左键前先**停住**这么久（秒）。
#:
#: 惯性滚动看的是**松手那一刻的速度**，不是拖了多远。一路匀速拖到终点就松手，
#: 游戏读到的速度不为零，于是继续飞一段——难度列表就这么一次飞过好几屏，
#: 光把单次距离缩短并不能根治。先停住再抬手，松手速度约等于零，列表停在拖到的
#: 位置上。
#:
#: 对合成拖动无害：那一下是「拖到目标格再放开」，多停 0.1 秒不改变落点。
DRAG_SETTLE_SECONDS = 0.10


def drag_client_point(hwnd: int, x0: int, y0: int, x1: int, y1: int) -> None:
    """在客户区内从 `(x0, y0)` 拖到 `(x1, y1)`：按下、分步移动、抬起。"""
    import time

    bounds = get_client_bounds(hwnd)
    # 两端都先换算（落在补边里就在按下之前抛错），中间按屏幕坐标插值。
    sx0, sy0 = _to_screen(bounds, x0, y0)
    sx1, sy1 = _to_screen(bounds, x1, y1)
    user32.SetCursorPos(sx0, sy0)
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # 左键按下
    try:
        for step in range(1, DRAG_STEPS + 1):
            ratio = step / DRAG_STEPS
            user32.SetCursorPos(
                round(sx0 + (sx1 - sx0) * ratio),
                round(sy0 + (sy1 - sy0) * ratio),
            )
            time.sleep(DRAG_STEP_SECONDS)
        # 停住再松手，把松手速度降到约等于零——否则游戏的惯性滚动会接着飞一段。
        time.sleep(DRAG_SETTLE_SECONDS)
    finally:
        # 无论中途出什么问题都必须抬起左键，否则鼠标会一直处于按下状态，
        # 用户后续的一切操作都会变成拖拽。
        user32.mouse_event(0x0004, 0, 0, 0, 0)

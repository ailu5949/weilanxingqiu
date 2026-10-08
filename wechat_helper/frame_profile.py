# -*- coding: utf-8 -*-
"""画面规格：「小程序窗口」（默认）与「9:16 应用窗口」（使用者 2026-10-04）。

## 为什么 9:16 不需要另一套模板

**9:16 画面 = 小程序画面去掉最上面那条微信标题栏，其余排版一模一样。** 实测：把小程序
截图按宽度放大 1.209 倍，在 9:16 截图里逐条找，十几条的上下偏移都稳定在 -61~-65 像素，
正好是那条标题栏的高度（参考尺度下约 50 像素）。小程序画面里那条白色标题栏是画在客户区
**里面**的，程序截到的每一帧都带着它——所有模板也都是在带着它的画面上取的。

所以换算只有两步：
1. **裁掉那个软件自己的壳**（顶栏 + 右侧工具栏，底色都是浅灰 242）——`measure_app_shell`；
2. **在上方补一条白边**，补回标准比例——`top_pad`／`pad_top`。

点击反过来：虚拟画面上的 y 减掉补边，落到游戏区（`to_game_point`）。补边那一块是凭空
补的，屏幕上对应的是那个软件自己的顶栏甚至桌面，**落在里面的点一律不点**。

最早试过「直接拉伸成标准比例」，首页认不出——那等于把少掉的 50 像素硬拉回去，整页竖向
压扁约 5%。「按高度铺满切两边」「按宽度铺满上下补黑边」也都不行。

## 壳为什么要每次现量

顶栏 40、工具栏约 45 像素是那位使用者电脑上的数；屏幕缩放（125%、150%）不同，这两个数
跟着变。写死的话发给别人就不对，所以每次启动都量。量的判据很窄：从边缘往里、**整行／
整列的中位数都是同一个浅色**，而且至少 20 像素厚——游戏画面自己不会有这么一大条纯色边。
"""
from __future__ import annotations

from PIL import Image
import numpy as np

from wechat_helper.vision import REFERENCE_CLIENT_SIZE

#: 画面规格的两个取值（用户设置「画面规格」）。
PROFILE_MINI = "小程序窗口"
PROFILE_916 = "9:16应用窗口"
PROFILES = (PROFILE_MINI, PROFILE_916)

#: 壳的厚度至少这么多像素才算数；更薄的多半只是窗口边框或画面自己的边。
_MIN_SHELL = 20
#: 最外圈允许这么多像素的窗口边框（整窗截图会带上 1 像素）。
_MAX_BORDER = 3
#: 「同一个颜色」的容差（灰度）。
_TOLERANCE = 4
#: 壳的颜色要够浅：游戏画面边缘常有大片深色（夜空、墙体），不能把它当成壳。
_MIN_SHELL_BRIGHTNESS = 200
#: 右侧工具栏最宽占窗口宽度的这个比例。实测工具栏 44~45 像素（占 6.1%）；再宽就不是工具栏了。
#:
#: **2026-10-09 招募频道的一张整窗截图（收起了工具栏）被量出 89 像素的「右侧工具栏」**：
#: 那一页中间那段高度几乎全是米色的列表卡片，卡片右边框是一条竖线，边框右边到窗口边缘是
#: 一片均匀的米色（灰度 232）——与工具栏的判据（「从边缘往里一大片同色的浅色」）一模一样。
#: 照量出来的数裁掉，游戏区右边少了 89 像素、宽高比全乱，识别与点击一起错位。
#: 加这道上限之后，量出来比它宽的一律不当工具栏。
_MAX_RIGHT_TOOLBAR_FRACTION = 0.10


def top_pad(width: int, height: int, reference: tuple[int, int] = REFERENCE_CLIENT_SIZE) -> int:
    """游戏区要在上方补多少像素才回到标准比例；比标准还矮胖时不补（返回 0）。"""
    return max(0, round(width * reference[1] / reference[0]) - height)


def pad_top(image: Image.Image, pad: int) -> Image.Image:
    """在上方补一条白边。`pad` 为 0 时原样返回同一个对象。"""
    if pad <= 0:
        return image
    out = Image.new("RGB", (image.width, image.height + pad), (255, 255, 255))
    out.paste(image.convert("RGB"), (0, pad))
    return out


def to_game_point(x: int, y: int, *, pad: int) -> tuple[int, int] | None:
    """虚拟画面上的点 → 游戏区里的点；落在补出来的白边里返回 ``None``（不该点）。"""
    if y < pad:
        return None
    return x, y - pad


def _band(medians: np.ndarray, *, from_end: bool) -> int:
    """从一端往里数：跳过最多 `_MAX_BORDER` 个边框，再数「同一个浅色」连续多少。

    返回要裁掉的厚度（含边框）；不够 `_MIN_SHELL` 就是 0。
    """
    seq = medians[::-1] if from_end else medians
    for start in range(_MAX_BORDER + 1):
        color = seq[start]
        if color < _MIN_SHELL_BRIGHTNESS:
            continue
        run = 0
        while start + run < len(seq) and abs(int(seq[start + run]) - int(color)) <= _TOLERANCE:
            run += 1
        if run >= _MIN_SHELL:
            return start + run
    return 0


def measure_app_shell(image: Image.Image) -> tuple[int, int, int, int] | None:
    """量出窗口里那个软件自己的壳：返回 `(左, 上, 右, 下)` 要裁掉的像素；量不出返回 ``None``。

    顶栏与右侧工具栏各自独立量；至少量出顶栏才算是这种窗口（9:16 应用窗口一定有顶栏，
    工具栏可以收起来）。左、下只裁边框。
    """
    gray = np.asarray(image.convert("L"), dtype=np.int16)
    h, w = gray.shape
    if h < 200 or w < 100:
        return None
    # 先量右侧工具栏（用中间那段高度，避开顶栏与底边）
    col_medians = np.median(gray[h // 10 : h - h // 10], axis=0)
    right = _band(col_medians, from_end=True)
    if right > w * _MAX_RIGHT_TOOLBAR_FRACTION:
        right = 0  # 比工具栏宽得多：是页面里一大片浅色，不是壳（见 `_MAX_RIGHT_TOOLBAR_FRACTION`）
    # 再量顶栏（只看工具栏左边那段宽度）
    usable_right = w - max(right, 1)
    row_medians = np.median(gray[:, 10:usable_right - 10], axis=1)
    top = _band(row_medians, from_end=False)
    if top == 0:
        return None
    left = _border(np.median(gray[top + 10 : h - 10, : _MAX_BORDER + 1], axis=0),
                   np.median(gray[top + 10 : h - 10, _MAX_BORDER + 1 : _MAX_BORDER + 6]))
    bottom = _border(np.median(gray[h - _MAX_BORDER - 1 :, 10:usable_right - 10], axis=1)[::-1],
                     np.median(gray[h - _MAX_BORDER - 6 : h - _MAX_BORDER - 1, 10:usable_right - 10]))
    if right == 0:
        right = _border(col_medians[::-1][: _MAX_BORDER + 1], np.median(col_medians[-_MAX_BORDER - 6 : -_MAX_BORDER - 1]))
    return left, top, right, bottom


def _border(edge_medians: np.ndarray, inner: float) -> int:
    """最外圈有几像素是窗口边框：从边缘往里，与里面的画面差得远的那几列/行。"""
    n = 0
    for v in edge_medians:
        if abs(int(v) - int(inner)) > 8:
            n += 1
        else:
            break
    return n


def crop_shell(image: Image.Image, inset: tuple[int, int, int, int]) -> Image.Image:
    left, top, right, bottom = inset
    return image.crop((left, top, image.width - right, image.height - bottom))


def normalize_916(window_image: Image.Image) -> Image.Image:
    """整窗（含壳）→ 标准比例的虚拟画面。供测试与 `--window` 自检用；运行时裁壳走
    `window.get_client_bounds`、补边走 `window.capture_client`，两条路的算式与这里相同。"""
    inset = measure_app_shell(window_image) or (0, 0, 0, 0)
    game = crop_shell(window_image, inset)
    return pad_top(game, top_pad(*game.size))

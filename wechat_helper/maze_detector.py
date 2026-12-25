# -*- coding: utf-8 -*-
"""迷宫寻宝（公会 → 远征大厅）两页的识别：任务行那颗按钮是哪张脸、礼包页有没有那两份免费的。

- **任务页**：每一行右边那颗按钮，**金黄的「领取」可以点、青绿的「前往」不能点**
  （「前往」会跳去别的玩法），领完的行变成浅底绿字的「已完成」。与公会任务那一页
  同一套颜色判据（实测黄 ~0.5 对青 0.00）。**读不出的行是 `None`，不是 False。**
- **礼包页（探索补给）**：这页只有头两行是免费的——「每日福利」（直接领行动力）与
  「每日特权礼」（按钮带视频图标，要看广告；广告会员可以直接点快速领取）；
  再往下全是**花钱的付费礼包**。所以这里**不认按钮、认行标题**：标题在哪一行，
  那一行的按钮才点；第三行起连动作名都没有，物理上点不到。

**行标题模板取自实机截图**（`用户游戏截图/迷宫寻宝/`），领完一份后列表上移，
特权礼会从第 2 行变成第 1 行，所以必须现找位置，不能按「第几行是谁」写死。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.vision import Region

REFERENCE_CLIENT_SIZE = (598, 1116)
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"

#: 任务页一屏能点的行数，以及每一行那颗按钮的中心 y（相对坐标）。
TASK_ROW_Y = (0.3536, 0.4695, 0.5854, 0.7013, 0.8172)
TASK_BUTTON_X = (0.72, 0.91)
TASK_COLOUR_RATIO = 0.30

#: 礼包页：头两行标题所在的竖带。第 1 行标题中心 y≈0.285，第 2 行≈0.416。
GIFT_TITLE_BAND = Region(0.15, 0.245, 0.45, 0.20)
#: 标题中心 y 小于它算第 1 行，否则第 2 行。
GIFT_ROW_SPLIT_Y = 0.35
GIFT_TITLE_THRESHOLD = 0.85

_GIFT_TITLES = (
    ("每日福利", "迷宫寻宝/16_礼包.png", Region(0.19, 0.27, 0.15, 0.028)),
    ("每日特权礼", "迷宫寻宝/18_关弹框后礼包.png", Region(0.19, 0.27, 0.20, 0.028)),
)


def _to_reference(frame: Image.Image) -> Image.Image:
    if frame.size != REFERENCE_CLIENT_SIZE:
        return frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


@dataclass(frozen=True)
class MazeTasksSnapshot:
    #: 每一行那颗按钮是不是「领取」；读不出（含「已完成」）是 `None`。
    claimable: tuple[bool | None, ...]

    def next_row(self) -> int | None:
        for i, 能领 in enumerate(self.claimable):
            if 能领:
                return i
        return None


#: 奖励进度条（点右下「奖励」弹出的面板）：两条进度轨 × 一屏五格，格中心（相对坐标）。
#: 能领的那一格右上角有一颗红点（实测 38_奖励页：红点在格中心偏右 0.047、偏上 0.024）。
TRACK_COL_X = (0.263, 0.401, 0.541, 0.681, 0.819)
TRACK_ROW_Y = (0.562, 0.695)
TRACK_DOT_RATIO = 0.08


@dataclass(frozen=True)
class MazeTrackSnapshot:
    #: `dots[行][列]`：这一格右上角有没有红点（可领）。
    dots: tuple[tuple[bool, ...], ...]

    def next_cell(self) -> tuple[int, int] | None:
        for r, 行 in enumerate(self.dots):
            for c, 有 in enumerate(行):
                if 有:
                    return r, c
        return None


@dataclass(frozen=True)
class MazeGiftSnapshot:
    #: 「每日福利」「每日特权礼」现在在第几行（1 或 2）；这一帧没有就是 `None`。
    welfare_row: int | None
    privilege_row: int | None


#: 地图上「还没翻开」的方块：比翻开的格子亮得多的浅蓝底、带漩涡图案
#: （实测未翻开 RGB≈(83~87, 123~130, 172~178)，翻开的空格 (52,81,131)）。
#: 取一块块**方形的亮蓝连通块**：格子约 62 像素见方、间距 74；顶上冰面的水晶也是浅蓝，
#: 但不方、也比格子大得多，靠「尺寸＋填充率」挡掉。
MAP_Y = (0.10, 0.885)
TILE_SIZE = (46, 80)
TILE_FILL_MIN = 0.62
#: 右下角「状态／奖励／礼包」三颗圆按钮压在地图上，那一片不算格子。
BUTTON_BAND = Region(0.62, 0.825, 0.38, 0.07)


@dataclass(frozen=True)
class MazeMapSnapshot:
    """探索页地图上还没翻开的方块（参考尺度像素坐标，**由下往上、由左往右**排序）。"""

    tile_points: tuple[tuple[int, int], ...] = ()

    @property
    def count(self) -> int:
        return len(self.tile_points)


class MazeDetector:
    def __init__(self, *, shot_root: Path | None = None) -> None:
        root = shot_root or DEFAULT_SHOT_ROOT
        self._matcher = TemplateMatcher()
        for 名, 文件, 框 in _GIFT_TITLES:
            with Image.open(root / 文件) as source:
                frame = _to_reference(source.convert("RGB"))
            self._matcher.register(f"礼包标题_{名}", frame.crop(框.to_pixels(*frame.size)))

    def tasks(self, frame: Image.Image) -> MazeTasksSnapshot:
        ref = _to_reference(frame)
        out: list[bool | None] = []
        for y in TASK_ROW_Y:
            box = (
                round(TASK_BUTTON_X[0] * 598), round((y - 0.0175) * 1116),
                round(TASK_BUTTON_X[1] * 598), round((y + 0.0175) * 1116),
            )
            a = np.asarray(ref.crop(box)).astype(int)
            if a.size == 0:
                out.append(None)
                continue
            r, g, b = a[..., 0], a[..., 1], a[..., 2]
            黄 = float(((r > 170) & (g > 140) & (b < 120)).mean())
            青 = float(((g > 150) & (b > 140) & (r < 170)).mean())
            if 黄 >= TASK_COLOUR_RATIO and 黄 > 青:
                out.append(True)
            elif 青 >= TASK_COLOUR_RATIO and 青 > 黄:
                out.append(False)
            else:
                out.append(None)
        return MazeTasksSnapshot(claimable=tuple(out))

    def track(self, frame: Image.Image) -> MazeTrackSnapshot:
        """奖励进度条面板上哪几格有红点。**只能在那块面板上调用**：地图上有红色的怪，
        别处同一位置会给出确信的错答。"""
        ref = _to_reference(frame)
        W, H = ref.size
        rows = []
        for cy in TRACK_ROW_Y:
            行 = []
            for cx in TRACK_COL_X:
                box = (
                    round((cx + 0.037) * W), round((cy - 0.034) * H),
                    round((cx + 0.057) * W), round((cy - 0.014) * H),
                )
                a = np.asarray(ref.crop(box)).astype(int)
                红 = float(((a[..., 0] > 180) & (a[..., 1] < 110) & (a[..., 2] < 110)).mean())
                行.append(红 >= TRACK_DOT_RATIO)
            rows.append(tuple(行))
        return MazeTrackSnapshot(dots=tuple(rows))

    def gift(self, frame: Image.Image) -> MazeGiftSnapshot:
        ref = _to_reference(frame)
        行 = {}
        for 名, _, _ in _GIFT_TITLES:
            found = self._matcher.locate(
                ref, f"礼包标题_{名}", GIFT_TITLE_BAND, threshold=GIFT_TITLE_THRESHOLD
            )
            if found is None:
                行[名] = None
                continue
            _, 上, _, 下 = found.box
            中心 = (上 + 下) / 2 / ref.size[1]
            行[名] = 1 if 中心 < GIFT_ROW_SPLIT_Y else 2
        return MazeGiftSnapshot(welfare_row=行["每日福利"], privilege_row=行["每日特权礼"])

    def map(self, frame: Image.Image) -> MazeMapSnapshot:
        """只在 `MAZE_HOME` 上调用：找出地图上还没翻开的方块。"""
        import cv2

        ref = _to_reference(frame)
        rgb = np.asarray(ref, dtype=np.int16)
        r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
        mask = (
            (r >= 70) & (r <= 115) & (g >= 108) & (g <= 150) & (b >= 160) & (b <= 205)
            & (g - r >= 30) & (b - g >= 30)
        ).astype(np.uint8)
        w, h = ref.size
        mask[: int(h * MAP_Y[0])] = 0
        mask[int(h * MAP_Y[1]):] = 0
        数, 标, 框, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
        按钮 = BUTTON_BAND.to_pixels(w, h)
        点 = []
        for i in range(1, 数):
            x, y, bw, bh, 面积 = 框[i]
            if not (TILE_SIZE[0] <= bw <= TILE_SIZE[1] and TILE_SIZE[0] <= bh <= TILE_SIZE[1]):
                continue
            if 面积 / float(bw * bh) < TILE_FILL_MIN:
                continue
            cx, cy = int(x + bw / 2), int(y + bh / 2)
            if 按钮[0] <= cx <= 按钮[2] and 按钮[1] <= cy <= 按钮[3]:
                continue
            点.append((cx, cy))
        点.sort(key=lambda p: (-p[1], p[0]))
        return MazeMapSnapshot(tile_points=tuple(点))

# -*- coding: utf-8 -*-
"""机关技能（战斗页左侧两颗圆形图标）：识别图标状态与城墙血量。

- 左侧「流畅/飘字/统计」下面第一格是「定格时钟」（一次性，用后图标消失），第二格是
  「爆燃改装」（冷却 150 秒，可反复用）。两格位置固定，时钟消失后爆燃不会挪位
  （使用者 12-13 实拍三帧确认）。
- 判据：灰度模板定位图标（定格时钟、爆燃改装各一张，取自同一帧）；爆燃是否可用
  看圆盘里「变暗」的像素占比——冷却中整盘被压暗、带一块扇形转圈。
- 城墙血量：画面下方那条绿色血条的填充比例。

**只看画面**：不读进程、不碰网络。认不出一律给 ``None``，上层据此不放技能。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


REF_SIZE = (598, 1116)
#: 参考尺度下两颗图标的圆心。
CLOCK_CENTER = (47, 522)
FIRE_CENTER = (47, 610)
_HALF = 20
_SEARCH_PAD = 6
#: 图标灰度模板分数（同账号 88 帧都在 0.93 以上，其余全部语料 < 0.5）。
GLYPH_THRESHOLD = 0.50
#: 冷却中的爆燃（整体变暗）与可用的爆燃用「暗像素占比」区分。
READY_MAX_DARK = 0.15
#: 可用时图标完整未被压暗，灰度模板应接近 1.0。
READY_MIN_GLYPH = 0.80
_DARK_VALUE = 110
#: 爆燃底色是红橙，冷却压暗之后色相不变，用它确认「这里确实是那颗图标」。
_RING_RED_MIN = 0.5

#: 城墙血条（绿色填充）所在的行带与左右范围（参考尺度）。
HP_BAR_ROWS = (986, 999)
HP_BAR_X = (162, 444)


@dataclass(frozen=True)
class MechanismReading:
    clock_present: bool
    fire_present: bool
    #: 爆燃图标在且未冷却。
    fire_ready: bool
    clock_point: tuple[int, int] | None
    fire_point: tuple[int, int] | None
    #: 城墙血条填充比例 0~1，读不出为 ``None``。
    wall_hp: float | None


def _gray(array: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(array, cv2.COLOR_RGB2GRAY)


def _load_template(name: str) -> np.ndarray:
    path = Path(__file__).resolve().parents[1] / "状态" / "机关" / name
    return _gray(np.asarray(Image.open(path).convert("RGB")))


def _glyph_score(gray: np.ndarray, template: np.ndarray, center: tuple[int, int]) -> float:
    x, y = center
    pad = _HALF + _SEARCH_PAD
    region = gray[y - pad:y + pad, x - pad:x + pad]
    if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max())


def _disc(center: tuple[int, int], r0: int, r1: int, shape: tuple[int, int]) -> np.ndarray:
    yy, xx = np.mgrid[:shape[0], :shape[1]]
    q = (xx - center[0]) ** 2 + (yy - center[1]) ** 2
    return (q >= r0 * r0) & (q <= r1 * r1)


class MechanismDetector:
    def __init__(self, *, clock_center: tuple[int, int] = CLOCK_CENTER,
                 fire_center: tuple[int, int] = FIRE_CENTER) -> None:
        #: 主线战斗页上两颗图标比合作模式靠下，所以圆心可换。
        self._clock_center = clock_center
        self._fire_center = fire_center
        self._clock = _load_template("定格时钟.png")
        self._fire = _load_template("爆燃改装.png")

    @classmethod
    def build(cls) -> "MechanismDetector":
        return cls()

    def read(self, frame: Image.Image) -> MechanismReading:
        if frame.size != REF_SIZE:
            frame = frame.convert("RGB").resize(REF_SIZE, Image.Resampling.LANCZOS)
        rgb = np.asarray(frame.convert("RGB"))
        gray = _gray(rgb)
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)

        # 两颗图标上下次序不固定、只剩一颗时落到下面那一格，所以两个位置都找。
        slots = (self._clock_center, self._fire_center)
        clock_center = max(slots, key=lambda c: _glyph_score(gray, self._clock, c))
        clock = _glyph_score(gray, self._clock, clock_center) >= GLYPH_THRESHOLD
        fire_center = max(slots, key=lambda c: _glyph_score(gray, self._fire, c))

        ring = _disc(fire_center, 14, 22, gray.shape)
        hue, sat, val = hsv[..., 0][ring], hsv[..., 1][ring], hsv[..., 2][ring]
        reddish = float((((hue <= 25) | (hue >= 170)) & (sat > 90) & (val > 40)).mean())
        fire_glyph = _glyph_score(gray, self._fire, fire_center)
        fire = fire_glyph >= GLYPH_THRESHOLD * 0.9 and reddish >= _RING_RED_MIN
        ready = False
        if fire and fire_glyph >= READY_MIN_GLYPH:
            disc = _disc(fire_center, 0, 18, gray.shape)
            ready = float((hsv[..., 2][disc] < _DARK_VALUE).mean()) <= READY_MAX_DARK

        return MechanismReading(
            clock_present=clock,
            fire_present=fire,
            fire_ready=ready,
            clock_point=clock_center if clock else None,
            fire_point=fire_center if fire else None,
            wall_hp=self._wall_hp(hsv),
        )

    @staticmethod
    def _wall_hp(hsv: np.ndarray) -> float | None:
        r0, r1 = HP_BAR_ROWS
        x0, x1 = HP_BAR_X
        band = hsv[r0:r1, x0:x1]
        green = (band[..., 0] >= 45) & (band[..., 0] <= 75) & (band[..., 1] > 120) & (band[..., 2] > 120)
        cols = green.mean(axis=0) >= 0.3
        if not cols[:8].all():
            return None
        # 血条右端：最后一个绿列（高光处允许小缺口）
        run = int(np.max(np.nonzero(cols)[0])) + 1
        return run / float(x1 - x0)

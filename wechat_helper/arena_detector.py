# -*- coding: utf-8 -*-
"""竞技场页面上的读数（`policy.arena_policy` 拿去做决定）。

**只在对应的页面上调用**——这些全是颜色／位置判据，换一页就会给出确信的错答，与
`reforge_detector` 同一条。坐标一律在参考尺度 598x1116 上，字段名带 `point` 的由
runner 统一换算回实际客户区（`_scale_points`）。

| 页面 | 读什么 |
|---|---|
| ARENA_TICKET_PANEL | 前三行（消耗 50/100/150 体力）哪几行有黄色「领取」；第四行（钻石买票）在不在 |
| ARENA_PICK_OPPONENT | 三张卡片底下是不是蓝色的「快速战斗」（绿色剑＝没有） |
| ARENA_CONFIRM | 上面对手、下面自己的战力数字（黄字深描边——游戏里第四套数字样式） |
| ARENA_BATTLE | 强化／召唤的价格是不是红字（红 = 买不起，与合作副本同一个判据） |
| ARENA_VICTORY | 「返回」在哪：上面多一块「输出统计」时两个按钮整体往下挪约 11% |
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.text_recognizer import TextRecognizer, _normalize, _segment

W, H = 598, 1116
_ROOT = Path(__file__).resolve().parents[1]
_SAMPLES = _ROOT / "用户游戏截图" / "竞技场对战"

#: 领票面板四行的纵向中心（参考尺度）与右侧按钮的横向范围。
TICKET_ROW_Y = (245, 354, 460, 565)
_TICKET_BUTTON_X = (392, 474)
_TICKET_BUTTON_HALF_H = 16
#: 黄色按钮的像素占比至少这么多才算「领取」（已领取是绿框白底，0/50 是深色字）。
_YELLOW_MIN = 0.35

#: 选择对手：左／中／右卡片底下那颗圆钮的中心。中间那张卡整体抬高一截。
QUICK_CENTERS = ((107, 847), (299, 795), (491, 847))
_QUICK_HALF = 28
_BLUE_MIN = 0.35

#: 确认挑战：两个战力数字（闪电图标右边开始）。
_ENEMY_POWER_BOX = (356, 234, 448, 266)
_MY_POWER_BOX = (358, 558, 448, 590)
#: 字模取材：(截图, 框, 标注)。没有 2 和 6 的样本——含它们的战力读不出，按「比我高」处理。
_POWER_SAMPLES = (
    ("对手战力比自己低.png", _ENEMY_POWER_BOX, "31190"),
    ("对手战力比自己低.png", _MY_POWER_BOX, "43384"),
    ("对手战力比自己高.png", _ENEMY_POWER_BOX, "55744"),
)

#: 战斗页：强化、召唤价格那一小块。
_UPGRADE_COST_BOX = (152, 1078, 202, 1100)
_SUMMON_COST_BOX = (425, 1078, 475, 1100)

#: 胜利页「返回」两个字：取材框与搜索带（横向固定、纵向随内容挪）。
_RETURN_TEMPLATE = ("战斗胜利2.png", (390, 930, 452, 962))
_RETURN_BAND = (330, 800, 520, 1116)
_RETURN_MIN = 0.80


@dataclass(frozen=True)
class ArenaSnapshot:
    claimable_rows: tuple[int, ...] = ()
    buy_available: bool = False
    quick_left: bool = False
    quick_middle: bool = False
    quick_right: bool = False
    enemy_power: int | None = None
    my_power: int | None = None
    upgrade_ok: bool | None = None
    summon_ok: bool | None = None
    return_point: tuple[int, int] | None = None


def _ref(frame: Image.Image) -> Image.Image:
    frame = frame.convert("RGB")
    return frame if frame.size == (W, H) else frame.resize((W, H), Image.LANCZOS)


def _hsv(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)


def _yellow_ratio(rgb: np.ndarray) -> float:
    h, s, v = cv2.split(_hsv(rgb))
    return float(((h >= 15) & (h <= 35) & (s > 100) & (v > 170)).mean())


def _blue_ratio(rgb: np.ndarray) -> float:
    h, s, v = cv2.split(_hsv(rgb))
    return float(((h >= 95) & (h <= 115) & (s > 50) & (v > 150)).mean())


def yellow_digit_mask(rgb: np.ndarray) -> np.ndarray:
    """战力数字：亮黄字（深色描边）。游戏里第四套数字样式，前三套见 `text_recognizer`。"""
    h, s, v = cv2.split(_hsv(rgb))
    return ((h >= 18) & (h <= 35) & (s > 90) & (v > 170)).astype(np.uint8)


def _red_vs_white(rgb: np.ndarray) -> bool | None:
    """价格是不是红字。红多 → 买不起（False）；白多 → 买得起（True）；两样都太少 → None。"""
    signed = rgb.astype(np.int16)
    r, g, b = signed[:, :, 0], signed[:, :, 1], signed[:, :, 2]
    red = int(((r > 150) & (r - g > 70) & (r - b > 70)).sum())
    h, s, v = cv2.split(_hsv(rgb))
    white = int(((v > 200) & (s < 50)).sum())
    if red + white < 12:
        return None
    return white > red


class ArenaDetector:
    def __init__(self, *, power_reader: TextRecognizer, power_digits: set[str], return_template: np.ndarray):
        self._power = power_reader
        self._power_digits = power_digits
        self._return = return_template

    @classmethod
    def build(cls, samples: Path = _SAMPLES) -> "ArenaDetector":
        templates: dict[str, list[np.ndarray]] = {}
        for name, box, label in _POWER_SAMPLES:
            rgb = np.asarray(_ref(Image.open(samples / name)).crop(box))
            glyphs = _segment(rgb, yellow_digit_mask)
            if len(glyphs) != len(label):
                raise ValueError(f"战力字模切分与标注不符：{name} 标注「{label}」，切出 {len(glyphs)} 个字形")
            for digit, glyph in zip(label, glyphs):
                templates.setdefault(digit, []).append(_normalize(glyph.image))
        name, box = _RETURN_TEMPLATE
        ret = np.asarray(_ref(Image.open(samples / name)).convert("L").crop(box))
        return cls(
            power_reader=TextRecognizer(templates=templates, mask=yellow_digit_mask),
            power_digits=set(templates),
            return_template=ret,
        )

    def missing_power_digits(self) -> tuple[str, ...]:
        """战力字模缺的数字——含它们的战力读不出（按「比我高」处理）。供 `--check` 点名。"""
        return tuple(sorted({str(d) for d in range(10)} - self._power_digits))

    def detect(self, frame: Image.Image, state: str) -> ArenaSnapshot:
        f = _ref(frame)
        rgb = np.asarray(f)
        if state == "ARENA_TICKET_PANEL":
            ratios = [
                _yellow_ratio(rgb[y - _TICKET_BUTTON_HALF_H : y + _TICKET_BUTTON_HALF_H,
                                  _TICKET_BUTTON_X[0] : _TICKET_BUTTON_X[1]])
                for y in TICKET_ROW_Y
            ]
            return ArenaSnapshot(
                claimable_rows=tuple(i for i in range(3) if ratios[i] >= _YELLOW_MIN),
                buy_available=ratios[3] >= _YELLOW_MIN,
            )
        if state == "ARENA_PICK_OPPONENT":
            left, middle, right = (
                _blue_ratio(rgb[y - _QUICK_HALF : y + _QUICK_HALF, x - _QUICK_HALF : x + _QUICK_HALF]) >= _BLUE_MIN
                for x, y in QUICK_CENTERS
            )
            return ArenaSnapshot(quick_left=left, quick_middle=middle, quick_right=right)
        if state == "ARENA_CONFIRM":
            return ArenaSnapshot(
                enemy_power=self._read_power(f, _ENEMY_POWER_BOX),
                my_power=self._read_power(f, _MY_POWER_BOX),
            )
        if state == "ARENA_BATTLE":
            return ArenaSnapshot(
                upgrade_ok=_red_vs_white(np.asarray(f.crop(_UPGRADE_COST_BOX))),
                summon_ok=_red_vs_white(np.asarray(f.crop(_SUMMON_COST_BOX))),
            )
        if state == "ARENA_VICTORY":
            return ArenaSnapshot(return_point=self._locate_return(f))
        return ArenaSnapshot()

    def _read_power(self, frame: Image.Image, box) -> int | None:
        from wechat_helper.vision import Region

        region = Region(box[0] / W, box[1] / H, (box[2] - box[0]) / W, (box[3] - box[1]) / H)
        return self._power.read_int(frame, region)

    def _locate_return(self, frame: Image.Image) -> tuple[int, int] | None:
        x0, y0, x1, y1 = _RETURN_BAND
        band = np.asarray(frame.convert("L").crop(_RETURN_BAND))
        res = cv2.matchTemplate(band, self._return, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(res)
        if score < _RETURN_MIN:
            return None
        th, tw = self._return.shape
        return x0 + x + tw // 2, y0 + y + th // 2

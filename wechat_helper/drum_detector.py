# -*- coding: utf-8 -*-
"""擂鼓招募按钮上的「招募券 N/10」够不够招一次。只在商城页与招募结果页上算。

按钮上的字是居中的，券数位数一变图标就左右挪，所以先现找招募券图标，再读它右边。
**只看斜杠左边有几位，不认具体数字**：两位以上就是够 10 张。读不出返回 ``None``——
引擎拿它当「不点」：券不够时点下去会发生什么没见过（很可能弹花钻石补券的框）。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.text_recognizer import TextRecognizer, _segment
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_SHOTS = Path(__file__).resolve().parents[1] / "用户游戏截图" / "擂鼓招募"
#: 以下都是参考尺度 598×1116 上的像素框 (x0, y0, x1, y1)。
#: 两页按钮大小略有不同，图标各取各的（用商城页那份去配结果页只有 0.74）。
_ICONS = {
    "SHOP_RECRUIT": ("商城页.png", (120, 650, 144, 674)),
    "DRUM_RESULT": ("累计获得.png", (249, 1008, 273, 1032)),
}
#: 每一页找图标的范围；右边界同时是券数的右边界（按钮内侧）。
_BANDS = {
    "SHOP_RECRUIT": (90, 640, 236, 684),
    "DRUM_RESULT": (200, 996, 392, 1040),
}
_ICON_MIN = 0.80


@dataclass(frozen=True)
class DrumSnapshot:
    #: 券够招一次（≥10）。``None`` = 读不出。
    enough: bool | None = None


def _normalized(frame: Image.Image) -> Image.Image:
    frame = frame.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class DrumDetector:
    def __init__(self, icons: dict[str, np.ndarray], digits: TextRecognizer) -> None:
        self._icons = icons
        self._digits = digits

    @classmethod
    def build(cls) -> "DrumDetector":
        icons = {}
        for state, (name, box) in _ICONS.items():
            with Image.open(_SHOTS / name) as source:
                frame = _normalized(source)
            icons[state] = cv2.cvtColor(np.asarray(frame.crop(box)), cv2.COLOR_RGB2GRAY)
        return cls(icons, TextRecognizer.build())

    def detect(self, frame: Image.Image, state: str) -> DrumSnapshot:
        band = _BANDS.get(state)
        if band is None:
            return DrumSnapshot()
        x0, y0, x1, y1 = band
        rgb = np.asarray(_normalized(frame).crop(band))
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(
            cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), self._icons[state], cv2.TM_CCOEFF_NORMED))
        if score < _ICON_MIN:
            return DrumSnapshot()
        height, width = self._icons[state].shape
        text = rgb[max(y - 2, 0):y + height + 2, x + width:]
        chars = [self._digits._match(glyph.image) for glyph in _segment(text)]
        # 末尾必须是「/10」；斜杠认不出或认成别的都无所谓，只占一位。
        if len(chars) < 4 or chars[-2:] != ["1", "0"]:
            return DrumSnapshot()
        return DrumSnapshot(enough=len(chars) - 3 >= 2)

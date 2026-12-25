"""队伍黑名单：进了队、准备好了队长却迟迟不开，就一段时间内不再进这个人的队。

程序没有中文文字识别，所以「这个人」用招募列表里那一行**名字区域的灰度小图**当指纹：
点「加入」那一刻从列表上截下来存着，之后列表里同一个名字的行（名字像素一模一样）
对得上就跳过。等待页上队长的名字版式和招募列表不同，没法拿来比，所以指纹只能在
招募列表上取。

指纹取不到（那一块是空白）时返回 ``None``：既不会进黑名单，也不会误伤别人。
"""

from __future__ import annotations

import time
from typing import Callable

import cv2
import numpy as np
from PIL import Image

#: 名字区域相对「加入」按钮中心的位置（占整帧宽高的比例）。按招募频道截图量的：
#: 名字在按钮上方约 151 像素（帧高 1040 时），左缘在按钮中心左侧约 148 像素。
NAME_DX = -0.264
NAME_DY = -0.157
NAME_W = 0.164
NAME_H = 0.023
#: 名字区域上沿不能高于这个位置（占帧高比例），再往上是招募频道的标题栏。
MIN_NAME_TOP = 0.20
#: 取图时四周多留的像素（固定尺寸下），匹配时让指纹在这圈余量里滑动。
PAD = 4
INNER_SIZE = (92, 24)  # (宽, 高)
CROP_SIZE = (INNER_SIZE[0] + 2 * PAD, INNER_SIZE[1] + 2 * PAD)
#: 名字像素几乎一样才算同一个人；不同名字的相关性远低于这个数。
MATCH_THRESHOLD = 0.80
#: 这块图里的字迹太淡（接近纯色）就当取不到。
MIN_STD = 6.0

DEFAULT_BLACKLIST_SECONDS = 600.0


def name_crop(frame: Image.Image, button_center: tuple[int, int]) -> np.ndarray | None:
    """按「加入」按钮中心取这一行的名字区域（灰度、固定尺寸、带余量）。"""
    width, height = frame.size
    cx, cy = button_center
    left = cx + NAME_DX * width
    top = cy + NAME_DY * height
    box_w = NAME_W * width
    box_h = NAME_H * height
    pad_x = PAD * box_w / INNER_SIZE[0]
    pad_y = PAD * box_h / INNER_SIZE[1]
    box = (
        int(round(left - pad_x)),
        int(round(top - pad_y)),
        int(round(left + box_w + pad_x)),
        int(round(top + box_h + pad_y)),
    )
    # 名字区域被列表上沿（标题栏）压住的行不取：取到的是标题栏，不是名字。
    if box[0] < 0 or box[1] < MIN_NAME_TOP * height or box[2] > width or box[3] > height:
        return None
    gray = np.asarray(frame.convert("L").crop(box))
    if gray.size == 0:
        return None
    crop = cv2.resize(gray, CROP_SIZE, interpolation=cv2.INTER_AREA)
    inner = crop[PAD:-PAD, PAD:-PAD]
    if float(inner.std()) < MIN_STD:
        return None
    return np.ascontiguousarray(crop)


class TeamBlacklist:
    """带到期时间的指纹表。"""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        seconds: float = DEFAULT_BLACKLIST_SECONDS,
    ) -> None:
        self._clock = clock
        self._seconds = seconds
        self._entries: list[tuple[float, np.ndarray]] = []

    def add(self, crop: np.ndarray | None) -> bool:
        """加一条；取不到指纹返回 False。"""
        if crop is None:
            return False
        inner = np.ascontiguousarray(crop[PAD:-PAD, PAD:-PAD])
        self._entries.append((self._clock() + self._seconds, inner))
        return True

    def _purge(self) -> None:
        now = self._clock()
        self._entries = [e for e in self._entries if e[0] > now]

    def contains(self, crop: np.ndarray | None) -> bool:
        if crop is None:
            return False
        self._purge()
        for _, inner in self._entries:
            score = float(cv2.matchTemplate(crop, inner, cv2.TM_CCOEFF_NORMED).max())
            if score >= MATCH_THRESHOLD:
                return True
        return False

    def __len__(self) -> int:
        self._purge()
        return len(self._entries)

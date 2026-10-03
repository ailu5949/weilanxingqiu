# -*- coding: utf-8 -*-
"""英雄详情页上那颗「变身术」按钮在哪。**只在 `HERO_DETAIL` 页上调用。**

按钮出现在被点那一格的头顶，位置随格子变，所以不能当页面锚点，也不能照登记
坐标点——在己方棋盘那一大片里滑动找，找到了点圆心。

模板只取圆圈里面那块（两个箭头加剪影），不带下面的「变身术」三个字、也不带外圈：
按钮是半压在棋盘上的，四周是每一帧都不一样的英雄与特效。

**只有一张取材**（`用户游戏截图/三个新英雄/变身术_点了三星死亡骑士.png`）。在其余
618 张截图上最高 0.62，阈值取 0.75。
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.policy.transform_policy import HeroDetailSnapshot
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "状态" / "变身术按钮.png"

#: 纵向搜索范围（参考尺度的比例）：己方棋盘那一带，左右两侧都在内。
SEARCH_TOP, SEARCH_BOTTOM = 0.50, 0.85

DEFAULT_THRESHOLD = 0.75


class TransformButtonDetector:
    def __init__(self, template: np.ndarray, *, threshold: float = DEFAULT_THRESHOLD) -> None:
        self._template = template
        self._threshold = threshold

    @classmethod
    def build(cls, template_path: str | Path = DEFAULT_TEMPLATE) -> "TransformButtonDetector":
        # 中文路径下 cv2.imread 读不了，与 hero_detector 同样用 np.fromfile。
        data = np.fromfile(str(template_path), dtype=np.uint8)
        template = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        if template is None:
            raise ValueError(f"变身术按钮模板读不出来：{template_path}")
        return cls(template)

    def detect(self, frame: Image.Image) -> HeroDetailSnapshot:
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        gray = cv2.cvtColor(np.asarray(frame.convert("RGB")), cv2.COLOR_RGB2GRAY)
        height = gray.shape[0]
        top = int(height * SEARCH_TOP)
        band = gray[top : int(height * SEARCH_BOTTOM)]
        result = cv2.matchTemplate(band, self._template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < self._threshold:
            return HeroDetailSnapshot(button_point=None, score=float(score))
        h, w = self._template.shape
        return HeroDetailSnapshot(
            button_point=(x + w // 2, top + y + h // 2), score=float(score)
        )

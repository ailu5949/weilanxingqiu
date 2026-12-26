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

#: 面板立绘素材：`{英雄}.png`，彩色，从实拍面板的 (55,105)~(140,185) 裁。
DEFAULT_PORTRAIT_DIR = DEFAULT_TEMPLATE.parent / "变身面板"
#: 立绘的搜索框（参考尺度）。
_PORTRAIT_BOX = (30, 75, 175, 220)
#: 实拍：同一个英雄 ≥0.99，不同英雄 ≤0.40。
PORTRAIT_THRESHOLD = 0.75


class TransformButtonDetector:
    def __init__(self, template: np.ndarray, *, threshold: float = DEFAULT_THRESHOLD,
                 portraits: dict[str, np.ndarray] | None = None) -> None:
        self._portraits = dict(portraits or {})
        self._template = template
        self._threshold = threshold

    @classmethod
    def build(cls, template_path: str | Path = DEFAULT_TEMPLATE) -> "TransformButtonDetector":
        # 中文路径下 cv2.imread 读不了，与 hero_detector 同样用 np.fromfile。
        data = np.fromfile(str(template_path), dtype=np.uint8)
        template = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
        if template is None:
            raise ValueError(f"变身术按钮模板读不出来：{template_path}")
        portraits = {
            path.stem: cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
            for path in sorted(DEFAULT_PORTRAIT_DIR.glob("*.png"))
        }
        return cls(template, portraits=portraits)

    def _portrait(self, rgb: np.ndarray) -> str | None:
        left, top, right, bottom = _PORTRAIT_BOX
        window = cv2.cvtColor(rgb[top:bottom, left:right], cv2.COLOR_RGB2BGR)
        best, hero = PORTRAIT_THRESHOLD, None
        for name, portrait in self._portraits.items():
            score = float(cv2.matchTemplate(window, portrait, cv2.TM_CCOEFF_NORMED).max())
            if score >= best:
                best, hero = score, name
        return hero

    def detect(self, frame: Image.Image) -> HeroDetailSnapshot:
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        rgb = np.asarray(frame.convert("RGB"))
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        height = gray.shape[0]
        top = int(height * SEARCH_TOP)
        band = gray[top : int(height * SEARCH_BOTTOM)]
        result = cv2.matchTemplate(band, self._template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(result)
        if score < self._threshold:
            return HeroDetailSnapshot(button_point=None, score=float(score),
                                      hero=self._portrait(rgb), known=frozenset(self._portraits))
        h, w = self._template.shape
        return HeroDetailSnapshot(
            button_point=(x + w // 2, top + y + h // 2), score=float(score),
            hero=self._portrait(rgb), known=frozenset(self._portraits),
        )

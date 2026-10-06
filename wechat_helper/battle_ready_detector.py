# -*- coding: utf-8 -*-
"""战斗页顶部那颗「准备完成」（跳关机制，游戏 2026-10 更新）。

和部分队友打时，选完技能会先进一个**准备阶段**：顶上出现一条倒计时胶囊加一颗
「准备完成」，两个玩家名字下面都写着「准备中…」。点了它（或倒计时走完）才真正开打。

使用者 2026-10-06 的要求：**看到这个界面就先点「准备完成」，再去合成英雄和选技能。**

## 为什么要认，不能按坐标盲点

没有倒计时的时候，那个位置是战斗画面的上半部分——盲点下去可能碰到任何东西。
「认不出就不点」是这个项目一贯的规矩。

## 为什么用模板而不是颜色

那颗按钮是金黄圆角，而战斗页上金黄的东西很多（底部两颗按钮、右侧的技能六边形、
两边的王座）。模板认的是「准备完成」四个字加按钮的壳，与地图配色无关。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.vision import Region

REFERENCE_CLIENT_SIZE = (598, 1116)

#: 取材根目录。与各识别器一致：`parents[1]` 在 PyInstaller 下正好指向解包根。
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"

#: 那颗按钮在画面上的位置（参考尺度量出来的）。
BUTTON = Region(0.5769, 0.2724, 0.2124, 0.0484)
#: 在这一带里找它。给一点余量，顶栏的位置在不同层数上会差几像素。
SEARCH = Region(0.52, 0.245, 0.33, 0.105)
#: 认出来的门槛。
THRESHOLD = 0.80

_SOURCE = "合作补充/准备完成_倒计时.png"


def _to_reference(frame: Image.Image) -> Image.Image:
    if frame.size != REFERENCE_CLIENT_SIZE:
        return frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class BattleReadyDetector:
    """这一帧在不在「准备阶段」。"""

    def __init__(self, *, shot_root: Path | None = None) -> None:
        root = shot_root or DEFAULT_SHOT_ROOT
        with Image.open(root / _SOURCE) as source:
            frame = _to_reference(source.convert("RGB"))
        self._matcher = TemplateMatcher()
        self._matcher.register("准备完成", frame.crop(BUTTON.to_pixels(*frame.size)))

    def visible(self, frame: Image.Image) -> bool:
        """顶上那颗「准备完成」还在不在。

        **读不出就是不在**：这一支的误判代价不对称——没看见只是晚点开打（倒计时
        走完游戏自己会开），而看错了是在战斗画面上乱点。
        """
        found = self._matcher.locate(
            _to_reference(frame), "准备完成", SEARCH, threshold=THRESHOLD
        )
        return found is not None

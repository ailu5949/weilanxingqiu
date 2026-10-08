# -*- coding: utf-8 -*-
"""玩法大厅两条支线的识别：星球矿场还有没有扫荡次数、遗迹夺宝那颗圆按钮是哪张脸。

两处都**刻意不读数字**：

- 星球矿场「剩余次数:N/2次」里那个数**有次数时是绿的、为 0 时是红的**，所以看颜色
  就够了，不必为它做一套字模（与「可支付性看颜色不看数值」一字不差）。实测绿 0.187~
  0.253 对红 0.000，红 0.275~0.331 对绿 0.000，两簇之间什么都没有。
- 遗迹夺宝右下角那颗圆按钮轮流显示「扫荡」与「挑战」，跟着按钮走就行——与矿区底部
  那颗同一路数。**不去推算「今天扫过没有」**：推算要读进度，而按钮本身就是权威。

**位置要现量，不照登记坐标裁。** 使用者那几张截图窗口尺寸不同（622x1148 与 520x963），
缩到参考尺度之后内容还差着两三像素——微信小程序那条标题栏是固定像素高度，不随窗口
等比缩放。所以先用模板把「剩余次数」四个字找出来，再从它右边量；这与「难度行必须先按
形态量出本帧的实际位置」是同一条。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.vision import Region

#: 参考尺度，与别处一致。
REFERENCE_CLIENT_SIZE = (598, 1116)

#: 「剩余次数」那四个字在哪一带里找。给得宽是因为不同窗口尺寸会上下差几像素。
LABEL_SEARCH = Region(0.10, 0.72, 0.40, 0.09)
#: 认出标签才算数的门槛。实测五张截图 0.954~1.000。
LABEL_THRESHOLD = 0.85
#: 数字相对标签右沿的偏移（像素，参考尺度）。实测绿/红两簇在这一段里分得最开。
DIGIT_OFFSET = (26, 44)
#: 绿（还有次数）或红（用光了）的像素占比门槛。两簇是 0.187~0.331 对 0.000，
#: 所以这个数取在哪儿都一样——取 0.08 只是留足余量。
COLOUR_RATIO = 0.08

#: 遗迹夺宝右下角那颗圆按钮。
RELIC_BUTTON = Region(0.665, 0.822, 0.115, 0.068)
#: 「扫荡」比「挑战」高这么多才算数。两个词字形差得远，门槛不必苛刻。
RELIC_BUTTON_THRESHOLD = 0.70

_LABEL_SOURCE = ("玩法大厅/星球矿场_只点扫荡.png", (0.155, 0.763, 0.11, 0.020))
_RELIC_SOURCES = (
    ("扫荡", "玩法大厅/遗迹夺宝_可扫荡.png"),
    ("挑战", "玩法大厅/遗迹夺宝_已扫荡.png"),
)


#: 取材根目录。与各识别器一致：`Path(__file__).parents[1]` 在 PyInstaller 下
#: 正好指向解包根，素材路径一个字都不用改。
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"


def _to_reference(frame: Image.Image) -> Image.Image:
    """缩到参考尺度。**裁与比都必须在这上面做**，与 `star_detector._to_gray` 同一条。"""
    if frame.size != REFERENCE_CLIENT_SIZE:
        return frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


@dataclass(frozen=True)
class PlanetMineSnapshot:
    """星球矿场这一帧读出来的东西。"""

    #: 还有没有扫荡次数。**读不出是 `None`，不是 False**——那两件事要采取的行动
    #: 不同：读不出该去补素材，没次数该走人。
    sweeps_left: bool | None


@dataclass(frozen=True)
class RelicSnapshot:
    """遗迹夺宝这一帧读出来的东西。"""

    #: 那颗圆按钮现在是「扫荡」（True）还是「挑战」（False）；读不出是 `None`。
    can_sweep: bool | None


class PlayHallDetector:
    def __init__(self, *, shot_root: Path | None = None) -> None:
        root = shot_root or DEFAULT_SHOT_ROOT
        self._matcher = TemplateMatcher()
        name, (x, y, w, h) = _LABEL_SOURCE
        with Image.open(root / name) as source:
            frame = _to_reference(source.convert("RGB"))
        box = (
            round(x * frame.width), round(y * frame.height),
            round((x + w) * frame.width), round((y + h) * frame.height),
        )
        self._matcher.register("剩余次数标签", frame.crop(box))
        for 脸, 文件 in _RELIC_SOURCES:
            with Image.open(root / 文件) as source:
                f2 = _to_reference(source.convert("RGB"))
            self._matcher.register(f"遗迹按钮_{脸}", f2.crop(RELIC_BUTTON.to_pixels(*f2.size)))

    # ------------------------------------------------------------- 星球矿场

    def planet_mine(self, frame: Image.Image) -> PlanetMineSnapshot:
        ref = _to_reference(frame)
        found = self._matcher.locate(
            ref, "剩余次数标签", LABEL_SEARCH, threshold=LABEL_THRESHOLD
        )
        if found is None:
            # 标签都没找到，这一帧什么都别说。**绝不猜**：猜「还有次数」会一直点
            # 扫荡，猜「没有」会白跑一趟，而两者都没有正面证据。
            return PlanetMineSnapshot(sweeps_left=None)
        left, top, right, bottom = found.box
        patch = np.asarray(
            ref.crop((right + DIGIT_OFFSET[0], top, right + DIGIT_OFFSET[1], bottom))
        ).astype(int)
        if patch.size == 0:
            return PlanetMineSnapshot(sweeps_left=None)
        r, g, b = patch[..., 0], patch[..., 1], patch[..., 2]
        绿 = float(((g > r + 25) & (g > b + 25)).mean())
        红 = float(((r > g + 45) & (r > b + 45)).mean())
        if 绿 >= COLOUR_RATIO and 绿 > 红:
            return PlanetMineSnapshot(sweeps_left=True)
        if 红 >= COLOUR_RATIO and 红 > 绿:
            return PlanetMineSnapshot(sweeps_left=False)
        return PlanetMineSnapshot(sweeps_left=None)

    # ------------------------------------------------------------- 遗迹夺宝

    def relic(self, frame: Image.Image) -> RelicSnapshot:
        ref = _to_reference(frame)
        分 = {}
        for 脸 in ("扫荡", "挑战"):
            found = self._matcher.match_tolerant(
                ref, f"遗迹按钮_{脸}", RELIC_BUTTON, threshold=0.0, padding=0.02
            )
            分[脸] = found.score if found is not None else 0.0
        高 = max(分, key=分.get)
        if 分[高] < RELIC_BUTTON_THRESHOLD:
            return RelicSnapshot(can_sweep=None)
        return RelicSnapshot(can_sweep=高 == "扫荡")

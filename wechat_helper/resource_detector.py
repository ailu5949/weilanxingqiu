# -*- coding: utf-8 -*-
"""战斗资源识别：银币与召唤/强化费用的可支付性。

**核心发现：画面自己就标好了答案。** 买不起时，按钮上的费用数字会变成红色；
买得起时是白色。因此「能否支付」不需要读出数值，只要看费用数字的颜色即可——
这比数字识别稳得多（不受 K 缩写、字号、抗锯齿影响），也正好是
`policy.battle_policy.choose_battle_action` 需要的 `can_upgrade` / `can_summon`。

实测（`状态/银币_*.png` 三张截图的文件名即标注）：

===========================  ==========  ==========
截图                          强化红占比    召唤红占比
===========================  ==========  ==========
都足够（1.1K 银币）                 0.000       0.000
都不够（87 银币）                   0.062       0.087
强化不够、召唤够（264 银币）            0.062       0.000
普通战斗帧（201 银币）                0.000       0.000
===========================  ==========  ==========

阈值取 0.03，两类之间没有任何交叠。

**仍未实现：数值本身。** 银币与费用的具体数字需要数字识别
（`TextRecognizer`，见计划 Task 7），在此之前一律返回 ``None``，绝不猜测。
受影响的规则只有「召唤费用高于强化费用且强化可支付时必须先强化」——它需要
比较两个数值；其余基于可支付性的判断均可正常工作。

顺带记录两个会影响数字识别设计的画面事实：

- 数值超过千位会缩写为 ``1.0K``/``1.1K``/``2.1K``，无法得到精确值。好在
  缩写只出现在数值很大时，而那时必然买得起，精度不影响决策；
- 费用本身会随局内进度上涨（实测强化 100 → 200 → 1K，召唤 90 → 110）。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from wechat_helper.config import load_regions_config
from wechat_helper.vision import Region

#: 判定「费用数字为红色」的红色像素占比阈值（实测买得起 0.000、买不起 ≥0.062）。
DEFAULT_RED_THRESHOLD = 0.03


@dataclass(frozen=True)
class ResourceSnapshot:
    """一帧战斗画面中的资源状况。

    `coins`/`summon_cost`/`upgrade_cost` 为 ``None`` 表示「数值未识别」——
    数字识别尚未接入，此时不得据此做任何数值比较。
    """

    can_afford_summon: bool
    can_afford_upgrade: bool
    coins: int | None = None
    summon_cost: int | None = None
    upgrade_cost: int | None = None


def _red_ratio(frame: Image.Image, region: Region) -> float:
    """区域内红色文字像素占比：红色通道明显高于绿蓝两个通道。"""
    width, height = frame.size
    patch = np.asarray(frame.convert("RGB").crop(region.to_pixels(width, height))).astype(np.int16)
    red, green, blue = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
    mask = (red > 120) & (red - green > 60) & (red - blue > 60)
    return float(mask.mean())


class ResourceDetector:
    """从战斗画面判定召唤/强化是否买得起。"""

    def __init__(
        self,
        *,
        regions: dict[str, Region],
        red_threshold: float = DEFAULT_RED_THRESHOLD,
    ) -> None:
        for name in ("召唤费用", "强化费用"):
            if name not in regions:
                raise ValueError(f"区域配置缺少「{name}」，无法判定可支付性")
        self._regions = dict(regions)
        self._red_threshold = red_threshold

    @classmethod
    def build(cls, *, regions: dict[str, Region] | None = None, **options) -> "ResourceDetector":
        return cls(regions=regions if regions is not None else load_regions_config(), **options)

    def detect(self, frame: Image.Image) -> ResourceSnapshot:
        return ResourceSnapshot(
            can_afford_summon=not self._is_red(frame, "召唤费用"),
            can_afford_upgrade=not self._is_red(frame, "强化费用"),
            # 数值待 TextRecognizer 接入，未识别一律 None，绝不猜测。
            coins=None,
            summon_cost=None,
            upgrade_cost=None,
        )

    def _is_red(self, frame: Image.Image, region_name: str) -> bool:
        return _red_ratio(frame, self._regions[region_name]) >= self._red_threshold

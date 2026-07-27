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

**数值**由 :class:`~wechat_helper.text_recognizer.TextRecognizer` 读出；
读不出时如实返回 ``None``，绝不猜测。两个会影响使用方式的画面事实：

- 数值超过千位会缩写为 ``1.0K``/``1.1K``/``2.1K``，精确值不可得，此时
  数值为 ``None``。好在缩写只出现在数值很大时，那时必然买得起，可支付性
  仍由颜色给出，不影响决策；
- 费用会随局内进度上涨（实测强化 100 → 200 → 1K，召唤 90 → 110 → 380），
  不能当常量缓存。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from wechat_helper.config import load_regions_config
from wechat_helper.text_recognizer import TextRecognizer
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
        recognizer: TextRecognizer,
        red_threshold: float = DEFAULT_RED_THRESHOLD,
    ) -> None:
        for name in ("银币", "召唤费用", "强化费用"):
            if name not in regions:
                raise ValueError(f"区域配置缺少「{name}」，无法识别战斗资源")
        self._regions = dict(regions)
        self._recognizer = recognizer
        self._red_threshold = red_threshold

    @classmethod
    def build(
        cls,
        *,
        regions: dict[str, Region] | None = None,
        recognizer: TextRecognizer | None = None,
        **options,
    ) -> "ResourceDetector":
        return cls(
            regions=regions if regions is not None else load_regions_config(),
            recognizer=recognizer if recognizer is not None else TextRecognizer.build(),
            **options,
        )

    def detect(self, frame: Image.Image) -> ResourceSnapshot:
        return ResourceSnapshot(
            can_afford_summon=not self._is_red(frame, "召唤费用"),
            can_afford_upgrade=not self._is_red(frame, "强化费用"),
            coins=self._read(frame, "银币"),
            summon_cost=self._read(frame, "召唤费用"),
            upgrade_cost=self._read(frame, "强化费用"),
        )

    def _read(self, frame: Image.Image, region_name: str) -> int | None:
        return self._recognizer.read_int(frame, self._regions[region_name])

    def _is_red(self, frame: Image.Image, region_name: str) -> bool:
        return _red_ratio(frame, self._regions[region_name]) >= self._red_threshold

# -*- coding: utf-8 -*-
"""量出模拟器那圈壳（顶上那条标签栏）有多厚。

`client_inset` 是配置里唯一一个**必须实测才知道**的数：`GetClientRect` 到底
含不含那条标签栏，各家模拟器不一样。让人跑一次 `--window` 抄一行进配置当然
可以，但那是一步只要漏掉、后果就完全静默的手工步骤——坐标整体偏一条标题栏
的高度，而**点击照常 `executed`、日志一个字都看不出来**（「量出来的坐标要
换算回实际客户区」这个坑本项目犯过三次，每次都是这个表现）。

**但「猜一个数就用」是一贯禁止的**，所以要两条**互相独立**的判据同时成立：

1. **几何**：游戏画面宽高比固定，宽度不动、把高度减到「宽 ÷ 参考比值」，
   差出来的就是壳。这一条只用比例，不看一个像素。
2. **像素**：那个位置上必须真有一条**横向断层**——壳与游戏画面是两张完全
   不同的图，交界处必然是硬边。这一条只看像素，不知道比例是多少。

对不上就不裁、照旧告警。与坐骑技能「图标 + 波次缺一不放」是同一条。

**几何那一步永远给得出一个数**（只要画面比应有的高），所以真正的安全阀是
像素那一步：只有它说得出「那个位置上什么都没有」。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

#: 壳最多能占到画面的多少。标签栏是薄的；超过这个数多半说明**模拟器的分辨率
#: 本身就设错了**（左右也有壳、或者比例根本不对），该去改分辨率，而不是拿一个
#: 厚得离谱的边距把画面裁成「看起来比例对了」。
MAX_CHROME_RATIO = 0.15

#: 断层要落在反推出来那一行的正负几行内。半行的取整误差要放过，多了不行。
EDGE_ROW_TOLERANCE = 1

#: 断层强度至少要是「附近行间差」中位数的几倍。
EDGE_STRENGTH_RATIO = 3.0

#: 断层强度的绝对下限（0~255 灰阶上的平均行间差）。纯粹防噪：一整片平坦区域里
#: 中位数接近 0 时，任何微小起伏都能满足上面那个倍数。
EDGE_STRENGTH_FLOOR = 8.0

#: 在画面顶上多大一段里找断层。壳在最上面，没必要看整张图。
SEARCH_TOP_RATIO = 0.2


@dataclass(frozen=True)
class InsetMeasurement:
    """量的结果。`inset` 为 ``None`` 表示**不采信**，`reason` 说清楚为什么。"""

    inset: tuple[int, int, int, int] | None
    reason: str


def _row_differences(frame: Image.Image) -> np.ndarray:
    """相邻两行的平均灰度差。索引 y 处是「第 y 行与第 y-1 行」之差。"""
    gray = np.asarray(frame.convert("L"), dtype=np.float64)
    diff = np.zeros(gray.shape[0], dtype=np.float64)
    diff[1:] = np.abs(np.diff(gray, axis=0)).mean(axis=1)
    return diff


def measure_top_chrome(
    frame: Image.Image, reference: tuple[int, int]
) -> InsetMeasurement:
    """量一帧**未裁**的客户区截图，给出应设的内边距。"""
    width, height = frame.size
    target_height = round(width * reference[1] / reference[0])
    top = height - target_height

    if top <= 0:
        ratio = width / height
        if abs(ratio - reference[0] / reference[1]) <= 0.01:
            return InsetMeasurement(None, f"宽高比 {ratio:.4f} 本来就对，不用裁")
        # 画面比应有的还矮：左右也有壳，或者分辨率本身就设错了。
        return InsetMeasurement(
            None,
            f"反推不出上边距——画面 {width}x{height} 比应有的还矮，"
            "说明左右也有壳或者模拟器分辨率本身设错了，该去改分辨率",
        )

    if top > height * MAX_CHROME_RATIO:
        return InsetMeasurement(
            None,
            f"反推出来要裁掉 {top} 像素（占 {top / height:.0%}），厚得不像一条标签栏"
            "——多半是模拟器的分辨率设错了，该去改分辨率",
        )

    diff = _row_differences(frame)
    limit = max(int(height * SEARCH_TOP_RATIO), top + EDGE_ROW_TOLERANCE + 1)
    limit = min(limit, height)
    window = diff[1:limit]
    if window.size == 0:
        return InsetMeasurement(None, "画面太矮，量不了")

    median = float(np.median(window))
    # **只问反推出来那一行，不问「整条带里最强的是哪一行」。**
    #
    # 几何那一步已经指名了是哪一行，像素这一步要回答的只是「那一行上有没有一条
    # 硬边」。原先的写法是「带内最强的一行必须正好落在那儿」，而**游戏画面里
    # 本来就有比壳更硬的横边**：结算页顶部那条横幅实测行间差 206~255，而壳与
    # 画面的交界只有 12~198。于是谁在带内更强纯看首帧停在哪一页——实测 40 张
    # 实机底图各贴一条 37 像素的真壳，33 张（82%）被判成「没有断层」而拒绝裁边。
    # **「有时能过」比「一定过不去」难查得多**，而这个功能一旦不生效，后果是
    # 坐标整体偏一条标签栏、点击照常 `executed`、日志一个字都看不出来。
    低 = max(top - EDGE_ROW_TOLERANCE, 1)
    高 = min(top + EDGE_ROW_TOLERANCE, height - 1)
    peak = 低 + int(np.argmax(diff[低 : 高 + 1]))
    strength = float(diff[peak])
    if strength < max(median * EDGE_STRENGTH_RATIO, EDGE_STRENGTH_FLOOR):
        return InsetMeasurement(
            None,
            f"第 {top} 行上没有断层（那一行附近最强只有 {strength:.1f}，"
            f"周围中位数 {median:.1f}）——多出来的那 {top} 像素不像一条壳，不敢裁",
        )

    return InsetMeasurement(
        (0, top, 0, 0),
        f"量到顶上有 {top} 像素的壳（第 {top} 行是一条断层，"
        f"强度 {strength:.1f}、周围中位数 {median:.1f}）",
    )

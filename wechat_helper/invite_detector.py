# -*- coding: utf-8 -*-
"""邀请挂件与「战斗邀请」弹框的识别。判定在 `policy/invite_policy`。

## 挂件模板只取「合作邀请」四字

那行字后面跟着一个会变的计数（`合作邀请（1）`）。把计数框进去，来两条邀请时
模板就对不上了——表现是有邀请却检测不到，且不报错。

实测这个模板在取材页 1.000，在另外 12 张页面 ≤0.14。区分度 0.86 是本模块所有
决定的地基：程序会在 `UNKNOWN` 页面上也照它点下去（对「未知页面一律不点」的
一次有意破例），支撑破例的正是「点的依据是模板本身而不是坐标」。

**已知不足：挂件只有一张样本。** 它浮在右侧中部，Y 位置在别的页面上会不会变，
没有第二张能验证。变了就漏接——那是安全的方向（漏接只是不动），但要写下来，
别让日后排查时以为是检测坏了。

## 弹框里有几条，靠在三个固定行位上试「接受」

行距是量出来的定值（0.156），一屏最多 3 条。存在的行 0.937~1.000，不存在的行
0.000——这个差距大到不需要任何技巧。

**每条的层数由 `invite_layer_reader` 读**，读出来跟着 `accept_points` 一起交出去，
两者**长度严格对齐**：下游拿下标去索引坐标，错一位就是接了另一条——而那一条恰恰
是被筛掉的。所以读不出的那一条填 `None`，不是跳过。

层数曾经整个不读（"本期不按难度筛选、接第一条"），因为它是游戏里的**第三套数字**
（浅底棕字）：战斗页那套白/红字模的掩码会把它整个滤掉，难度弹框那 25 层的字模又
是深底浅字且做的是整块层名。现在单独做了一套，见 `invite_layer_reader`。
"""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.invite_policy import BLIND_STATES, InviteSnapshot
from wechat_helper.vision import Region

logger = logging.getLogger(__name__)

DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"

#: 弹框页的状态名。只有在这一页才去数「接受」按钮。
DIALOG_STATE = "BATTLE_INVITE_DIALOG"

_WIDGET_SOURCE = "接受组队邀请/01非战斗页面，右侧中部都有可能弹出合作邀请.png"
_DIALOG_SOURCE = "接受组队邀请/02点击弹出的合作邀请提示，进入被邀请列表.png"

#: 挂件上「合作邀请」四个字。**刻意不含后面那个会变的计数**。
WIDGET_REGION = Region(0.775, 0.635, 0.128, 0.032)

#: 挂件的点击落点用整条挂件的中心，不是那四个字的中心。
WIDGET_CLICK_REGION = Region(0.762, 0.628, 0.230, 0.044)

#: 弹框里**第一条**的「接受」。其余行由 `_ROW_STEP` 往下推。
ACCEPT_REGION = Region(0.690, 0.232, 0.165, 0.045)

#: 相邻两条的行距（相对高度）。一屏最多 3 条。
_ROW_STEP = 0.156
_MAX_ROWS = 3

#: 弹框右上角红叉。**只当点击目标，不当锚点**——队长那个「组队邀请」列表用的是
#: 同一张红叉图（实测 0.989），拿它做识别等于把区分度让出去。
CLOSE_REGION = Region(0.865, 0.112, 0.095, 0.050)

#: 挂件的分数线。实测在取材页 1.000、别处 ≤0.14，取 0.85 两头都留足余量。
_WIDGET_MIN_SCORE = 0.85
#: 「接受」的分数线。实测存在 0.937~1.000、不存在 0.000。
_ACCEPT_MIN_SCORE = 0.80
#: 搜索余量。挂件那一处放宽一点：它是滑出来的浮层，位置未必每次都分毫不差。
_PADDING = 0.02
_WIDGET_PADDING = 0.03


def _crop(root: Path, name: str, region: Region) -> Image.Image:
    with Image.open(root / name) as image:
        frame = image.convert("RGB")
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return frame.crop((left, top, right, bottom))


def _centre(region: Region, frame: Image.Image) -> tuple[int, int]:
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return (left + right) // 2, (top + bottom) // 2


class InviteDetector:
    """认「有没有人邀请我」，以及弹框里那几条的「接受」在哪。"""

    def __init__(
        self,
        *,
        shot_root: Path | None = None,
        widget_min_score: float = _WIDGET_MIN_SCORE,
        accept_min_score: float = _ACCEPT_MIN_SCORE,
        layer_reader=None,
    ) -> None:
        self._widget_min_score = widget_min_score
        self._accept_min_score = accept_min_score
        #: 读每一条的层数（`invite_layer_reader.InviteLayerReader`）。
        #:
        #: **`None` = 不读，于是 `layers` 是空的、筛选筛不出任何东西**。这不是
        #: 「筛选关掉了」而是「这一路没接上」——两者对结果的影响相同，但装配层
        #: 漏接时必须看得出来，所以空元组与「全是 None」刻意分得开。
        self._layer_reader = layer_reader
        self._matcher = TemplateMatcher()
        root = shot_root or DEFAULT_SHOT_ROOT
        self._matcher.register("邀请挂件", _crop(root, _WIDGET_SOURCE, WIDGET_REGION))
        self._matcher.register("邀请接受按钮", _crop(root, _DIALOG_SOURCE, ACCEPT_REGION))

    def detect(self, frame: Image.Image, *, state: str) -> InviteSnapshot:
        """`state` 决定这一帧检测什么。

        战斗中与已匹配到队友的页面上**连模板匹配都不做**——省的不只是算力，
        更是不给误报机会：那些页面上接受邀请等于白赔一张已经扣掉的挑战票。
        """
        if state in BLIND_STATES:
            return InviteSnapshot()

        if state == DIALOG_STATE:
            points = self._accept_points(frame)
            return InviteSnapshot(
                accept_points=points,
                layers=self._layers(frame, len(points)),
                close_point=_centre(CLOSE_REGION, frame),
            )

        detection = self._matcher.match_tolerant(
            frame, "邀请挂件", WIDGET_REGION, threshold=0.0, padding=_WIDGET_PADDING
        )
        score = detection.score if detection is not None else 0.0
        if score < self._widget_min_score:
            return InviteSnapshot()
        logger.debug("认出邀请挂件（%.3f）", score)
        return InviteSnapshot(
            widget_present=True, widget_point=_centre(WIDGET_CLICK_REGION, frame)
        )

    def _layers(self, frame: Image.Image, rows: int) -> tuple[str | None, ...]:
        """读每一条的层名，**长度与「接受」按钮数严格对齐**。

        对齐这件事不能交给下游去猜：`pick_invite_row` 拿下标去索引
        `accept_points`，错一位就是**接了另一条**——而那一条恰恰是被筛掉的。
        所以这里按行号逐条读，读不出的那一条填 `None` 而不是跳过。
        """
        if self._layer_reader is None or rows == 0:
            return ()
        return tuple(self._layer_reader.read_row(frame, row) for row in range(rows))

    def _accept_points(self, frame: Image.Image) -> tuple[tuple[int, int], ...]:
        points: list[tuple[int, int]] = []
        for index in range(_MAX_ROWS):
            region = Region(
                ACCEPT_REGION.x,
                ACCEPT_REGION.y + index * _ROW_STEP,
                ACCEPT_REGION.width,
                ACCEPT_REGION.height,
            )
            detection = self._matcher.match_tolerant(
                frame, "邀请接受按钮", region, threshold=0.0, padding=_PADDING
            )
            score = detection.score if detection is not None else 0.0
            if score < self._accept_min_score:
                # 一屏的邀请是自上而下连续排的，中间不会空一行。碰到第一个
                # 不存在的就可以停——继续往下试只会把噪声当成第 3 条。
                break
            points.append(_centre(region, frame))
        return tuple(points)

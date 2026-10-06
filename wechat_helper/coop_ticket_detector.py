# -*- coding: utf-8 -*-
"""合作待机页左上角那个「可领取」图标：现在有没有票可领。

有票可领时图标右上角挂一颗**红点**；领完之后图标变成灰色倒计时（`01:59:46`），
红点消失。使用者 2026-10-06 要的：路过合作待机页时顺手领掉。

## 看红点，不认图标，也不读数字

与「剩余次数看颜色不看数字」「可支付性看颜色不看数值」同一条：红点是整个画面里这个
位置上唯一会出现的纯红色，**有 167~244 个红像素，没有是 0，中间什么都没有**
（小程序 171、app 244、另一张待机页 167；没有红点的三张全是 0）。门槛取 60，两侧各
留出一大截。

## 只在合作待机页上调用

颜色判据换一页就会给出确信的错答（`reforge_detector` 栽过，首页判成「皇冠」）。
调用方只在 `COOP_IDLE` 上算它；`tests/test_coop_ticket.py` 另外把全部截图扫一遍，
确认别的页面读不出红点。

## 位置与两种画面

红点的框是参考尺度 598x1116 上的比例。小程序与 9:16 app 两种画面经过各自的
归一化之后，这个图标的位置一致（标题栏同样高），实测红点中心 (0.147, 0.222~0.228)。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

#: 红点所在的框（参考尺度的比例）。只框着那颗红点，不带图标本体，也不带下面的
#: 「可领取」三个字或倒计时。
RED_DOT = Region(0.12, 0.205, 0.06, 0.045)

#: 红点至少要有多少个红像素。见模块说明：有 167~244、没有 0。
MIN_RED_PIXELS = 60

#: 「红」的判据：R 高、G 与 B 低。图标本体是米黄与棕色，倒计时是白字，都够不着。
_R_MIN, _GB_MAX = 190, 90


@dataclass(frozen=True)
class CoopTicketSnapshot:
    """合作待机页这一帧读出来的东西。"""

    #: 有没有票可领（红点在不在）。
    claimable: bool


class CoopTicketDetector:
    def detect(self, frame: Image.Image) -> CoopTicketSnapshot:
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        w, h = REFERENCE_CLIENT_SIZE
        x0, y0 = int(RED_DOT.x * w), int(RED_DOT.y * h)
        x1, y1 = int((RED_DOT.x + RED_DOT.width) * w), int((RED_DOT.y + RED_DOT.height) * h)
        patch = np.asarray(frame.convert("RGB"))[y0:y1, x0:x1].astype(int)
        red = (patch[..., 0] > _R_MIN) & (patch[..., 1] < _GB_MAX) & (patch[..., 2] < _GB_MAX)
        return CoopTicketSnapshot(claimable=int(red.sum()) >= MIN_RED_PIXELS)

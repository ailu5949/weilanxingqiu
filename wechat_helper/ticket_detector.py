# -*- coding: utf-8 -*-
"""顶栏那个「29/30」左边的数：还剩几张合作券（使用者管它叫**队长票**）。

## 它是队长的成本，队员不花

`MEMBER_WAITING` 那一页的锚点就写着「合作券由队长提供」——所以票不够时，
「改当队员」是一条真的走得通的退路，而不是换个姿势继续耗同一样东西。
一局扣 1 张（「挑战」按钮上印着 `🎫 1`），因此**少于 1 张就开不了局**。

## 只在四个页面上读得出，而这不是缺陷

    COOP_IDLE / TEAM_LOBBY_EMPTY / TEAM_READY / MEMBER_WAITING

与体力那四页相同——顶栏本来就是同一条，两个数并排画着。实测这四页 13/13 都
读得出，其余 22 类页面 **0 误读**。

**「别处读不出」是要断言的性质，不是顺带的**：区域按像素定，别的页面同一位置
画着别的东西；那儿要是恰好切出几个数字，程序就会拿一个凭空的票数去决定「还当
不当队长」——**读出一个确定的错数，比读不出来危险得多**（难度层那次已经吃过
一模一样的亏）。有一条测试扫全部截图守着它。

## 为什么不扩 `lobby_detector`

那个识别器只服务 `TEAM_READY`（点「挑战」之前最后一道保险），而这道新闸要在
**点「开始挑战」之前**就判——那时人还在 `COOP_IDLE`。两个消费者、两套页面，
共用一个识别器只会让「它到底在哪几页有效」说不清楚。**区域配置仍是同一个**
（`挑战票券`），那才是真正该共用的东西：改了位置两边一起对。

## 斜杠不能切进来

顶栏印的是「29/30」，斜杠左边才是拥有量。斜杠不是数字，连它一起切会让整段
读不出（`text_recognizer` 对认不出的字形一律返回 ``None``，绝不猜）。
"""
from __future__ import annotations

import logging

from PIL import Image

from wechat_helper.text_recognizer import TextRecognizer
from wechat_helper.vision import Region

logger = logging.getLogger(__name__)

#: 顶栏露出来的四个页面。别处没有这个数。
TICKET_STATES = frozenset(
    {"COOP_IDLE", "TEAM_LOBBY_EMPTY", "TEAM_READY", "MEMBER_WAITING"}
)

#: 区域名。**与 `lobby_detector` 共用同一个**——位置只该有一处定义。
TICKET_REGION_NAME = "挑战票券"


class TicketDetector:
    """读顶栏那个票数；读不出返回 ``None``。"""

    def __init__(self, *, recognizer: TextRecognizer, region: Region) -> None:
        self._recognizer = recognizer
        self._region = region

    @classmethod
    def build(cls, *, regions=None) -> "TicketDetector":
        from wechat_helper.config import load_regions_config

        regions = regions if regions is not None else load_regions_config()
        if TICKET_REGION_NAME not in regions:
            raise ValueError(f"区域配置缺少：{TICKET_REGION_NAME}")
        return cls(
            recognizer=TextRecognizer.build(), region=regions[TICKET_REGION_NAME]
        )

    def read(self, frame: Image.Image) -> int | None:
        """读这一帧的票数。**读不出是正常状态**，不记警告。

        调用方只在 `TICKET_STATES` 里的页面上调它；即便调错了页面，这里也只会
        返回 ``None``——那是本模块最要紧的性质，有测试扫全部截图守着。
        """
        return self._recognizer.read_int(frame, self._region)

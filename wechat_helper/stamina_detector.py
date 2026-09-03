# -*- coding: utf-8 -*-
"""顶栏那个鸡腿数字：还剩多少体力。

## 只在四个页面上读得出，而这不是缺陷

    COOP_IDLE / TEAM_LOBBY_EMPTY / TEAM_READY / MEMBER_WAITING

顶栏只在合作模式这一段露出来，别处根本没有这个数。实测：这四页 13/13 都读得
出（109~4820），其余 22 类页面 0 误读。

**「别处读不出」是要断言的性质，不是顺带的**。区域按像素定，别的页面同一位置
画着别的东西；那儿要是恰好切出几个数字，程序就会拿一个凭空的体力去做判断
——**读出一个确定的错数，比读不出来危险得多**（难度层那次已经吃过一模一样的
亏）。所以调用方拿到 ``None`` 时应当沿用上一次的读数，而不是当成 0。

## 跨页记住由上层负责

队员点「加入」是在**招募频道**，那一页读不到。所以读数要跨页缓存并按恢复速度
补估——那是 `policy.stamina_policy.StaminaTracker` 的事，本模块只负责「这一帧
读到了什么」。

## 掩码用深底白字那套

顶栏是深色胶囊上的白字，与战斗页的银币同族，用 `TextRecognizer` 的默认掩码。
矿区商店那行「今日可购买」是浅底深字，要用 `dark_digit_mask`——**游戏里两套
数字并存，加新读数点之前先确认该用哪套**。
"""
from __future__ import annotations

import logging

from PIL import Image

from wechat_helper.text_recognizer import TextRecognizer
from wechat_helper.vision import Region

logger = logging.getLogger(__name__)

#: 顶栏露出来的四个页面。别处没有这个数。
STAMINA_STATES = frozenset(
    {"COOP_IDLE", "TEAM_LOBBY_EMPTY", "TEAM_READY", "MEMBER_WAITING"}
)

#: 这几页上「读不出」**有已知的良性成因**，不该当成异常留档。
#:
#: 合作待机页在彩虹层上会顶着一条「本层波数 N波」的横幅，正好压住顶栏那个数字
#: （实机 2026-08-24，彩虹5层）。读不出本来就按「够用」处理、值也由
#: `StaminaTracker` 跨页记着，所以行为无碍——坏的只是那条告警：它把一件不用查
#: 的事报成了要查的事，而真正的异常会淹在里面。
#:
#: **不是整页停读**：`Windows图2_合作模式待机.png` 在同一页上读得出 4820（有测试
#: 钉着），横幅只在有「本层波数」的层上出现。整页停读会把没横幅时的读数一起丢掉，
#: 而那是队长路线上「点下去要花体力」之前最早的一个读数点。
STAMINA_OVERLAY_STATES = frozenset({"COOP_IDLE"})

#: 鸡腿图标右边那块。左边紧挨着挑战票的「29/30」——**不能连它一起切进来**，
#: 那个斜杠不是数字，整段会读不出。右边留够四位数（实测最大 4820）。
STAMINA_REGION = Region(188 / 598, 66 / 1116, 64 / 598, 30 / 1116)


class StaminaDetector:
    """读顶栏那个鸡腿数字；读不出返回 ``None``。"""

    def __init__(self, *, recognizer: TextRecognizer, region: Region = STAMINA_REGION) -> None:
        self._recognizer = recognizer
        self._region = region

    @classmethod
    def build(cls, **options) -> "StaminaDetector":
        return cls(recognizer=TextRecognizer.build(), **options)

    def read(self, frame: Image.Image) -> int | None:
        """读这一帧的体力。**读不出是正常状态**，不记警告。

        调用方只在 `STAMINA_STATES` 里的页面上调它；即便调错了页面，这里也
        只会返回 ``None``——那是本模块最要紧的性质，有测试扫全部截图守着。
        """
        return self._recognizer.read_int(frame, self._region)

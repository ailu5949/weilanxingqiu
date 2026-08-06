# -*- coding: utf-8 -*-
"""结算页这一帧点什么：领双倍奖励，还是直接返回。纯逻辑，不含图像识别。

使用者拍板的三条（2026-08-06）：

1. 开了双倍、**而且看得见**那颗按钮 → 点它领取；
2. 开了双倍、但看不见那颗按钮 → 直接返回；
3. 没开双倍 → 直接返回。

第 2 条是这次新加的，因为**双倍奖励每天有领取次数**（页面上写着「今日剩余
次数：2/2」），次数用完之后那颗按钮**整个消失**、「返回」从右侧挪到正中并且
变大。原先的实现只看配置开关不看画面，于是次数用完之后每局都往空处点一下，
再把「本局已领」置位——白点一次、日志上还写着 executed。

**看不见就当没有，不去推算「今天还剩几次」。** 页面上那行「今日剩余次数」是
读得出的，但按钮在不在本来就是更直接的判据，与「跟着矿区底部那颗按钮走、
不去推算该收矿还是该雇佣」是同一条。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ResultAction(Enum):
    """结算页这一帧的动作。"""

    #: 点「双倍奖励」。
    CLAIM_DOUBLE = "claim_double"
    #: 点「返回」回大厅。
    RETURN = "return"


@dataclass(frozen=True)
class ResultSnapshot:
    """结算页底部那一条的识别结果。

    两个点都是**客户区像素**，由检测层换算好。为 ``None`` 表示这一帧没找到：
    双倍奖励为 ``None`` 是**正常状态**（次数用完），返回为 ``None`` 才是识别
    出了问题——那时调用方退回登记的固定坐标。
    """

    double_reward_point: tuple[int, int] | None = None
    back_point: tuple[int, int] | None = None


def next_result_action(
    *,
    claim_double_reward: bool,
    already_claimed: bool,
    snapshot: ResultSnapshot | None,
) -> ResultAction:
    """胜利结算页这一帧该做什么。

    `snapshot` 为 ``None``（检测器没接上，或这一帧没识别）时按「看不见」处理
    ——**宁可少领一次双倍，也不往一个不知道在哪的位置点**。
    """
    if not claim_double_reward or already_claimed:
        return ResultAction.RETURN
    if snapshot is None or snapshot.double_reward_point is None:
        return ResultAction.RETURN
    return ResultAction.CLAIM_DOUBLE

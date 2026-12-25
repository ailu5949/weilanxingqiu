# -*- coding: utf-8 -*-
"""结算页这一帧点什么：领双倍奖励，还是直接返回。纯逻辑，不含图像识别。

判定顺序（自上而下、命中即止）：

0. **有宝箱就先开箱，左右各开一次。** 彩虹层打赢时自己头像下面会多一个
   宝箱，不先开它，点「返回」没有任何反应（使用者实测：开箱后约 5 秒动画，
   动画完了才管用）。而「返回」没有点击预算，漏掉这一步就是一个劲点返回、
   永远回不去匹配页。

   **己方在左还是在右取决于当队长还是当队员**，这一层不去推算它——两个
   几何落点都给，两个都点一遍（点到队友那边没有任何副作用，使用者确认）。
   **每一侧只开一次**：`chest_opened_left`/`chest_opened_right` 由调用方
   传入，本局确认成功点过的那一侧不再重复产生开箱动作，否则只要这一帧
   还看得见箱子（哪怕只是动画没播完、模板仍然命中）就会每帧点一次、
   永远不停——这正是实机故障的根因。

其余三条是使用者拍板的（2026-08-06）：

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

    #: 点自己头像下面那个宝箱（左侧落点）。**排在最前**——不先开它，别的都点不动。
    OPEN_CHEST_LEFT = "open_chest_left"
    #: 同上，右侧落点。左边开完了才轮到它。
    OPEN_CHEST_RIGHT = "open_chest_right"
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
    #: 彩虹层打赢时自己头像下面那个宝箱，左右两个几何落点。都为 ``None``
    #: 表示这一页没有箱子（正常状态）。
    #:
    #: **两个点一起给、一起为 None**：己方在左还是在右取决于当队长还是
    #: 当队员，识别层分不清哪一侧才是自己的，索性两个都给、两个都点一遍
    #: （点到队友那边没有任何副作用）。
    #:
    #: **不先开它，点「返回」没有任何反应**（使用者实测：开箱后有约 5 秒动画，
    #: 动画完了「返回」才管用）。而「返回」这个动作没有点击预算，漏掉这一步的
    #: 表现是一个劲点返回、永远回不去匹配页。
    chest_point_left: tuple[int, int] | None = None
    chest_point_right: tuple[int, int] | None = None
    #: 队友头像右侧那个点赞的大拇指（合作、保卫宠物的结算页都有）；这一帧没有就是 ``None``。
    like_point: tuple[int, int] | None = None


def next_result_action(
    *,
    claim_double_reward: bool,
    already_claimed: bool,
    snapshot: ResultSnapshot | None,
    chest_opened_left: bool = False,
    chest_opened_right: bool = False,
) -> ResultAction:
    """胜利结算页这一帧该做什么。

    `snapshot` 为 ``None``（检测器没接上，或这一帧没识别）时按「看不见」处理
    ——**宁可少领一次双倍，也不往一个不知道在哪的位置点**。

    `chest_opened_left`/`chest_opened_right` 是本局**已经确认点成功**的那
    一侧——由调用方（状态机）在 `notify_result` 回填执行成功后才置位，传进
    来维持只是纯粹地读。**已经开过的那一侧不再产生开箱动作**，哪怕这一帧
    `snapshot` 仍然报告那个点非 `None`（动画没播完、模板仍然命中）：这正是
    实机「每帧点一次、永远不停」故障的根因——原先只要看得见箱子就点，
    没有任何「这一侧已经点过」的记忆。
    """
    # **宝箱排在最前，先左后右。** 彩虹层打赢时自己头像下面会多一个宝箱，
    # 不先把它开了，点「返回」没有任何反应（使用者实测：开箱后有约 5 秒动画，
    # 动画完了才管用）。而「返回」这个动作没有点击预算，漏掉这一步就是一个劲
    # 点返回、永远回不去匹配页——与「加入按钮连点 11 下」同一类。
    if snapshot is not None:
        if snapshot.chest_point_left is not None and not chest_opened_left:
            return ResultAction.OPEN_CHEST_LEFT
        if snapshot.chest_point_right is not None and not chest_opened_right:
            return ResultAction.OPEN_CHEST_RIGHT

    if not claim_double_reward or already_claimed:
        return ResultAction.RETURN
    if snapshot is None or snapshot.double_reward_point is None:
        return ResultAction.RETURN
    return ResultAction.CLAIM_DOUBLE

# -*- coding: utf-8 -*-
"""接受战斗邀请的纯逻辑决策。不含任何图像识别代码。

使用者要的：

    「在合作模式下增加一个接受战斗邀请的开关。理论上如果开了这个开关，那么在
      系统中的任意操作界面，只要不是战斗中的场景，都有可能被邀请……则应该点击
      进去接受组队邀请，并且作为队员开始战斗。」

## 邀请挂件是浮层，不是某个页面的内容

这是本模块与矿鼠之家气泡最大的不同。气泡属于主城，所以做成主城快照的一个字段；
而邀请挂件会盖在**任意**非战斗页面上，因此由 runner 每帧单独检测一次，与页面状态
并列，不挂在任何一个状态下。

## 三条优先级，都由使用者拍板

- **队长优先**：「当队长」开着时完全不看邀请；
- **邀请压过队员抢队**：邀请限时且当场就有队，而抢队可能空转很久；
- **邀请压过采矿**：邀请限时，矿的计时器 1~5 小时。

## 按难度筛选，三条规则也都是使用者拍板的

1. **复用队员那份难度层名单**，不另配一份——接邀请就是以队员身份开打，两份不
   一致时没有任何提示；
2. **一层都不勾 = 不限难度，接第一条**，与队员路线「勾了 `[]` 就是我要不限」
   同一条；
3. **层数读不出就跳过那一条**——筛选的本意就是「只进勾了的层」，读不出还接
   等于筛选形同虚设。宁可少接一条，也不进一个不知道是哪层的副本。

挑中的是**最靠上**那条合的：列表自上而下就是游戏给的顺序，没有别的偏好可依据。
一条都不合就关掉弹框走人，别在这一页耗着。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class InviteAction(Enum):
    """这一帧对邀请做什么。"""

    #: 点右侧那个「合作邀请（N）」挂件，打开弹框。
    OPEN_DIALOG = "打开战斗邀请弹框"
    #: 点弹框里第一条的「接受」。
    ACCEPT = "接受战斗邀请"
    #: 点弹框右上角红叉关掉它。
    CLOSE = "关掉战斗邀请弹框"


#: 这些页面上**不检测**邀请挂件，正是使用者说的那两类。
#:
#: 战斗中与已经匹配到队友的页面，中途离开等于白赔一张**已经扣掉**的挑战票。
#: 这与合作模式那条「票在开局时就扣掉了」是同一个事实的两处后果。
BLIND_STATES = frozenset(
    {
        # 战斗中
        "BATTLE",
        "BOSS_CHEST",
        "UPGRADE_SELECTION",
        "UPGRADE_BONUS_SELECTION",
        "SINGLE_CARD_POPUP",
        "HERO_DETAIL",
        # 已匹配到队友
        "TEAM_READY",
        "MEMBER_WAITING",
    }
)

#: 一轮里最多点几下。点满就放弃，等下一个检测间隔再看。
#:
#: 挡的是两种没有反馈的循环：队伍已满／邀请过期时反复点同一个「接受」；以及挂件
#: 底下压着别的弹框时，点挂件 → 落在弹框外面把它关掉 → 下一帧再点。后者与
#: `MINE_HOME` 那一课同源——模板匹配对亮度线性变化免疫，被压暗的挂件照样高分。
MAX_INVITE_ATTEMPTS = 5


@dataclass(frozen=True)
class InviteSnapshot:
    """邀请这一帧的可操作内容，由视觉层产出。

    挂件与弹框两件事装在同一个快照里，因为它们在流程上是一根链条的两截，
    而且同一帧里只可能有其中一截。
    """

    #: 右侧中部那个「合作邀请（N）」挂件在不在。
    widget_present: bool = False
    #: 挂件的点击坐标。
    widget_point: tuple[int, int] | None = None
    #: 弹框里每一条的「接受」坐标，自上而下。弹框没开时为空。
    accept_points: tuple[tuple[int, int], ...] = ()
    #: 每一条的层名（`第N层`／`彩虹N层`），与 `accept_points` **一一对应**。
    #: 读不出来的那一条是 `None`；整个读不出（没接识别器）时为空元组。
    #:
    #: 空元组与「全是 None」不是一回事：前者是「这一路没接上」，后者是「接上了
    #: 但这一屏都没读出来」。两者对筛选的含义相同（都筛不出），但对排查完全不同。
    layers: tuple[str | None, ...] = ()
    #: 弹框右上角红叉的坐标。
    close_point: tuple[int, int] | None = None


def invites_apply(
    *, accept_enabled: bool, coop_enabled: bool, play_as_captain: bool
) -> bool:
    """这次运行到底要不要理会邀请。

    三个条件都与**配置**有关、与当前画面无关，所以单独成一个函数：调用方每帧
    都要问一次「要不要检测挂件」，而那是个纯配置问题，不该混进逐帧的状态判断里。
    """
    return accept_enabled and coop_enabled and not play_as_captain


def pick_invite_row(
    *, snapshot: InviteSnapshot | None, wanted: tuple[str, ...] = ()
) -> int | None:
    """这一屏里接哪一条（下标），一条都不合就返回 ``None``。

    三条规则，都由使用者拍板：

    1. **一层都不勾 = 不限难度，接第一条。** 与队员路线「配了 `[]` 就是我要不限」
       同一条——那边空配置整段跳过难度筛选，这边等价于「谁来都接」；
    2. **层数读不出就跳过那一条。** 筛选的本意就是「只进勾了的层」，读不出还接
       等于筛选形同虚设。宁可少接一条，也不进一个不知道是哪层的副本；
    3. 合的挑**最靠上**那条。列表自上而下就是游戏给的顺序，没有别的偏好可依据。

    这里刻意**不看** `accept_points` 的长度：对不齐是装配层的错，而让策略层
    去容忍它，只会把那个错误藏起来（调用方另有断言守着两者等长）。
    """
    if snapshot is None:
        return None
    if not snapshot.accept_points:
        return None
    if not wanted:
        return 0
    for index, layer in enumerate(snapshot.layers[: len(snapshot.accept_points)]):
        if layer is not None and layer in wanted:
            return index
    return None


def next_invite_action(
    *,
    state: str,
    snapshot: InviteSnapshot | None,
    attempts: int,
    max_attempts: int = MAX_INVITE_ATTEMPTS,
    daily_limit_reached: bool = False,
    wanted_layers: tuple[str, ...] = (),
) -> InviteAction | None:
    """这一帧对邀请做什么。``None`` 表示不做。

    `attempts` 是本轮已经点过几下（由调用方按**执行结果**计数，不是按意图产生
    ——门控拒绝时那一下根本没发出去）。

    **`UNKNOWN` 页面上照样检测挂件**，这是对「未知页面一律不点」的一次有意破例。
    挂件浮在任意非战斗页面上，而那些页面很多不在签名表里（活动页、商城、邮件……），
    只在认得出的页面上检测等于让功能在最常触发的场合完全不工作。破例是安全的，
    因为**点的依据是模板本身而不是坐标**：挂件模板在取材页 1.000、在另外 12 张
    页面 ≤0.14，比多数页面锚点还硬。兜底是上面那个 `max_attempts`。
    """
    if snapshot is None or state in BLIND_STATES:
        return None

    if state == "BATTLE_INVITE_DIALOG":
        # 弹框已经开着。四种情况都该退出去，而不是把它晾在那儿挡住别的流程：
        # 一条都没有、点满了还在这一页、打满了每天局数，以及**没有一条是勾了
        # 的层**。最后这一条是难度筛选的落点：筛不出就走人，别在这一页耗着。
        if (
            not snapshot.accept_points
            or attempts >= max_attempts
            or daily_limit_reached
            or pick_invite_row(snapshot=snapshot, wanted=wanted_layers) is None
        ):
            return InviteAction.CLOSE if snapshot.close_point else None
        return InviteAction.ACCEPT

    if daily_limit_reached or attempts >= max_attempts:
        return None
    if snapshot.widget_present and snapshot.widget_point is not None:
        return InviteAction.OPEN_DIALOG
    return None

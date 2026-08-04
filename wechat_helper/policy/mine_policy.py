# -*- coding: utf-8 -*-
"""矿鼠之家的纯逻辑决策：这一帧点什么、要不要去看一眼。不含任何图像识别代码。

## 跟着按钮走，不编排顺序

使用者的描述是「如果有开采完的矿，则一键收矿，然后一键开采即可」。照字面把这个
顺序写进代码会**卡在一个常见局面**上：只有空坑、没有待收矿（实机截图
`有闲置没有开采的矿，需要一键雇佣`）——那时程序会等一个永远不会出现的收矿按钮。

不需要编排。矿区底部中间那颗按钮就是页面内的权威：

- `有没有收的矿，需要一键收矿` —— 那个位置是「一键收矿」；
- `有闲置没有开采的矿，需要一键雇佣` —— 同一个位置变成「一键雇佣」；
- `ScreenShot_2026-07-29_021324`（7 个矿都在挖）—— **那个位置什么都没有**，
  底栏只剩「返回/好友/日志」。

于是收完矿之后坑位空出来，按钮自己会变成雇佣，下一帧接着点；没事可做时按钮消失，
下一帧就出去。使用者要的顺序是这套规则的**结果**，不必也不该再写一遍。

## 为什么绕道由时间和局数一起决定

矿的计时器实测 1~5 小时（截图里 `01:16:58`、`05:09:03`），而一局副本几分钟。
两个条件是**或**的关系：任一到点就去看一眼。按局数填 0 表示关掉那一路、只看时间
——不打副本的时候局数永远不涨，只有时间还能推着它走。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class MineAction(Enum):
    """矿区页面这一帧要做的事。"""

    COLLECT = "一键收矿"
    HIRE = "一键雇佣"
    #: 没事可做了，出去。**不是错误**——7 个矿都在挖时本来就该是这个结果。
    LEAVE = "离开矿区"


class MineBadge(Enum):
    """主城「矿鼠之家」图标上方那个气泡。

    做成快照的一个字段而不是三个页面状态：它是同一个页面（`MAIN_CITY`）的**内容**，
    裂成三个状态会让所有既有代码里那些 `state == "MAIN_CITY"` 全部失准。
    """

    NONE = "无"
    #: 罗盘气泡——有空坑没开采，要一键雇佣（截图 `有矿空着没采（样式1/2）`）。
    COMPASS = "罗盘"
    #: 矿石气泡——有采完的矿，要一键收矿（截图 `有矿已经采集完了`）。
    ORE = "矿石"


@dataclass(frozen=True)
class MineSnapshot:
    """矿区页面这一帧：底部那颗按钮是什么、在哪，由视觉层产出。

    `button` 为 ``None`` 表示**底栏没有这颗按钮**，即这一轮没事可做。它与「识别
    失败」不区分是有意的：两者的正确处置完全一样（出去，等下一个间隔），而矿区是
    可选日常，为了区分它们去暂停整个挂机不划算。
    """

    button: MineAction | None
    button_point: tuple[int, int] | None = None


def next_mine_action(snapshot: MineSnapshot) -> MineAction:
    """矿区页面这一帧点什么。认出按钮就点它，认不出就走。"""
    if snapshot.button is None:
        return MineAction.LEAVE
    return snapshot.button


def should_visit_mine(*, badge: MineBadge, auto_mine: bool) -> bool:
    """站在主城，这一趟要不要进矿鼠之家。

    气泡只决定「要不要进去」，进去之后仍以页面实况为准——气泡是入口上的提示，
    它对不对不影响进去之后跟着按钮走这套规则。
    """
    if not auto_mine:
        return False
    return badge is not MineBadge.NONE


def detour_due(*, elapsed_seconds: float, games_since: int, settings) -> bool:
    """距上次检查已经 `elapsed_seconds` 秒、打了 `games_since` 局，该去看一眼了吗。

    `settings` 是 :class:`wechat_helper.config.MineSettings`（这里不做类型标注是
    为了不让纯逻辑层反向依赖配置模块的导入顺序）。
    """
    if not settings.auto_mine:
        return False
    if elapsed_seconds >= settings.check_interval_minutes * 60:
        return True
    every = settings.check_every_games
    return every > 0 and games_since >= every

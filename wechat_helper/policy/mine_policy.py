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
    #: 「雇佣矿鼠」弹框里两种罗盘是不是 0 个（只在弹框上读，别处恒为 None＝没读）。
    silver_empty: bool | None = None
    gold_empty: bool | None = None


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


@dataclass(frozen=True)
class CompassPurchase:
    """兑换黄金罗盘：这一帧买不买，以及**为什么**。

    带理由而不是只给一个 bool：这条支线会真的花钱，「今天怎么一个都没买」必须能
    从日志里直接读出来，而不是靠人去比对配置和当时的钻石数。
    """

    should_buy: bool
    reason: str


def compass_purchase(
    *,
    settings,
    already_bought: int,
    diamonds: int | None,
    unit_price: int | None,
) -> CompassPurchase:
    """要不要再买一个黄金罗盘。

    **一次只买一个。** 每买一个下一个就涨价（第一个 48 钻、打 6.0 折），逐个买才能
    每次都拿弹框上那个**当前真实价格**去核对钻石下限；一次买 N 个的话，单价与总价
    对不上，下限就形同虚设。配额 `daily_buy_quantity` 最多 4，循环有界。

    **任何一个决定安全边界的数读不出来就不买**，而不是先买了再说：

    - 钻石数读不出 → 「钻石保留下限」这道刹车整个失效，此时买等于无限制花钱；
    - 价格读不出 → 没法判断买完会不会跌破下限，同样是刹车失效。

    这与矿区别处「偏向跳过而不是暂停」不冲突：那边跳过的代价是少收一轮矿，这边
    盲买的代价是花掉硬通货，且不可逆。
    """
    if not settings.auto_buy_compass:
        return CompassPurchase(False, "「自动兑换黄金罗盘」关着")
    quota = settings.daily_buy_quantity
    if quota <= 0:
        return CompassPurchase(False, "「每天兑换个数」是 0，等于不买")
    if already_bought >= quota:
        return CompassPurchase(
            False, f"今天已经买了 {already_bought} 个，达到上限 {quota}"
        )
    if diamonds is None:
        return CompassPurchase(False, "读不出钻石数——读不出就不买，那是唯一的刹车")
    if unit_price is None:
        return CompassPurchase(False, "读不出价格，没法判断买完会不会跌破钻石下限")
    remaining = diamonds - unit_price
    if remaining < settings.gem_floor:
        return CompassPurchase(
            False,
            f"买完只剩 {remaining} 钻，低于保留下限 {settings.gem_floor}"
            f"（现有 {diamonds}、单价 {unit_price}）",
        )
    return CompassPurchase(
        True,
        f"买第 {already_bought + 1} 个（共 {quota} 个）："
        f"现有 {diamonds} 钻、单价 {unit_price}，买完剩 {remaining}，"
        f"不低于保留下限 {settings.gem_floor}",
    )


@dataclass(frozen=True)
class ShopSnapshot:
    """兑换商店 / 道具购买两页里做决策所需的信息，由视觉层产出。

    两页合用一个快照，因为它们是一根链条的两截，而同一帧只可能在其中一页。
    读不出的数一律是 ``None``——**绝不用 0 或者猜一个数代替**：0 钻石与「读不出
    钻石」在决策上是两件完全不同的事，前者是「买不起」，后者是「刹车失效」。
    """

    #: 顶栏那个钻石数。两页都在同一位置。
    diamonds: int | None = None
    #: 「道具购买」弹框里那颗按钮上的价格（当前这一个要花多少钻）。
    unit_price: int | None = None
    #: 兑换商店里「黄金罗盘」那张卡的落点。
    compass_card_point: tuple[int, int] | None = None
    #: 「道具购买」弹框里那颗购买按钮的落点。
    buy_point: tuple[int, int] | None = None
    #: 右上角红叉的落点。两页各有一个，位置略有不同。
    close_point: tuple[int, int] | None = None
    #: 「今日可购买 N/M」算出来的**今天已经买了几个**。读不出为 ``None``。
    #:
    #: **这是权威**：游戏自己记着它，跨重启、也包含手动买的那几次。本地计数文件
    #: 只知道本程序买过几个，读不出时才用它兜底。
    bought_today: int | None = None

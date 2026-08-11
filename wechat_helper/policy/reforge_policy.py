# -*- coding: utf-8 -*-
"""图腾洗炼的纯逻辑决策：目标达成没有、下一个洗哪个部位、到底在不在洗。

不含任何图像识别代码——识别层只产出 `ReforgeSnapshot`，判定全在这里，便于无图测试。

## 「两条属性」是 ≥ 2

使用者拍板。3 条本来就比 2 条好，判成没达成只会白白继续烧材料。于是「同时满足」
下同时勾了两条与三条时，三条吸收两条(等于 ≥ 3)——这是自洽的结果，不另做特判。

## 等待判定拿材料行当心跳

点完「洗炼」等 15 秒还没弹框时，只读一个数分不出「没启动」和「材料不够」，
而这两件事要采取的行动完全相反(一个重试，一个收手)。拥有量还在掉就是确实在洗，
没变就是没启动——**两条路各有正面证据，不靠猜**。

**「不够了」压过「在掉」**：材料耗尽那一刻两个条件同时成立，而收手是更强的结论。
"""
from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from enum import Enum

#: 数条数的两个目标 → 它要求的最低条数。**这是唯一权威**——`effect_catalog`
#: 判定「这个目标要不要模板」时也要认这同一份名单（数条数的目标靠粉色徽章，
#: 不靠名字模板），两处各写一份的话，日后这里加第三个数条数目标，
#: `effect_catalog` 不会同步感知，会把新目标误判成缺模板、把不存在的问题
#: 报给使用者——与 `min_heroes_on_board`、`merge_rules` 那几次「同一判据散成
#: 多处、校验照过、日志安静」的实机故障同一类。放在这里而不是反过来（让
#: 本模块 import `effect_catalog`）：`policy/` 是纯逻辑层，不依赖素材/识别层，
#: 这条边界不能因为一份名单而破例；`effect_catalog` 依赖 `policy/` 不违反这条
#: 边界（policy 本身不因此多任何依赖），方向只能是这一侧。
COUNT_TARGETS: dict[str, int] = {"两条属性": 2, "三条属性": 3}


@dataclass(frozen=True)
class EffectPanel:
    """「洗炼前」或「洗炼后」面板上的特效。

    `present` 为 False = 面板整个是空的(还没洗过)。**它与「洗出来一条特效都没有」
    在画面上一样**，而两者对下一步的处置相同(都点洗炼继续)，所以不必分开。
    """

    present: bool = False
    #: 特效行数(0~3)。
    count: int = 0
    #: 认得出的特效名字。**认不出名字的行仍然计进 `count`**——条数靠粉色徽章数，
    #: 与名字模板齐不齐无关。
    names: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ReforgeSnapshot:
    """洗炼页这一帧看见的东西。只有数据，没有判定。"""

    #: 当前选中哪个部位(按黄色角框认)。认不出为 None。
    selected_slot: str | None = None
    #: 自动洗炼勾上了没有。两种颜色都不成立时为 None(调用方按「没勾」处理)。
    auto_checked: bool | None = None
    before: EffectPanel = EffectPanel()
    after: EffectPanel = EffectPanel()
    #: 材料行「拥有 / 单次花费」。读不出为 None。
    material_owned: int | None = None
    material_cost: int | None = None
    #: `{部位名: 客户区像素坐标}`。
    slot_points: dict[str, tuple[int, int]] = field(default_factory=dict)
    auto_point: tuple[int, int] | None = None
    reforge_point: tuple[int, int] | None = None
    replace_point: tuple[int, int] | None = None


class WaitVerdict(Enum):
    """点完「洗炼」等满一轮之后的判定。"""

    #: 材料还在掉：确实在洗，只是这一轮还没出特效。接着等。
    STILL_RUNNING = "还在洗"
    #: 材料没动：没启动(点空了、自动洗炼没勾上)。重试。
    NOT_STARTED = "没启动"
    #: 材料不够单次花费了。收手，这是**预期结局**。
    OUT_OF_MATERIAL = "材料耗尽"
    #: 材料行读不出。按「不足」收手，另打警告。
    UNREADABLE = "读不出"


def goal_met(panel: EffectPanel, targets: Sequence[str], *, match_all: bool) -> bool:
    """这个面板达成目标了没有。"""
    if not targets:
        # 纵深防御：空目标下 `all()` 恒真，照搬会让「同时满足 + 空目标」
        # 变成「什么都算达成」。校验层已经拦住空目标，这里再挡一次。
        return False
    if not panel.present:
        return False
    results = [_one_target_met(panel, target) for target in targets]
    return all(results) if match_all else any(results)


def _one_target_met(panel: EffectPanel, target: str) -> bool:
    least = COUNT_TARGETS.get(target)
    if least is not None:
        return panel.count >= least
    return target in panel.names


def next_slot(wanted: Sequence[str], done: Collection[str]) -> str | None:
    """下一个要洗的部位。`wanted` 已经是归一化后的固定顺序。"""
    for slot in wanted:
        if slot not in done:
            return slot
    return None


def material_enough(owned: int | None, cost: int | None) -> bool:
    """材料够开一次洗炼吗。

    **读不出按「不够」处理**，与「钻石读不出就一个都不买」同一条：读不出等于
    刹车失效，此时开洗是无限制花材料。方向与体力那条**刻意相反**——那边判错
    最多白点一次匹配，这边判错是不可逆的消耗。
    """
    if owned is None or cost is None:
        return False
    return owned >= cost


def judge_wait(
    owned_before: int | None, owned_now: int | None, cost: int | None
) -> WaitVerdict:
    """等满一轮之后到底在不在洗。见模块开头的说明。"""
    if owned_before is None or owned_now is None or cost is None:
        return WaitVerdict.UNREADABLE
    if owned_now < cost:
        # **压过「在掉」**：材料耗尽那一刻两者同时成立，而收手是更强的结论。
        return WaitVerdict.OUT_OF_MATERIAL
    if owned_now < owned_before:
        return WaitVerdict.STILL_RUNNING
    return WaitVerdict.NOT_STARTED

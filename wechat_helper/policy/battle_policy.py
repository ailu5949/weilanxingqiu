# -*- coding: utf-8 -*-
"""战斗内的召唤 / 合成 / 强化决策，纯逻辑，不含任何图像识别代码。

**可支付性是输入，不是算出来的。** 直觉上应该拿「银币 ≥ 费用」去比大小，但
视觉层给不了这个保证：费用超过千位时游戏会缩写成 ``1.0K``，精确值无从得知
（见 :mod:`wechat_helper.resource_detector` 的实测表）。好在画面自己标好了
答案——买不起时费用数字变红，买得起是白色。因此本模块直接接收
`can_afford_summon` / `can_afford_upgrade` 两个标志，比自己做算术更稳，也
不会因为读不出数字就整局卡死。

费用数值（`summon_cost`/`upgrade_cost`）**允许为 ``None``**（破千会缩写成
``1.0K``，读不出属正常）。它们只在下面第 4 条里当例外条件用，别处不参与决策。

决策优先级（自上而下短路）：

1. 有可合成组合就合成——合成不花钱且直接提升战力，永远最优先；
2. 召唤不成（买不起，或棋盘没有空的已解锁格子）——能强化就强化，否则等待；
3. 场上英雄数不足 `min_heroes_on_board` 就召唤，**哪怕召唤更贵**——先铺开场面；
4. **棋盘还没坐满就召唤**，除非召唤确实比强化贵、而强化又买得起。

第 3 条压过费用的由使用者拍板。原先「召唤费用高于强化且强化买得起就先强化」
排在英雄数之前，实机表现是开局场上只有 2 个英雄就去点强化——开局召唤 90 /
强化 100 这类倒挂很常见。

第 4 条同样由使用者拍板（2026-08-06）。此前是「够了下限之后一律强化优先」，
实机 13:02:11 那一帧 `场上 8/9 格`——空着一格却一路点强化。多一个英雄意味着
多一次配对机会，而格子本来就靠召唤解锁；「强化买不起就改召唤」那条兜底也
因此被这一条吸收（有空格时本来就先召唤）。

费用**因此重新回到决策里**。它一度被降级成「只进日志、不驱动任何决策」，理由
是当时唯一用得上它的分支永远得不出不同结论；第 4 条给了它新的位置。读不出的
费用按「≥1000」处理（破千才缩写），两个都读不出就比不出贵贱、**例外不成立**。
"""
from collections import Counter, defaultdict
from itertools import combinations
from dataclasses import dataclass, field, replace
from typing import Collection, Mapping, Sequence

from wechat_helper.policy.board_geometry import connected_indexes, largest_group
from wechat_helper.policy.loki_policy import slots_for_loki_merge

#: 英雄星级的默认上限。4 星是游戏里的终态，两个 4 星放在一起也不会合并。
DEFAULT_MAX_STAR = 4

#: 可以合成的最高星级（= 默认上限减一）。保留该名字是因为它表达的是
#: 「几星还能往上合」，与 `DEFAULT_MAX_STAR`「最高能到几星」是同一件事的两种说法。
MAX_MERGEABLE_STAR = DEFAULT_MAX_STAR - 1

#: 每个英雄在场上默认最少保留几个。
#:
#: 合成消耗 **2 个**、产出 **1 个**，而产出的**可能是别的英雄**。手上只有
#: 两个雪姬时把它们合掉，很可能场上就一个雪姬都不剩了。默认保留 1 个，
#: 意味着同种英雄要有 3 个才谈得上合成（3 - 2 = 1，仍保得住）。
#: 设成 0 表示该英雄不必保留。
DEFAULT_MIN_KEEP = 1

#: 己方棋盘的候选格位总数，也就是场上最多能有几个英雄。
#:
#: 与 `board_detector.CANDIDATE_SLOTS` 的长度必须一致，由
#: `tests/test_battle_policy.py` 锁住。之所以在纯逻辑层另立一个常量而不是
#: 直接引用：`board_detector` 要拉 OpenCV 与 numpy，而本模块（以及引用它的
#: `config`）刻意保持零重依赖，配置校验不该为一个数字把整套视觉库拖进来。
BOARD_SLOT_COUNT = 12

#: 一次合成消耗的英雄数量。判据里出现的那个 2 就是它，单独命名以免被当成魔数。
_MERGE_CONSUMES = 2

#: 允许合成所需的场上英雄总数下限。默认 0，即不限制。
#:
#: 与 :data:`DEFAULT_MIN_KEEP` 管的是两件事：那条防某个英雄被合没了，这条防
#: 「开局场面还很薄的时候急着合成」——合成会让场上少一个英雄，人少时合掉
#: 一对，总输出反而更弱。
#:
#: 默认 0 而不是某个正数：这条规则加入之前的行为就是不限制，默认值应当保持
#: 行为不变，要不要开由使用者决定。
DEFAULT_MIN_HEROES_ON_BOARD = 0


@dataclass(frozen=True)
class HeroMergeRule:
    """**一个英雄**的全部合成规则。

    把四条规则聚成一组，而不是散成四张 `{英雄: 值}` 的表——它们描述的是同一个
    对象，散着放会让「这个英雄到底怎么设的」需要翻四个地方才拼得出来。

    未在配置中列出的英雄整组沿用默认值（见 :attr:`MergeRules.default_hero`）。
    **是整组沿用，不是逐字段回填**：那样才能一眼看出某个英雄用的是默认还是
    自定义，不会出现「列了但只写一半、剩下的悄悄取默认」这种半吊子状态。
    """

    #: 最高合到几星。合成会把星级 +1，因此「已达上限」就不再合。
    #: 设 1 等于该英雄完全不参与合成。
    max_star: int = DEFAULT_MAX_STAR
    #: 在场最少保留几个。合成消耗 2 个、产出 1 个且产出未必是它，
    #: 因此判据按最坏情况：``在场数量 - 2 >= min_keep``。0 表示不必保留。
    min_keep: int = DEFAULT_MIN_KEEP
    #: 总星级上限（该英雄各个体星级之和）。0 表示不限制。
    #: 与 `max_star` 分工不同：那条限制**单个**的高度，这条限制**整体投入**。
    max_total_star: int = 0
    #: 打开后，棋盘还有空位时这个英雄**不合成**，坐满了才合。
    #: 与 `MergeRules.min_heroes_on_board` 的区别：那条是整体门槛（不够就谁都
    #: 别合），这条是按英雄的（没坐满时只有它不合，别人照常）。
    merge_only_when_full: bool = False
    #: 场上**任意一个**该英雄的星级达到它，这个英雄就不再合成。0 表示不限。
    #:
    #: 由来是强袭：同一时刻只有星级最高的那一个会攻击，其余的星级不重要、数量才
    #: 重要，所以有了 3 星之后就该停手（使用者 2026-09-30）。`max_star` 表达不了
    #: ——它管单个能到几星，2+2→3 照样会合出第二个 3 星；`max_total_star` 靠星级
    #: 之和，而未激活强袭的星级常常读不出（按 0 计），会系统性地放行。
    #:
    #: **只认读得出的星级**：读不出的不能当成「已经有了」，否则一格没认出来就把
    #: 整个英雄冻住。
    stop_after_star: int = 0
    #: 这个英雄**要靠相连才出效果**（使用者 2026-10-08，雷神的电弧：相连、且不少于 3 个
    #: 才爆发）。打开后，**已经相连的个体合成优先级放到最低**——先合、先变不相连的，
    #: 相连排在星级、英雄优先级之前；实在只剩相连的才合它们。
    #: 「相连」= 上下左右相邻（`board_geometry`）。程序不会主动挪动英雄去凑相连，
    #: 只管不去拆已经连着的。
    need_connected: bool = False
    #: 棋盘僵局时，这个英雄的「最少保留」**让位于开格子**（使用者 2026-10-09）。
    #:
    #: 不同英雄的取舍不一样：剑仙、强袭是**数量一到就出战斗力**，「留几个」就是它的全部意义，
    #: 僵局里也不该合掉（宁可这一局卡住等人回来，2026-09-06 拍板）；雷神的优先级则是
    #: **相连 > 星级 > 数量**，数量不是第一位，棋盘坐满而格子没开满时，为开格子合掉它是值得的
    #: （实机上雷神配了「最少保留=3」、场上只有 3 个、棋盘只开了 7 格且坐满，整局卡死）。
    #: 只放宽「最少保留」；最高星级、总星级上限、出现几星后停合仍然守着。默认关。
    relax_keep_when_stuck: bool = False


@dataclass(frozen=True)
class MergeRules:
    """合成的全部可配置规则，一律来自 `config/runtime.json` 的「英雄合成规则」。

    刻意与「当前局面」（`slots`/`heroes_on_board`/`unlocked_slots`）分开：前者
    是使用者的意图，后者是识别层看到的事实，混在一个参数表里会越堆越长，也
    分不清哪个该由谁提供。

    各项规则之间的优先级见 :func:`find_merge_pair`。
    """

    #: 逐个英雄的规则；未列出的英雄整组用 `default_hero`。
    heroes: Mapping[str, HeroMergeRule] = field(default_factory=dict)
    #: 未列出英雄的默认规则。
    default_hero: HeroMergeRule = HeroMergeRule()
    #: 场上英雄总数低于此值一律不合成（谁都不合）。0 表示不限制。
    min_heroes_on_board: int = DEFAULT_MIN_HEROES_ON_BOARD
    #: 棋盘僵局时的强制合成顺序，排在前面的先合。未列出的英雄排在最后。
    merge_priority: tuple[str, ...] = ()
    #: 主C。场上还没有 3 星主C时，优先合 2 星升 3 星，其次合 1 星（冲三星）；
    #: 已有 3 星的对子不会为了冲三星而提前。
    #: 空串表示不用这条。
    #:
    #: 依据是游戏规则：第一个 3 星不是主C时，第二个合出来的 3 星一定是主C
    #: （使用者 2026-09-30）。于是在主C有 3 星之前，最快的路是尽快凑出两个 3 星，
    #: 谁的都行——按英雄优先级、同英雄内先合低星恰好是反方向。
    main_carry: str = ""
    #: 主C攒够后停合（使用者 2026-10-28）：场上主C ≥ 这么多个、其中有一个 ≥ 这个星级，
    #: 就谁都不合——空格招满、钱全留给升级技能，僵局也不破例（够了就不用再开格子）。
    #: 变身术不受影响。数量 0 = 不用这条。
    carry_enough_count: int = 0
    carry_enough_star: int = 0
    loki_copy_enabled: bool = True

    def for_hero(self, hero: str) -> HeroMergeRule:
        """取某个英雄的规则，未列出则整组用默认值。"""
        return self.heroes.get(hero, self.default_hero)


@dataclass(frozen=True)
class MergeDecision:
    """一次合成决策及其**理由**。

    实机上使用者看到两个 3 星暴风被合掉，无从判断是配置没生效还是规则如此——
    日志里只有「合成拖动 executed」。决策自带理由，才谈得上「判断是否合理」。
    """

    #: 选中的一对格位下标；``None`` 表示本次不合成。
    pair: tuple[int, int] | None
    #: 一句话说明为什么合／为什么不合。
    reason: str
    #: 是否走了「棋盘僵局」这条会绕过配置的通道。
    forced: bool = False
    #: 被挡下的候选及原因，逐条列出，供人工核对配置是否符合预期。
    #:
    #: **两类都在这里**：被配置规则挡下的，以及**因为星级读不出而配不成对的**。
    #: 后者曾经一个字都不写，于是「明明有两个美人鱼，为什么去合剑仙」在日志里
    #: 无解——那一帧写着 `美人鱼?星`，可「?星 = 不参与配对」这条规则只写在代码
    #: 注释里，看日志的人没有理由知道。使用者 2026-08-09 21:05 正是因此来问的。
    rejected: tuple[str, ...] = ()


def _board_is_stuck(heroes_on_board: int | None, unlocked_slots: int | None) -> bool:
    """判断是否陷入「坐满了但格子还没开满」的僵局。

    格子要靠召唤解锁（每召唤 5 次随机开 1 格），而召唤需要空格。棋盘一旦
    坐满，不合成就再也召唤不了，格子会永远停在当前数量。

    12 格全开之后坐满**不算**僵局——没有更多格子可解锁，合不合成都一样。

    两个数量都拿不到时返回 False：宁可不当僵局处理（走常规规则），也不要
    凭猜测去绕过使用者设的各项限制。
    """
    if heroes_on_board is None or unlocked_slots is None:
        return False
    return unlocked_slots < BOARD_SLOT_COUNT and heroes_on_board >= unlocked_slots


class BoardUnlockFloor:
    """已解锁格数的**单调下界**：格子只会解锁，绝不会重新锁上。

    这条是游戏硬规则，因此可以直接拿来纠正识别层的读数。实机日志
    （2026-07-29 实机跑的一局，737 个合成决策帧）里已解锁读数**下降了 110 次**，
    根因是解锁判据的信号间隔本就极窄（已解锁最低 0.297、未解锁最高 0.289，
    只差 0.008，标定时就记着这个风险）。

    读少一格的后果不对称地严重：僵局判据是「已解锁 < 12 且 占用 >= 已解锁」，
    而僵局是**唯一一条会绕过使用者全部配置的规则**。实机上 13 次僵局判定有
    10 次的读数低于本局此前出现过的最大值，两个不该出现的 4 星安妮都出自其中。

    注意抬的是**下界**不是把读数钉死：真解锁了立刻跟上，否则僵局就永远判不出来，
    棋盘真锁死时反而没人救。每局开始必须 `reset`——把上一局的 12 带过去，
    `unlocked < 12` 永远为假，这条保护通道会整局失效。
    """

    def __init__(self) -> None:
        self._seen: int | None = None

    def observe(self, unlocked: int | None) -> int | None:
        """喂进本帧读数，返回**应当采信**的已解锁格数。

        读不出来（``None``）时沿用历史最大值：这一帧没看清，不代表已经解锁的
        格子消失了。一局都还没看过时如实返回 ``None``——`_board_is_stuck`
        拿到 ``None`` 会保守地不当僵局处理，比编一个数字安全。
        """
        if unlocked is None:
            return self._seen
        self._seen = unlocked if self._seen is None else max(self._seen, unlocked)
        return self._seen

    def reset(self) -> None:
        """新的一局：忘掉上一局的解锁进度。"""
        self._seen = None


#: 破例合成需要连续几帧都判定为僵局才放行。
#:
#: 3 帧 ≈ 0.8 秒（截图间隔 150ms + 识别耗时）。选 3 是因为代价完全不对称：
#: 多等一帧的成本是几百毫秒（下一帧还会重新判），而误判一次就直接破掉使用者
#: 的全部合成设置，且合成不可逆。
FORCED_MERGE_CONFIRM_FRAMES = 3


class ForcedMergeConfirmer:
    """破例合成前要求连续多帧都判定为僵局。

    `BoardUnlockFloor` 治的是「读少了」，但读数也可能连着几帧一起偏，或者
    占用格数被读多。页面识别早就因为单帧抖动加了连续帧确认
    （`ContinuousStateConfirmer`），僵局这条通道比页面识别更该有——它是唯一
    会绕过配置的规则，却一直只看单帧。

    **只拦破例通道**：常规合成一帧都不等。
    """

    def __init__(self, frames: int = FORCED_MERGE_CONFIRM_FRAMES) -> None:
        self._frames = frames
        self._streak = 0

    def confirm(self, decision: "MergeDecision") -> "MergeDecision":
        """放行或压住一个决策；压住时把理由改写成「待确认」，不静默吞掉。"""
        if not decision.forced:
            self._streak = 0
            return decision
        self._streak += 1
        if decision.pair is None or self._streak >= self._frames:
            return decision
        return replace(
            decision,
            pair=None,
            reason=(
                f"棋盘僵局待确认（{self._streak}/{self._frames} 帧）："
                f"本帧本会「{decision.reason}」，先不合"
            ),
        )

    def reset(self) -> None:
        """新的一局：确认帧数重新数起。"""
        self._streak = 0


#: 冲三星要冲到的星级：主C有了这个星级就回到平常的排序。
RUSH_TARGET_STAR = 3


def _pick_pair(
    pairs_by_kind: dict[tuple[str, int], list[int]],
    priority: Sequence[str],
    *,
    high_star_first: bool = False,
    connected: Mapping[str, frozenset[int]] | None = None,
    excluded_pairs: frozenset[tuple[int, int]] = frozenset(),
    members: Mapping[str, frozenset[int]] | None = None,
) -> tuple[str, int, int, int] | None:
    """按「英雄优先级 → 低星优先」挑一对，返回 ``(英雄, 星级, 格位甲, 格位乙)``。

    优先级列表里没有的英雄排在所有列出者之后（用列表长度作为它们的序号），
    这样列表里的英雄都凑不出对时仍会合别人——否则这条用来打破僵局的规则
    自己就会僵住。

    `high_star_first`（冲三星）优先合 2 星升到 3 星，其次合 1 星。
    已有 3 星的对子升到的是 4 星，不能为冲三星而提前；同星级之间再按英雄优先级。

    `connected`：开着「需要相连」的英雄 → 它场上相连的格位。**比星级和英雄优先级都
    靠前**：同一英雄里先挑不相连的两个，整对按「里面有几个是相连的」排——全不相连的
    对排最前，带相连的排最后（使用者 2026-10-08）。没传就与从前逐字相同。

    `members`：开着「需要相连」的英雄 → 它在场的**全部**格位（含星级读不出的）。传了就
    再加两条（使用者 2026-10-28，雷神）：
    - 先比「拿掉这一对之后最长的一串短了几格」，再比相连个数——全连着时动链条**末端**
      的只短一格，动中间的会把一串断成两截；
    - 这个英雄**从最低星合起**，冲三星对它不适用（攒数量比冲星级要紧）。它的排序键是
      正的星级；别的英雄只有 1/2 星冲三星时用负值，已有 3 星不再因此提前。
    """
    order = {hero: index for index, hero in enumerate(priority)}
    connected = connected or {}
    members = members or {}

    def _members(hero: str, indexes: list[int]) -> list[int]:
        # 开着相连的英雄：不相连的个体排前面，同样不相连/相连的按下标，取前两个。
        if hero not in connected:
            return indexes
        return sorted(indexes, key=lambda i: (i in connected[hero], i))

    ranked = []
    for (hero, star), indexes in pairs_by_kind.items():
        if len(indexes) < 2:
            continue
        for pair in combinations(_members(hero, indexes), 2):
            if tuple(sorted(pair)) in excluded_pairs:
                continue
            penalty = sum(1 for i in pair if i in connected.get(hero, ()))
            if hero in members:
                group = members[hero]
                penalty = (largest_group(group) - largest_group(group - set(pair)), penalty)
            else:
                penalty = (0, penalty)
            ranked.append(
                (
                    penalty,
                    (star, order.get(hero, len(order)))
                    if high_star_first and hero in members
                    else (-star if star < RUSH_TARGET_STAR else star, order.get(hero, len(order)))
                    if high_star_first
                    else (order.get(hero, len(order)), star),
                    star,
                    pair[0],
                    pair[1],
                    hero,
                )
            )
    if not ranked:
        return None
    _penalty, _rank, star, first, second, hero = min(ranked)
    return hero, star, first, second


#: 幻天使——**同星级的万能牌**，可以和任意同星级的英雄合成（使用者 2026-08-31
#: 确认）。它**不是天使的皮肤**：做成皮肤的话身份识别会把它认成「天使」，于是
#: 只会被拿去跟天使配对，恰好抹掉它全部的价值。
#:
#: 名字写死在这里，与「4 星不可合成」同类——那是游戏规则，不是个人打法，不进配置。
WILDCARD_HERO = "幻天使"


def _wildcard_pair(
    pool: dict[tuple[str, int], list[int]],
    priority: Sequence[str],
    excluded_pairs: frozenset[tuple[int, int]] = frozenset(),
) -> tuple[str, int, int, int] | None:
    """拿一个幻天使去配一个同星级的别人；`pool` 是**已经过筛**的候选池。

    **只在凑不出普通对子时才调用**（使用者拍板）：它稀有又能配任何人，早用掉
    等于把万能牌换成一次「本来晚一点也做得成」的普通合成；留着则可能在僵局
    那一刻救场——坐满且未开满 12 格时凑不出对子就再也召唤不了。代价是滚雪球
    慢一点，这是明说的取舍。

    **两个幻天使互合不走这里**：那本来就是「同英雄同星级」，普通配对就处理了。

    搭档按 `merge_priority` 挑，与 `_pick_pair` 同一套排序——**同一份顺序管
    所有配对**，否则「我配的优先级在这条路上不生效」又会成为一个看不出来的坑。
    """
    order = {hero: index for index, hero in enumerate(priority)}
    候选 = []
    for (hero, star), indexes in pool.items():
        if hero != WILDCARD_HERO or not indexes:
            continue
        for (搭档, 星), 位 in pool.items():
            if 搭档 == WILDCARD_HERO or 星 != star or not 位:
                continue
            for first in indexes:
                for second in 位:
                    if tuple(sorted((first, second))) not in excluded_pairs:
                        候选.append((order.get(搭档, len(order)), star, first, second, 搭档))
    if not 候选:
        return None
    _rank, star, first, second, 搭档 = min(候选)
    return 搭档, star, first, second


#: 盲拖候选的占位星级。真星级未知，用一个不可能出现的值占住 `_pick_pair` 的
#: 键位；它排在所有真实星级之前，但每个英雄只有一条，排序结果与它无关。
_UNKNOWN_STAR = -1


def _blind_pairs(
    slots: Sequence[tuple[str, int | None] | None],
) -> dict[tuple[str, int], list[int]]:
    """按英雄归拢**星级读不出**的格子，供僵局最后一档盲拖。

    只收星级为 `None` 的格子：星级读得出来的对早在 `mergeable` 那一轮就该
    被挑走了，混进来只会让「盲拖」变成拖一个已知不能合的组合。
    """
    blind: dict[tuple[str, int], list[int]] = defaultdict(list)
    for index, slot in enumerate(slots):
        if slot is None:
            continue
        hero, star = slot
        if star is None:
            blind[(hero, _UNKNOWN_STAR)].append(index)
    return blind


def pending_merge_keys(
    slots: Sequence[tuple[str, int | None] | None], rules: MergeRules,
) -> frozenset[tuple[str, int]]:
    """哪些「(英雄, 星级)」留着能合成——**变身术不许动它们**（使用者 2026-11-30）。

    与 `decide_merge` 的差别是不看时机：场上英雄数下限、棋盘未满不合成只是「现在
    还不合」，招几个就能合了，那一对照样留着。按设置永远合不了的（最高星级、最少
    保留、总星级上限、停合、主C攒够停合）不算，照常可以拿去变身。
    """
    slots = slots_for_loki_merge(slots, rules.main_carry, copy_enabled=rules.loki_copy_enabled)
    known = [slot for slot in slots if slot is not None]
    on_board = Counter(hero for hero, _ in known)
    best_star: dict[str, int] = defaultdict(int)
    total_star: dict[str, int] = defaultdict(int)
    for hero, star in known:
        if star is not None:
            best_star[hero] = max(best_star[hero], star)
            total_star[hero] += star
    carry = rules.main_carry
    if (
        carry and rules.carry_enough_count
        and on_board[carry] >= rules.carry_enough_count
        and best_star[carry] >= rules.carry_enough_star
    ):
        return frozenset()
    keys = set()
    for (hero, star), count in Counter(known).items():
        if count < _MERGE_CONSUMES or star is None or star >= DEFAULT_MAX_STAR:
            continue
        rule = rules.for_hero(hero)
        if (
            star >= rule.max_star
            or on_board[hero] - _MERGE_CONSUMES < rule.min_keep
            or (rule.max_total_star and total_star[hero] >= rule.max_total_star)
            or (rule.stop_after_star and best_star[hero] >= rule.stop_after_star)
        ):
            continue
        keys.add((hero, star))
    return frozenset(keys)


def decide_merge(
    slots: Sequence[tuple[str, int | None] | None],
    rules: MergeRules | None = None,
    *,
    heroes_on_board: int | None = None,
    unlocked_slots: int | None = None,
    board_full: bool | None = None,
    board_stuck: bool | None = None,
    stuck_note: str = "",
    transforms_remaining: int | None = None,
    excluded_pairs: Collection[tuple[int, int]] = (),
) -> MergeDecision:
    """在「每格是哪个英雄、几星」中选出一对可合成的格子，**并说明理由**。

    `slots` 的元素有三种：

    - ``None``——该格空着，或者连英雄是谁都没认出来；
    - ``(英雄, None)``——认出了英雄但**星级没认出来**。它**不参与配对**
      （拖错英雄的代价远高于漏掉一次合成，见 `star_detector` 的同一取舍），
      但**照样算进「在场几个」**：星级未知率实测约 12.5%，若不计入，三个
      雪姬里有一个星级没认出来就会被当成两个，白白拒掉一次合法合成；
    - ``(英雄, 星级)``——信息齐全，正常参与。

    有多对可选时按 `merge_priority`（配置里的「合成优先级」）挑英雄，**同一英雄
    内部先合低星**；没配优先级时退化为纯粹的先合低星（低星合成便宜、能滚雪球，
    高星留着等更多同伴）。僵局与常规局面**共用这一套排序**。

    `heroes_on_board` / `unlocked_slots` 供调用方传入**权威**的棋盘数量。棋盘
    格子状态判定（locked/empty/occupied）比英雄身份识别可靠得多，认不出身份的
    格子在 `slots` 里记为 ``None``，照着数会数少、白白挡下合成。`heroes_on_board`
    不传则退化为数 `slots` 里非 ``None`` 的格子。

    **规则优先级（自上而下短路）：**

    1. **棋盘僵局 → 强制合成。** 坐满了、格子又没开满 12 时，`rules` 里的各项
       限制全部让路，按 `merge_priority` 挑一对合掉。格子要靠召唤解锁而召唤
       需要空格，此时不合成就再也召唤不了；而那些限制**恰恰可能把所有合成都
       堵死**——使用者设它们时不会想到合起来会锁死棋盘。唯一仍然生效的是游戏
       硬规则：4 星不可合成。
    2. `min_heroes_on_board`：场上英雄总数低于它一律不合成，先把场面铺开。
    3. 逐对筛选每个英雄自己的 :class:`HeroMergeRule`——`max_star`（单个能到
       几星）、`min_keep`（别被合没了）、`max_total_star`（总共占多少星）、
       `merge_only_when_full`（棋盘没坐满就先别合这个英雄）。
    4. 剩下的候选按「合成优先级」挑英雄，同一英雄内部先合低星。

    第 3 步四条规则各管一个维度，互不替代：`max_star` 限制**单个**个体的高度，
    `max_total_star` 限制该英雄的**整体投入**（各个体星级之和，例如 3 个 3 星
    暴风加 1 个 1 星暴风就是 10 星），`min_keep` 保证**数量**下限，
    `merge_only_when_full` 控制**时机**。前三条设 0 即为不限制。
    """
    rules = rules if rules is not None else MergeRules()
    # 有同星主C时留给复制；没有时按洛基的合成规则处理，不能永久排除。
    slots = slots_for_loki_merge(slots, rules.main_carry, copy_enabled=rules.loki_copy_enabled)
    # 白拖的组合按无向边避开：反着拖同一对也不会成为新目标。
    excluded_pairs = frozenset(tuple(sorted(pair)) for pair in excluded_pairs)

    # 在场数量按**英雄**统计，与星级无关——星级没认出来的格子也要算进去。
    on_board: dict[str, int] = defaultdict(int)
    #: 每个英雄有几个「英雄认得出、星级读不出」的个体。只用来解释「为什么它
    #: 配不成对」——星级识别比英雄识别更容易被攻击动画压下去，而这一句缺席时
    #: 日志会显得自相矛盾（场面里明明有两个，却说没有可合的）。
    unknown_star: dict[str, int] = defaultdict(int)
    #: 每个英雄的总星级（各个体星级之和）。星级没认出来的个体只能按 0 计，
    #: 方向上偏保守地**放行**合成——总星级被低估时不会误挡。
    total_star: dict[str, int] = defaultdict(int)
    #: 每个英雄**读得出的**最高星级，给「出现几星后停合」与「冲三星」用。
    #: 读不出的不算：一格没认出来不该被当成「已经有了」。
    best_star: dict[str, int] = defaultdict(int)
    for slot in slots:
        if slot is None:
            continue
        hero, star = slot
        on_board[hero] += 1
        if star is not None:
            total_star[hero] += star
            best_star[hero] = max(best_star[hero], star)
        else:
            unknown_star[hero] += 1

    # 只有明确耗尽且坐满，才按用户要求放开主C数量保护；其他硬限制保持。
    count = heroes_on_board if heroes_on_board is not None else sum(on_board.values())
    full_for_transform = board_full if board_full is not None else bool(unlocked_slots and count >= unlocked_slots)
    if transforms_remaining == 0 and not isinstance(transforms_remaining, bool) and full_for_transform and rules.main_carry:
        carry_rule = replace(rules.for_hero(rules.main_carry), min_keep=0)
        rules = replace(rules, carry_enough_count=0,
                        heroes={**rules.heroes, rules.main_carry: carry_rule})

    # 冲三星：设了主C、而主C还没有 3 星。一有就回到平常的排序。
    rushing = bool(rules.main_carry) and best_star[rules.main_carry] < RUSH_TARGET_STAR

    # 开着「需要相连」的英雄：场上哪些个体是相连的。**一帧算一次**，下面四处挑对共用。
    connected = {
        hero: connected_indexes(slots, hero)
        for hero in on_board
        if rules.for_hero(hero).need_connected
    }
    members = {
        hero: frozenset(i for i, slot in enumerate(slots) if slot is not None and slot[0] == hero)
        for hero in connected
    }

    # 主C攒够了就谁都不合（使用者 2026-10-28）：空格招满，钱全留给升级技能。**排在僵局
    # 之前**——够了就不需要再开新格子，僵局破例为的正是开格子。星级读不出的主C照样算数量。
    carry = rules.main_carry
    if (
        carry and rules.carry_enough_count
        and on_board[carry] >= rules.carry_enough_count
        and best_star[carry] >= rules.carry_enough_star
    ):
        return MergeDecision(
            pair=None,
            reason=(
                f"主C{carry}已攒够（场上 {on_board[carry]} 个、最高 {best_star[carry]} 星，"
                f"设的是 {rules.carry_enough_count} 个且有 {rules.carry_enough_star} 星），"
                "不再合成：空格招满，钱留着升级技能"
            ),
        )

    def _stopped(hero: str, rule: HeroMergeRule) -> str | None:
        """「出现几星后停合」挡住了就返回理由。"""
        if rule.stop_after_star and best_star[hero] >= rule.stop_after_star:
            return f"出现{rule.stop_after_star}星后停合，场上已有 {best_star[hero]} 星"
        return None

    # 所有星级已知、且未达游戏硬上限（4 星）的格子，按 (英雄, 星级) 归类。
    # 这是「理论上可以合的对」，各项配置限制在此基础上再做筛除。
    mergeable: dict[tuple[str, int], list[int]] = defaultdict(list)
    for index, slot in enumerate(slots):
        if slot is None:
            continue
        hero, star = slot
        if star is None:
            continue  # 只影响配对，上面的计数已经把它算进去了
        if star >= DEFAULT_MAX_STAR:
            continue  # 4 星不可合成——游戏硬规则，任何配置都绕不过去
        mergeable[(hero, star)].append(index)

    # 棋盘是否坐满。拿不到数量时按「没坐满」处理——`merge_only_when_full`
    # 的本意就是保守等待，不确定时应当等而不是抢跑。
    #
    # **调用方应当直接告诉我们本帧有没有空格**，而不是让这里拿两个数去比。
    # 已解锁 = 空 + 占用，所以 `占用 >= 已解锁` 本来等价于「没有空格」——
    # 前提是两个数出自**同一帧**。一旦调用方对已解锁做了跨帧修正
    # （`BoardUnlockFloor` 为防僵局误判会把它抬到本局最大值），这个等价就断了，
    # 比较变成「本帧占用」对「历史最高已解锁」，`board_full` 会系统性地偏假，
    # 设了 `merge_only_when_full` 的英雄就再也合不了（实机 10:54 的回归）。
    total = heroes_on_board if heroes_on_board is not None else sum(on_board.values())
    if board_full is None:
        board_full = unlocked_slots is not None and total >= unlocked_slots

    # 逐对筛出「满足全部配置限制」的候选，同时记下每个被挡下的候选的原因。
    allowed: dict[tuple[str, int], list[int]] = {}
    #: 僵局破例那一档能动的候选（只豁免「棋盘未满不合成」，见下面的说明）。
    僵局可破: dict[tuple[str, int], list[int]] = {}
    #: 被使用者的设置保护住的英雄 → 第一条挡它的理由，用来把话说清楚。
    受保护: dict[str, str] = {}
    rejected: list[str] = []
    for (hero, star), indexes in sorted(mergeable.items()):
        if len(indexes) < 2:
            continue
        rule = rules.for_hero(hero)
        # **挡下的理由要凑齐，不能只说碰上的第一条。**
        #
        # 判定本身短路是对的（挡下就是挡下），错在报告跟着短路。实机
        # 2026-09-02 09:53:52：剑仙同时配着 `最少保留=4` 与 `棋盘未满不合成`，
        # 日志只说了前者；照它把保留调下去，剑仙**照样不合**，而第二条理由在
        # 那之前的任何一帧日志里都没出现过。
        #
        # 与「星级读不出所以配不成对必须写进日志」、「气泡没认出来和点了没进去
        # 不能共用一句话」是同一条：**日志缺的那一句，恰恰是使用者唯一需要的
        # 那一句。**
        #
        # 顺序按判定顺序，不按「哪条更重要」——使用者要照着配置界面一条条核对，
        # 而界面上就是这个顺序。
        whys: list[str] = []
        # 合成会把星级 +1，因此「已经到达上限」就不能再合了。
        if star >= rule.max_star:
            whys.append(f"最高星级={rule.max_star}")
        # 合成会让该英雄少 2 个，且产出未必还是它——按最坏情况保证保留数量。
        if on_board[hero] - _MERGE_CONSUMES < rule.min_keep:
            whys.append(f"最少保留={rule.min_keep}，在场只有 {on_board[hero]} 个")
        if rule.max_total_star and total_star[hero] >= rule.max_total_star:
            whys.append(f"总星级已达 {total_star[hero]}/{rule.max_total_star}")
        if rule.merge_only_when_full and not board_full:
            whys.append("棋盘未满不合成")
        停 = _stopped(hero, rule)
        if 停:
            whys.append(停)
        # **僵局破例那一档也要守住这些设置，只放行「棋盘未满不合成」。**
        # 僵局的前提就是坐满，那条规则的条件本来就满足了，继续拿它挡是自相矛盾
        # （2026-09-02 实机正是这么卡死的：下界比本帧高，`board_full` 算成 False）。
        # 其余三条挡的都是**不可逆**的后果——合掉使用者要留的、合出他不想要的
        # 星级、越过总星级上限。使用者拍板（2026-09-06）：宁可这一局卡住等人
        # 回来，也不该破例把它们合掉。
        #
        # **只认使用者在配置界面上明确列出来的英雄**（`rules.heroes` 里有它）。
        # 走 `default_hero` 的那些不算——出厂默认 `最少保留=1`，而「在场只有 2 个」
        # 在僵局里极其常见，把默认值也当成保护等于把这条通道整个关掉，而那正是
        # 它存在要防的事（坐满 → 召唤不进去 → 格子永远开不到 12 → 整局报废）。
        #
        # **「最少保留」可以按英雄选择在僵局里让位于开格子**（使用者 2026-10-09）：僵局只会发生在棋盘
        # 坐满、而格子还没开满 12 的时候——不合成就再也召唤不了、格子永远开不到 12。
        # 实机上雷神配了 `最少保留=3`、场上只有 3 个、棋盘只开了 7 格且坐满，三个雷神一个
        # 都动不了，整局卡死。「留几个」是**偏好**，而「棋盘开不开得了」是**前提**：
        # 前提没了，偏好再对也没有意义。**但最高星级、总星级上限、出现几星后停合仍然守着**
        # ——那三条挡的是合出他明确不想要的星级／整体投入，破例合掉不可逆。
        僵局硬拦 = (
            [
                w for w in whys
                if w != "棋盘未满不合成"
                and not (rule.relax_keep_when_stuck and w.startswith("最少保留"))
            ]
            if hero in rules.heroes
            else []
        )
        if not 僵局硬拦:
            僵局可破[(hero, star)] = indexes
        else:
            受保护.setdefault(hero, 僵局硬拦[0])
        if not whys:
            allowed[(hero, star)] = indexes
        else:
            # **一个候选仍然只占一行**：拆成多行的话，人会以为场上有好几组剑仙
            # 分别被不同的规则挡着。
            #
            # 两条以上时先报个数——`runner` 拼接多个候选用的也是 `；`，同一层级
            # 的分隔符撞在一起时，读日志的人正是会**在第一条就停下**的那种人，
            # 而这整条改动要修的就是这件事。一条时逐字不变。
            细目 = "；".join(whys)
            if len(whys) > 1:
                细目 = f"{len(whys)} 条都挡着：{细目}"
            rejected.append(f"{hero}{star}星被挡（{细目}）")

    # **星级读不出而配不成对的，也要说出来。** 不说的话日志自相矛盾：场面上
    # 明明列着两个美人鱼，结论却是「没有可合的一对」，或者更糟——僵局里绕过它
    # 去破例合了别的英雄，而使用者以为自己配的优先级没生效。
    #
    # 只在**真的因此配不成对**时说：这个英雄有两个以上在场、却凑不出任何一对
    # 星级都读得出的。星级读得出的那部分本来就够配对时，这一句是纯噪声。
    for hero, count in sorted(unknown_star.items()):
        if on_board[hero] < 2:
            continue
        if any(h == hero and len(idx) >= 2 for (h, _s), idx in mergeable.items()):
            continue
        rejected.append(
            f"{hero}配不成对（在场 {on_board[hero]} 个，其中 {count} 个星级读不出，"
            "星级不明的不参与配对）"
        )

    # 幻天使配对的池子单独算，**因为它消耗的是「各 1 个」而不是「同一个英雄 2 个」**。
    #
    # 直接复用上面那份筛选是错的：`最少保留` 那条写的是
    # `on_board[hero] - 2 < min_keep`，对只有一个的搭档恒成立（1-2 = -1），
    # 于是**每一个单独的搭档都会被挡掉**，万能牌一次都用不出去——而且日志上
    # 只会写「没有可合的一对」，看不出是被这条挡的。
    wildcard_pool: dict[tuple[str, int], list[int]] = {}
    for (hero, star), indexes in sorted(mergeable.items()):
        rule = rules.for_hero(hero)
        if star >= rule.max_star:
            continue
        # **幻天使自己豁免「最少保留」。** 出厂默认是 1，而它天生稀有、场上几乎
        # 永远只有一个（用掉就剩 0），于是这条默认规则把整个功能关掉，日志上还
        # 只写「凑不出一对」——实机 2026-08-31 16:17 就是这么空转的。
        #
        # 使用者也改不了它：公共库只列有模板目录的英雄，而幻天使按设计没有自己的
        # 模板目录（靠颜色与天使区分），永远不会出现在配置界面里。
        #
        # 豁免是安全的：留着一张万能牌没有任何价值，它的价值就是被用掉，而「省着
        # 用」已经由「凑不出普通对子才动它」那条策略保证了。**搭档那一侧照常受
        # 全部限制**——那才是使用者真正在配的东西。
        if hero != WILDCARD_HERO and on_board[hero] - 1 < rule.min_keep:
            continue
        if rule.max_total_star and total_star[hero] >= rule.max_total_star:
            continue
        if rule.merge_only_when_full and not board_full:
            continue
        if _stopped(hero, rule):
            continue
        wildcard_pool[(hero, star)] = indexes

    # **与星级无关的保护要单独算一遍。** 上面那一轮只走了「星级读得出」的候选，
    # 一个英雄要是整片星级都读不出，它压根不会出现在那里——而僵局最后一档的
    # 盲拖恰恰只挑这种英雄。不补这一遍的话，那道过滤在最该起作用的场合是空的。
    for hero, count in on_board.items():
        if hero in 受保护 or hero not in rules.heroes:
            continue
        rule = rules.for_hero(hero)
        # 盲拖那一档与破例同一条：开了 `relax_keep_when_stuck` 的英雄，「最少保留」让位。
        if count - _MERGE_CONSUMES < rule.min_keep and not rule.relax_keep_when_stuck:
            受保护[hero] = f"最少保留={rule.min_keep}，在场只有 {count} 个"
        elif _stopped(hero, rule):
            受保护[hero] = _stopped(hero, rule)

    frozen_rejected = tuple(rejected)

    # 1. 棋盘僵局：坐满了、格子又没开满 12——不合成就再也召唤不了。
    #    **先在合法候选里挑**，一个都没有时才放开限制：「让路」的本意是别让
    #    棋盘锁死，不是破例越多越好。实机上曾因不分轮次，在场上另有完全合法
    #    的一对时，仍去合了违反星级上限的那一对。
    # **僵局判定允许调用方覆盖，而「坐满」（`board_full`）不允许。**
    #
    # 两者的误判代价完全不对称。`merge_only_when_full` 是普通偏好，误判成「满」
    # 会解除它、合掉一对使用者明确不想合的（不可逆）；僵局是**最后一道兜底**，
    # 误判成「不满」会让整局卡死——而它破例之前先在合法候选里挑过一轮，
    # 真到破例那一步时本来就什么都做不了了，代价有界。
    #
    # 2026-08-10 把 `merge_only_when_full` 统一到下界，依据是「真锁死了还有僵局
    # 通道破例」——**而僵局通道用的是同一个数，一起失效了**（实机 2026-09-02：
    # 占用 10、本帧已解锁 10、下界 11，两条一起不成立，剑仙一对合不出来，一局
    # 报废）。安全网不能和它保护的规则挂在同一根绳上，所以这里留一个口子；
    # 什么时候用它由调用方按**时间**判断（遮挡是瞬时的，真僵局是永久的），
    # 见 `runner.PERSISTENT_STUCK_FRAMES`。
    if board_stuck is None:
        board_stuck = _board_is_stuck(total, unlocked_slots)
    僵局说明 = stuck_note or f"坐满 {total}/{unlocked_slots} 格且未开满 12"
    if board_stuck:
        picked = _pick_pair(
            allowed, rules.merge_priority, high_star_first=rushing, connected=connected,
            excluded_pairs=excluded_pairs, members=members,
        )
        if picked is not None:
            hero, star, first, second = picked
            return MergeDecision(
                pair=(first, second),
                reason=f"棋盘僵局（{僵局说明}）：合 {hero}{star}星，该对未违反任何设置",
                forced=True,
                rejected=frozen_rejected,
            )
        # 僵局里同样是「普通对子优先」：上面那一轮已经在 `allowed` 里挑过了。
        # 幻天使排在**破例**之前——它是一次完全合法的合成，而破例要让所有
        # 逐英雄限制统统让路，代价大得多。
        搭 = _wildcard_pair(wildcard_pool, rules.merge_priority, excluded_pairs)
        if 搭 is not None:
            搭档, star, first, second = 搭
            return MergeDecision(
                pair=(first, second),
                reason=(
                    f"棋盘僵局（{僵局说明}）："
                    f"凑不出普通对子，用 {WILDCARD_HERO}{star}星配 {搭档}{star}星"
                ),
                forced=True,
                rejected=frozen_rejected,
            )
        # **第三档：放宽，但不碾过使用者明确配的保护。** 这一档原先直接拿
        # `mergeable` 挑，无视全部逐英雄限制——实机 2026-09-06 01:07:04 于是出现
        # 同一行日志里「破例合 暴风1星」与「暴风1星被挡（最少保留=3）」并排。
        picked = _pick_pair(
            僵局可破, rules.merge_priority, high_star_first=rushing, connected=connected,
            excluded_pairs=excluded_pairs, members=members,
        )
        if picked is None:
            # 最后一档：星级读不出来的格子，同英雄两个凑一对**盲拖**。
            #
            # 常规局面下「星级读不出就不配对」是对的——等下一帧毫无损失。
            # 但僵局里等不来任何变化：坐满了不能召唤，不合成格子就开不到 12，
            # 下一帧读到的还是同一盘。实机 09:30:11 就是这么停死的（一整帧
            # 除美人鱼外星级全掉），日志每帧重复同一句「凑不出任何可合的一对」。
            #
            # 盲拖的代价有上限且已经量过：使用者确认两个 4 星拖到一起**什么都
            # 不发生、原地弹回**。最坏是白拖一次，而不动是这一局彻底报废。
            # 仍然只在同一个英雄内部配对——不同英雄本来就合不了，那才是纯白点。
            # 盲拖同样不碰受保护的英雄：星级不明时更该保守——万一那一对正是
            # 使用者要留的，合掉了不可逆，而「白拖一次」的代价论证不覆盖这种。
            blind = {
                键: 位 for 键, 位 in _blind_pairs(slots).items() if 键[0] not in 受保护
            }
            picked = _pick_pair(blind, rules.merge_priority, connected=connected,
                                excluded_pairs=excluded_pairs, members=members)
            if picked is None:
                # **说清是被谁的哪条设置挡住的。** 只说「凑不出任何可合的一对」
                # 的话，使用者看到的是「棋盘满了、明明有两个暴风、程序说凑不出」
                # ——而真正该做的是去把那一项调一下。日志缺的那一句，恰恰是他
                # 唯一需要的那一句。
                挡 = "；".join(f"{h}（{因}）" for h, 因 in sorted(受保护.items()))
                护 = f"；剩下的都被你的设置护着：{挡}" if 挡 else ""
                return MergeDecision(
                    pair=None,
                    reason=(
                        f"棋盘僵局（{僵局说明}）但凑不出任何可合的一对"
                        f"（4 星不可合成）{护}"
                    ),
                    forced=True,
                    rejected=frozen_rejected,
                )
            hero, _star, first, second = picked
            return MergeDecision(
                pair=(first, second),
                reason=(
                    f"棋盘僵局（{僵局说明}）："
                    f"凑不出一对星级**都**读得出的，盲合两个{hero}以免棋盘锁死"
                    "（真是两个 4 星则原地弹回，代价只有一次白拖）"
                ),
                forced=True,
                rejected=frozen_rejected,
            )
        hero, star, first, second = picked
        return MergeDecision(
            pair=(first, second),
            reason=(
                f"棋盘僵局（{僵局说明}）："
                f"没有合法候选，破例合 {hero}{star}星以免棋盘锁死"
            ),
            forced=True,
            rejected=frozen_rejected,
        )

    # 2. 场面太薄就先别合。
    if total < rules.min_heroes_on_board:
        return MergeDecision(
            pair=None,
            reason=f"场上英雄数下限={rules.min_heroes_on_board}，当前只有 {total} 个",
            rejected=frozen_rejected,
        )

    # 3. 剩下的按「合成优先级」挑，**与僵局那条共用同一套排序**（`_pick_pair`）：
    #    优先级第一、同英雄内先合低星、没列进顺序的英雄排最后。
    #
    #    这里原先**不看** `merge_priority`，只「先合低星」，同星级时按格位先后。
    #    使用者据此报过一次「两个 1 星美人鱼和两个 1 星剑仙，为什么先合剑仙」
    #    ——那一帧碰巧是僵局，行为其实没错，但顺带暴露了这条：常规局面下那份
    #    顺序压根不生效，而它在界面上就叫「顺序」，没人会以为它只在僵局里管用。
    #    使用者拍板（2026-08-09）：「僵局才不看，非僵局要看优先级」。
    #
    #    代价写在测试里（`合成优先级Tests::test_优先级压过先合低星`）：高星的
    #    高优先英雄会插到低星前面，「低星便宜、能滚雪球」那条让位。没配顺序时
    #    仍然退回先合低星——`_pick_pair` 对空顺序天然就是这个行为。
    picked = _pick_pair(
        allowed, rules.merge_priority, high_star_first=rushing, connected=connected,
        excluded_pairs=excluded_pairs, members=members,
    )
    if picked is None:
        # **凑不出普通对子了，这才动幻天使**（使用者拍板 2026-08-31）。
        # 顺序写在这里就是那条策略本身：`allowed` 先挑，挑不出来才轮到万能牌。
        搭 = _wildcard_pair(wildcard_pool, rules.merge_priority, excluded_pairs)
        if 搭 is not None:
            搭档, star, first, second = 搭
            return MergeDecision(
                pair=(first, second),
                reason=(
                    f"凑不出普通对子，用 {WILDCARD_HERO}{star}星配 {搭档}{star}星"
                    "（万能牌，产出随机）"
                ),
                rejected=frozen_rejected,
            )
        return MergeDecision(
            pair=None,
            # 被挡下的明细由 `rejected` 单独承载，不在这里重复一遍。
            reason="没有可合的一对",
            rejected=frozen_rejected,
        )
    hero, star, first, second = picked
    # 开着「需要相连」的英雄要把这一点说出来：日志里看到「先合了一个相连的雷神」的人，
    # 需要知道那是因为**已经没有不相连的了**，而不是这条规则没生效。
    相连 = ""
    if hero in connected:
        连着 = sum(1 for i in (first, second) if i in connected[hero])
        相连 = (
            "；需要相连：挑的是不相连的两个" if not 连着
            else f"；需要相连：已没有不相连的可合，只好动 {连着} 个相连的"
        )
    if rushing and star < RUSH_TARGET_STAR and hero not in members:
        # 与平常那句**必须分得开**：看日志的人要知道这一下为什么没按优先级走。
        return MergeDecision(
            pair=(first, second),
            reason=(
                f"合 {hero}{star}星（冲三星：主C {rules.main_carry} 还没有 "
                f"{RUSH_TARGET_STAR} 星，先合2星升3星，其次合1星，同星级按合成优先级）{相连}"
            ),
            rejected=frozen_rejected,
        )
    how = "按合成优先级" if rules.merge_priority else "先合低星"
    return MergeDecision(
        pair=(first, second),
        reason=f"合 {hero}{star}星（{how}，同英雄内先合低星）{相连}",
        rejected=frozen_rejected,
    )


def find_merge_pair(
    slots: Sequence[tuple[str, int | None] | None],
    rules: MergeRules | None = None,
    *,
    heroes_on_board: int | None = None,
    unlocked_slots: int | None = None,
    board_full: bool | None = None,
) -> tuple[int, int] | None:
    """:func:`decide_merge` 的简写：只要那一对，不要理由。"""
    return decide_merge(
        slots,
        rules,
        heroes_on_board=heroes_on_board,
        unlocked_slots=unlocked_slots,
        board_full=board_full,
    ).pair


@dataclass(frozen=True)
class BattleSnapshot:
    """一帧战斗画面里做决策所需的全部信息。

    `hero_count` 与 `occupied_slots` 在本游戏中恒等（一格一个英雄），拆成两个
    字段是为了让「英雄少于 5 个」与「还有空格」两条规则各自读自己的语义。
    `summon_cost`/`upgrade_cost` 为 ``None`` 表示数值未识别（费用被缩写成
    ``1.0K`` 之类），此时只有依赖它们的第 2 条规则失效，其余决策照常。
    """

    hero_count: int
    unlocked_slots: int
    occupied_slots: int
    can_afford_summon: bool
    can_afford_upgrade: bool
    #: 可合成的一对格位下标，由 :func:`find_merge_pair` 得出；``None`` 表示
    #: 没有可合成组合（也包括「星级没认出来所以不敢合」）。
    merge_pair: tuple[int, int] | None = None
    summon_cost: int | None = None
    upgrade_cost: int | None = None
    #: 场上英雄数下限：不到这个数就一路召唤，不去强化。
    #:
    #: 生产装配填的是 `英雄合成规则 → 场上英雄数下限`（出厂三份方案都是 5），
    #: **与合成读的是同一个数**。这里原先写死 5、合成那边读配置——两处各写各的，
    #: 把配置改成 6 只有一半生效，而且日志上看不出来（合成日志印的是配置值，
    #: 战斗动作用的却是写死的 5）。
    #:
    #: 默认仍是 5 而不是 `DEFAULT_MIN_HEROES_ON_BOARD`（那是 0）：那个 0 的含义是
    #: 「合成不设门槛」，照搬过来会让没接装配的调用方**完全失去**铺场阶段。
    min_heroes_on_board: int = 5
    #: 场上主C的最高星级（没配主C、不在场或读不出为 0），给分段节奏用。
    carry_star: int = 0
    #: 屏幕右侧那个坐骑技能图标这一帧显示的是哪个技能，以及它的点击坐标
    #: （**已换算回实际客户区**）。没有图标或认不出时为 ``None``。
    #:
    #: 放在战斗快照里而不是另开一路参数，是因为它就是这一帧战斗画面的一部分，
    #: 与棋盘、资源同来源；另开一路会让 `step` 的签名再长一截，而每一个新参数
    #: 都要在 `engine_router` 里再转发一次。
    mount_skill: str | None = None
    mount_point: tuple[int, int] | None = None
    #: 当前第几波（顶部「波次: N」）。读不出为 ``None``——上层据此一律不放技能。
    wave: int | None = None
    #: 机关技能：时钟/爆燃图标状态、点击坐标（已换算）与城墙血量比例。没接识别器时全空。
    mech_clock_present: bool = False
    mech_fire_ready: bool = False
    mech_clock_point: tuple[int, int] | None = None
    mech_fire_point: tuple[int, int] | None = None
    wall_hp: float | None = None
    #: 该用变身术的那一格（`transform_policy.pick_transform_slot`）；不该变为 ``None``。
    #: 每局还剩几次由引擎记，这里只回答「按棋盘看该不该变、变哪一格」。
    transform_slot: int | None = None
    #: 那一格认出来的英雄，点「变身术」前拿它核对详情面板。
    transform_hero: str = ""
    #: 顶上那颗「准备完成」还在不在（跳关机制，游戏 2026-10 更新）。
    #: 在的话这一帧**什么都先别干**，先把它点掉——使用者 2026-10-06 的要求。
    ready_prompt: bool = False
    #: 点过「准备完成」、按钮变灰写着「等待中…」：照常合成召唤强化，但还没开打。
    ready_waiting: bool = False
    #: 合成刚拖出，等待棋盘回看；此时只放到点的坐骑技能，不插入新的棋盘动作。
    board_action_pending: bool = False
    #: 特殊洛基源格 → 同星主C目标格；复制不升星、不会把目标消耗掉。
    copy_pair: tuple[int, int] | None = None
    #: 独立底部位置的复制使用实际客户区坐标；普通棋盘格仍可走slot_point。
    copy_points: tuple[tuple[int, int], tuple[int, int]] | None = None

    @property
    def merge_available(self) -> bool:
        """是否有可合成组合。刻意做成派生属性而不是独立字段——两者若能各写
        各的，早晚会出现「说有可合成但拿不出是哪两格」的不一致状态。"""
        return self.merge_pair is not None


def choose_battle_action(snapshot: BattleSnapshot) -> str:
    """这一帧点什么：合成 / 召唤 / 强化 / 干等。

    判定顺序自上而下、命中即止：

    1. 有可合成组合就合成；
    2. 召唤不成（买不起，或棋盘没有空的已解锁格子）——能强化就强化，否则干等；
    3. **场上英雄数不足下限就召唤**，哪怕召唤更贵——先把场面铺开；
    4. **棋盘还没坐满就召唤**，除非召唤确实比强化贵而强化又买得起。

    第 3 条压过费用的**由使用者拍板**。原先「召唤费用高于强化且强化付得起就先
    强化」排在英雄数之前，实机表现是开局场上只有 2 个英雄就去点强化——开局
    召唤 90 / 强化 100 这类倒挂很常见。

    第 4 条同样由使用者拍板（2026-08-06）。此前是「够了下限之后一律强化优先」，
    实机 13:02:11 那一帧 `场上 8/9 格`——空着一格却一路点强化。多一个英雄意味着
    多一次配对机会，而格子本来就靠召唤解锁。

    **费用因此重新回到决策里。** 它曾被降级成「只进日志、不驱动任何决策」，理由
    是当时唯一用得上它的分支永远得不出不同结论；现在它是第 4 条的例外条件。
    """
    can_upgrade = snapshot.can_afford_upgrade
    can_summon = (
        snapshot.can_afford_summon
        and snapshot.occupied_slots < snapshot.unlocked_slots
    )

    if snapshot.merge_available:
        return "merge"
    if not can_summon:
        # 「召唤不了」既包括买不起，也包括棋盘没空位。
        return "upgrade" if can_upgrade else "wait"
    if snapshot.hero_count < snapshot.min_heroes_on_board:
        return "summon"
    if can_upgrade and _summon_is_pricier(snapshot):
        return "upgrade"
    return "summon"


def _summon_is_pricier(snapshot: "BattleSnapshot") -> bool:
    """召唤是不是**确实**比强化贵。

    读不出来的费用按「≥1000」处理：破千才会被缩写成 `1.0K`，所以读得出的那个
    一定更小。两个都读不出就比不出贵贱，返回 ``False``——**例外要有正面证据才能
    推翻主规则**，而主规则是「棋盘没坐满就召唤」。
    """
    summon, upgrade = snapshot.summon_cost, snapshot.upgrade_cost
    if summon is None and upgrade is None:
        return False
    if summon is None:
        return True
    if upgrade is None:
        return False
    return summon > upgrade

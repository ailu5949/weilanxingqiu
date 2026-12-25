# -*- coding: utf-8 -*-
"""队员路线的纯逻辑决策：找队、抢位、进队。不含任何图像识别代码。

与队长路线的关键差别在**抢队伍这件事本身**。使用者的描述是：

    「队伍招募是动态刷新的内容，最新的会在最下面，然后很多人会抢着进队伍，
      所以有可能你点击的队伍已经满了，所以要快速。」

由此得出两条与队长路线相反的取舍：

- **「该队伍已经满员」是常态，不是异常。** 它每几次点击就会出现一次，把它记成
  WARNING 会让人习惯性忽略警告——这个坑本项目已经踩过一次（冷却拒绝被记成
  WARNING，使用者据此误判为「还是被拒绝了」，实际五道门控全过）。因此它只记
  DEBUG，且**不计入任何失败预算**；
- **要快，但不能一直快。** 使用者最初的说法是「每 500ms 点一次，点 50 次后停，
  保持一定频率点击」。这里把它换成**时间预算**而不是次数：次数在不同刷新速度、
  不同机器上含义会漂（识别慢的机器点 50 次可能已经过去两分钟），而「抢了多久」
  才是使用者真正关心的量。50 次 × 500ms ≈ 25 秒，因此快节奏阶段就定 25 秒，
  原意保持不变，只是换了个不会漂的单位。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


@dataclass(frozen=True)
class JoinPacing:
    """点【加入】的节奏：先快后慢，总时长有上限。

    先快是因为要抢；后慢是因为抢不到时继续高频点击既没用又显得机械（固定高频
    本身就是「非人操作」的特征，与点击后随机等待是同一个考虑）。
    """

    #: 快节奏阶段的间隔与时长。25 秒 ≈ 使用者原本说的「500ms 点一次、点 50 次」。
    fast_interval_seconds: float = 0.5
    fast_phase_seconds: float = 25.0
    #: 慢节奏阶段的间隔。抢不到就退到这个频率继续等新队伍刷出来。
    slow_interval_seconds: float = 2.0
    #: 一轮找队的总时长上限。到点就结束这一轮，交给调用方决定是重来还是停手。
    total_budget_seconds: float = 180.0

    def __post_init__(self) -> None:
        for name in (
            "fast_interval_seconds",
            "fast_phase_seconds",
            "slow_interval_seconds",
            "total_budget_seconds",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"JoinPacing.{name} 必须是正数")
        if self.fast_phase_seconds > self.total_budget_seconds:
            raise ValueError("JoinPacing：快节奏阶段不能长过总预算")


def next_join_delay(elapsed_seconds: float, pacing: JoinPacing | None = None) -> float | None:
    """本轮已经找了 `elapsed_seconds` 秒，下一次点【加入】该等多久。

    返回 ``None`` 表示**本轮预算已用完**——由调用方决定是重开一轮还是停手。
    这里刻意不替它决定：那是流程层的事，与「隔多久点一下」不是一回事。
    """
    pacing = pacing or JoinPacing()
    if elapsed_seconds < 0:
        raise ValueError("elapsed_seconds 不能为负")
    if elapsed_seconds >= pacing.total_budget_seconds:
        return None
    if elapsed_seconds < pacing.fast_phase_seconds:
        return pacing.fast_interval_seconds
    return pacing.slow_interval_seconds


def layers_still_to_tick(
    configured: tuple[str, ...], checked: frozenset[str]
) -> tuple[str, ...]:
    """还需要勾选哪些难度层，按配置顺序。

    只管「该勾还没勾」的，**不管多勾的**：难度筛选多勾一个的后果是可能进到别的
    层的队伍，而少勾一个的后果是本该能进的队伍被筛掉。两者都不好，但前者可以在
    进队后由「实际层数与配置不符」另行拦截，后者则完全没有痕迹可查。

    `checked` 用集合而不是顺序表，是因为画面上的勾选状态本就没有顺序可言。
    """
    return tuple(layer for layer in configured if layer not in checked)


def all_layers_ticked(configured: tuple[str, ...], checked: frozenset[str]) -> bool:
    """配置要的层是否都已勾上。"""
    return not layers_still_to_tick(configured, checked)


#: 难度列表刚点开时，**第一可见行**是这一层。
#:
#: 实机截图 `初始进入的难度选择.png`：一屏 5 行，自上而下是彩虹1~5层。而另一张
#: 已勾选的截图里第一可见行是「第10层」，其下依次是第11、第12、彩虹1、彩虹2层
#: ——两张拼起来说明整个列表自上而下难度递增，且**第10~12层在彩虹段上方**。
#: 因此首次点开要选普通层，得**往回拖**（视野向上）。
FIRST_VISIBLE_LAYER_ON_OPEN = "彩虹1层"


def difficulty_filter_applies(picker_present: bool, configured: tuple[str, ...]) -> bool:
    """这一局要不要去动难度筛选。

    **有的账号根本没有「选择难度」这个控件**——关卡打得少时招募频道里不显示它
    （实机截图 `无难度选择的账号招募频道截图.png`）。使用者的原话：「这个时候
    选择的难度就可以不用管了，不然还要匹配对话框中的难度层数太麻烦，有队就进
    就行了」。

    所以控件不在时**整段跳过**，直接去抢队伍——而不是暂停等人来看。这与队长
    路线「拿不准就暂停」的取舍不同：这里「拿不准」的是一个**筛选条件**，跳过它
    最坏是进到别的层的队伍；而暂停的代价是整条路线在这类账号上完全不可用。

    配置了却没有控件，也照样跳过：控件不存在时那份配置无处可用，不是错误。
    """
    return picker_present and bool(configured)


@dataclass(frozen=True)
class DifficultyRow:
    """难度弹框里**当前可见**的一行。

    带坐标是因为这一行的位置随拖动而变，没有固定点可以事先登记——与棋盘格位
    同类。名字取自行内文字「合作模式-第10层」的后半截，前缀恒定不参与识别。
    """

    name: str
    ticked: bool
    point: tuple[int, int] | None = None


@dataclass(frozen=True)
class JoinCandidate:
    """招募列表里一个完整可点的「加入」：点哪里，以及那一行名字的指纹（可能取不到）。"""

    point: tuple[int, int]
    #: 名字区域灰度小图，见 `team_blacklist`。不参与相等比较。
    name_crop: object = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class RecruitSnapshot:
    """招募频道这一帧的可操作内容，由视觉层产出。

    `picker_present` 单独成一项而不是"`选择难度`区域认没认出来"的副产品：
    关卡打得少的账号根本没有这个控件，那不是识别失败，是页面本来就没有。
    """

    #: 底部有没有「选择难度」控件。没有就整段跳过难度筛选。
    picker_present: bool
    #: 最底部那个可点的「加入」按钮坐标；这一帧没有就是 ``None``（常态）。
    join_point: tuple[int, int] | None = None
    #: 难度弹框当前可见的行。弹框没开时为空。
    visible_layers: tuple[DifficultyRow, ...] = ()
    #: 拖动难度列表的起止坐标。目标层不在视野里时用它把列表拖回去。
    #:
    #: 由视觉层给而不是engine自己算：engine 不该知道任何像素几何，而弹框的
    #: 位置和行高本来就是视觉层量出来的，同一处来源不会各算各的。
    scroll_from: tuple[int, int] | None = None
    scroll_to: tuple[int, int] | None = None
    #: 底部「合作模式 / 保卫宠物」切换条上亮着的是不是合作模式（游戏 2026-09 更新
    #: 后才有）。``None`` = 两半都不亮，即旧版界面、没有这条切换。
    #:
    #: 保卫宠物亮着时列表里是**别的玩法**的队伍，抢进去就是去打保卫宠物。
    coop_tab_selected: bool | None = None
    #: 三页签版上亮着的是不是「保卫宠物」。保卫宠物玩法下**只有它是 True 才加入**。
    pet_tab_selected: bool | None = None
    #: 「选择难度」控件**实际所在**的中心。游戏 2026-09 更新把它往上挪了 60 像素
    #: （参考尺度），原位置变成了合作模式/保卫宠物切换条的中缝——所以点在量出来
    #: 的地方，不点登记坐标。``None`` 时退回登记坐标（只在手搓快照的测试里出现）。
    picker_point: tuple[int, int] | None = None
    #: 所有完整可见的「加入」，**从下往上**排（第一个就是 `join_point`）。队伍黑名单
    #: 靠它跳过某一行；手搓快照的老调用方不给就是空，引擎退回只用 `join_point`。
    join_candidates: tuple[JoinCandidate, ...] = ()


def next_layer_to_tick(
    configured: tuple[str, ...], visible: tuple[DifficultyRow, ...], ticked: frozenset[str]
) -> DifficultyRow | None:
    """可见行里第一个「配置要、但还没勾上」的层，按**配置顺序**挑。

    `ticked` 是本轮已经勾过的层——弹框一次只露 5 行，勾完往下拖之后先前那些
    行就看不见了，只看当前画面无法判断"是不是都勾完了"。

    已经勾上的绝不再点：在这个控件上再点一次是**取消勾选**，比没勾还糟——
    看起来像已经处理过了，实际把它撤了。
    """
    already = set(ticked) | {row.name for row in visible if row.ticked}
    for layer in configured:
        if layer in already:
            continue
        for row in visible:
            if row.name == layer:
                return row
    return None


class ReadyButton(Enum):
    """队员等待页底部那颗大按钮当前是哪张脸。

    同一位置轮流显示三种，与矿区底部那颗是同一类：按钮本身就是这一页的权威，
    「现在是不是彩虹层」「准备了没有」都不必另外推算。
    """

    #: 彩虹层未准备。**要点它**——不点双方一直干等，而日志上看不出异常。
    READY = "准备"
    #: 彩虹层已准备。**绝不能点**：再点一次是取消准备。
    CANCEL_READY = "取消准备"
    #: 非彩虹层。纯提示，点不动。
    WAITING_CAPTAIN = "等待队长进入挑战"


@dataclass(frozen=True)
class MemberWaitingSnapshot:
    """队员等待页这一帧的可操作内容，由视觉层产出。

    `button` 为 ``None`` 表示这颗按钮没认出来——**不是错误**，也不产生任何动作。
    认不出时选「不点」而不是「点」：这一页的两个方向不对称，不点只是干等（与非
    彩虹层的正常行为一样），点错则是准备→取消→准备的死循环。
    """

    button: ReadyButton | None = None
    button_point: tuple[int, int] | None = None


def should_press_ready(snapshot: MemberWaitingSnapshot | None) -> bool:
    """这一帧要不要点「准备」。

    只有一张脸会返回真。写成显式的白名单而不是「不是取消准备就点」，是因为后者
    会把 ``None``（认不出）也算进去——那正是最该按兵不动的情形。
    """
    if snapshot is None or snapshot.button_point is None:
        return False
    return snapshot.button is ReadyButton.READY


#: 层名 → 先后次序。**从名字算，不维护清单**：游戏加层时自动就对。
#:
#: 普通层与彩虹层是两段，彩虹段整体在普通段之后（实机截图证实：第10、11、12层
#: 紧接着就是彩虹1层）。用 100 而不是 12 作为偏移，是留出余量——将来普通层加到
#: 第 13、14 层时不必回来改这个数。
_RAINBOW_OFFSET = 100


def layer_sort_key(layer: str | None) -> int | None:
    """层名在列表里的先后次序；认不出返回 ``None``。

    认不出**绝不猜**：拿一个瞎猜的次序去定拖动方向，会朝反方向一路翻到头。
    """
    if not layer:
        return None
    for prefix, offset in (("彩虹", _RAINBOW_OFFSET), ("第", 0)):
        if layer.startswith(prefix):
            digits = layer[len(prefix) :].removesuffix("层")
            if digits.isdigit():
                return offset + int(digits)
    return None


def scroll_direction(
    *, remaining: tuple[str, ...], visible: tuple[str | None, ...]
) -> str | None:
    """还差的层在当前视野的哪一边：``"up"`` / ``"down"`` / ``None``（不用拖或拿不准）。

    这个函数存在的理由是一次实机故障：拖动方向原先**写死成往上翻**（理由是「普通层
    在彩虹段上方」）。配第10~12层时碰巧对，配彩虹6层及以下就永远找不到——那些层在
    初始视野下面，程序却一路往上翻到第1层，再把剩下的拖动次数全烧在顶端。使用者
    看到的就是「滑到第一层，然后还一直往上拖」。

    **上下都有时先往上**：先把一个方向走完再回头，比来回横跳强。

    可见行一个都认不出时返回 ``None``——此时无从判断方向，拖哪边都是赌。
    """
    seen = [key for key in map(layer_sort_key, visible) if key is not None]
    if not seen:
        return None
    wanted = [key for key in map(layer_sort_key, remaining) if key is not None]
    if not wanted:
        return None
    if any(key < min(seen) for key in wanted):
        return "up"
    if any(key > max(seen) for key in wanted):
        return "down"
    return None

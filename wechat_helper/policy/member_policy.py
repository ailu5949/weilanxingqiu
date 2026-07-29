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

from dataclasses import dataclass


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

# -*- coding: utf-8 -*-
"""工会任务：领任务奖励、每日捐献、美人鱼砍价（使用者 2026-10-05）。

从领地页底栏第 5 格「公会」进去，任务奖励按间隔复查；捐献和砍价**每天一次**
（`DailyProgress`，跨天清零）：

    公会页面 ──「每日捐献」→ 免费一次 + 钻石两次 →「恭喜获得」→ 关掉弹窗
            ├── 右下角美人鱼 → 砍价一次 →「恭喜获得」→ 返回
            └── 最后「公会任务」→ 逐条领取 + 三个宝箱 → 关掉奖励／未解锁说明

## 两处必须认、不能图省事

- **任务行那颗按钮有两张脸**：金黄的「领取」与青绿的「前往」。**点错是有后果的**
  ——「前往」会跳到别的页面去（打公会 BOSS、洗装备……），而这条支线只想领奖。
  判据是颜色（`guild_detector`），实测黄 0.86 对青 0.00。
- **砍价按钮砍完会变成「我要购买」**，那一下**绝不能点**（使用者拍板：砍完直接
  返回）。两张脸底色都是金黄，所以改用模板互比。「我要购买」在这个模块里连动作名
  都没有，物理上点不到。

## 钻石捐献是使用者明确要的

右边那颗「钻石 10」每天点两次是使用者 2026-10-05 拍板的（「免费 + 钻石两次都点」）。
这是本项目里少数几处**自动花钻石**的地方，所以次数写死成 2、不做成可调——
调大一次就是每天多烧钻石，而那种配置项没人会去复查。
"""
from __future__ import annotations

import logging
import time

from wechat_helper.actions import ActionIntent, ActionOutcome
from wechat_helper.policy.guild_policy import bargain_due

logger = logging.getLogger(__name__)

#: 领地页底栏第 5 格「公会」。
ACTION_ENTER_GUILD = "公会入口"
#: 公会页面上那三处入口。
ACTION_OPEN_TASKS = "公会任务入口"
ACTION_OPEN_DONATE = "每日捐献入口"
ACTION_OPEN_BARGAIN = "美人鱼砍价入口"
#: 公会任务弹窗：四行各一颗「领取」，上面三个进度宝箱，右上角关闭。
ACTION_CLAIM_ROWS = tuple(f"公会任务领取第{i + 1}行" for i in range(4))
ACTION_CLAIM_CHESTS = tuple(f"公会任务宝箱第{i + 1}个" for i in range(3))
ACTION_CLOSE_TASKS = "公会任务弹窗关闭"
#: 公会捐献弹窗：免费、钻石，以及右上角关闭。
ACTION_DONATE_FREE = "公会捐献免费"
ACTION_DONATE_GEM = "公会捐献钻石"
ACTION_CLOSE_DONATE = "公会捐献弹窗关闭"
#: 砍价页：那颗「砍价」，以及左下返回箭头。
ACTION_BARGAIN = "美人鱼砍价"
ACTION_BARGAIN_BACK = "美人鱼砍价返回"
#: 公会那边领奖之后「恭喜获得」的落点。**不能共用矿区那个**：底下压着的是公会页面，
#: 那儿有入口牌子。
ACTION_REWARD_BLANK = "公会恭喜获得空白处"
#: 公会页面退回领地页：底栏第 4 格「领地」。
ACTION_LEAVE_GUILD = "领地按钮"

#: 本支线认得的页面。**`GUILD_REWARD` 也在里面**——公会这边的「恭喜获得」盖在
#: 公会任务弹窗上，而那个弹窗的 5 个锚点一个都没被盖住，所以它单独立了一个状态。
GUILD_STATES = frozenset(
    {"GUILD_HOME", "GUILD_TASKS", "GUILD_DONATE", "GUILD_BARGAIN", "GUILD_REWARD",
     "GUILD_TASK_REWARD_TOOLTIP"}
)

#: 每一页怎么退出去——只给 `engine_router` 的孤儿自愈用。
ESCAPE_ACTIONS = {
    "GUILD_HOME": ACTION_LEAVE_GUILD,
    "GUILD_TASKS": ACTION_CLOSE_TASKS,
    "GUILD_DONATE": ACTION_CLOSE_DONATE,
    "GUILD_BARGAIN": ACTION_BARGAIN_BACK,
    "GUILD_REWARD": ACTION_REWARD_BLANK,
    "GUILD_TASK_REWARD_TOOLTIP": ACTION_REWARD_BLANK,
}

#: 钻石捐献每天点几次。**写死，不做成可调**，见模块说明。
GEM_DONATIONS = 2

#: 这一趟最多点几下。四行领取 + 三个宝箱 + 各自的「恭喜获得」+ 捐献三次 + 砍价一次，
#: 加上进出几步，留足余量。
MAX_GUILD_ACTIONS = 40

_PERMANENT_REJECTIONS = frozenset({ActionOutcome.REJECTED_UNREGISTERED_ACTION})
_OK = (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN)


class GuildFlow:
    """跑一趟工会任务。领奖按间隔，捐献和砍价按天记。"""

    def __init__(
        self,
        *,
        claim_tasks: bool,
        donate: bool,
        bargain: bool,
        tasks_progress=None,
        donate_progress=None,
        bargain_progress=None,
        bargain_after_hour: int = 0,
        now_hour=None,
        claim_interval_minutes: int = 120,
        clock=time.monotonic,
    ) -> None:
        self._tasks_on = bool(claim_tasks)
        self._donate_on = bool(donate)
        self._bargain_on = bool(bargain)
        self._tasks_progress = tasks_progress
        self._claim_interval_minutes = claim_interval_minutes
        self._clock = clock
        self._tasks_last_at: float | None = None
        self._donate_progress = donate_progress
        self._bargain_progress = bargain_progress
        #: 几点以后才去砍（0 = 立即）。砍得越晚价格越低，见
        #: `policy.guild_policy.bargain_due`。
        self._bargain_after_hour = int(bargain_after_hour or 0)
        self._now_hour = now_hour or _现在几点
        self.finished = False
        self._tasks_pending = False
        self._donate_pending = False
        self._bargain_pending = False
        self._actions = 0
        self._chests_clicked = 0
        self._free_done = False
        self._gems_done = 0

    # ------------------------------------------------------------------ 状态

    def start_round(self) -> None:
        self.finished = False
        self._actions = 0
        #: 三个进度宝箱点到第几个了（**从左到右依次点一次**，使用者给的简化做法：
        #: 点不到的那个什么都不会发生，而「这个宝箱到底能不能领」要再做一套识别）。
        self._chests_clicked = 0
        self._free_done = False
        self._gems_done = 0
        self._tasks_pending = self.tasks_due()
        self._donate_pending = self._donate_on and not _done_today(self._donate_progress)
        self._bargain_pending = (
            self._bargain_on
            and not _done_today(self._bargain_progress)
            # **没到点就这一轮不做**，下一轮再问一次。判据是「当前 ≥ 设定」，
            # 不是「正好在那个点」——挂机不保证那一刻恰好在跑。
            and bargain_due(self._bargain_after_hour, now_hour=self._now_hour())
        )

    @property
    def pending(self) -> bool:
        return self._tasks_pending or self._donate_pending or self._bargain_pending

    def tasks_due(self) -> bool:
        """领奖按间隔复查；第一次不受旧的当天完成记录限制。"""
        return self._tasks_on and (
            self._tasks_last_at is None
            or self._clock() - self._tasks_last_at >= self._claim_interval_minutes * 60
        )

    def reset_claim_timer(self) -> None:
        """新一天在安全接缝重新检查，不受昨天的两小时间隔限制。"""
        self._tasks_last_at = None

    # ------------------------------------------------------------------ 决策

    def step(self, state: str, confidence: float, make_intent, *, tasks=None, bargain=None):
        if state not in GUILD_STATES:
            return None

        def 点(action: str) -> ActionIntent:
            return make_intent(action, state, confidence)

        if self._actions >= MAX_GUILD_ACTIONS:
            logger.warning(
                "工会那一趟连点 %s 下还没走完，收手——多半是某个坐标点不中",
                MAX_GUILD_ACTIONS,
            )
            self.give_up("动作次数达到上限")
            return 点(ESCAPE_ACTIONS[state])

        if state in ("GUILD_REWARD", "GUILD_TASK_REWARD_TOOLTIP"):
            return 点(ACTION_REWARD_BLANK)

        if state == "GUILD_HOME":
            if self._donate_pending:
                return 点(ACTION_OPEN_DONATE)
            if self._bargain_pending:
                return 点(ACTION_OPEN_BARGAIN)
            if self._tasks_pending:
                return 点(ACTION_OPEN_TASKS)
            self.finished = True
            return 点(ACTION_LEAVE_GUILD)

        if state == "GUILD_TASKS":
            return self._tasks_step(tasks, 点)
        if state == "GUILD_DONATE":
            return self._donate_step(点)
        return self._bargain_step(bargain, 点)

    def _tasks_step(self, tasks, 点):
        if not self._tasks_pending:
            return 点(ACTION_CLOSE_TASKS)
        行 = tasks.next_row() if tasks is not None else None
        if 行 is not None:
            # **只点金黄的那颗。** 青绿的「前往」会跳到别的页面去。
            return 点(ACTION_CLAIM_ROWS[行])
        if self._chests_clicked < len(ACTION_CLAIM_CHESTS):
            return 点(ACTION_CLAIM_CHESTS[self._chests_clicked])
        self._finish_tasks("逐条领完了，三个宝箱也各点过一次")
        return 点(ACTION_CLOSE_TASKS)

    def _donate_step(self, 点):
        if not self._donate_pending:
            return 点(ACTION_CLOSE_DONATE)
        if not self._free_done:
            return 点(ACTION_DONATE_FREE)
        if self._gems_done < GEM_DONATIONS:
            return 点(ACTION_DONATE_GEM)
        self._finish_donate(f"免费一次、钻石 {GEM_DONATIONS} 次都捐过了")
        return 点(ACTION_CLOSE_DONATE)

    def _bargain_step(self, bargain, 点):
        if not self._bargain_pending:
            return 点(ACTION_BARGAIN_BACK)
        砍 = getattr(bargain, "can_bargain", None)
        if 砍 is True:
            return 点(ACTION_BARGAIN)
        if 砍 is False:
            # 按钮变成「我要购买」＝今天砍过了。**那一下绝不点**（使用者拍板）。
            self._finish_bargain("今天已经砍过了（按钮是「我要购买」）")
        else:
            # **读不出不记当天**：下一轮重来一趟只是白跑，而记了就把今天这一次丢掉。
            self._finish_bargain("这一帧读不出那颗按钮是哪张脸", 记当天=False)
        return 点(ACTION_BARGAIN_BACK)

    def give_up(self, reason: str) -> None:
        """外面决定这一轮不做了（眼下只有「认不出页面的保底点完了」这一处）。

        **三样一起放下，而且都不记进当天**：记了的话一次卡壳就把今天的任务奖励、
        捐献与砍价一起丢掉，而下一轮重来一趟的代价只是白跑。
        """
        if not self.pending:
            return
        logger.warning("工会任务这一轮放弃：%s", reason)
        self._finish_tasks(reason, 记当天=False)
        self._finish_donate(reason, 记当天=False)
        self._finish_bargain(reason, 记当天=False)

    def _finish_tasks(self, reason: str, *, 记当天: bool = True) -> None:
        if not self._tasks_pending:
            return
        self._tasks_pending = False
        # 无论正常完成还是失败，都等间隔再试，避免立即反复绕道。
        self._tasks_last_at = self._clock()
        if 记当天 and self._tasks_progress is not None:
            self._tasks_progress.record_completed()
        logger.info("公会任务奖励%s：%s", "这一趟做完了" if 记当天 else "本轮暂时跳过（未记完成）", reason)

    def _finish_donate(self, reason: str, *, 记当天: bool = True) -> None:
        if not self._donate_pending:
            return
        self._donate_pending = False
        if 记当天 and self._donate_progress is not None:
            self._donate_progress.record_completed()
        logger.info("每日捐献%s：%s", "这一趟做完了" if 记当天 else "本轮暂时跳过（未记完成）", reason)

    def _finish_bargain(self, reason: str, *, 记当天: bool = True) -> None:
        if not self._bargain_pending:
            return
        self._bargain_pending = False
        if 记当天 and self._bargain_progress is not None:
            self._bargain_progress.record_completed()
        logger.info("美人鱼砍价%s：%s", "这一趟做完了" if 记当天 else "本轮暂时跳过（未记完成）", reason)

    # ------------------------------------------------------------------ 回填

    def notify(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        action = intent.action
        if outcome in _PERMANENT_REJECTIONS:
            logger.warning("工会那边的动作「%s」没有登记坐标，这一趟不做了", action)
            self.give_up("动作没有登记坐标")
            return
        if outcome not in _OK:
            return

        self._actions += 1
        if action in ACTION_CLAIM_CHESTS:
            self._chests_clicked += 1
        elif action == ACTION_DONATE_FREE:
            self._free_done = True
        elif action == ACTION_DONATE_GEM:
            self._gems_done += 1
        elif action == ACTION_BARGAIN:
            # 砍完就算这一趟做完——**不回头看按钮**（它会变成「我要购买」，
            # 再看一眼只会多跑一轮）。
            self._finish_bargain("砍了一次")
        elif action == ACTION_LEAVE_GUILD:
            self.finished = True


def _done_today(progress) -> bool:
    return bool(progress is not None and progress.completed)


def _现在几点() -> int:
    """本机当前的钟点（0~23）。单独抽出来是为了测试能换掉它。"""
    from datetime import datetime

    return datetime.now().hour

# -*- coding: utf-8 -*-
"""玩法大厅：星球矿场扫荡与遗迹夺宝扫荡（使用者 2026-10-05）。

领地页上那座「玩法大厅」点开是个弹窗，里面两张卡。两条支线各有一个开关、各自每天
做一次，共用进去出来这条路：

    领地页 →「玩法大厅」→ 星球矿场卡 → 扫荡 → 扫荡上一层 →「恭喜获得」→ 返回
                        └→ 遗迹夺宝卡 → 扫荡 → 确定 →「恭喜获得」→ 返回

使用者定的四条：

- **星球矿场扫到「剩余次数」为 0**，而那个数**有次数时是绿的、为 0 时是红的**，
  所以看颜色就够（`play_hall_detector`）。**那颗买次数的「+」连坐标都不登记**——
  它花钻石，与「投降」「本次登录不再提醒」同一条，物理上点不到。
- **不管层数**：进去停在哪层就扫哪层。弹框里本来也只有「扫荡上一层」一个选项，
  读层数要多一套字模、还要左右拖，而收益只是奖励多一点。
- **遗迹夺宝每天扫一次就够**：右下角那颗圆按钮写着「挑战」就说明今天扫过了，
  直接返回——**不继续挑战**，那要真打一局，而这条支线只为完成每日任务。
- 两样都按天记（`DailyProgress`，跨天清零）。

## 「读不出」与「做完了」必须分开

两条支线的收尾判据都来自识别（绿/红、扫荡/挑战），而识别可能读不出。读不出时
**照样走人，但不记进当天**：记了的话，一次读不出就把今天剩下的次数整个丢掉，
而下一轮重来一次的代价只是白跑一趟。这与「钻石读不出就一个都不买」是同一条——
判错的方向要选代价小的那一侧。
"""
from __future__ import annotations

import logging

from wechat_helper.actions import ActionIntent, ActionOutcome

logger = logging.getLogger(__name__)

#: 领地页上那座「玩法大厅」建筑。
ACTION_OPEN_HALL = "玩法大厅入口"
#: 大厅弹窗右上角的关闭。
ACTION_CLOSE_HALL = "玩法大厅关闭"
#: 大厅里那两张卡。
ACTION_OPEN_PLANET_MINE = "玩法大厅星球矿场卡"
ACTION_OPEN_RELIC = "玩法大厅遗迹夺宝卡"

#: 星球矿场页左下那颗「扫荡」，以及弹框里的「扫荡上一层」。
ACTION_PLANET_SWEEP = "星球矿场扫荡"
ACTION_PLANET_SWEEP_CONFIRM = "星球矿场扫荡上一层"
ACTION_PLANET_SWEEP_CANCEL = "星球矿场扫荡取消"
#: 星球矿场页左下角那颗返回箭头。
ACTION_PLANET_BACK = "星球矿场返回"
#: 扫荡完那个「恭喜获得」的落点。页面是共用的 `MINE_PURCHASE_REWARD`，
#: **落点不能共用矿区那个**——底下压着的是星球矿场页，那儿有按钮。
ACTION_REWARD_BLANK = "星球矿场恭喜获得空白处"

#: 遗迹夺宝右下角那颗圆按钮（写着「扫荡」时才点）、确认框的「确定」、奖励页空白处、返回。
ACTION_RELIC_SWEEP = "遗迹夺宝扫荡"
ACTION_RELIC_CONFIRM = "遗迹夺宝扫荡确定"
ACTION_RELIC_REWARD_BLANK = "遗迹夺宝奖励空白处"
ACTION_RELIC_BACK = "遗迹夺宝返回"
#: 每天第一次进遗迹夺宝弹的「今日Buff」上那颗「知道了」。
ACTION_RELIC_BUFF_OK = "遗迹夺宝今日Buff知道了"

#: 本支线认得的页面。
HALL_STATES = frozenset(
    {
        "PLAY_HALL",
        "PLANET_MINE",
        "PLANET_MINE_SWEEP_PROMPT",
        "RELIC_HUNT",
        "RELIC_SWEEP_PROMPT",
        "RELIC_REWARD",
        # 每天第一次进来弹的「今日Buff」。
        "RELIC_BUFF",
    }
)

#: 每一页怎么退出去——只给 `engine_router` 的孤儿自愈用。
#:
#: **两个弹框退的是「取消／点掉」而不是返回箭头**：它们盖在底下那一页上，
#: 按登记的返回坐标点下去会落在弹框外面，与「在弹框上乱点」同一类。
ESCAPE_ACTIONS = {
    "PLAY_HALL": ACTION_CLOSE_HALL,
    "PLANET_MINE": ACTION_PLANET_BACK,
    "PLANET_MINE_SWEEP_PROMPT": ACTION_PLANET_SWEEP_CANCEL,
    "RELIC_HUNT": ACTION_RELIC_BACK,
    "RELIC_SWEEP_PROMPT": ACTION_RELIC_CONFIRM,
    "RELIC_REWARD": ACTION_RELIC_REWARD_BLANK,
    "RELIC_BUFF": ACTION_RELIC_BUFF_OK,
}

#: 这一趟最多点几下。星球矿场一天两次、每次三下（扫荡 → 扫荡上一层 → 关奖励），
#: 遗迹夺宝四下，加上进出两张卡，留足余量。
MAX_HALL_ACTIONS = 20

_PERMANENT_REJECTIONS = frozenset({ActionOutcome.REJECTED_UNREGISTERED_ACTION})
_OK = (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN)


class PlayHallFlow:
    """跑一趟玩法大厅。两条支线各自按天记，做完 `finished` 置位。"""

    def __init__(
        self, *, planet_mine: bool, relic_hunt: bool, planet_progress=None, relic_progress=None
    ) -> None:
        self._planet_on = bool(planet_mine)
        self._relic_on = bool(relic_hunt)
        self._planet_progress = planet_progress
        self._relic_progress = relic_progress
        self.finished = False
        self._planet_pending = False
        self._relic_pending = False
        self._actions = 0

    # ------------------------------------------------------------------ 状态

    def start_round(self) -> None:
        self.finished = False
        self._actions = 0
        self._planet_pending = self._planet_on and not _done_today(self._planet_progress)
        self._relic_pending = self._relic_on and not _done_today(self._relic_progress)
        if self._planet_on and not self._planet_pending:
            logger.info(
                "星球矿场扫荡开着，但已记录今天次数用完，本轮跳过入口"
                "（每日星球矿场.json；跨天自动清零）"
            )

    @property
    def pending(self) -> bool:
        return self._planet_pending or self._relic_pending

    # ------------------------------------------------------------------ 决策

    def step(self, state: str, confidence: float, make_intent, *, planet=None, relic=None):
        if state not in HALL_STATES:
            return None

        def 点(action: str) -> ActionIntent:
            return make_intent(action, state, confidence)

        if self._actions >= MAX_HALL_ACTIONS:
            logger.warning(
                "玩法大厅连点 %s 下还没走完，这一趟收手——多半是某个坐标点不中",
                MAX_HALL_ACTIONS,
            )
            self._planet_pending = self._relic_pending = False
            return 点(ESCAPE_ACTIONS[state])

        if state == "PLAY_HALL":
            if self._planet_pending:
                return 点(ACTION_OPEN_PLANET_MINE)
            if self._relic_pending:
                return 点(ACTION_OPEN_RELIC)
            return 点(ACTION_CLOSE_HALL)

        if state == "PLANET_MINE_SWEEP_PROMPT":
            return 点(ACTION_PLANET_SWEEP_CONFIRM)
        if state == "PLANET_MINE":
            return self._planet_step(planet, 点)

        if state == "RELIC_BUFF":
            # 每天第一次进来的「今日Buff」。**不读那条 buff**，点掉就走——
            # 它只是通知，读它要一套会天天变的文字识别，而我们对它不做任何决策。
            return 点(ACTION_RELIC_BUFF_OK)
        if state == "RELIC_SWEEP_PROMPT":
            return 点(ACTION_RELIC_CONFIRM)
        if state == "RELIC_REWARD":
            return 点(ACTION_RELIC_REWARD_BLANK)
        return self._relic_step(relic, 点)

    def _planet_step(self, planet, 点):
        if not self._planet_pending:
            return 点(ACTION_PLANET_BACK)
        剩 = getattr(planet, "sweeps_left", None)
        if 剩 is True:
            return 点(ACTION_PLANET_SWEEP)
        if 剩 is False:
            self._finish_planet("次数用光了", 记当天=True)
        else:
            # **读不出不记当天**：下一轮重来一趟的代价只是白跑，而记了就把今天
            # 剩下的次数整个丢掉。
            self._finish_planet("这一帧读不出剩余次数", 记当天=False)
        return 点(ACTION_PLANET_BACK)

    def _relic_step(self, relic, 点):
        if not self._relic_pending:
            return 点(ACTION_RELIC_BACK)
        扫 = getattr(relic, "can_sweep", None)
        if 扫 is True:
            return 点(ACTION_RELIC_SWEEP)
        if 扫 is False:
            # 按钮变成「挑战」＝今天扫过了。**不继续挑战**（使用者拍板）。
            self._finish_relic("今天已经扫过了（按钮是「挑战」）", 记当天=True)
        else:
            self._finish_relic("这一帧读不出那颗按钮是哪张脸", 记当天=False)
        return 点(ACTION_RELIC_BACK)

    def give_up(self, reason: str) -> None:
        """外面决定这一轮不做了（眼下只有「认不出页面的保底点完了」这一处）。

        **两条支线一起放下，而且都不记进当天**——与这个模块里「读不出就走人、
        但不记进当天」一字不差：记了的话一次卡壳就把今天那几次扫荡整个丢掉。
        """
        if not self.pending:
            return
        logger.warning("玩法大厅这一轮放弃：%s", reason)
        self._finish_planet(reason, 记当天=False)
        self._finish_relic(reason, 记当天=False)

    def _finish_planet(self, reason: str, *, 记当天: bool) -> None:
        if not self._planet_pending:
            return
        self._planet_pending = False
        if 记当天 and self._planet_progress is not None:
            self._planet_progress.record_completed()
        logger.info("星球矿场%s：%s", "这一趟做完了" if 记当天 else "本轮暂时跳过（未记完成）", reason)

    def _finish_relic(self, reason: str, *, 记当天: bool) -> None:
        if not self._relic_pending:
            return
        self._relic_pending = False
        if 记当天 and self._relic_progress is not None:
            self._relic_progress.record_completed()
        logger.info("遗迹夺宝%s：%s", "这一趟做完了" if 记当天 else "本轮暂时跳过（未记完成）", reason)

    # ------------------------------------------------------------------ 回填

    def notify(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        action = intent.action
        if outcome in _PERMANENT_REJECTIONS:
            logger.warning("玩法大厅的动作「%s」没有登记坐标，这一趟不做了", action)
            self._planet_pending = self._relic_pending = False
            return
        if outcome not in _OK:
            return

        self._actions += 1
        if action == ACTION_RELIC_REWARD_BLANK:
            # 奖励页点掉了＝这一次扫荡确确实实成功了，到此为止（每天一次）。
            self._finish_relic("扫荡成功", 记当天=True)
        elif action == ACTION_CLOSE_HALL:
            self.finished = True


def _done_today(progress) -> bool:
    return bool(progress is not None and progress.completed)

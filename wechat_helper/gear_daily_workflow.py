# -*- coding: utf-8 -*-
"""自动强化、自动洗炼各一次——**只为完成每日任务**（使用者 2026-10-05 拍板）。

路线：首页 →「国王」→ 国王视图 →「强化」→ 装备强化页 → 点一次「强化」
                                        └→「洗炼」页签 → 洗炼页 → 点一次「洗炼」

**页面全部复用图腾洗炼那一套签名**（`KING_VIEW`／`EQUIP_ENHANCE`／`EQUIP_REFORGE`／
`REFORGE_HIT_DIALOG`）。那个功能 2026-10-03 整块停用了，但游戏页面一个字没变；
停用之后这四页成了「认得出却没人管」的孤儿，现在正好由这条支线接手。

## 为什么是「一次就走」而不是「强化到红点消失」

使用者的原话是「只是为了完成每日任务」。点到金币不够为止会把金币烧光，而每日任务
只要一次。**这件事按天记**（`DailyProgress`，跨天清零），不是记在实例上。

## 洗炼那一下可能先弹「出特效」闸门框，必须先确认一次

洗炼页的「洗炼后」面板里已经有东西时，点「洗炼」不会直接洗，而是先弹一个框问
「当前洗炼获得特殊效果，是否确认继续洗炼？」。这一下**必须点确认**，否则就是
图腾洗炼栽过的那个死循环：洗炼 → 取消 → 洗炼 → 取消，**一分材料都不花**
（实机 2026-08-18 15:27 刷了一整屏，两小时前后材料行一个数都没变）。

确认**只点一次**：点完洗炼真的发生了，再弹出来的那个是**结果框**，这时点取消走人。
一直当闸门点确认的话，会一轮轮洗下去，而我们只要一次。

**「替换」与「本次登录不再提醒」这个模块里连动作名都没有**，物理上点不到：
前者会把装备上已有的特效不可逆地换掉，后者会让闸门框再也不出现、自动洗炼一路
烧到材料见底。两条都有扫源码的测试钉着。
"""
from __future__ import annotations

import logging
from dataclasses import replace

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome

logger = logging.getLogger(__name__)

#: 首页底栏第 3 格「国王」。**与 `misc_workflow.ACTION_ENTER_KING` 同名、同一颗按钮**
#: ——动作串撞车检查有白名单，这类有意共用的项要登记进去。
ACTION_ENTER_KING = "国王图标"
#: 国王视图右侧那颗「强化」，点进装备强化页。同样与 `misc_workflow` 共用。
ACTION_OPEN_ENHANCE = "国王视图强化按钮"
#: 装备强化页正中那颗黄色「强化」。**不是战斗页那颗**（那个叫「强化按钮」）。
ACTION_ENHANCE = "装备强化按钮"
#: 强化页底部右边那个「洗炼」页签，切到洗炼页。与 `misc_workflow` 共用。
ACTION_OPEN_REFORGE = "洗炼页签"
#: 洗炼页正中那颗黄色「洗炼」。
ACTION_REFORGE = "装备洗炼按钮"
#: 「出特效」闸门框的确认与取消。与 `misc_workflow` 共用。
ACTION_CONFIRM_HIT = "出特效弹框确认"
ACTION_CANCEL_HIT = "出特效弹框取消"
#: 这几页左下角那颗返回箭头。
ACTION_BACK = "左下返回箭头"

#: 本支线认得的页面。
GEAR_STATES = frozenset({"EQUIP_ENHANCE", "EQUIP_REFORGE", "REFORGE_HIT_DIALOG"})

#: 每一页怎么退出去——只给 `engine_router` 的孤儿自愈用。
#:
#: **闸门框退的是「取消」而不是返回箭头**：它盖在洗炼页上，按返回坐标点下去会落在
#: 框外面。`KING_VIEW` 不在这张表里，它归 `misc_workflow` 那份（底部是导航栏，
#: 那颗返回箭头的坐标落在第 1 格「商城」上——想退出去，结果走进商城）。
ESCAPE_ACTIONS = {
    "EQUIP_ENHANCE": ACTION_BACK,
    "EQUIP_REFORGE": ACTION_BACK,
    "REFORGE_HIT_DIALOG": ACTION_CANCEL_HIT,
}

#: 这一趟最多点几下。强化一下、洗炼一下、闸门框一下，加上进出几步，留足余量。
MAX_GEAR_ACTIONS = 12

_PERMANENT_REJECTIONS = frozenset({ActionOutcome.REJECTED_UNREGISTERED_ACTION})
_OK = (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN)


class GearDailyFlow:
    """强化一次、洗炼一次。两样各一个开关、各自按天记。"""

    def __init__(
        self, *, enhance: bool, reforge: bool, enhance_progress=None, reforge_progress=None
    ) -> None:
        self._enhance_on = bool(enhance)
        self._reforge_on = bool(reforge)
        self._enhance_progress = enhance_progress
        self._reforge_progress = reforge_progress
        self.finished = False
        self._enhance_pending = False
        self._reforge_pending = False
        self._actions = 0
        self._confirmed_hit = False
        self._reforge_clicked = False

    # ------------------------------------------------------------------ 状态

    def start_round(self) -> None:
        self.finished = False
        self._actions = 0
        #: 闸门框这一轮确认过没有。**只确认一次**，见模块说明。
        self._confirmed_hit = False
        #: 这一轮点过「洗炼」没有（用来分辨「洗成了」与「还没点」）。
        self._reforge_clicked = False
        self._enhance_pending = self._enhance_on and not _done_today(self._enhance_progress)
        self._reforge_pending = self._reforge_on and not _done_today(self._reforge_progress)

    @property
    def pending(self) -> bool:
        return self._enhance_pending or self._reforge_pending

    # ------------------------------------------------------------------ 决策

    def step(
        self, state: str, confidence: float, make_intent, *, hit_dialog=None
    ) -> ActionIntent | None:
        """`hit_dialog` 是出特效弹框上量出来的两颗按钮（`reforge_detector.HitDialogSnapshot`）。"""
        if state not in GEAR_STATES:
            return None

        def 点(action: str) -> ActionIntent:
            intent = make_intent(action, state, confidence)
            # **弹框上的两颗按钮点量出来的位置。** 弹框随「当前：」下面列了几条特效往下长，
            # 登记坐标是「一条」那一版的中心，两三条时落到按钮外面——实机 2026-10-15 01:47
            # 「取消」连点 12 下纹丝不动，最后 `pause_stuck_loop`。图腾洗炼 2026-08-18 栽过
            # 同一个坑，量坐标的 `detect_hit_dialog` 当时只接给了杂项引擎。
            # **量不出来就退回登记坐标**：这一页唯一的出路就是这两颗按钮。
            if hit_dialog is not None and action in (ACTION_CONFIRM_HIT, ACTION_CANCEL_HIT):
                point = (
                    hit_dialog.confirm_point
                    if action == ACTION_CONFIRM_HIT
                    else hit_dialog.cancel_point
                )
                if point is not None:
                    return replace(intent, kind=ActionKind.CLICK_AT, point=point)
                logger.warning("出特效弹框量不出按钮位置，退回登记坐标点一下")
            return intent

        if self._actions >= MAX_GEAR_ACTIONS:
            # **只说一次**：收手之后每一帧还会走到这里点退法，每帧一句会把真正的线索
            # 冲掉（实机 2026-10-15 01:43~01:47 刷了一整屏同一句）。
            if self.pending:
                logger.warning(
                    "强化洗炼连点 %s 下还没走完，这一趟收手——多半是某个坐标点不中",
                    MAX_GEAR_ACTIONS,
                )
            self._enhance_pending = self._reforge_pending = False
            return 点(ESCAPE_ACTIONS[state])

        if state == "REFORGE_HIT_DIALOG":
            # **只有「这一轮是我自己点的洗炼」才确认。** 不是我点出来的框（功能关着、
            # 或者人自己点的）一律取消走人——替别人确认一件不知道是什么的事，与
            # 「认出确认框就点确认」那条的前提刚好相反：那个框只可能是程序自己点出来的。
            if self._reforge_clicked and not self._confirmed_hit:
                # **闸门框：必须确认一次**，否则这一下洗炼根本没发生（见模块说明）。
                return 点(ACTION_CONFIRM_HIT)
            # 再弹出来的是结果框：洗炼已经发生过了，到此为止。
            self._finish_reforge("洗出结果了")
            return 点(ACTION_CANCEL_HIT)

        if state == "EQUIP_ENHANCE":
            if self._enhance_pending:
                return 点(ACTION_ENHANCE)
            if self._reforge_pending:
                return 点(ACTION_OPEN_REFORGE)
            return 点(ACTION_BACK)

        # EQUIP_REFORGE
        if self._reforge_pending:
            if self._reforge_clicked:
                # **点过洗炼、这一帧还在洗炼页＝没弹闸门框，那就是真洗了一次。**
                # 跨帧判据只有这一条：弹框那一支由 `REFORGE_HIT_DIALOG` 接手。
                self._finish_reforge("洗了一次")
                return 点(ACTION_BACK)
            return 点(ACTION_REFORGE)
        return 点(ACTION_BACK)

    def _finish_enhance(self, reason: str) -> None:
        if not self._enhance_pending:
            return
        self._enhance_pending = False
        if self._enhance_progress is not None:
            self._enhance_progress.record_completed()
        logger.info("自动强化这一趟做完了：%s", reason)

    def _finish_reforge(self, reason: str) -> None:
        if not self._reforge_pending:
            return
        self._reforge_pending = False
        if self._reforge_progress is not None:
            self._reforge_progress.record_completed()
        logger.info("自动洗炼这一趟做完了：%s", reason)

    # ------------------------------------------------------------------ 回填

    def notify(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        action = intent.action
        if outcome in _PERMANENT_REJECTIONS:
            logger.warning("强化洗炼的动作「%s」没有登记坐标，这一趟不做了", action)
            self._enhance_pending = self._reforge_pending = False
            return
        if outcome not in _OK:
            return

        self._actions += 1
        if action == ACTION_ENHANCE:
            # **点一下就算做完**（使用者拍板：只为完成每日任务）。不回头看红点——
            # 那要读金币与红点两样，而多认一样东西就多一处会坏。
            self._finish_enhance("点了一次强化")
        elif action == ACTION_REFORGE:
            # 洗炼点下去有两种结局：直接洗了（这一趟就完了），或者先弹闸门框。
            # 弹框那一支由 `step` 接手，所以这里**不在这里算完**——判据是下一帧
            # 的页面（还在洗炼页＝洗成了，弹框＝要先确认），不在这里猜。
            self._reforge_clicked = True
        elif action == ACTION_CONFIRM_HIT:
            self._confirmed_hit = True
        elif action == ACTION_BACK and intent.state == "EQUIP_ENHANCE":
            # 从强化页退出去＝这一趟走完了。
            self.finished = True

def _done_today(progress) -> bool:
    return bool(progress is not None and progress.completed)

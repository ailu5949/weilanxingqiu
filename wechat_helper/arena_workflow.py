# -*- coding: utf-8 -*-
"""竞技场对战：日常任务引擎在竞技场主页上把控制权交给这里，打完交回去。

设计与使用者确认的流程见 `docs/superpowers/specs/2026-10-05-竞技场-design.md`。一轮：

1. 主页**先开一次领票面板**：能领就逐行领，按设置用钻石买（每天最多买几次）；
2. 关面板 → 「开始匹配」：有票进「选择对手」，**没票游戏会跳到领票面板**——所以不读票数，
   这一跳就是「没票了」的信号；那时面板上没得领、也不买，关掉就结束这一轮；
3. 选对手（`policy.arena_policy.OpponentPicker`）→ 快速战斗确定，或确认挑战里比战力；
4. 战斗：召唤／强化（`BattlePacer`，第一期不合成）；「请选择」技能卡不在这里——它是
   `UPGRADE_SELECTION`，router 照常交给合作模式引擎按技能优先级选；
5. 结算：赢了点「返回」（位置现找），输了「败」遮罩与失败页都点空白处；回主页接着匹配。

「投降」绝不点；买票框里那个「本次登录不再提醒」勾选框也绝不点——**这里连它们的动作名
都没有**，物理上点不到（与图腾洗炼那个勾选框同一条禁令）。
"""
from __future__ import annotations

import logging

from wechat_helper.actions import ActionIntent, ActionOutcome
from wechat_helper.arena_detector import ArenaSnapshot
from wechat_helper.policy import arena_policy as ap

logger = logging.getLogger(__name__)

ACTION_OPEN_TICKETS = "竞技场可领取"
ACTION_CLAIM_TICKET = ("竞技券领取第1行", "竞技券领取第2行", "竞技券领取第3行")
ACTION_BUY_TICKET = "竞技券钻石购买"
ACTION_CLOSE_TICKETS = "竞技券面板空白处"
ACTION_BUY_CONFIRM = "竞技券购买确定"
ACTION_BUY_CANCEL = "竞技券购买取消"
ACTION_REWARD_BLANK = "竞技场恭喜获得空白处"
ACTION_START_MATCH = "竞技场开始匹配"
ACTION_REFRESH = "竞技场换一批"
ACTION_QUICK = ("竞技场快速战斗左", "竞技场快速战斗右", "竞技场快速战斗中")
ACTION_OPPONENT = {"左": "竞技场对手左", "中": "竞技场对手中", "右": "竞技场对手右"}
ACTION_QUICK_CONFIRM = "竞技场快速战斗确定"
ACTION_CONFIRM_FIGHT = "竞技场确认战斗"
ACTION_CONFIRM_CANCEL = "竞技场确认取消"
ACTION_SUMMON = "竞技场召唤"
ACTION_UPGRADE = "竞技场强化"
#: 胜利页「返回」：位置由 `ArenaDetector` 现找（CLICK_AT）；找不到时点登记的那一处。
ACTION_VICTORY_RETURN = "竞技场胜利返回"
ACTION_VICTORY_RETURN_FALLBACK = "竞技场胜利返回登记位置"
ACTION_DEFEAT_BLANK = "竞技场失败空白处"
#: 选择对手页左下的返回箭头——与日常任务那个是同一个动作名、同一处坐标。
ACTION_BACK_ARROW = "左下返回箭头"

#: 竞技场里的页面（日常任务引擎据此把它们转交过来，见 `daily_workflow.DAILY_STATES`）。
ARENA_BATTLE_STATES = frozenset({
    "ARENA_TICKET_PANEL", "ARENA_BUY_PROMPT", "ARENA_PICK_OPPONENT", "ARENA_CONFIRM",
    "ARENA_QUICK_PROMPT", "ARENA_BATTLE", "ARENA_VICTORY", "ARENA_DEFEAT_SPLASH", "ARENA_DEFEAT",
})

#: 一轮最多打几局——兜底，正常是票打完就停。
MAX_BATTLES_PER_ROUND = 30
#: 同一个非战斗页面上连着点这么多下画面还没变，就放弃这一轮（点空了、坐标不对）。
MAX_CLICKS_SAME_PAGE = 8

#: 孤儿自愈用的退法（`engine_router` 合并）：不在打竞技场时误落到这些页面，怎么退出去。
#: **战斗与结算刻意没有**——战斗中走人白输一局；结算页本来就会点掉，见 `step`。
ESCAPE_ACTIONS = {
    "ARENA_TICKET_PANEL": ACTION_CLOSE_TICKETS,
    "ARENA_BUY_PROMPT": ACTION_BUY_CANCEL,
    "ARENA_PICK_OPPONENT": ACTION_BACK_ARROW,
    "ARENA_CONFIRM": ACTION_CONFIRM_CANCEL,
    "ARENA_QUICK_PROMPT": ACTION_CONFIRM_CANCEL,
    "ARENA_DEFEAT_SPLASH": ACTION_DEFEAT_BLANK,
    "ARENA_DEFEAT": ACTION_DEFEAT_BLANK,
}


class ArenaBattleFlow:
    """一轮竞技场对战。`purchases` 是当日买票计数（鸭子类型：`completed`／`record_completed()`）。"""

    def __init__(self, *, settings: ap.ArenaSettings, purchases) -> None:
        self._settings = settings
        self._purchases = purchases
        self.start_round()

    # ------------------------------------------------------------------ 状态

    def start_round(self) -> None:
        self.finished = False
        self._tickets_checked = False
        self._match_clicked = False
        self._no_ticket_panel = False
        self._buy_clicked = False
        self._quick_clicked = False
        self.battles = 0
        self._in_battle = False
        self.picker = ap.OpponentPicker(quick_battle=self._settings.quick_battle)
        self._pacer = ap.BattlePacer()
        self._page = ""
        self._clicks_here = 0

    @property
    def settings(self) -> ap.ArenaSettings:
        return self._settings

    def _bought(self) -> int:
        return int(getattr(self._purchases, "completed", 0) or 0)

    # ------------------------------------------------------------------ 决策

    def step(self, state: str, confidence: float, arena: ArenaSnapshot | None, make_intent) -> ActionIntent | None:
        """`make_intent(action, state, confidence, point=None)` 由日常任务引擎给，版本号归它管。"""
        snap = arena or ArenaSnapshot()
        if state != self._page:
            self._page, self._clicks_here = state, 0
        if state not in ("ARENA_BATTLE",) and self._clicks_here >= MAX_CLICKS_SAME_PAGE:
            if not self.finished:
                logger.warning("竞技场：在「%s」上点了 %s 下画面都没变，这一轮先不打了", state, self._clicks_here)
            self.finished = True

        def 点(action, point=None):
            return make_intent(action, state, confidence, point)

        if state == "ARENA":
            return self._on_home(点)
        if state == "ARENA_TICKET_PANEL":
            return self._on_panel(snap, 点)
        if state == "ARENA_BUY_PROMPT":
            # 只可能是自己点「购买」点出来的；不是的话一律取消（花的是钻石）。
            return 点(ACTION_BUY_CONFIRM if self._buy_clicked and not self.finished else ACTION_BUY_CANCEL)
        if state == "MINE_PURCHASE_REWARD":
            return 点(ACTION_REWARD_BLANK)
        if state == "ARENA_PICK_OPPONENT":
            if self.finished:
                return 点(ACTION_BACK_ARROW)
            return self._on_pick(snap, 点)
        if state == "ARENA_QUICK_PROMPT":
            return 点(ACTION_QUICK_CONFIRM if self._quick_clicked and not self.finished else ACTION_CONFIRM_CANCEL)
        if state == "ARENA_CONFIRM":
            if self.finished:
                return 点(ACTION_CONFIRM_CANCEL)
            decision = self.picker.on_confirm_page(enemy_power=snap.enemy_power, my_power=snap.my_power)
            logger.info(
                "竞技场确认挑战：对手战力 %s、我 %s → %s",
                "读不出" if snap.enemy_power is None else snap.enemy_power,
                "读不出" if snap.my_power is None else snap.my_power,
                decision,
            )
            return 点(ACTION_CONFIRM_FIGHT if decision == ap.CONFIRM_FIGHT else ACTION_CONFIRM_CANCEL)
        if state == "ARENA_BATTLE":
            return self._on_battle(snap, 点)
        if state == "ARENA_VICTORY":
            self._end_battle("赢了")
            if snap.return_point is not None:
                return 点(ACTION_VICTORY_RETURN, snap.return_point)
            return 点(ACTION_VICTORY_RETURN_FALLBACK)
        if state in ("ARENA_DEFEAT_SPLASH", "ARENA_DEFEAT"):
            self._end_battle("输了")
            return 点(ACTION_DEFEAT_BLANK)
        return None

    def _on_home(self, 点) -> ActionIntent | None:
        if self.finished:
            return None
        if self.battles >= MAX_BATTLES_PER_ROUND:
            logger.info("竞技场：这一轮已经打了 %s 局，先收手", self.battles)
            self.finished = True
            return None
        if not self._tickets_checked:
            return 点(ACTION_OPEN_TICKETS)
        return 点(ACTION_START_MATCH)

    def _on_panel(self, snap: ArenaSnapshot, 点) -> ActionIntent:
        if self._match_clicked:
            # 点了开始匹配却跳到这里 = 没票了。
            self._match_clicked = False
            self._no_ticket_panel = True
        if not self.finished:
            if snap.claimable_rows:
                return 点(ACTION_CLAIM_TICKET[snap.claimable_rows[0]])
            want = self._settings.buy_tickets_per_day
            if snap.buy_available and self._bought() < want:
                return 点(ACTION_BUY_TICKET)
        return 点(ACTION_CLOSE_TICKETS)

    def _on_pick(self, snap: ArenaSnapshot, 点) -> ActionIntent:
        choice = self.picker.on_pick_page(
            quick_left=snap.quick_left, quick_middle=snap.quick_middle,
            quick_right=snap.quick_right)
        if choice == ap.PICK_QUICK_LEFT:
            return 点(ACTION_QUICK[0])
        if choice == ap.PICK_QUICK_RIGHT:
            return 点(ACTION_QUICK[1])
        if choice == ap.PICK_QUICK_MIDDLE:
            return 点(ACTION_QUICK[2])
        if choice == ap.PICK_REFRESH:
            return 点(ACTION_REFRESH)
        side = {ap.PICK_INSPECT_MIDDLE: "中", ap.PICK_INSPECT_LEFT: "左", ap.PICK_INSPECT_RIGHT: "右"}[choice]
        return 点(ACTION_OPPONENT[side])

    def _on_battle(self, snap: ArenaSnapshot, 点) -> ActionIntent | None:
        if not self._in_battle:
            self._in_battle = True
            self.battles += 1
            logger.info("竞技场：开打第 %s 局", self.battles)
        action = self._pacer.decide(summon_ok=snap.summon_ok, upgrade_ok=snap.upgrade_ok)
        if action == ap.BATTLE_SUMMON:
            return 点(ACTION_SUMMON)
        if action == ap.BATTLE_UPGRADE:
            return 点(ACTION_UPGRADE)
        return None

    def _end_battle(self, result: str) -> None:
        if self._in_battle or self._quick_clicked:
            if not self._in_battle:
                self.battles += 1  # 快速战斗没有战斗页，直接到结算
            logger.info("竞技场：第 %s 局%s", self.battles, result)
        self._in_battle = False
        self._quick_clicked = False
        self.picker = ap.OpponentPicker(quick_battle=self._settings.quick_battle)
        self._pacer = ap.BattlePacer()

    # ------------------------------------------------------------------ 结果

    def notify(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """**跟随执行结果**：门控拒绝那一下根本没发出去，算进次数会白白吃掉额度。"""
        if outcome is not ActionOutcome.EXECUTED and outcome is not ActionOutcome.DRY_RUN:
            return
        self._clicks_here += 1
        action = intent.action
        if action == ACTION_OPEN_TICKETS:
            self._tickets_checked = True
        elif action == ACTION_CLOSE_TICKETS:
            self._tickets_checked = True
            if self._no_ticket_panel:
                logger.info("竞技场：票打完了（领票面板上也没得领、不再买），这一轮结束")
                self.finished = True
        elif action == ACTION_START_MATCH:
            self._match_clicked = True
            self.picker = ap.OpponentPicker(quick_battle=self._settings.quick_battle)
        elif action == ACTION_BUY_TICKET:
            self._buy_clicked = True
        elif action == ACTION_BUY_CONFIRM:
            self._buy_clicked = False
            # 演练模式没真点出去——记账的话演练一次就把当天的买票额度吃掉了。
            if outcome is ActionOutcome.EXECUTED:
                self._purchases.record_completed()
            self._no_ticket_panel = False
            logger.info("竞技场：用钻石买了 1 张竞技券（今天第 %s 次）", self._bought())
        elif action in ACTION_CLAIM_TICKET:
            self._no_ticket_panel = False
        elif action == ACTION_REFRESH:
            self.picker.on_refreshed()
        elif action in ACTION_QUICK:
            self._quick_clicked = True
        elif action in (ACTION_SUMMON, ACTION_UPGRADE):
            self._pacer.note(ap.BATTLE_SUMMON if action == ACTION_SUMMON else ap.BATTLE_UPGRADE)
            self._clicks_here = 0
        elif action in (ACTION_START_MATCH, ACTION_CONFIRM_FIGHT):
            self._match_clicked = False

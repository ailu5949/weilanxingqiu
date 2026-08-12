# -*- coding: utf-8 -*-
"""杂项任务·图腾洗炼的状态机。只产生动作意图，不执行。

    MAIN_CITY --点领地按钮--> HOME --点国王图标--> KING_VIEW
              --点强化--> EQUIP_ENHANCE --点洗炼页签--> EQUIP_REFORGE
    EQUIP_REFORGE --点洗炼（自动）--> …等 15 秒… --> REFORGE_HIT_DIALOG
    REFORGE_HIT_DIALOG --点取消--> EQUIP_REFORGE --达成则点替换-->（这个部位完成）

## 「等这一轮洗完再走」

`interruptible` 只在两个点上为真：刚切好部位还没点洗炼、刚处理完一次弹框。
自动洗炼跑到一半离开可能扔掉一次**已经花了材料**洗出来的好属性——与「票在开局
就扣掉了，中途离开白赔一张」一字不差。

## 「本次登录不再提醒」绝对不点

勾上之后弹框再也不出现，而自动洗炼会一路烧到材料见底。这是整段里唯一一个
不可逆且代价很大的误点，所以这个模块里连它的坐标都不存在。

## 收手之后自己走回领地页

不停在洗炼页：日常任务的绕道要从领地页起步，停在页面深处的话它永远回不来。
**逃生路径不止「已经在洗炼页」这一种**：`leave()` 或点击预算耗尽都可能发生在
进场途中（HOME/KING_VIEW/EQUIP_ENHANCE 任意一页），这几页各自都要有一条真正
产生动作的退路（同一颗「返回」/「领地」按钮，逐层退），而且退路本身**不查
进场那份预算**——预算耗尽正是触发退路的原因之一，若退路也被同一份已耗尽的
预算拦住，就会永久卡在半路，`finished=True` 却回不到领地页。见 `_is_budgeted`。
"""
from __future__ import annotations

import logging
import time

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.config import MiscTaskSettings
from wechat_helper.daily_workflow import ACTION_BACK_ARROW, ACTION_NAV_TERRITORY
from wechat_helper.policy.reforge_policy import (
    ReforgeSnapshot,
    WaitVerdict,
    goal_met,
    judge_wait,
    material_enough,
    next_slot,
)

logger = logging.getLogger(__name__)

#: 首页左侧那只国王图标，点开国王视图。
ACTION_ENTER_KING = "国王图标"
#: 国王视图里的「强化」按钮，进装备强化页。
#:
#: **不能叫「强化按钮」**：那个字符串已经被 `team_workflow.ACTION_OPEN_UPGRADE`
#: 占用，指的是战斗页强化选卡面板的坐标。`runner.point_source()` 与
#: `ActionExecutor._click_points` 都是按动作字符串本身扁平存放的单一张表，
#: 两个动作一旦同名就必然共用同一组坐标——2026-08-11 评审实测过：撞车期间
#: 从 `KING_VIEW` 点「强化」会静默套用战斗页那颗按钮的坐标，点击照常
#: `executed`，游戏那边其实什么都没发生。`tests/test_captain_recruit_flow.py`
#: 的 `ActionStringCollisionTests` 守着这类撞车不再发生。
ACTION_OPEN_EQUIP_ENHANCE = "国王视图强化按钮"
#: 装备强化页顶上的「洗炼」页签。
ACTION_OPEN_REFORGE_TAB = "洗炼页签"
#: 洗炼页左侧那一排部位（项链/戒指/……），坐标由识别层现场给（`CLICK_AT`）
#: ——各部位的按钮位置固定，但走同一条路是为了让「点的就是刚认出来的那颗」
#: 不言自明，与矿区那颗按钮同一条路数。
ACTION_PICK_SLOT = "洗炼部位"
#: 「本次自动洗炼」勾选框。坐标同样由识别层给。
ACTION_TICK_AUTO = "自动洗炼勾选框"
#: 「洗炼」按钮：花一次材料，随机出一条新属性。
ACTION_REFORGE = "洗炼按钮"
#: 「替换」按钮：达成目标后用洗出来的属性替换当前装备的。
ACTION_REPLACE = "替换按钮"
#: 出特效弹框上的「取消」——**只关这一个**，绝不去点旁边那个不可逆的确认框
#: （那个坐标这个模块里根本不存在，见模块开头的说明）。
ACTION_CANCEL_HIT = "出特效弹框取消"

#: 点完「洗炼」之后等满一轮再去读材料行当心跳。使用者实测「一般不会洗 15 秒
#: 都洗不出」，15 秒足够覆盖一次正常的自动洗炼动画。
REFORGE_WAIT_SECONDS = 15.0

#: 一轮里「进场那几下、切部位、勾自动洗炼、替换」这类没有专属重试机制的点击，
#: 最多点多少下就强制收工。**洗炼/取消弹框那一对不算在内**——它们已经有
#: `judge_wait` + `MAX_NOT_STARTED_RETRIES` 这条专属的「点了没反应」判据，不需要
#: 再挤同一份预算，挤在一起会让正常的自动洗炼（可能连续洗几十次才出目标属性）
#: 被这份预算腰斩。
#:
#: **逃生方向的点击也不算在内**（`ACTION_BACK_ARROW`，以及从 HOME/KING_VIEW/
#: EQUIP_ENHANCE 往回走时用到的按钮）——预算耗尽本来就是为了触发收手，退路若
#: 被同一份已经耗尽的预算拦住，会让引擎永久卡在半路：`finished=True` 却回不到
#: 领地页，调用方以为「安全交出去了」，画面其实停在没人管的页面上。见
#: `_is_budgeted`。
MAX_REFORGE_ACTIONS = 12

#: 「洗炼」点下去之后，等满一轮心跳仍判成「没启动」，最多重试几次就放弃这一轮。
#: 与材料不够、材料读不出同一类「收手」，理由是使用者实测这个动作正常都会启动，
#: 连续几次都没启动多半是坐标点不中或者页面状态不对，继续点没有意义。
MAX_NOT_STARTED_RETRIES = 3

#: 这台引擎认得的页面。其余一律返回 None，交给既有的未知页面宽限逻辑。
#:
#: **这是「哪些页面归洗炼引擎管」的唯一权威**，与 `daily_workflow.DAILY_STATES`
#: 同一个理由——`engine_router` 手抄一份的话，抄漏一页就会在那一页上一声不响
#: 地停住，而这份日志上什么都看不出来。
MISC_STATES = frozenset(
    {"MAIN_CITY", "HOME", "KING_VIEW", "EQUIP_ENHANCE", "EQUIP_REFORGE", "REFORGE_HIT_DIALOG"}
)

#: 永久性拒绝：重试一万次也过不了，与门控拒绝不是一回事。见
#: `daily_workflow._PERMANENT_REJECTIONS`，这里同一个理由。
_PERMANENT_REJECTIONS = frozenset({ActionOutcome.REJECTED_UNREGISTERED_ACTION})

#: 走 `MAX_REFORGE_ACTIONS` 这份预算的动作。**洗炼/取消弹框不在这里**，见上面
#: 常量的注释。**`ACTION_NAV_TERRITORY` 与 `ACTION_BACK_ARROW` 也不在这里**——
#: 两者都会被用在逃生方向上，逃生方向的点击永不计入预算，判据在 `_is_budgeted`
#: 里连着 `state` 一起看（`ACTION_NAV_TERRITORY` 从 MAIN_CITY 点是进场、从 HOME
#: 点是逃生，同一个动作名两个方向共用同一颗按钮，光看动作名分不出来）。
_BUDGETED_ACTIONS = frozenset(
    {
        ACTION_ENTER_KING,
        ACTION_OPEN_EQUIP_ENHANCE,
        ACTION_OPEN_REFORGE_TAB,
        ACTION_PICK_SLOT,
        ACTION_TICK_AUTO,
        ACTION_REPLACE,
    }
)


#: `_resolve_wait` 用来区分「已经决定好这一帧的返回值」与「继续走正常决策」。
_CONTINUE_DECIDING = object()


class MiscTaskEngine:
    """洗一轮图腾。一轮结束后 `finished` 置位，由调用方决定何时开下一轮。"""

    def __init__(
        self,
        controller,
        settings: MiscTaskSettings,
        min_confidence: float = 0.88,
        clock=time.monotonic,
    ) -> None:
        self._controller = controller
        self._settings = settings
        self._min_confidence = min_confidence
        self._clock = clock
        self._state = ""
        self._state_version = 0
        self.reset_round()

    # ------------------------------------------------------------------ 状态

    def reset_round(self) -> None:
        """开一轮新的。调用方在决定「该去洗一炼了」时调它。"""
        self._finished = False
        #: 请求「这一轮洗完就走」。见 `leave()`。
        self._leaving = False
        #: 已经达成目标（或洗炼前就已达成）的部位。
        self._done: set[str] = set()
        #: 点了「洗炼」之后开始计时的时刻；None = 不在等待中。
        self._waiting_since: float | None = None
        #: 点「洗炼」那一刻记下的拥有量，等满一轮之后拿来跟当前值比，判断
        #: 材料到底有没有在掉。
        self._owned_before: int | None = None
        #: 决策产生 ACTION_REFORGE 意图时先记一笔，等 `notify_result` 确认
        #: 真的执行了才正式落到 `_owned_before`——意图产生不等于动作发生。
        self._pending_owned: int | None = None
        #: 同理，ACTION_REPLACE 意图对应哪个部位，要等确认执行了才标记完成。
        self._pending_slot: str | None = None
        #: 「没启动」连续判定了几次。见 `MAX_NOT_STARTED_RETRIES`。
        self._not_started = 0
        #: 这一轮「进场/切部位/勾选/替换」这类点击一共点了几下。**不含逃生方向的
        #: 点击**，见 `_is_budgeted`。
        self._actions = 0

    @property
    def finished(self) -> bool:
        """这一轮做完了没有（达成目标，或者半途收手）。"""
        return self._finished

    @property
    def interruptible(self) -> bool:
        """现在能不能被外部（比如日常任务到点了）打断走人。

        只在**不处于「点了洗炼、还没等到结果」这段**时才为真：刚切好部位还没点
        洗炼、以及刚处理完一次出特效弹框，这两个点上 `_waiting_since` 都是
        `None`。自动洗炼跑到一半打断，可能扔掉一次已经花了材料洗出来的好属性。
        """
        return self._waiting_since is None

    @property
    def current_state(self) -> str:
        return self._state

    @property
    def state_version(self) -> int:
        return self._state_version

    def leave(self) -> None:
        """请求「这一轮手头的事做完就走」。不会立刻打断正在进行的等待。"""
        self._leaving = True

    def resume(self) -> None:
        """撤销上一次 `leave()` 的请求，接着干。"""
        self._leaving = False

    # ------------------------------------------------------------------ 决策

    def step(
        self,
        state: str,
        confidence: float,
        *,
        reforge: ReforgeSnapshot | None = None,
    ) -> ActionIntent | None:
        if state != self._state:
            self._state = state
            self._state_version += 1

        if state not in MISC_STATES:
            return None
        if confidence < self._min_confidence:
            # **不暂停**：认不出/信不过就这一帧不动，下一帧再看。
            return None

        if state == "MAIN_CITY":
            if self._leaving:
                # 已经走回了领地页，这一趟到此为止。
                return None
            return self._click(ACTION_NAV_TERRITORY, state, confidence)
        if state == "HOME":
            if self._leaving:
                # 底栏第 4 格，这时它写着「领地」——走回去，不再往国王视图深处走。
                return self._click(ACTION_NAV_TERRITORY, state, confidence)
            return self._click(ACTION_ENTER_KING, state, confidence)
        if state == "KING_VIEW":
            if self._leaving:
                # 与 EQUIP_REFORGE 收手时一样，退一层用同一颗左下返回箭头——
                # **不能空手 return None**：leave() 或预算耗尽自动置位
                # `_leaving` 之后若卡在这一页出不去，`finished=True` 但画面
                # 根本没回到领地页，日常任务的绕道会一直等一个再也不会来的
                # MAIN_CITY。
                return self._click(ACTION_BACK_ARROW, state, confidence)
            return self._click(ACTION_OPEN_EQUIP_ENHANCE, state, confidence)
        if state == "EQUIP_ENHANCE":
            if self._leaving:
                return self._click(ACTION_BACK_ARROW, state, confidence)
            return self._click(ACTION_OPEN_REFORGE_TAB, state, confidence)
        if state == "EQUIP_REFORGE":
            return self._decide_reforge_page(state, confidence, reforge)
        # state == "REFORGE_HIT_DIALOG"：弹框上只做一件事——点取消。
        # **不检查 leaving/finished**：弹框已经弹出来了，说明上一次洗炼确实
        # 花了材料，必须先处理完这一次结果，「等这一轮洗完再走」才有意义。
        return self._click(ACTION_CANCEL_HIT, state, confidence)

    def _decide_reforge_page(
        self, state: str, confidence: float, reforge: ReforgeSnapshot | None
    ) -> ActionIntent | None:
        if self._finished:
            # 收手之后不停在洗炼页：日常任务的绕道要从领地页起步。
            return self._click(ACTION_BACK_ARROW, state, confidence)

        if self._waiting_since is not None:
            resolved = self._resolve_wait(state, confidence, reforge)
            if resolved is not _CONTINUE_DECIDING:
                return resolved
            # 走到这里：`judge_wait` 判成「没启动」且还没到重试上限，
            # `_waiting_since` 已经清掉，落下去按正常决策重新点一次洗炼。

        if self._leaving and self.interruptible:
            # 手头这一轮（这个部位）已经不在等待中，可以安全地走人了。
            return self._click(ACTION_BACK_ARROW, state, confidence)

        if reforge is None:
            # 认不出这一帧的洗炼页内容，不盲点。
            return None

        return self._decide_reforge_snapshot(state, confidence, reforge)

    def _resolve_wait(
        self, state: str, confidence: float, reforge: ReforgeSnapshot | None
    ) -> ActionIntent | None:
        """处理「点了洗炼、正在等结果」这一段。返回 `_CONTINUE_DECIDING` 表示
        没有立即要做的动作、可以落到正常决策去（比如没启动、还没到重试上限）。
        """
        elapsed = self._clock() - self._waiting_since
        if elapsed < REFORGE_WAIT_SECONDS:
            return None

        owned_now = reforge.material_owned if reforge is not None else None
        cost = reforge.material_cost if reforge is not None else None
        verdict = judge_wait(self._owned_before, owned_now, cost)

        if verdict is WaitVerdict.STILL_RUNNING:
            # 材料还在掉，确实在洗，只是这一轮还没出特效——接着等一整轮。
            self._waiting_since = self._clock()
            return None
        if verdict is WaitVerdict.OUT_OF_MATERIAL:
            # 预期结局：材料耗尽，这一轮到此为止。
            self._finish("材料已经不够开一次洗炼了", warn=False)
            return None
        if verdict is WaitVerdict.UNREADABLE:
            logger.warning(
                "等满 %.0f 秒后材料行仍读不出，按「不够」处理这一轮", REFORGE_WAIT_SECONDS
            )
            self._finish("材料行读不出", warn=False)
            return None

        # NOT_STARTED：点了洗炼但材料没有变化，多半是没点中或者自动洗炼没生效。
        self._not_started += 1
        if self._not_started >= MAX_NOT_STARTED_RETRIES:
            logger.warning(
                "点洗炼 %s 次都没能启动，这一轮放弃（材料没有任何变化）",
                self._not_started,
            )
            self._finish("连续点洗炼没能启动", warn=False)
            return None
        self._waiting_since = None
        return _CONTINUE_DECIDING

    def _decide_reforge_snapshot(
        self, state: str, confidence: float, reforge: ReforgeSnapshot
    ) -> ActionIntent | None:
        """命中即止，顺序：

        1. 材料不够（或读不出）就收手；
        2. 选中的部位不是要洗的那个就先去点它；
        3. 洗炼前就已经达成目标——一点材料都不花，直接跳到下一个部位；
        4. 洗炼后达成目标——点替换；
        5. 自动洗炼没勾选（或读不出）——先勾上；
        6. 都齐了（含「洗炼后有内容但没达成目标」这一支）——点洗炼。

        **与设计规格第四节的顺序有意调换，不是遗漏。** 规格的七条里，
        「洗炼后有内容但没达成→继续点洗炼」排在「自动洗炼没勾→勾上」**前面**
        （规格第 5 条在第 6 条之前）；这里把「继续点洗炼」吸收进本函数最后
        那个「都齐了就点洗炼」分支，排在勾选**之后**。

        差别只在这一帧恰好「洗炼后有内容但未达成目标、且自动洗炼当场没勾上」
        时才看得出来：按规格顺序会先点一次洗炼（这一次不受自动洗炼覆盖，
        且会消耗一次材料）；这里先把勾选补上，这一帧不点洗炼，下一帧才点。
        选后者是因为「自动洗炼」这个功能本身的意图就是「洗到目标为止，不用
        每一次都手动点」——没勾自动就点洗炼只会洗这一次，之后仍要人或程序
        继续手动点，等于让这一支路径绕开了自动洗炼；先补勾选再洗，才能让
        接下来的每一次都吃到自动洗炼。代价只是当场少点一次洗炼（下一帧就能
        补上、材料没有额外消耗），不影响任何目标判定的正确性，也不改变
        `interruptible` 的语义（勾选与洗炼都不在等待期内）。
        """
        settings = self._settings.reforge

        if not material_enough(reforge.material_owned, reforge.material_cost):
            unreadable = reforge.material_owned is None or reforge.material_cost is None
            self._finish(
                "材料行读不出，按不够处理" if unreadable else "材料不够开一次洗炼了",
                warn=unreadable,
            )
            return None

        target_slot = next_slot(settings.slots, self._done)
        if target_slot is None:
            self._finish("配置里要洗的部位全部做完了", warn=False)
            return None

        if reforge.selected_slot != target_slot:
            return self._pick_slot(target_slot, state, confidence, reforge)

        if goal_met(reforge.before, settings.targets, match_all=settings.match_all):
            # 洗炼前（当前已装备的这条）就已经达成目标——不花材料，直接换部位。
            self._done.add(target_slot)
            next_target = next_slot(settings.slots, self._done)
            if next_target is None:
                self._finish(
                    f"{target_slot} 洗炼前就已经达成目标，配置里的部位全部做完了",
                    warn=False,
                )
                return None
            return self._pick_slot(next_target, state, confidence, reforge)

        if goal_met(reforge.after, settings.targets, match_all=settings.match_all):
            intent = self._click(
                ACTION_REPLACE, state, confidence, point=reforge.replace_point
            )
            if intent is not None:
                self._pending_slot = target_slot
            return intent

        if reforge.auto_checked is not True:
            # `None`（读不出）与 `False`（确实没勾）一视同仁：漏勾会让自动洗炼
            # 退化成一次一抽，点错的代价只是取消勾选、下一帧再勾回来。
            return self._click(ACTION_TICK_AUTO, state, confidence, point=reforge.auto_point)

        intent = self._click(ACTION_REFORGE, state, confidence, point=reforge.reforge_point)
        if intent is not None:
            self._pending_owned = reforge.material_owned
        return intent

    def _pick_slot(
        self, target_slot: str, state: str, confidence: float, reforge: ReforgeSnapshot
    ) -> ActionIntent | None:
        point = reforge.slot_points.get(target_slot)
        if point is None:
            # 认不出这个部位的坐标就不点，比盲点安全。
            return None
        return self._click(ACTION_PICK_SLOT, state, confidence, point=point)

    def _is_budgeted(self, action: str, state: str) -> bool:
        """这一下算不算进 `MAX_REFORGE_ACTIONS` 预算。

        **逃生方向的点击永远不算**——道理与 `daily_workflow._leave()` 产出的
        `ACTION_BACK_ARROW` 从不经过预算校验一字不差：预算只该拦住「进场/切
        部位/勾选/替换」这类正常推进的点击，不能连退路一起拦死。否则进场
        阶段一旦有一步坐标点不中、把预算耗光，`_finish()` 会把 `_leaving`
        顺带置位，但退路本身如果还查同一份已耗尽的预算，就会一起被挡回
        `None`——表现是永久停在 HOME/KING_VIEW/EQUIP_ENHANCE 说不出理由，
        `finished=True` 但画面根本没回到领地页。

        `ACTION_NAV_TERRITORY` 是进场（从 MAIN_CITY 点，去 HOME）与逃生
        （从 HOME 点「领地」，回 MAIN_CITY）共用的同一颗按钮，只能连着
        `state` 一起判：从 MAIN_CITY 点才算进场。`ACTION_BACK_ARROW` 在这个
        模块里只会被用在逃生方向（KING_VIEW/EQUIP_ENHANCE/EQUIP_REFORGE 收手
        或 leave()），任何时候都不算。
        """
        if action == ACTION_BACK_ARROW:
            return False
        if action == ACTION_NAV_TERRITORY:
            return state == "MAIN_CITY"
        return action in _BUDGETED_ACTIONS

    def _click(
        self,
        action: str,
        state: str,
        confidence: float,
        *,
        point: tuple[int, int] | None = None,
    ) -> ActionIntent | None:
        if self._is_budgeted(action, state) and self._actions >= MAX_REFORGE_ACTIONS:
            logger.warning(
                "图腾洗炼这一轮点击预算已耗尽（%s 下），放弃剩下的部位",
                MAX_REFORGE_ACTIONS,
            )
            self._finish("点击预算耗尽", warn=False)
            return None
        if point is not None:
            return ActionIntent(
                action=action,
                kind=ActionKind.CLICK_AT,
                state=state,
                state_version=self._state_version,
                confidence=confidence,
                point=point,
            )
        return ActionIntent(
            action=action,
            kind=ActionKind.CLICK,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
        )

    def _finish(self, reason: str, *, warn: bool) -> None:
        (logger.warning if warn else logger.info)("图腾洗炼这一轮做完了：%s", reason)
        self._finished = True
        self._leaving = True
        self._waiting_since = None

    # ------------------------------------------------------------------ 回填

    def notify_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """回填执行结果。状态变更跟随执行结果，不跟随意图产生——道理与
        `daily_workflow.DailyTaskEngine.notify_result` 一字不差。
        """
        if outcome in _PERMANENT_REJECTIONS:
            logger.warning(
                "动作「%s」没有登记坐标，这一下永远发不出去——计进预算，"
                "到上限就收工（该补 `runner.build` 那份可点击动作清单）",
                intent.action,
            )
            self._charge_budget(intent)
            return
        if outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return

        self._charge_budget(intent)

        if intent.action == ACTION_REFORGE:
            self._owned_before = self._pending_owned
            self._waiting_since = self._clock()
        elif intent.action == ACTION_CANCEL_HIT:
            # 弹框真的出现过，说明上一次点洗炼确实启动了；等待期到此结束，
            # 「没启动」计数也一并清掉。
            self._waiting_since = None
            self._not_started = 0
        elif intent.action == ACTION_REPLACE:
            if self._pending_slot is not None:
                self._done.add(self._pending_slot)
            self._pending_slot = None

    def _charge_budget(self, intent: ActionIntent) -> None:
        if self._is_budgeted(intent.action, intent.state):
            self._actions += 1

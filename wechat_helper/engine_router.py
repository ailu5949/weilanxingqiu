# -*- coding: utf-8 -*-
"""合作模式与日常任务共用一个窗口、一个主循环，谁来跑由本模块分派。

对 `runner` 而言这里就是「那个引擎」——`step` / `notify_result` / `current_state` /
`state_version` / `team_mode` 一套接口原样呈现，runner 不需要知道底下有两条流水线。

## 接缝只能是那两页

合作模式的循环**从不经过主城**（`VICTORY_RESULT --点返回--> TEAM_LOBBY_EMPTY`
直接开下一局），所以「顺手看一眼气泡」不存在，绕道必须是有意的。

只能从「这一局还没投入任何东西」的地方走：

- 队长路线是 `TEAM_LOBBY_EMPTY`——再往下一步就是发布招募；
- 队员路线是 `COOP_IDLE`——再往下一步就是进聊天窗抢队。

等队友、战斗中、结算页一律不走。**挑战票在开局时就扣掉了**，中途离开等于白赔
一张——这不是保守，是算过账的：一轮矿换一张票不划算。

## 出去要走路，回来不用

出去那几页各点一次左下返回箭头，一层层退到主城；**退几层不预设**，落到哪一页
由状态机接着判，认不出的页面交给既有的未知页面宽限逻辑。

回来是白送的：矿区返回落在领地页，而领地页正是合作模式的起点
（`MAIN_CITY --点合作模式--> COOP_IDLE`）。所以这里没有任何「回去继续打」的代码。

## 一处必须记着的副作用

绕道会经过主城，而 `TeamWorkflowEngine` 进入 `MAIN_CITY` 时会 `reset_session()`。
在上面那两个接缝上它是**无害的**——那时会话本来就是干净的（还没发招募、还没挑战）。
但接缝一旦挪到别处（比如挪到 `INVITE_DIALOG`），这条就会变成「绕一趟回来，程序
忘了自己已经发过招募」，而且日志上看不出异常。挪之前先想清楚这一条。
"""
from __future__ import annotations

import logging
import time

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.daily_workflow import ACTION_BACK_ARROW, DAILY_STATES
from wechat_helper.invite_workflow import (
    ACTION_ACCEPT_INVITE,
    ACTION_CLOSE_BATTLE_INVITE,
    ACTION_OPEN_BATTLE_INVITE,
)
from wechat_helper.policy.invite_policy import invites_apply
from wechat_helper.policy.mine_policy import MineBadge, MineSnapshot, detour_due

logger = logging.getLogger(__name__)

#: 邀请那条支路的三个动作。回填时按动作名认领——它们能在任意非战斗页面上产生，
#: 落到合作模式或日常任务哪台引擎名下都不对。
_INVITE_ACTIONS = frozenset(
    {ACTION_OPEN_BATTLE_INVITE, ACTION_ACCEPT_INVITE, ACTION_CLOSE_BATTLE_INVITE}
)

#: 可以从这里绕道出去的页面。两者都是各自路线的「还没投入」点。
#:
#: 顺带一提，它们也正是**左下返回箭头存在**的两页——出去要靠点它，接缝在别处
#: 也没有出口可用。
DETOUR_SEAM_STATES = frozenset({"TEAM_LOBBY_EMPTY", "COOP_IDLE"})

#: 绕道途中，这些页面归日常任务引擎管。
#:
#: **从引擎自己那份推导，不再手抄。** 抄的那份漏掉「恭喜获得」弹框之后，那一帧
#: 被交给了合作模式引擎——它不认识这个状态、返回 None，而且一条日志都没有：
#: 状态是认出来的（不走未知页面宽限），动作压根没产生（没有被拒记录）。人看到的
#: 就是停在弹框上一动不动。名单只该有一处，而权威显然是「引擎认不认得」。
_DAILY_STATES = DAILY_STATES


class EngineRouter:
    """在合作模式引擎与日常任务引擎之间分派。"""

    def __init__(
        self,
        *,
        team_engine,
        daily_engine,
        settings,
        coop_enabled: bool,
        clock=time.monotonic,
        daily_progress=None,
        invite_engine=None,
        accept_battle_invite: bool = False,
        play_as_captain: bool = False,
        misc_engine=None,
        misc_active: bool = False,
    ) -> None:
        self._team = team_engine
        self._daily = daily_engine
        self._settings = settings
        self._coop_enabled = coop_enabled
        #: 「有人邀请我打副本」那条支路。没接就是没这个功能，`step` 里整段跳过。
        self._invite = invite_engine
        self._accept_battle_invite = accept_battle_invite
        self._play_as_captain = play_as_captain
        #: 「杂项任务（图腾洗炼）」那台引擎。没接就是没这个功能。
        self._misc = misc_engine
        self._misc_active = misc_active
        self._clock = clock
        #: 「打了几局」直接跟着既有的每日进度走，**不另数一遍**。两处各数各的话，
        #: 迟早会出现一处漏记而另一处照记的分歧日，而这类分歧没有任何报错。
        self._daily_progress = daily_progress
        self._seen_completed = daily_progress.completed if daily_progress else 0
        self._detouring = False
        self._last_check_at = clock()
        self._games_since_check = 0
        #: 本帧「换引擎交接」时用的状态标识，见 `current_state` 的说明。每帧开头清掉。
        self._handoff: tuple[str, int] | None = None
        #: 「启动时先做一遍」还没做。做完（`_end_detour`）就永久落下。
        #:
        #: 需要这个标记而不是「把 `_last_check_at` 往前拨一个间隔」，是因为那样只是
        #: 让第一次判定碰巧成立，语义上仍是「上次检查是很久以前」——一旦有人把间隔
        #: 调长，拨的量就又不够了。这里要表达的是「开机这一趟必须做」，与间隔无关。
        self._startup_round_pending = settings.startup_first

    # ------------------------------------------------------------------ 状态

    @property
    def detouring(self) -> bool:
        """此刻是不是正在绕道（控制权在日常任务引擎手上）。

        **这句话的含义不因模式而漂移**——`_active`、`notify_result` 与这里读的
        是同一份判据（`_detouring_now`），不是各写各的：同一件事一旦分处两份
        写法，改一处必然忘了另一处（`_active_role` 散成三处正是这么出的事）。
        """
        return self._detouring_now

    @property
    def _detouring_now(self) -> bool:
        """`detouring` 的唯一实现，`_active`/`notify_result` 都读它。

        **杂项模式下不能直接拿 `_daily_only` 当判据。** `_daily_only` 在杂项
        模式下恒为 True（`_coop_running` 被 `_misc_only` 拖成 False，「合作
        模式关掉、只跑日常任务」这条判据也就跟着恒成立），但那不代表真的在
        绕道——杂项引擎自己稳定运行的那几页（认得出也好、这一帧没有动作也罢）
        不该被当成「控制权在日常任务引擎手上」。杂项模式下只看原始闩
        `self._detouring`（是不是真的触发过绕道）；其余场景维持原判据不变：
        真绕道，或者合作模式已经关掉、只跑日常任务。
        """
        if self._misc_only:
            return self._detouring
        return self._detouring or self._daily_only

    @property
    def _daily_only(self) -> bool:
        """合作模式关掉、只跑日常任务。"""
        return self._daily_enabled and not self._coop_running

    @property
    def _misc_only(self) -> bool:
        """杂项任务在跑：常驻引擎换成它，合作模式整块跳过。

        **跳过是运行时的，配置文件一个字不改**——关掉杂项就恢复。这与「合作券
        不够改当队员」同一条：那也是本次运行内的换人，而不是改配置。
        """
        return self._misc_active and self._misc is not None

    @property
    def _coop_running(self) -> bool:
        """合作模式这条流水线这一帧要不要跑。

        杂项任务开着时恒为 False——**三条进副本的路（当队长/当队员/接受战斗
        邀请）全部不走**。漏掉邀请那条的话这道闸会从侧门漏掉，而邀请限时，
        接了却去洗装备等于白点，与体力门槛那条一字不差。
        """
        return self._coop_enabled and not self._misc_only

    @property
    def _daily_enabled(self) -> bool:
        """日常任务这条流水线要不要跑。

        **不能只看 `自动采矿`。** 采矿、竞技币、挂机奖励是三个互不隶属的开关，
        只看第一个的话「关掉采矿、只领竞技币和挂机奖励」这个配置会静静地不生效
        ——整台引擎压根不启动，而日志上一切正常。这与「拿角色开关代替
        `合作模式 → 启用`」是同一类错误，那次的表现也一模一样。
        """
        if not self._settings.enabled:
            return False
        claims = getattr(self._settings, "claims", None)
        return bool(
            self._settings.mine.auto_mine
            or (claims is not None and (claims.arena_coin or claims.idle_reward))
        )

    @property
    def _active(self):
        """`current_state`/`state_version` 在没有交接标识时的兜底来源。

        **三选一，不是二选一**——`_daily`、`_team`、`self._misc` 都可能是「上一次
        真正跑过这一帧」的那台引擎，漏了哪一个，兜底就会报出那台引擎的陈旧状态。
        这里与 `detouring`、`notify_result` 共用同一份 `_detouring_now` 判据：
        真绕道时是日常引擎；不绕道时，杂项模式下是杂项引擎，否则是合作模式引擎。
        """
        if self._detouring_now:
            return self._daily
        return self._misc if self._misc_only else self._team

    @property
    def current_state(self) -> str:
        """本帧对外报的已确认状态。

        **交接帧要报交接用的那一个**，不能报 `_active` 的。runner 的顺序是写死的：

            intent = engine.step(...)
            executor.confirm_state(engine.current_state, engine.state_version)
            executor.execute(intent)

        而 `ActionExecutor` 会把「意图标签 ≠ 刚确认的状态」判成 `rejected_stale_intent`
        扔掉。router 一旦在 `step` 里**换了引擎**再交意图，两者必然对不上：意图是合作
        模式引擎打的标签（`COOP_IDLE@1`），`_active` 却已经换成了从没看过这一帧的日常
        任务引擎（`@0`）。那一下于是永远发不出去，而且**每帧重来一次**——拒绝不改变
        任何状态，下一帧照样绕道、照样被拒。实机上就是一整屏
        `动作「左下返回箭头」被拒绝：rejected_stale_intent`，程序卡死在待机页。

        代价说清楚：交接帧上，这道闸对这一下**失去了拦截作用**（报的就是意图自己的
        标签，必然相等）。可以接受——它拦的是「拿旧页面的判断去点新页面」，而这一下
        的页面是本帧刚认出来的、置信度另有闸把关；相比之下，让整条流水线永远卡死是
        确定的损失。
        """
        return self._handoff[0] if self._handoff else self._active.current_state

    @property
    def state_version(self) -> int:
        return self._handoff[1] if self._handoff else self._active.state_version

    @property
    def invite_engine(self):
        """底下那台邀请引擎。装配层的白盒测试要核对它真的接上了。"""
        return self._invite

    @property
    def misc_engine(self):
        """底下那台杂项任务引擎。装配层的白盒测试要核对它真的接上了。"""
        return self._misc

    @property
    def team_engine(self):
        """底下那台合作模式引擎。

        给装配层的白盒测试用——它们要核对「配置里的难度层/棋盘坐标真的送到了
        引擎手上」，而那种接缝正是本项目反复出问题的地方（技能优先级读错文件、
        动作名没登记），不该因为中间多了一层分派就查不了。
        """
        return self._team

    @property
    def team_mode(self):
        """转发给合作模式引擎——棋盘镜像判据靠它。

        转丢了的表现是当队员时把英雄拖到**队友的棋盘上**，而日志一切正常。
        """
        return self._team.team_mode

    def record_game_finished(self) -> None:
        """打完一局。按局数触发的那一路靠它计数。

        接了 `daily_progress` 时不必手工调它——`step` 每帧会自己对一次账。
        """
        self._games_since_check += 1

    def _sync_games(self) -> None:
        """把每日进度的增量搬进本轮计数。

        只认**增加**：跨天时 `completed` 会清零，那不是「打了负几局」。
        """
        if self._daily_progress is None:
            return
        completed = self._daily_progress.completed
        if completed > self._seen_completed:
            self._games_since_check += completed - self._seen_completed
        self._seen_completed = completed

    # ------------------------------------------------------------------ 分派

    def step(
        self,
        state: str,
        confidence: float,
        lobby=None,
        cards=None,
        battle=None,
        recruit=None,
        *,
        mine: MineSnapshot | None = None,
        badge: MineBadge = MineBadge.NONE,
        shop=None,
        member_waiting=None,
        invite=None,
        result=None,
        invite_dialog=None,
        reforge=None,
    ) -> ActionIntent | None:
        # 邀请排在**最前面**，抢在采矿与队员抢队之前。使用者拍板的优先级：
        # 当队长开着时完全不看邀请；否则 邀请 > 队员抢队 > 采矿。理由是邀请
        # 限时且当场就有队，而抢队可能空转很久、矿的计时器 1~5 小时。
        #
        # 放在 `_sync_games` 之前不影响局数对账：那件事只在绕道判定里用得上，
        # 而有邀请可接的那一帧本来就不该去绕道。
        # 每帧从头算：交接标识只对产生它的那一帧有效，留到下一帧就成了旧标签。
        self._handoff = None

        intent = self._step_invite(state, confidence, invite)
        if intent is not None:
            return intent

        if self._misc_only:
            # 杂项任务是**替换**常驻引擎，不是并列的第四条：合作模式整块跳过，
            # 三条进副本的路一条都不走。日常任务照旧按自己的间隔绕道打断。
            return self._step_misc(state, confidence, mine=mine, badge=badge, shop=shop,
                                    reforge=reforge)

        if not self._daily_enabled:
            # 日常任务没开时必须**完全等于**原来的合作模式引擎，不多做一件事。
            return self._team_step(
                state, confidence, lobby, cards, battle, recruit, member_waiting, result,
                invite_dialog,
            )

        self._sync_games()

        if self._daily_only:
            return self._step_daily(state, confidence, mine=mine, badge=badge, shop=shop)

        if self._detouring:
            return self._step_detour(state, confidence, lobby, cards, battle, recruit,
                                     mine=mine, badge=badge, shop=shop,
                                     member_waiting=member_waiting, result=result,
                                     invite_dialog=invite_dialog)

        if state in DETOUR_SEAM_STATES and self._detour_due():
            if self._startup_round_pending:
                # 常规那句写的是「距上次 N 分钟、打了 N 局」，开机这一趟两个数都是 0，
                # 照原样印出来是「距上次 0 分钟、打了 0 局」——看着像 bug，而不像
                # 「按你配的先做一遍」。
                logger.info("启动先做一遍：从「%s」绕道去主城，先把日常任务做完", state)
            else:
                logger.info(
                    "该去看一眼矿了（距上次 %.0f 分钟、打了 %s 局），从「%s」绕道去主城",
                    (self._clock() - self._last_check_at) / 60,
                    self._games_since_check,
                    state,
                )
            self._detouring = True
            self._daily.reset_round()
            return self._back_arrow(state, confidence)

        return self._team_step(
            state, confidence, lobby, cards, battle, recruit, member_waiting, result,
            invite_dialog,
        )

    def _step_invite(self, state, confidence, invite) -> ActionIntent | None:
        """有人邀请我打副本吗？没有就返回 None，一切照旧。"""
        if self._invite is None:
            return None
        if not invites_apply(
            accept_enabled=self._accept_battle_invite,
            coop_enabled=self._coop_running,
            play_as_captain=self._play_as_captain,
        ):
            return None
        intent = self._invite.step(state, confidence, snapshot=invite)
        if intent is not None:
            # **邀请引擎是第三台引擎，而 `_active` 只在合作模式与日常任务之间选**
            # ——它永远轮不到，于是这一下交出去的意图带着邀请引擎的标签，而
            # `current_state`/`state_version` 报的是队伍引擎那份。邀请短路在最前面，
            # 队伍引擎从此不再走，它的版本号就此冻住，两者永远对不上：实机
            # 2026-08-06 12:30，「接受邀请」被 `rejected_stale_intent` 拒了 20 多次
            # 直到人按暂停。
            #
            # 用意图**自己**的标签登记交接，而不是去问邀请引擎——两者要相等才有
            # 意义，问出来的那个可能又是另一份。
            self._handoff = (intent.state, intent.state_version)
        return intent

    def _team_step(
        self, state, confidence, lobby, cards, battle, recruit, member_waiting, result=None,
        invite_dialog=None,
    ) -> ActionIntent | None:
        """转交合作模式引擎。

        单独抽出来是因为有三处调用，而 `member_waiting` 这类新参数**每加一个就要
        改三处**——漏掉一处的表现是「彩虹层的准备按钮平时好用，一绕道去矿区回来
        就不点了」，那种间歇性失效最难查。
        """
        return self._team.step(
            state, confidence, lobby, cards, battle, recruit, member_waiting, result,
            invite_dialog,
        )

    def _step_detour(
        self, state, confidence, lobby, cards, battle, recruit, *, mine, badge,
        shop=None, member_waiting=None, result=None, invite_dialog=None,
    ) -> ActionIntent | None:
        """绕道途中。日常任务的页面交给它，路上那几页点返回箭头。"""
        if state in _DAILY_STATES:
            intent = self._daily.step(state, confidence, mine=mine, badge=badge, shop=shop)
            if self._daily.finished:
                self._end_detour()
            return intent
        if state in DETOUR_SEAM_STATES:
            return self._back_arrow(state, confidence)
        # 路上落到别的页面（首页、加载中……）：交回合作模式引擎，它认得首页并会
        # 自愈回主城。认不出的页面它会返回 None，由既有的宽限逻辑接住。
        return self._team_step(
            state, confidence, lobby, cards, battle, recruit, member_waiting, result,
            invite_dialog,
        )

    def _step_daily(self, state, confidence, *, mine, badge, shop=None) -> ActionIntent | None:
        """只跑日常任务。做完一轮就等到点再开一轮——不然它会停死在主城。"""
        if self._daily.finished and self._detour_due():
            self._reset_budget()
            self._daily.reset_round()
        return self._daily.step(state, confidence, mine=mine, badge=badge, shop=shop)

    def _step_misc(self, state, confidence, *, mine, badge, shop, reforge):
        """杂项任务当常驻，日常任务照旧按间隔绕道打断。"""
        if not self._daily_enabled:
            return self._misc_step(state, confidence, reforge)
        self._sync_games()

        if self._detouring:
            if state in _DAILY_STATES:
                intent = self._daily.step(state, confidence, mine=mine, badge=badge, shop=shop)
                if self._daily.finished:
                    self._end_detour()
                    self._misc.resume()
                return intent
            # 路上落到洗炼那几页：交给杂项引擎，它 `leave()` 之后会自己往外退。
            return self._misc_step(state, confidence, reforge)

        if self._detour_due() and self._misc.interruptible:
            # **只在可打断的那两个点上走**：自动洗炼跑到一半离开，可能扔掉一次
            # 已经花了材料洗出来的好属性。
            logger.info("该去看一眼日常任务了，先把洗炼放下（当前停在「%s」）", state)
            self._detouring = True
            self._daily.reset_round()
            self._misc.leave()
        return self._misc_step(state, confidence, reforge)

    def _misc_step(self, state, confidence, reforge):
        intent = self._misc.step(state, confidence, reforge=reforge)
        if intent is not None:
            # 与邀请那条一字不差：用意图**自己**的标签登记交接，不去问引擎再要
            # 一份——要相等才有意义，问出来的可能又是另一个。
            self._handoff = (intent.state, intent.state_version)
        return intent

    def _detour_due(self) -> bool:
        if self._startup_round_pending:
            # 开机第一趟：不看时间也不看局数。两个计时器都从启动那一刻起算，按常规
            # 判定的话刚开机反而一定不去看矿，非要先打满一个间隔——正好和使用者要的
            # 「先把日常做完再开始打」相反。
            return True
        return detour_due(
            elapsed_seconds=self._clock() - self._last_check_at,
            games_since=self._games_since_check,
            settings=self._settings.mine,
        )

    def _end_detour(self) -> None:
        """一轮做完，把控制权交回合作模式。

        **计时与局数都要清零**，哪怕这一趟什么都没干（没气泡、白跑一趟）。不清的话
        回到大厅立刻又满足条件，程序会在「进副本」和「去矿区」之间来回横跳，
        一局也打不成。
        """
        self._detouring = False
        if self._startup_round_pending:
            # **这一句不能省。** 矿上没气泡时这一趟什么都不用做，本方法一声不响就
            # 结束了——日志上看就是「绕了一下、马上回去打副本」，与「这个开关压根
            # 没生效」长得一模一样。使用者据此报过一次「勾了也没进去做任务」，而那
            # 两种情况要采取的行动完全相反（一个什么都不用做，一个要查为什么没生效）。
            logger.info("启动先做一遍：这一趟做完了，之后按常规间隔／局数再检查")
        # 开机那一趟只做一次。不落下的话它会一直成立，程序永远在绕道、一局也打不成。
        self._startup_round_pending = False
        self._reset_budget()

    def _reset_budget(self) -> None:
        self._last_check_at = self._clock()
        self._games_since_check = 0

    def _back_arrow(self, state: str, confidence: float) -> ActionIntent:
        # 记下这一下用的标识，让 `current_state`/`state_version` 本帧报同一个。
        self._handoff = (state, self._team.state_version)
        return ActionIntent(
            action=ACTION_BACK_ARROW,
            kind=ActionKind.CLICK,
            state=state,
            state_version=self._team.state_version,
            confidence=confidence,
            reason="绕道去矿鼠之家，先退回主城",
        )

    # ------------------------------------------------------------------ 回填

    def notify_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """回填执行结果。绕道途中归日常任务引擎，其余归合作模式引擎。

        **左下返回箭头是共用的**：矿区里它是「离开」，合作模式那几页它是「往外退
        一层」。按当前归属分派即可——绕道途中在合作页点的那几下，日常任务引擎
        本来也不认识它们。

        邀请那三个动作**按动作名认领**，不按当前归属：它们能在任意非战斗页面上
        产生，落到哪台引擎名下都不对。次数只能按执行结果计——门控拒绝时那一下
        根本没发出去，照它计数的话窗口失焦几秒就把重试次数耗光。
        """
        if self._invite is not None and intent.action in _INVITE_ACTIONS:
            self._invite.notify_result(intent, outcome)
            return
        if self._misc_only:
            # **绕道途中且是日常那份的状态才归日常，否则一律归杂项。** 用
            # `_detouring_now`——与 `_active`、`detouring` 同一份判据，不是这里
            # 另写一份。直接拿公开属性 `detouring` 判的话，在这个分支里两者其实
            # 等价（它就是从 `_detouring_now` 派生的），但把「杂项模式下不能信
            # `_daily_only`」这条规则重复写两遍，是下一个人改其一忘了另一处的
            # 老路。
            if self._detouring_now and intent.state in _DAILY_STATES:
                self._daily.notify_result(intent, outcome)
                if self._daily.finished:
                    self._end_detour()
                    self._misc.resume()
                return
            self._misc.notify_result(intent, outcome)
            return
        if not self._daily_enabled:
            self._team.notify_result(intent, outcome)
            return
        if self._detouring_now and intent.state in _DAILY_STATES:
            self._daily.notify_result(intent, outcome)
            if self._daily.finished:
                self._end_detour()
            return
        if not self._detouring_now:
            self._team.notify_result(intent, outcome)

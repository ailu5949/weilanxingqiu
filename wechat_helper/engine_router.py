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
from collections import deque
from datetime import date

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome, ACTION_UNKNOWN_EDGE_BLANK
from wechat_helper.daily_workflow import (
    ACTION_BACK_ARROW,
    DAILY_STATES,
    ESCAPE_ACTIONS as _DAILY_ESCAPES,
)
from wechat_helper.relogin_workflow import RELOGIN_ACTIONS, RELOGIN_STATES
from wechat_helper.invite_workflow import (
    ACTION_ACCEPT_INVITE,
    ACTION_CLOSE_BATTLE_INVITE,
    ACTION_OPEN_BATTLE_INVITE,
    ESCAPE_ACTIONS as _INVITE_ESCAPES,
    INVITE_STATES,
)
from wechat_helper.campaign_workflow import (
    ACTIVE_STATES as _CAMPAIGN_ACTIVE, CAMPAIGN_STATES, ESCAPE_ACTIONS as _CAMPAIGN_ESCAPES,
)
from wechat_helper.misc_workflow import MISC_STATES
from wechat_helper.drum_workflow import (
    DRUM_STATES, ENTRY_STATES as _DRUM_ENTRY, ESCAPE_ACTIONS as _DRUM_ESCAPES,
)
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.policy.invite_policy import invites_apply
from wechat_helper.policy.mine_policy import MineBadge, MineSnapshot, detour_due
from wechat_helper.team_workflow import (
    ESCAPE_ACTIONS as _TEAM_ESCAPES,
    FINISH_IN_PLACE_STATES,
    TEAM_STATES,
)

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

#: 每台引擎认领的页面。**孤儿判定的唯一依据**，一处都不许手抄——名单只能来自
#: 引擎自己那份。
#:
#: 「认领」= 落到这一页时那台引擎会给出下一步，哪怕这一帧的结论是「什么都不做」
#: （等队友、体力不够安静等着都算）。
_CLAIMED_STATES = {
    "team": TEAM_STATES,
    "daily": DAILY_STATES,
    "misc": MISC_STATES,
    "invite": INVITE_STATES,
    "relogin": RELOGIN_STATES,
    "campaign": CAMPAIGN_STATES,
    "drum": DRUM_STATES,
}

#: 孤儿页面里能自己走出去的那一类：杂项任务引擎知道这几页各自怎么退
#: （`leave()` 那条路），所以杂项没在跑时落上去也能自愈回领地页。
#:
#: **算出来的，不是抄的**——`MISC_STATES` 里的 `MAIN_CITY`/`HOME` 同时也归日常与
#: 队伍引擎，它们永远不会成为孤儿；剩下的正是洗炼那四页。游戏日后加洗炼页面时
#: 这里自动跟着变。
_MISC_ONLY_STATES = MISC_STATES - TEAM_STATES - DAILY_STATES - INVITE_STATES

#: 孤儿页面的退法总表，由三台引擎各自那份合并而来——**不在这里手抄**，理由见
#: `team_workflow.ESCAPE_ACTIONS` 上方那段。杂项那四页不进这张表：它们走的是
#: `MiscTaskEngine.leave()`，那台引擎知道的比一个动作名多。
_ESCAPE_ACTIONS = {
    **_TEAM_ESCAPES,
    **_DAILY_ESCAPES,
    **_INVITE_ESCAPES,
    **_CAMPAIGN_ESCAPES,
    **_DRUM_ESCAPES,
}

#: 孤儿自愈最多点几下。杂项引擎的逃生动作**故意不吃它自己那份预算**（预算耗尽
#: 正是触发逃生的原因之一，见 `misc_workflow._is_budgeted`），所以这份只能由
#: router 来管——否则坐标点不中时会永远点下去，那正是这次要修的病本身。
MAX_ORPHAN_ESCAPES = 8

# ------------------------------------------------ 同一页连点、画面不变（2.10.19）
#: 各条支线的点击上限各写各的、覆盖不全——2.10.18 的雇佣弹框就是漏掉的一处，
#: 「选白银 ↔ 一键雇佣」无限循环。使用者 2026-10-13：「很多功能都是如此」，要一道
#: **不依赖各支线自己记得写上限**的保险。判据：同一个认得出的页面上，这么长时间内
#: **真正点出去**这么多下（任何动作都算，卡死常常是两颗按钮来回点）。
#:
#: 门槛要高过所有正常的连点：招募频道「加入」5 下一歇 20 秒，两分钟约 20 下；
#: 别的支线单页上限最多十几下。卡死时每 1.5~2.5 秒一下，一分钟左右就到。
STUCK_WINDOW_SECONDS = 120.0
STUCK_CLICKS = 30
#: 同一页救了这么多轮还在原地才暂停。救一轮 = 空白处 + 退法各一下。
MAX_STUCK_RESCUES = 3
#: 上一轮救援隔了这么久，轮次重新算（那是另一次卡住，不是同一次没救回来）。
STUCK_RESCUE_RESET_SECONDS = 600.0
#: 这些页面上连点是正常的，或者走开有代价：战斗那一族（召唤／强化本来就连点，
#: 票已经扣了）、竞技场战斗、登录那几页（有自己那套）、等队友那两页（人已经在队里），
#: 以及认不出的页面（有未知页宽限与边缘保底）。
_STUCK_EXEMPT_STATES = (
    frozenset(FINISH_IN_PLACE_STATES)
    | frozenset(RELOGIN_STATES)
    | frozenset({UNKNOWN_STATE, "ARENA_BATTLE", "TEAM_READY", "MEMBER_WAITING", "CAMPAIGN_BATTLE"})
)
#: router 自己发的救援那两下靠这句理由认出来——它们不回填、也不计数。
_STUCK_RESCUE_REASON = "同一页连点画面不变，router 换条路：点空白处／退一步"

#: 绕道途中，这些页面归日常任务引擎管。
#:
#: **从引擎自己那份推导，不再手抄。** 抄的那份漏掉「恭喜获得」弹框之后，那一帧
#: 被交给了合作模式引擎——它不认识这个状态、返回 None，而且一条日志都没有：
#: 状态是认出来的（不走未知页面宽限），动作压根没产生（没有被拒记录）。人看到的
#: 就是停在弹框上一动不动。名单只该有一处，而权威显然是「引擎认不认得」。
_DAILY_STATES = DAILY_STATES

#: **只有日常引擎认得的那些页**（合作模式引擎一个都不认）。不绕道时落在这里面
#: 的页面上，照样要交给日常引擎——见下面那段注释。`MAIN_CITY`／`HOME` 这类两边
#: 都认得的不在其中，它们交给谁都走得动。
_DAILY_ONLY_STATES = frozenset(DAILY_STATES) - frozenset(TEAM_STATES)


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
        relogin_engine=None,
        campaign_engine=None,
        drum_engine=None,
        controller=None,
        today=date.today,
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
        #: 被顶号之后重新登录的那台引擎。没接就是没这个功能（登录相关页面落到孤儿处理）。
        self._relogin = relogin_engine
        #: 自动推主线历史关卡。开着时独占，直到它自己停下。
        self._campaign = campaign_engine
        self._campaign_intent: tuple[str, str, int] | None = None
        #: 杂项任务·擂鼓招募。开着且没做完时优先于合作与日常。
        self._drum = drum_engine
        self._drum_intent: tuple[str, str, int] | None = None
        #: 暂停用。**只在孤儿页面上用得到**——其余暂停都由各引擎自己发起。
        #: 允许为 `None`（不少测试直接拼装 router），那时孤儿只记日志不暂停。
        self._controller = controller
        self._clock = clock
        self._today = today
        self._checked_day = today()
        #: 「打了几局」直接跟着既有的每日进度走，**不另数一遍**。两处各数各的话，
        #: 迟早会出现一处漏记而另一处照记的分歧日，而这类分歧没有任何报错。
        self._daily_progress = daily_progress
        self._seen_completed = daily_progress.completed if daily_progress else 0
        self._detouring = False
        self._daily_limit_waiting = False
        self._last_check_at = clock()
        self._games_since_check = 0
        #: 本帧「换引擎交接」时用的状态标识，见 `current_state` 的说明。每帧开头清掉。
        self._handoff: tuple[str, int] | None = None
        #: 孤儿页面上已经点了几下自愈。**离开孤儿页面就清零**，否则第二次落进去
        #: 时预算已经是空的、只会直接暂停。
        self._orphan_escapes = 0
        #: 已经就当前这一段孤儿说过话了。同一段只说一次——每帧刷一行的话，人回来
        #: 看到几千行同样的话，真正的线索被冲掉（与截图失败那条闩同一个理由）。
        self._orphan_noted = ""
        #: 「启动时先做一遍」还没做。做完（`_end_detour`）就永久落下。
        #:
        #: 需要这个标记而不是「把 `_last_check_at` 往前拨一个间隔」，是因为那样只是
        #: 让第一次判定碰巧成立，语义上仍是「上次检查是很久以前」——一旦有人把间隔
        #: 调长，拨的量就又不够了。这里要表达的是「开机这一趟必须做」，与间隔无关。
        self._startup_round_pending = settings.startup_first
        #: 「同一页连点」那道兜底：每个页面最近真正点出去的时刻。
        self._clicks_on: dict[str, deque] = {}
        #: 判了卡住之后待发的救援动作，以及是在哪一页判的。离开那一页就作废。
        self._rescue_state: str | None = None
        self._rescue_plan: list[str] = []
        #: 每个页面救了几轮、上一轮是什么时候。
        self._rescue_rounds: dict[str, tuple[int, float]] = {}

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
        """合作关闭或今日额度用完时，只跑已开启的日常任务。"""
        return self._daily_enabled and not self._coop_running

    @property
    def _misc_only(self) -> bool:
        """杂项任务在跑：常驻引擎换成它，合作模式整块跳过。

        **跳过是运行时的，配置文件一个字不改**——关掉杂项就恢复。这与「合作券
        不够改当队员」同一条：那也是本次运行内的换人，而不是改配置。
        """
        return self._misc_active and self._misc is not None

    @property
    def _cooperation_limit_reached(self) -> bool:
        return (
            self._coop_enabled and not self._misc_only
            and getattr(self._team, "daily_limit_reached", False) is True
        )

    @property
    def _coop_running(self) -> bool:
        """合作模式这条流水线这一帧要不要跑。

        杂项任务开着时恒为 False——**三条进副本的路（当队长/当队员/接受战斗
        邀请）全部不走**。漏掉邀请那条的话这道闸会从侧门漏掉，而邀请限时，
        接了却去洗装备等于白点，与体力门槛那条一字不差。
        """
        return self._coop_enabled and not self._misc_only and not self._cooperation_limit_reached

    @property
    def _daily_enabled(self) -> bool:
        """日常任务这条流水线要不要跑。

        **不能只看 `自动采矿`。** 采矿、竞技币、挂机奖励是三个互不隶属的开关，
        只看第一个的话「关掉采矿、只领竞技币和挂机奖励」这个配置会静静地不生效
        ——整台引擎压根不启动，而日志上一切正常。这与「拿角色开关代替
        `合作模式 → 启用`」是同一类错误，那次的表现也一模一样。
        """
        # 竞技场对战有自己的开关，**与日常任务总开关互不隶属**：只开它时这台引擎也得跑。
        if getattr(self._daily, "arena_enabled", False):
            return True
        if not self._settings.enabled:
            return False
        claims = getattr(self._settings, "claims", None)
        return bool(
            self._settings.mine.auto_mine
            # 好友喂养**自己撑得起一趟**：它去的是别人的矿，与「自己的矿收没收」
            # 无关，所以关掉自动采矿、只开喂养是个合法配置。
            or getattr(self._settings.mine, "feed_friends", False)
            or (claims is not None and (claims.arena_coin or claims.idle_reward))
            # 「通用」那几样（星球矿场扫荡、遗迹夺宝扫荡）同样互不隶属。
            or _any_common(getattr(self._settings, "common", None))
            # 工会任务那三样也是。
            or _any_guild(getattr(self._settings, "guild", None))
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
    def ready_fill_only(self) -> bool:
        return self._team.ready_fill_only

    @property
    def transforms_remaining(self) -> int:
        return self._team.transforms_remaining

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
        # 保卫宠物的局不进每天局数，但「每打几局去看一眼日常」要数到它。
        pet_games = getattr(self._team, "pet_games_finished", 0)
        if isinstance(pet_games, int):
            completed += pet_games
        if completed > self._seen_completed:
            self._games_since_check += completed - self._seen_completed
        self._seen_completed = completed

    # ------------------------------------------------------------------ 分派

    def set_accept_battle_invite(self, on: bool) -> None:
        """换玩法时开关「接受战斗邀请」：邀请进的是合作副本，打保卫宠物时不接。"""
        self._accept_battle_invite = on

    def step(self, state: str, confidence: float, *args, **kwargs) -> ActionIntent | None:
        """一帧的分派。判过「同一页连点、画面不变」的话，先由 router 自己换条路。"""
        rescue = self._stuck_rescue(state, confidence)
        if rescue is not None:
            return rescue
        return self._dispatch(state, confidence, *args, **kwargs)

    def _dispatch(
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
        hit_dialog=None,
        hero_detail=None,
        arena=None,
        planet=None,
        relic=None,
        guild_tasks=None,
        guild_bargain=None,
        coop_ticket=None,
        campaign_battle=None,
        campaign_page=None,
        drum_page=None,
    ) -> ActionIntent | None:
        # 合作待机页的红点读数，**按帧记在这里、由 `_team_step` 取**——与 `_hero_detail`
        # 同一路数，`_team_step` 有三处调用，每加一个参数就改三处，漏一处就是间歇性失效。
        self._coop_ticket = coop_ticket
        # 英雄详情页的变身术按钮。**按帧记在这里、由 `_team_step` 取**，而不是再往
        # 三处调用上各加一个参数——`_team_step` 的注释说得清楚：每加一个就改三处，
        # 漏一处就是间歇性失效。每帧开头覆盖，不会带到下一帧。
        self._hero_detail = hero_detail
        # 玩法大厅两条支线的读数，与 `_hero_detail` 同一路数：**按帧记在这里**，
        # 不往下面四处调用各加两个参数——每加一个就改四处，漏一处就是间歇性失效。
        self._planet = planet
        self._relic = relic
        self._guild_tasks = guild_tasks
        self._guild_bargain = guild_bargain
        # 出特效弹框上量出来的按钮位置——自动洗炼一次那条支线也要用（日常引擎），
        # 不只是停用的杂项引擎。与上面几样同一路数，按帧记在这里。
        self._hit_dialog = hit_dialog
        # 邀请排在**最前面**，抢在采矿与队员抢队之前。使用者拍板的优先级：
        # 当队长开着时完全不看邀请；否则 邀请 > 队员抢队 > 采矿。理由是邀请
        # 限时且当场就有队，而抢队可能空转很久、矿的计时器 1~5 小时。
        #
        # 放在 `_sync_games` 之前不影响局数对账：那件事只在绕道判定里用得上，
        # 而有邀请可接的那一帧本来就不该去绕道。
        # 每帧从头算：交接标识只对产生它的那一帧有效，留到下一帧就成了旧标签。
        self._handoff = None
        # 认得出的页面交给别的引擎处理时，合作引擎看不到它、「认不出」的起点会一直
        # 留着，下一段过场一露面就超过宽限（实机 2026-12-28，招募途中 13 秒就暂停）。
        if state != UNKNOWN_STATE:
            clear = getattr(self._team, "note_recognised", None)
            if clear is not None:
                clear()

        # 被顶号／登录页排在**最前面**：那时游戏根本不在游戏里，别的引擎都没有意义。
        if self._relogin is not None:
            self._relogin.idle(state)
            if state in RELOGIN_STATES:
                intent = self._relogin.step(state, confidence)
                if intent is not None:
                    self._handoff = (intent.state, intent.state_version)
                return intent

        if self._drum is not None:
            self._drum.observe(state)
            if self._drum_only_done(state):
                if self._controller is not None:
                    self._controller.pause("pause_drum_done")
                # 再按一次开始就重新招一趟。
                self._drum.reset_run()
                self._handoff = (state, self._team.state_version)
                return None
            if state in DRUM_STATES or (
                self._drum.active and not self._drum.done and state in _DRUM_ENTRY
            ) or (state == UNKNOWN_STATE and self._drum.expects_unknown):
                return self._step_drum(state, confidence, drum_page)

        if self._campaign is not None:
            self._campaign.observe(state)
            if self._campaign_owns(state):
                return self._step_campaign(
                    state, confidence, campaign_battle, campaign_page, cards, result,
                    (lobby, cards, battle, recruit, member_waiting, result, invite_dialog),
                )

        quota_waiting = self._cooperation_limit_reached
        if quota_waiting and not self._daily_limit_waiting:
            self._daily_limit_waiting = True
            if self._daily_enabled:
                # 满额接手的这一轮也算启动首轮；否则finished后仍因startup标记
                # 每帧重置任务，无法按正常间隔停车等待。
                self._startup_round_pending = False
                self._reset_budget()
                self._start_daily_round()
                logger.info("合作局数已满：转入已开启的日常任务，之后按原有间隔检查，跨天自动恢复合作")
        elif not quota_waiting:
            self._daily_limit_waiting = False

        if quota_waiting and state not in FINISH_IN_PLACE_STATES:
            if not self._daily_enabled and state in TEAM_STATES:
                # 没有日常可做也保持RUNNING，额度跨天清零后自动接回合作。
                self._handoff = (state, self._team.state_version)
                return None
            if self._daily_enabled and (state in _TEAM_ESCAPES or state in {"TEAM_READY", "MEMBER_WAITING"}):
                return self._escape(
                    state, confidence, _TEAM_ESCAPES.get(state, ACTION_BACK_ARROW),
                    reason="今日合作局数已满，不再开局，返回领地继续日常任务",
                )

        intent = self._step_invite(state, confidence, invite)
        if intent is not None:
            return intent

        if self._is_orphan(state):
            # **这一帧的页面没有主人**——不处理的话就是静默永久卡死，见
            # `_step_orphan` 的说明。排在邀请之后：邀请挂件能浮在任意页面上，
            # 有邀请可接时先把它接了，那本来就是走出去的一条路。
            return self._step_orphan(
                state, confidence,
                (lobby, cards, battle, recruit, member_waiting, result, invite_dialog),
            )
        self._orphan_escapes = 0
        self._orphan_noted = ""

        if self._misc_only:
            # 杂项任务是**替换**常驻引擎，不是并列的第四条：合作模式整块跳过，
            # 三条进副本的路一条都不走。日常任务照旧按自己的间隔绕道打断。
            return self._step_misc(state, confidence, mine=mine, badge=badge, shop=shop,
                                    reforge=reforge, hit_dialog=hit_dialog, arena=arena)

        if not self._daily_enabled:
            # 日常任务没开时必须**完全等于**原来的合作模式引擎，不多做一件事。
            return self._team_step(
                state, confidence, lobby, cards, battle, recruit, member_waiting, result,
                invite_dialog,
            )

        self._sync_games()

        if self._daily_only:
            return self._step_daily(state, confidence, mine=mine, badge=badge, shop=shop, arena=arena)

        if self._detouring:
            return self._step_detour(state, confidence, lobby, cards, battle, recruit,
                                     mine=mine, badge=badge, shop=shop,
                                     member_waiting=member_waiting, result=result,
                                     invite_dialog=invite_dialog, arena=arena)

        if state in DETOUR_SEAM_STATES and self._detour_due():
            if self._today() != self._checked_day:
                logger.info("跨天重新检查日常任务：从「%s」安全绕道，新一天的次数重新计算", state)
            elif self._startup_round_pending:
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
            self._start_daily_round()
            return self._back_arrow(state, confidence)

        if state in _DAILY_ONLY_STATES:
            # **不绕道时落在只有日常引擎认得的页面上，也要交给它。**
            #
            # 光把页面登记进 `DAILY_STATES` 是不够的：那样它**不再算孤儿**（结构上
            # 有主人了），而主人这一帧根本不会被调用——自愈随之失效，人就永久卡死在
            # 那一页上。实机 2026-10-05 当场复现：自动强化那条支线把 `KING_VIEW`
            # 接进来之后，没绕道时站在国王页上一动不动，与 2026-08-12 那次一字不差。
            #
            # 交给它是安全的：这一轮不做那条支线时，它对每一页产生的都是「退出去」
            # （各条支线的 `ESCAPE_ACTIONS` 就是它自己登记的那份）。
            intent = self._step_daily(state, confidence, mine=mine, badge=badge, shop=shop,
                                      arena=arena)
            if intent is not None:
                # **交接要记 `_handoff`**，否则 `current_state` 会落到合作模式引擎上
                # ——它这一帧根本没看过这一页，意图与状态对不上、被判
                # `rejected_stale_intent` 扔掉，而且每帧重来一次。
                self._handoff = (intent.state, intent.state_version)
            return intent

        return self._team_step(
            state, confidence, lobby, cards, battle, recruit, member_waiting, result,
            invite_dialog,
        )

    # ------------------------------------------------------- 擂鼓招募

    @property
    def drum_engine(self):
        return self._drum

    def _drum_only_done(self, state: str) -> bool:
        """只开了擂鼓招募、它又做完了：暂停而不是干耗着。"""
        return (
            self._drum.enabled and not self._drum.active and state != UNKNOWN_STATE
            and not (self._coop_enabled or self._daily_enabled or self._misc_only)
            and not (self._campaign is not None and self._campaign.enabled)
        )

    def _step_drum(self, state, confidence, page):
        intent = self._drum.step(state, confidence, page)
        self._handoff = (state, self._drum.state_version)
        if intent is not None:
            self._handoff = (intent.state, intent.state_version)
            self._drum_intent = self._handoff_key(intent)
        if self._drum.stuck:
            self._drum.stuck = False
            if self._controller is not None:
                self._controller.pause("pause_unknown_state")
        return intent

    # ------------------------------------------------------- 主线历史关卡

    @property
    def campaign_engine(self):
        """底下那台主线引擎。装配层的白盒测试要核对它真的接上了。"""
        return self._campaign

    def _campaign_owns(self, state: str) -> bool:
        """开着且没停下时独占；否则只管它自己那几页（关弹窗、把开了头的局打完）。"""
        if self._campaign.active:
            return True
        if state in CAMPAIGN_STATES:
            return True
        if not self._campaign.enabled or self._campaign.foreign_battle:
            return False
        if self._coop_enabled or self._daily_enabled or self._misc_only:
            return False
        # 只开了主线、它又停下了：没有别的事可做，暂停而不是干耗着。
        return state != UNKNOWN_STATE

    def _step_campaign(self, state, confidence, battle, page, cards, result, team_args):
        camp = self._campaign
        if not camp.active and state not in CAMPAIGN_STATES:
            if self._controller is not None:
                self._controller.pause("pause_campaign_done")
            # 再按一次开始就重新推一轮。
            camp.reset_run()
            self._handoff = (state, self._team.state_version)
            return None
        if camp.foreign_battle and state in FINISH_IN_PLACE_STATES:
            # 启动时人正在一局合作里：票已经扣了，先让合作引擎打完。
            intent = self._team_step(state, confidence, *team_args)
            self._handoff = (state, self._team.state_version)
            if intent is not None:
                self._handoff = (intent.state, intent.state_version)
                self._team_detour_intent = self._handoff_key(intent)
            return intent
        if state == "ARENA_BATTLE":
            self._handoff = (state, self._active.state_version)
            return None
        if state not in _CAMPAIGN_ACTIVE and state != UNKNOWN_STATE:
            # 别的功能的页面：按它自己登记的退法一层层退回去。
            return self._escape(
                state, confidence, _stuck_exit_action(state),
                reason="要去推主线历史关卡，先从这一页退出去",
            )
        intent = camp.step(state, confidence, battle=battle, page=page, cards=cards, result=result,
                           detail=self._hero_detail)
        self._handoff = (state, camp.state_version)
        if intent is not None:
            self._handoff = (intent.state, intent.state_version)
            self._campaign_intent = self._handoff_key(intent)
        return intent

    @staticmethod
    def _handoff_key(intent: ActionIntent) -> tuple[str, str, int]:
        return (intent.action, intent.state, intent.state_version)

    # ------------------------------------------------- 同一页连点、画面不变

    def _stuck_rescue(self, state: str, confidence: float) -> ActionIntent | None:
        """判过卡住的那一页上，按计划发 router 自己的救援动作。"""
        if self._rescue_state is None:
            return None
        if state != self._rescue_state:
            # 认不出的那几帧是页面切换的常态，不算离开；换到别的页就是走出去了。
            if state != UNKNOWN_STATE:
                self._rescue_state = None
                self._rescue_plan = []
            return None
        if not self._rescue_plan:
            self._rescue_state = None
            return None
        self._handoff = None
        return self._escape(state, confidence, self._rescue_plan.pop(0),
                            reason=_STUCK_RESCUE_REASON)

    def _count_click(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """记一下真正点出去的点击；同一页点得太密就判卡住、排好救援。

        没登记坐标那种拒绝也算：它重试多少次都点不出去，不记的话会一直刷下去。
        其余只算 `EXECUTED` 的 `CLICK`：门控拒绝的那一下根本没发出去（窗口失焦几秒就会
        攒满），拖动是难度列表／好友列表的正常翻页（难度列表一轮能拖三十多下）。
        """
        state = intent.state
        if (
            outcome not in (ActionOutcome.EXECUTED,
                            ActionOutcome.REJECTED_UNREGISTERED_ACTION)
            or intent.kind is not ActionKind.CLICK
            or state in _STUCK_EXEMPT_STATES
        ):
            return
        now = self._clock()
        clicks = self._clicks_on.setdefault(state, deque())
        clicks.append(now)
        while clicks and now - clicks[0] > STUCK_WINDOW_SECONDS:
            clicks.popleft()
        if len(clicks) < STUCK_CLICKS:
            return
        clicks.clear()

        rounds, last = self._rescue_rounds.get(state, (0, now))
        if now - last > STUCK_RESCUE_RESET_SECONDS:
            rounds = 0
        rounds += 1
        self._rescue_rounds[state] = (rounds, now)
        if rounds > MAX_STUCK_RESCUES:
            self._rescue_rounds.pop(state, None)
            logger.warning(
                "在「%s」上换了 %d 轮路（点空白处、退一步）还是回到这里连点，先停下来"
                "——这一页多半需要补识别或坐标，日志往上翻能看到一直在点的是哪一下",
                state, MAX_STUCK_RESCUES,
            )
            if self._controller is not None:
                self._controller.pause("pause_stuck_loop")
            return
        self._rescue_state = state
        self._rescue_plan = [ACTION_UNKNOWN_EDGE_BLANK, _stuck_exit_action(state)]
        logger.warning(
            "在「%s」上 %.0f 秒内点了 %d 下（最后一下「%s」），画面一直没变——"
            "多半是点空了或卡在弹框里。先点空白处、再退一步换条路（第 %d/%d 轮）",
            state, STUCK_WINDOW_SECONDS, STUCK_CLICKS, intent.action,
            rounds, MAX_STUCK_RESCUES,
        )

    # ------------------------------------------------------- 没有主人的页面

    def _running_engines(self) -> tuple[str, ...]:
        """这一帧哪几台引擎在跑。名字与 `_CLAIMED_STATES` 的键对应。

        邀请那台的判据与 `_step_invite` 用的是**同一个** `invites_apply`——另写
        一份的话，「当队长时不看邀请」这条改一处忘一处，表现是弹框被判成孤儿、
        程序直接暂停。
        """
        running = []
        if self._misc_only:
            # 杂项任务是**替换**常驻引擎，不是并列的第四条——`_coop_running`
            # 那时本来就恒为 False，这里写成 elif 只是让这条互斥显式。
            running.append("misc")
        elif self._coop_running:
            running.append("team")
        if self._daily_enabled:
            running.append("daily")
        if self._relogin is not None:
            running.append("relogin")
        if self._campaign is not None:
            running.append("campaign")
        if self._drum is not None:
            running.append("drum")
        if self._invite is not None and invites_apply(
            accept_enabled=self._accept_battle_invite,
            coop_enabled=self._coop_running,
            play_as_captain=self._play_as_captain,
        ):
            running.append("invite")
        return tuple(running)

    def _is_orphan(self, state: str) -> bool:
        """这一帧的已确认页面，是不是没有任何**正在跑的**引擎认领？

        `UNKNOWN` 不算：页面切换本来就会经过认不出的画面，那一类有自己的宽限
        逻辑（`TeamWorkflowEngine._handle_unknown_state`），在这里抢答等于把
        宽限拆掉。
        """
        if state == UNKNOWN_STATE:
            return False
        for name in self._running_engines():
            if state in _CLAIMED_STATES[name]:
                return False
        return True

    def _step_orphan(
        self, state: str, confidence: float, team_args: tuple = (None,) * 7
    ) -> ActionIntent | None:
        """页面认得出、却没有任何在跑的引擎会处理它。

        **这是最难查的一类故障**：不产生动作（没有被拒记录）、没有任何日志，而且
        因为状态是**认出来的**，未知页面那条宽限（`pause_unknown_state`）永远不
        触发——三样东西同时不发生，人看到的就是「界面显示运行中，但什么都不再
        发生」。实机 2026-08-12 21:07~22:35 卡在国王页一个多小时，靠的是
        `cache/战斗邀请素材/` 那 20 张整帧留档才看出停在哪一页。

        起因是给签名表加了洗炼那四页而**只有杂项任务引擎认得它们**，使用者没开
        杂项任务。加签名之前那一页是 `UNKNOWN` → 宽限 → 暂停，人至少收得到提示：
        **多认识一个页面反而更糟**，这是这类 bug 最反直觉的地方。

        两种处置，分界线是「有没有一条量过的路走出去」：

        - 洗炼那四页交给杂项引擎按 `leave()` 走（它本来就知道每一页怎么退），
          自愈回领地页之后合作模式的循环自己接上。挂机的前提是人不在电脑前，
          能自己走出来就别停；
        - 各页自己登记了退法的（`ESCAPE_ACTIONS`），照那一下退一层；
        - **人在一局副本里**（`FINISH_IN_PLACE_STATES`）：交给合作模式引擎把这一局
          走完，不吃预算、不暂停。客户反复报停在 `BOSS_CHEST`——暂停同样走不出这一局；
        - 其余没有退路的，**先轮流点「未知页边缘空白」与「左下返回箭头」**，点满
          `MAX_ORPHAN_ESCAPES` 还在原地才暂停（使用者 2026-10-12 授权，与 2.9.6
          未知页边缘保底同一套落点）。登录那三页除外，它们有「顶号重连没开」那套。
        """
        # **孤儿这一帧绕开了所有引擎，所以状态得由 router 自己报。** 不报的话
        # `current_state` 会落到 `_active` 上，而那台引擎这一帧根本没看过这个
        # 页面——报出来的是上一次停留的**陈旧页面**。自愈那一支紧接着会被
        # `_misc_step` 用意图自己的标签覆盖掉（那才是要拿去过 `confirm_state`
        # 的那一份），这里给的是暂停那一支的兜底。
        self._handoff = (state, self._active.state_version)

        if state in FINISH_IN_PLACE_STATES:
            # 闩不带页名：一局里 BATTLE ↔ 宝箱 ↔ 选卡来回走，每换一页说一遍会刷屏。
            self._note_orphan(
                "副本|打完",
                "停在「%s」——人在一局副本里，而合作模式这次没在跑。票已经扣了、"
                "中途退不出去，交给合作模式引擎把这一局打完，回到大厅后再自己退回"
                "领地页" % state,
            )
            intent = self._team_step(state, confidence, *team_args)
            self._handoff = (
                (intent.state, intent.state_version)
                if intent is not None
                else (state, self._team.state_version)
            )
            return intent

        走杂项 = state in _MISC_ONLY_STATES and self._misc is not None
        退路 = None if 走杂项 else _ESCAPE_ACTIONS.get(state)
        保底 = 退路 is None and not 走杂项 and state not in RELOGIN_STATES
        if 保底:
            # 轮流点：空白处关得掉浮层与弹框，返回箭头退得出一层页面。
            退路 = (
                ACTION_UNKNOWN_EDGE_BLANK
                if self._orphan_escapes % 2 == 0
                else ACTION_BACK_ARROW
            )
        可自愈 = 走杂项 or 退路 is not None
        预算还有 = self._orphan_escapes < MAX_ORPHAN_ESCAPES

        if 保底 and 预算还有:
            self._note_orphan(
                f"{state}|保底",
                "停在「%s」，没有任何正在跑的引擎认得这一页，也没有量过的退路——"
                "先轮流点空白处与返回试着走出去（最多 %d 下），走不出去再停"
                % (state, MAX_ORPHAN_ESCAPES),
            )
            self._orphan_escapes += 1
            return self._escape(
                state, confidence, 退路, reason="没有引擎认领这一页，点空白处／返回试着走出去"
            )

        if 走杂项 and 预算还有:
            self._note_orphan(
                f"{state}|自愈",
                "停在「%s」——这一页只有杂项任务（图腾洗炼）引擎认得，而它这次"
                "没在跑。正在自己走回领地页" % state,
            )
            self._misc.leave()
            self._orphan_escapes += 1
            return self._misc_step(state, confidence, None)

        if 退路 is not None and 预算还有:
            self._note_orphan(
                f"{state}|自愈",
                "停在「%s」，没有任何正在跑的引擎认得这一页——这一页有量过的退路，"
                "正在自己退回领地页" % state,
            )
            self._orphan_escapes += 1
            return self._escape(state, confidence, 退路)

        if 可自愈:
            话 = (
                "点了 %s 下也没能从「%s」走出去，先停下来"
                % (self._orphan_escapes, state)
            )
        else:
            话 = (
                "停在「%s」，没有任何正在跑的引擎认得这一页——这一页上没人量过"
                "坐标，宁可停下也不盲点" % state
            )
        self._note_orphan(f"{state}|暂停", 话)
        if self._controller is not None:
            self._controller.pause("pause_orphan_state")
        return None

    def _escape(
        self,
        state: str,
        confidence: float,
        action: str,
        *,
        reason: str = "没有引擎认领这一页，按它自己的退法退回领地页",
    ) -> ActionIntent:
        """孤儿页面上「照那一页自己登记的退法退一步」。

        与 `_back_arrow` 一样要记 `_handoff`：这一帧绕开了所有引擎，状态得由
        router 自己报，否则 `current_state` 会落到一台**从没看过这一页**的引擎
        上，意图与状态对不上、被判 `rejected_stale_intent` 扔掉，而且每帧重来
        一次——实机上就是整屏被拒、程序卡死。
        """
        self._handoff = (state, self._active.state_version)
        return ActionIntent(
            action=action,
            kind=ActionKind.CLICK,
            state=state,
            state_version=self._active.state_version,
            confidence=confidence,
            reason=reason,
        )

    def _note_orphan(self, 闩: str, 话: str) -> None:
        """同一段孤儿只说一次。

        每帧刷一行的话，人回来看到几千行同样的话，真正的线索被冲掉——与截图失败
        那条闩同一个理由。闩带着**说的是哪一句**：自愈那句说过之后，「点了 N 下
        还是出不去、先停下来」仍然要说得出来，它解释的正是接下来什么都不会发生。

        **一律走 WARNING**，不受「详细日志」开关影响：程序完全不动了这件事，正是
        出事时唯一的线索。
        """
        if self._orphan_noted == 闩:
            return
        self._orphan_noted = 闩
        logger.warning("%s", 话)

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
            invite_dialog, getattr(self, "_hero_detail", None),
            getattr(self, "_coop_ticket", None),
        )

    def _step_detour(
        self, state, confidence, lobby, cards, battle, recruit, *, mine, badge,
        shop=None, member_waiting=None, result=None, invite_dialog=None, arena=None,
    ) -> ActionIntent | None:
        """绕道途中。日常任务的页面交给它，路上那几页点返回箭头。"""
        if state in _DAILY_STATES or state == UNKNOWN_STATE:
            intent = self._daily.step(state, confidence, mine=mine, badge=badge, shop=shop, arena=arena,
                             planet=self._planet, relic=self._relic,
                             guild_tasks=self._guild_tasks,
                             guild_bargain=self._guild_bargain,
                             hit_dialog=getattr(self, "_hit_dialog", None))
            if self._daily.finished:
                self._end_detour()
            return intent
        if state in DETOUR_SEAM_STATES:
            return self._back_arrow(state, confidence)
        # 路上落到别的页面（首页、加载中……）：交回合作模式引擎，它认得首页并会
        # 自愈回主城。认不出的页面它会返回 None，由既有的宽限逻辑接住。
        #
        # **交接要记 `_handoff`**：绕道途中 `_active` 是日常引擎，不记的话意图带着
        # 合作模式引擎的标签、`current_state` 报的却是日常引擎那份，`rejected_stale_intent`
        # 每帧重来。实机 2026-10-14 18:03：好友矿场的「挖矿详情」被认成 `BOSS_CHEST`，
        # 「宝箱关闭空白区」被拒到人按暂停。
        intent = self._team_step(
            state, confidence, lobby, cards, battle, recruit, member_waiting, result,
            invite_dialog,
        )
        if intent is not None:
            self._handoff = (intent.state, intent.state_version)
            # 结果也要回填给它（`notify_result` 按这个认）。不回填的话它永远不知道
            # 自己点过了：实机 2026-10-16 00:29 竞技场选卡面板「刷新按钮」连点四下。
            self._team_detour_intent = (intent.action, intent.state, intent.state_version)
        return intent

    def _step_daily(self, state, confidence, *, mine, badge, shop=None, arena=None) -> ActionIntent | None:
        """只跑日常任务。做完一轮就等到点再开一轮——不然它会停死在主城。"""
        # 只跑日常任务（合作模式没在跑）时，收工后回首页停着等下一轮，领地页停久了不刷新。
        self._daily.park_when_finished = self._daily_only and not self._misc_only
        if self._daily.finished and self._detour_due():
            self._reset_budget()
            self._start_daily_round()
        return self._daily.step(state, confidence, mine=mine, badge=badge, shop=shop, arena=arena,
                             planet=self._planet, relic=self._relic,
                             guild_tasks=self._guild_tasks,
                             guild_bargain=self._guild_bargain,
                             hit_dialog=getattr(self, "_hit_dialog", None))

    def _step_misc(self, state, confidence, *, mine, badge, shop, reforge, hit_dialog=None, arena=None):
        """杂项任务当常驻，日常任务照旧按间隔绕道打断。"""
        if not self._daily_enabled:
            return self._misc_step(state, confidence, reforge, hit_dialog)
        self._sync_games()

        if self._detouring:
            if state in _DAILY_STATES or state == UNKNOWN_STATE:
                intent = self._daily.step(state, confidence, mine=mine, badge=badge, shop=shop, arena=arena,
                             planet=self._planet, relic=self._relic,
                             guild_tasks=self._guild_tasks,
                             guild_bargain=self._guild_bargain,
                             hit_dialog=getattr(self, "_hit_dialog", None))
                if self._daily.finished:
                    self._end_detour()
                    self._misc.resume()
                return intent
            # 路上落到洗炼那几页：交给杂项引擎，它 `leave()` 之后会自己往外退。
            return self._misc_step(state, confidence, reforge, hit_dialog)

        if self._detour_due() and self._misc.interruptible:
            # **只在可打断的那两个点上走**：自动洗炼跑到一半离开，可能扔掉一次
            # 已经花了材料洗出来的好属性。
            logger.info("该去看一眼日常任务了，先把洗炼放下（当前停在「%s」）", state)
            self._detouring = True
            self._start_daily_round()
            self._misc.leave()
        # **`hit_dialog` 一个分支都不能漏。** 这一句是主路径（日常任务开着、
        # 没在绕道、也不到点），先前漏了它，于是量出来的弹框按钮坐标到不了
        # 杂项引擎，永远退回登记坐标——而登记的是「一条特效」那一版的中心，
        # 三条时正好差半颗按钮，实机 2026-08-18 15:55 连点 9 下取消、弹框纹丝
        # 不动。**当时的修复只在关掉日常任务时才生效**，因为只有那条分支传了。
        return self._misc_step(state, confidence, reforge, hit_dialog)

    def _misc_step(self, state, confidence, reforge, hit_dialog=None):
        intent = self._misc.step(state, confidence, reforge=reforge, hit_dialog=hit_dialog)
        if intent is not None:
            # 与邀请那条一字不差：用意图**自己**的标签登记交接，不去问引擎再要
            # 一份——要相等才有意义，问出来的可能又是另一个。
            self._handoff = (intent.state, intent.state_version)
        return intent

    def _detour_due(self) -> bool:
        if self._today() != self._checked_day:
            return True
        if self._startup_round_pending:
            # 开机第一趟：不看时间也不看局数。两个计时器都从启动那一刻起算，按常规
            # 判定的话刚开机反而一定不去看矿，非要先打满一个间隔——正好和使用者要的
            # 「先把日常做完再开始打」相反。
            return True
        # 竞技场对战按它自己的间隔；日常任务总开关关着时只看它，免得白绕一趟什么都不做。
        if getattr(self._daily, "battle_due", lambda: False)():
            return True
        if not self._settings.enabled:
            return False
        if getattr(self._daily, "guild_tasks_due", lambda: False)():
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
        getattr(self._daily, "settle_guild_timers", lambda: None)()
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

    def _start_daily_round(self) -> None:
        # 记开始日期；昨天开始的任务今天结束时不能当成今天已检查完一轮。
        self._checked_day = self._today()
        self._daily.force_mine_visit = self._startup_round_pending
        self._daily.reset_round()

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
        if intent.reason == _STUCK_RESCUE_REASON:
            # router 自己换路的那两下：不计数，也不回填给任何引擎（它们没发过这一下）。
            return
        self._count_click(intent, outcome)
        if self._drum is not None and self._handoff_key(intent) == self._drum_intent:
            self._drum_intent = None
            self._drum.notify_result(intent, outcome)
            return
        if self._campaign is not None and self._handoff_key(intent) == self._campaign_intent:
            self._campaign_intent = None
            self._campaign.notify_result(intent, outcome)
            return
        if self._campaign is not None and self._campaign.active and (
            intent.action not in RELOGIN_ACTIONS
            and self._handoff_key(intent) != getattr(self, "_team_detour_intent", None)
        ):
            # 退出别的页面的那一下是 router 自己发的，不归任何引擎。
            return
        if (intent.action, intent.state, intent.state_version) == getattr(
            self, "_team_detour_intent", None
        ):
            # 绕道途中交回合作模式引擎的那一下（`_step_detour` 末尾）：按下面的归属分派
            # 会落空（绕道途中只认日常那几页），它就永远不知道点过了。
            self._team_detour_intent = None
            self._team.notify_result(intent, outcome)
            return
        孤儿 = intent.state != UNKNOWN_STATE and self._is_orphan(intent.state)
        if 孤儿 and intent.state in FINISH_IN_PLACE_STATES:
            # 那一下是合作模式引擎产出的（`_step_orphan` 交给它打完这一局）。只开
            # 日常时 `_detouring_now` 恒为真、而这几页不在日常那份名单里，按下面的
            # 归属分派会落空——合作模式引擎永远不知道宝箱点过了。
            self._team.notify_result(intent, outcome)
            return
        if 孤儿 and intent.action == ACTION_UNKNOWN_EDGE_BLANK:
            # router 自己发的保底，预算在发出那一刻就记过了。交给 `_active` 的话，
            # 它会记进自己那份「未知页边缘保底」预算（给 UNKNOWN 用的）。
            return
        if intent.action == ACTION_UNKNOWN_EDGE_BLANK:
            self._active.notify_result(intent, outcome)
            return
        if self._relogin is not None and intent.action in RELOGIN_ACTIONS:
            self._relogin.notify_result(intent, outcome)
            return
        if self._invite is not None and intent.action in _INVITE_ACTIONS:
            self._invite.notify_result(intent, outcome)
            return
        if (
            self._misc is not None
            and intent.state in _MISC_ONLY_STATES
            and self._is_orphan(intent.state)
        ):
            # 孤儿页面上的自愈是杂项引擎产出的，结果也只能回填给它——按当前归属
            # 分派的话，那一下会落到一台**从没看过这一页**的引擎名下。
            #
            # **只限杂项那四页。** 其余孤儿页面的退法是 router 自己按
            # `_ESCAPE_ACTIONS` 发出去的（`_escape`），预算在发出那一刻就记过了；
            # 交给杂项引擎的话，那一下会落到一台连这个页面都不认识的引擎名下。
            self._misc.notify_result(intent, outcome)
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


def _stuck_exit_action(state: str) -> str:
    """卡住时「退一步」点哪一下：这一页登记过退法就用它，否则左下返回箭头。

    国王页的左下角是底栏「商城」——盲点返回箭头会走进商城，所以有登记的一律优先。
    """
    return _ESCAPE_ACTIONS.get(state, ACTION_BACK_ARROW)


def _any_common(common) -> bool:
    """「通用」一节里有没有哪一样开着。整节可缺（老配置），缺了就是都不做。"""
    if common is None:
        return False
    return bool(
        common.planet_mine_sweep
        or common.relic_hunt_sweep
        or common.enhance_once
        or common.reforge_once
    )


def _any_guild(guild) -> bool:
    """工会任务那一节里有没有哪一样开着。整节可缺（老配置），缺了就是都不做。"""
    if guild is None:
        return False
    return bool(
        guild.claim_tasks or guild.donate or guild.bargain
        or getattr(guild, "maze_tasks", False) or getattr(guild, "maze_gift", False)
        or getattr(guild, "maze_explore", False)
    )

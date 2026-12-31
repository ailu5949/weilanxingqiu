# -*- coding: utf-8 -*-
"""主循环装配：把识别、决策、执行三层串成一次 tick，并负责全链路日志。

在本模块出现之前，各部件（`workflow.WorkflowStateTracker`、
`lobby_detector.TeamLobbyDetector`、`team_workflow.TeamWorkflowEngine`、
`actions.ActionExecutor`）都已完整实现且各有测试，但没有任何地方把它们
连起来——常驻程序截完图就暂停。本模块补上这一环。

一次 tick 的顺序（与 `tests/test_captain_recruit_flow.py` 的整合链路一致）::

    截图 → 页面状态 + 置信度 → （组队页才做）大厅快照
         → 引擎产生动作意图 → 执行器安全门控 → 回填执行结果

两条刻意的保守规则：

1. **未确认的状态不动作**：连续帧确认后的状态与本帧单帧识别结果不一致时，
   说明正处于页面切换过程中，本帧什么也不做（既不点击也不暂停）——此时
   「已确认状态」是上一页的，拿它去配本帧的置信度没有意义；
2. **暂停时不再识别**：运行状态不是 RUNNING 就直接跳过整个 tick，避免
   暂停期间仍在后台不断做模板匹配。

日志是本模块的一等职责。整套设计的核心是「宁可暂停不盲点」，若暂停而不
说明原因，使用者只能看到程序不动，无法区分「正常保护」（没票、队友没来）
与「识别坏了」（模板没匹配上）。因此这里把页面状态、动作意图、执行结果与
拒绝原因全部打到日志，`RuntimeController` 的每次暂停也会记录原因。
"""
from __future__ import annotations

from collections import deque
from datetime import datetime
from dataclasses import dataclass, replace
from pathlib import Path
import logging
import time

from PIL import Image

from wechat_helper.policy.spend_policy import (
    CAMPAIGN_OPENING_SUMMONS, SpendPacer, SpendSettings, carry_star,
)
from wechat_helper.actions import ActionExecutor, ActionIntent, ActionOutcome, ACTION_UNKNOWN_EDGE_BLANK
from wechat_helper.board_detector import SlotState, recover_occupied_slots, slot_region_for
from wechat_helper import pet_mode as pet
from wechat_helper.config import TeamMode
from wechat_helper.log_detail import detail
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.policy.battle_policy import (
    BOARD_SLOT_COUNT,
    BattleSnapshot,
    BoardUnlockFloor,
    ForcedMergeConfirmer,
    MergeDecision,
    MergeRules,
    decide_merge,
    pending_merge_keys,
)
from wechat_helper.policy.mine_policy import MineBadge
from wechat_helper.policy.team_policy import TeamLobbySnapshot
from wechat_helper.invite_dialog_detector import InviteDialogDetector
from wechat_helper.reforge_detector import detect_hit_dialog
from wechat_helper.arena_workflow import ARENA_BATTLE_STATES
from wechat_helper.result_detector import ResultDetector
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.vision import REFERENCE_CLIENT_SIZE
from wechat_helper.team_workflow import UPGRADE_STATES as _UPGRADE_STATES
from wechat_helper.team_workflow import UPGRADE_NO_REFRESH_STATE, UPGRADE_REFRESH_ANCHORS
from wechat_helper.team_workflow import ACTION_MERGE, ACTION_PICK_HERO, ACTION_TRANSFORM, ACTION_COPY_LOKI
from wechat_helper.transform_snapshots import TransformSnapshots
from wechat_helper.policy.loki_policy import CopyFeedback, pick_copy_pair
from wechat_helper.loki_detector import COPY_SOURCE_INDEX, COPY_SOURCE_MATCH_THRESHOLD, copy_source_region
from wechat_helper.battle_review import BattleReview
from wechat_helper.policy.transform_policy import (
    TransformSettings, maybe_pair_keys, pick_transform_slot,
)
from wechat_helper.policy.merge_feedback import MergeFeedback
from wechat_helper.team_workflow import ACTION_RETURN_TO_LOBBY
from wechat_helper.team_workflow import INVITE_DIALOG_STATES
from wechat_helper.stamina_detector import STAMINA_OVERLAY_STATES, STAMINA_STATES
from wechat_helper.ticket_detector import TICKET_STATES, TicketDetector
from wechat_helper.policy.ticket_policy import CaptainTicketGate
from wechat_helper.upgrade_detector import CARD_REGION_NAMES
from wechat_helper.anomaly_archive import (
    AnomalyArchive,
    HERO as ANOMALY_HERO,
    DIFFICULTY_PICKER as ANOMALY_DIFFICULTY_PICKER,
    LEAVE_TEAM_STUCK as ANOMALY_LEAVE_TEAM_STUCK,
    SKILL_CARD as ANOMALY_SKILL_CARD,
    STAR as ANOMALY_STAR,
    TOP_BAR_NUMBER as ANOMALY_TOP_BAR_NUMBER,
)
from wechat_helper.team_workflow import TeamWorkflowEngine

logger = logging.getLogger(__name__)

#: 需要组队大厅画面快照的页面状态；其余状态不必做这次模板匹配。
LOBBY_STATES = frozenset({"TEAM_LOBBY_EMPTY", "INVITE_DIALOG", "TEAM_READY"})

#: 需要跑招募频道识别的页面状态（队员路线）。
#:
#: 单列一份而不是在 `tick` 里写死状态名，理由与 `UPGRADE_STATES` 一样：曾经
#: `runner` 只认 `UPGRADE_SELECTION`，新增满星面板后引擎拿到的 `cards` 恒为
#: `None`，每次弹出就直接暂停，而引擎自己的单测全是绿的。
RECRUIT_STATES = frozenset({"RECRUIT_CHANNEL", "RECRUIT_DIFFICULTY_PICKER"})
#: 查「每天最多局数」的页面：都是这一局还没投入任何东西的地方（见 `_check_role_limits`）。
_ROLE_LIMIT_SEAM_STATES = frozenset({"HOME", "MAIN_CITY", "COOP_IDLE", "TEAM_LOBBY_EMPTY"}) | RECRUIT_STATES

#: 一局结束时的结算页——开启「记录战斗结果」后要留档的就是这一帧，
#: 同时也是需要量「返回」落点的那几页。
#:
#: 存结算页而不是战斗过程：一局只有一张，量可控，而且它正好是事后复盘
#: 「这局赢没赢、掉了什么」唯一有用的那一帧。
#:
#: 领了双倍奖励时终点是「已获得奖励」那一屏，它比结算页更全（双倍那一份也
#: 在里面）。**一局仍只存一张**：判据是「这一帧决定点返回了」，而领双倍时
#: 结算页产生的是「点双倍奖励」，走不到点返回那一步，两者天然互斥。
BATTLE_RESULT_STATES = {
    "VICTORY_RESULT": "胜利",
    "FAILURE_RESULT": "失败",
    "DOUBLE_REWARD_CLAIMED": "胜利",
}

#: 需要识别三张强化卡片的页面状态。
#:
#: **直接取自引擎**而不是在这里另写一份：曾经这里写死了 `"UPGRADE_SELECTION"`，
#: 引擎新增满星面板状态后两边就对不上了——引擎拿到的 `cards` 恒为 `None`，
#: 每次弹出满星面板都直接暂停，而两边各自的单测全是绿的。
UPGRADE_STATES = frozenset(_UPGRADE_STATES)

#: 需要识别棋盘格位与银币/费用的页面状态。
BATTLE_STATE = "BATTLE"

#: 需要认矿区底部那颗按钮的页面状态。
MINE_HOME_STATE = "MINE_HOME"

#: 兑换黄金罗盘那条支线的两页。要读钻石与价格，还要给出三个落点。
MINE_SHOP_STATES = frozenset({"MINE_EXCHANGE_SHOP", "MINE_ITEM_PURCHASE"})

#: 需要认队员等待页底部那颗大按钮的页面状态。彩虹层要在这里先点「准备」。
MEMBER_WAITING_STATE = "MEMBER_WAITING"

#: 合成日志的去重窗口：最近这么多条结论之内出现过，就不再重复记。
#:
#: 取 8 是拿实机日志量出来的——一局 737 条合成决策里其实只有 35 种不同结论，
#: 8 足以覆盖它们来回抖动的周期（737 → 53 行），又不至于大到把真正的变化也
#: 压掉（窗口滑过去之后同一条允许再记，否则跑久了日志会彻底静默）。
MERGE_LOG_WINDOW = 8

#: 这些页面一出现就说明已经不在战斗里，本局的棋盘记忆该清零了。
#:
#: **刻意不包含 `UNKNOWN`**：战斗内换页（弹强化面板、开宝箱）必然经过未知
#: 画面，照它清零等于每选一次技能就把本局的解锁进度忘光，下界形同虚设。
#: 也**刻意不包含 `BOSS_CHEST`/`VICTORY_RESULT`**——那两页仍属于本局。
OUT_OF_BATTLE_STATES = frozenset(
    {
        "HOME",
        "MAIN_CITY",
        "COOP_IDLE",
        "TEAM_LOBBY_EMPTY",
        "INVITE_DIALOG",
        "INVITE_DIALOG_FRIENDS",
        "TEAM_READY",
    }
)

#: 参考尺度。**定义在 `vision` 里**——识别器归一化取材截图、runner 缩放画面，
#: 两处必须是同一个数。不一致时不报错，只让匹配分数悄悄下滑（见 vision 的注释）。
#: 这里保留同名以免动到大量 `from wechat_helper.runner import REFERENCE_CLIENT_SIZE`。

#: 一格「占用却认不出身份」连着多少帧，就改按**布景**算（不计入场上英雄数与
#: 已解锁格数）。
#:
#: 未解锁的格子露出的是地图布景，而布景在某些关卡上骗得过占用判定：实机
#: 2026-08-18 彩虹2层队员侧，格 0 压着蓝色机关塔 + 白墙，整格饱和度 77.8~80.4
#: （低于 `board_detector.DEFAULT_SCENERY_SATURATION` 那道闸），上半格纹理 0.157
#: 又越过占用门槛，于是**每一帧**都被判成「有英雄」，`hero_count` 恒偏大 1。
#:
#: **这条判据刻意不看像素**：像素那条路已经证伪——整格饱和度均值／分位、亮度、
#: 「台座灰」占比、空台座模板（整格／上60%／四角）乃至穷举全部比对子区域，在
#: 363 个占用格与 222 个未解锁格上最好的间隔仍是 −0.337（重叠）。根因是布景
#: **每一层都不一样**（同一个格 0，8-17 那批截图 98.5、8-18 这批 78）。
#:
#: 取 10 帧（截图间隔 800~1600 毫秒 + 点击后等待，约 15~30 秒）：真英雄哪怕落地
#: 那一两帧被动画压住，站起来那一帧就会被认出并写进 `_slot_identities`，此后
#: 一直沿用；而布景是**一次都不会**被认出来的。
#:
#: **还有第二个条件：这一格在本局里没空过**（`_ever_free_slots`）。布景从看见
#: 这块棋盘的第一帧起就一直「占用」，不可能从空格变过来；召唤出来的英雄则一定
#: 经历过 空→占用 的跳变，而出生动画那几帧恰恰是认不出的。少了这一条，光靠
#: 帧数会误伤刚落地的英雄——实机 2026-08-18 10:40:05 那一帧的格 10（刚召唤出来
#: 的圣诞老人皮肤海王，身份分只有 0.26）就是这样一个例子。
#:
#: 误判的方向是安全的那一侧：少数一个占用格只会让「坐满」更难成立，而坐满正是
#: 僵局强制合成的触发条件。代价是**真有一个英雄缺模板时会被漏数**（4 星海王
#: 曾经就是这样，所以那张身份模板补上了）——漏数只是多召唤几个，而多数一个会
#: 让程序以为场面已经够厚。
SCENERY_UNIDENTIFIED_FRAMES = 10

#: 连着这么多帧读到空台座（或认出英雄），这一格就算**确实解锁过**。游戏里解锁过的
#: 格子不会再锁上，之后再读成「未解锁」只能是被东西挡住了（实机 2026-11-30：蓝色
#: 死亡骑士整格与水面一样鲜艳）。要连续几帧是怕特效盖着水面蹦出一帧假的空台座。
UNLOCK_CONFIRM_FRAMES = 3

#: 「本帧读到坐满、而下界说没满」连着这么多帧，就按僵局处理。
#:
#: **单帧的数字分不开两种成因**，实机各有一次：
#:
#:     2026-09-02  占用 10、本帧已解锁 10、下界 11 —— 真的坐满了
#:     2026-08-10  占用  7、本帧已解锁  7、下界 10 —— 其实没坐满（空台座被挡）
#:
#: 分得开的只有**时间**：遮挡是瞬时的（下一帧特效／动画就过去了），真僵局是
#: 永久的——坐满了召唤不进去，不合成格子就永远开不到 12，下一帧读到的还是
#: 同一盘。所以要求连着这么多帧都这样。与布景兜底连 10 帧、「拖不动」连 3 帧、
#: 降级当队员连 2 帧是同一条。
#:
#: 取 10：截图间隔 800~1600 毫秒加上点击后等待，10 帧约 15~30 秒——短到不至于
#: 让一局废在这儿，长到任何一次特效／出生动画都盖不住。
PERSISTENT_STUCK_FRAMES = 10

#: 表示「本次执行确实发送了输入或通过了全部门控」的结果。
_SUCCESS_OUTCOMES = frozenset({ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN})


def _build_engine(*, controller, config, slot_point, progress_by_role, stamina=None):
    """装出「那个引擎」——底下可能是一条流水线，也可能是两条。

    合作模式与日常任务共用同一个窗口、同一个主循环，由 `EngineRouter` 分派；
    runner 只认一套引擎接口，感觉不到底下有几条。

    **日常任务没开时 router 是透明的**（`step` 直接转发），所以这里不做分支——
    分支会长出「两种装配方式」，而那正是最容易漂移的东西。
    """
    from wechat_helper.daily_workflow import DailyTaskEngine
    from wechat_helper.engine_router import EngineRouter
    from wechat_helper.invite_workflow import InviteEngine
    from wechat_helper.relogin_workflow import ReloginEngine
    from wechat_helper.campaign_workflow import CampaignEngine
    from wechat_helper.drum_workflow import DrumRecruitEngine
    from wechat_helper.misc_workflow import MiscTaskEngine
    from wechat_helper.daily_progress import CombinedProgress, DailyProgress, role_progress_path

    # 召唤与强化的分段节奏。合作与主线各记各的局内状态，设置是同一份。
    campaign_role = config.campaign.scheme_role or config.active_role
    spend = SpendSettings(config.battle_pace.spend_star, config.battle_pace.spend_before,
                          config.battle_pace.spend_after)
    team = TeamWorkflowEngine(
        controller=controller,
        spend_pacer=SpendPacer(spend),
        min_confidence=config.min_state_confidence,
        team_mode=config.team_mode,
        claim_double_reward=config.claim_double_reward,
        ready_fill_only=config.battle_pace.ready_fill_only,
        invite_timeout_seconds=config.invite_timeout_seconds,
        chest_retry_seconds=(config.battle_pace.chest_wait_ms / 1000.0
                             if config.battle_pace.chest_wait_ms is not None else config.chest_retry_seconds),
        ready_max_seconds=(config.battle_pace.ready_max_ms / 1000.0
                           if config.battle_pace.ready_max_ms is not None else None),
        # 按**当前路线对应的角色**取技能表。这里原先写死读全局那份
        # `技能/技能选择优先级.txt`，于是配置里两个角色各自的技能优先级
        # 从来没生效过——校验照样通过、日志照样安静，实机用的是另一份表
        # （实测两者顺序完全不同）。技能表搬进用户设置.json 时一并修好。
        skill_priorities=config.roles[config.active_role].skill_priorities,
        # 难度层筛选只有队员做，所以这一项**恒取队员**，不跟着当前角色走。
        difficulty_layers=config.roles["队员"].difficulty_layers,
        # 坐骑技能的波次表同样**按当前路线对应的角色**取——与技能优先级同一条。
        # 取错角色的表不会报错，只会在「第几波放」上悄悄用错另一套打法。
        mount_plan=config.roles[config.active_role].mount_plan,
        mechanism_plan=config.roles[config.active_role].mechanism_plan,
        slot_point=slot_point,
        progress_by_role=progress_by_role,
        # 体力计数器。三条进副本的路共用**同一个**——各建各的会各估各的，
        # 而它的价值恰恰在于跨页、跨引擎地记住那一个读数。
        stamina=stamina,
        unknown_grace_seconds=config.unknown_grace_seconds,
        # 抢队节奏（队员在招募频道连点几下就歇、歇多久）。缺省时就是引擎里
        # 那两个常量，所以配置里没写这一节的人行为一字不变。
        join_attempts=config.join_pace.attempts,
        join_rest_seconds=config.join_pace.rest_seconds,
        difficulty_recheck_games=config.join_pace.difficulty_recheck_games,
        # 变身术是账号能力（有没有、每局几次）。没开或 0 次时传 0：引擎一下都不点。
        transforms_per_battle=(
            config.transform.per_battle if config.transform.enabled else 0
        ),
    )
    return EngineRouter(
        team_engine=team,
        daily_engine=DailyTaskEngine(
            controller=controller,
            settings=config.daily_tasks,
            min_confidence=config.min_state_confidence,
            unknown_grace_seconds=config.unknown_grace_seconds,
            # 当日已兑换的罗盘个数。**必须接上**：不接的话它恒为 0，同一天里
            # 重启程序会重新买满一轮配额。
            compass_progress=DailyProgress(
                config.daily_compass_file,
                limit=config.daily_tasks.mine.daily_buy_quantity,
                label="每日罗盘",
            ),
            # 竞技场对战：自己的开关、间隔，与当日钻石买票次数（跨天清零、跨重启记着——
            # 花的是钻石，与罗盘那份同一个理由）。
            arena=config.arena,
            arena_purchases=DailyProgress(
                Path(config.daily_compass_file).with_name("每日竞技券.json"),
                limit=config.arena.buy_tickets_per_day,
                label="每日竞技券",
            ),
            # 好友喂养：记「今天的友情萝卜已经用光过了」。**萝卜一天一回，所以这件事
            # 必须跨天清零**——记在引擎实例上的话（像 `_no_compass` 那样）程序跑过
            # 午夜就再也不喂了，而那条的理由恰恰是「罗盘不会自己长出来」。
            feed_progress=DailyProgress(
                Path(config.daily_compass_file).with_name("每日好友喂养.json"),
                limit=1,
                label="每日好友喂养",
            ),
            # 玩法大厅那两样，各自每天一次（跨天清零）。
            planet_progress=DailyProgress(
                Path(config.daily_compass_file).with_name("每日星球矿场.json"),
                limit=1,
                label="每日星球矿场",
            ),
            relic_progress=DailyProgress(
                Path(config.daily_compass_file).with_name("每日遗迹夺宝.json"),
                limit=1,
                label="每日遗迹夺宝",
            ),
            # 自动强化／自动洗炼各一次，同样按天记。
            enhance_progress=DailyProgress(
                Path(config.daily_compass_file).with_name("每日自动强化.json"),
                limit=1,
                label="每日自动强化",
            ),
            reforge_progress=DailyProgress(
                Path(config.daily_compass_file).with_name("每日自动洗炼.json"),
                limit=1,
                label="每日自动洗炼",
            ),
            # 公会领奖计数仅留作记录；领奖按间隔复查，捐献和砍价仍每天一次。
            guild_tasks_progress=DailyProgress(
                Path(config.daily_compass_file).with_name("每日公会任务.json"),
                limit=1, label="每日公会任务",
            ),
            guild_donate_progress=DailyProgress(
                Path(config.daily_compass_file).with_name("每日公会捐献.json"),
                limit=1, label="每日公会捐献",
            ),
            guild_bargain_progress=DailyProgress(
                Path(config.daily_compass_file).with_name("每日美人鱼砍价.json"),
                limit=1, label="每日美人鱼砍价",
            ),
        ),
        settings=config.daily_tasks,
        # **是「合作模式 → 启用」这一层，不是两个角色开关。** 拿角色开关代替它
        # 的话，「关掉整块只跑采矿」这个配置会静静地不生效——实机第一次跑就是
        # 这样：日志一切正常，程序在主城点了「合作模式入口」去打副本。
        coop_enabled=config.coop_enabled,
        # 路由器只用它数「打了几局」来触发日常绕道，两个角色的局数加起来算。
        daily_progress=CombinedProgress(*progress_by_role.values()),
        # 「有人邀请我打副本」那条支路。引擎恒接上，走不走由下面两个开关决定——
        # 条件性装配会长出「两种装配方式」，而那正是最容易漂移的东西。
        invite_engine=InviteEngine(
            # 接邀请就是以队员身份开打，局数记在队员名下、也受队员局数管。
            daily_progress=progress_by_role[TeamMode.MEMBER_JOIN],
            stamina=stamina,
            # **复用队员那份难度层名单**（使用者拍板）：接邀请就是以队员身份开打，
            # 另配一份的话两份不一致时没有任何提示。漏接这一项的表现是「筛选配了
            # 没反应」——照样接任意层，而日志与校验都安静。
            wanted_layers=config.roles["队员"].difficulty_layers,
        ),
        accept_battle_invite=config.accept_battle_invite,
        # 队长优先：「当队长」开着时完全不看邀请，由使用者拍板。
        play_as_captain=config.play_as_captain,
        # 杂项任务（图腾洗炼）引擎。**恒接上，走不走由 `misc_active` 决定**——
        # 条件性装配会长出「两种装配方式」，而那正是最容易漂移的东西（同邀请
        # 引擎那条注释）。
        relogin_engine=ReloginEngine(
            controller=controller, settings=config.relogin,
        ),
        # 主线历史关卡。选卡优先级与合成规则缺省取合作模式正在用的那一份
        # （使用者 2026-12-24），「历史关卡 → 使用方案」可指定队长或队员的。
        campaign_engine=CampaignEngine(
            controller=controller,
            settings=config.campaign,
            daily_progress=DailyProgress(
                role_progress_path(config.daily_progress_file, "主线"),
                limit=0, label="主线局数",
            ),
            skill_priorities=config.roles[campaign_role].skill_priorities,
            merge_rules=config.roles[campaign_role].merge_rules,
            transform=config.transform,
            spend_pacer=SpendPacer(replace(spend, opening_summons=CAMPAIGN_OPENING_SUMMONS)),
            # 主线的双倍是看视频那颗，只有广告会员点了能直接领。
            ad_member=config.daily_tasks.guild.ad_member,
            unknown_grace_seconds=config.unknown_grace_seconds,
        ),
        drum_engine=DrumRecruitEngine(
            enabled=config.misc_tasks.drum_active,
            min_confidence=config.min_state_confidence,
        ),
        misc_engine=MiscTaskEngine(
            controller=controller,
            settings=config.misc_tasks,
            min_confidence=config.min_state_confidence,
        ),
        misc_active=config.misc_tasks.active,
        # **必须接上。** router 只有一处用得到它：落到「认得出、却没有任何正在跑
        # 的引擎管」的页面时暂停（`pause_orphan_state`）。不接的话那种页面只记
        # 一条日志、程序继续静默卡死，而这一整条修的就是那件事。
        controller=controller,
    )


@dataclass(frozen=True)
class TickReport:
    """一次 tick 的结果，供调用方记录与测试断言。"""

    state: str
    confidence: float
    intent: ActionIntent | None = None
    outcome: ActionOutcome | None = None
    lobby: TeamLobbySnapshot | None = None
    #: 本帧未产生动作时的说明（例如状态尚未确认、页面超出当前实现范围）。
    note: str = ""
    #: 仅合作战斗填写；竞技场共用选卡面板时不启用合作等待覆盖。
    pace_state: str | None = None


def _build_mechanism_detector():
    from wechat_helper.mechanism import MechanismDetector

    return MechanismDetector.build()


class AutomationRunner:
    """把识别 → 决策 → 执行串起来的主循环单步执行器。"""

    def __init__(
        self,
        *,
        controller: RuntimeController,
        tracker,
        detector,
        engine: TeamWorkflowEngine,
        recruit_detector=None,
        invite_detector=None,
        member_waiting_detector=None,
        result_detector=None,
        invite_dialog_detector=None,
        stamina_detector=None,
        stamina=None,
        mine_detector=None,
        hire_reader=None,
        badge_detector=None,
        shop_detector=None,
        executor: ActionExecutor,
        card_detector=None,
        board_detector=None,
        resource_detector=None,
        hero_detector=None,
        star_detector=None,
        mount_detector=None,
        mechanism_detector=None,
        wave_reader=None,
        point_source=None,
        unknown_capture_dir=None,
        invite_capture_dir=None,
        anomaly_archive=None,
        transform_shots=None,
        ticket_detector=None,
        reforge_detector=None,
        transform_detector=None,
        arena_detector=None,
        play_hall_detector=None,
        guild_detector=None,
        battle_ready_detector=None,
        coop_ticket_detector=None,
        campaign_detector=None,
        drum_detector=None,
        transform=None,
        role_settings=None,
        can_demote_to_member: bool = False,
        play_as_captain: bool = False,
        max_unknown_captures: int = 20,
        lobby_states: frozenset[str] = LOBBY_STATES,
        recruit_states: frozenset[str] = RECRUIT_STATES,
        battle_result_dir=None,
        now=None,
        merge_rules: MergeRules | None = None,
        play_kits=None,
    ) -> None:
        #: `{是不是保卫宠物: pet_mode.PlayKit}`；没开「先打保卫宠物」时为 None。
        self._play_kits = play_kits
        self._pet_mode = False
        #: 「宠物币打满」已经连着读到几帧。判错会让今天再也不打保卫宠物，所以要两帧。
        self._coins_full_streak = 0
        self._controller = controller
        #: 主线历史关卡的棋盘、红点、关卡号读数。
        self._campaign_detector = campaign_detector
        self._drum_detector = drum_detector
        self._tracker = tracker
        self._detector = detector
        self._recruit_detector = recruit_detector
        #: 邀请挂件与「战斗邀请」弹框的识别器。缺省为 None = 没接这个功能。
        self._invite_detector = invite_detector
        #: 队员等待页底部那颗大按钮的识别器（准备 / 取消准备 / 等待队长）。
        #: 缺省为 None——直接构造 runner 的测试大多与队员路线无关。
        self._member_waiting_detector = member_waiting_detector
        #: 结算页底部那一条（双倍奖励在不在、「返回」在哪）。两种版式的按钮
        #: 位置不同，固定坐标点不中，见 `result_detector`。
        self._result_detector = result_detector
        #: 顶栏那个鸡腿数字的识别器与跨页计数器。**两个都接上才生效**
        #: ——只接一个的表现是「读了不用」或「用了没数」，两种都安静。
        self._stamina_detector = stamina_detector
        self._stamina = stamina
        #: 组队邀请窗（推荐／好友两个页签、指定好友那一行）。
        self._invite_dialog_detector = invite_dialog_detector
        #: 日常任务·矿鼠之家的两个识别器。缺省为 None——直接构造 runner 的测试
        #: 大多与采矿无关，强求它们提供只会让每个测试都多背两行样板。
        self._mine_detector = mine_detector
        self._hire_reader = hire_reader
        self._badge_detector = badge_detector
        #: 兑换商店两页的识别器（钻石、价格、落点）。
        self._shop_detector = shop_detector
        self._card_detector = card_detector
        self._board_detector = board_detector
        self._resource_detector = resource_detector
        self._hero_detector = hero_detector
        self._star_detector = star_detector
        #: 坐骑技能图标与波次。两者要成对提供——只有图标没有波次的话
        #: 永远放不出去（读不出波次一律不放），那是个安静的半残状态。
        self._mount_detector = mount_detector
        self._mechanism_detector = mechanism_detector
        self._wave_reader = wave_reader
        #: 合成的全部配置规则，直接来自 `RuntimeConfig.merge_rules`。
        #: 与「当前局面」（在场几个、开了几格）分开：前者来自配置，后者来自
        #: 识别层，混在一起传只会让参数表越堆越长、也分不清该由谁提供。
        self._merge_rules = merge_rules if merge_rules is not None else MergeRules()
        #: 用户设置「变身术」（账号能力：有没有、每局几次、能变几星）。缺省 = 原来的行为。
        self._transform = transform if transform is not None else TransformSettings()
        self._engine = engine
        self._executor = executor
        self._lobby_states = lobby_states
        self._recruit_states = recruit_states
        #: 战斗结果留档目录；``None`` 表示不记录（默认）。
        self._battle_result_dir = Path(battle_result_dir) if battle_result_dir else None
        #: 取当前日期用，注入是为了让测试不依赖今天是几号。
        self._now = now if now is not None else datetime.now
        #: 上一帧的已确认状态，用来只在**进入**结算页那一次留档。
        #: 这一局的结算页留档存过了没有。离开结算页时清掉。
        self._recorded_this_result = False
        self._battle_review = BattleReview() if self._battle_result_dir is not None else None
        self._review_cards: list = []
        self._last_merge_reason = ""
        #: 逐格记住已经认出来的「英雄 + 星级」，用来扛过攻击动画。
        #:
        #: 战斗里英雄一直在攻击，任意一帧都有若干格在动画中，识别分数被压到
        #: 阈值以下。而合成要求**同一帧**认出配对的两格——实机上 40 秒一次都没
        #: 撞上。认出来一次就记住，之后那一格认不出时沿用；格子状态一变（空了、
        #: 锁了）或本程序合掉了它，记忆立刻作废。
        self._slot_identities: dict[int, tuple[str, int | None]] = {}
        #: 身份滑窗与整格结果冲突时，连续两帧高置信度证据才能纠正身份。
        self._joint_observations: dict[int, tuple[str, int, int]] = {}
        #: 每一格「占用却给不出任何身份」已经连着多少帧。满
        #: `SCENERY_UNIDENTIFIED_FRAMES` 就改按布景算，见那个常量的说明。
        #: 与 `_slot_identities` 同生命周期：每局清一次。
        self._unidentified_streak: dict[int, int] = {}
        #: 本局已经判成布景的格位。只用来**少数几个**，不产生任何动作。
        self._scenery_slots: set[int] = set()
        #: 本局里**空过或锁过**的格位。布景从看见这块棋盘的第一帧起就一直
        #: 「占用」，不可能从空格变过来；而召唤出来的英雄一定经历过这个跳变，
        #: 出生动画那几帧认不出是常态。有了这一条，那几帧永远不会被当成布景。
        self._ever_free_slots: set[int] = set()
        #: 本局确认解锁过的格与两条连续帧计数，见 `UNLOCK_CONFIRM_FRAMES`。
        self._confirmed_unlocked: set[int] = set()
        self._empty_streak: dict[int, int] = {}
        self._known_streak: dict[int, int] = {}
        #: 最近一次决定要合的那一对格位（意图本身不携带格位下标）。
        self._last_merge_pair: tuple[int, int] | None = None
        self._merge_feedback = MergeFeedback()
        self._copy_feedback = CopyFeedback()
        self._last_copy_pair: tuple[int, int] | None = None
        self._last_logged_state: str | None = None
        self._last_logged_intent: tuple[str, str] | None = None
        #: 上一次输出过的合成决策说明，用于避免同一局面每帧刷屏。
        #: 最近记过的若干条合成结论。**不是只跟上一条比**：局面会在两三种结论
        #: 之间来回抖（实测「没有可合的一对」在相邻去重后仍上榜 67 次），相邻
        #: 去重挡不住交替出现。
        self._merge_log_window: deque[str] = deque(maxlen=MERGE_LOG_WINDOW)
        #: 本局的棋盘记忆：已解锁格数的单调下界，以及僵局的连续帧确认。
        #: 都是**每局**状态，离开战斗时清零（见 `OUT_OF_BATTLE_STATES`）。
        self._unlock_floor = BoardUnlockFloor()
        #: 「本帧读到坐满、而下界说没满」已经连着几帧。见 `PERSISTENT_STUCK_FRAMES`。
        self._stuck_streak = 0
        self._stuck_evidence: dict[int, tuple[str, int | None]] = {}
        self._stuck_empty_frames: dict[int, int] = {}
        self._forced_confirmer = ForcedMergeConfirmer()
        #: 「客户区尺寸 -> 动作名到点击坐标」的换算器，由装配层提供。
        self._point_source = point_source
        self._client_size: tuple[int, int] | None = None
        #: 认不出页面而暂停时，把现场画面存到这里；为 None 则不存。
        self._unknown_capture_dir: Path | None = unknown_capture_dir
        #: 「战斗邀请」弹框的素材目录。`None` = 不攒。
        #:
        #: **有明确终点的临时功能**：邀请弹框里每行的层数是第三套数字（浅底棕字），
        #: 现成的两套字模都认不出它（实测「1」最像「7」0.345、「3」最像「9」-0.048），
        #: 要单独做一套 0~9。而素材没法像难度弹框那样滚一遍拍齐——邀请弹框只显示
        #: **别人恰好邀请你去的那些层**，只能挂机时顺手攒。攒齐之后这一段就可以拆掉。
        self._invite_capture_dir: Path | None = invite_capture_dir
        #: 这一次弹框已经存过了没有。弹框会停留好几帧，按帧存就是几十张一样的图。
        self._captured_this_invite = False
        self._max_unknown_captures = max_unknown_captures
        #: 识别异常的现场留档（`anomaly_archive.AnomalyArchive`）。`None` = 不留。
        #:
        #: 它存在的理由是一次查不下去的排查：日志说得出「认不出」，说不出「当时
        #: 看见的是什么」，而后者才是唯一能分辨病因的东西（2026-08-10 14:32 的
        #: 「风如刀刃」——模板库里有、留一法也认得出，剩下的可能全都要看那一帧）。
        self._archive = anomaly_archive
        #: 变身现场留图（`transform_snapshots.TransformSnapshots`）。`None` = 不留。
        self._transform_shots = transform_shots
        #: 上一帧是不是已经在战斗外。**边沿触发**用，别每帧重置名额。
        #:
        #: 「一局」的边界取「回到大厅／主城那一下」，不取「进入 BATTLE 那一下」
        #: ——一局之内 `BATTLE ↔ 强化选卡 ↔ 宝箱` 来回走，按后者算会一局重置十几
        #: 次，节流形同虚设（开局体力记账刚栽在同一个坑里，见 `stamina_spent`）。
        self._archive_outside_battle = False
        #: 顶栏那个「29/30」左边的数（合作券／队长票）。**三样要一起接上**：
        #: 识别器、两个角色的设置、能不能降级——只接一部分的表现是「读了不用」
        #: 或「换了路线没换打法」，两种都安静。
        self._ticket_detector = ticket_detector
        #: 洗炼页的识别器（`reforge_detector.ReforgeDetector`）。缺省为 None——
        #: 直接构造 runner 的测试大多与杂项任务无关。**只能在洗炼页调用**：
        #: 这是纯颜色判据，非洗炼页会给出确信的错答（见该模块 docstring）。
        self._reforge_detector = reforge_detector
        #: 竞技场对战那几页上的读数（`arena_detector.ArenaDetector`）。缺省为 None。
        self._arena_detector = arena_detector
        #: 玩法大厅两条支线的读数（`play_hall_detector.PlayHallDetector`）。
        #: **只在对应那一页上算**——两处都是颜色／模板判据，换一页就会给出确信的错答。
        self._play_hall_detector = play_hall_detector
        #: 公会那几页的读数（`guild_detector.GuildDetector`）。同样**只在对应页上算**。
        self._guild_detector = guild_detector
        #: 战斗页顶部那颗「准备完成」（`battle_ready_detector`）。只在战斗页上算。
        self._battle_ready_detector = battle_ready_detector
        #: 合作待机页左上角「可领取」的红点（`coop_ticket_detector`）。**只在待机页上算**
        #: ——颜色判据，换一页就会给出确信的错答。没接就不给引擎传 `coop_ticket`，
        #: 引擎那边于是一次都不领，行为与从前逐字相同。
        self._coop_ticket_detector = coop_ticket_detector
        #: 英雄详情页上的「变身术」按钮。没接就不给引擎传 `hero_detail`。
        self._transform_detector = transform_detector
        #: 最近一帧逐格识别的结果（`_find_merge_pair` 那一步），给变身术挑格子用。
        self._last_slots: list = []
        #: 最近一帧该变身的格，以及真的点下去的那一格——变身成功后要清掉它的身份
        #: 记忆，否则记忆会一直说那里还是原来那个 3 星（与合成后清两格同一条）。
        self._last_transform_slot: int | None = None
        self._transform_target: int | None = None
        #: 角色 -> 那个角色的整套设置（`config.roles`）。换角色时从这里取。
        self._role_settings = dict(role_settings or {})
        #: 配置里开着「当队员」吗——没开就无处可降，只能就地停手。
        self._can_demote_to_member = can_demote_to_member
        self._play_as_captain = play_as_captain
        #: 队长局数用完而降成队员（跨天队长局数清零后可以自己转回来；合作券不够
        #: 那条降级才是本次运行内不可逆的，两者分开记）。
        self._limit_demoted = False
        self._ticket_gate = CaptainTicketGate() if ticket_detector is not None else None
        #: 已经降过一次就别再降（`apply_role` 会 `reset_session`，反复调用等于
        #: 每帧把会话清一遍，招募的幂等标记全部作废）。
        self._role_switched = False
        if self._play_kits:
            self._apply_play(True)

    @classmethod
    def build(cls, controller: RuntimeController, *, regions=None, runtime_config=None):
        """按默认配置组装生产环境用的主循环。

        点击点由 `config/regions.json` 的区域中心换算得到——动作名与区域名
        一一对应（见 `tests/test_captain_recruit_flow.py` 的一致性校验）。
        禁止点击的动作不会进入点击点表，由 `ActionExecutor` 在构造时把关。
        """
        from wechat_helper.config import (
            TeamMode,
            load_regions_config,
            load_runtime_config,
        )
        from wechat_helper.daily_progress import DailyProgress, role_progress_path
        from wechat_helper.lobby_detector import TeamLobbyDetector
        from wechat_helper.recruit_detector import RecruitDetector
        from wechat_helper.upgrade_detector import UpgradeCardDetector
        from wechat_helper.workflow import WorkflowStateTracker
        from wechat_helper.actions import resolve_forbidden_actions
        from wechat_helper.invite_workflow import ACTION_CLOSE_BATTLE_INVITE
        from wechat_helper.team_workflow import (
            ACTION_BATTLE_READY,
            ACTION_BULK_INVITE,
            ACTION_CLOSE_INVITE_DIALOG,
            # 队长的另外三种招募方式。**只有这三个是固定坐标**——「邀请指定
            # 好友」与「好友列表拖动」的坐标由视觉层现场给（CLICK_AT/DRAG），
            # 与招募频道那个「加入」同一条。
            ACTION_OPEN_FRIENDS_TAB,
            ACTION_GUILD_RECRUIT,
            ACTION_INVITE_FRIENDS,
            # 队友进来了却迟迟不准备时把他请离。彩虹层要队员先点「准备」，
            # 等不到就重新招一个。
            ACTION_KICK_TEAMMATE,
            ACTION_ENTER_COOP_MODE,
            ACTION_PICK_COOP_MODE,
            ACTION_DISMISS_SINGLE_CARD,
            ACTION_CONFIRM_RECONNECT,
            ACTION_CLOSE_HERO_DETAIL,
            ACTION_CLAIM_COOP_TICKET,
            ACTION_CLOSE_COOP_TICKET_REWARD,
            ACTION_CLOSE_PET_BUFF,
            ACTION_SELECT_COOP_TAB,
            ACTION_PICK_PET_MODE,
            ACTION_SELECT_PET_TAB,
            ACTION_OPEN_INVITE_LIST,
            ACTION_CLAIM_DOUBLE_REWARD,
            ACTION_CONFIRM_DOUBLE_REWARD,
            ACTION_CANCEL_WEEKLY_CARD,
            ACTION_CLOSE_CHEST,
            ACTION_PUBLISH_RECRUIT,
            ACTION_OPEN_UPGRADE,
            ACTION_REFRESH_UPGRADE,
            ACTION_SUMMON,
            ACTION_SUMMON_FAST,
            ACTION_UPGRADE_CARDS,
            ACTION_RETURN_TO_LOBBY,
            ACTION_RETURN_TO_TERRITORY,
            ACTION_START_BATTLE,
            ACTION_START_CHALLENGE,
            ACTION_OPEN_CHAT,
            ACTION_SWITCH_TO_RECRUIT_TAB,
            ACTION_OPEN_DIFFICULTY_PICKER,
            ACTION_CLOSE_DIFFICULTY_PICKER,
            ACTION_LEAVE_TEAM,
        )
        from wechat_helper.daily_workflow import (
            ACTION_BACK_ARROW,
            ACTION_CLAIM_ARENA_COIN,
            ACTION_CLAIM_IDLE_REWARD,
            ACTION_CLOSE_ARENA_REWARD,
            ACTION_CLOSE_IDLE_REWARD,
            ACTION_CLOSE_MODE_SELECT,
            ACTION_CLOSE_PURCHASE_REWARD,
            ACTION_UNKNOWN_EDGE_BLANK,
            ACTION_CONFIRM_HIRE,
            ACTION_PICK_SILVER,
            ACTION_PICK_GOLD,
            ACTION_CLOSE_HIRE_DIALOG,
            ACTION_CLOSE_MINE_DETAIL,
            ACTION_CLOSE_MINE_DETAIL_CROSS,
            ACTION_ENTER_ARENA,
            ACTION_PICK_ARENA_MODE,
            ACTION_ENTER_IDLE_REWARD,
            ACTION_ENTER_MINE,
            ACTION_OPEN_MINE_SHOP,
        )
        from wechat_helper.relogin_workflow import RELOGIN_ACTIONS
        from wechat_helper.mine_detector import (
            MainCityBadgeDetector,
            MineDetector,
            MineHireDialogReader,
            MineShopDetector,
        )
        from wechat_helper.misc_workflow import (
            ACTION_CANCEL_HIT,
            ACTION_CONFIRM_HIT,
            ACTION_ENTER_KING,
            ACTION_OPEN_EQUIP_ENHANCE,
            ACTION_OPEN_REFORGE_TAB,
        )
        from wechat_helper.reforge_detector import ReforgeDetector
        from wechat_helper.transform_detector import TransformButtonDetector
        from wechat_helper.arena_detector import ArenaDetector
        from wechat_helper.campaign_board import CampaignDetector
        from wechat_helper.campaign_workflow import CAMPAIGN_ACTIONS
        from wechat_helper.drum_detector import DrumDetector
        from wechat_helper.drum_workflow import DRUM_ACTIONS
        from wechat_helper.play_hall_detector import PlayHallDetector
        from wechat_helper.guild_detector import GuildDetector
        from wechat_helper.battle_ready_detector import BattleReadyDetector
        from wechat_helper.coop_ticket_detector import CoopTicketDetector
        from wechat_helper import arena_workflow as _arena
        from wechat_helper import friend_feed_workflow as _feed
        from wechat_helper import play_hall_workflow as _hall
        from wechat_helper import gear_daily_workflow as _gear
        from wechat_helper import guild_workflow as _guild
        from wechat_helper.member_detector import MemberWaitingDetector
        from wechat_helper.invite_detector import InviteDetector
        from wechat_helper.invite_layer_reader import InviteLayerReader
        from wechat_helper.board_detector import BoardDetector
        from wechat_helper.hero_detector import HeroDetector
        from wechat_helper.resource_detector import ResourceDetector
        from wechat_helper.mount_detector import MountSkillDetector, WaveReader
        from wechat_helper.star_detector import StarDetector
        from wechat_helper.window import drag_client_point

        from wechat_helper.policy.stamina_policy import StaminaTracker
        from wechat_helper.stamina_detector import StaminaDetector

        config = runtime_config if runtime_config is not None else load_runtime_config()
        regions = regions if regions is not None else load_regions_config()
        # **一个计数器，三条路共用**：各建各的会各估各的，而它的价值恰恰在于
        # 跨页、跨引擎地记住那唯一一次读数（招募频道、战斗页、结算页都没有顶栏）。
        stamina = StaminaTracker(clock=time.monotonic)
        width, height = config.client_size

        clickable = (
            ACTION_RETURN_TO_TERRITORY,
            ACTION_ENTER_COOP_MODE,
            # 游戏 2026-09 更新后领地页两个入口都先弹「模式选择」框：点左侧那张卡
            # 才进原来的页面，点空白处关掉。三个都是固定坐标。
            ACTION_PICK_COOP_MODE,
            ACTION_PICK_ARENA_MODE,
            ACTION_CLOSE_MODE_SELECT,
            # 战斗中弹出的单卡浮窗，点一下才消失。
            ACTION_DISMISS_SINGLE_CARD,
            ACTION_CONFIRM_RECONNECT,
            # 英雄详情面板（变身术），不变的时候点两块棋盘中间的空地关掉。
            ACTION_CLOSE_HERO_DETAIL,
            # 未知页保底：点顶部边缘空白（登记坐标，漏登记就是每帧 rejected_unregistered_action）。
            ACTION_UNKNOWN_EDGE_BLANK,
            # 合作待机页顺手领门票：点左上角「可领取」，再点空白处关掉「恭喜获得」。
            ACTION_CLAIM_COOP_TICKET,
            ACTION_CLOSE_COOP_TICKET_REWARD,
            ACTION_CLOSE_PET_BUFF,
            # 招募频道底部新多出来的「合作模式 / 保卫宠物」切换条。
            ACTION_SELECT_COOP_TAB,
            # 保卫宠物玩法：模式选择框右侧卡片、招募频道中间页签。大厅那几颗按钮
            # 沿用合作的动作名，坐标由 `pet_mode.pet_regions` 换掉。
            ACTION_PICK_PET_MODE,
            ACTION_SELECT_PET_TAB,
            ACTION_START_CHALLENGE,
            ACTION_OPEN_INVITE_LIST,
            ACTION_PUBLISH_RECRUIT,
            ACTION_BULK_INVITE,
            ACTION_OPEN_FRIENDS_TAB,
            ACTION_GUILD_RECRUIT,
            ACTION_INVITE_FRIENDS,
            ACTION_KICK_TEAMMATE,
            ACTION_CLOSE_INVITE_DIALOG,
            # 邀请引擎关它时用视觉层给的坐标；router 代点退路时查的是这一份。
            ACTION_CLOSE_BATTLE_INVITE,
            ACTION_START_BATTLE,
            ACTION_CLOSE_CHEST,
            ACTION_RETURN_TO_LOBBY,
            ACTION_CLAIM_DOUBLE_REWARD,
            # 领双倍是三页：结算页点双倍 → 确认框点确认 → 奖励页点返回。
            ACTION_CONFIRM_DOUBLE_REWARD,
            # 没周卡时弹的提示框，只点「取消」。
            ACTION_CANCEL_WEEKLY_CARD,
            ACTION_REFRESH_UPGRADE,
            ACTION_SUMMON,
            ACTION_SUMMON_FAST,
            ACTION_OPEN_UPGRADE,
            *ACTION_UPGRADE_CARDS,
            # 队员路线。这份清单是手工维护的，漏一个的表现是实机上每帧
            # `rejected_unregistered_action` 刷屏——
            # `tests/test_captain_recruit_flow.py::EveryFixedPointActionIsRegisteredTests`
            # 会从 `ACTION_*` 常量反查过来，忘了登记就在那里红。
            ACTION_OPEN_CHAT,
            ACTION_SWITCH_TO_RECRUIT_TAB,
            ACTION_OPEN_DIFFICULTY_PICKER,
            ACTION_CLOSE_DIFFICULTY_PICKER,
            ACTION_LEAVE_TEAM,
            # 日常任务·矿鼠之家。「一键收矿」「一键雇佣」以及兑换商店里那三下
            # **不在这里**——它们的坐标由视觉层现场给（`CLICK_AT`），与招募频道
            # 那个「加入」同一条路。只有这四个是固定坐标。
            ACTION_ENTER_MINE,
            ACTION_OPEN_MINE_SHOP,
            ACTION_CLOSE_PURCHASE_REWARD,
            ACTION_CONFIRM_HIRE,
            ACTION_PICK_SILVER,
            ACTION_PICK_GOLD,
            ACTION_CLOSE_HIRE_DIALOG,
            # 被顶号之后重新登录：三个都是固定坐标（进入游戏的图案会变，位置不变）。
            *RELOGIN_ACTIONS,
            ACTION_CLOSE_MINE_DETAIL,
            ACTION_CLOSE_MINE_DETAIL_CROSS,
            ACTION_BACK_ARROW,
            # 日常任务顺手领的那两样。它们全是固定坐标——这两条支线上没有任何
            # 识别，页面认出来之后点的位置是死的。
            #
            # 「领地按钮」不在这里：它就是 `ACTION_RETURN_TO_TERRITORY`（同一个
            # 字符串、同一颗按钮），上面已经登记过一次。
            ACTION_ENTER_ARENA,
            ACTION_CLAIM_ARENA_COIN,
            ACTION_CLOSE_ARENA_REWARD,
            ACTION_ENTER_IDLE_REWARD,
            ACTION_CLAIM_IDLE_REWARD,
            ACTION_CLOSE_IDLE_REWARD,
            # 杂项任务·图腾洗炼。只有这四个是固定坐标——切部位、勾选、洗炼、
            # 替换四下的坐标由视觉层现场给（CLICK_AT），与矿区「一键收矿」
            # 同一条路。
            #
            # 「左下返回箭头」不在这里：它就是 `ACTION_BACK_ARROW`（同一个
            # 字符串、同一颗按钮），上面日常任务那一段已经登记过一次。
            # 「领地按钮」同理，对应 `ACTION_NAV_TERRITORY`，也已登记过。
            #
            # `ACTION_OPEN_EQUIP_ENHANCE`（"国王视图强化按钮"）原先叫「强化
            # 按钮」，与 `team_workflow.ACTION_OPEN_UPGRADE`（战斗页强化选卡
            # 面板）撞了同一个字符串——`_click_points` 按字符串扁平存放，
            # 撞名会让两个不同页面的按钮共用同一组坐标。已改名消除撞车，见
            # `misc_workflow.py` 里那条常量上的注释与
            # `tests/test_captain_recruit_flow.py::ActionStringCollisionTests`。
            ACTION_ENTER_KING,
            ACTION_OPEN_EQUIP_ENHANCE,
            ACTION_OPEN_REFORGE_TAB,
            ACTION_CANCEL_HIT,
            ACTION_CONFIRM_HIT,
            # 竞技场对战。全是固定坐标，只有胜利页「返回」由视觉层现找（CLICK_AT），
            # 找不到时点「…登记位置」那一个。「投降」与买票框里的「本次登录不再提醒」
            # **刻意不在任何地方登记**，物理上点不到。选对手页的返回箭头就是
            # `ACTION_BACK_ARROW`，上面已经登记过。
            _arena.ACTION_OPEN_TICKETS,
            *_arena.ACTION_CLAIM_TICKET,
            _arena.ACTION_BUY_TICKET,
            _arena.ACTION_CLOSE_TICKETS,
            _arena.ACTION_BUY_CONFIRM,
            _arena.ACTION_BUY_CANCEL,
            _arena.ACTION_REWARD_BLANK,
            _arena.ACTION_START_MATCH,
            _arena.ACTION_REFRESH,
            *_arena.ACTION_QUICK,
            *_arena.ACTION_OPPONENT.values(),
            _arena.ACTION_QUICK_CONFIRM,
            _arena.ACTION_CONFIRM_FIGHT,
            _arena.ACTION_CONFIRM_CANCEL,
            _arena.ACTION_SUMMON,
            _arena.ACTION_UPGRADE,
            _arena.ACTION_VICTORY_RETURN_FALLBACK,
            _arena.ACTION_DEFEAT_BLANK,
            # 好友喂养。全是固定坐标：好友列表的行距是死的，而「认出第几行是谁」
            # 要好友名字模板（因人而异，做不成公共库）。
            _feed.ACTION_OPEN_FRIEND_LIST,
            *_feed.ACTION_FEED_ROWS,
            _feed.ACTION_FEED_ALL,
            _feed.ACTION_REWARD_BLANK,
            _feed.ACTION_LEAVE_LIST,
            _feed.ACTION_GO_HOME,
            # 玩法大厅：星球矿场扫荡与遗迹夺宝扫荡。**那颗买扫荡次数的「+」
            # 刻意不登记**，它花钻石，与「投降」同一条，物理上点不到。
            _hall.ACTION_OPEN_HALL,
            _hall.ACTION_CLOSE_HALL,
            _hall.ACTION_OPEN_PLANET_MINE,
            _hall.ACTION_OPEN_RELIC,
            _hall.ACTION_PLANET_SWEEP,
            _hall.ACTION_PLANET_SWEEP_CONFIRM,
            _hall.ACTION_PLANET_SWEEP_CANCEL,
            _hall.ACTION_PLANET_BACK,
            _hall.ACTION_REWARD_BLANK,
            _hall.ACTION_RELIC_SWEEP,
            _hall.ACTION_RELIC_CONFIRM,
            _hall.ACTION_RELIC_REWARD_BLANK,
            _hall.ACTION_RELIC_BACK,
            _hall.ACTION_RELIC_BUFF_OK,
            # 自动强化／自动洗炼各一次。**「替换按钮」与「本次登录不再提醒」
            # 刻意不在任何地方登记**，物理上点不到。其余几个（国王图标、
            # 国王视图强化按钮、洗炼页签、出特效弹框确认/取消）上面已经登记过。
            _gear.ACTION_ENHANCE,
            _gear.ACTION_REFORGE,
            # 工会任务。**「我要购买」与「前往」刻意不登记**，物理上点不到。
            _guild.ACTION_ENTER_GUILD,
            _guild.ACTION_OPEN_TASKS,
            _guild.ACTION_OPEN_DONATE,
            _guild.ACTION_OPEN_BARGAIN,
            *_guild.ACTION_CLAIM_ROWS,
            *_guild.ACTION_CLAIM_CHESTS,
            _guild.ACTION_CLOSE_TASKS,
            _guild.ACTION_DONATE_FREE,
            _guild.ACTION_DONATE_GEM,
            _guild.ACTION_CLOSE_DONATE,
            _guild.ACTION_BARGAIN,
            _guild.ACTION_BARGAIN_BACK,
            _guild.ACTION_REWARD_BLANK,
            *_guild.MAZE_ACTIONS,
            # 战斗页顶部那颗「准备完成」（跳关机制）。
            ACTION_BATTLE_READY,
            # 主线历史关卡。
            *CAMPAIGN_ACTIONS,
            # 杂项任务·擂鼓招募。
            *DRUM_ACTIONS,
        )
        forbidden = resolve_forbidden_actions(claim_double_reward=config.claim_double_reward)

        def _centre(region, size: tuple[int, int]) -> tuple[int, int]:
            left, top, right, bottom = region.to_pixels(size[0], size[1])
            return (left + right) // 2, (top + bottom) // 2

        def point_source(
            size: tuple[int, int], source=regions
        ) -> dict[str, tuple[int, int]]:
            """按**实际**客户区尺寸换算全部点击坐标。

            此前这张表在装配时就用 `config.client_size` 算死了，与实机画面
            尺寸无关——一旦两者不符（实测配置 598x1062、实际 481x899），
            关掉 `dry_run` 就会点到错误的位置。现在改由 `sync_client_size`
            在尺寸变化时调用本函数重算。
            """
            return {
                action: _centre(source[action], size)
                for action in clickable
                if action not in forbidden  # 双保险，执行器还会再校验一次
            }

        board_detector = BoardDetector.build()
        #: 当队员时自己的棋盘在右侧——合成拖动的坐标必须跟着镜像，否则会真的
        #: 把英雄拖到队友的棋盘上去。路线在整次运行里是固定的，所以在装配时
        #: 定下来即可。
        mirrored_board = config.team_mode is TeamMode.MEMBER_JOIN
        holder: dict[str, tuple[int, int]] = {"size": tuple(config.client_size)}

        def slot_point(index: int) -> tuple[int, int] | None:
            """格位下标 → 客户区坐标（格子中心）。合成拖动的起止点由它换算。

            这件事必须留在装配层：只有这里同时知道棋盘几何与客户区尺寸，
            而引擎按设计不该接触任何像素。尺寸取**当前实际值**，与点击坐标
            同源，不能各按各的。
            """
            try:
                return _centre(
                    board_detector.slot_region(index, mirrored=mirrored_board),
                    holder["size"],
                )
            except IndexError:
                return None

        # 合作模式那一套识别器。开了「先打保卫宠物」时它与宠物那套一起备好，
        # 运行中整套切换（`_apply_play`）。
        lobby_detector = TeamLobbyDetector.build(regions=regions)
        member_detector = MemberWaitingDetector()
        stamina_detector = StaminaDetector.build()
        ticket_detector = TicketDetector.build(regions=regions)
        coop_ticket_detector = CoopTicketDetector()
        # 帮打上限那句的模板：运行时才用，但要在装配时读一次——素材清单靠它认出这个文件，
        # 缺了就在启动时报，不是等到第一次打完宠物才炸。
        pet.helper_cap_template()
        play_kits = None
        if config.pet_first:
            pet_area = pet.pet_regions(regions)

            def pet_point_source(size: tuple[int, int]):
                return point_source(size, pet_area)

            play_kits = {
                False: pet.PlayKit(
                    lobby_detector=lobby_detector,
                    member_detector=member_detector,
                    point_source=point_source,
                    stamina=stamina,
                    stamina_detector=stamina_detector,
                    ticket_detector=ticket_detector,
                    coop_ticket_detector=coop_ticket_detector,
                    claim_double_reward=config.claim_double_reward,
                    accept_battle_invite=config.accept_battle_invite,
                    difficulty_layers=tuple(config.roles["队员"].difficulty_layers),
                ),
                True: pet.PlayKit(
                    lobby_detector=pet.build_lobby_detector(regions),
                    member_detector=pet.build_member_detector(),
                    point_source=pet_point_source,
                ),
            }
            logger.info("先打保卫宠物：宠物币打满后转打合作模式，跨天再从保卫宠物开始")

        hero_detector = HeroDetector.build()
        star_detector = StarDetector.build()
        runner = cls(
            controller=controller,
            tracker=WorkflowStateTracker.build(),
            detector=lobby_detector,
            recruit_detector=RecruitDetector.build(regions=regions),
            battle_result_dir=(
                config.battle_result_dir if config.record_battle_results else None
            ),
            card_detector=UpgradeCardDetector.build(regions=regions),
            board_detector=board_detector,
            resource_detector=ResourceDetector.build(regions=regions),
            hero_detector=hero_detector,
            star_detector=star_detector,
            campaign_detector=CampaignDetector.build(
                hero_detector=hero_detector, star_detector=star_detector
            ),
            drum_detector=DrumDetector.build(),
            mount_detector=MountSkillDetector.build(),
            mechanism_detector=_build_mechanism_detector(),
            wave_reader=WaveReader.build(),
            engine=_build_engine(
                controller=controller,
                config=config,
                slot_point=slot_point,
                progress_by_role={
                    TeamMode.CAPTAIN_RECRUIT: DailyProgress(
                        role_progress_path(config.daily_progress_file, "队长"),
                        limit=config.captain_battle_limit,
                        label="队长局数",
                    ),
                    TeamMode.MEMBER_JOIN: DailyProgress(
                        role_progress_path(config.daily_progress_file, "队员"),
                        limit=config.member_battle_limit,
                        label="队员局数",
                    ),
                },
                stamina=stamina,
            ),
            stamina_detector=stamina_detector,
            stamina=stamina,
            # 接邀请前先读每一条的层数，只接勾了的层。**读不出的那一条跳过**
            # （使用者拍板）——筛选的本意就是「只进勾了的层」。
            invite_detector=InviteDetector(layer_reader=InviteLayerReader.build()),
            member_waiting_detector=member_detector,
            result_detector=ResultDetector(),
            invite_dialog_detector=InviteDialogDetector(
                friend_name=(
                    config.roles["队长"].recruit_modes.friend_name
                    if config.roles["队长"].recruit_modes is not None
                    else ""
                )
            ),
            mine_detector=MineDetector(),
            hire_reader=MineHireDialogReader(),
            shop_detector=MineShopDetector(),
            badge_detector=MainCityBadgeDetector(),
            unknown_capture_dir=Path(config.cache_dir) / "未识别页面",
            invite_capture_dir=Path(config.cache_dir) / "战斗邀请素材",
            # 识别异常的现场留档。**不进用户配置**——与上面两处一样由装配层给
            # 目录：它每局最多四张、另有滚动上限，没有代价，而多一个开关就多一处
            # 能关错，且关掉之后下次出问题照样只剩「认不出」三个字。
            anomaly_archive=AnomalyArchive(root=Path(config.cache_dir) / "待处理"),
            transform_shots=TransformSnapshots(Path(config.cache_dir) / "变身现场"),
            # 合作券（队长票）那道闸。**三样必须一起给**：识别器、两个角色的
            # 整套设置、能不能降级——只给一部分的表现是「读了不用」或「换了
            # 路线没换打法」，两种都不报错。
            ticket_detector=ticket_detector,
            # 洗炼页识别器。**恒接上**，同其余识别器一样——道理与 `misc_engine`
            # 一字不差：条件性装配是最容易漂移的东西，走不走由配置开关决定，
            # 不是由「装没装」决定。
            reforge_detector=ReforgeDetector(),
            transform_detector=TransformButtonDetector.build(),
            arena_detector=ArenaDetector.build(),
            play_hall_detector=PlayHallDetector(),
            guild_detector=GuildDetector(),
            battle_ready_detector=BattleReadyDetector(),
            coop_ticket_detector=coop_ticket_detector,
            play_kits=play_kits,
            role_settings=config.roles,
            can_demote_to_member=config.play_as_member,
            play_as_captain=config.play_as_captain,
            executor=ActionExecutor.build(
                controller,
                point_source(tuple(config.client_size)),
                runtime_config=config,
                drag=drag_client_point,
            ),
            point_source=point_source,
            merge_rules=config.merge_rules,
            transform=config.transform,
        )
        # slot_point 与点击坐标必须同源：让 holder 跟着 runner 学到的实际尺寸走。
        original_sync = runner.sync_client_size

        def sync(size: tuple[int, int]) -> None:
            holder["size"] = tuple(size)
            original_sync(size)

        runner.sync_client_size = sync  # type: ignore[method-assign]
        return runner

    #: 宽高比与参考尺度的最大容许偏差。实测四次启动的比值在 0.5355~0.5362
    #: 之间波动（取整误差），0.01 足以放过这类抖动、又能拦住真正的比例改变。
    ASPECT_TOLERANCE = 0.01

    def check_client_size(
        self, actual: tuple[int, int], *, expected: tuple[int, int] | None = None
    ) -> bool:
        """自检画面**宽高比**是否与参考尺度一致。

        这里检查的曾经是「尺寸是否等于配置的 `client_size`」，但那个问题已经
        不存在了：识别统一缩放到 `REFERENCE_CLIENT_SIZE`，点击坐标按实际尺寸
        换算，尺寸多大都能跑。继续按尺寸告警只会制造噪音。

        真正还会出问题的是**比例**：等比缩放不损失几何关系，非等比就会把画面
        拉伸变形，模板匹配随之变差。微信小程序窗口实测始终保持固定宽高比
        （四次启动 0.5355~0.5362），因此比例一旦变了，说明遇到了没预料到的
        情况，值得明确告警。

        `expected` 仅为兼容旧调用而保留，不再参与判断。
        """
        reference = REFERENCE_CLIENT_SIZE[0] / REFERENCE_CLIENT_SIZE[1]
        ratio = actual[0] / actual[1]
        scale = actual[0] / REFERENCE_CLIENT_SIZE[0]
        if abs(ratio - reference) <= self.ASPECT_TOLERANCE:
            logger.info(
                "画面 %sx%s（宽高比 %.4f，相对参考尺度 %.2f 倍）——识别前会等比缩放到 %sx%s",
                actual[0], actual[1], ratio, scale,
                REFERENCE_CLIENT_SIZE[0], REFERENCE_CLIENT_SIZE[1],
            )
            return True
        logger.warning(
            "画面宽高比 %.4f 与参考尺度 %.4f 不一致（%sx%s）。"
            "缩放到参考尺寸会把画面拉伸变形，模板匹配可能变差——"
            "请检查游戏窗口是否被拉成了非标准比例。"
            "**在安卓模拟器里跑的话跑一下 `--window`**：模拟器自己那条标签栏"
            "也算在客户区里，它会算出 client_inset 该填多少",
            ratio, reference, actual[0], actual[1],
        )
        return False

    def sync_client_size(self, size: tuple[int, int]) -> None:
        """记下实际客户区尺寸，并据此重算全部点击坐标。

        **点击坐标必须跟着实际画面走，不能用配置里的 `client_size`。** 这是
        实机首跑暴露的第二个问题，比识别失败更危险——识别不出只是不动，坐标
        错位却会在 `dry_run` 关掉后真的点到错误的位置。

        尺寸只在变化时重算：窗口大小在一局里通常不变，每帧重算纯属浪费。
        """
        if tuple(size) == self._client_size:
            return
        self._client_size = tuple(size)
        if self._point_source is None:
            return
        self._executor.update_click_points(self._point_source(self._client_size))
        logger.info(
            "客户区尺寸：%sx%s（点击坐标已按此换算；识别统一缩放到 %sx%s）",
            size[0], size[1], REFERENCE_CLIENT_SIZE[0], REFERENCE_CLIENT_SIZE[1],
        )

    def tick(self, frame: Image.Image, timestamp_ms: float) -> TickReport:
        """处理一帧画面：识别 → 决策 → 执行 → 回填。绝不抛出异常。"""
        if self._controller.state is not RuntimeState.RUNNING:
            return TickReport(state=UNKNOWN_STATE, confidence=0.0, note="运行状态非 RUNNING，跳过本帧")

        # 点击按实际尺寸、识别按参考尺度——两者分开，互不牵连。
        self.sync_client_size(frame.size)
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)

        state = self._tracker.observe(frame, timestamp_ms)
        detection = self._tracker.last_detection

        if state != detection.state:
            # 页面正在切换：已确认状态属于上一页，本帧的置信度不能张冠李戴。
            note = f"状态待确认（已确认 {state}，本帧识别 {detection.state}）"
            logger.debug("%s", note)
            return TickReport(state=state, confidence=detection.confidence, note=note)

        if self._pet_mode and state == pet.PET_LOBBY_EMPTY:
            held = self._check_pet_coins(frame, state, detection.confidence)
            if held is not None:
                return held
        if state == pet.PET_RESULT:
            self._check_pet_helper_cap(frame)
        self._sync_play(state)
        role = getattr(self._team_engine(), "team_mode", TeamMode.CAPTAIN_RECRUIT)
        state = pet.translate_state(state, self._pet_mode, role)

        self._log_state_change(state, detection.confidence)
        self._start_archive_round(state)
        if self._transform_shots is not None:
            self._transform_shots.observe(state)
        self._check_captain_tickets(frame, state)
        self._check_role_limits(state)


        if state in OUT_OF_BATTLE_STATES:
            # 已经回到大厅／主城：上一局的解锁进度与僵局确认都不作数了。
            # 带进新的一局的话，`已解锁 < 12` 会一直为假，僵局这条保护通道
            # 整局失效——棋盘真锁死时就再也没人打破它。
            self._unlock_floor.reset()
            self._stuck_streak = 0
            self._forget_slot_identities()
            self._forced_confirmer.reset()
            # 去重窗口也清空：新的一局第一次出现的结论应当照常记下来，
            # 而不是因为上一局记过就被吞掉。
            self._merge_log_window.clear()

        recruit = (
            self._to_client_pixels(self._recruit_detector.detect(frame))
            if state in self._recruit_states and self._recruit_detector is not None
            else None
        )
        lobby = self._detector.detect(frame) if state in self._lobby_states else None
        if lobby is not None:
            logger.debug("组队大厅快照：%s", lobby)

        # **离开强化面板就松开技能卡那道闩**，于是它的粒度是「每次面板出现一张」
        # 而不是「每局一张」（使用者 2026-08-26 拍板：英雄每局一次、技能卡每次都要）。
        #
        # **不是每帧一张**：面板会停在屏幕上直到程序点掉某张卡，点击被门控挡下时
        # 能停十几帧，那会把同一个面板存成十几张几乎一样的图——而按类滚动上限一满
        # 就删最旧的，重复的会把真正不同的那些挤掉，恰好毁掉这个功能存在的意义。
        #
        # 两种强化面板（常规／满星）算**同一件事**，来回切不该各留一张。
        if state == "UPGRADE_SELECTION" and not (
            set(detection.anchor_hits) & UPGRADE_REFRESH_ANCHORS
        ):
            # **没看见刷新按钮就不许刷新**：竞技场战斗里的「请选择」没有刷新（使用者
            # 2026-10-16），照常规面板去点那个位置会点在战场上。
            state = UPGRADE_NO_REFRESH_STATE
        if state not in UPGRADE_STATES and self._archive is not None:
            self._archive.release(ANOMALY_SKILL_CARD)

        cards = None
        if state in UPGRADE_STATES and self._card_detector is not None:
            cards = self._card_detector.detect(frame)
            logger.debug("强化卡片：%s", [(c.skill_name, c.hero_name) for c in cards])
            if self._archive is not None and len(cards) < len(CARD_REGION_NAMES):
                # 认得出的那几张一并记进说明——查的时候要靠它们定位是哪一格，
                # 而这个信息只存在于产生异常的这一刻。
                known = "、".join(f"{c.skill_name}_{c.hero_name}" for c in cards) or "无"
                missing = "、".join(
                    CARD_REGION_NAMES[index]
                    for index in range(len(CARD_REGION_NAMES))
                    if index not in {c.card_index for c in cards}
                )
                self._archive.note(
                    ANOMALY_SKILL_CARD, frame, f"{state}｜认不出：{missing}｜认得出：{known}"
                )

        if state in (BATTLE_STATE, "CAMPAIGN_BATTLE"):
            # 试用期的计时起点是**首次战斗**，就记在这里——认到战斗页是一局必经
            # 的事，不需要新增任何识别。这一段刻意**不记日志**（使用者要求：权限
            # 相关的东西只控制打开时那句提示），也不参与任何决策；源码模式下
            # `mark_first_battle` 自己查 `is_frozen()`，什么都不做。
            from wechat_helper.trial import mark_first_battle

            mark_first_battle()

        battle = self._detect_battle(frame) if state == BATTLE_STATE else None
        if self._battle_review is not None:
            from dataclasses import asdict

            self._review_cards = [asdict(card) for card in (cards or [])]
            if battle is not None:
                self._battle_review.observe(frame, {
                    "时间": self._now().isoformat(), "波次": battle.wave,
                    "截图尺寸": frame.size, "实际客户区尺寸": self._client_size,
                    "快照": asdict(battle), "格位": list(self._last_slots),
                    "主C": self._merge_rules.main_carry,
                    "右侧棋盘": self._board_is_mirrored(),
                    "合成说明": self._last_merge_reason,
                })

        # 邀请挂件是**浮层**，盖在任意非战斗页面上，所以与页面状态并列、每帧单独
        # 检测一次，不挂在任何一个状态下。哪些页面不看由 `invite_policy.BLIND_STATES`
        # 决定（检测器自己按 state 短路），不在这里重写一份。
        invite = None
        if self._invite_detector is not None:
            invite = self._scale_snapshot_point(
                self._invite_detector.detect(frame, state=state), "widget_point"
            )
            invite = self._scale_invite_rows(invite)

        # 队员等待页底部那颗大按钮。**坐标要换算回实际客户区**——它是从缩放后的
        # 画面上量出来的，直接当客户区坐标点出去会落在别处（招募频道那几个坐标
        # 踩过同一个坑，见 `_to_client_pixels`）。
        # 顶栏那个鸡腿数字。**只在露出顶栏的四页上读**，别处读不到是正常的
        # ——读数由 `StaminaTracker` 跨页记住并按恢复速度补估，因为队员点
        # 「加入」的那一页（招募频道）根本没有顶栏。
        if (
            self._stamina_detector is not None
            and self._stamina is not None
            and state in STAMINA_STATES
        ):
            points = self._stamina_detector.read(frame)
            if points is not None:
                self._stamina.observe(points)
                logger.debug("体力：%s", points)
            elif self._archive is not None and state not in STAMINA_OVERLAY_STATES:
                # 这几页实测 13/13 都读得出，读不出属罕见——而读不出时程序会退回
                # 「当作够用」，行为上看不出任何异样，没有现场帧就永远查不了。
                #
                # **合作待机页除外**：那一页有一条已知会盖住顶栏的横幅（彩虹层的
                # 「本层波数 N波」），实机 2026-08-24 每一轮都为它留一张现场帧。
                # 报一个**有已知良性成因**的状况等于让人去查一件不用查的事，而真
                # 正的异常会淹在里面。别把这道口子开大：其余三页照旧留档。
                self._archive.note(ANOMALY_TOP_BAR_NUMBER, frame, f"体力读不出（{state}）")

        if (
            self._archive is not None
            and state == "RECRUIT_DIFFICULTY_PICKER"
            and recruit is not None
            and not getattr(recruit, "visible_layers", ())
        ):
            # 一行层名都没读出来：留一帧现场，日志只说得出「读不出」。
            self._archive.note(ANOMALY_DIFFICULTY_PICKER, frame, "难度弹框一行都没读出来")

        member_waiting = None
        if state == MEMBER_WAITING_STATE and self._member_waiting_detector is not None:
            member_waiting = self._scale_snapshot_point(
                self._member_waiting_detector.detect(frame), "button_point"
            )
            logger.debug("队员等待页按钮：%s", member_waiting)

        # 结算页底部那一条。**坐标同样要换算回实际客户区**——它是从缩放后的画面
        # 上量出来的。两种版式（双倍奖励还在／次数用完）按钮位置差将近半屏，
        # 靠登记坐标点不中，见 `result_detector`。
        result = None
        if state in BATTLE_RESULT_STATES and self._result_detector is not None:
            result = self._scale_points(self._result_detector.detect(frame))
            logger.debug("结算页快照：%s", result)

        # 组队邀请窗。两个页签各是一个状态，指定好友那一行的坐标由这里现场量。
        # **坐标要换算回实际客户区**——它是从缩放后的画面上量出来的。
        invite_dialog = None
        if state in INVITE_DIALOG_STATES and self._invite_dialog_detector is not None:
            raw = self._invite_dialog_detector.detect(frame)
            from dataclasses import replace as _replace_invite

            named = raw.named_friend
            if named is not None:
                named = _replace_invite(
                    named, invite_point=self._scale_point(named.invite_point)
                )
            invite_dialog = _replace_invite(
                raw,
                named_friend=named,
                scroll_from=self._scale_point(raw.scroll_from),
                scroll_to=self._scale_point(raw.scroll_to),
            )
            logger.debug("邀请窗快照：%s", invite_dialog)

        # 日常任务·矿鼠之家。矿区页认底部那颗按钮，主城认矿鼠之家图标上的气泡。
        # **只在对应页面跑**：这两处模板匹配对别的页面毫无意义，每帧都跑纯属浪费。
        # **坐标要换算回实际客户区**——它是从缩放后的画面上量出来的。这一行
        # 原先直接用了识别结果，于是客户区不等于参考尺度时那颗按钮一直点不中：
        # 实机 2026-08-24（623x1166，1.04 倍）连点六下「一键收矿」，每一下都
        # `executed`、每一下都落在按钮**上方约 45 像素**。
        #
        # 这是同一个 bug 的第三次发作（招募「加入」按钮、彩虹层宝箱
        # `chest_point_*`），三次的表现一模一样：点击照常 executed，旁边换算过
        # 的坐标又都点得中，日志上一个字都看不出来。
        mine = (
            self._scale_points(self._mine_detector.detect(frame))
            if state == MINE_HOME_STATE and self._mine_detector is not None
            else None
        )
        if state == "MINE_HIRE_DIALOG" and self._hire_reader is not None:
            mine = self._hire_reader.read(frame)
        # 兑换黄金罗盘那两页。**坐标同样要换算回实际客户区**——弹框上点偏一下
        # 可能落在「−」上，把数量减没。
        shop = None
        if state in MINE_SHOP_STATES and self._shop_detector is not None:
            raw = (
                self._shop_detector.read_shop(frame)
                if state == "MINE_EXCHANGE_SHOP"
                else self._shop_detector.read_purchase(frame)
            )
            from dataclasses import replace as _replace

            shop = _replace(
                raw,
                compass_card_point=self._scale_point(raw.compass_card_point),
                buy_point=self._scale_point(raw.buy_point),
                close_point=self._scale_point(raw.close_point),
            )
            logger.debug("兑换商店快照：%s", shop)

        badge = (
            self._badge_detector.detect(frame)
            if state == "MAIN_CITY" and self._badge_detector is not None
            else MineBadge.NONE
        )

        # 图腾洗炼。**只在洗炼页跑**：这是纯颜色判据，非洗炼页会给出确信的
        # 错答而不是「认不出」（首页判成「皇冠」、强化页判成「项链」，见
        # `reforge_detector` 模块 docstring），每帧无脑调等于每帧都在制造误判。
        #
        # **坐标要换算回实际客户区**——`tick` 早在识别前就把画面缩到了参考
        # 尺度（`REFERENCE_CLIENT_SIZE`）再喂给识别器，`ReforgeDetector.detect`
        # 内部那套「按入参尺寸回算」的逻辑在这条调用路径上因此是个恒等式
        # （入参本来就已经是参考尺度），换算不能指望它代劳，要照 `shop`/
        # `result` 那几段自己补上。
        reforge = None
        if state == "EQUIP_REFORGE" and self._reforge_detector is not None:
            raw = self._reforge_detector.detect(frame)
            from dataclasses import replace as _replace_reforge

            reforge = _replace_reforge(
                raw,
                slot_points={
                    name: self._scale_point(point)
                    for name, point in raw.slot_points.items()
                },
                auto_point=self._scale_point(raw.auto_point),
                reforge_point=self._scale_point(raw.reforge_point),
                replace_point=self._scale_point(raw.replace_point),
            )
            logger.debug("洗炼页快照：%s", reforge)

        # 出特效弹框那两颗按钮。**必须现量**：弹框跟着「当前：」下面列了几条
        # 特效往下长，`regions.json` 里登记的是「一条」那一版的中心，三条时正好
        # 差半颗按钮高、落到上沿之外——点得出去、日志照写 executed，游戏那边
        # 什么都没发生（实机 2026-08-18 15:55:21~33 连点 9 下）。
        #
        # **只在弹框页跑**，与 `ReforgeDetector.detect` 同一条纪律；坐标同样要
        # 自己换算回实际客户区。
        hit_dialog = None
        if state == "REFORGE_HIT_DIALOG" and self._reforge_detector is not None:
            raw_dialog = detect_hit_dialog(frame)
            from dataclasses import replace as _replace_dialog

            hit_dialog = _replace_dialog(
                raw_dialog,
                cancel_point=self._scale_point(raw_dialog.cancel_point),
                confirm_point=self._scale_point(raw_dialog.confirm_point),
            )
            logger.debug("出特效弹框快照：%s", hit_dialog)

        # **攒素材放在决策之前**：要的是那张图，与这一帧有没有产生动作无关。
        # 放在 `intent is None` 之后的话，队长开着时（完全不看邀请）一张都攒不到
        # ——而那正是最需要素材的配置之一。
        self._collect_invite_sample(frame, state)

        # 英雄详情页上的「变身术」按钮。**只在那一页上找**，坐标自己换算回实际客户区。
        hero_detail = None
        if state == "HERO_DETAIL" and self._transform_detector is not None:
            from dataclasses import replace as _replace_detail

            raw_detail = self._transform_detector.detect(frame)
            hero_detail = _replace_detail(
                raw_detail, button_point=self._scale_point(raw_detail.button_point)
            )
            logger.debug("英雄详情页：%s", hero_detail)

        # 竞技场对战那几页的读数。**只在那几页上算**——全是颜色／位置判据，换一页就会
        # 给出确信的错答；坐标字段按名字统一换算回实际客户区（`_scale_points`）。
        arena = None
        if self._arena_detector is not None and state in ARENA_BATTLE_STATES:
            arena = self._scale_points(self._arena_detector.detect(frame, state))
            logger.debug("竞技场读数：%s", arena)

        # 玩法大厅那两条支线的读数，同样**只在各自那一页上算**。
        planet = relic = None
        if self._play_hall_detector is not None:
            if state == "PLANET_MINE":
                planet = self._play_hall_detector.planet_mine(frame)
                logger.debug("星球矿场读数：%s", planet)
            elif state == "RELIC_HUNT":
                relic = self._play_hall_detector.relic(frame)
                logger.debug("遗迹夺宝读数：%s", relic)

        # 公会那两处读数，同样只在各自那一页上算。
        guild_tasks = guild_bargain = None
        if self._guild_detector is not None:
            if state == "GUILD_TASKS":
                guild_tasks = self._guild_detector.tasks(frame)
                logger.debug("公会任务读数：%s", guild_tasks)
            elif state == "GUILD_BARGAIN":
                guild_bargain = self._guild_detector.bargain(frame)
                logger.debug("砍价读数：%s", guild_bargain)
            # 迷宫寻宝两页的读数借用同一对槽位（同一时刻只会有一页有值）。
            elif state == "MAZE_TASKS":
                guild_tasks = self._guild_detector.maze_tasks(frame)
                logger.debug("迷宫任务读数：%s", guild_tasks)
            elif state == "MAZE_REWARD_TRACK":
                guild_tasks = self._guild_detector.maze_track(frame)
                logger.debug("迷宫进度条读数：%s", guild_tasks)
            elif state == "MAZE_HOME":
                from dataclasses import replace as _replace

                raw_map = self._guild_detector.maze_map(frame)
                # 方块坐标在参考尺度上量的，点击按实际客户区算。
                guild_tasks = _replace(
                    raw_map,
                    tile_points=tuple(self._scale_point(p) for p in raw_map.tile_points),
                )
                logger.debug("迷宫地图读数：%s 块未翻开", raw_map.count)
            elif state == "MAZE_GIFT":
                guild_bargain = self._guild_detector.maze_gift(frame)
                logger.debug("迷宫礼包读数：%s", guild_bargain)

        # 合作待机页上那颗红点。只在 `COOP_IDLE` 上算。
        coop_ticket = None
        if state == "COOP_IDLE" and self._coop_ticket_detector is not None:
            coop_ticket = self._coop_ticket_detector.detect(frame)
            logger.debug("合作待机页读数：%s", coop_ticket)

        # 主线历史关卡。同样只在它自己那三页上算，坐标换算回实际客户区。
        campaign = {}
        if self._campaign_detector is not None:
            from dataclasses import replace as _replace_campaign

            if state == "CAMPAIGN_BATTLE":
                panel = None
                if self._transform_detector is not None:
                    panel = self._transform_detector.detect(frame)
                    panel = _replace_campaign(
                        panel, button_point=self._scale_point(panel.button_point))
                raw_board = self._campaign_detector.battle(frame)
                campaign["campaign_battle"] = _replace_campaign(
                    raw_board,
                    slot_points=tuple(self._scale_point(p) for p in raw_board.slot_points),
                    clock_point=raw_board.clock_point and self._scale_point(raw_board.clock_point),
                    fire_point=raw_board.fire_point and self._scale_point(raw_board.fire_point),
                    pet_point=raw_board.pet_point and self._scale_point(raw_board.pet_point),
                    transform_point=panel and panel.button_point,
                    transform_panel=panel,
                )
                logger.debug("主线棋盘：%s", raw_board)
            elif state in ("CAMPAIGN_LIST", "CAMPAIGN_INFO", "HOME", "MAIN_VICTORY", "MAIN_DEFEAT"):
                raw_page = self._campaign_detector.page(frame, state)
                campaign["campaign_page"] = _replace_campaign(
                    raw_page,
                    chest_points=tuple(self._scale_point(p) for p in raw_page.chest_points),
                    entry_point=raw_page.entry_point and self._scale_point(raw_page.entry_point),
                    challenge_point=(raw_page.challenge_point
                                     and self._scale_point(raw_page.challenge_point)),
                    back_point=raw_page.back_point and self._scale_point(raw_page.back_point),
                    double_point=raw_page.double_point and self._scale_point(raw_page.double_point),
                )

        # 招募券够不够，只在按钮所在的两页上读。
        drum = {}
        if self._drum_detector is not None and state in ("SHOP_RECRUIT", "DRUM_RESULT"):
            drum["drum_page"] = self._drum_detector.detect(frame, state)

        was_running = self._controller.state is RuntimeState.RUNNING
        intent = self._engine.step(
            state, detection.confidence, lobby, cards, battle, recruit,
            **self._member_kwargs(member_waiting),
            **self._result_kwargs(result),
            **self._invite_dialog_kwargs(invite_dialog),
            **self._invite_kwargs(invite),
            **self._daily_kwargs(mine, badge, shop),
            **self._misc_kwargs(reforge, hit_dialog),
            **({"hero_detail": hero_detail} if self._transform_detector is not None else {}),
            **({"coop_ticket": coop_ticket} if self._coop_ticket_detector is not None else {}),
            **campaign,
            **drum,
            **({"arena": arena} if self._arena_detector is not None else {}),
            **({"planet": planet, "relic": relic} if self._play_hall_detector is not None else {}),
            **(
                {"guild_tasks": guild_tasks, "guild_bargain": guild_bargain}
                if self._guild_detector is not None
                else {}
            ),
        )
        if (
            self._archive is not None
            and getattr(self._team_engine(), "leave_stuck", False) is True
        ):
            # 点了「退队」页面没换：游戏这时弹的是什么（或卡成什么样）只有现场帧说得清。
            self._archive.note(ANOMALY_LEAVE_TEAM_STUCK, frame, "点了「退队」仍停在等待页")

        if was_running and self._controller.state is not RuntimeState.RUNNING:
            # 刚刚因为这一帧而暂停：把现场存下来。日志只能说「认不出」，
            # 说不出「看见了什么」——而那正是排查所需的唯一证据。
            logger.warning("%s", self._recognition_diagnostic(state))
            self._save_unknown_frame(frame, state)
        if intent is None:
            return TickReport(
                state=state,
                confidence=detection.confidence,
                lobby=lobby,
                note="本帧无动作",
                pace_state=self._pace_state(state),
            )

        # **结算页留档挪到「要点返回」这一帧**，不再是进入结算页那一帧。
        # 彩虹层打赢时头像下面有宝箱，进页那一刻箱子还没开——存下来的图里
        # 少了开箱拿到的东西。而「要点返回」这一帧，箱子已经开完、双倍奖励
        # 也领过了，正是这一局最终结果的样子。
        self._record_battle_result(frame, state, intent)

        self._log_intent(intent, state)
        self._executor.confirm_state(self._engine.current_state, self._engine.state_version)
        outcome = self._executor.execute(intent)
        self._engine.notify_result(intent, outcome)
        self._on_action_result(intent, outcome)
        if self._transform_shots is not None:
            self._transform_shots.record(frame, intent, outcome)
        self._log_outcome(intent, outcome)

        return TickReport(
            state=state,
            confidence=detection.confidence,
            intent=intent,
            outcome=outcome,
            lobby=lobby,
            pace_state=self._pace_state(state),
        )

    def _pace_state(self, state: str) -> str | None:
        from wechat_helper.battle_pace import is_battle_state
        return state if is_battle_state(state) else None

    def _daily_kwargs(self, mine, badge, shop=None) -> dict:
        """两个识别器都没有 = 这个 runner 没接日常任务，别给引擎塞它不认识的参数。

        直接构造 runner 的测试大多用的是裸 `TeamWorkflowEngine`，它的 `step` 没有
        `mine`/`badge` 两个形参。装配层（`build`）两样一起给，所以用「有没有识别器」
        判断即可——不必去嗅探引擎的类型，那种判断读起来永远像在猜。
        """
        if self._mine_detector is None and self._badge_detector is None:
            return {}
        return {"mine": mine, "badge": badge, "shop": shop}

    def _misc_kwargs(self, reforge, hit_dialog=None) -> dict:
        """没接识别器 = 这个 runner 没接杂项任务，别给引擎塞它不认识的参数。

        判据与 `_daily_kwargs` 一致：直接构造 runner 的测试大多用的是裸
        `TeamWorkflowEngine`，它的 `step` 没有 `reforge` 这个形参。
        """
        if self._reforge_detector is None:
            return {}
        return {"reforge": reforge, "hit_dialog": hit_dialog}

    def _record_battle_result(
        self, frame: Image.Image, state: str, intent: ActionIntent | None
    ) -> None:
        """开启开关时，把结算页存成 ``战斗记录/年-月-日/时分秒_胜利.png``。

        **判据是「这一帧决定要点返回了」**，不是「刚进结算页」。彩虹层打赢时
        自己头像下面有个宝箱，进页那一刻箱子还没开——照进页存的话，图里少了
        开箱拿到的东西，而那正是这一局最值钱的部分。等到要点返回时，箱子已经
        开完、双倍奖励也领过了。

        一局只存一张：置位一个标记，离开结算页时清掉。

        存盘失败**不打断流程**（硬盘满、目录没权限、路径非法……）：留档是附带
        功能，为它把一局打断不值得。失败只记一条警告。
        """
        if self._battle_result_dir is None:
            return
        outcome = BATTLE_RESULT_STATES.get(state)
        if outcome is None:
            # 不在结算页：下一次进结算页要重新存一张。
            self._recorded_this_result = False
            return
        if self._recorded_this_result:
            return
        if intent is None or intent.action != ACTION_RETURN_TO_LOBBY:
            # 还没轮到点返回——彩虹层这时候多半还在开箱。
            return
        self._recorded_this_result = True

        stamp = self._now()
        target = self._battle_result_dir / stamp.strftime("%Y-%m-%d")
        try:
            target.mkdir(parents=True, exist_ok=True)
            # 同秒撞名就往后加序号，别静默覆盖：真实两局之间隔着几分钟撞不上，
            # 但系统时间回跳一次就能让上一局的记录悄悄消失，而留档的意义正是
            # 「后来还能翻出来」。
            base = f"{stamp.strftime('%H%M%S')}_{outcome}"
            path = target / f"{base}.png"
            serial = 2
            while path.exists():
                path = target / f"{base}_{serial}.png"
                serial += 1
            frame.save(path)
            if outcome == "失败" and self._battle_review is not None:
                try:
                    self._battle_review.save(path)
                except Exception as exc:  # noqa: BLE001 - 附加证据失败不影响结算
                    logger.warning("失败复盘证据留档失败（结算图已保存）：%s", exc)
        except Exception as exc:  # noqa: BLE001 - 留档失败不该影响本局
            logger.warning("战斗结果留档失败（不影响本局）：%s", exc)
        else:
            logger.info("已留档本局战斗结果：%s", path)

    def _invite_kwargs(self, invite) -> dict:
        """没接邀请识别器就别给引擎塞它不认识的参数。判据同 `_daily_kwargs`。"""
        if self._invite_detector is None:
            return {}
        return {"invite": invite}

    def _scale_invite_rows(self, invite):
        """弹框里那几条「接受」与红叉的坐标也要换算回实际客户区。

        与挂件分开处理只是因为它们是**一串**坐标；漏掉这一步的表现是弹框里点偏，
        而点偏一下正好落在「拒绝」上——那是这条支路里唯一真正有害的误点。
        """
        if invite is None or not (invite.accept_points or invite.close_point):
            return invite
        from dataclasses import replace as _replace

        return _replace(
            invite,
            accept_points=tuple(self._scale_point(p) for p in invite.accept_points),
            close_point=self._scale_point(invite.close_point),
        )

    def _invite_dialog_kwargs(self, invite_dialog) -> dict:
        """没接这个识别器就别给引擎塞它不认识的参数。判据同 `_member_kwargs`。"""
        if self._invite_dialog_detector is None:
            return {}
        return {"invite_dialog": invite_dialog}

    def _result_kwargs(self, result) -> dict:
        """没接这个识别器就别给引擎塞它不认识的参数。判据同 `_member_kwargs`。"""
        if self._result_detector is None:
            return {}
        return {"result": result}

    def _member_kwargs(self, member_waiting) -> dict:
        """没接这个识别器就别给引擎塞它不认识的参数。

        判据与 `_daily_kwargs` 一致：直接构造 runner 的老测试用的是裸
        `TeamWorkflowEngine`，形参对得上；但有些测试塞的是更早的替身引擎。
        用「有没有识别器」判断，不去嗅探引擎类型——那种判断读起来永远像在猜。
        """
        if self._member_waiting_detector is None:
            return {}
        return {"member_waiting": member_waiting}

    def _scale_point(self, point):
        """把一个坐标从**参考尺度**换算回**实际客户区**。"""
        if point is None or self._client_size is None:
            return point
        if tuple(self._client_size) == REFERENCE_CLIENT_SIZE:
            return point
        return (
            round(point[0] * self._client_size[0] / REFERENCE_CLIENT_SIZE[0]),
            round(point[1] * self._client_size[1] / REFERENCE_CLIENT_SIZE[1]),
        )

    def _scale_points(self, raw):
        """快照里**每一个**坐标字段都换算回实际客户区。

        **对任何快照都适用**，不是结算页专用——它按字段名反查，与快照类型无关。
        原先叫 `_scale_result_points`，那个名字让人以为别的快照另有办法，而矿区
        那一行正是因此被漏掉的（见下）。

        **字段名单是反查出来的，不是手抄的**，而这正是这条方法存在的全部理由：
        原先这里手写着「换算 `double_reward_point` 与 `back_point`」两行，后来
        加进来的 `chest_point_left`/`chest_point_right` 没人补上，于是彩虹层那个
        宝箱一直被拿**参考尺度**的坐标去点。

        实机 2026-08-13：每一张彩虹层留档拍到的都是没开的箱子。**表现极难认**
        ——点击照常 `executed`，而「返回」与「双倍奖励」都换算过、都点得中，
        所以流程一路往下走，只有箱子一直没开，日志上一个字都看不出来。半尺寸
        客户区下那一下落在箱子**下面**几十像素处，打在面板背景上。

        与「加入按钮」那次（视觉层量出来的坐标直接当客户区坐标点出去）是同一类，
        只是这次漏的是同一个快照里**后加的**字段——所以判据必须自动跟着字段走。
        """
        from dataclasses import fields, replace

        return replace(
            raw,
            **{
                field.name: self._scale_point(getattr(raw, field.name))
                for field in fields(raw)
                if "point" in field.name
            },
        )

    def _scale_snapshot_point(self, snapshot, field: str):
        """换算快照里某一个坐标字段，其余原样保留。"""
        if snapshot is None:
            return snapshot
        point = getattr(snapshot, field, None)
        scaled = self._scale_point(point)
        if scaled is point:
            return snapshot
        from dataclasses import replace as _replace

        return _replace(snapshot, **{field: scaled})

    def _to_client_pixels(self, recruit):
        """把视觉层量出的坐标从**参考尺度**换算回**实际客户区**。

        `tick` 里这两条线本来是分开的、互不牵连的：识别统一缩放到
        `REFERENCE_CLIENT_SIZE`，点击坐标按实际客户区尺寸换算。固定坐标的动作
        走后者（从 `regions.json` 的相对坐标算），所以一直没问题；但招募频道
        这几个坐标是**从缩放后的画面上量出来的**，直接当客户区坐标点出去，
        客户区只要不是正好参考尺度就会落在别处。

        实机上就落到了聊天面板外面——面板一关就回到合作待机页，于是「进频道 →
        点空 → 退出 → 再进」原地打转。单测全绿是因为测试里客户区正好等于参考
        尺度，两者恰好相等。
        """
        if recruit is None or self._client_size is None:
            return recruit
        if tuple(self._client_size) == REFERENCE_CLIENT_SIZE:
            return recruit

        scale_x = self._client_size[0] / REFERENCE_CLIENT_SIZE[0]
        scale_y = self._client_size[1] / REFERENCE_CLIENT_SIZE[1]

        def convert(point):
            if point is None:
                return None
            return (round(point[0] * scale_x), round(point[1] * scale_y))

        from dataclasses import fields as _fields, replace as _replace

        # **按字段名反查，不手抄**，理由与 `_scale_points` 一字不差：原先这里手写着
        # join_point / scroll_from / scroll_to 三个，2026-09-12 后加的 `picker_point`
        # （「选择难度」挪了位置之后改成点实测点）就不会被换算——使用者那台
        # 583x1079 的窗口上会偏上 30 多像素，而点击照常 executed。
        return _replace(
            recruit,
            **{
                field.name: convert(getattr(recruit, field.name))
                for field in _fields(recruit)
                if "point" in field.name or field.name.startswith("scroll_")
            },
            visible_layers=tuple(
                _replace(row, point=convert(row.point)) for row in recruit.visible_layers
            ),
            # 2.10.51 起引擎点的是候选里的 `point`（队伍黑名单要跳过某一行），不再是
            # `join_point`。它藏在元组里、字段名不带 point，上面的反查够不着——漏了它，
            # 窗口不是参考尺度时「加入」全点在卡片之间，日志照常 executed
            # （实机 2026-12-24，666x1240 窗口）。
            join_candidates=tuple(
                _replace(candidate, point=convert(candidate.point))
                for candidate in recruit.join_candidates
            ),
        )

    def _board_is_mirrored(self) -> bool:
        """当队员时自己的棋盘在右侧，识别与拖动坐标都要镜像。

        从引擎的组队路线推出来，而不是另开一个开关：两处各配一遍就一定会有
        分叉的那天，而这条线错了的表现是"安静地读队友的棋盘"，不报任何错。
        """
        return self._engine.team_mode is TeamMode.MEMBER_JOIN

    def _detect_battle(self, frame: Image.Image) -> BattleSnapshot | None:
        """把棋盘与资源两次识别合成一份战斗快照，供 `battle_policy` 决策。

        返回 ``None`` 表示没接上识别器，引擎会据此暂停（接线 bug 必须暴露）。

        可合成组合需要逐格的「英雄 + 星级」，因此在这里把棋盘、身份、星级三个
        识别串起来。星级识别器缺席时 `merge_pair` 恒为 ``None``——不会合成，
        但召唤与强化照常，是一种安全的降级而不是故障。
        """
        if self._board_detector is None or self._resource_detector is None:
            return None

        mirrored = self._board_is_mirrored()
        board = self._board_detector.detect(frame, mirrored=mirrored)
        board = recover_occupied_slots(
            frame, board, self._star_detector, mirrored=mirrored
        )
        board = self._keep_unlocked(frame, board, mirrored=mirrored)
        resources = self._resource_detector.detect(frame)
        ready = self._battle_ready_detector is not None and self._battle_ready_detector.visible(frame)
        waiting = (
            not ready and self._battle_ready_detector is not None
            and self._battle_ready_detector.waiting(frame)
        )
        pending = self._merge_feedback.pending or self._copy_feedback.pending
        if ready and getattr(self._engine, "ready_fill_only", False) is True and not pending:
            # 这时只召唤，不计算不会执行的英雄配对/变身/坐骑，减少开局每帧开销。
            self._unlock_floor.observe(self._without_scenery(board.unlocked_count))
            self._last_merge_pair = self._last_copy_pair = None
            return BattleSnapshot(
                hero_count=self._without_scenery(board.occupied_count),
                occupied_slots=self._without_scenery(board.occupied_count),
                unlocked_slots=self._without_scenery(board.unlocked_count),
                can_afford_summon=resources.can_afford_summon,
                can_afford_upgrade=resources.can_afford_upgrade,
                summon_cost=resources.summon_cost, upgrade_cost=resources.upgrade_cost,
                ready_prompt=True,
            )
        merge_pair = self._find_merge_pair(frame, board)
        # 记下来供执行成功后清理身份记忆——意图本身不携带格位。
        self._last_merge_pair = merge_pair
        logger.debug(
            "棋盘：已解锁 %s / 占用 %s；召唤 %s、强化 %s；可合成 %s",
            board.unlocked_count,
            board.occupied_count,
            "可" if resources.can_afford_summon else "不可",
            "可" if resources.can_afford_upgrade else "不可",
            f"格{merge_pair[0]}+格{merge_pair[1]}" if merge_pair else "无",
        )
        return BattleSnapshot(
            # 一格一个英雄，因此「英雄数」与「占用格数」取同一个值。
            #
            # **三个数都要减掉布景格**（`_find_merge_pair` 里已经认出来了）。
            # 占用与已解锁必须一起减：只减一边会凭空多出（或少掉）一个空位，
            # 而「还有没有空格」正是僵局与「棋盘未满不合成」共用的那条判据。
            hero_count=self._without_scenery(board.occupied_count),
            unlocked_slots=self._without_scenery(board.unlocked_count),
            occupied_slots=self._without_scenery(board.occupied_count),
            merge_pair=merge_pair,
            can_afford_summon=resources.can_afford_summon,
            can_afford_upgrade=resources.can_afford_upgrade,
            summon_cost=resources.summon_cost,
            upgrade_cost=resources.upgrade_cost,
            # **与合成读的是同一个数**。写死在 policy 里的话，把配置改成 6 只有
            # 合成那一半生效，而日志上看不出来——合成日志印的是配置值。
            min_heroes_on_board=self._merge_rules.min_heroes_on_board,
            carry_star=carry_star(self._last_slots[:12], self._merge_rules.main_carry),
            transform_slot=(transform_slot := self._pick_transform_slot()),
            transform_hero=(
                "" if transform_slot is None else self._last_slots[transform_slot][0]
            ),
            board_action_pending=self._merge_feedback.pending or self._copy_feedback.pending,
            copy_pair=self._last_copy_pair,
            copy_points=self._copy_points(),
            # 顶上那颗「准备完成」（跳关机制）。**只在战斗页上算**——这个函数
            # 本来就只在战斗页被调用。
            ready_prompt=ready,
            ready_waiting=waiting,
            **self._mount_fields(frame),
            **self._mechanism_fields(frame),
        )

    def _keep_unlocked(self, frame: Image.Image, board, *, mirrored: bool):
        """解锁过的格子不会再锁上：读成「未解锁」时按画面上有没有东西改成占用／空。"""
        states = list(getattr(board, "slots", ()))
        changed = False
        for index, state in enumerate(states):
            if state is SlotState.EMPTY:
                count = self._empty_streak.get(index, 0) + 1
                self._empty_streak[index] = count
                if count >= UNLOCK_CONFIRM_FRAMES:
                    self._confirmed_unlocked.add(index)
                continue
            self._empty_streak.pop(index, None)
            if state is SlotState.LOCKED and index in self._confirmed_unlocked:
                states[index] = (
                    SlotState.OCCUPIED
                    if self._board_detector.has_body(frame, index, mirrored=mirrored)
                    else SlotState.EMPTY
                )
                changed = True
        return replace(board, slots=tuple(states)) if changed else board

    def _confirm_known_slots(self, board, slots) -> None:
        """连续几帧认出英雄的格同样算解锁过（开局就站着人的格子从没空过）。"""
        for index, state in enumerate(getattr(board, "slots", ())):
            if state is SlotState.OCCUPIED and index < len(slots) and slots[index] is not None:
                count = self._known_streak.get(index, 0) + 1
                self._known_streak[index] = count
                if count >= UNLOCK_CONFIRM_FRAMES:
                    self._confirmed_unlocked.add(index)
            else:
                self._known_streak.pop(index, None)

    _maybe_pair_keys = staticmethod(maybe_pair_keys)

    def _pick_transform_slot(self) -> int | None:
        """按这一帧的棋盘挑变身的格；主C与冲三星读的是同一个配置值。"""
        t = self._transform
        slots = self._last_slots[:12]
        if not self._merge_rules.loki_copy_enabled:
            slots = [("洛基", s[1]) if s is not None and s[0] == "幻洛基" else s for s in slots]
        observations = getattr(self, "_transform_observations", None)
        eligible = None if observations is None else {
            index for index in range(len(slots))
            if observations.get(index) == (self._last_slots[index], 2)
        }
        slot = (
            pick_transform_slot(
                slots, self._merge_rules.main_carry,
                min_star=t.min_star, max_star=t.max_star,
                eligible_indexes=eligible,
                # 能凑成对的留给合成（场上英雄数不够、还没坐满也一样留着）。
                reserved=pending_merge_keys(slots, self._merge_rules) | self._maybe_pair_keys(slots),
                # 同星级按合成优先级从前往后挑：与合成读的是同一份顺序。
                priority=self._merge_rules.merge_priority,
                # 开着「需要相连」的英雄，相连的个体最后才变（与合成同一份开关）。
                need_connected=[
                    hero
                    for hero in {s[0] for s in slots if s is not None}
                    if self._merge_rules.for_hero(hero).need_connected
                ],
            )
            if t.active
            else None
        )
        remaining = self._remaining_transforms()
        wait_key = (remaining, t.min_star, t.max_star) if slot is None and remaining else None
        if wait_key is not None and wait_key != getattr(self, "_last_transform_wait_key", None):
            logger.info("变身等待：剩余%s次，范围%s~%s星，暂无连续两帧确认的非主C目标",
                        remaining, t.min_star, t.max_star)
        self._last_transform_wait_key = wait_key
        self._last_transform_slot = slot
        return slot

    def _without_scenery(self, count):
        """把判成布景的格从棋盘读数里减掉。`None`（没接识别器）原样透传。"""
        if count is None:
            return None
        return max(0, count - len(self._scenery_slots))

    def _copy_points(self) -> tuple[tuple[int, int], tuple[int, int]] | None:
        pair = self._last_copy_pair
        if pair is None:
            return None
        mirrored = self._board_is_mirrored()

        def point(index: int) -> tuple[int, int]:
            region = copy_source_region(mirrored=mirrored) if index == COPY_SOURCE_INDEX else slot_region_for(index, mirrored=mirrored)
            left, top, right, bottom = region.to_pixels(*REFERENCE_CLIENT_SIZE)
            return self._scale_point(((left + right) // 2, (top + bottom) // 2))
        return point(pair[0]), point(pair[1])

    def _detect_copy_source(
        self, frame: Image.Image, *, mirrored: bool,
    ) -> tuple[str, int] | None:
        """独立位置仅采信明确身份和星级，不沿用旧身份来确认复制成功。"""
        if frame is None or not hasattr(self._hero_detector, "identify"):
            return None
        region = copy_source_region(mirrored=mirrored)
        identity = self._hero_detector.identify(frame, region)
        if identity is None or identity.score < 0.80:
            return None
        pending = self._copy_feedback.pending_pair
        if identity.hero != "幻洛基" and (pending is None or pending[0] != COPY_SOURCE_INDEX):
            return None
        star = self._star_detector.detect_region(frame, region, identity.hero, mirrored=mirrored)
        threshold = COPY_SOURCE_MATCH_THRESHOLD if identity.hero == "幻洛基" else 0.80
        if star is None or star.score < threshold or star.margin < 0.15:
            return None
        return identity.hero, star.star

    def _mount_fields(self, frame: Image.Image) -> dict:
        """右侧坐骑技能图标 + 顶部波次，两者一起才构成一条判据。

        **点击坐标要换算回实际客户区**：图标是从缩放到参考尺度的画面上量出来的，
        直接当客户区坐标点出去会落在别处（招募频道那几个坐标踩过同一个坑）。

        没接检测器时全部返回空——引擎据此一律不放技能，战斗其余部分照常。
        这一段任何环节出问题都只是「不放技能」，绝不影响这一局能不能打完。
        """
        if self._mount_detector is None:
            return {}
        icon = self._mount_detector.detect(frame)
        wave = self._wave_reader.read(frame) if self._wave_reader is not None else None
        if icon is not None:
            logger.debug(
                "坐骑技能：%s（%.3f，领先 %.3f）；波次 %s",
                icon.skill, icon.score, icon.lead, wave,
            )
        return {
            "mount_skill": None if icon is None else icon.skill,
            "mount_point": None if icon is None else self._scale_point(icon.point),
            "wave": wave,
        }

    def _mechanism_fields(self, frame: Image.Image) -> dict:
        """机关技能图标与城墙血量。任何环节出问题都只是「不放」，不影响这一局。"""
        if self._mechanism_detector is None:
            return {}
        try:
            reading = self._mechanism_detector.read(frame)
        except Exception:  # noqa: BLE001 —— 识别炸了不能拖垮战斗主循环
            logger.exception("机关技能识别失败，这一帧不放")
            return {}
        return {
            "mech_clock_present": reading.clock_present,
            "mech_fire_ready": reading.fire_ready,
            "mech_clock_point": None if reading.clock_point is None else self._scale_point(reading.clock_point),
            "mech_fire_point": None if reading.fire_point is None else self._scale_point(reading.fire_point),
            "wall_hp": reading.wall_hp,
        }

    def _find_merge_pair(self, frame: Image.Image, board) -> tuple[int, int] | None:
        """逐格求出「英雄 + 星级」，再交给纯逻辑找可合成的一对。

        身份优先用 `HeroDetector`（候选范围小、快），认不出时退回
        `StarDetector.identify` 的联合判定——身份认不出不代表格子里没英雄。
        任一环节给不出结果的格子记为 ``None``，不参与合成。
        """
        self._last_merge_reason = ""
        if self._star_detector is None or self._hero_detector is None:
            return None
        # 场上英雄总数取自**棋盘格子状态**而非身份识别：格子状态判定实测
        # 60/60，身份识别则会漏；照身份数会数少，把合成白白挡下来。
        # **先逐格识别再取数**：布景格是在 `_board_slots` 那一步认出来的，
        # 取数取在前面的话这一帧仍然按棋盘原始读数走，要等下一帧才纠正。
        slots = self._board_slots(frame, board, mirrored=self._board_is_mirrored())
        if len(slots) == COPY_SOURCE_INDEX:
            slots.append(self._detect_copy_source(frame, mirrored=self._board_is_mirrored()))
        self._last_slots = list(slots)
        self._confirm_known_slots(board, slots[:COPY_SOURCE_INDEX])
        self._observe_board_progress(slots[:COPY_SOURCE_INDEX], board)
        self._last_copy_pair = None
        copy_pair = self._copy_feedback.pending_pair
        copy_event = self._copy_feedback.observe(slots)
        if copy_event == "copied":
            self._forget_merged_slots(copy_pair)
            logger.info("洛基复制回看：源格连续变为同星主C，目标保留，已确认复制生效")
            return None
        if copy_event == "blocked":
            logger.info("洛基复制回看：未确认复制生效，暂避该组合并继续其他战斗动作")
        if self._copy_feedback.pending:
            return None
        attempted_pair = self._merge_feedback.pending_pair
        event = self._merge_feedback.observe(
            slots, tuple(state.value for state in getattr(board, "slots", ()))
        )
        if event == "merged":
            # 等待动画时旧星级可能被重新写回；确认生效才是可靠的失效时点。
            self._forget_merged_slots(attempted_pair)
            for index in attempted_pair:
                slots[index] = None
            self._last_slots = list(slots)
            self._stuck_streak = 0
            self._stuck_evidence.clear()
            self._forced_confirmer.reset()
            logger.info("合成回看：源格连续空出，已确认合成生效")
        elif event == "blocked":
            logger.info("合成回看：没有确认到合成生效，暂避刚才的组合，改试其他目标")
        if self._merge_feedback.pending:
            return None
        self._last_copy_pair = pick_copy_pair(
            slots, self._merge_rules.main_carry,
            excluded_pairs=self._copy_feedback.excluded_pairs(slots),
            enabled=self._merge_rules.loki_copy_enabled,
        )
        if self._last_copy_pair is not None:
            return None
        occupied = self._without_scenery(getattr(board, "occupied_count", None))
        unlocked = self._without_scenery(getattr(board, "unlocked_count", None))
        raw_unlocked = unlocked
        decision, unlocked = self._merge_decision_from_slots(
            slots[:COPY_SOURCE_INDEX], heroes_on_board=occupied, unlocked_slots=unlocked
        )
        self._log_merge_decision(slots, decision, occupied, unlocked, raw_unlocked)
        self._last_merge_reason = decision.reason
        return decision.pair

    def _observe_board_progress(self, slots, board) -> None:
        """连续两帧读到明确空格才确认移走；LOCKED 与身份缺失都不是空格证据。"""
        changed = False
        for index, state in enumerate(getattr(board, "slots", ())):
            if state is SlotState.EMPTY:
                count = self._stuck_empty_frames.get(index, 0) + 1
                self._stuck_empty_frames[index] = count
                if count >= 2 and index in self._stuck_evidence:
                    self._stuck_evidence.pop(index)
                    changed = True
            else:
                self._stuck_empty_frames.pop(index, None)
        if changed:
            self._stuck_streak = 0
            self._forced_confirmer.reset()

    def _log_merge_decision(
        self, slots, decision, occupied, unlocked, raw_unlocked=None
    ) -> None:
        """把「场上什么局面、为什么合／为什么不合」写进日志。

        实机上使用者看到两个 3 星暴风被合掉（明明设了最高星级 3），日志里只有
        「合成拖动 executed」，无从判断是配置没生效还是规则如此（实际是僵局
        强制合成）。合成是唯一会**改变棋盘构成**的动作，理由不写出来，配置就
        没法验证。

        **去重键只用「决策结果」，不含逐格局面。** 原先拿整条消息去重，而消息
        里带着逐格英雄星级——星级未知率约 12.5%，某一格从「3星」变成「?星」
        整条就不同了，于是每帧都算新内容。实测一局 827 行日志里 **737 行是合成
        决策**，其余全部加起来才 90 行；要精简日志，能省的就在这里。

        **真正发生的合成永远不省。** 它是唯一会改变棋盘构成的动作，也是事后
        复盘配置对不对的唯一凭据；为了省几行把它压掉，等于把这套日志最有用的
        部分删了。被压掉的只有「这一帧什么也没做」那类。

        **「什么也没做」那一类现在整个走明细**（`log_detail`），出厂看不见。
        上面那个去重窗口只把同一个理由压成一条，而一局里理由本来就会变来变去，
        737/827 这个比例它救不回来。要复盘时把「详细日志」打开即可。
        """
        board_text = "、".join(
            f"{hero}{star}星" if star is not None else f"{hero}?星"
            for hero, star in (s for s in slots if s is not None)
        ) or "空"
        # **本帧读数与纠正后的下界不一致时要说出来。** 不说的话日志印一个数、
        # 决策按另一个数走，人对着日志复现不出结论——2026-08-10 15:35:33 那次
        # 「7/10 却按坐满合了暴风」正是卡在这一句上，查了很久才发现有两个数。
        misread = (
            "" if raw_unlocked is None or raw_unlocked == unlocked
            else f"（本帧读成 {raw_unlocked}，格子不会重新锁上，按下界 {unlocked} 算）"
        )
        message = (
            f"合成决策｜场上 {occupied}/{unlocked} 格{misread}：{board_text}"
            f"｜{'【僵局】' if decision.forced else ''}{decision.reason}"
        )
        remaining = self._remaining_transforms()
        if remaining is not None:
            message += f"｜变身术剩余{remaining}次"
        if decision.rejected:
            message += "｜被挡下：" + "；".join(decision.rejected)
        if decision.pair is None:
            key = f"{decision.reason}｜{decision.rejected}｜变身剩余{remaining}"
            if key in self._merge_log_window:
                return
            self._merge_log_window.append(key)
            if isinstance(occupied, int) and isinstance(unlocked, int) and unlocked > 0 and occupied >= unlocked:
                logger.info(message)
            else:
                detail(message)
            return
        logger.info(message)

    def _board_slots(
        self, frame: Image.Image, board, *, mirrored: bool = False
    ) -> list[tuple[str, int | None] | None]:
        """把每格识别成 ``(英雄, 星级)``；星级认不出时保留 ``(英雄, None)``。

        **星级没认出来不等于这格没英雄。** 原实现在星级为 `None` 时直接记
        `None`，把已经认出来的英雄身份也一起扔掉了。配对本来就不该用星级
        不确定的格子，这没问题；但「在场最少保留几个」是按**数量**判的——
        三个雪姬里有一个星级没认出来就会被数成两个，本该允许的合成被无谓
        拒掉。星级未知率实测约 12.5%，三个里有一个未知的概率约三分之一，
        不是可以忽略的边角情况。
        """
        identities = self._hero_detector.identify_board(frame, board, mirrored=mirrored)
        stars = self._star_detector.detect_board(
            frame, board, identities, mirrored=mirrored
        )
        remembered = self._slot_identities
        observations = getattr(self, "_joint_observations", None)
        if observations is None:
            observations = self._joint_observations = {}

        slots: list[tuple[str, int | None] | None] = []
        for index, star in enumerate(stars):
            states = getattr(board, "slots", ())
            if index < len(states) and states[index] is not SlotState.OCCUPIED:
                # 格子空了/锁着，旧身份立刻作废——留着会拿一个已经不存在的
                # 英雄去配对。
                remembered.pop(index, None)
            identity = identities[index] if index < len(identities) else None
            if (
                star is None and identity is not None
                and index < len(states) and states[index] is SlotState.OCCUPIED
            ):
                joint = self._star_detector.identify(frame, index, mirrored=mirrored)
                # 幻天使与天使的灰度外形相同，不能用灰度联合匹配推翻颜色判定。
                if (
                    joint is not None and joint.score >= 0.80 and joint.margin >= 0.15
                    and not (identity.hero == "幻天使" and joint.hero == "天使")
                ):
                    old = observations.get(index)
                    count = old[2] + 1 if old and old[:2] == (joint.hero, joint.star) else 1
                    observations[index] = (joint.hero, joint.star, count)
                    if count >= 2:
                        value = (joint.hero, joint.star)
                        remembered[index] = value
                        slots.append(value)
                        continue
                else:
                    observations.pop(index, None)
            else:
                observations.pop(index, None)
            if star is None:
                # 身份认得出就留着（只计数、不配对）；两个都认不出才记空。
                if identity is not None:
                    # **先查记忆里的星级**。这一支是记忆最该起作用的地方，却
                    # 一度是唯一不查记忆的一支：星级识别比英雄识别更容易被攻击
                    # 动画压下去，于是「英雄认得出、星级认不出」是最常见的失败
                    # 形态。丢掉记忆的后果不止是少合一次——`decide_merge` 的
                    # 破例通道同样只在星级已知的格子里挑对，一帧星级全掉就等于
                    # 僵局无解，而坐满时不合成就再也召唤不了，棋盘永久停住
                    # （实机 09:30:11 就是这么停的）。
                    #
                    # **认出来的英雄必须和记忆里的是同一个**：不一样说明这格
                    # 变过了，旧星级立刻作废，否则会拼出一个凭空的身份拿去配对。
                    # 沿用同英雄的星级不是猜——星级只会因本程序自己的合成而
                    # 改变，而那一刻两格的记忆都已经清掉了。
                    known = remembered.get(index)
                    if known is not None and known[0] == identity.hero:
                        slots.append(known)
                    else:
                        remembered.pop(index, None)
                        slots.append((identity.hero, None))
                else:
                    slots.append(remembered.get(index))
                continue
            if identity is not None:
                remembered[index] = (identity.hero, star.star)
                slots.append((identity.hero, star.star))
                continue
            joint = self._star_detector.identify(frame, index, mirrored=mirrored)
            if joint is not None:
                remembered[index] = (joint.hero, joint.star)
                slots.append((joint.hero, joint.star))
            else:
                slots.append(remembered.get(index))
        self._record_transform_observations(slots, stars)
        self._note_scenery_slots(board, slots)
        self._archive_board_anomalies(frame, board, slots)
        return slots

    def _note_scenery_slots(self, board, slots) -> None:
        """数「占用却整局都给不出身份」的连续帧数，满了就改按布景算。

        判据为什么不看像素、门槛为什么取 10 帧，见 `SCENERY_UNIDENTIFIED_FRAMES`。
        这里**只记账、不产生任何动作**：布景格上没人量过任何坐标，盲点是一贯禁止的。
        """
        states = getattr(board, "slots", ())
        for index, state in enumerate(states):
            if state is not SlotState.OCCUPIED:
                # 空了或锁上了：这一格的历史全部作废，与身份记忆同一条理由。
                self._unidentified_streak.pop(index, None)
                self._scenery_slots.discard(index)
                self._ever_free_slots.add(index)
                continue
            if index in self._ever_free_slots:
                # 这一格空过，说明现在站着的是召唤（或合成）出来的真英雄。
                continue
            认得出 = index < len(slots) and slots[index] is not None
            if 认得出:
                self._unidentified_streak.pop(index, None)
                self._scenery_slots.discard(index)
                continue
            连数 = self._unidentified_streak.get(index, 0) + 1
            self._unidentified_streak[index] = 连数
            if 连数 >= SCENERY_UNIDENTIFIED_FRAMES and index not in self._scenery_slots:
                self._scenery_slots.add(index)
                # **已解锁下界要重新起算。** 判定之前那几帧喂给 `BoardUnlockFloor`
                # 的是含这一格的读数，而它取本局历史最大值、只升不降——不重置的话
                # 占用降到真值之后 `占用 >= 已解锁` 这一局就再也不成立，僵局通道
                # 整局失效（棋盘真锁死时没人救），「棋盘未满不合成」的英雄也永远
                # 等不到那个「满」。下界的前提是「格子只会解锁，读少了就是读错了」，
                # 这里恰恰是唯一一处**有正面证据**说明先前读多了的地方。
                self._unlock_floor.reset()
                self._stuck_streak = 0
                # 走**结果通道**：它解释的是「为什么程序数出来的英雄数比你在
                # 画面上数的少一个」，而那个差额会一直存在到这一局结束。
                logger.info(
                    "格 %s 连着 %s 帧占用却认不出身份，改按布景算（不计入场上英雄数"
                    "与已解锁格数）——多半是这一格还没解锁，露出了地图布景",
                    index,
                    连数,
                )

    def _archive_board_anomalies(self, frame, board, slots) -> None:
        """棋盘上认不出的格子留一帧现场。

        **星级那一类以「记忆也没救回来」为准**：记忆命中时程序照常合成，不算
        异常；不加这个条件的话它每局必留一张，全是噪声（星级未知率约 12.5%，
        被攻击动画压下去是这个游戏的常态）。即便如此，这一类仍然是最常出现的
        ——翻这些图时要按这个预期看。
        """
        if self._archive is None:
            return
        states = getattr(board, "slots", ())

        occupied_but_unknown = [
            index
            for index, slot in enumerate(slots)
            if slot is None
            and index < len(states)
            and states[index] is SlotState.OCCUPIED
            # 已经判成布景的格不算异常。实机 2026-08-18 那 20 张「英雄认不出」
            # 留档全是同一格布景——噪声会把真正需要看的那一张淹掉。
            and index not in self._scenery_slots
        ]
        if occupied_but_unknown:
            self._archive.note(
                ANOMALY_HERO,
                frame,
                "占用却认不出身份的格："
                + "、".join(str(index) for index in occupied_but_unknown),
            )

        star_unknown = [
            (index, slot[0])
            for index, slot in enumerate(slots)
            if slot is not None and slot[1] is None
        ]
        if star_unknown:
            self._archive.note(
                ANOMALY_STAR,
                frame,
                "认出英雄但星级读不出的格："
                + "、".join(f"{index}（{hero}）" for index, hero in star_unknown),
            )

    def _on_action_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """动作真的执行了之后，本层需要跟着更新的东西。

        目前只有一件：合成成功后把那两格的身份记忆清掉。放在这里而不是
        `_forget_merged_slots` 的调用方各自记得调——那种"记得调"的约定正是本
        项目反复出问题的地方。
        """
        if self._battle_review is not None and intent.state in (UPGRADE_STATES | {BATTLE_STATE, "HERO_DETAIL"}):
            self._battle_review.action({
                "时间": self._now().isoformat(), "页面": intent.state,
                "动作": intent.action, "原因": intent.reason,
                "执行结果": outcome.value,
                "合成格位": self._last_merge_pair if intent.action == ACTION_MERGE else None,
                "复制格位": self._last_copy_pair if intent.action == ACTION_COPY_LOKI else None,
                "面板识别结果": self._review_cards if intent.state in UPGRADE_STATES else [],
            })
        if outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return
        if intent.action == ACTION_COPY_LOKI:
            if outcome is ActionOutcome.EXECUTED and self._last_copy_pair:
                self._copy_feedback.attempt(self._last_copy_pair, self._last_slots)
                # 源格换身份，目标保持；清掉记忆，后续必须读到真实同星主C。
                self._forget_merged_slots(self._last_copy_pair)
        elif intent.action == ACTION_MERGE:
            if (
                outcome is ActionOutcome.EXECUTED and self._last_merge_pair
                and max(self._last_merge_pair) < len(self._last_slots)
            ):
                self._merge_feedback.attempt(self._last_merge_pair, self._last_slots)
            self._forget_merged_slots(self._last_merge_pair)
        elif intent.action == ACTION_PICK_HERO:
            self._transform_target = self._last_transform_slot
            slot = self._last_transform_slot
            target = self._last_slots[slot] if slot is not None and slot < len(self._last_slots) else None
            logger.info("变身目标：格%s（从1计数），识别为%s，设置%s~%s星，剩余%s次，场上：%s",
                        slot + 1 if slot is not None else "?", target,
                        self._transform.min_star, self._transform.max_star, self._remaining_transforms(),
                        "、".join("空" if s is None else f"{s[0]}{s[1] if s[1] is not None else '?'}星"
                                 for s in self._last_slots[:12]))
        elif intent.action == ACTION_TRANSFORM and self._transform_target is not None:
            # 那一格换了个英雄：旧的「某某 3 星」记忆作废。
            self._slot_identities.pop(self._transform_target, None)
            self._joint_observations.pop(self._transform_target, None)
            self._transform_target = None

    def _record_transform_observations(self, slots, stars) -> None:
        previous = getattr(self, "_transform_observations", {})
        current = {}
        for index, (slot, star) in enumerate(zip(slots, stars)):
            # 不用跨帧记忆单独花掉变身次数；连续新识别才可选。
            if slot is None or star is None or star.star != slot[1]:
                continue
            old = previous.get(index)
            current[index] = (slot, min(2, old[1] + 1) if old and old[0] == slot else 1)
        self._transform_observations = current

    def _forget_slot_identities(self) -> None:
        """整盘忘掉——离开战斗、或一局结束时调用。

        布景判定跟着一起清：格子会随着这一局的进程解锁，上一局哪一格是布景对
        下一局不作数。
        """
        self._slot_identities.clear()
        self._transform_observations = {}
        if self._battle_review is not None:
            self._battle_review.reset()
        self._review_cards = []
        self._joint_observations.clear()
        self._unidentified_streak.clear()
        self._scenery_slots.clear()
        self._ever_free_slots.clear()
        self._confirmed_unlocked.clear()
        self._empty_streak.clear()
        self._known_streak.clear()
        self._merge_feedback.reset()
        self._copy_feedback.reset()
        self._last_copy_pair = None
        self._stuck_evidence.clear()
        self._stuck_empty_frames.clear()

    def _forget_merged_slots(self, pair) -> None:
        """合成之后那两格的旧身份全部作废：一个空了，另一个升了星。

        这是记忆机制唯一可能变陈旧的地方，也正是它敢用的理由——能改变格子内容
        的只有合成与召唤，两者都是本程序自己发起的，发起时清掉即可。
        """
        if not pair:
            return
        for index in pair:
            self._slot_identities.pop(index, None)
            self._joint_observations.pop(index, None)

    def _merge_pair_from_slots(
        self,
        slots: list[tuple[str, int | None] | None],
        heroes_on_board: int | None = None,
        unlocked_slots: int | None = None,
    ) -> tuple[int, int] | None:
        """把识别结果交给纯逻辑，**带上按英雄的星级上限与保留数量**。

        单独抽出来是因为这里是配置真正生效的地方：`hero_max_star` /
        `hero_min_keep` 读得出来却没传下去的话，配置写了等于没写，而配置层
        与策略层各自的单测都会是绿的（与之前「动作名对不上区域名」是同一类
        接缝问题）。
        """
        return self._merge_decision_from_slots(
            slots, heroes_on_board=heroes_on_board, unlocked_slots=unlocked_slots
        )[0].pair

    def _merge_decision_from_slots(
        self,
        slots: list[tuple[str, int | None] | None],
        *,
        heroes_on_board: int | None = None,
        unlocked_slots: int | None = None,
        board_full: bool | None = None,
    ) -> tuple[MergeDecision, int | None]:
        """合成决策的**唯一**入口：先纠正已解锁读数，再决策，最后确认破例。

        返回决策与**纠正后**的已解锁格数——日志要打的是实际据以判断的那个数，
        打原始读数会让人对着日志也复现不出决策。

        两道保护都挂在这里而不是各调用点，是因为它们防的正好是「某条路径漏接」：
        `_find_merge_pair`（生产路径）与 `_merge_pair_from_slots`（配置接线用）
        曾经各自直接调 `decide_merge`，只在其中一条上加保护，另一条就会悄悄
        绕过去，而两边的测试都是绿的。
        """
        # 只有明确读到身份／已知星级改变，才重数僵局；None 的动画抖动不算变化。
        evidence = getattr(self, "_stuck_evidence", None)
        if evidence is None:
            evidence = self._stuck_evidence = {}
        changed = False
        had_evidence = bool(evidence)
        for index, slot in enumerate(slots):
            if slot is None:
                continue
            old = evidence.get(index)
            if old is None and had_evidence:
                changed = True
            if old is not None and (
                old[0] != slot[0] or (old[1] is not None and slot[1] is not None and old[1] != slot[1])
            ):
                changed = True
            if old is None or old[0] != slot[0] or slot[1] is not None:
                evidence[index] = slot
        if changed:
            self._stuck_streak = 0
            self._forced_confirmer.reset()
        unlocked = self._unlock_floor.observe(unlocked_slots)
        if board_full is None and unlocked is not None and heroes_on_board is not None:
            # **与僵局判定用同一个数**（纠正后的下界），不能各用各的。
            #
            # 这里原先用的是本帧原始读数，理由是「下界抬高已解锁数会让占用永远
            # 够不着历史最高，规则退化成永不合成」（2026-07-29 10:54 的回归）。
            # 那条理由要求我们相信一个**比历史最大值还小**的读数——而
            # `BoardUnlockFloor` 的全部前提正是「格子只会解锁、绝不会重新锁上，
            # 读少了就是读错了」。同一个读数，僵局那边判定为错、这边却当成真，
            # 两个方向相反的结论出自同一帧，这本身就不自洽。
            #
            # 实机 2026-08-10 15:35:33 的代价：那一帧把已解锁低报成 7（下界是
            # 10），于是「坐满」成立、`merge_only_when_full` 被解除，设了这条
            # 规则的暴风被合掉；而日志印的是纠正后的 `7/10`——看着明明没坐满。
            # 低报正是当前识别层已知的失败形态（空台座被下面那一格的英雄挡住）。
            #
            # 方向也对得上项目一贯的取舍：合成**不可逆**，而判成「没坐满」最多
            # 是这个英雄暂时不合，真锁死了还有僵局通道破例（它用的就是这个数）。
            board_full = heroes_on_board >= unlocked
        board_stuck, stuck_note = self._persistent_stuck(
            heroes_on_board, unlocked_slots, unlocked
        )
        decision = decide_merge(
            slots,
            self._merge_rules,
            heroes_on_board=heroes_on_board,
            unlocked_slots=unlocked,
            board_full=board_full,
            board_stuck=board_stuck,
            stuck_note=stuck_note,
            transforms_remaining=self._remaining_transforms(),
            excluded_pairs=(
                self._merge_feedback.excluded_pairs(slots)
                if hasattr(self, "_merge_feedback") else ()
            ),
        )
        return self._forced_confirmer.confirm(decision), unlocked

    def _remaining_transforms(self) -> int | None:
        value = getattr(getattr(self, "_engine", None), "transforms_remaining", None)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    def _persistent_stuck(
        self,
        heroes_on_board: int | None,
        unlocked_this_frame: int | None,
        floor: int | None,
    ) -> tuple[bool | None, str]:
        """本帧读到坐满、而下界说没满——连着够多帧就按僵局处理。

        **只补僵局这一条出路，`board_full` 一个字不动**：`merge_only_when_full`
        误判成「满」会合掉一对使用者明确不想合的（不可逆），而僵局破例之前先在
        合法候选里挑过一轮，走到破例那一步时本来就什么都做不了了。

        返回 `(None, "")` 表示「照原样按下界判」——**不是** `(False, ...)`：
        写死成 False 会把下界本来就成立的僵局也一起关掉。
        """
        if heroes_on_board is None or unlocked_this_frame is None or floor is None:
            self._stuck_streak = 0
            return None, ""
        本帧坐满 = (
            unlocked_this_frame < BOARD_SLOT_COUNT
            and heroes_on_board >= unlocked_this_frame
        )
        if not 本帧坐满 or heroes_on_board >= floor:
            # 后半句：下界本来就说坐满，走原路，一帧都不用等。
            self._stuck_streak = 0
            return None, ""
        self._stuck_streak += 1
        if self._stuck_streak < PERSISTENT_STUCK_FRAMES:
            return None, ""
        return True, (
            f"连着 {self._stuck_streak} 帧读到坐满 "
            f"{heroes_on_board}/{unlocked_this_frame} 格——下界 {floor} 更高，"
            "期间未读到明确的英雄或星级变化，按坐满算以免整局锁死"
        )

    def _collect_invite_sample(self, frame: Image.Image, state: str) -> None:
        """认出「战斗邀请」弹框时存一帧，用来攒难度层的字模素材。

        **一次弹框只存一张**：弹框会停留好几帧，按帧存就是几十张一模一样的图。
        标记在离开弹框时清掉——下一次弹出来的层数可能不同，那正是要攒的东西。

        与 `未识别页面` 共用同一套滚动清理（`_max_unknown_captures`）：诊断素材
        不该无限堆盘。存盘失败**不打断流程**，攒素材是附带功能。
        """
        if self._invite_capture_dir is None:
            return
        if state != "BATTLE_INVITE_DIALOG":
            self._captured_this_invite = False
            return
        if self._captured_this_invite:
            return
        self._captured_this_invite = True
        try:
            directory = Path(self._invite_capture_dir)
            directory.mkdir(parents=True, exist_ok=True)
            # 同秒撞名就往后加序号，别静默覆盖——素材的价值全在「不同的层」，
            # 而覆盖掉的那张恰恰可能是唯一一张带着某个层的（与战斗留档同一条）。
            base = f"{time.strftime('%Y%m%d_%H%M%S')}_战斗邀请"
            path = directory / f"{base}.png"
            serial = 2
            while path.exists():
                path = directory / f"{base}_{serial}.png"
                serial += 1
            frame.save(path)
            logger.info("已留档一张战斗邀请弹框（攒难度层字模用）：%s", path)

            existing = sorted(directory.glob("*.png"), key=lambda p: p.stat().st_mtime)
            for stale in existing[: max(0, len(existing) - self._max_unknown_captures)]:
                stale.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001 - 攒素材失败不该影响主流程
            logger.warning("留档战斗邀请弹框失败（不影响本局）：%s", exc)

    def _recognition_diagnostic(self, state: str) -> str:
        from wechat_helper.version import __version__

        detection = self._tracker.last_detection
        width, height = self._client_size
        lines = [
            f"页面识别诊断：版本={__version__}；暂停原因={self._controller.last_action}；"
            f"已确认={state}；单帧={detection.state}；置信度={detection.confidence:.3f}；"
            f"实际画面={width}x{height}；参考={REFERENCE_CLIENT_SIZE[0]}x{REFERENCE_CLIENT_SIZE[1]}",
        ]
        try:
            describe = getattr(self._tracker, "diagnostic_lines", None)
            details = describe() if callable(describe) else []
            if isinstance(details, (list, tuple)):
                lines.extend(str(line) for line in details[:3])
        except Exception as exc:
            lines.append(f"锚点诊断不可用：{type(exc).__name__}: {exc}")
        return "\n".join(lines)

    def _save_unknown_frame(self, frame: Image.Image, state: str) -> None:
        """把导致暂停的那一帧存盘，并按上限滚动清理。绝不因存盘失败而中断流程。"""
        if self._unknown_capture_dir is None:
            return
        try:
            directory = Path(self._unknown_capture_dir)
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / f"{time.strftime('%Y%m%d_%H%M%S')}_{state}.png"
            frame.save(path)
            logger.info("已保存现场画面：%s", path)
            try:
                path.with_suffix(".txt").write_text(self._recognition_diagnostic(state) + "\n", encoding="utf-8")
            except Exception as exc:
                logger.warning("现场截图已保存，诊断文字保存失败：%s", exc)

            existing = sorted(directory.glob("*.png"), key=lambda p: p.stat().st_mtime)
            for stale in existing[: max(0, len(existing) - self._max_unknown_captures)]:
                stale.unlink(missing_ok=True)
                stale.with_suffix(".txt").unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001 - 存盘失败不该影响主流程
            logger.warning("保存现场画面失败：%s", exc)

    def _log_intent(self, intent: ActionIntent, state: str) -> None:
        """产生动作意图时记一条明细；同一意图连续重复时不刷屏。

        引擎每帧都会产生同一个意图（页面没变，该做的事就没变），执行器再按
        冷却节流。若每帧都记，一秒钟就是四五条同样的话，真正的信息会被淹没。

        **走明细而不是结果**：它后面紧跟着「动作「X」结果：executed」，那一条
        才是使用者要的。意图发出去了、还没发出去，对看日志的人是同一件事——
        除非要查「为什么点了没反应」，而那时把「详细日志」打开就有。
        """
        key = (intent.action, state)
        if key == self._last_logged_intent:
            logger.debug("动作意图（重复）：%s", intent.action)
            return
        self._last_logged_intent = key
        detail(
            "产生动作意图：%s（页面 %s，置信度 %.3f）", intent.action, state, intent.confidence
        )

    def _sync_play(self, state: str) -> None:
        """该打哪一种就换到哪一种：今天宠物币没打满打保卫宠物，打满打合作。

        只在还没开局的页面上换（`pet_mode.SWITCH_SEAMS`），跨天时组好的队照打。
        """
        if not self._play_kits or state not in pet.SWITCH_SEAMS:
            return
        wanted = not self._team_engine().pet_coins_full
        if wanted != self._pet_mode:
            logger.info("换玩法：接下来打%s", "保卫宠物" if wanted else "合作模式")
            self._apply_play(wanted)

    def _apply_play(self, is_pet: bool) -> None:
        """整套换玩法：识别器、点击坐标、合作专属的那几样开关。"""
        kit = self._play_kits[is_pet]
        self._pet_mode = is_pet
        self._coins_full_streak = 0
        self._detector = kit.lobby_detector
        self._member_waiting_detector = kit.member_detector
        self._stamina = kit.stamina
        self._stamina_detector = kit.stamina_detector
        self._ticket_detector = kit.ticket_detector
        self._coop_ticket_detector = kit.coop_ticket_detector
        self._point_source = kit.point_source
        if self._client_size is not None:
            # 还没见过画面时不用算：首帧的 `sync_client_size` 会按当前这套算。
            self._executor.update_click_points(kit.point_source(self._client_size))
        accept = getattr(self._engine, "set_accept_battle_invite", None)
        if accept is not None:
            accept(kit.accept_battle_invite)
        self._team_engine().set_play(
            is_pet,
            claim_double_reward=kit.claim_double_reward,
            difficulty_layers=kit.difficulty_layers,
            stamina=kit.stamina,
        )

    def _check_pet_coins(self, frame: Image.Image, state: str, confidence: float):
        """宠物大厅上看一眼今日宠物币。打满就告诉引擎；头一帧读到打满先按住不动
        （返回这一帧的报告），免得还没确认就把「邀请」点出去了。"""
        full = pet.read_coins_full(frame)
        if full is not True:
            self._coins_full_streak = 0
            if full is None:
                detail("宠物币那一行这一帧没读出来，按没打满处理")
            return None
        self._coins_full_streak += 1
        if self._coins_full_streak < 2:
            return TickReport(state=state, confidence=confidence, note="宠物币像是打满了，再确认一帧")
        self._team_engine().mark_pet_coins_full()
        return None

    def _check_pet_helper_cap(self, frame: Image.Image) -> None:
        """宠物结算页写着「今日已帮打N次，无法获得非首通奖励」：队员帮打的次数用完了，
        再打拿不到宠物币，就当「今日宠物币已满」处理，当天改打合作，明天再回来。

        只在开了「先打保卫宠物」时看（没开就没有两套玩法可换）。"""
        if not self._play_kits or not pet.read_helper_cap(frame):
            return
        engine = self._team_engine()
        if not engine.pet_coins_full:
            logger.info("宠物结算页提示帮打次数已用完（拿不到非首通奖励）")
        engine.mark_pet_coins_full()

    def _check_captain_tickets(self, frame: Image.Image, state: str) -> None:
        """合作券（队长票）不够就别再当队长了。

        **只在当队长时查**：队员不花这个（`MEMBER_WAITING` 那页写着「合作券由
        队长提供」），对队员而言这个数是别人的账本。

        读数只在 `TICKET_STATES` 那四页读得出，而那四页恰好覆盖了队长开局前的
        必经之路（`COOP_IDLE`/`TEAM_LOBBY_EMPTY`）——闸门因此放得进「这一局还
        没投入任何东西」的位置。
        """
        if (
            self._ticket_detector is None
            or self._ticket_gate is None
            or self._role_switched
            or state not in TICKET_STATES
        ):
            return
        engine = self._team_engine()
        if engine is None or engine.team_mode is not TeamMode.CAPTAIN_RECRUIT:
            return
        if not self._ticket_gate.observe(self._ticket_detector.read(frame)):
            return

        self._role_switched = True
        if self._can_demote_to_member:
            self.apply_role(TeamMode.MEMBER_JOIN)
            logger.info(
                "合作券（队长票）不够了：本次运行不再当队长，改当队员去蹭别人的队"
                "（队员不花这个，票券恢复后重启即可再当队长）"
            )
            return
        engine.bar_captain(
            "合作券（队长票）不够了，而配置里没开「当队员」：合作模式先停手，"
            "日常任务照常做（票券恢复后重启即可再当队长）"
        )

    def _check_role_limits(self, state: str) -> None:
        """按角色的「每天最多局数」收手：当前路线打满了就不再匹配合作战斗。

        **只在「这一局还没投入任何东西」的页面查**（首页、主城、待机页、空大厅、招募频道），
        战斗中、等队友、结算页一律不动——票与体力在开局时就扣掉了，中途离开白赔。

        - 当队长打满、配置里还开着「当队员」且队员还没满 → 改当队员；
        - 其余打满 → 不再匹配，由路由转入日常任务，主循环继续运行；
        - 因局数降成队员的，跨天队长局数清零后自己转回队长（合作券不够那条降级
          仍是本次运行内不可逆的，不在这里转回）。
        """
        if state not in _ROLE_LIMIT_SEAM_STATES:
            return
        engine = self._team_engine()
        progress_for = getattr(engine, "progress_for", None)
        if progress_for is None:
            return
        mode = engine.team_mode
        captain = progress_for(TeamMode.CAPTAIN_RECRUIT)
        member = progress_for(TeamMode.MEMBER_JOIN)
        if (
            self._limit_demoted
            and not self._role_switched
            and mode is TeamMode.MEMBER_JOIN
            and self._play_as_captain
            and captain is not None
            and not captain.reached_limit
        ):
            self._limit_demoted = False
            self.apply_role(TeamMode.CAPTAIN_RECRUIT)
            logger.info("新的一天，队长局数已清零：转回当队长")
            return
        if self._pet_mode:
            # 保卫宠物不受每天局数管（上面那段跨天转回队长照常做）。
            return
        current = captain if mode is TeamMode.CAPTAIN_RECRUIT else member
        if current is None or not current.reached_limit:
            self._limit_wait_logged = None
            return
        if (
            mode is TeamMode.CAPTAIN_RECRUIT
            and self._can_demote_to_member
            and member is not None
            and not member.reached_limit
        ):
            self._limit_demoted = True
            self.apply_role(TeamMode.MEMBER_JOIN)
            logger.info(
                "队长今日已打满 %s 局：不再当队长，改当队员（队员 %s 局）",
                captain.describe(), member.describe(),
            )
            return
        role = "队长" if mode is TeamMode.CAPTAIN_RECRUIT else "队员"
        key = (mode, current.describe())
        if getattr(self, "_limit_wait_logged", None) != key:
            logger.info("%s今日已打满 %s 局：不再匹配合作战斗，日常任务照常运行，跨天自动恢复", role, current.describe())
            self._limit_wait_logged = key

    def _team_engine(self):
        """底下那台合作模式引擎。生产环境隔着一层 `EngineRouter`。"""
        return getattr(self._engine, "team_engine", self._engine)

    def apply_role(self, team_mode: TeamMode) -> None:
        """整套换角色：合成规则 + 技能优先级 + 坐骑波次 + 路线。

        **换角色只能走这一个入口。** 这几样都是加载期按 `team_mode` 解析好的
        （`config._active_role`），漏接任何一项都不会报错——`merge_rules` 就这么
        漏过一次：实机上当队员时整局用队长的合成规则，而 `--check` 与运行日志
        还都照着队长那份印，「改了配置没反应」连个能看的线索都没有。
        """
        role = "队员" if team_mode is TeamMode.MEMBER_JOIN else "队长"
        settings = self._role_settings.get(role)
        engine = self._team_engine()
        if settings is None or engine is None:
            logger.warning("换角色到「%s」失败：没拿到那个角色的设置，维持原样", role)
            return
        self._merge_rules = settings.merge_rules
        engine.apply_role(
            team_mode,
            skill_priorities=settings.skill_priorities,
            mount_plan=settings.mount_plan,
            mechanism_plan=settings.mechanism_plan,
        )

    def _start_archive_round(self, state: str) -> None:
        """回到大厅／主城那一下 = 上一局结束，留档名额重新开始。

        **边沿触发**：那几页会停留几十帧，每帧重置的话「每局每类一张」就退化成
        「每帧一张」，而顶栏数字读不出恰恰只发生在那几页上。
        """
        if self._archive is None:
            return
        outside = state in OUT_OF_BATTLE_STATES
        if outside and not self._archive_outside_battle:
            self._archive.new_round()
        self._archive_outside_battle = outside

    def _log_state_change(self, state: str, confidence: float) -> None:
        """页面状态发生变化时记一条明细；同一状态持续时不刷屏。

        走明细的理由与上面一条相同：一局里页面切换几十次，而使用者关心的是
        「这一局怎么样了」，不是「现在停在哪一页」。查识别问题时才需要它。
        """
        if state == self._last_logged_state:
            return
        self._last_logged_state = state
        detail("页面状态：%s（置信度 %.3f）", state, confidence)

    def _log_outcome(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        if outcome in _SUCCESS_OUTCOMES:
            logger.info("动作「%s」结果：%s", intent.action, outcome.value)
            return

        detail = self._executor.log[-1].detail if self._executor.log else ""
        if outcome is ActionOutcome.REJECTED_COOLDOWN:
            # 冷却是正常的流控，不是异常：上层每帧都产生同一意图，执行器按
            # 冷却节流本就是设计如此。记成警告会让使用者习惯性忽略 WARNING，
            # 真出问题时反而看不见——实机首跑时就正是这样被误判为「失败」。
            logger.debug("动作「%s」处于冷却期，跳过本帧", intent.action)
            return
        logger.warning("动作「%s」被拒绝：%s（%s）", intent.action, outcome.value, detail)

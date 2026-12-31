# -*- coding: utf-8 -*-
"""组队工作流引擎：主城 → 组队大厅 → 发出邀请 → 队友加入 → 发起挑战。

**组队路线是单选参数**：本模块目前实现的是
`config.TeamMode.CAPTAIN_RECRUIT`——自己当队长去拉野区队友，这只是若干
可能路线中的一条。路线取自 `config/runtime.json` 的 `team_mode`，由
:meth:`TeamWorkflowEngine._decide` 统一分派；将来要支持别的路线（例如加入
他人已开的队伍、与固定好友组队），在 `TeamMode` 中新增成员、在 `_decide`
中加分支、再实现对应的 `_decide_*` 方法即可，无需改动现有路线。

本模块实现 Task 5～6 的范围：从主城点击「合作模式」开始，经过合作模式待机、
空组队大厅、邀请列表（「发布招募」「一键邀请」各成功执行一次），到队友加入后
点击「挑战」为止。更靠后的战斗、强化选择、宝箱结算等阶段留给后续任务
（Task 7/8/9）在此基础上扩展 :meth:`TeamWorkflowEngine._decide`（或新增
专门的引擎类）。

队友是否已加入、能否发起挑战的判断本身是纯逻辑，放在
`wechat_helper.policy.team_policy`（不含任何图像识别代码，可无图测试）；
本模块只负责把该决策接到状态机上并产生动作意图。

与 `wechat_helper.actions` 的分工延续 Task 4 定下的原则——:class:`TeamWorkflowEngine`
**只产生动作意图，绝不直接点击**：

- :meth:`TeamWorkflowEngine.step` 输入"当前已确认的页面状态"（通常来自
  `wechat_helper.workflow.WorkflowStateTracker.observe` 的返回值）及其置信度，
  输出下一步应执行的 :class:`~wechat_helper.actions.ActionIntent`（或 ``None``
  表示本帧无需任何动作）；
- 真正是否点击、何时点击，仍然完全由
  `wechat_helper.actions.ActionExecutor` 的安全门控决定——调用方应在每次
  `step` 返回后，先用 `engine.current_state`/`engine.state_version` 调用
  `ActionExecutor.confirm_state`，再把返回的意图（若非 ``None``）交给
  `ActionExecutor.execute`，最后把执行结果通过
  :meth:`TeamWorkflowEngine.notify_result` 回填给引擎——幂等标志只在
  确认成功后置位，动作被门控拒绝时下一次 `step` 会重新产生同一意图；
- 未知页面（`UNKNOWN_STATE`）或置信度低于 `min_confidence` 时，一律调用
  注入的 `RuntimeController.pause` 暂停并返回 ``None``，绝不产生点击意图
  （"宁可暂停不可盲点"，与 `ActionExecutor` 的既有原则保持一致）。

组队规则（对应计划正文"组队规则"一节，全部由本模块负责）：

1. 同一局最多**成功执行**一次「发布招募」和一次「一键邀请」——由
   :class:`TeamSessionVariables` 的 `recruit_published`/`bulk_invited`
   幂等标记保证；标记只在调用方通过 :meth:`TeamWorkflowEngine.notify_result`
   回填 `EXECUTED`/`DRY_RUN` 结果后置位，动作被拒绝或结果未回填时
   下一次 `step` 会重新产生同一意图（重试），重试期间的重复点击风险由
   `ActionExecutor` 的冷却门控兜底；
2. 两个邀请动作都完成后进入等待阶段，若等待时长超过 `invite_timeout_seconds`
   （可配置，默认 30 秒）仍未离开 `INVITE_DIALOG` 状态，**清掉两个幂等标记并
   重新邀请一轮**（见 `_decide_invite_dialog` 末尾），不暂停。
   早期实现是在这里 `pause("pause_invite_timeout")`，但等不到野队队友是常态而
   不是异常：暂停等于每次没人来都要人工按一次 F8 恢复，而挂机的前提就是人不在
   电脑前。重新邀请是唯一能自己走下去的处理方式；轮数记进日志，真出问题时从
   「第 N 轮邀请」的增长看得出来；
3. `TEAM_READY` 状态下只有 `team_policy.decide_challenge` 返回 `CHALLENGE`
   （队友已加入、挑战按钮可用、票券数量大于零）时才产生点击「挑战」的意图，
   同样一局只成功执行一次（`challenge_started`）；票券为 0 或未识别时暂停
   （`pause_no_challenge_ticket`/`pause_ticket_unknown`），绝不消耗下一张
   挑战票；缺少大厅快照时暂停（`pause_team_snapshot_missing`）而非空转；
4. 不按昵称筛选队友，任何加入的玩家都接受（见 `team_policy` 模块说明）；
5. `BOSS_CHEST` 状态下不判断奖励是否还在滚动，也不点宝箱本身：宝箱会自动
   拾取并自动滚动、2~3 秒后自停，届时点宝箱外空白处即可关闭。滚动期间点击
   无害（只是关不掉），因此按固定间隔重试比做多帧差分简单，且少一处误判源；
6. 胜利结算只点「返回」，绝不点同页的「双倍奖励」（后者会额外消耗次数，
   已列入 `actions.FORBIDDEN_CLICK_ACTIONS`）；**失败结算走同一条路**——也点
   「返回」接着打下一局（票在开局时已扣，停下来保不住任何东西），但无论开关
   如何都不领双倍奖励。离开这两页中的任何一页即视为一局结束，自动重置本局
   会话变量并记一笔当日局数，使下一局能重新发布招募与发起挑战；
7. 每局（引擎观测到状态重新回到 `MAIN_CITY`，离开结算页，
   或调用方显式调用
   :meth:`TeamWorkflowEngine.reset_session`）必须重置
   `recruit_published`/`bulk_invited`/`challenge_started`/`summon_count`/
   `slot_unlocked`/`upgrade_refresh_used` 与英雄棋盘快照占位 `board_snapshot`。

`state_version`：本引擎自行维护一个随"已确认状态发生变化"单调递增的版本号
（而不是依赖上游截图帧号），每次产生的 `ActionIntent` 都携带该版本号；
调用方把同一版本号传给 `ActionExecutor.confirm_state`，即可复用 Task 4
"状态切换后旧动作立即失效"的过期意图丢弃机制。
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable, Mapping
import logging
from datetime import date
import time

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome, ACTION_UNKNOWN_EDGE_BLANK
from wechat_helper.unknown_recovery import UnknownEdgeRecovery
from wechat_helper.config import TeamMode
#: 左下返回箭头是**三处共用的同一颗**（合作模式待机页、组队大厅、矿区页），
#: 所以只登记一个动作名、一处坐标，权威在 `daily_workflow`。
from wechat_helper.daily_workflow import ACTION_BACK_ARROW, ACTION_CLOSE_MODE_SELECT
from wechat_helper.log_detail import detail
from wechat_helper.page_signatures import UNKNOWN_STATE
from wechat_helper.policy.battle_policy import BattleSnapshot, choose_battle_action
from wechat_helper.policy import spend_policy
from wechat_helper.policy.spend_policy import SpendPacer
from wechat_helper.policy.mount_policy import MountSnapshot, should_release
from wechat_helper.policy.mechanism_policy import MechanismPlan, MechanismTracker
from wechat_helper.policy.transform_policy import (
    MAX_TRANSFORMS_PER_BATTLE,
    HeroDetailSnapshot,
    panel_disagrees,
)
from wechat_helper.policy.stamina_policy import (
    STAMINA_PER_BATTLE,
    STAMINA_PER_DOUBLE_REWARD,
)
from wechat_helper.policy.skill_policy import SkillChoice, SkillPriority, choose_skill
from wechat_helper.policy.team_policy import (
    ChallengeDecision,
    TeamLobbySnapshot,
    decide_challenge,
)
from wechat_helper.invite_dialog_detector import InviteTab
from wechat_helper.policy.captain_invite_policy import (
    CaptainInviteAction,
    InviteProgress,
    next_captain_invite_action,
)
from wechat_helper.policy.result_policy import (
    ResultAction,
    ResultSnapshot,
    next_result_action,
)
from wechat_helper.policy.member_policy import (
    MemberWaitingSnapshot,
    RecruitSnapshot,
    difficulty_filter_applies,
    layers_still_to_tick,
    next_layer_to_tick,
    scroll_direction,
    should_press_ready,
)
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_blacklist import DEFAULT_BLACKLIST_SECONDS, TeamBlacklist

logger = logging.getLogger(__name__)

#: 首页状态下点击底部导航「领地」回到主城——误操作后的兜底恢复动作。
#: 注意：领地页（MAIN_CITY）的同一格显示的是「返回」，点下去会退回首页，
#: 因此该动作只在确认处于 HOME 时才产生。
ACTION_RETURN_TO_TERRITORY = "领地按钮"
#: 主城状态下点击"合作模式"入口，对应 config/regions.json 中的同名区域。
ACTION_ENTER_COOP_MODE = "主城合作模式入口"
#: 游戏 2026-09 更新后，点「合作模式」入口不再直接进待机页，先弹「模式选择」框
#: （左「合作模式」／右「保卫宠物」）。**点左侧那张**才是原来的合作挑战待机页。
#:
#: 与竞技场那个框的左侧卡片坐标相同，却是两个动作名：两个框上是两张不同的卡，
#: 日志上要说得出点的是哪一张。
ACTION_PICK_COOP_MODE = "模式选择合作模式卡片"
#: 战斗中弹出的「单卡浮窗」（套装徽标集满后那张紫色标题条的大卡）。**点一下才会
#: 消失**，所以点卡片正中。使用者 2026-09-11：「发现单卡的就先点一下再说」。
ACTION_DISMISS_SINGLE_CARD = "单卡浮窗点击"
#: 战斗中掉线后的「多次重连失败，是否继续重连？」提示框：点「确定」继续重连。
ACTION_CONFIRM_RECONNECT = "重连确定"
#: 变身术三步：战斗页点那一格英雄（坐标现算）→ 英雄详情页点「变身术」（坐标现量）
#: → 不变的时候点空白处关面板（固定坐标，登记在 regions.json）。
ACTION_PICK_HERO = "点英雄准备变身"
ACTION_TRANSFORM = "变身术"
ACTION_CLOSE_HERO_DETAIL = "英雄详情空白处"
#: 点了英雄之后，面板最多等几帧还没出来就放弃这一局的变身。
#: **不重点同一格**：面板要是正在出来，再点一次可能把它关掉，开开关关没完。
TRANSFORM_WAIT_FRAMES = 3
#: 点了英雄之后连着几帧认不出页面，就点战场空白处把面板关掉（保底，见
#: `_handle_unknown_state`）。取 2 而不是 1：换页途中本来就常有一帧认不出。
TRANSFORM_UNKNOWN_FRAMES = 2
#: 保卫宠物玩法：「模式选择」框的右侧卡片、招募频道三页签中间那个。
ACTION_PICK_PET_MODE = "模式选择保卫宠物卡片"
ACTION_SELECT_PET_TAB = "招募频道宠物页签"
#: 停在这几页上＝站在另一种玩法的大厅，没投入任何东西，退出去走对的入口。
#: 合作玩法下是 `PET_LOBBY_EMPTY`，保卫宠物玩法下是改写出来的 `OTHER_MODE_LOBBY`。
OTHER_LOBBY_STATES = frozenset({"PET_LOBBY_EMPTY", "OTHER_MODE_LOBBY"})
#: 另一种玩法的组队中页面：只可能是人手动进去的，什么都不点。
OTHER_TEAM_STATES = frozenset({"PET_TEAM_READY", "PET_MEMBER_WAITING", "OTHER_MODE_TEAM"})

#: 招募频道底部「合作模式 / 保卫宠物」切换条上的「合作模式」那一半（游戏 2026-09
#: 更新后才有）。保卫宠物亮着时先点它，列表里才是合作模式的队伍。
ACTION_SELECT_COOP_TAB = "招募频道合作模式页签"
#: 招募频道里切页签的保底：`TAB_SWITCH_WINDOW_SECONDS` 秒内切满 `TAB_SWITCH_LIMIT` 次
#: 还没稳住（游戏自己把页签跳走、或点位与实际页签对不上），就退出招募频道重进，
#: 不再无限来回切（实机视频 2026-12-24：合作模式 ↔ 共战蛇妖每秒一次）。
TAB_SWITCH_LIMIT = 6
TAB_SWITCH_WINDOW_SECONDS = 30.0
#: 合作模式待机页点击"开始挑战"，对应 config/regions.json 中的
#: "合作模式开始挑战" 区域。
ACTION_START_CHALLENGE = "合作模式开始挑战"
#: 合作待机页左上角那个「可领取」图标（有票可领时右上角挂一颗红点）。
#: **使用者 2026-10-06 要的**：不管当队长还是队员，路过时顺手领掉。
ACTION_CLAIM_COOP_TICKET = "合作券领取"
#: 点完「可领取」直接弹「恭喜获得」（一张合作券），点空白处关闭。落点按截图挑的：
#: 在中间那道阶梯上，既不压任何按钮，万一弹框已经自己消失了也落在空处。
ACTION_CLOSE_COOP_TICKET_REWARD = "合作券领取成功空白处"
#: 每天第一次进保卫宠物弹的「本周Buff」，点「知道了」关掉。
ACTION_CLOSE_PET_BUFF = "保卫宠物Buff知道了"
#: 点了红点还在、说明那一下没起作用，最多连点这么多次就不再点。**看见没有红点才清零**
#: （正面证据），不拿「离开过这一页」当清零——页面来回切是常态，那样会把预算清成摆设。
MAX_COOP_TICKET_CLICKS = 3

#: 点了「挑战」之后页面还停在组队页超过这么多秒，就认为那一下没开成，放开「本局已点过
#: 挑战」的标记再点一次。**使用者 2026-10-06 要的兜底**：队友在开打前退出、又换了人进来，
#: 那个一次性标记一直挂着，程序从此一动不动（实机 23:22）。
#:
#: 取 10 秒：点下去到进战斗页通常 3~6 秒（含载入），页面仍是组队页 10 秒以上，战斗肯定
#: 没开。**重复点的代价有上限**——真在载入时页面已经不是组队页，这条兜底碰不到。
CHALLENGE_RETRY_SECONDS = 10.0
#: 一支队伍里最多这么重试几次，之后不再点（点不动就是别的原因，别永远点下去）。
MAX_CHALLENGE_RETRIES = 2
#: 空组队大厅点击"邀请"卡片以打开邀请列表弹窗。
ACTION_OPEN_INVITE_LIST = "组队邀请入口"
#: 邀请列表弹窗中点击"发布招募"按钮。
ACTION_PUBLISH_RECRUIT = "发布招募"
#: 邀请列表弹窗中点击"一键邀请"按钮。
ACTION_BULK_INVITE = "一键邀请"
#: 发完邀请后关掉邀请弹窗（右上角 ✕）。
#:
#: **必须关**：弹窗会盖住组队大厅，不关掉就看不见队友有没有进来——引擎会
#: 一直停在 `INVITE_DIALOG`，永远等不到 `TEAM_READY`。
ACTION_CLOSE_INVITE_DIALOG = "邀请弹窗关闭"

#: 组队邀请窗的两个页签。**两页要做的事完全不同**——推荐页发公开招募（发布招募 +
#: 一键邀请），好友页做工会／好友／指定好友——所以是两个页面状态，不是一个签名
#: 罩两种版式（那种做法刚在结算页翻过车）。
#:
#: 两页共用弹框标题与右边那颗「一键邀请」，唯一的区分度是左边那颗按钮，因此两个
#: 签名都要求**三个锚点全中**；少一个就会互相罩住。
INVITE_DIALOG_STATES = frozenset({"INVITE_DIALOG", "INVITE_DIALOG_FRIENDS"})

#: 好友页签那三种招募方式的动作。前三个是固定坐标（要在 `runner.build` 的
#: `clickable` 里登记），后两个的坐标由视觉层现场给（`CLICK_AT`/`DRAG`），
#: 与招募频道那个「加入」同一条。
ACTION_OPEN_FRIENDS_TAB = "邀请窗好友页签"
ACTION_GUILD_RECRUIT = "公会招募"
ACTION_INVITE_FRIENDS = "好友一键邀请"
ACTION_INVITE_NAMED_FRIEND = "邀请指定好友"
ACTION_SCROLL_FRIEND_LIST = "好友列表拖动"

#: 队友进来了却迟迟不准备时，把他请离、重新招一个。
#:
#: 彩虹层要队员先点「准备」，队长才点得动「挑战」。等不到准备时既不能干等
#: （这一局就废在这儿了），也不能盲点挑战（那颗按钮是灰的，点了没反应而且
#: 没有点击预算，会一直点下去）。请离之后页面退回待邀请页，重新邀请一轮。
ACTION_KICK_TEAMMATE = "请离按钮"

#: 彩虹层结算页上自己头像下面那个宝箱。**不先开它，点「返回」没有任何反应。**
#: 落点由 `ResultDetector` 现场量，不查表。左右两侧共用同一个动作名——
#: 究竟点的是哪一侧记在 `ActionIntent.reason` 里（见 `_CHEST_REASON_LEFT`/
#: `_CHEST_REASON_RIGHT`），供 `notify_result` 区分该给哪一侧的幂等标记
#: 置位，与 `ACTION_TICK_DIFFICULTY_LAYER` 把层名塞进 `reason` 同一个路数。
ACTION_OPEN_RESULT_CHEST = "结算宝箱"
#: 结算页队友头像右侧的点赞大拇指（合作、保卫宠物都有），落点由 `ResultDetector` 现场量。
#: 点一下即点赞，之后等 `LIKE_SETTLE_SECONDS` 再点「返回」（使用者 2026-12-21）。
ACTION_LIKE_TEAMMATE = "点赞队友"
LIKE_SETTLE_SECONDS = 3.0
#: 开箱意图的 `reason`：标出点的是哪一侧。**不先开箱，点「返回」没有任何
#: 反应**——这句话本身也说给看日志的人听。
_CHEST_REASON_LEFT = "先开左边宝箱，不然点返回没反应"
_CHEST_REASON_RIGHT = "先开右边宝箱，不然点返回没反应"

#: 「返回」点了没反应时，隔多久再试一次。
#:
#: 开箱之后有约 5 秒动画，动画没跑完「返回」是点不动的。连着点毫无意义，
#: 只会把点击预算烧在动画上。
RESULT_RETURN_RETRY_SECONDS = 2.0
#: 试满这么多次就说一句「多半是开箱卡住了」。
#:
#: **说完不暂停**，继续按同样的节奏试：一局都打完了却停在结算页上，挂机就断了；
#: 而这一页除了「返回」也没有别的出路。说出来是为了让人看日志时知道卡在哪。
MAX_RESULT_RETURN_ATTEMPTS = 3

#: 结算宝箱：确认点成功之后，隔多久才允许再产生下一次开箱意图。
#:
#: 原先这里**没有任何节流**：只要这一帧还看得见箱子（`chest_point` 非
#: `None`）就每帧产生一次开箱意图，实机连点了几十次直到卡死——同一类故障
#: 与「返回」一模一样（RESULT_RETURN_RETRY_SECONDS 那道闸），只是这里连闸
#: 都没有。真正的幂等靠 `TeamSessionVariables.chest_opened_left/right`
#: （见下），这道节流防的是「一侧刚点成功、还没轮到点另一侧」那几帧之间
#: 的抢跑——**计时点只认确认成功的点击**，门控拒绝不占用它（下一帧照样
#: 能立刻重试，见 `notify_result`）。
RESULT_CHEST_RETRY_SECONDS = 2.0
#: 结算宝箱点满这么多次还没成功就说一句「多半是卡住了」。
#:
#: **说完不暂停**，理由与 `MAX_RESULT_RETURN_ATTEMPTS` 一致：这一页除了
#: 先开箱再返回没有别的出路，一局都打完了停在这儿等于挂机断掉。
MAX_RESULT_CHEST_ATTEMPTS = 3

#: 左右两个宝箱都确认开完之后，等这么久再判断「返回」（或「双倍奖励」）。
#:
#: 使用者实测：开箱有 5~10 秒动画，动画没跑完时页面点不动。这道闸与
#: `RESULT_RETURN_RETRY_SECONDS`（点了「返回」没反应，隔多久再点一次）
#: 是两件事：那道闸防的是**连续点返回**，这道闸防的是**还没点过返回、
#: 但箱子刚确认开完**的第一下——不等够时间，第一次点返回大概率正落在
#: 动画播放中间，跟原先「不先开箱就点返回」一样点了没反应。
#:
#: **它同时决定战斗留档拍到的是开没开的箱子**：留档存的就是「决定点返回」
#: 的那一帧（`runner._record_battle_result`），两件事共用这一个时刻。
#:
#: **5 秒 → 10 秒（2026-08-13）。** 实机 `战斗记录/2026-08-13/` 那 14 张里，
#: 4 张彩虹层**全部**拍到没开的箱子，与 `用户游戏截图/彩虹关卡胜利结算，
#: 需要先开宝箱.png` 长得一模一样。**算下来自己那个箱子当时只等到 7 秒**：
#: 这个闸从**最后一次**开箱点击（右箱）起算，而右箱被 `RESULT_CHEST_RETRY_SECONDS`
#: 推后 2 秒，所以左箱只多拿到那 2 秒。使用者给的区间是 5~10 秒，保险取上界。
#: 有测试钉住「左箱从点下去到留档 ≥ 10 秒」——钉的是那个真实间隔而不是这个
#: 字面值，这里与那 2 秒节流任何一个被改小都会红。
#:
#: 代价是每一局彩虹层多停 5 秒；非彩虹层不受影响（`_chest_settled_at` 一直
#: 是 `None`，这道闸天然不生效）。
RESULT_CHEST_SETTLE_SECONDS = 10.0

#: 好友列表连着这么多帧一模一样就当拖到底了。
#:
#: **三帧而不是一帧**：拖动之后画面未必立刻刷新（惯性滚动、点击后等待恰好落在
#: 动画中间），一帧相同就收手会把正常滚动误判成卡住。与难度弹框同一条。
MAX_FRIEND_SCROLL_REPEATS = 3

#: 策略层的动作 → 本模块的动作名。**只列固定坐标那几个**；指定好友与拖列表的
#: 坐标由视觉层现场给，在 `_decide_invite_dialog` 里单独处理。
_INVITE_ACTION_NAMES = {
    CaptainInviteAction.PUBLISH_RECRUIT: ACTION_PUBLISH_RECRUIT,
    CaptainInviteAction.BULK_INVITE: ACTION_BULK_INVITE,
    CaptainInviteAction.OPEN_FRIENDS_TAB: ACTION_OPEN_FRIENDS_TAB,
    CaptainInviteAction.GUILD_RECRUIT: ACTION_GUILD_RECRUIT,
    CaptainInviteAction.INVITE_FRIENDS: ACTION_INVITE_FRIENDS,
    CaptainInviteAction.CLOSE: ACTION_CLOSE_INVITE_DIALOG,
}
#: 队友已加入、票券充足后点击底部"挑战"按钮发起战斗。
ACTION_START_BATTLE = "挑战按钮"
#: Boss 宝箱页点击宝箱区域外的空白处关闭——游戏自身的提示就是「点击空白处关闭」。
ACTION_CLOSE_CHEST = "宝箱关闭空白区"
#: 胜利结算页点击"返回"回到组队大厅。
#:
#: 同页还有「双倍奖励」按钮，它会额外消耗次数，属于
#: `actions.FORBIDDEN_CLICK_ACTIONS`，本引擎绝不产生指向它的意图。
ACTION_RETURN_TO_LOBBY = "返回按钮"
#: 胜利结算页点击"双倍奖励"。**默认不点**，由 `config/runtime.json` 的
#: `claim_double_reward` 开启——它会额外消耗每日次数，是否领取由用户决定。
ACTION_CLAIM_DOUBLE_REWARD = "双倍奖励按钮"
#: 点了「双倍奖励」之后弹出的确认框里那颗「确认」。
#:
#: 领双倍不是一下点完的：结算页点「双倍奖励」→ 弹「额外消耗 1 张队员双倍券」
#: 的提示框 → 点「确认」→ 跳到「已获得奖励」那一屏 → 那一屏底部还有一颗
#: 自己的「返回」。中间这两页此前整个不在签名表里，于是**开了双倍奖励就每局
#: 停一次**（实机 2026-08-07 04:55：点完双倍 → UNKNOWN → 20 秒后暂停）。
ACTION_CONFIRM_DOUBLE_REWARD = "双倍确认按钮"
#: 没有周卡的号点「双倍奖励」弹的是「购买周卡后可使用双倍奖励」，只点「取消」——
#: 那个框的「确认」可能走到付费。
ACTION_CANCEL_WEEKLY_CARD = "周卡提示取消"
WEEKLY_CARD_STATE = "DOUBLE_REWARD_WEEKLY_CARD"
#: 强化弹窗中三张卡片的点击动作，下标 0/1/2 对应左/中/右。
#: **卡片位置不代表技能身份**——选哪张由 `policy.skill_policy` 按优先级决定，
#: 这里只是把「选中第 N 张」翻译成对应位置的点击。
ACTION_UPGRADE_CARDS = ("强化卡片_左", "强化卡片_中", "强化卡片_右")
#: 三张卡都不在优先级配置中时点击"刷新"，每局只允许一次。
ACTION_REFRESH_UPGRADE = "刷新按钮"
#: 战斗中把一格英雄拖到另一格上完成合成。
#:
#: 这是唯一的 `ActionKind.DRAG` 动作，也是唯一不从 `config/regions.json` 取
#: 坐标的动作——棋盘格位随决策变化，无法登记成固定点击点，起止坐标由
#: `slot_point` 回调按格位下标换算。
ACTION_MERGE = "合成拖动"
ACTION_COPY_LOKI = "洛基复制拖动"
#: 战斗中点击"召唤"，在随机空格位上放置一个新英雄。
ACTION_SUMMON = "召唤按钮"
#: 「准备完成」阶段里**铺场用的**召唤（使用者 2026-10-09）：点的是同一颗按钮、坐标同一份，
#: 单独起一个动作名只为了让点击后的等待短一点——`config.next_post_action_delay_seconds` 按
#: 动作名缩放（`FAST_SUMMON_DELAY_SCALE`）。
ACTION_SUMMON_FAST = "召唤按钮_铺场"
#: 铺场召唤的点击后等待倍率：基本页的「点击后等待」（默认 0.8~1.6 秒）乘它，召唤得快一些。
FAST_SUMMON_DELAY_SCALE = 0.35
#: 准备阶段最多花多少秒先铺场再点「准备完成」。倒计时读不出，所以按时间兜底：
#: 实机上那条倒计时是 00:47 起，留足余量，免得铺场铺到倒计时走完才点。
READY_SUMMON_MAX_SECONDS = 30.0
#: 战斗中点击"强化"，打开三选一的强化弹窗（即 `UPGRADE_SELECTION` 页面）。
#: 注意它只是**打开面板**，选哪张卡由 :meth:`TeamWorkflowEngine._decide_upgrade`
#: 在下一个页面状态里决定。
ACTION_OPEN_UPGRADE = "强化按钮"
#: 战斗页顶部那颗「准备完成」（跳关机制，游戏 2026-10 更新）。
ACTION_BATTLE_READY = "战斗准备完成"

#: 合作模式待机页点击右侧聊天图标，打开聊天窗——**队员路线**的入口。
#: 队长在同一页点的是「开始挑战」，两条路线从这里分岔。
ACTION_OPEN_CHAT = "聊天入口"
#: 聊天窗停在别的频道时，点左侧「招募」页签切过去。
ACTION_SWITCH_TO_RECRUIT_TAB = "招募页签"
#: 招募频道底部的「选择难度」控件，点开难度筛选弹框。
#: **这个控件不一定存在**：关卡打得少的账号页面上没有它，此时整段跳过。
ACTION_OPEN_DIFFICULTY_PICKER = "选择难度控件"
#: 勾选难度弹框里的某一层。坐标随拖动而变，由意图自带（`CLICK_AT`）。
ACTION_TICK_DIFFICULTY_LAYER = "难度层勾选"
#: 目标层不在当前视野里时拖动难度列表。
#:
#: 方向是**往回拖**（内容下移、视野上移）：实机截图证实首次点开时第一可见行
#: 是「彩虹1层」，而第10~12层在它上方。这个方向记反了的表现是"一直勾不到"。
ACTION_SCROLL_DIFFICULTY_LIST = "难度列表拖动"
#: 勾完之后点弹框外的空白处关掉它，否则弹框会挡住下面的「加入」按钮。
ACTION_CLOSE_DIFFICULTY_PICKER = "难度弹框外空白处"
#: 点击招募列表里最底部那个「加入」按钮。
#:
#: 坐标由意图自带：列表动态刷新、最新的在最下面，按钮位置每帧都可能不同。
ACTION_JOIN_TEAM = "加入按钮"

#: 彩虹层的队员等待页上那颗「准备」。**坐标由意图自带**（`CLICK_AT`），与
#: 「加入按钮」「一键收矿」同一条路：这颗按钮的落点由视觉层现场量，engine 不该
#: 知道任何像素几何。
#:
#: 从彩虹1层起，队员进去不是干等，而是要先点「准备」队长才开得了局。不点的表现
#: 是双方一直干等，而日志上看不出任何异常——正是本项目一直在防的静默失效。
ACTION_PRESS_READY = "准备按钮"

#: 等待页那颗「退队」按钮。**只有一种情形会点它**：连着几下「准备」都没反应。
#:
#: 实机 2026-08-31：队伍其实早就散了，游戏那边却没把人踢出队，于是「准备」
#: 点下去毫无反应，而这一页原先**一份点击预算都没有**——按钮还写着「准备」
#: 就每帧点一次，永远点下去。与「加入按钮连点 11 下」是同一类，只是那边后来
#: 补了预算、这边没有。
#:
#: **坐标沿用页面签名里那个已有的「退队二字」锚点。** 它是 `MEMBER_WAITING`
#: 三个必中锚点之一：按钮真要是随队伍人数移位，这一页压根就认不出来，也就
#: 走不到这一步——所以这个固定坐标的可信度恰好等于这一页本身。
ACTION_LEAVE_TEAM = "退队按钮"

#: 「准备」连着点几下没反应就退队。数的是**真的点出去了**的次数（`EXECUTED`），
#: 不数帧、也不数意图：门控拒绝那一下根本没发出去，下一帧就可能过，算进去这道
#: 闸会变成摆设（与 `MAX_JOIN_ATTEMPTS` 一字不差）。
#:
#: 3 下约 5~8 秒。取「次数」而不是「秒数」，是因为点击被门控挡下时不该算数，
#: 而按秒算分不出「点了没反应」与「压根没点成」。
MAX_READY_ATTEMPTS = 3
#: 点了「退队」之后先等这么久，期间什么都不点。原先不等：2 秒后又去点「准备」，
#: 游戏若弹了确认框会被这一下关掉，页面换得慢也会被打断（实机 2026-12-31 空转 113 圈）。
LEAVE_SETTLE_SECONDS = 5.0
#: 队员已经准备好（或非彩虹层本就无需准备）之后，队长这么久还没开战就退队，
#: 并把这个人的队伍拉黑 `DEFAULT_BLACKLIST_SECONDS` 秒（使用者 2026-12-21）。
READY_STALL_SECONDS = 30.0
#: 队长：队友进来后这么久还没准备就请离（使用者 2026-12-21，原先复用「等待队友超时秒数」）。
TEAMMATE_NOT_READY_SECONDS = 30.0

#: 战斗页右侧那个坐骑技能图标。**坐标由意图自带**（`CLICK_AT`），理由同上：
#: 图标位置实测有 ±2 像素抖动，按登记坐标点会越点越偏。
#:
#: 四个技能的顺序在「国王皮肤设置」里定死、战斗中改不了，而且用掉前一个后一个
#: 才出现，所以这里既不排序也不计数——屏幕上露出来的那个就是下一个能放的。
ACTION_RELEASE_MOUNT = "坐骑技能"
ACTION_RELEASE_MECHANISM = "机关技能"

#: 难度列表连续这么多次看到完全一样的一屏，才认定它拖不动了。
#:
#: **不是 1**：拖动之后画面未必立刻刷新（惯性滚动、点击后等待恰好落在动画
#: 中间），一帧相同就判到头会把正常滚动误判成卡住、提前放弃筛选。
_STUCK_REPEATS = 2

#: 队员在这些状态里仍然算「在队里」——从等待页走到它们不是被请离。
#:
#: 判据刻意是「从等待页离开、且不是去打仗」，而不是「到达了某个特定页面」：
#: 请离回到的是**当初打开匹配对话框时所在的那个历史页面**，通常是招募频道，
#: 但也可能是合作待机页或领地页，取决于当时从哪儿进的队。写死目标页面的话，
#: 最常见的那条路径反而识别不出来。
MEMBER_IN_TEAM_STATES = frozenset(
    {
        "MEMBER_WAITING",
        "BATTLE",
        "BOSS_CHEST",
        # 盖在战斗页上的单卡浮窗——还在打，漏掉的话会被当成「被请离了」。
        "SINGLE_CARD_POPUP",
        "NETWORK_RECONNECT_PROMPT",
        # 点了棋盘上的英雄弹出的详情面板（变身术），同样还在打。
        "HERO_DETAIL",
        "VICTORY_RESULT",
        "FAILURE_RESULT",
        # 领双倍奖励那两页也还在队里，漏掉的话「被请离了」会误判成立。
        "DOUBLE_REWARD_CONFIRM",
        "DOUBLE_REWARD_CLAIMED",
        "DOUBLE_REWARD_WEEKLY_CARD",
    }
)

#: 一局的两个终点。**胜负在流程上是同一件事**：都点「返回」回大厅、都重置本局
#: 会话、都记一笔当日局数。
#:
#: 曾经只有胜利算一局，失败则暂停不计——依据是「不自动消耗下一张挑战票」。使用
#: 者实测推翻了那个前提：**票在开局时就已经扣掉了**，停在失败页保不住任何东西，
#: 只是让程序每输一局就停摆一次。计数跟着翻转也是同一个道理：成本已经付了，
#: 额度就得记上，而且连输时 `每天最多局数` 是唯一拦得住继续消耗的东西。
RESULT_STATES = frozenset({"VICTORY_RESULT", "FAILURE_RESULT"})

#: 领双倍奖励要多走的两页：确认框 →「已获得奖励」页。
DOUBLE_REWARD_STATES = frozenset(
    {"DOUBLE_REWARD_CONFIRM", "DOUBLE_REWARD_CLAIMED", WEEKLY_CARD_STATE}
)

#: 一局的**结算段落**：从结算页到领完双倍为止，全都还算这一局。
#:
#: 「一局结束」的判据是**离开整个段落**，不是离开某一页。按页算的话，开了双倍
#: 奖励的一局会被记成三笔（离开胜利页、离开确认框、离开奖励页），`每天最多局数`
#: 直接缩水成三分之一，而日志上每一笔都写着「本局结束」、看不出重复。
#: 光靠分组还不够——页面切换途中蹦一帧 UNKNOWN 是常态（实机日志里到处都是），
#: 那一帧同样是「离开了段落」，所以另有 `_battle_counted` 兜底。
SETTLEMENT_STATES = RESULT_STATES | DOUBLE_REWARD_STATES

#: 连续召唤多少次而场上英雄数一点没涨，就认定这个「空位」是假的、停止召唤。
#:
#: 实机撞上的死循环：队员棋盘上锁着的格子被读成空的（见 `docs/待解决问题.md`
#: 「七」），于是程序永远认为还有位置，一帧接一帧地点召唤。点下去什么也不会
#: 发生（真的没位置），棋盘状态一成不变，下一帧继续点——日志里全是
#: 「召唤按钮 executed」，看起来一切正常。
#:
#: 判据刻意**不依赖任何规则推算**（那条路已经否掉过一次，见「七」），只看
#: 观测事实：召唤了几次而英雄数没变，那个空位就是假的。停的也只是召唤这一个
#: 动作——强化、合成照常，合掉一对腾出位置正是走出这个局面的唯一出路，英雄数
#: 一变计数就清零，召唤自然恢复。
#:
#: 取 3：真实的召唤下一帧就能看到英雄数增加，连着三次没动静不可能是巧合。
MAX_POINTLESS_SUMMONS = 3

#: 一轮找队里最多拖多少次难度列表就放弃筛选。
#:
#: 没有这个上限就是个死循环：配置里写了一个认不出的层（例如还没有字模的第 6
#: 层），或者列表里根本没有那一层，「还差哪些没勾」永远非空，于是每一帧都产生
#: 一个拖动意图——弹框里的列表被无休止地拖来拖去，程序**看起来在正常工作**，
#: 日志也没有异常，但这一轮永远进不了队。
#:
#: 到点就放弃筛选、关掉弹框去抢队，与「没有难度控件就整段跳过」是同一个取舍：
#: 进错层比整条路线卡死轻得多。
#:
#: **这个数的含义被另一处改动悄悄改掉过。** 原值 8 是按「一次拖 4 行（整屏）、
#: 走完全程约 4 次」定的；后来为了治惯性滚动把手势改成**一次一行**，8 就只够
#: 走 8 行了——配一头一尾两层（第1层与彩虹13层相隔 24 行）永远够不着，最后报
#: 「拖了 8 次仍然找不到」放弃筛选。两处改动各自都对，合起来才错。
#:
#: 现在按「够把整张表从头拖到尾」给（25 层 + 余量），并且有测试盯着它不小于
#: 层数总数，游戏加层时会自己变红。代价只是最坏情况下多拖十几次（约十几秒），
#: 而且正常路径根本走不到：勾上一层就把计数清零，连着三屏没变化会判定拖不动。
MAX_DIFFICULTY_SCROLLS = 36

#: 招募频道里连点几下「加入」还没进队就收手。
#:
#: 挡的是一个**完全没有反馈**的循环：队伍已满、点空、按钮刚好滚出视野，页面都
#: 停在原地，于是每 1.5 秒点一下、永远不停。实机 2026-08-06 16:56 连点 11 次，
#: 紧接着 `已暂停：找不到游戏窗口`——游戏窗口没了。程序这边的处理是对的
#: （窗口一消失就暂停），但对一个明显没有反馈的操作死缠本身就该改。
#:
#: 取 5，与 `invite_policy.MAX_INVITE_ATTEMPTS` 同一个数、同一个理由。
MAX_JOIN_ATTEMPTS = 5

#: 点满之后歇多久再抢。
#:
#: **不暂停而是歇一会儿**：招募列表自己在刷新，等一等就有新队伍，而暂停会让
#: 整条挂机路线断掉（这一页的既定取舍是「读不出来也不暂停」）。
#:
#: 比邀请那条支路的 60 秒短，因为这是队员的**主路径**而不是顺手接一下：
#: 歇太久等于整条路线停摆，而列表几秒就刷新一轮。
JOIN_RETRY_SECONDS = 20.0

#: 需要三选一选卡的页面状态 → 该面板上**有没有刷新按钮**。
#:
#: 两种面板三张卡的位置完全一样，只有标题和刷新按钮不同：
#:
#: - `UPGRADE_SELECTION`：常规强化，标题「请选择」，右下有刷新按钮；
#: - `UPGRADE_BONUS_SELECTION`：英雄升满星时的「恭喜获得满星XX！请选择1个
#:   额外技能」，**没有刷新按钮**——在这里产生刷新意图等于点了个空位置，
#:   什么都不会发生，流程会原地卡住。
#:
#: `runner` 必须按这份集合决定"要不要跑卡片识别"，不能各自写死状态名：
#: 曾经 `runner` 只认 `UPGRADE_SELECTION`，新增满星面板后引擎拿到的 `cards`
#: 恒为 `None`，每次弹出满星面板就直接暂停，而引擎自己的单测全是绿的。
UPGRADE_STATES: dict[str, bool] = {
    "UPGRADE_SELECTION": True,
    "UPGRADE_BONUS_SELECTION": False,
    # 不是页面签名，是 runner 按锚点**改写**出来的：认成 `UPGRADE_SELECTION`、但刷新那两个
    # 锚点一个都没中。竞技场战斗里的「请选择」就是这样（使用者 2026-10-16：竞技场没有
    # 刷新按钮）——照常规面板去点刷新，那个位置在竞技场是战场，会点到英雄或别的东西。
    "UPGRADE_SELECTION_NO_REFRESH": False,
}

#: `UPGRADE_SELECTION` 签名里证明「这一张面板有刷新」的两个锚点。一个都没中就改写成
#: `UPGRADE_SELECTION_NO_REFRESH`（`runner.tick`）。名字要与 `page_signatures.json` 对得上，
#: 有测试钉着。
UPGRADE_REFRESH_ANCHORS = frozenset({"刷新按钮", "当局剩余观看次数"})
UPGRADE_NO_REFRESH_STATE = "UPGRADE_SELECTION_NO_REFRESH"
#: 没看见刷新按钮、而这一张又想刷新时，先等几帧：按钮可能比卡片晚一点画出来。
#: 等满还没有就照优先级在这三张里选——**绝不点那个空位置**。
UPGRADE_REFRESH_WAIT_FRAMES = 2

#: 不是页面签名、由 runner 从某个签名**改写**出来的状态。只此一份，`tests/test_orphan_state`
#: 拿它豁免「名单里没有签名表以外的状态」那一条——别的名字照样不许混进来。
DERIVED_STATES = frozenset(
    {UPGRADE_NO_REFRESH_STATE, "OTHER_MODE_LOBBY", "OTHER_MODE_TEAM"}
)

#: 这台引擎认领的页面。**「认领」= 落到这一页时它会给出下一步**，哪怕这一帧的
#: 结论是「什么都不做」（等队友、体力不够安静等着）。
#:
#: 加它是为了让 `engine_router` 能回答一个此前没人回答的问题：**这一帧的页面
#: 有没有主人？** 没有主人的已确认页面是个静默永久卡死的黑洞——不产生动作、
#: 没有任何日志、而且因为状态是**认出来的**，未知页面那条宽限（`pause_unknown_state`）
#: 也永远不触发。实机 2026-08-12 21:07~22:35 就这么卡了一个多小时，见
#: `tests/test_orphan_state.py`。
#:
#: `DAILY_STATES`/`MISC_STATES` 是引擎自己 `step` 开头就在查的那一份，漏一个当场
#: 就不工作；队伍引擎的分支是一长串 `if state == "..."`，没有这样一份自查，所以
#: 这份名单由 `tests/test_orphan_state.py` 扫源码钉住，别手工维护它。
TEAM_STATES = (
    frozenset(
        {
            # 进副本之前
            "HOME",
            "MAIN_CITY",
            # 领地页「合作模式」入口点下去先弹的框；竞技场那个版本也认领——
            # 返回键退回来可能落在它上面，认领了却不给下一步就是静默卡死。
            "MODE_SELECT_COOP",
            "MODE_SELECT_ARENA",
            "COOP_IDLE",
            # 待机页点「可领取」之后弹的「恭喜获得」（顺手领合作券）。
            "COOP_TICKET_REWARD",
            # 每天第一次进保卫宠物弹的「本周Buff」。
            "PET_WEEKLY_BUFF",
            "TEAM_LOBBY_EMPTY",
            "TEAM_READY",
            # 队员路线：去招募频道抢队
            "CHAT_OTHER_CHANNEL",
            "RECRUIT_CHANNEL",
            "RECRUIT_DIFFICULTY_PICKER",
            "MEMBER_WAITING",
            # 战斗与结算
            "BATTLE",
            "BOSS_CHEST",
            "SINGLE_CARD_POPUP",
        "NETWORK_RECONNECT_PROMPT",
            "HERO_DETAIL",
            "VICTORY_RESULT",
            "FAILURE_RESULT",
            "DOUBLE_REWARD_CONFIRM",
            "DOUBLE_REWARD_CLAIMED",
            "DOUBLE_REWARD_WEEKLY_CARD",
        }
    )
    | INVITE_DIALOG_STATES
    | frozenset(UPGRADE_STATES)
    # 保卫宠物那几页（见 `pet_mode`）：同玩法时已被改写成上面的合作页面。
    | OTHER_LOBBY_STATES
    | OTHER_TEAM_STATES
    | frozenset({"PET_RESULT"})
)

#: 「这一页怎么退出去」——**只给 `engine_router` 的孤儿自愈用**，正常跑合作模式
#: 时一次都不会读到它。
#:
#: 由来：只开图腾洗炼时，本模块认领的这些页面全都成了「没人管」的孤儿，上一次
#: 运行停在哪一页、这一次就在哪一页当场 `pause_orphan_state`（实机 2026-08-16
#: 01:23:40 停在招募频道）。分界线是**有没有一条量过的路走出去**，不是归谁管。
#:
#: **表放在本模块而不是 router 里**：坐标是这里量的，退法也只有这里知道。
#: router 手抄一份的话必然漂移——`DAILY_STATES` 被抄漏过一次，代价是整页静默
#: 卡死（见 `daily_workflow.DAILY_STATES` 上方那段）。
#:
#: **战斗中、等队友、结算页刻意不在表里**：票在开局时就扣掉了，中途走人白赔
#: 一张，而它们对应的「退出去」本来就该是打完这一局。那几页宁可停下来让人知道。
ESCAPE_ACTIONS = {
    # 关掉它就回到领地页。竞技场那个版本登记在 `daily_workflow.ESCAPE_ACTIONS`。
    "MODE_SELECT_COOP": ACTION_CLOSE_MODE_SELECT,
    "COOP_IDLE": ACTION_BACK_ARROW,
    "COOP_TICKET_REWARD": ACTION_CLOSE_COOP_TICKET_REWARD,
    "PET_WEEKLY_BUFF": ACTION_CLOSE_PET_BUFF,
    "TEAM_LOBBY_EMPTY": ACTION_BACK_ARROW,
    "PET_LOBBY_EMPTY": ACTION_BACK_ARROW,
    "OTHER_MODE_LOBBY": ACTION_BACK_ARROW,
    # 聊天窗是浮层，左下那颗返回箭头压在暗层下面但确实在（见招募频道那张取材图）。
    "CHAT_OTHER_CHANNEL": ACTION_BACK_ARROW,
    "RECRUIT_CHANNEL": ACTION_BACK_ARROW,
    "RECRUIT_DIFFICULTY_PICKER": ACTION_CLOSE_DIFFICULTY_PICKER,
    "INVITE_DIALOG": ACTION_CLOSE_INVITE_DIALOG,
    "INVITE_DIALOG_FRIENDS": ACTION_CLOSE_INVITE_DIALOG,
}

#: 「人在一局副本里」的那几页——**只给 `engine_router` 的孤儿处理用**。
#:
#: 它们刻意不在 `ESCAPE_ACTIONS` 里（票已经扣了、中途退不出去），原先成了孤儿
#: 就当场暂停。客户反复报 `停在「BOSS_CHEST」，没有任何正在跑的引擎认得这一页`：
#: 暂停同样走不出这一局，只是让挂机停在那儿。使用者 2026-10-12 拍板不马上中断——
#: 合作模式这一刻没在跑时，router 把这几页照样交给本引擎，**把这一局走完**（关宝箱、
#: 选卡、点返回），回到大厅之后再按 `ESCAPE_ACTIONS` 一层层退回领地页。
#:
#: 等队友那两页（`TEAM_READY`/`MEMBER_WAITING`）不在这里：那时还没开局，交给本引擎
#: 会去点「挑战」「准备」——合作模式没在跑，不该替人开一局。
FINISH_IN_PLACE_STATES = (
    frozenset(
        {
            "BATTLE",
            "BOSS_CHEST",
            "SINGLE_CARD_POPUP",
        "NETWORK_RECONNECT_PROMPT",
            "HERO_DETAIL",
            "VICTORY_RESULT",
            "FAILURE_RESULT",
            "DOUBLE_REWARD_CONFIRM",
            "DOUBLE_REWARD_CLAIMED",
            "DOUBLE_REWARD_WEEKLY_CARD",
        }
    )
    | frozenset(UPGRADE_STATES)
)

#: 未知页面的默认宽限时长（秒）。
#:
#: 页面切换必然经过认不出的画面——加载页、过场动画、弹窗淡入。当帧就暂停
#: 等于每换一次页都要人工恢复，自动化无从谈起。宽限期内**照样不产生任何
#: 动作**，只是不停掉流程；超时才暂停，因为长时间认不出说明确实撞上了没
#: 预料到的画面。取 8 秒：实测加载页停留 1~3 秒，留足余量。
DEFAULT_UNKNOWN_GRACE_SECONDS = 8.0

#: 默认邀请等待超时时间（秒）：两个邀请动作都完成后，若等待队友超过该时长
#: 仍停留在 INVITE_DIALOG，视为超时，暂停并记录。
DEFAULT_INVITE_TIMEOUT_SECONDS = 30.0

#: 宝箱页每次尝试关闭之间的间隔（秒）。
#:
#: 宝箱会自动拾取并自动滚动，2~3 秒后自行停止，停止后点击宝箱外空白处即可关闭。
#: 滚动期间点击是无害的（只是关不掉），因此不必用多帧差分去判断「是否还在滚」——
#: 等一会儿点一下、没关掉再等一会儿重试即可，实现更简单也不会误操作。
DEFAULT_CHEST_RETRY_SECONDS = 2.0


@dataclass
class TeamSessionVariables:
    """每局（一次组队 → 挑战）会话内需要重置的可变状态。

    `summon_count`/`slot_unlocked`/`upgrade_refresh_used`/`board_snapshot`
    是为 Task 6～9（战斗内召唤、格子解锁、强化刷新、英雄棋盘快照）预留的
    占位字段——本任务（Task 5）范围止于发出邀请，尚不会写入除默认值以外的
    数据，但必须保证它们跟随 `recruit_published`/`bulk_invited` 一起被
    :meth:`reset` 清零，供后续任务的引擎逻辑直接复用同一份会话变量容器。
    """

    recruit_published: bool = False
    bulk_invited: bool = False
    #: 好友页签那三种方式各自做完没有。与上面两个一样，等执行成功才置位。
    friends_tab_opened: bool = False
    guild_recruited: bool = False
    friends_invited: bool = False
    named_friend_invited: bool = False
    challenge_started: bool = False
    #: 「挑战」点出去的时刻（`clock()`）与已经重试了几次，见 `CHALLENGE_RETRY_SECONDS`。
    challenge_clicked_at: float | None = None
    challenge_retries: int = 0
    double_reward_claimed: bool = False
    #: 彩虹层结算页的宝箱，左右两侧各自的幂等标记。等 `notify_result` 回填
    #: 执行成功才置位，门控拒绝时下一帧还能重试。**每局各只置位一次**——
    #: 不这样做的话，只要这一帧还看得见箱子（哪怕只是动画没播完、模板仍然
    #: 命中）就会每帧点一次、永远不停，这正是实机故障的根因。
    chest_opened_left: bool = False
    chest_opened_right: bool = False
    #: 这一局已经点过赞（等执行成功才置位）以及点的时刻。
    liked: bool = False
    liked_at: float | None = None
    #: 这一局的体力够不够领双倍。**在匹配那一刻就定下来**，不留到结算页
    #: ——那一页读不到体力（实测 0/4），留到那时只能靠推算。
    #:
    #: 默认 `True`，所以没接体力计数器时行为完全不变。
    double_reward_affordable: bool = True
    summon_count: int = 0
    slot_unlocked: bool = False
    upgrade_refresh_used: bool = False
    board_snapshot: object | None = None
    #: 队员路线：本轮找队的难度筛选是否已经做完（做完才去抢队伍）。
    difficulty_filtered: bool = False
    #: 队员路线：本轮已经勾上的难度层。弹框一次只露 5 行，勾完往下拖之后
    #: 先前那些行就看不见了，只看当前画面判断不出"是不是都勾完了"。
    difficulty_ticked: set = field(default_factory=set)
    #: 队员路线：本轮**连续白拖**了多少次（拖了但没勾到任何新的层）。
    difficulty_scrolls: int = 0
    #: 队员路线：上一次往哪边拖的（"up" / "down"）。
    #:
    #: 用途只有一个：那一屏五行**一行都读不出来**时照它接着拖。不记的话这一页
    #: 就永久卡死——它唯一的出路是拖动，而不拖列表就永远停在读不出来的位置。
    difficulty_direction: str | None = None
    #: 连续「召唤了但场上英雄数没涨」的次数。
    pointless_summons: int = 0
    #: 「准备完成」那一段第一次被看见的时刻（`clock()`）。准备阶段先铺场、再点准备，
    #: 铺场最多花 `READY_SUMMON_MAX_SECONDS` 秒。
    ready_started_at: float | None = None
    #: 这一局的开局体力**已经记过账了**。
    #:
    #: 一局里的页面在 `BATTLE ↔ 强化选卡 ↔ 宝箱` 之间来回走，光靠「状态变了」
    #: 拦不住重复记账——每一次**回到**战斗页都算一次状态变化。实机
    #: 2026-08-10：一局记了十几笔，把真实的百来点体力夹到 0，此后程序判定
    #: 「体力不够」，而恢复只有每 6 分钟 1 点；人手动补满也没用，下一局照样
    #: 再夹一次。所以判据必须是**每局一次**，与「本局已发布招募」同类。
    stamina_spent: bool = False
    #: 这一局用了几次变身术（每局最多 `MAX_TRANSFORMS_PER_BATTLE` 次）。
    transforms_used: int = 0
    #: 已经点了英雄、正等着详情面板出来。
    transform_pending: bool = False
    #: 等面板／等按钮已经等了几帧。
    transform_waited: int = 0
    #: 这一局放弃变身（按钮一直没出来）。不放弃的话每帧都去点，没完没了。
    transform_gave_up: bool = False
    #: 点了英雄之后连着几帧认不出页面（详情面板认不出时的保底，见 `_handle_unknown_state`）。
    transform_unknown_frames: int = 0
    #: 正打算变的（格, 英雄）；面板核对对不上的记进 `transform_refused`，本局不再点。
    transform_target: tuple[int, str] | None = None
    transform_mismatch: int = 0
    transform_refused: set = field(default_factory=set)

    def reset(self) -> None:
        """把全部字段恢复为每局开始时的默认值。"""
        self.recruit_published = False
        self.bulk_invited = False
        self.friends_tab_opened = False
        self.guild_recruited = False
        self.friends_invited = False
        self.named_friend_invited = False
        self.challenge_started = False
        self.challenge_clicked_at = None
        self.challenge_retries = 0
        self.double_reward_claimed = False
        self.chest_opened_left = False
        self.chest_opened_right = False
        self.liked = False
        self.liked_at = None
        self.summon_count = 0
        self.slot_unlocked = False
        self.upgrade_refresh_used = False
        self.board_snapshot = None
        self.difficulty_filtered = False
        self.difficulty_ticked = set()
        self.difficulty_scrolls = 0
        self.difficulty_direction = None
        self.pointless_summons = 0
        self.ready_started_at = None
        self.stamina_spent = False
        self.transforms_used = 0
        self.transform_pending = False
        self.transform_waited = 0
        self.transform_gave_up = False
        self.transform_target = None
        self.transform_mismatch = 0
        self.transform_refused = set()


class TeamWorkflowEngine:
    """主城 → 组队大厅 → 发出邀请 → 发起挑战的状态机，只产生 `ActionIntent`。

    状态转移（本引擎负责的范围）::

        MAIN_CITY        --点击「合作模式」-->     MODE_SELECT_COOP
        MODE_SELECT_COOP --点击左侧「合作模式」--> COOP_IDLE
        COOP_IDLE         --点击「开始挑战」-->      TEAM_LOBBY_EMPTY
        TEAM_LOBBY_EMPTY  --点击「邀请」-->          INVITE_DIALOG
        INVITE_DIALOG     --点击「发布招募」(一次)-->  INVITE_DIALOG
        INVITE_DIALOG     --点击「一键邀请」(一次)-->  INVITE_DIALOG（等待队友）
        INVITE_DIALOG     --等待超时-->              （暂停，交由人工处理）
        TEAM_READY        --队友已加入且票券>0，点击「挑战」(一次)--> BATTLE
        TEAM_READY        --票券不足/未识别-->        （暂停，绝不消耗挑战票）
        BOSS_CHEST        --等待后点空白处，未关掉则重试--> BATTLE
        VICTORY_RESULT    --点击「返回」-->            TEAM_LOBBY_EMPTY（新的一局）

    其余页面状态（`BATTLE`/`UPGRADE_SELECTION` 等）超出本任务范围，`step` 对
    它们一律返回 ``None``（不产生任何点击意图），留给后续任务扩展。
    """

    def __init__(
        self,
        *,
        controller: RuntimeController,
        clock: Callable[[], float] = time.monotonic,
        invite_timeout_seconds: float = DEFAULT_INVITE_TIMEOUT_SECONDS,
        chest_retry_seconds: float = DEFAULT_CHEST_RETRY_SECONDS,
        ready_max_seconds: float | None = None,
        spend_pacer: SpendPacer | None = None,
        ready_fill_only: bool = False,
        min_confidence: float = 0.88,
        team_mode: TeamMode = TeamMode.CAPTAIN_RECRUIT,
        claim_double_reward: bool = False,
        stamina=None,
        recruit_modes=None,
        skill_priorities: tuple[SkillPriority, ...] = (),
        slot_point: Callable[[int], tuple[int, int] | None] | None = None,
        daily_progress=None,
        progress_by_role=None,
        unknown_grace_seconds: float = DEFAULT_UNKNOWN_GRACE_SECONDS,
        difficulty_layers: tuple[str, ...] = (),
        mount_plan: Mapping[str, int] | None = None,
        mechanism_plan: MechanismPlan | None = None,
        join_attempts: int = MAX_JOIN_ATTEMPTS,
        difficulty_recheck_games: int = 1,
        join_rest_seconds: float = JOIN_RETRY_SECONDS,
        transforms_per_battle: int = MAX_TRANSFORMS_PER_BATTLE,
        pet_mode: bool = False,
        today: Callable[[], date] = date.today,
        ready_stall_seconds: float | None = READY_STALL_SECONDS,
        like_teammate: bool = True,
        teammate_ready_seconds: float = TEAMMATE_NOT_READY_SECONDS,
        blacklist_seconds: float = DEFAULT_BLACKLIST_SECONDS,
    ) -> None:
        self._teammate_ready_seconds = teammate_ready_seconds
        #: 结算页给队友点赞（合作与保卫宠物）。
        self._like_teammate = like_teammate
        #: 准备好后等队长开战的上限；``None`` = 不设（不退队、不拉黑）。
        self._ready_stall_seconds = ready_stall_seconds
        #: 队伍黑名单：按名字指纹，到期自动失效。
        self._blacklist = TeamBlacklist(clock, blacklist_seconds)
        #: 刚点的「加入」那一行的指纹（决策时记下）、以及已经点出去的那一次。
        self._pending_join_fp = None
        self._joined_fp = None
        #: 最近切招募频道页签的时刻（保底用，见 `_tab_switch_intent`）。
        self._tab_switches: list[float] = []
        #: 队员等待页上「准备好了」从哪一刻起算；离开等待页清掉。
        self._ready_since: float | None = None
        self._stall_said = False
        #: 眼下打的是不是保卫宠物（只有入口不同，见 `pet_mode`）；运行中由 `set_play` 换。
        self._pet_mode = pet_mode
        self._today = today
        #: 哪一天看到宠物币打满了。只记在内存里：重启后大厅那行字会再读出来。
        self._pet_coins_full_on: date | None = None
        self._controller = controller
        self._clock = clock
        self._invite_timeout_seconds = invite_timeout_seconds
        self._chest_retry_seconds = chest_retry_seconds
        self._ready_max_seconds = READY_SUMMON_MAX_SECONDS if ready_max_seconds is None else ready_max_seconds
        self._ready_deadline_enabled = ready_max_seconds is not None
        self._ready_fill_only = ready_fill_only
        #: 召唤与强化的分段节奏；None = 有空格就召唤（原先的行为）。
        self._spend = spend_pacer
        self._min_confidence = min_confidence
        self._team_mode = team_mode
        self._claim_double_reward = claim_double_reward
        #: 弹过「购买周卡后可使用双倍奖励」。本次运行不再点双倍；不随会话与换玩法清零。
        self._double_needs_weekly_card = False
        #: 体力计数器（`policy.stamina_policy.StaminaTracker`）。
        #:
        #: **`None` 时这道闸整个不存在**，行为与加它之前一字不差——直接构造
        #: 引擎的老测试与老调用方不该因为多了个参数就改行为。
        self._stamina = stamina
        #: 队长这一轮用哪几种方式招人（`config.CaptainRecruitModes`）。
        #: **`None` 等于只开公开招募**——这个功能上线之前的行为。
        self._recruit_modes = recruit_modes
        self._skill_priorities = tuple(skill_priorities)
        #: 没有刷新按钮的选卡面板上已经等了几帧，见 `UPGRADE_REFRESH_WAIT_FRAMES`。
        self._no_refresh_frames = 0
        # 「格位下标 -> 客户区坐标」的换算留在装配层：引擎不该知道任何像素几何，
        # 但合成拖动的目标又必须是具体坐标，因此用回调把这件事交出去。
        self._slot_point = slot_point
        self._unknown_grace_seconds = unknown_grace_seconds
        #: 抢队节奏（`config.JoinPace`，由装配层传入）。**默认就是那两个模块
        #: 常量**，所以直接构造引擎的老调用方行为一字不变。
        self._join_attempts_limit = join_attempts
        #: 难度筛选每隔几局复核一次（`config.JoinPace.difficulty_recheck_games`）。**引擎自己的
        #: 默认是 1 = 每局都确认**——直接构造引擎的老调用方行为一字不变，装配层才传配置值。
        self._difficulty_recheck_games = difficulty_recheck_games
        #: 筛选已经确认过、而且之后没出过岔子（被请离、换角色）。
        self._difficulty_confirmed = False
        #: 上次确认之后打完了几局。
        self._games_since_difficulty = 0
        self._join_rest_seconds = join_rest_seconds
        #: 这个账号每局能变几次（用户设置「变身术 → 每局次数」，0~2）。默认是游戏上限，
        #: 直接构造引擎的老调用方行为一字不变。**用到这个数就不再去点**：没有第二次的
        #: 账号点开面板只会找不到按钮、白点一次再放弃，每局都来一遍。
        self._transforms_per_battle = transforms_per_battle
        #: 队员路线要在招募频道勾上的难度层，来自「角色配置 → 队员 → 难度层数」。
        self._difficulty_layers = tuple(difficulty_layers)
        #: 合作券不够、又没处可降（配置里没开「当队员」）时落这个闩：队长路线
        #: 就地停手。**不暂停**——等票是常态，与体力不够那条同一种处置。
        self._captain_barred = False
        self._captain_bar_reason = ""

        self.session = TeamSessionVariables()
        #: 当日局数计数器（`daily_progress.DailyProgress` 或等价对象）。
        #:
        #: 只要求两件事：`reached_limit` 属性与 `record_completed()`/`describe()`
        #: 方法。用鸭子类型而不是具体类型，是为了让引擎不必知道进度存在哪、
        #: 怎么持久化——那是装配层的事。为 `None` 时完全不限制局数。
        #: 队长局数与队员局数各一个计数器（`{TeamMode: 计数器}`）。**当前路线是谁就
        #: 数谁、查谁**——`daily_progress` 属性按当前 `team_mode` 取，所以结算记账与
        #: 「点挑战之前的上限闸」两处不必知道角色。没传时退回单个 `daily_progress`
        #: （老的调用方与测试照旧）。
        self._progress_by_role = dict(progress_by_role or {})
        self.daily_progress = daily_progress

        self._current_state = UNKNOWN_STATE
        self._state_version = 0
        #: 上一次拖动时「往哪边翻 + 这一屏看见什么」。用来发现列表拖不动了——
        #: 同一屏同一方向连着出现两次，说明到顶（或到底）了，再拖也没用。
        self._last_difficulty_view = None
        self._difficulty_repeats = 0
        self._waiting_since: float | None = None
        self._invite_timed_out = False
        #: 已经重来过多少轮邀请，仅用于日志。
        self._invite_rounds = 0
        #: 好友列表连着拖了几次都没找到指定好友。
        self._friend_scroll_misses = 0
        #: 这一支队伍里「准备」已经真的点出去几下（见 MAX_READY_ATTEMPTS）。
        self._ready_attempts = 0
        #: 这一页上「退」已经真的点出去几下、最后一下是什么时候；`leave_stuck` 表示
        #: 等够了页面还没换（runner 据此留一帧现场）。离开等待页才清零。
        self._leave_clicks = 0
        self._leave_clicked_at = 0.0
        self.leave_stuck = False
        #: 顺手领合作券：已经点出去几下，以及「点满了不再点」那句话说过没有。
        #: 见 `MAX_COOP_TICKET_CLICKS`。
        self._ticket_clicks = 0
        self._ticket_budget_said = False
        #: 看见队友（「请离」按钮出现）的时刻，用于「不准备就请离」的计时。
        self._teammate_since: float | None = None
        #: 这一轮的招募方式说过了没有。每轮说一次，不是每帧。
        self._recruit_modes_logged = False
        #: 结算页上「返回」点了几次、上一次什么时候点的。离开结算页就清零。
        self._return_attempts = 0
        self._last_return_at: float | None = None
        self._return_warned = False
        #: 结算宝箱点了几次、上一次什么时候点的、点满预算说没说过。
        #: 左右两侧共用同一份节流与预算——两侧本来就是一帧点一个，没必要
        #: 分开算。离开结算页就清零（`_reset_chest_budget`）。
        self._chest_attempts = 0
        self._last_chest_click_at: float | None = None
        self._chest_warned = False
        #: 最近一次宝箱确认开成功的时刻。**两侧都开完之后**才拿它去算
        #: 「动画还没跑完，等一等再判断返回」（`RESULT_CHEST_SETTLE_SECONDS`）；
        #: 没开过箱子（普通胜利页）时它一直是 `None`，那道闸天然不生效。
        self._chest_settled_at: float | None = None
        #: 这一局已经记过当日局数了没有。**不随会话重置**——`reset_session` 恰好
        #: 就在记账那一刻被调用，跟着清掉等于没有这道闸。清掉它的是下一局开打。
        self._battle_counted = False
        #: 正在打／刚打完的这一局是不是保卫宠物。**开打时记下，不能到记账时再看**：
        #: 最后一局打完回到宠物大厅读出打满，主循环先换玩法、引擎才看见离开结算页。
        self._battle_in_pet = False
        #: 打完的保卫宠物局数。不进每天局数，只给「每打几局看一眼日常」用。
        self.pet_games_finished = 0
        #: 招募频道里这一轮点了几下「加入」，以及点满之后歇到什么时候。
        self._join_attempts = 0
        self._join_rest_until: float | None = None
        #: 上一次记录过的「在等什么」，用于同一原因不重复刷屏。
        self._last_wait_reason: str | None = None
        #: 宝箱页上一次「进入或尝试关闭」的时刻，用于按间隔重试。
        self._chest_attempt_at: float | None = None
        #: 连续处于未知页面的起始时刻，用于宽限期判定。
        self._unknown_since: float | None = None
        self._edge_recovery = UnknownEdgeRecovery()
        #: 本次运行被队长请离过多少次。**不随 `reset_session` 清零**——它统计的
        #: 正是"又白跑了一轮"，按轮清零就永远只会是 0 或 1，看不出反复被踢。
        self._kicked_rounds = 0
        #: 队员是否正处在"已加入队伍"的那一段（等队长开局 → 战斗）。
        self._member_in_team = False
        #: 上一帧读到的场上英雄数，用来判断召唤到底有没有落地。
        self._last_occupied_slots: int | None = None
        #: 坐骑技能 → 从第几波起可以放。空字典 = 这个功能不启用。
        #: **不记「已经放了几个」**：那个数在中途接管时从 0 起算，会把第 3 个
        #: 技能当成第 1 个立刻放掉。屏幕上那个图标从来不会骗人。
        self._mount_plan = dict(mount_plan or {})
        self._mechanism_plan = mechanism_plan or MechanismPlan()
        self._mechanism = MechanismTracker()
        #: 上一次记过日志的「这一波放了哪个技能」，避免同一帧反复刷屏。
        self._last_mount_logged: tuple[str, int] | None = None
        #: 「这一局的坐骑技能为什么没放」那句话，按**图标**去重（见
        #: `_log_mount_hold`）。图标一换说明队列往前走了一格，那时要重说一次。
        self._mount_hold_logged: str | None = None
        #: 「右侧认不出图标」那句话每局只说一次。
        self._mount_blind_logged = False
        #: 这一局**已经放出去**的坐骑技能。只用于「疏通队列」那条例外——为一个
        #: 已经放过的技能让路是没有意义的（详见 `mount_policy._blocks_someone_due`）。
        #: 记的是发生过的事实，不是推算出来的队列位置。
        self._mount_released: set[str] = set()

    @property
    def team_mode(self) -> TeamMode:
        """本引擎当前在跑的组队路线（来自 `config/runtime.json` 的 `team_mode`）。"""
        return self._team_mode

    @property
    def daily_progress(self):
        """当前路线对应的当日局数计数器；没有按角色拆开时就是传进来的那一个。"""
        return self._progress_by_role.get(self._team_mode, self._daily_progress)

    @daily_progress.setter
    def daily_progress(self, value) -> None:
        self._daily_progress = value

    @property
    def daily_limit_reached(self) -> bool:
        """只拦当前合作路线；每次读取进度，跨天自动恢复，不作为全局暂停原因。

        打保卫宠物时恒为 False：它的局不算进每天局数，上限只是宠物币。"""
        if self._pet_mode:
            return False
        progress = self.daily_progress
        return bool(progress is not None and progress.reached_limit)

    @property
    def pet_coins_full(self) -> bool:
        """今天的宠物币打满了没有；跨天自动作废。"""
        full_on = self._pet_coins_full_on
        return full_on is not None and full_on == self._today()

    def mark_pet_coins_full(self) -> None:
        if not self.pet_coins_full:
            logger.info("今日宠物币已打满：转去打合作模式，明天再从保卫宠物开始")
        self._pet_coins_full_on = self._today()

    def _daily_limit_blocks_match(self) -> bool:
        if not self.daily_limit_reached:
            return False
        self._log_wait_once(
            f"今日合作局数 {self.daily_progress.describe()} 已达上限：不再匹配或挑战，日常任务照常运行",
            important=True,
        )
        return True

    def progress_for(self, team_mode: TeamMode):
        """某个角色的当日局数计数器；没有按角色拆开时返回 None（调用方据此不做限制）。"""
        return self._progress_by_role.get(team_mode)

    @property
    def captain_barred(self) -> bool:
        """队长路线是不是已经被拦下（合作券不够、又没开「当队员」）。"""
        # 拦它的是合作券，保卫宠物不花那个。
        return self._captain_barred and not self._pet_mode

    def bar_captain(self, reason: str) -> None:
        """拦下队长路线：就地停手，但**不暂停**。

        用在「票不够而配置里没开『当队员』」这一种——没处可降，只能安静等着，
        日常任务照它自己的节奏跑（与体力不够那条一字不差的取舍：等票是常态，
        暂停等于每次都要人工按 F8，而挂机的前提是人不在电脑前）。
        """
        self._captain_barred = True
        self._captain_bar_reason = reason

    def set_play(
        self,
        pet: bool,
        *,
        claim_double_reward: bool,
        difficulty_layers: tuple[str, ...],
        stamina,
    ) -> None:
        """换玩法（保卫宠物 ↔ 合作模式）。只由主循环在还没开局的页面上调用。"""
        self._pet_mode = pet
        self._claim_double_reward = claim_double_reward
        self._difficulty_layers = tuple(difficulty_layers)
        self._stamina = stamina
        self._difficulty_confirmed = False
        # 招募发过没有、筛选勾过没有都属于上一种玩法。
        self.reset_session()

    def apply_role(
        self,
        team_mode: TeamMode,
        *,
        skill_priorities: tuple[SkillPriority, ...],
        mount_plan: Mapping[str, int] | None,
        mechanism_plan: MechanismPlan | None = None,
    ) -> None:
        """整套换角色：路线 + 技能优先级 + 坐骑波次。

        **一样都不能漏。** 这三样（外加 runner 那边的 `merge_rules`）都是加载期
        按 `team_mode` 解析好的，只换路线就会「走队员路线、却整局用队长的打法」
        ——那正是 `merge_rules` 写死队长的那次实机故障，校验照过、日志照样安静。
        所以换角色只能走这一个入口，别在调用点各改各的。

        棋盘镜像不必在这里管：它读的就是 `team_mode`（`_board_is_mirrored`），
        换了路线自动跟着换——这也正是当初把镜像判据统一到 `team_mode` 的收益。
        """
        self._team_mode = team_mode
        self._difficulty_confirmed = False  # 换了路线，筛选要重新确认
        self._skill_priorities = tuple(skill_priorities)
        self._mount_plan = dict(mount_plan or {})
        self._mechanism_plan = mechanism_plan or MechanismPlan()
        # 换路线等于换了一套打法，上一条会话里的幂等标记（发过招募没有、
        # 勾过哪些难度层）属于旧路线，留着会让新路线以为自己已经做过那些事。
        self.reset_session()

    @property
    def current_state(self) -> str:
        """当前引擎已观测到的最近一次页面状态。"""
        return self._current_state

    @property
    def state_version(self) -> int:
        """当前状态对应的版本号，随"状态发生变化"单调递增。

        调用方应在处理 `step` 返回值前后，用该值调用
        `ActionExecutor.confirm_state(engine.current_state, engine.state_version)`。
        """
        return self._state_version

    def _record_battle_finished(self) -> None:
        """一局打完，记一笔当日局数。计数器没接就什么都不做。

        **一局只记一笔。** 「离开结算段落」这个判据本身拦不住页面切换途中蹦出
        的那一帧 UNKNOWN：结算页 → UNKNOWN → 确认框 → UNKNOWN → 奖励页 会
        触发三次，而日志上三行都写着「本局结束」、看不出是同一局。标记在下一局
        **开打**（进入 `BATTLE`）时清掉——那是新一局唯一必经的页面。
        """
        if self._battle_counted:
            return
        self._battle_counted = True
        if self._battle_in_pet:
            self.pet_games_finished += 1
            logger.info("本局保卫宠物结束（不算进每天局数）")
            return
        self._games_since_difficulty += 1
        if self.daily_progress is None:
            return
        self.daily_progress.record_completed()
        logger.info("本局结束，今日已完成 %s 局", self.daily_progress.describe())

    def reset_session(self) -> None:
        """重置每局会话变量（幂等标记、召唤次数等）以及邀请等待计时。

        应在每局组队开始前调用——本引擎在 `step` 观测到状态重新回到
        `MAIN_CITY` 时会自动调用一次，调用方也可以在其他时机（例如流程被
        人工重置）显式调用。
        """
        self._last_difficulty_view = None
        self._difficulty_repeats = 0
        self._friend_scroll_misses = 0
        self._teammate_since = None
        self._recruit_modes_logged = False
        # 「这一局坐骑技能为什么没放」跨局要重说：人看的是**这一局**的日志。
        self._mount_hold_logged = None
        # 每局一轮，四个技能重新来过。
        self._mount_released = set()
        self._mechanism.reset()
        self._mount_blind_logged = False
        self._reset_join_budget()
        self._ready_attempts = 0
        if self._spend is not None:
            self._spend.reset()
        self.session.reset()
        # **筛选是游戏里的持久设置，上一局勾好的这一局还在**：确认过之后沿用，不再每局都
        # 去打开弹框读一遍；每隔 `difficulty_recheck_games` 局复核一次兜底（0 = 只确认一次）。
        if self._difficulty_confirmed and (
            self._difficulty_recheck_games == 0
            or self._games_since_difficulty < self._difficulty_recheck_games
        ):
            self.session.difficulty_filtered = True
        else:
            self._difficulty_confirmed = False
        self._waiting_since = None
        self._invite_timed_out = False
        self._invite_rounds = 0
        self._last_wait_reason = None

    def step(
        self,
        state: str,
        confidence: float,
        lobby: TeamLobbySnapshot | None = None,
        cards: list[SkillChoice] | None = None,
        battle: BattleSnapshot | None = None,
        recruit: RecruitSnapshot | None = None,
        member_waiting: MemberWaitingSnapshot | None = None,
        result: ResultSnapshot | None = None,
        invite_dialog=None,
        hero_detail: HeroDetailSnapshot | None = None,
        coop_ticket=None,
    ) -> ActionIntent | None:
        """处理一次"已确认页面状态"，返回下一步动作意图（或 ``None``）。

        `state`/`confidence` 通常直接取自
        `wechat_helper.workflow.WorkflowStateTracker.observe` 的返回值与
        对应 `PageStateSignature.min_confidence` 校验后的置信度；本方法
        绝不触发任何鼠标点击，产生的 `ActionIntent` 必须再交给
        `ActionExecutor.execute` 才可能真正被点击。

        `lobby` 是视觉层产出的组队大厅快照（队友卡片/请离按钮/挑战按钮
        可用性/剩余票券），仅在 `TEAM_READY` 状态下需要；缺失时该状态一律
        暂停（无法确认队友与票券，不允许盲点"挑战"）。

        `member_waiting` 是队员等待页底部那颗大按钮的快照，仅在 `MEMBER_WAITING`
        下需要。缺失或认不出时**什么都不点**——那一页不点只是干等，点错却是
        准备→取消→准备的死循环。

        `result` 是结算页底部那一条的快照（双倍奖励按钮在不在、「返回」在哪），
        仅在两个结算页需要。缺失时退回登记的固定坐标，并且**一律不领双倍**
        ——看不见就当没有。
        """
        if state != self._current_state:
            if self._current_state == "BOSS_CHEST":
                # 离开宝箱页：下一次开箱是新的一轮，等待重新计时。
                self._chest_attempt_at = None
            if (
                self._current_state in UPGRADE_STATES
                and state not in UPGRADE_STATES
                and state != UNKNOWN_STATE
            ):
                # **每张选卡面板各有一次刷新机会**（使用者 2026-10-09）：面板上写着
                # 「当局剩余观看次数 1/1」，而实机日志里同一局一连五张面板都是 1/1。
                # 原先整局只刷一次，于是第一张面板之后，没有必抢技能也不刷、直接选了。
                # 选完卡面板收起（回到战斗页）就把标记清掉；`UNKNOWN` 不算离开——刷新的
                # 动画里会经过认不出的画面。
                self.session.upgrade_refresh_used = False
            if self._current_state in SETTLEMENT_STATES and state not in SETTLEMENT_STATES:
                # 离开整个结算段落：返回重试计数重新开始。**只认离开**——停在
                # 这一页的那几帧本来就该继续数。
                #
                # 判据是「离开整段」而不是「离开这一页」：领双倍要走
                # 结算页 → 确认框 → 奖励页三页，按页算会把一局记成三笔。
                self._reset_return_budget()
                self._reset_chest_budget()
                # 结算页结束即一局结束，回到组队大厅就是新的一局：本局的
                # 幂等标记必须清零，否则下一局不会再发布招募、也不会再挑战。
                self.reset_session()
                # 计数点选在**离开**结算页而不是进入：进入之后还可能停在
                # 那一页好几帧，按帧计会重复计数。
                # 胜负都记：票在开局时就扣掉了，输赢不影响成本。
                self._record_battle_finished()
            if state == "BATTLE" or state in SETTLEMENT_STATES:
                # 中途接手时可能没见过战斗页，所以结算页上也记一次；这两处都不会换玩法。
                self._battle_in_pet = self._pet_mode
            if state == "BATTLE":
                # 新的一局开打：上一局的「已经记过账了」标记清掉。
                self._battle_counted = False
                # 开局那一下的体力消耗**当场记账**，别等下一次读数。队员进战斗
                # 后要过好几分钟才会再经过读得到体力的页面（招募频道、战斗页、
                # 结算页都没有顶栏），中间还按旧读数判断的话，会以为还够、
                # 又去抢一局。
                #
                # **判据是「这一局记过没有」，不是「刚进战斗页」。** 一局里的页面
                # 在 `BATTLE ↔ 强化选卡 ↔ 宝箱` 之间来回走，每一次回到战斗页
                # `state != self._current_state` 都成立——光防「同一页的连续帧」
                # 拦不住它。见 `TeamSessionVariables.stamina_spent`。
                if self._stamina is not None and not self.session.stamina_spent:
                    self.session.stamina_spent = True
                    self._stamina.spend_battle(claimed_double=False)
            if state == "FAILURE_RESULT":
                # 在**进入**时打，因为失败页会停留好几帧，写在决策里会刷屏。
                logger.info("战斗失败，点「返回」回大厅继续下一局（挑战票在开局时已扣）")
            if state == "TEAM_LOBBY_EMPTY" and self.session.challenge_started:
                # **兜底 A**：点过「挑战」之后页面又回到了空大厅，说明刚才那次没开成
                # （队友在开打前退了）。不清的话「本局已点过挑战」那个一次性标记一直
                # 挂着，新队友进来之后程序永远不再点（实机 2026-10-06 23:22）。
                # **只清这一个标记**：已发布招募、已一键邀请仍按原来的「等不到人就
                # 重来一轮」走。
                logger.info("点过「挑战」之后回到了空大厅，上一次没开成，新队友进来后会再点")
                self.session.challenge_started = False
                self.session.challenge_clicked_at = None
            if state not in ("MEMBER_WAITING", UNKNOWN_STATE):
                self._reset_leave_ladder()
                self._ready_since = None
                self._stall_said = False
            if state == "BATTLE":
                self._joined_fp = None
            if state == "MEMBER_WAITING":
                # 真的进队了 = 这一轮抢成了，「加入」的点击预算重新开始。
                # **只认这一个信号**：招募频道 → UNKNOWN → 招募频道 是页面切换
                # 的常态，拿「离开招募频道」当成功会把预算清成摆设。
                self._reset_join_budget()
            if self._team_mode is TeamMode.MEMBER_JOIN:
                self._track_member_kick(state)
            if state == "MAIN_CITY" and self._current_state != "MAIN_CITY":
                # 流程重新回到主城，视为开启新的一局，清空上一局的幂等标记
                # 与会话变量（发布招募/一键邀请等不应带入新的一局）。
                self.reset_session()
            self._current_state = state
            self._state_version += 1

        if state == UNKNOWN_STATE:
            return self._handle_unknown_state()
        self._unknown_since = None
        self._edge_recovery.reset()

        if confidence < self._min_confidence:
            self._controller.pause("pause_low_confidence")
            return None

        return self._decide(
            state, confidence, lobby, cards, battle, recruit, member_waiting, result,
            invite_dialog, hero_detail, coop_ticket,
        )

    def _track_member_kick(self, state: str) -> None:
        """队员从等待页掉出来了——多半是被队长请离（战力不够）。

        `UNKNOWN` 不参与判定：页面切换本来就会经过认不出的画面，拿「上一个
        状态」去比的话，中间隔一帧就漏判，而那恰恰是最常见的情形。

        善后是**重新确认一遍难度筛选**（清掉 `difficulty_filtered`），而不是
        赌它还在。回到招募频道时筛选很可能确实还在，但重新确认几乎不花钱：
        弹框打开后检测器读得到每一行的勾选状态，还勾着就立刻关掉。赌错了的
        代价则是整轮都在抢别的层的队伍，而且日志上看不出任何异常。
        """
        if state == UNKNOWN_STATE:
            return
        if state == "MEMBER_WAITING":
            self._member_in_team = True
            return
        if state in MEMBER_IN_TEAM_STATES or state in UPGRADE_STATES:
            # 队长真的开局了，正常路径。
            self._member_in_team = False
            return
        if not self._member_in_team:
            return

        self._member_in_team = False
        self._kicked_rounds += 1
        # 被请离不清「筛选已确认」：难度筛选是游戏里的持久设置，被请离并不会改它
        # （使用者 2026-12-20：被踢出不需要重选难度）。换路线、换角色仍会清。
        logger.info(
            "已从等待页掉回 %s，判定为被队长请离，本轮重新找队"
            "（本次运行第 %s 次）。老是被请离通常是战力不够，"
            "或者反复抢到了同一支队伍",
            state,
            self._kicked_rounds,
        )
        self.reset_session()

    def note_recognised(self) -> None:
        """认出了页面：「认不出」的宽限与保底次数重新算。"""
        self._unknown_since = None
        self._edge_recovery.reset()

    def _handle_unknown_state(self) -> ActionIntent | None:
        """未知页先等连续四帧，再尝试最多两次上边缘恢复，超时仍暂停。

        刚点英雄后的详情关闭优先；这条旧保底每局一次。边缘恢复次数只按成功回填计，
        失焦、冷却等拒绝不记数。未知状态不放行其他操作。
        """
        保底 = self._transform_fallback()

        if self._unknown_grace_seconds <= 0:
            self._controller.pause("pause_unknown_state")
            return 保底

        now = self._clock()
        if self._unknown_since is None:
            self._unknown_since = now
        if now - self._unknown_since >= self._unknown_grace_seconds:
            self._controller.pause("pause_unknown_state")
            return 保底
        if 保底 is None and self._edge_recovery.observe():
            logger.warning("合作页面连续未知，尝试点击上边缘空白处恢复（最多两次）")
            return self._make_intent(ACTION_UNKNOWN_EDGE_BLANK, UNKNOWN_STATE, 0.0)
        return 保底

    def _transform_fallback(self) -> ActionIntent | None:
        """点了英雄之后连着认不出：点一次战场空白处，放弃这一局的变身。"""
        session = self.session
        if not session.transform_pending:
            return None
        session.transform_unknown_frames += 1
        if session.transform_unknown_frames < TRANSFORM_UNKNOWN_FRAMES:
            return None
        self._give_up_transform(
            "点了英雄之后连着认不出页面（多半是详情面板没认出来），点战场空白处把它关掉"
        )
        return self._make_intent(ACTION_CLOSE_HERO_DETAIL, UNKNOWN_STATE, 0.0)

    def _decide(
        self,
        state: str,
        confidence: float,
        lobby: TeamLobbySnapshot | None = None,
        cards: list[SkillChoice] | None = None,
        battle: BattleSnapshot | None = None,
        recruit: RecruitSnapshot | None = None,
        member_waiting: MemberWaitingSnapshot | None = None,
        result: ResultSnapshot | None = None,
        invite_dialog=None,
        hero_detail: HeroDetailSnapshot | None = None,
        coop_ticket=None,
    ) -> ActionIntent | None:
        """按组队路线分派。新增路线时在此加分支，并实现对应的 `_decide_*` 方法。"""
        # 「模式选择」框两条路线处置相同，放在分派之前，免得两处各写一份。
        if state == "MODE_SELECT_COOP":
            card = ACTION_PICK_PET_MODE if self._pet_mode else ACTION_PICK_COOP_MODE
            return self._make_intent(card, state, confidence)
        if state == "PET_WEEKLY_BUFF":
            # 挡在宠物大厅上面；当前算哪种玩法都一样，关掉就好。
            return self._make_intent(ACTION_CLOSE_PET_BUFF, state, confidence)
        if state in OTHER_LOBBY_STATES:
            self._log_wait_once("停在另一种玩法的大厅，退出去走配置里选的那个入口", important=True)
            return self._make_intent(ACTION_BACK_ARROW, state, confidence)
        if state in OTHER_TEAM_STATES:
            self._log_wait_once("停在另一种玩法的组队页面，什么都不点", important=True)
            return None
        if state == "PET_RESULT":
            state = "VICTORY_RESULT"
        if state == "MODE_SELECT_ARENA":
            # 合作模式不认得竞技场那一页，点进去就是另一个没人管的地方。关掉它，
            # 落回领地页再点合作模式入口。
            return self._make_intent(ACTION_CLOSE_MODE_SELECT, state, confidence)
        if state == "COOP_TICKET_REWARD":
            # 点「可领取」弹出来的「恭喜获得」，底下写着「点击空白处关闭」。**不等它自己
            # 消失**：它停留约 2.5~3 秒，与未知页面的宽限同一量级。
            return self._make_intent(ACTION_CLOSE_COOP_TICKET_REWARD, state, confidence)
        if state == "COOP_IDLE":
            claim = self._decide_claim_coop_ticket(state, confidence, coop_ticket)
            if claim is not None:
                return claim
        if state == "NETWORK_RECONNECT_PROMPT":
            # 不点就一直停在提示框上，战斗也不会继续。点了还在就再点（门控自带冷却；
            # router 另有「同一页连点」兜底）。
            return self._make_intent(ACTION_CONFIRM_RECONNECT, state, confidence)
        if state == "SINGLE_CARD_POPUP":
            # 不点就一直挡着战斗页。**不设点击上限**：点了还在就再点，与宝箱页
            # 「没关掉再等一会儿重试」同一个路数；门控自带冷却，不会连点刷屏。
            return self._make_intent(ACTION_DISMISS_SINGLE_CARD, state, confidence)
        if state == "HERO_DETAIL":
            return self._decide_hero_detail(state, confidence, hero_detail)
        if self._team_mode is TeamMode.MEMBER_JOIN:
            return self._decide_member_join(
                state, confidence, cards, battle, recruit, member_waiting, result
            )
        return self._decide_captain_recruit(
            state, confidence, lobby, cards, battle, result, invite_dialog
        )

    def _decide_claim_coop_ticket(
        self, state: str, confidence: float, coop_ticket
    ) -> ActionIntent | None:
        """合作待机页上顺手领门票。**队长队员共用**，排在两条路线各自的决策之前。

        使用者 2026-10-06：「不管是当队长还是队员，如果看到有可以领取的门票，路过
        顺便领取。」返回 `None` 就是这一帧不领，照各自路线往下走。

        - **没接识别器／读不出就不领**：不知道有没有红点就不点——这一点图标之外的
          地方不是别的东西，但「认不出就不点」是一贯的规矩。
        - **排在票数那道闸之前**：队长票不够会降级当队员，而领票正是对症的一步。
        - **预算跟随执行结果、看见没有红点才清零**，见 `MAX_COOP_TICKET_CLICKS`。
        """
        if coop_ticket is None:
            return None
        if not coop_ticket.claimable:
            # 正面证据：红点没了＝上一次领成了（或本来就没有）。预算重新开始。
            self._ticket_clicks = 0
            self._ticket_budget_said = False
            return None
        if self._ticket_clicks >= MAX_COOP_TICKET_CLICKS:
            if not self._ticket_budget_said:
                self._ticket_budget_said = True
                logger.warning(
                    "合作待机页的「可领取」点了 %s 下红点还在，先不领了"
                    "（多半是领取按钮的坐标点不中，或游戏改了版面）",
                    self._ticket_clicks,
                )
            return None
        return self._make_intent(ACTION_CLAIM_COOP_TICKET, state, confidence)

    def _decide_captain_recruit(
        self,
        state: str,
        confidence: float,
        lobby: TeamLobbySnapshot | None,
        cards: list[SkillChoice] | None = None,
        battle: BattleSnapshot | None = None,
        result: ResultSnapshot | None = None,
        invite_dialog=None,
    ) -> ActionIntent | None:
        """`TeamMode.CAPTAIN_RECRUIT`：自己当队长，招募野区队友。"""
        if state == "HOME":
            # 误操作/关闭子页面会回到首页；点「领地」自愈回主城，
            # 而不是停在这里等人工干预。本局会话变量留到真正回到主城再重置。
            return self._make_intent(ACTION_RETURN_TO_TERRITORY, state, confidence)
        if state == "MAIN_CITY":
            return self._make_intent(ACTION_ENTER_COOP_MODE, state, confidence)
        if state == "COOP_IDLE":
            if self._captain_stops_here():
                return None
            return self._make_intent(ACTION_START_CHALLENGE, state, confidence)
        if state == "TEAM_LOBBY_EMPTY":
            if self._captain_stops_here():
                return None
            return self._decide_team_lobby(state, confidence)
        if state in INVITE_DIALOG_STATES:
            return self._decide_invite_dialog(state, confidence, invite_dialog)
        if state == "TEAM_READY":
            return self._decide_team_ready(state, confidence, lobby)
        if state == "BATTLE":
            return self._decide_battle(state, confidence, battle)
        if state == "BOSS_CHEST":
            return self._decide_boss_chest(state, confidence)
        if state in UPGRADE_STATES:
            return self._decide_upgrade(
                state, confidence, cards, can_refresh=UPGRADE_STATES[state]
            )
        if state == "VICTORY_RESULT":
            return self._decide_victory(state, confidence, result)
        if state == "FAILURE_RESULT":
            return self._decide_failure(state, confidence, result)
        if state == "DOUBLE_REWARD_CONFIRM":
            return self._decide_double_reward_confirm(state, confidence)
        if state == "DOUBLE_REWARD_CLAIMED":
            return self._return_to_lobby(state, confidence, result)
        if state == WEEKLY_CARD_STATE:
            return self._decide_weekly_card(state, confidence)
        return None

    def _decide_member_join(
        self,
        state: str,
        confidence: float,
        cards: list[SkillChoice] | None,
        battle: BattleSnapshot | None,
        recruit: RecruitSnapshot | None,
        member_waiting: MemberWaitingSnapshot | None = None,
        result: ResultSnapshot | None = None,
    ) -> ActionIntent | None:
        """`TeamMode.MEMBER_JOIN`：去招募频道抢别人已经开好的队。

        前半段（首页/主城）与队长路线一样，合作模式待机页开始分岔：队长在那里
        点「开始挑战」自己开队，队员要去聊天窗找队。战斗之后的三段（战斗、
        宝箱、结算）两条路线完全一致，直接复用。
        """
        if state == "HOME":
            return self._make_intent(ACTION_RETURN_TO_TERRITORY, state, confidence)
        if state == "MAIN_CITY":
            return self._make_intent(ACTION_ENTER_COOP_MODE, state, confidence)
        if state == "COOP_IDLE":
            # **体力不够就停在待机页等，不进招募频道。** 待机页是绕道的接缝
            # （`engine_router.DETOUR_SEAM_STATES`），停在这里日常任务才能按自己的
            # 间隔去收矿、领竞技币；而且这一页读得到体力，恢复了当场就知道。
            # 原先闸门只在招募频道里，实机 2026-10-13 夜里体力用光后一整夜都停在
            # 招募频道干等，日常任务一次都没做。
            if self._stamina_blocks_match():
                return None
            return self._make_intent(ACTION_OPEN_CHAT, state, confidence)
        if state == "CHAT_OTHER_CHANNEL":
            if self._stamina_blocks_match():
                return self._make_intent(ACTION_BACK_ARROW, state, confidence)
            return self._make_intent(ACTION_SWITCH_TO_RECRUIT_TAB, state, confidence)
        if state == "RECRUIT_CHANNEL":
            return self._decide_recruit_channel(state, confidence, recruit)
        if state == "RECRUIT_DIFFICULTY_PICKER":
            return self._decide_difficulty_picker(state, confidence, recruit)
        if state == "MEMBER_WAITING":
            return self._decide_member_waiting(state, confidence, member_waiting)
        if state == "TEAM_READY":
            # 队员理论上到不了这里（那是队长视角的页面）。真到了也不能点挑战：
            # 开局是队长的事，队员点那个位置只会点到「等待队长进入挑战」。
            self._log_wait_once("队员路线撞见队长视角的组队页，不发起挑战")
            return None
        if state == "BATTLE":
            return self._decide_battle(state, confidence, battle)
        if state == "BOSS_CHEST":
            return self._decide_boss_chest(state, confidence)
        if state in UPGRADE_STATES:
            return self._decide_upgrade(
                state, confidence, cards, can_refresh=UPGRADE_STATES[state]
            )
        if state == "VICTORY_RESULT":
            return self._decide_victory(state, confidence, result)
        if state == "FAILURE_RESULT":
            return self._decide_failure(state, confidence, result)
        if state == "DOUBLE_REWARD_CONFIRM":
            return self._decide_double_reward_confirm(state, confidence)
        if state == "DOUBLE_REWARD_CLAIMED":
            return self._return_to_lobby(state, confidence, result)
        if state == WEEKLY_CARD_STATE:
            return self._decide_weekly_card(state, confidence)
        return None

    def _decide_member_waiting(
        self, state: str, confidence: float, snapshot: MemberWaitingSnapshot | None
    ) -> ActionIntent | None:
        """队员等待页：非彩虹层什么都不点，彩虹层要先点「准备」。

        **跟着底部那颗按钮走，不去推算「现在是不是彩虹层」。** 推算要读出层名，
        而那一页的层名是艺术字；按钮却必然存在、必然只有三张脸。这与矿区
        「跟着底部那颗按钮走、不预先编排收矿与雇佣的顺序」是同一条思路。

        除「准备」外一律不点，包括认不出的时候——这一页的两个方向不对称：不点
        只是干等（与非彩虹层的正常行为一样），点错则是准备→取消→准备的死循环，
        而且日志上看不出任何异常。
        """
        from wechat_helper.policy.member_policy import ReadyButton

        if self._leave_clicks:
            return self._decide_leave_stuck(state, confidence)
        if snapshot is not None and snapshot.button is ReadyButton.CANCEL_READY:
            # **清零只认正面证据**：按钮变成「取消准备」说明先前那一下真的生效
            # 了。不拿「离开这一页」当清零——页面来回切是常态，那样会把预算清成
            # 摆设（招募频道那个「加入」预算踩过这个坑）。
            self._ready_attempts = 0
        stalled = self._ready_stall_check(snapshot)
        if stalled:
            if not self._stall_said:
                self._stall_said = True
                banned = self._blacklist.add(self._joined_fp)
                logger.info(
                    "已准备好 %.0f 秒队长还没开战，退队重抢；%s",
                    self._ready_stall_seconds,
                    f"这支队伍 {self._blacklist._seconds:.0f} 秒内不再进"
                    if banned
                    else "没取到这支队伍的名字指纹，无法拉黑",
                )
                self._joined_fp = None
            return self._make_intent(ACTION_LEAVE_TEAM, state, confidence)
        if not should_press_ready(snapshot):
            self._log_wait_once("已加入队伍，等队长点挑战——这一页不点任何东西")
            return None
        if self._ready_attempts >= MAX_READY_ATTEMPTS:
            # 点了这么多下按钮还写着「准备」，说明这一下压根没生效——多半是队伍
            # 已经散了而游戏没把人踢出队。**走结果通道**：它解释的是这一局为什么
            # 重来，与「体力只剩 N 点」同一条分界线。
            logger.info(
                "连着点了 %d 下「准备」都没反应，多半是队伍已经散了——退队重抢",
                self._ready_attempts,
            )
            return self._make_intent(ACTION_LEAVE_TEAM, state, confidence)
        self._log_wait_once("彩虹层：点「准备」，之后等队长开局")
        return replace(
            self._make_intent(ACTION_PRESS_READY, state, confidence),
            kind=ActionKind.CLICK_AT,
            point=snapshot.button_point,
        )

    def _decide_leave_stuck(self, state: str, confidence: float) -> ActionIntent | None:
        """点过「退队」还停在等待页：先等，再换返回箭头，再退一次，最后暂停。"""
        if self._clock() - self._leave_clicked_at < LEAVE_SETTLE_SECONDS:
            return None
        self.leave_stuck = True
        if self._leave_clicks == 1:
            logger.warning("点了「退队」页面没换，改点左下返回箭头")
            return self._make_intent(ACTION_BACK_ARROW, state, confidence)
        if self._leave_clicks == 2:
            logger.warning("返回箭头也没退出去，再点一次「退队」")
            return self._make_intent(ACTION_LEAVE_TEAM, state, confidence)
        logger.warning("「退队」和返回箭头都没反应，多半游戏卡住了，请重开小程序")
        self._reset_leave_ladder()  # 恢复运行后从头再试一遍
        if self._controller is not None:
            self._controller.pause("pause_leave_team_stuck")
        return None

    def _reset_leave_ladder(self) -> None:
        self._leave_clicks = 0
        self.leave_stuck = False

    def _note_leave_click(self) -> None:
        self._leave_clicks += 1
        self._leave_clicked_at = self._clock()

    def _ready_stall_check(self, snapshot: MemberWaitingSnapshot | None) -> bool:
        """准备好了（或无需准备）之后是不是已经等满 `READY_STALL_SECONDS`。

        只在按钮明确是「取消准备」（已准备）或「等待队长进入挑战」（非彩虹层）时计时；
        「准备」说明还没准备好、认不出则既不起算也不清零。
        """
        from wechat_helper.policy.member_policy import ReadyButton

        if self._ready_stall_seconds is None or snapshot is None:
            return False
        if snapshot.button is ReadyButton.READY:
            self._ready_since = None
            return False
        if snapshot.button not in (ReadyButton.CANCEL_READY, ReadyButton.WAITING_CAPTAIN):
            return False
        now = self._clock()
        if self._ready_since is None:
            self._ready_since = now
            return False
        return now - self._ready_since >= self._ready_stall_seconds

    def _tab_switch_intent(
        self, action: str, state: str, confidence: float, recruit: RecruitSnapshot
    ) -> ActionIntent:
        """切页签；短时间内切个不停就退出招募频道重进（保底）。

        切页签本身没副作用，所以平时不设上限；但页签被游戏自己跳走、或点位与
        实际页签对不上时，会每秒来回切一次、永远抢不了队。
        """
        now = self._clock()
        self._tab_switches = [t for t in self._tab_switches if now - t < TAB_SWITCH_WINDOW_SECONDS]
        self._tab_switches.append(now)
        if len(self._tab_switches) < TAB_SWITCH_LIMIT:
            return self._make_intent(action, state, confidence)
        self._tab_switches.clear()
        logger.warning(
            "招募频道页签 %d 秒内切了 %d 次还没稳住（合作模式亮=%s，保卫宠物亮=%s，"
            "要切的是「%s」）：退出招募频道重进。多半是游戏自己把页签跳走，或点位与"
            "实际页签对不上，请截一张底部页签条的图反馈",
            int(TAB_SWITCH_WINDOW_SECONDS), TAB_SWITCH_LIMIT,
            recruit.coop_tab_selected, recruit.pet_tab_selected, action,
        )
        return self._make_intent(ACTION_BACK_ARROW, state, confidence)

    def _decide_recruit_channel(
        self, state: str, confidence: float, recruit: RecruitSnapshot | None
    ) -> ActionIntent | None:
        """招募频道：先把难度筛出来，然后抢最底部那个「加入」。

        **读不出来不暂停。** 这与队长路线「拿不准就暂停」刻意相反：招募列表
        动态刷新、很多人抢，点空、列表空、按钮刚好滚出视野都是常态，暂停会让
        整条路线每隔几秒就要人工按一次 F8。这一页也没有任何"点错了会出事"的
        东西——最坏是这一帧什么都没做。
        """
        # 抢进去了却因体力不足打不了，占的是队长和另一个队友的时间。招募频道读不到
        # 体力（顶栏没露出来），用的是合作待机页那一帧缓存下来的读数，见
        # `stamina_policy` 的模块说明。**不够就退回待机页等**，不在这里干等：
        # 招募频道不是绕道的接缝，停在这里日常任务就永远轮不到（实机 2026-10-13）。
        # 排在难度筛选之前——反正不抢，筛了也白筛。
        if self._stamina_blocks_match():
            return self._make_intent(ACTION_BACK_ARROW, state, confidence)

        if recruit is None:
            self._log_wait_once("招募频道这一帧没读出内容，等下一帧")
            return None

        if self._pet_mode:
            if recruit.pet_tab_selected is not True:
                # **没确认「保卫宠物」亮着就绝不加入**，认不出也一样：列表里
                # 可能是合作模式的队伍。
                self._log_wait_once("招募频道先切到「保卫宠物」页签再抢队", important=True)
                return self._tab_switch_intent(ACTION_SELECT_PET_TAB, state, confidence, recruit)
        elif recruit.coop_tab_selected is False:
            # 保卫宠物亮着：列表里是**别的玩法**的队伍，抢进去就是去打保卫宠物。
            # 先切回来，这一帧什么都不抢。不设上限——点一个页签点不动不会有
            # 任何副作用，而在切回来之前**绝不点加入**，那才是要守住的东西。
            self._log_wait_once(
                "招募频道底部亮着的是「保卫宠物」，先切回「合作模式」再抢队", important=True
            )
            return self._tab_switch_intent(ACTION_SELECT_COOP_TAB, state, confidence, recruit)

        if not self.session.difficulty_filtered:
            if difficulty_filter_applies(recruit.picker_present, self._difficulty_layers):
                intent = self._make_intent(ACTION_OPEN_DIFFICULTY_PICKER, state, confidence)
                if recruit.picker_point is not None:
                    # 点在量出来的地方：新版把它挪了，登记坐标落在切换条中缝上。
                    intent = replace(intent, kind=ActionKind.CLICK_AT, point=recruit.picker_point)
                return intent
            if self._difficulty_layers and recruit.coop_tab_selected is not None:
                # **临时刹车**（2026-09-12）：新版界面（底部有合作模式/保卫宠物
                # 切换条）把「选择难度」往上挪了，识别层在新位置上认不出它。
                # 「认不出」在这里**不等于**「账号没有这个控件」——下面那条
                # 「跳过筛选直接抢」是给真没有控件的低等级账号的，放行的话就会
                # 抢进使用者明确不要的层（实机 01:39，配了彩虹1~4层却直接连点
                # 加入）。等新版难度弹框有了截图、能真正去勾，再拆掉这一段。
                self._log_wait_once(
                    "配了难度层（%s）却认不出「选择难度」——游戏更新后这个按钮挪了"
                    "位置，程序还没适配；为了不抢进别的层，先不抢队"
                    % "、".join(self._difficulty_layers),
                    important=True,
                )
                return None
            # 跳过筛选是个**有后果的决定**（这一轮会抢到任意难度的队伍），
            # 静默跳过的话，日志里只看到「点加入」，看的人根本不知道筛选没做。
            # 实机第一次跑正是这样：配了第10~12层，却直接开始抢队。
            self._log_wait_once(
                "跳过难度筛选，直接抢队："
                + (
                    "本轮没有配置难度层数"
                    if not self._difficulty_layers
                    else "页面上没认出「选择难度」控件"
                    f"（配置要的是 {'、'.join(self._difficulty_layers)}）"
                )
            )

        if recruit.join_point is None:
            self._log_wait_once("这一帧没有可点的「加入」，等新队伍刷出来")
            return None

        if self._join_resting():
            return None

        point = recruit.join_point
        fingerprint = None
        if recruit.join_candidates:
            # 从下往上挑第一个不在黑名单里的。
            for candidate in recruit.join_candidates:
                if self._blacklist.contains(candidate.name_crop):
                    continue
                point, fingerprint = candidate.point, candidate.name_crop
                break
            else:
                self._log_wait_once("列表里能加入的队伍都在黑名单里，等新队伍刷出来")
                return None
        self._pending_join_fp = fingerprint

        return replace(
            self._make_intent(ACTION_JOIN_TEAM, state, confidence),
            kind=ActionKind.CLICK_AT,
            point=point,
        )

    def _join_resting(self) -> bool:
        """这一轮的「加入」点满了没有；点满就歇着，歇够了重新开一轮。

        **不暂停。** 这一页的既定取舍是「读不出来也不暂停」——抢队点空是常态，
        暂停会让整条挂机路线断掉。列表自己在刷新，等一等就有新队伍。
        """
        if self._join_rest_until is None:
            return False
        if self._clock() < self._join_rest_until:
            return True
        self._reset_join_budget()
        return False

    def _reset_join_budget(self) -> None:
        self._join_attempts = 0
        self._join_rest_until = None

    def _decide_difficulty_picker(
        self, state: str, confidence: float, recruit: RecruitSnapshot | None
    ) -> ActionIntent | None:
        """难度弹框：勾还没勾的 → 看不见就拖 → 都勾完了就关掉。

        这里**读不出来要暂停**，与招募频道相反：弹框是自己点开的页面，读不出
        说明识别出了问题，而在一个看不懂的弹框上乱点是有代价的（可能取消掉
        已经勾上的层，也可能点到别处）。
        """
        if recruit is None:
            self._controller.pause("pause_difficulty_snapshot_missing")
            logger.info("难度弹框认不出内容，已暂停——不在看不懂的弹框上点击")
            return None

        # **看见它已经勾上了，和「我勾的」一样算数。** 原先只有点击成功那一下才
        # 记，屏幕上本来就打着勾的层（上一轮勾的、使用者手工勾的）只在当前可见时
        # 才算数，一滚出视野就又变回「还差」。两层分处一屏两端时就此拉锯：
        #   还差第12层 → 往下翻 → 还差第8层 → 往上翻 → 还差第12层 …
        # 实机 12:59 烧掉 11 次拖动，而使用者看到的是「12 层明明选上了，程序一直
        # 说没选上」。反方向没有风险：勾上的层只可能被**我们自己**点掉，而
        # `next_layer_to_tick` 从不点已勾的行。
        self.session.difficulty_ticked |= {
            row.name for row in recruit.visible_layers if row.ticked and row.name
        }
        ticked = frozenset(self.session.difficulty_ticked)
        row = next_layer_to_tick(self._difficulty_layers, recruit.visible_layers, ticked)
        if row is not None:
            if row.point is None:
                self._log_wait_once(f"「{row.name}」认出来了但没定位到坐标，等下一帧")
                return None
            return replace(
                self._make_intent(ACTION_TICK_DIFFICULTY_LAYER, state, confidence),
                kind=ActionKind.CLICK_AT,
                point=row.point,
                reason=f"勾选「{row.name}」",
            )

        seen = ticked | {row.name for row in recruit.visible_layers if row.ticked}
        remaining = layers_still_to_tick(self._difficulty_layers, frozenset(seen))
        if remaining and self.session.difficulty_scrolls >= MAX_DIFFICULTY_SCROLLS:
            logger.info(
                "难度列表拖了 %s 次仍然找不到 %s，放弃筛选直接去抢队——"
                "进错层比整条路线卡死轻。最后一屏看见的是：%s",
                self.session.difficulty_scrolls,
                "、".join(remaining),
                self._describe_visible(recruit),
            )
            remaining = ()

        if remaining:
            if recruit.scroll_from is None or recruit.scroll_to is None:
                self._log_wait_once(
                    f"还差 {'、'.join(remaining)}，但没量出拖动坐标，这一帧不拖"
                )
                return None
            # **每拖一次都说出这一屏看见了什么。** 原先只有拖完 N 次之后那句
            # 「仍然找不到」，于是现场分不出三种完全不同的原因：拖错了方向、
            # 层名认不出、还是这个账号根本没有那几层。实机上就撞见过——难度层
            # 字模是在 561x1040 上裁的、而画面缩放到 598x1116 才识别，「彩虹5层」
            # 被读成「彩虹7层」，日志里却只有一串「难度列表拖动 executed」。
            visible_names = tuple(row.name for row in recruit.visible_layers)
            direction = scroll_direction(remaining=remaining, visible=visible_names)
            if direction is None and not visible_names:
                # **一行都读不出来时不能干等。** 这一页唯一的出路就是拖动：不拖
                # 列表就永远停在读不出来的位置（多半停在半行上——行距 55 像素，
                # 行内搜索余量 19），下一帧读到的还是同一屏，永久卡死。实机上
                # 正是这么停住的，日志里只剩一句「没量出拖动坐标」然后一片空白。
                #
                # 所以照上一次的方向再拖一行。预算照吃，`MAX_DIFFICULTY_SCROLLS`
                # 那道闸负责收尾——否则这条兜底自己会变成新的死循环。
                direction = self.session.difficulty_direction
                if direction is None:
                    # 还没拖过就读不出来，连个方向都没有，拖哪边都是赌。按既定
                    # 取舍办：放弃筛选去抢队，**进错层比整条路线卡死轻**。
                    logger.info(
                        "难度弹框一行都没读出来、也还没拖过，放弃筛选直接去抢队"
                        "——还差 %s",
                        "、".join(remaining),
                    )
                    self.session.difficulty_filtered = True
                    return self._make_intent(
                        ACTION_CLOSE_DIFFICULTY_PICKER, state, confidence
                    )
                logger.info(
                    "难度弹框这一屏一行都没读出来，照上一次的方向（往%s）再拖一行"
                    "——不拖的话这一页永远出不去",
                    "上" if direction == "up" else "下",
                )
            elif direction is None:
                # 要的层其实就在视野里却没勾上，说明勾选那一步出了问题。这个不该
                # 靠拖动解决——拖哪边都是赌。
                self._log_wait_once(
                    f"还差 {'、'.join(remaining)}，但看不出它们在哪一边"
                    f"（这一屏：{self._describe_visible(recruit)}），这一帧不拖"
                )
                return None
            if self._difficulty_stuck(visible_names, direction):
                # 同一屏、同一方向连着出现两次 = 列表没动，到头了。继续拖是纯浪费，
                # 而使用者看到的正是这一段：「滑到第一层，然后还一直往上拖」。
                logger.info(
                    "难度列表已经拖到%s了，还差 %s——这个账号多半没有这几层，放弃筛选",
                    "顶" if direction == "up" else "底",
                    "、".join(remaining),
                )
                self.session.difficulty_filtered = True
                return self._make_intent(
                    ACTION_CLOSE_DIFFICULTY_PICKER, state, confidence
                )
            # 走明细：一轮筛选能拖十几次，每次一条。**收手那几条仍是 INFO**
            # （拖到顶了、拖满了次数、一行都读不出来）——那几条才需要人看见。
            detail(
                "难度筛选第 %s 次拖动（往%s翻）：还差 %s；这一屏看见 %s",
                self.session.difficulty_scrolls + 1,
                "上" if direction == "up" else "下",
                "、".join(remaining),
                self._describe_visible(recruit),
            )
            # **两个方向都要能拖。** 手势本身是对称的，往下翻就把起止点对调。
            # 原先方向写死成往上翻（「普通层在彩虹段上方」），配彩虹6层及以下就
            # 永远找不到——那些层在初始视野下面。
            start, end = recruit.scroll_from, recruit.scroll_to
            if direction == "down":
                start, end = end, start
            self.session.difficulty_direction = direction
            return replace(
                self._make_intent(ACTION_SCROLL_DIFFICULTY_LIST, state, confidence),
                kind=ActionKind.DRAG,
                drag_from=start,
                drag_to=end,
                reason=f"还差 {'、'.join(remaining)}，不在视野里，往{'上' if direction == 'up' else '下'}翻",
            )

        return self._make_intent(ACTION_CLOSE_DIFFICULTY_PICKER, state, confidence)

    def _difficulty_stuck(self, visible: tuple, direction: str) -> bool:
        """列表拖不动了（到顶或到底）吗？

        判据取「这一屏看见什么」而不是「拖了几次」：次数到头只说明**拖够了**，
        而拖不动说明**再拖也没用**，两者该有不同的结局。

        要求连续 `_STUCK_REPEATS` 次完全相同才算数，**不是一次**：拖动之后画面
        未必立刻刷新（惯性滚动、点击后等待落在动画中间），一帧相同就判到头会把
        正常的滚动误判成卡住，然后提前放弃筛选。多等两帧的成本是几百毫秒。
        """
        if not visible:
            # **「一行都读不出来」两次说明不了列表动没动。** 算进去的话日志会写
            # 「已经拖到顶了」——一个与事实无关的解释，而排查全靠这句话。指纹
            # 也不更新：读不出来的这几帧不该冲掉上一屏，否则真正的「同一屏两次」
            # 会被它隔开、永远凑不齐。
            return False
        fingerprint = (direction, visible)
        if fingerprint == self._last_difficulty_view:
            self._difficulty_repeats += 1
        else:
            self._last_difficulty_view = fingerprint
            self._difficulty_repeats = 0
        return self._difficulty_repeats >= _STUCK_REPEATS

    @staticmethod
    def _describe_visible(recruit: RecruitSnapshot) -> str:
        """把当前一屏的五行读成一句话，供日志用。

        认不出的行显示成「?」而不是省略：「五行里有两行认不出」和「只有三行」
        是两件完全不同的事，省掉之后现场分不出来。
        """
        if not recruit.visible_layers:
            return "（一行都没读出来）"
        return "、".join(
            f"{row.name or '?'}{'✓' if row.ticked else ''}"
            for row in recruit.visible_layers
        )

    def _log_wait_once(self, reason: str, *, important: bool = False) -> None:
        """记录「这一帧为什么不动作」，同一原因不重复刷屏。

        不动作的时候比动作时更需要解释自己——否则日志里只有一片空白，看的人
        无从判断是「在正常等待」还是「卡住了」。

        **默认走明细**：「在等」是常态，一局里能等出几十条（等队长、这一帧没
        读出内容、没有可点的「加入」……）。

        **`important=True` 的走结果通道，精简模式下照样看得见。** 分界线是
        「它解释的是不是**整个程序**为什么不动」：等队长开局是这一页的正常节奏，
        而「体力不够，合作模式先等着」解释的是接下来几十分钟里什么都不会发生
        ——把它压掉之后，人看到的是一片空白外加邀请那条支路每分钟喊一句
        「多半是队伍已满」，而真正的原因一个字都没有。实机 2026-08-09 19:52~20:14
        就是这样，那次是这个开关刚上线当天。
        """
        if reason == self._last_wait_reason:
            return
        self._last_wait_reason = reason
        if important:
            logger.info(reason)
            return
        detail(reason)

    def _decide_failure(
        self, state: str, confidence: float, result: ResultSnapshot | None = None
    ) -> ActionIntent | None:
        """战斗失败：点「返回」，接着打下一局。

        这里曾经是暂停，理由是「在失败页点返回等于自动消耗下一张挑战票」。那个
        理由是错的——**票在开局时就已经扣掉了**，胜负都一样。停在这一页保不住
        任何东西，代价却是每输一局都要人工按一次 F8。

        与胜利页只差一处：**绝不领双倍奖励**。输了那一页的「双倍奖励」翻的是零，
        白扣一次每日次数，所以不看 `claim_double_reward` 开关。

        本局的清理（重置会话、记一笔当日局数）不在这里做，而在 `step` 观测到
        **离开**结算页时统一做——停在这一页的那几帧不能重复计数。日志同理，
        由进入该页时打一次，这里每帧都会被调用。

        「返回」的位置与胜利页一样是量出来的：失败页同样有那两种版式。
        """
        handled, like = self._like_step(state, confidence, result)
        if handled:
            return like
        return self._return_to_lobby(state, confidence, result)

    def _like_step(
        self, state: str, confidence: float, result: ResultSnapshot | None
    ) -> tuple[bool, ActionIntent | None]:
        """结算页给队友点赞：返回 ``(是否由这一步接管本帧, 意图)``。

        看得见队友头像旁的大拇指、这一局还没点过就点一下；点完等
        `LIKE_SETTLE_SECONDS` 再做别的（尤其「返回」），让点赞走完。**只点一次**：
        不靠图标变没变来判断，靠 `session.liked`（执行成功才置位，门控拒绝则下一帧重试）。
        """
        if self.session.liked and self.session.liked_at is not None:
            if self._clock() - self.session.liked_at < LIKE_SETTLE_SECONDS:
                return True, None
            return False, None
        if self._like_teammate and not self.session.liked and result is not None \
                and result.like_point is not None:
            return True, replace(
                self._make_intent(ACTION_LIKE_TEAMMATE, state, confidence),
                kind=ActionKind.CLICK_AT,
                point=result.like_point,
            )
        return False, None

    def notify_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """回填 `ActionExecutor.execute` 的执行结果，确认成功后才置位幂等标志。

        只有 `EXECUTED`（真实点击已发送）与 `DRY_RUN`（通过全部安全门控、
        仅因演练模式未发真实输入）视为成功；其余拒绝/异常结果不置位，
        下一次 `step` 会重新产生同一动作意图（重试）。重试期间的重复点击
        风险由 `ActionExecutor` 的冷却门控兜底。
        """
        if intent.action == ACTION_UNKNOWN_EDGE_BLANK:
            self._edge_recovery.notify(outcome)
            return
        if outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return
        if intent.action == ACTION_PUBLISH_RECRUIT:
            self.session.recruit_published = True
        elif intent.action == ACTION_BULK_INVITE:
            self.session.bulk_invited = True
        elif intent.action == ACTION_OPEN_FRIENDS_TAB:
            self.session.friends_tab_opened = True
        elif intent.action == ACTION_GUILD_RECRUIT:
            self.session.guild_recruited = True
        elif intent.action == ACTION_INVITE_FRIENDS:
            self.session.friends_invited = True
        elif intent.action == ACTION_INVITE_NAMED_FRIEND:
            self.session.named_friend_invited = True
        elif intent.action == ACTION_RETURN_TO_LOBBY:
            self._return_attempts += 1
            self._last_return_at = self._clock()
        elif intent.action == ACTION_LIKE_TEAMMATE:
            self.session.liked = True
            self.session.liked_at = self._clock()
        elif intent.action == ACTION_OPEN_RESULT_CHEST:
            # 幂等标记要等这里（执行成功）才置位，门控拒绝时下一帧还能重试
            # ——与 `double_reward_claimed` 同一条路数。**这正是原先缺的
            # 那一支**：原先 `notify_result` 完全没有 `ACTION_OPEN_RESULT_CHEST`
            # 分支，于是没有任何东西记得住「这一侧点过了」，只要这一帧还看得见
            # 箱子就每帧点一次、永远不停。
            #
            # **节流的计时点也在这里**（不是每次产生意图就重置），门控拒绝的
            # 那一下根本没发出去，不该占节流——与「点了没反应」是两回事。
            self._last_chest_click_at = self._clock()
            self._chest_settled_at = self._clock()
            if intent.reason == _CHEST_REASON_LEFT:
                self.session.chest_opened_left = True
            elif intent.reason == _CHEST_REASON_RIGHT:
                self.session.chest_opened_right = True
        elif intent.action == ACTION_KICK_TEAMMATE:
            # 请离之后页面退回待邀请页：**幂等标记必须清掉**，否则不会再发招募，
            # 程序会停在一个空队伍前面等一个永远不会来的人。
            self._teammate_since = None
            self.reset_session()
        elif intent.action == ACTION_SCROLL_FRIEND_LIST:
            # 拖了一次还没找到人。连着 `MAX_FRIEND_SCROLL_REPEATS` 次就当到底了。
            self._friend_scroll_misses += 1
        elif intent.action == ACTION_CLAIM_COOP_TICKET:
            # **跟随执行结果**：门控拒绝那一下根本没发出去，不该吃预算。清零不在这里，
            # 在「看见没有红点」那一刻（`_decide_claim_coop_ticket`）。
            self._ticket_clicks += 1
        elif intent.action == ACTION_PRESS_READY:
            # **跟随执行结果**，理由与 `ACTION_JOIN_TEAM` 一字不差：门控拒绝那
            # 一下根本没发出去，与「点了没反应」是两回事，不该吃预算。
            self._ready_attempts += 1
        elif (
            intent.action == ACTION_BACK_ARROW
            and intent.state == "MEMBER_WAITING"
            and self._leave_clicks
        ):
            self._note_leave_click()
        elif intent.action == ACTION_LEAVE_TEAM:
            self._note_leave_click()
            # 退队之后页面退回合作模式待机页，既有队员路线自己会再去抢一支。
            # **预算要清掉**，否则下一支队伍一进去就直接退队。
            self._ready_attempts = 0
            self._ready_since = None
            self._stall_said = False
            self.reset_session()
        elif intent.action == ACTION_START_BATTLE:
            self.session.challenge_started = True
            # 重试的计时从**真正点出去**那一刻起算（门控拒绝的那一下不算）。
            self.session.challenge_clicked_at = self._clock()
        elif intent.action == ACTION_CLAIM_DOUBLE_REWARD:
            self.session.double_reward_claimed = True
            # 领双倍额外再扣 20 点，同样当场记账——理由与开局那一笔一样：
            # 从这里到下一次读得到体力的页面之间隔着整个结算流程。
            if self._stamina is not None:
                self._stamina.spend_double_reward()
        elif intent.action == ACTION_REFRESH_UPGRADE:
            # 每局只能刷新一次；与其它幂等标记一样，确认成功后才置位。
            self.session.upgrade_refresh_used = True
        elif intent.action == ACTION_OPEN_UPGRADE:
            if self._spend is not None:
                self._spend.note(spend_policy.UPGRADE)
        elif intent.action in (ACTION_SUMMON, ACTION_SUMMON_FAST):
            if self._spend is not None and intent.action == ACTION_SUMMON:
                self._spend.note(spend_policy.SUMMON)
            # 每召唤 5 次随机解锁 1 格；只统计确认成功的召唤，被拒绝的不算。
            self.session.summon_count += 1
            # 先记一笔"召唤过了"；下一帧如果英雄数涨了会被清零。
            self.session.pointless_summons += 1
        elif intent.action == ACTION_TICK_DIFFICULTY_LAYER:
            # 记下这一层已经勾过。弹框一次只露 5 行，勾完往下拖之后先前那些行
            # 就看不见了——不记的话会以为它还没勾，拖回去再点一次，那是取消勾选。
            layer = intent.reason.removeprefix("勾选「").removesuffix("」")
            if layer:
                self.session.difficulty_ticked.add(layer)
                # 勾到东西说明方向没错，先前那些拖动不算"白拖"。
                self.session.difficulty_scrolls = 0
        elif intent.action == ACTION_PICK_HERO:
            self.session.transform_pending = True
            self.session.transform_waited = 0
            self.session.transform_unknown_frames = 0
        elif intent.action == ACTION_TRANSFORM:
            self.session.transform_pending = False
            self.session.transform_waited = 0
            self.session.transforms_used += 1
            logger.info(
                "用了变身术（本局第 %s/%s 次）",
                self.session.transforms_used,
                self._transforms_per_battle,
            )
        elif intent.action == ACTION_RELEASE_MOUNT:
            # **跟随执行结果**：门控拒绝那一下根本没发出去，技能还在屏幕上，
            # 记成「放过了」会让疏通规则以为队列已经往前走了（与点击预算同一条）。
            if intent.reason:
                名 = intent.reason.split("「")[-1].rstrip("」")
                if 名:
                    self._mount_released.add(名)
        elif intent.action == ACTION_RELEASE_MECHANISM:
            if intent.reason:
                名 = intent.reason.split("「")[1].split("」")[0]
                self._mechanism.mark_released(名, self._clock())
        elif intent.action == ACTION_JOIN_TEAM:
            # **跟随执行结果，不跟随意图产生**：门控拒绝那一下根本没发出去，
            # 与「点了没反应」是两回事，不该吃预算（`rejected_unregistered_action`
            # 那一课的反面——那种是永久拒绝，才必须吃）。
            self._join_attempts += 1
            self._joined_fp = self._pending_join_fp
            if (
                self._join_attempts >= self._join_attempts_limit
                and self._join_rest_until is None
            ):
                self._join_rest_until = self._clock() + self._join_rest_seconds
                # **印实例值而不是常量**：两者不一致时，对着日志根本复现不出行为。
                logger.info(
                    "这一轮点了 %s 下「加入」还没进队，先放下，%.0f 秒后再抢——"
                    "多半是队伍已满，或者点在了刚滚走的那一条上",
                    self._join_attempts,
                    self._join_rest_seconds,
                )
        elif intent.action == ACTION_SCROLL_DIFFICULTY_LIST:
            self.session.difficulty_scrolls += 1
        elif intent.action == ACTION_CLOSE_DIFFICULTY_PICKER:
            # 关掉弹框才算这一轮筛完。提前置位的话，关弹框那一下要是被门控拒了，
            # 弹框会一直挡着下面的「加入」按钮，而程序以为已经在抢队了。
            self.session.difficulty_filtered = True
            self._difficulty_confirmed = True
            self._games_since_difficulty = 0

    def _decide_invite_dialog(
        self,
        state: str,
        confidence: float,
        invite_dialog=None,
    ) -> ActionIntent | None:
        """邀请弹窗：按勾选的招募方式依次发出去，全做完再**关掉弹窗**。

        关弹窗这一步不能省：弹窗盖住组队大厅，不关就看不见队友有没有进来，
        引擎会一直停在本状态，永远等不到 `TEAM_READY`。

        `invite_dialog` 缺席时（没接识别器的老调用方）按「推荐页签 + 只开公开
        招募」处理——与这个功能上线之前的行为完全一致。
        """
        snapshot = invite_dialog
        tab = snapshot.tab if snapshot is not None else InviteTab.RECOMMEND
        named = snapshot.named_friend if snapshot is not None else None
        action = next_captain_invite_action(
            modes=self._recruit_modes,
            tab=tab,
            progress=InviteProgress(
                published=self.session.recruit_published,
                bulk_invited=self.session.bulk_invited,
                guild_recruited=self.session.guild_recruited,
                friends_invited=self.session.friends_invited,
                named_invited=self.session.named_friend_invited,
                friend_list_exhausted=self._friend_list_exhausted(named),
            ),
            named_friend=named,
        )
        if action is None:
            # 页签认不出。**不暂停**——弹窗是自己点开的，下一帧多半就认出来了；
            # 而在一个看不懂的弹框上，点「公会招募」和点「发布招募」是两件
            # 完全不同的事。
            self._log_wait_once("邀请窗认不出是哪个页签，这一帧不点")
            return None

        if action is CaptainInviteAction.INVITE_NAMED_FRIEND:
            if named is None or named.invite_point is None:
                self._log_wait_once("认出了指定好友却没有坐标，这一帧不点")
                return None
            return replace(
                self._make_intent(ACTION_INVITE_NAMED_FRIEND, state, confidence),
                kind=ActionKind.CLICK_AT,
                point=named.invite_point,
                reason=f"邀请指定好友「{named.name}」",
            )

        if action is CaptainInviteAction.SCROLL_FRIEND_LIST:
            if snapshot is None or snapshot.scroll_from is None or snapshot.scroll_to is None:
                self._log_wait_once("要拖好友列表，但没量出拖动坐标，这一帧不拖")
                return None
            return replace(
                self._make_intent(ACTION_SCROLL_FRIEND_LIST, state, confidence),
                kind=ActionKind.DRAG,
                drag_from=snapshot.scroll_from,
                drag_to=snapshot.scroll_to,
                reason="在好友列表里找指定好友，往上翻一行",
            )

        return self._make_intent(_INVITE_ACTION_NAMES[action], state, confidence)

    def _friend_list_exhausted(self, named) -> bool:
        """好友列表是不是已经拖到底了。

        判据是「连着 `MAX_FRIEND_SCROLL_REPEATS` 帧都没找到人」。**三帧而不是
        一帧**：拖动之后画面未必立刻刷新（惯性滚动、点击后等待恰好落在动画
        中间），一帧就收手会把正常滚动误判成卡住——与难度弹框同一条。
        """
        if named is not None:
            self._friend_scroll_misses = 0
            return False
        return self._friend_scroll_misses >= MAX_FRIEND_SCROLL_REPEATS

    def _captain_stops_here(self) -> bool:
        """队长路线被拦下了吗（合作券不够、又没处可降）。

        闸门放在这两页（`COOP_IDLE` 与 `TEAM_LOBBY_EMPTY`）而不是点「挑战」
        之前：那两页正是「这一局还没投入任何东西」的点，而招来了队友再发现
        开不了局，浪费的是别人的时间——与体力那道闸同一个位置、同一个理由。
        """
        if self._daily_limit_blocks_match():
            return True
        if not self.captain_barred:
            return False
        # **必须走结果通道。** 它解释的是接下来整个运行里合作模式为什么不再
        # 当队长——压进明细的话日志一片空白，人只能得出「程序不动了」。
        self._log_wait_once(self._captain_bar_reason, important=True)
        return True

    def _stamina_blocks_match(self) -> bool:
        """体力够不够开下一局；顺手把「这一局领不领双倍」定下来。

        **等体力是常态不是异常，所以不暂停**——与「等不到队友是重来而不是
        暂停」同一条：暂停意味着每次都要人工按 F8，而挂机的前提是人不在。

        没接计数器、或一次都没读到过时一律放行（`StaminaTracker.verdict`
        自己保证）：那四页实测 13/13 都读得出，读不出属罕见，而判成「不够」
        会让程序彻底不打副本。

        **判定为够时才写 `double_reward_affordable`**：不够的那一帧不该去动
        上一局留下的结论，何况这一局根本还没开始。
        """
        if self._daily_limit_blocks_match():
            return True
        if self._stamina is None:
            return False
        verdict = self._stamina.verdict()
        if verdict.can_match:
            self.session.double_reward_affordable = verdict.can_claim_double
            if not verdict.can_claim_double and self._claim_double_reward:
                # 它改变了这一局的行为（开着双倍却不领），属于「结果」。
                self._log_wait_once(
                    f"体力 {verdict.points} 点，够打这一局但不够再领双倍"
                    f"（领双倍要额外 {STAMINA_PER_DOUBLE_REWARD} 点）：照常打，这一局跳过双倍",
                    important=True,
                )
            return False
        # **这一条必须看得见。** 它解释的是接下来几十分钟里整个合作模式为什么
        # 一动不动——压掉之后日志是一片空白，人只能得出「程序卡住了」。
        self._log_wait_once(
            f"体力只剩 {verdict.points} 点，打一局要 {STAMINA_PER_BATTLE} 点，"
            f"还差 {verdict.missing} 点（约 {verdict.wait_seconds // 60} 分钟）："
            "合作模式先等着，日常任务照常做",
            important=True,
        )
        return True

    def _decide_team_lobby(self, state: str, confidence: float) -> ActionIntent | None:
        """空组队大厅：没邀请过就开邀请；已邀请过就等队友，等不到再来一轮。

        **等不到人是重来而不是暂停。** 凑不齐队友是常态，暂停意味着每次都要
        人工干预，自动化就断在这里了。重来的代价只是再点几下，没有副作用——
        招募与邀请都不消耗任何东西（真正消耗挑战票的是 `TEAM_READY` 里的
        「挑战」，那一步另有票券保护）。
        """
        invited = self.session.recruit_published and self.session.bulk_invited
        if not invited:
            # 招来了队友却打不了，浪费的是别人的时间——所以闸门放在开邀请窗之前。
            if self._stamina_blocks_match():
                return None
            self._waiting_since = None
            self._log_recruit_modes_once()
            return self._make_intent(ACTION_OPEN_INVITE_LIST, state, confidence)

        now = self._clock()
        if self._waiting_since is None:
            self._waiting_since = now
            return None

        if now - self._waiting_since < self._invite_timeout_seconds:
            return None

        # 等够了还没人来：清掉幂等标记，下一帧会重新打开邀请弹窗走一整轮。
        self._invite_rounds += 1
        self.session.recruit_published = False
        self.session.bulk_invited = False
        self._waiting_since = None
        logger.info(
            "等待 %.0f 秒仍无队友加入，开始第 %d 轮邀请",
            self._invite_timeout_seconds,
            self._invite_rounds + 1,
        )
        return self._make_intent(ACTION_OPEN_INVITE_LIST, state, confidence)

    def _decide_team_ready(
        self, state: str, confidence: float, lobby: TeamLobbySnapshot | None
    ) -> ActionIntent | None:
        """队友已加入的组队大厅：确认票券后点击"挑战"，一局只成功执行一次。

        「一次」有两道兜底，见 `CHALLENGE_RETRY_SECONDS`：回到空大厅就清标记（在 `step` 的状态
        切换处），以及点了之后页面一直停在这里超时就放开重点（下面）。
        """
        if self.session.challenge_started and not self._challenge_retry_due():
            return None

        # 每日局数上限排在票券检查之前：打满了就该停手，**票还有也不打**。
        # 检查点选在这里而不是别处——这是一局真正开始消耗的时刻。
        if self._daily_limit_blocks_match():
            return None

        if lobby is None:
            # 没有大厅快照就无法确认队友是否真的加入、票券是否充足——
            # 暂停并记录，绝不静默空转，也绝不盲点"挑战"消耗票券。
            self._controller.pause("pause_team_snapshot_missing")
            return None

        decision = decide_challenge(lobby)
        if decision is ChallengeDecision.CHALLENGE:
            # 真正扣体力的就是这一下。上面那道闸拦在开邀请窗之前，但队友
            # 可能是上一轮招来的，那时体力还够。
            if self._stamina_blocks_match():
                return None
            self._teammate_since = None
            return self._make_intent(ACTION_START_BATTLE, state, confidence)

        kick = self._kick_if_not_ready(state, confidence, lobby)
        if kick is not None:
            return kick
        if decision is ChallengeDecision.PAUSE_NO_TICKET:
            self._controller.pause("pause_no_challenge_ticket")
        elif decision is ChallengeDecision.PAUSE_TICKET_UNKNOWN:
            self._controller.pause("pause_ticket_unknown")
        else:
            self._log_waiting_reason(lobby)
        return None

    def _challenge_retry_due(self) -> bool:
        """**兜底 B**：点了「挑战」之后页面一直停在组队页，超时就放开重点一次。

        放开之后仍要走完下面的每日局数、票数、体力三道闸——重试不是绕过它们。
        """
        s = self.session
        if s.challenge_clicked_at is None or s.challenge_retries >= MAX_CHALLENGE_RETRIES:
            return False
        waited = self._clock() - s.challenge_clicked_at
        if waited < CHALLENGE_RETRY_SECONDS:
            return False
        s.challenge_retries += 1
        s.challenge_started = False
        s.challenge_clicked_at = None
        logger.warning(
            "点了「挑战」%.0f 秒后页面还停在组队页（队友多半在开打前退了又换了人），"
            "再点一次（第 %s/%s 次）",
            waited, s.challenge_retries, MAX_CHALLENGE_RETRIES,
        )
        return True

    def _reset_return_budget(self) -> None:
        self._return_attempts = 0
        self._last_return_at = None
        self._return_warned = False

    def _reset_chest_budget(self) -> None:
        self._chest_attempts = 0
        self._last_chest_click_at = None
        self._chest_warned = False
        self._chest_settled_at = None

    @property
    def result_return_attempts(self) -> int:
        """结算页上「返回」已经点了几次。供测试与排查用。"""
        return self._return_attempts

    def _log_recruit_modes_once(self) -> None:
        """每轮说一次「这一轮用哪几种方式招人」。

        **必须说**：四个开关不互斥，光看日志里的动作分不出是配置如此、还是漏了
        一种——「只配了公开招募」和「配了四种但三种没生效」在动作序列上一模一样。

        **每轮只说一次**：这个方法每帧都会被调用，每帧都说会把日志淹掉（与
        「等待队友」那句同一条）。标记跟着会话走，重新邀请一轮时会再说。
        """
        if self._recruit_modes_logged:
            return
        self._recruit_modes_logged = True
        modes = self._recruit_modes
        chosen = (
            [
                name
                for name, on in (
                    ("公开招募", modes.public),
                    ("工会招募", modes.guild),
                    ("好友招募", modes.friends),
                    ("指定好友招募", modes.named_friend),
                )
                if on
            ]
            if modes is not None
            else ["公开招募"]
        )
        extra = ""
        if modes is not None and modes.named_friend and modes.friend_name:
            extra = f"（指定好友：{modes.friend_name}）"
        logger.info("这一轮的招募方式：%s%s", "、".join(chosen), extra)

    def _kick_if_not_ready(
        self, state: str, confidence: float, lobby: TeamLobbySnapshot
    ) -> ActionIntent | None:
        """队友进来了却迟迟不准备——等满一个超时就请离，重新招一个。

        彩虹层要队员先点「准备」，队长才点得动「挑战」。等不到时既不能干等
        （这一局就废在这儿了），也不能盲点那颗灰按钮。

        **计时从看见队友那一刻起算**，不是从进入本局起算：等待队友那一段另有
        自己的计时器（`_waiting_since`），拿它来算的话，刚匹配上就会被请离——
        谁都来不及准备。

        **没队友时不点**：那颗「请离」按钮根本不在，点了会落在别处。

        计时 `TEAMMATE_NOT_READY_SECONDS`（30 秒，使用者 2026-12-21 拍板；原先复用
        「等待队友超时秒数」的 60 秒）。
        """
        if not lobby.kick_button_visible:
            self._teammate_since = None
            return None
        now = self._clock()
        if self._teammate_since is None:
            self._teammate_since = now
            return None
        if now - self._teammate_since < self._teammate_ready_seconds:
            return None
        logger.info(
            "队友进来 %.0f 秒还没准备（彩虹层要队员先点「准备」），请离重新招一个",
            now - self._teammate_since,
        )
        return self._make_intent(ACTION_KICK_TEAMMATE, state, confidence)

    def _log_waiting_reason(self, lobby: TeamLobbySnapshot) -> None:
        """说明当前在等哪个信号。同一原因只记一次，避免每帧刷屏。

        等待本身是对的——队友没到齐就不该点挑战——但**不动作的时候更需要
        解释自己**：只看到程序不动，分不清是正常等待还是某个信号认不出来。
        实机曾在这里静默停了 5.5 秒，直到队友退出都没留下任何线索。
        """
        missing = [
            name
            for name, ok in (
                ("邀请占位仍在（队友尚未入座）", not lobby.invite_placeholder_visible),
                ("队友卡片", lobby.teammate_card_visible),
                ("请离按钮", lobby.kick_button_visible),
                ("挑战按钮可用", lobby.challenge_button_enabled),
            )
            if not ok
        ]
        reason = "、".join(missing) if missing else "（信号齐备但决策仍为等待）"
        if reason == self._last_wait_reason:
            return
        self._last_wait_reason = reason
        logger.info("等待队友：缺少 %s；票券 %s", reason, lobby.challenge_tickets)

    @property
    def ready_fill_only(self) -> bool:
        return self._ready_fill_only

    @property
    def transforms_remaining(self) -> int:
        return max(0, self._transforms_per_battle - self.session.transforms_used)

    def _decide_battle(
        self, state: str, confidence: float, battle: BattleSnapshot | None
    ) -> ActionIntent | None:
        """战斗中：把 `battle_policy` 的决策翻译成「召唤」或「打开强化面板」。

        `wait`（钱不够）返回 ``None`` 继续等下一帧——这是正常的战斗节奏，不是
        异常，绝不能暂停整个流程；而 `battle` 缺失说明调用方没接上棋盘/资源
        识别，那是接线 bug，必须暂停暴露出来（与强化选卡的处理一致）。

        `merge` 产生的是 `ActionKind.DRAG`——把一格拖到另一格上。哪两格由
        `battle.merge_pair` 给出（纯逻辑算的格位下标），坐标由 `slot_point`
        回调换算；没接上回调时暂停（接线 bug），绝不用猜的坐标去拖。
        """
        if battle is None:
            self._controller.pause("pause_battle_snapshot_missing")
            return None

        # 场上英雄数一变，先前那些「白召唤」就不算数了：位置是真的。
        # （准备阶段的铺场召唤也要靠它判断「召唤了但没涨」，所以排在准备分支前面。）
        if (self._ready_deadline_enabled and battle.ready_prompt
                and self.session.ready_started_at is None):
            self.session.ready_started_at = self._clock()

        if battle.occupied_slots != self._last_occupied_slots:
            self._last_occupied_slots = battle.occupied_slots
            self.session.pointless_summons = 0

        # 点英雄后等详情面板，不能在动画间隙合成目标或召唤新英雄。
        # 即使这一帧目标格没读出，也要先走完等待／超时兜底。
        if self.session.transform_pending:
            self._decide_transform(state, confidence, battle)
            return None

        if not battle.ready_prompt:
            self.session.ready_started_at = None
        # 「等待中」还没开打：坐骑技能跟着波次放，这时放是白放。
        if not battle.ready_prompt and not battle.ready_waiting:
            mount = self._decide_mount(state, confidence, battle)
            if mount is not None:
                return mount
            mechanism = self._decide_mechanism(state, confidence, battle)
            if mechanism is not None:
                return mechanism

        if battle.board_action_pending:
            return None

        if self._ready_fill_only and battle.ready_prompt:
            return self._decide_ready_phase(state, confidence, battle)

        # 显式配置的准备时限也覆盖新复制/变身；已发送动作的回看仍先完成。
        if (self._ready_deadline_enabled and battle.ready_prompt
                and self._clock() - self.session.ready_started_at >= self._ready_max_seconds):
            self._log_wait_once("准备阶段已达配置时限，点击准备完成", important=True)
            return self._make_intent(ACTION_BATTLE_READY, state, confidence)

        if battle.copy_pair is not None:
            if battle.copy_points is not None:
                return ActionIntent(
                    action=ACTION_COPY_LOKI, kind=ActionKind.DRAG,
                    state=state, state_version=self._state_version, confidence=confidence,
                    drag_from=battle.copy_points[0], drag_to=battle.copy_points[1],
                    reason=f"特殊洛基格{battle.copy_pair[0]}复制同星主C格{battle.copy_pair[1]}（星级不变）",
                )
            intent = self._make_merge_intent(state, confidence, battle.copy_pair)
            if intent is None:
                return None
            return replace(
                intent, action=ACTION_COPY_LOKI,
                reason=f"特殊洛基格{battle.copy_pair[0]}复制同星主C格{battle.copy_pair[1]}（星级不变）",
            )

        # **能合成就先合成，合不动了才变身**（使用者 2026-11-30）。准备阶段不合成。
        if not battle.ready_prompt and battle.merge_available:
            return self._make_merge_intent(state, confidence, battle.merge_pair)

        transform = self._decide_transform(state, confidence, battle)
        if transform is not None:
            return transform

        if battle.ready_prompt:
            return self._decide_ready_phase(state, confidence, battle)

        action = choose_battle_action(battle)
        if self._spend is not None and action != "merge":
            has_empty = battle.occupied_slots < battle.unlocked_slots
            self._spend.observe(board_full=not has_empty, star=battle.carry_star)
            action = self._spend.decide(
                can_summon=battle.can_afford_summon and has_empty,
                can_upgrade=battle.can_afford_upgrade, has_empty=has_empty,
                below_min=battle.hero_count < battle.min_heroes_on_board,
            )
        if action == "summon":
            if self.session.pointless_summons >= MAX_POINTLESS_SUMMONS:
                self._log_wait_once(
                    f"连续召唤 {self.session.pointless_summons} 次场上英雄数都没变"
                    f"（读到 {battle.occupied_slots} 个、{battle.unlocked_slots} 格已解锁），"
                    "判定那个空位是误读，暂停召唤；强化与合成照常"
                )
                if battle.can_afford_upgrade:
                    return self._make_intent(ACTION_OPEN_UPGRADE, state, confidence)
                return None
            return self._make_intent(ACTION_SUMMON, state, confidence)
        if action == "upgrade":
            return self._make_intent(ACTION_OPEN_UPGRADE, state, confidence)
        # "wait"：银币不足，继续攒钱，不产生任何动作。
        return None

    def _decide_ready_phase(
        self, state: str, confidence: float, battle: BattleSnapshot
    ) -> ActionIntent:
        """准备阶段：**先把棋盘招满、或者把召唤的银币用光，再点「准备完成」**。

        和部分队友打时，选完技能会先进这一段，顶上一条倒计时加一颗按钮，点了（或倒计时
        走完）才开打。2026-10-06 的做法是一看见就点——使用者 2026-10-09 指出不友好：这一段
        里银币已经到手、而战斗还没开始，正是把场面铺满的最好时机。

        - 还有空的已解锁格、而且买得起召唤 → 点召唤（`ACTION_SUMMON_FAST`，点击后等得短一些）；
          召唤 5 次会解锁一格，所以会一直招到「棋盘满了」或「银币不够」为止；
        - 棋盘满了／买不起 → 点「准备完成」；
        - **时间兜底**：倒计时读不出，铺场最多 `READY_SUMMON_MAX_SECONDS` 秒，到点照点；
        - 连着召唤、场上英雄数一点没涨（读到的空位其实是误读）也照点——与战斗里那道闸同一个数。

        点过「准备完成」之后按钮就没了，识别自然不再产生这个意图，所以不需要幂等标记。
        """
        session = self.session
        now = self._clock()
        if session.ready_started_at is None:
            session.ready_started_at = now
        waited = now - session.ready_started_at
        has_empty = battle.unlocked_slots > battle.occupied_slots
        if (
            has_empty
            and battle.can_afford_summon
            and (self._ready_fill_only or waited < self._ready_max_seconds)
            and session.pointless_summons < MAX_POINTLESS_SUMMONS
        ):
            self._log_wait_once(
                "准备阶段：棋盘还没招满（%d/%d 格）且买得起召唤，先铺场再点「准备完成」"
                % (battle.occupied_slots, battle.unlocked_slots)
            )
            return self._make_intent(ACTION_SUMMON_FAST, state, confidence)
        # 招满（或召唤不了）之后有钱就先升级技能，再点「准备完成」（使用者 2026-10-28）。
        # 同一个时间兜底管着：升级面板一张张选也要花时间，到点照点。
        if not self._ready_fill_only and battle.can_afford_upgrade and waited < self._ready_max_seconds:
            self._log_wait_once("准备阶段：铺场完了、买得起强化，先升级技能再点「准备完成」")
            return self._make_intent(ACTION_OPEN_UPGRADE, state, confidence)
        if not self._ready_fill_only and waited >= self._ready_max_seconds and (
            (has_empty and battle.can_afford_summon) or battle.can_afford_upgrade
        ):
            why = f"铺场已花了 {waited:.0f} 秒，不能再等倒计时"
        elif not has_empty:
            why = f"棋盘已招满（{battle.occupied_slots}/{battle.unlocked_slots} 格）"
        elif not battle.can_afford_summon:
            why = "银币不够再召唤了"
        else:
            why = "连着召唤场上英雄数都没变，多半空位是误读"
        self._log_wait_once(f"准备阶段：{why}，点「准备完成」", important=True)
        return self._make_intent(ACTION_BATTLE_READY, state, confidence)

    def _decide_transform(
        self, state: str, confidence: float, battle: BattleSnapshot
    ) -> ActionIntent | None:
        """战斗页上要不要去点那一格英雄准备变身。排在合成之后、召唤与强化之前
        （留着要合成的一对在挑格时就排除了）。准备阶段先变身，再铺场召唤。

        点过了、面板还没出来时**不重点**，只数帧：面板要是正在出来，再点一次可能把
        它关掉。等满 `TRANSFORM_WAIT_FRAMES` 帧就放弃这一局的变身，说一句为什么。
        """
        session = self.session
        if session.transform_pending:
            session.transform_waited += 1
            if session.transform_waited >= TRANSFORM_WAIT_FRAMES:
                self._give_up_transform("点了英雄却一直没弹出详情面板")
            return None
        if (
            battle.transform_slot is None
            or session.transform_gave_up
            or session.transforms_used >= self._transforms_per_battle
            or self._slot_point is None
        ):
            return None
        point = self._slot_point(battle.transform_slot)
        target = (battle.transform_slot, battle.transform_hero)
        if point is None or target in session.transform_refused:
            return None
        session.transform_target = target
        session.transform_mismatch = 0
        return ActionIntent(
            action=ACTION_PICK_HERO,
            kind=ActionKind.CLICK_AT,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
            point=point,
            reason=(f"变身术：先点格{battle.transform_slot}符合星级设置的非主C"
                    f"（认为是{battle.transform_hero}）"),
        )

    def _decide_hero_detail(
        self, state: str, confidence: float, hero_detail: HeroDetailSnapshot | None
    ) -> ActionIntent | None:
        """英雄详情面板：等着变身就点「变身术」，否则点空白处关掉它。

        面板挡着战斗页顶部（波次、坐骑、强化都认不出来），所以没打算变身时一律
        关掉——它也可能是别的原因点出来的。
        """
        session = self.session
        if session.transform_pending:
            point = hero_detail.button_point if hero_detail is not None else None
            planned = session.transform_target[1] if session.transform_target else ""
            if point is not None and panel_disagrees(hero_detail, planned):
                session.transform_mismatch += 1
                if session.transform_mismatch < 2:
                    return None
                session.transform_pending = False
                session.transform_refused.add(session.transform_target)
                logger.warning("点开的不是打算变的%s（面板是%s），关掉面板，不花变身次数",
                               planned, hero_detail.hero or "认不出的英雄")
                return self._make_intent(ACTION_CLOSE_HERO_DETAIL, state, confidence)
            if point is not None:
                return ActionIntent(
                    action=ACTION_TRANSFORM,
                    kind=ActionKind.CLICK_AT,
                    state=state,
                    state_version=self._state_version,
                    confidence=confidence,
                    point=point,
                    reason=(f"变身术第 {session.transforms_used + 1} 次：打算变{planned}，"
                            f"面板立绘认出 {hero_detail.hero or '认不出'}"),
                )
            session.transform_waited += 1
            if session.transform_waited < TRANSFORM_WAIT_FRAMES:
                return None
            self._give_up_transform("详情面板出来了，却一直找不到「变身术」按钮（次数用完或模板对不上）")
        return self._make_intent(ACTION_CLOSE_HERO_DETAIL, state, confidence)

    def _give_up_transform(self, why: str) -> None:
        self.session.transform_pending = False
        self.session.transform_gave_up = True
        logger.warning("本局不再用变身术：%s", why)

    def _decide_mount(
        self, state: str, confidence: float, battle: BattleSnapshot
    ) -> ActionIntent | None:
        """要不要放坐骑技能。**排在合成/召唤/强化之前**。

        理由是坐骑技能与波次绑定而那三样不绑定：合成晚一帧毫无损失（下一帧
        棋盘还是那样），而波次会走——配的是第 3 波、拖到第 5 波才放就不是使用者
        要的东西了。抢在前面的代价只是某一帧不合成。

        **认出了技能却没有坐标就不放**：那是接线 bug，而盲点一下比不放危险得多
        ——落点可能在任何地方，战斗页上到处都是能点的东西。这里不暂停，与本段
        其余部分一致：放不放技能都不影响这一局能不能打完。
        """
        if not should_release(
            MountSnapshot(skill=battle.mount_skill, wave=battle.wave),
            self._mount_plan,
            released=frozenset(self._mount_released),
        ):
            self._log_mount_hold(battle)
            return None
        if battle.mount_point is None:
            logger.warning(
                "认出坐骑技能「%s」却没有点击坐标，这一帧不放（装配层没接上）",
                battle.mount_skill,
            )
            return None

        marker = (battle.mount_skill, battle.wave)
        if marker != self._last_mount_logged:
            self._last_mount_logged = marker
            配的 = self._mount_plan[battle.mount_skill]
            if battle.wave < 配的:
                # **提前放，必须说出来**：这一下与使用者配的波次不符，静默做掉的话
                # 人对着日志会以为程序读错了配置。理由也一并写清楚——它挡着一个
                # 已经到点的技能，而游戏一次只给一个图标（见 `mount_policy`）。
                logger.info(
                    "第 %s 波，**提前**放掉坐骑技能「%s」（它配的是第 %s 波）"
                    "——它挡着已经到点的技能，游戏一次只露一个图标，不放掉它后面的永远轮不到",
                    battle.wave,
                    battle.mount_skill,
                    配的,
                )
            else:
                logger.info(
                    "第 %s 波，放坐骑技能「%s」（配置第 %s 波起）",
                    battle.wave,
                    battle.mount_skill,
                    配的,
                )
        return ActionIntent(
            action=ACTION_RELEASE_MOUNT,
            kind=ActionKind.CLICK_AT,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
            point=battle.mount_point,
            reason=f"第{battle.wave}波放「{battle.mount_skill}」",
        )

    def _decide_mechanism(
        self, state: str, confidence: float, battle: BattleSnapshot
    ) -> ActionIntent | None:
        """机关技能（定格时钟、爆燃改装）：按城墙血量放，不按波次。

        没配「机关技能」或没接识别器时一律不放。认出图标却没有坐标也不放。
        """
        now = self._clock()
        self._mechanism.observe(now, battle.wall_hp)
        picked = self._mechanism.decide(
            self._mechanism_plan,
            now,
            wall_hp=battle.wall_hp,
            fire_ready=battle.mech_fire_ready,
            clock_present=battle.mech_clock_present,
        )
        if picked is None:
            return None
        skill, why = picked
        point = battle.mech_clock_point if skill == "定格时钟" else battle.mech_fire_point
        if point is None:
            return None
        logger.info("放机关技能「%s」：%s", skill, why)
        return ActionIntent(
            action=ACTION_RELEASE_MECHANISM,
            kind=ActionKind.CLICK_AT,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
            point=point,
            reason=f"机关技能「{skill}」：{why}",
        )

    def _log_mount_hold(self, battle: BattleSnapshot) -> None:
        """说清这一局的坐骑技能**为什么没放**。走结果通道，不是明细。

        实机 2026-08-26：使用者给「仙人天降」配了第 7 波、每局都没放，查下来行为
        完全正确——游戏规则是「用掉前一个，后一个的图标才出现」，而排在它前面的
        「幽冥践踏」配的是第 10 波，于是仙人天降这一局物理上不可能露面。**日志里
        当时一个字都没有**：放出去那一路有一句，没放的这一路一声不响。

        分界线与 `_log_wait_once` 的 `important` 一样：不是「频繁不频繁」，而是
        「它解释的是不是整个程序为什么不动」——这一句解释的正是**一整局**都没有
        动静。所以哪怕明细关着也要说。

        **按图标去重**：图标会停几百帧，每帧一句就是刷屏；一换说明队列往前走了
        一格，那一刻才是新信息。一局最多四个技能，最多四句。

        技能或波次任一读不出就**什么都不说**——没有判断依据时硬说一句
        「当前第 None 波」只会把排查引偏（与「读出一个确定的错数比读不出更危险」
        同一条）。
        """
        if battle.mount_skill is None:
            self._log_mount_blind(battle.wave)
            return
        if battle.mount_skill == self._mount_hold_logged:
            return
        self._mount_hold_logged = battle.mount_skill

        if battle.wave is None:
            # **必须说「波次读不出」，而不是什么都不说。** 这一条是实机 2026-08-28
            # 那次「打完第 7 波、日志里坐骑相关一行都没有」的直接修复：当时两条
            # 诊断日志都卡在同一句 `if wave is None: return` 上，于是三个版本的
            # 排查全落空。不编造波次是对的，闭嘴不是。
            logger.info(
                "坐骑技能：现在露出的是「%s」，但**顶部的波次读不出**，"
                "没有判据就不放（波次区域被挡住或字模对不上时会这样）",
                battle.mount_skill,
            )
            return

        planned = self._mount_plan.get(battle.mount_skill)
        if planned is None:
            # **最糟的一种**：没配的技能永远不会被放掉，而后面的技能要等它放掉
            # 才会出现——于是整条队列就此堵死，一局一个技能都放不了。
            logger.info(
                "坐骑技能：现在露出的是「%s」，**没配波次**，这一局它不会放；"
                "排在它后面的技能要等它放掉才会出现",
                battle.mount_skill,
            )
            return
        logger.info(
            "坐骑技能：现在露出的是「%s」（配第 %s 波），当前第 %s 波，先等着；"
            "排在它后面的技能要等它放掉才会出现",
            battle.mount_skill,
            planned,
            battle.wave,
        )

    def _log_mount_blind(self, wave: int | None) -> None:
        """波次读得出、右侧却认不出任何图标，而这一局还有技能没放——说一句。

        **「认不出图标」与「四个都放完了」原先长得一模一样：都是一声不响。**
        实机 2026-08-28 使用者第三次报「仙人天降没放」，而他是按游戏顺序把波次
        递增配的、本该正常工作；最可疑的正是那个图标压根没被认出来（84 张实机帧里
        另外三个技能都出现过，唯独它一次都没有，而它的图标模板从未在非取材帧上
        验证过）。那时程序什么都不说，使用者只能反复来问——正是本项目一再强调的
        静默失效。

        **只在「这一局还有没放的技能」时说**：四个都放完之后右侧本来就没有图标，
        那时每局喊一句是纯噪声。每局一次。
        """
        if self._mount_blind_logged:
            return
        没放 = [name for name in self._mount_plan if name not in self._mount_released]
        if not 没放:
            return
        self._mount_blind_logged = True
        logger.info(
            "坐骑技能：右侧那个图标**认不出**（也可能是这一局已经没有可放的了）%s，"
            "而这一局还没放：%s。认不出的话多半是图标模板对不上——"
            "把当时的战斗截图发回来就能补",
            "，而且**顶部波次也读不出**" if wave is None else f"，当前第 {wave} 波",
            "、".join(没放),
        )

    def _make_merge_intent(
        self, state: str, confidence: float, pair: tuple[int, int] | None
    ) -> ActionIntent | None:
        if pair is None or self._slot_point is None:
            self._controller.pause("pause_merge_points_missing")
            return None

        source, target = (self._slot_point(index) for index in pair)
        if source is None or target is None:
            self._controller.pause("pause_merge_points_missing")
            return None

        return ActionIntent(
            action=ACTION_MERGE,
            kind=ActionKind.DRAG,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
            drag_from=source,
            drag_to=target,
            reason=f"合成格{pair[0]}→格{pair[1]}",
        )

    def _decide_upgrade(
        self,
        state: str,
        confidence: float,
        cards: list[SkillChoice] | None,
        *,
        can_refresh: bool,
    ) -> ActionIntent | None:
        """强化选卡：按该角色的「技能优先级」选，与卡片位置无关。

        三张都不在配置中时每局刷新一次；刷新后仍无匹配则选左侧第一张
        （规则见计划正文「强化技能选择」）。

        **认不出的卡不阻断决策**：识别层只交出认得出的那些，这里就在它们里面
        选；一张都认不出时走兜底选左侧第一张。原实现在认不出时静默返回 None
        等下一帧，但认不出的常见原因是模板库里没有这个技能——那是永久的，
        重试多少帧都一样，结果就是实机上"弹出技能列表就没反应"。

        漏认的卡一律记 WARNING：它既是本次选卡可能不最优的原因，也是"该给
        模板库补哪张卡"的线索，不该静静吞掉。
        """
        if cards is None:
            # 调用方没接上卡片识别，说明接线漏了——暂停而不是静默空转。
            self._controller.pause("pause_upgrade_snapshot_missing")
            return None

        self._log_unrecognised_cards(state, cards)

        if state == UPGRADE_NO_REFRESH_STATE:
            想刷新 = choose_skill(
                cards, self._skill_priorities, self.session.upgrade_refresh_used,
                can_refresh=True,
            ).action == "refresh"
            if 想刷新 and self._no_refresh_frames < UPGRADE_REFRESH_WAIT_FRAMES:
                # 按钮可能还没画出来，等一等；画出来了下一帧就是 `UPGRADE_SELECTION`。
                self._no_refresh_frames += 1
                return None
            if 想刷新:
                logger.info("这张选卡面板上没有刷新按钮（竞技场、或这一局刷新用完了），照优先级选")
        # 这一帧要做决定了：下一张面板重新等。竞技场里队伍引擎只看得到选卡那几帧，
        # 靠「离开选卡页」清零的话两张面板之间清不掉。
        self._no_refresh_frames = 0

        decision = choose_skill(
            cards,
            self._skill_priorities,
            self.session.upgrade_refresh_used,
            can_refresh=can_refresh,
        )
        if decision.action == "refresh":
            # **走结果通道，不走明细。** 刷新每局只有一次、而且用掉就没了，
            # 「为什么刷的」是事后唯一能回答「这次机会花得值不值」的东西；
            # 尤其是配了一个没有卡片模板的必抢技能时，这里会每局说一次，
            # 而那正是「它永远认不出来、于是每局白烧一次」的现场证据。
            logger.info("强化面板刷新一次：%s", decision.reason)
            return self._make_intent(ACTION_REFRESH_UPGRADE, state, confidence)

        index = decision.card_index or 0
        return self._make_intent(ACTION_UPGRADE_CARDS[index], state, confidence)

    def _log_unrecognised_cards(self, state: str, cards: list[SkillChoice]) -> None:
        """把认不出的卡位记下来，附上认得出的那几张，方便按图索骥补模板。"""
        recognised = {card.card_index for card in cards}
        missing = [
            ACTION_UPGRADE_CARDS[index]
            for index in range(len(ACTION_UPGRADE_CARDS))
            if index not in recognised
        ]
        if not missing:
            return

        known = "、".join(f"{c.skill_name}_{c.hero_name}" for c in cards) or "无"
        if cards:
            logger.warning(
                "强化面板（%s）有 %d 张卡认不出：%s；只在认得出的里面选（%s）。"
                "多半是模板库缺这些技能，建议补到 技能/提取卡片/",
                state,
                len(missing),
                "、".join(missing),
                known,
            )
        else:
            logger.warning(
                "强化面板（%s）三张卡全认不出，兜底选左侧第一张。"
                "多半是模板库缺这些技能，建议补到 技能/提取卡片/",
                state,
            )

    def _decide_victory(
        self, state: str, confidence: float, result: ResultSnapshot | None = None
    ) -> ActionIntent | None:
        """胜利结算：看得见双倍奖励就先领，然后点「返回」回大厅。

        三条规则由使用者拍板（2026-08-06），判定在 `policy/result_policy`：
        开了双倍**且看得见**那颗按钮才点它；开了但看不见、或压根没开，都直接返回。

        **「看不见」是正常状态**——双倍奖励每天有次数，用完那颗按钮就整个消失。
        原先只看配置开关不看画面，于是次数用完之后每局都往空处点一下，还把
        「本局已领」置位：白点一次，日志上却写着 executed。

        双倍奖励本局只领一次，要等 `notify_result` 回填成功才置位，动作被门控
        拒绝时下一帧会重试。宝箱同理，左右两侧各自的幂等标记也要等回填成功
        才置位——两个都点过了才轮到双倍奖励或返回。
        """
        handled, like = self._like_step(state, confidence, result)
        if handled:
            return like
        action = next_result_action(
            # 体力不够领双倍时这一局跳过它，但**副本照打**（使用者拍板
            # 2026-08-07）：20 点就能打一局，凭什么因为领不了双倍而整局放弃。
            # 结论在匹配那一刻就定好了——这一页读不到体力（实测 0/4），
            # 留到这时只能靠推算。
            claim_double_reward=(
                self._claim_double_reward
                and self.session.double_reward_affordable
                and not self._double_needs_weekly_card
            ),
            already_claimed=self.session.double_reward_claimed,
            snapshot=result,
            chest_opened_left=self.session.chest_opened_left,
            chest_opened_right=self.session.chest_opened_right,
        )
        if action in (ResultAction.OPEN_CHEST_LEFT, ResultAction.OPEN_CHEST_RIGHT):
            # `next_result_action` 只在 snapshot 非空时才会判出这两个动作，
            # 运行时这层保证成立，但静态检查看不出来——窄一下类型给 `_open_chest`。
            assert result is not None
            return self._open_chest(state, confidence, result, action)

        # 两侧宝箱都开完了（或这一局本来就没有）。刚开完箱子有约 5 秒动画，
        # 动画没跑完时点什么都没反应——等它跑完再往下判断，不止「返回」。
        if self._chest_settle_pending():
            return None

        if action is ResultAction.CLAIM_DOUBLE:
            return replace(
                self._make_intent(ACTION_CLAIM_DOUBLE_REWARD, state, confidence),
                kind=ActionKind.CLICK_AT,
                point=result.double_reward_point,
            )
        # 点不动就下一帧重试，重复点击由执行器冷却兜底。
        return self._return_to_lobby(state, confidence, result)

    def _open_chest(
        self,
        state: str,
        confidence: float,
        result: ResultSnapshot,
        action: ResultAction,
    ) -> ActionIntent | None:
        """点结算宝箱（左或右）。**点击预算 + 重试节流，点满就说一句、不暂停。**

        原先这里没有任何节流：只要这一帧还看得见箱子就再点一次，实机每
        1.2~1.7 秒（一个循环周期）点一次、永远不停。这道闸与 `_return_to_lobby`
        同一个理由：这一页除了先开箱再返回没有别的出路，暂停等于挂机断掉，
        所以点满预算只说一句、继续按节流间隔重试。

        真正的幂等不靠这里——是 `notify_result` 回填成功后置位的
        `chest_opened_left`/`chest_opened_right`。这道闸（节流）防的是「点了
        但还没等到回填」那几帧之间的重复点击；节流的计时点在 `notify_result`
        里（只认确认过的点击），所以门控拒绝的那一下不占节流，下一帧还能重试
        ——与 `double_reward_claimed` 那一支同一个理由。

        `_chest_attempts` 数的是**产生过几次开箱意图**（不论后来有没有被
        门控拒绝），到点就说一句「多半是卡住了」——这与节流是两件独立的事：
        节流看的是「最近一次确认成功的点击」，这个数看的是「一共尝试了几次」，
        持续被门控拒绝时节流不生效（未确认过，谈不上「最近一次」），但尝试
        次数照样在涨，到点照样会说。
        """
        side_label = "左侧" if action is ResultAction.OPEN_CHEST_LEFT else "右侧"
        now = self._clock()
        if (
            self._last_chest_click_at is not None
            and now - self._last_chest_click_at < RESULT_CHEST_RETRY_SECONDS
        ):
            return None
        self._chest_attempts += 1
        if (
            self._chest_attempts == MAX_RESULT_CHEST_ATTEMPTS
            and not self._chest_warned
        ):
            self._chest_warned = True
            logger.warning(
                "%s宝箱点了 %s 次还没确认开成功，多半是开箱动画卡住了——继续按 %.0f 秒"
                "一次重试（这一页除了先开箱再返回没有别的出路，不暂停）",
                side_label,
                self._chest_attempts,
                RESULT_CHEST_RETRY_SECONDS,
            )
        if action is ResultAction.OPEN_CHEST_LEFT:
            point, reason = result.chest_point_left, _CHEST_REASON_LEFT
        else:
            point, reason = result.chest_point_right, _CHEST_REASON_RIGHT
        return replace(
            self._make_intent(ACTION_OPEN_RESULT_CHEST, state, confidence),
            kind=ActionKind.CLICK_AT,
            point=point,
            reason=reason,
        )

    def _chest_progress_label(self) -> str:
        """已经确认开过哪几侧宝箱——供告警定位「返回点不动」该怀疑哪一侧坐标。

        只看 `notify_result` 回填过的幂等标记，不猜：门控拒绝的点击不会让
        标记置位，所以这里说的「已确认开过」都是真的点中了、游戏也认了的。
        """
        left = self.session.chest_opened_left
        right = self.session.chest_opened_right
        if left and right:
            return "左右两侧宝箱都已确认开过"
        if left:
            return "左侧宝箱已确认开过、右侧还没"
        if right:
            return "右侧宝箱已确认开过、左侧还没"
        return "左右两侧宝箱都还没确认开过"

    def _chest_settle_pending(self) -> bool:
        """两侧宝箱都开完之后，是否还在等那约 5 秒的开箱动画。

        `_chest_settled_at` 只在成功开箱那一刻被 `notify_result` 写入；
        这一局压根没有箱子（普通胜利页）时它一直是 `None`，这道闸天然
        不生效，不会拖慢没有宝箱的那些局。
        """
        if self._chest_settled_at is None:
            return False
        return self._clock() - self._chest_settled_at < RESULT_CHEST_SETTLE_SECONDS

    def _decide_double_reward_confirm(
        self, state: str, confidence: float
    ) -> ActionIntent | None:
        """双倍奖励确认框：点「确认」。

        **认出来就点，不再看配置开关。** 这个框只可能是本程序自己点「双倍奖励」
        点出来的（那一下已经过了开关这一关），此时点「取消」等于白跑一趟。
        真正拦住误点的是签名里那个「双倍券文字」锚点——「提示」标题栏加取消／
        确认这一对按钮是游戏通用的确认框长相，只认它们会把别的确认框也罩进来。

        没有幂等标记：点了没反应就下一帧重试，重复点击由执行器冷却兜底。
        点成功了页面就变成「已获得奖励」，这一支自然不再进来。
        """
        return self._make_intent(ACTION_CONFIRM_DOUBLE_REWARD, state, confidence)

    def _decide_weekly_card(self, state: str, confidence: float) -> ActionIntent:
        """周卡提示框：点「取消」回结算页，本次运行不再点双倍。"""
        if not self._double_needs_weekly_card:
            self._double_needs_weekly_card = True
            logger.warning("双倍奖励要先买周卡：本次运行不再点「双倍奖励」")
        return self._make_intent(ACTION_CANCEL_WEEKLY_CARD, state, confidence)

    def _return_to_lobby(
        self, state: str, confidence: float, result: ResultSnapshot | None
    ) -> ActionIntent:
        """点「返回」。**位置量出来，不照登记坐标点。**

        双倍奖励次数用完之后「返回」会从右侧挪到正中并且变大（版式 A 的按钮
        在 x 0.565~0.870，版式 B 在 0.348~0.652），而登记坐标的中心在 x≈0.725
        ——认出来了也点不中。量不出来时退回登记坐标，它取在两个区间的交集里，
        两种版式都落得进去。
        """
        now = self._clock()
        if (
            self._last_return_at is not None
            and now - self._last_return_at < RESULT_RETURN_RETRY_SECONDS
        ):
            # 上一下刚点过。开箱动画要跑完（约 5 秒），连着点毫无意义。
            return None
        if (
            self._return_attempts == MAX_RESULT_RETURN_ATTEMPTS
            and not self._return_warned
        ):
            self._return_warned = True
            logger.warning(
                "「返回」点了 %s 次还停在结算页——不一定是开箱动画卡住了，也可能是"
                "宝箱坐标没点中（尤其队员身份下，右侧坐标是从左侧镜像推算的，"
                "还没有真实截图验证过）：%s。继续按 %.0f 秒一次重试"
                "（这一页除了返回没有别的出路，不暂停）",
                self._return_attempts,
                self._chest_progress_label(),
                RESULT_RETURN_RETRY_SECONDS,
            )
        if result is not None and result.back_point is not None:
            return replace(
                self._make_intent(ACTION_RETURN_TO_LOBBY, state, confidence),
                kind=ActionKind.CLICK_AT,
                point=result.back_point,
            )
        return self._make_intent(ACTION_RETURN_TO_LOBBY, state, confidence)

    def _decide_boss_chest(self, state: str, confidence: float) -> ActionIntent | None:
        """宝箱页：等一段时间后点空白处关闭，没关掉就再等一轮重试。

        不判断是否还在滚动——滚动期间点击无害，只是关不掉，因此按间隔重试比
        做多帧差分简单得多，也少一处可能误判的识别。
        """
        now = self._clock()
        if self._chest_attempt_at is None:
            # 刚进宝箱页，宝箱正在滚动，先等一轮再点。
            self._chest_attempt_at = now
            return None

        if now - self._chest_attempt_at < self._chest_retry_seconds:
            return None

        self._chest_attempt_at = now
        return self._make_intent(ACTION_CLOSE_CHEST, state, confidence)

    def _make_intent(self, action: str, state: str, confidence: float) -> ActionIntent:
        return ActionIntent(
            action=action,
            kind=ActionKind.CLICK,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
        )

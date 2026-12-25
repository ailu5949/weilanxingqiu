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

## 迷宫寻宝（使用者 2026-12-18）

公会页「远征大厅」→ 弹窗里点「迷宫寻宝」卡 → 探索页。这条支线**只领奖励、不走格子、不打怪**：

    探索页 →「任务」页签 → 逐条点金黄的「领取」（领完的行会消失）→ 回「探索」页签
         →「礼包」按钮 → 只点头两行免费的（每日福利；广告会员再点每日特权礼）→ 红叉
         → 左下返回箭头（回到公会页）→ 公会页收工时照旧点底栏「领地」

**礼包页第三行起全是人民币礼包，连动作名都没有，物理上点不到**；礼包行靠行标题认人，
不按「第几行」写死（领完一份后列表上移）。「每日特权礼」按钮带视频图标，只有使用者
声明了「广告会员」才点（会员可以直接快速领取、不看广告）。检查间隔与公会领奖各算各的。
走格子、打怪、求助、荆棘都没做——见 `docs` 里 2026-12-18 的记录。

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

#: 迷宫寻宝：公会页上的「远征大厅」入口，弹窗里的玩法卡，以及迷宫里的各个按钮。
ACTION_OPEN_MAZE_HALL = "远征大厅入口"
ACTION_CLOSE_MAZE_HALL = "远征大厅关闭"
ACTION_MAZE_CARD = "迷宫寻宝卡入口"
ACTION_MAZE_TASKS_TAB = "迷宫任务页签"
ACTION_MAZE_EXPLORE_TAB = "迷宫探索页签"
ACTION_MAZE_GIFT_BUTTON = "迷宫礼包按钮"
ACTION_MAZE_BACK = "迷宫返回箭头"
ACTION_MAZE_CLAIM_ROWS = tuple(f"迷宫任务领取第{i + 1}行" for i in range(5))
#: 礼包页**只登记头两行**：第三行起是付费礼包，物理上点不到。
ACTION_MAZE_GIFT_ROWS = ("迷宫礼包第1行", "迷宫礼包第2行")
ACTION_MAZE_GIFT_CLOSE = "迷宫礼包关闭"
ACTION_MAZE_BLANK = "迷宫恭喜获得空白处"
ACTION_MAZE_REWARD_BUTTON = "迷宫奖励按钮"
ACTION_MAZE_TRACK_CLOSE = "迷宫进度条关闭空白处"
#: 「荆棘拦路」弹框的红叉。**「恢复行动」（花钻石立即脱困）连动作名都不登记**。
ACTION_MAZE_THORN_CLOSE = "迷宫荆棘弹框关闭"
#: 「请求互助」：向公会成员求助脱困，不花钻石（使用者 2026-12-20：求助能快速脱困）。
#: 每次被缠绕只点一次，点过还停在弹框上就退回红叉；点了会不会关弹框没实测。
ACTION_MAZE_THORN_HELP = "迷宫荆棘请求互助"
#: 翻开一块没翻开的方块（每块 1 点行动力）。落点由 `MazeDetector.map` 现场量（`CLICK_AT`），
#: 不查坐标表；点远处的方块角色会自己走过去再翻。
ACTION_MAZE_OPEN_TILE = "迷宫翻开方块"
#: 十个格子按「行 × 5 + 列」排成一维（与 `maze_detector.TRACK_*` 同一份几何）。
ACTION_MAZE_TRACK_CELLS = tuple(
    f"迷宫进度格第{r + 1}行第{c + 1}列" for r in range(2) for c in range(5)
)
MAZE_ACTIONS = frozenset(
    {
        ACTION_OPEN_MAZE_HALL, ACTION_CLOSE_MAZE_HALL, ACTION_MAZE_CARD,
        ACTION_MAZE_TASKS_TAB, ACTION_MAZE_EXPLORE_TAB, ACTION_MAZE_GIFT_BUTTON,
        ACTION_MAZE_BACK, *ACTION_MAZE_CLAIM_ROWS, *ACTION_MAZE_GIFT_ROWS,
        ACTION_MAZE_GIFT_CLOSE, ACTION_MAZE_BLANK,
        ACTION_MAZE_REWARD_BUTTON, ACTION_MAZE_TRACK_CLOSE, ACTION_MAZE_THORN_CLOSE,
        ACTION_MAZE_THORN_HELP,
        *ACTION_MAZE_TRACK_CELLS,
    }
)

#: 本支线认得的页面。**`GUILD_REWARD` 也在里面**——公会这边的「恭喜获得」盖在
#: 公会任务弹窗上，而那个弹窗的 5 个锚点一个都没被盖住，所以它单独立了一个状态。
#: 迷宫寻宝自己的页面（点左下返回箭头回到的是公会页，实测 2026-12-18）。
MAZE_STATES = frozenset(
    {"MAZE_HALL", "MAZE_HOME", "MAZE_TASKS", "MAZE_GIFT", "MAZE_REWARD", "MAZE_REWARD_TRACK",
     "MAZE_THORN"}
)

GUILD_STATES = frozenset(
    {"GUILD_HOME", "GUILD_TASKS", "GUILD_DONATE", "GUILD_BARGAIN", "GUILD_REWARD",
     "GUILD_TASK_REWARD_TOOLTIP"}
) | MAZE_STATES

#: 每一页怎么退出去——只给 `engine_router` 的孤儿自愈用。
ESCAPE_ACTIONS = {
    "GUILD_HOME": ACTION_LEAVE_GUILD,
    "GUILD_TASKS": ACTION_CLOSE_TASKS,
    "GUILD_DONATE": ACTION_CLOSE_DONATE,
    "GUILD_BARGAIN": ACTION_BARGAIN_BACK,
    "GUILD_REWARD": ACTION_REWARD_BLANK,
    "GUILD_TASK_REWARD_TOOLTIP": ACTION_REWARD_BLANK,
    "MAZE_HALL": ACTION_CLOSE_MAZE_HALL,
    "MAZE_HOME": ACTION_MAZE_BACK,
    "MAZE_TASKS": ACTION_MAZE_BACK,
    "MAZE_GIFT": ACTION_MAZE_GIFT_CLOSE,
    "MAZE_REWARD": ACTION_MAZE_BLANK,
    "MAZE_REWARD_TRACK": ACTION_MAZE_TRACK_CLOSE,
    "MAZE_THORN": ACTION_MAZE_THORN_CLOSE,
}


def blank_action(state: str) -> str:
    """这一页上「点空白处关弹框」用哪个动作。迷宫里另有一个，避开那边的按钮。"""
    return ACTION_MAZE_BLANK if state in MAZE_STATES else ACTION_REWARD_BLANK

#: 钻石捐献每天点几次。**写死，不做成可调**，见模块说明。
GEM_DONATIONS = 2

#: 这一趟最多点几下。四行领取 + 三个宝箱 + 各自的「恭喜获得」+ 捐献三次 + 砍价一次，
#: 加上进出几步，留足余量。
MAX_GUILD_ACTIONS = 40
#: 迷宫寻宝这一趟最多点几下（不与上面那份混着算）：进出各几下 + 逐条领任务（最多 8 条，
#: 每条还有一次「恭喜获得」）+ 礼包两份各带一次弹框，留足余量。
MAX_MAZE_ACTIONS = 60
#: 翻方块：每次点完等这么久再看（角色要走过去，画面几秒后才变）；连续这么多次
#: 方块数没少就判「行动力用完了或点不中」，这一趟不再翻。
MAZE_EXPLORE_SETTLE_SECONDS = 3.0
MAX_MAZE_EXPLORE_STALLS = 3
#: 同一颗入口按钮点了没反应，最多再点几次就放弃这一趟迷宫。
MAX_MAZE_ENTRY_CLICKS = 3
#: 一轮里最多领几条迷宫任务（任务行最多十来条，防止「领完不消失」的死循环）。
MAX_MAZE_TASK_CLAIMS = 8
#: 一轮里最多领几格进度奖励（两条轨共十来格，防止「领完红点不消失」的死循环）。
MAX_MAZE_TRACK_CLAIMS = 12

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
        maze_tasks: bool = False,
        maze_gift: bool = False,
        maze_interval_minutes: int = 120,
        maze_explore: bool = False,
        maze_explore_max: int = 10,
        ad_member: bool = False,
        today=None,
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
        #: 迷宫寻宝：领任务奖励、领礼包。间隔与公会领奖各算各的。
        self._maze_tasks_on = bool(maze_tasks)
        self._maze_gift_on = bool(maze_gift)
        self._maze_interval_minutes = maze_interval_minutes
        #: 自动探索：翻开未翻开的方块把行动力花掉（使用者 2026-12-20）。
        self._maze_explore_on = bool(maze_explore)
        self._maze_explore_max = max(1, int(maze_explore_max))
        self._maze_explore_todo = False
        self._explore_clicks = 0
        self._explore_stalls = 0
        self._explore_stall_total = 0
        self._explore_last_count: int | None = None
        self._explore_clicked_at: float | None = None
        self._maze_last_at: float | None = None
        #: 使用者是广告会员：「每日特权礼」那颗带视频图标的按钮可以直接点。
        self._ad_member = bool(ad_member)
        self._today = today or _今天
        #: 今天已经点过的礼包（`{"福利": 日期, "特权礼": 日期}`），只记在内存里：
        #: 重启最多多点一次，而那一次点下去什么也不会发生。
        self._gift_days: dict[str, str] = {}
        self.finished = False
        self._tasks_pending = False
        self._donate_pending = False
        self._bargain_pending = False
        self._maze_tasks_todo = False
        self._maze_track_todo = False
        self._maze_gift_todo = False
        self._maze_actions = 0
        self._thorn_help_clicks = 0
        self._maze_entry_clicks = 0
        self._maze_card_clicks = 0
        self._maze_tab_clicks = 0
        self._maze_gift_btn_clicks = 0
        self._maze_claims = 0
        self._maze_track_claims = 0
        self._maze_reward_btn_clicks = 0
        self._welfare_clicked = False
        self._privilege_clicked = False
        self._gift_click_kind = ""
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
        self._maze_actions = 0
        self._thorn_help_clicks = 0
        self._maze_entry_clicks = self._maze_card_clicks = 0
        self._maze_tab_clicks = self._maze_gift_btn_clicks = 0
        self._maze_claims = 0
        self._maze_track_claims = 0
        self._maze_reward_btn_clicks = 0
        self._welfare_clicked = self._privilege_clicked = False
        due = self.maze_due()
        self._maze_tasks_todo = due and self._maze_tasks_on
        self._maze_explore_todo = due and self._maze_explore_on
        self._explore_clicks = self._explore_stalls = self._explore_stall_total = 0
        self._explore_last_count = None
        self._explore_clicked_at = None
        #: 进度奖励跟着「领取任务奖励」那个开关走（使用者：「要做任务跟领奖励」）。
        self._maze_track_todo = due and self._maze_tasks_on
        self._maze_gift_todo = due and self._maze_gift_on and self._gift_left()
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
        return (
            self._tasks_pending or self._donate_pending or self._bargain_pending
            or self._maze_pending
        )

    @property
    def _maze_pending(self) -> bool:
        return (
            self._maze_tasks_todo or self._maze_gift_todo or self._maze_track_todo
            or self._maze_explore_todo
        )

    def maze_due(self) -> bool:
        """迷宫寻宝按自己的间隔复查；第一次不受限。"""
        return (self._maze_tasks_on or self._maze_gift_on or self._maze_explore_on) and (
            self._maze_last_at is None
            or self._clock() - self._maze_last_at >= self._maze_interval_minutes * 60
        )

    def _gift_left(self) -> bool:
        """今天还有没点过的礼包吗（特权礼只在广告会员时才算）。"""
        今天 = self._today()
        if self._gift_days.get("福利") != 今天:
            return True
        return self._ad_member and self._gift_days.get("特权礼") != 今天

    def tasks_due(self) -> bool:
        """领奖按间隔复查；第一次不受旧的当天完成记录限制。"""
        return self._tasks_on and (
            self._tasks_last_at is None
            or self._clock() - self._tasks_last_at >= self._claim_interval_minutes * 60
        )

    def reset_claim_timer(self) -> None:
        """新一天在安全接缝重新检查，不受昨天的两小时间隔限制。"""
        self._tasks_last_at = None
        self._maze_last_at = None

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

        if state in MAZE_STATES:
            return self._maze_step(state, 点, tasks, bargain)

        if state in ("GUILD_REWARD", "GUILD_TASK_REWARD_TOOLTIP"):
            return 点(ACTION_REWARD_BLANK)

        if state == "GUILD_HOME":
            if self._donate_pending:
                return 点(ACTION_OPEN_DONATE)
            if self._bargain_pending:
                return 点(ACTION_OPEN_BARGAIN)
            if self._tasks_pending:
                return 点(ACTION_OPEN_TASKS)
            if self._maze_pending:
                # **放在最后**：迷宫那一趟出来仍回到公会页，再由下面这句退回领地。
                if self._maze_entry_clicks >= MAX_MAZE_ENTRY_CLICKS:
                    self._finish_maze("点了「远征大厅」几次都没弹出来", 记间隔=True)
                else:
                    return 点(ACTION_OPEN_MAZE_HALL)
            self.finished = True
            return 点(ACTION_LEAVE_GUILD)

        if state == "GUILD_TASKS":
            return self._tasks_step(tasks, 点)
        if state == "GUILD_DONATE":
            return self._donate_step(点)
        return self._bargain_step(bargain, 点)

    def _maze_step(self, state, 点, tasks, gift):
        """迷宫寻宝的各页。**不走格子、不打怪、不碰任何要花钱的东西**。"""
        if state == "MAZE_REWARD":
            return 点(ACTION_MAZE_BLANK)
        if state == "MAZE_THORN":
            # 本支线不走格子，弹框只可能是人留下的。先点一次「请求互助」（免费），
            # 点过还停在弹框上就红叉关掉；绝不点花钻石的「恢复行动」。
            if self._thorn_help_clicks < 1:
                self._thorn_help_clicks += 1
                return 点(ACTION_MAZE_THORN_HELP)
            return 点(ACTION_MAZE_THORN_CLOSE)
        if state == "MAZE_REWARD_TRACK":
            return self._maze_track_step(tasks, 点)
        if self._maze_actions >= MAX_MAZE_ACTIONS:
            logger.warning("迷宫寻宝连点 %s 下还没走完，收手——多半是某个坐标点不中", MAX_MAZE_ACTIONS)
            self._finish_maze("动作次数达到上限", 记间隔=True)
            return 点(ESCAPE_ACTIONS[state])
        if state == "MAZE_HALL":
            if not self._maze_pending:
                return 点(ACTION_CLOSE_MAZE_HALL)
            if self._maze_card_clicks >= MAX_MAZE_ENTRY_CLICKS:
                # 点了几次还停在大厅：多半没开放（每期周二 10:00 到周日 23:00）。
                self._finish_maze("点了「迷宫寻宝」卡几次都没进去（多半这一期还没开）", 记间隔=True)
                return 点(ACTION_CLOSE_MAZE_HALL)
            return 点(ACTION_MAZE_CARD)
        if state == "MAZE_HOME":
            if self._maze_explore_todo:
                # **先翻方块再领奖励**：行动力花出去，探索度才涨，进度条上才有新的可领。
                intent = self._maze_explore_step(tasks, 点)
                if intent is not None:
                    return intent
                if self._maze_explore_todo:
                    return None  # 刚点过、等画面变
            if self._maze_tasks_todo and self._maze_tab_clicks < MAX_MAZE_ENTRY_CLICKS:
                return 点(ACTION_MAZE_TASKS_TAB)
            if self._maze_tasks_todo:
                self._finish_maze_tasks("点了「任务」页签几次都没切过去")
            if self._maze_track_todo and self._maze_reward_btn_clicks < MAX_MAZE_ENTRY_CLICKS:
                return 点(ACTION_MAZE_REWARD_BUTTON)
            if self._maze_track_todo:
                self._finish_maze_track("点了「奖励」按钮几次都没弹出进度条")
            if self._maze_gift_todo and self._maze_gift_btn_clicks < MAX_MAZE_ENTRY_CLICKS:
                return 点(ACTION_MAZE_GIFT_BUTTON)
            if self._maze_gift_todo:
                self._finish_maze_gift("点了「礼包」按钮几次都没打开")
            return 点(ACTION_MAZE_BACK)
        if state == "MAZE_TASKS":
            return self._maze_tasks_step(tasks, 点)
        return self._maze_gift_step(gift, 点)

    def _maze_explore_step(self, snapshot, 点):
        """翻开地图上还没翻开的方块，直到行动力用完。

        **不读行动力**：每点一次等 3 秒再看，方块数没少就算一次「没成」，连着 3 次
        （行动力 0、点不中、方块被别的东西盖住）就收手；点远处的方块角色自己会走过去。
        翻开的格子里可能是荆棘（弹框里先「请求互助」）、道具、怪。**怪不去点**：打怪
        要 2 点行动力并进入战斗，这一支只负责翻格子。
        """
        from wechat_helper.maze_detector import MazeMapSnapshot

        if not isinstance(snapshot, MazeMapSnapshot):
            self._finish_explore("读不出地图")
            return None
        if (
            self._explore_clicked_at is not None
            and self._clock() - self._explore_clicked_at < MAZE_EXPLORE_SETTLE_SECONDS
        ):
            return None
        count = snapshot.count
        if self._explore_last_count is not None:
            if count >= self._explore_last_count:
                self._explore_stalls += 1
                self._explore_stall_total += 1
            else:
                self._explore_stalls = 0
        self._explore_last_count = count
        if count == 0:
            self._finish_explore("没有没翻开的方块了")
            return None
        if self._explore_stalls >= MAX_MAZE_EXPLORE_STALLS:
            self._finish_explore("点了几次方块数都没少（行动力多半用完了）")
            return None
        if self._explore_clicks >= self._maze_explore_max:
            self._finish_explore(f"这一趟已翻 {self._explore_clicks} 块，到上限")
            return None
        点位 = snapshot.tile_points[self._explore_stall_total % count]
        self._explore_clicks += 1
        self._explore_clicked_at = self._clock()
        from dataclasses import replace

        from wechat_helper.actions import ActionKind

        return replace(点(ACTION_MAZE_OPEN_TILE), kind=ActionKind.CLICK_AT, point=点位)

    def _finish_explore(self, reason: str) -> None:
        if not self._maze_explore_todo:
            return
        self._maze_explore_todo = False
        logger.info("迷宫寻宝翻方块告一段落（翻了 %s 块）：%s", self._explore_clicks, reason)

    def _maze_tasks_step(self, tasks, 点):
        if not self._maze_tasks_todo:
            return 点(ACTION_MAZE_EXPLORE_TAB)
        行 = tasks.next_row() if tasks is not None else None
        if 行 is not None and self._maze_claims < MAX_MAZE_TASK_CLAIMS:
            # **只点金黄的那颗。** 青绿的「前往」会跳去别的玩法。
            return 点(ACTION_MAZE_CLAIM_ROWS[行])
        if 行 is not None:
            self._finish_maze_tasks(f"连领 {MAX_MAZE_TASK_CLAIMS} 条了还有「领取」，收手")
        else:
            self._finish_maze_tasks("能领的都领完了")
        return 点(ACTION_MAZE_EXPLORE_TAB)

    def _maze_track_step(self, track, 点):
        """奖励进度条：哪一格有红点就点哪一格，点完弹「恭喜获得」（别处关掉）再回到这页重读。"""
        if not self._maze_track_todo:
            return 点(ACTION_MAZE_TRACK_CLOSE)
        格 = track.next_cell() if track is not None and hasattr(track, "next_cell") else None
        if 格 is not None and self._maze_track_claims < MAX_MAZE_TRACK_CLAIMS:
            return 点(ACTION_MAZE_TRACK_CELLS[格[0] * 5 + 格[1]])
        if 格 is not None:
            self._finish_maze_track(f"连领 {MAX_MAZE_TRACK_CLAIMS} 格了还有红点，收手")
        else:
            self._finish_maze_track("能领的都领完了")
        return 点(ACTION_MAZE_TRACK_CLOSE)

    def _maze_gift_step(self, gift, 点):
        if not self._maze_gift_todo:
            return 点(ACTION_MAZE_GIFT_CLOSE)
        今天 = self._today()
        福利 = getattr(gift, "welfare_row", None)
        特权 = getattr(gift, "privilege_row", None)
        if 福利 in (1, 2) and not self._welfare_clicked and self._gift_days.get("福利") != 今天:
            self._gift_click_kind = "福利"
            return 点(ACTION_MAZE_GIFT_ROWS[福利 - 1])
        if (
            self._ad_member and 特权 in (1, 2) and not self._privilege_clicked
            and self._gift_days.get("特权礼") != 今天
        ):
            self._gift_click_kind = "特权礼"
            return 点(ACTION_MAZE_GIFT_ROWS[特权 - 1])
        if 特权 in (1, 2) and not self._ad_member:
            logger.info("迷宫礼包：每日特权礼要看广告，没开「广告会员」，跳过")
        self._finish_maze_gift("免费的都领过了")
        return 点(ACTION_MAZE_GIFT_CLOSE)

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

    def settle_timers(self) -> bool:
        """一轮绕道结束时仍显示「到点」的计时器，一律当场重新计时。

        兜底：不管为什么这一轮没轮到公会（收工判断漏了、入口被跳过……），到点状态都不能
        留到下一帧，否则回合作待机页立刻又绕一趟，合作模式一局都打不成。返回有没有改动。
        """
        改了 = False
        if self.tasks_due():
            self._tasks_last_at = self._clock()
            改了 = True
        if self.maze_due():
            self._maze_last_at = self._clock()
            改了 = True
        return 改了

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
        self._finish_maze(reason, 记间隔=True)

    def _finish_maze_tasks(self, reason: str) -> None:
        if not self._maze_tasks_todo:
            return
        self._maze_tasks_todo = False
        logger.info("迷宫寻宝任务奖励：%s", reason)
        if not self._maze_pending:
            self._maze_last_at = self._clock()

    def _finish_maze_track(self, reason: str) -> None:
        if not self._maze_track_todo:
            return
        self._maze_track_todo = False
        logger.info("迷宫寻宝进度奖励：%s", reason)
        if not self._maze_pending:
            self._maze_last_at = self._clock()

    def _finish_maze_gift(self, reason: str) -> None:
        if not self._maze_gift_todo:
            return
        self._maze_gift_todo = False
        logger.info("迷宫寻宝礼包：%s", reason)
        if not self._maze_pending:
            self._maze_last_at = self._clock()

    def _finish_maze(self, reason: str, *, 记间隔: bool = True) -> None:
        """整个迷宫这一趟放下。失败也等间隔再试，避免立刻反复绕道。"""
        if not self._maze_pending:
            return
        self._maze_tasks_todo = False
        self._maze_track_todo = False
        self._maze_gift_todo = False
        self._maze_explore_todo = False
        if 记间隔:
            self._maze_last_at = self._clock()
        logger.info("迷宫寻宝这一趟放下：%s", reason)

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

        if action in MAZE_ACTIONS or action == ACTION_MAZE_OPEN_TILE:
            self._maze_actions += 1
            if action == ACTION_OPEN_MAZE_HALL:
                self._maze_entry_clicks += 1
            elif action == ACTION_MAZE_CARD:
                self._maze_card_clicks += 1
            elif action == ACTION_MAZE_TASKS_TAB:
                self._maze_tab_clicks += 1
            elif action == ACTION_MAZE_GIFT_BUTTON:
                self._maze_gift_btn_clicks += 1
            elif action in ACTION_MAZE_CLAIM_ROWS:
                self._maze_claims += 1
            elif action == ACTION_MAZE_REWARD_BUTTON:
                self._maze_reward_btn_clicks += 1
            elif action in ACTION_MAZE_TRACK_CELLS:
                self._maze_track_claims += 1
            elif action in ACTION_MAZE_GIFT_ROWS:
                # 回填只知道动作名（第几行），不知道那一行是谁——决策时记下了「这一下点的是谁」。
                kind = self._gift_click_kind
                if kind == "福利":
                    self._welfare_clicked = True
                elif kind == "特权礼":
                    self._privilege_clicked = True
                if kind:
                    self._gift_days[kind] = self._today()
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


def _今天() -> str:
    from datetime import date

    return date.today().isoformat()


def _现在几点() -> int:
    """本机当前的钟点（0~23）。单独抽出来是为了测试能换掉它。"""
    from datetime import datetime

    return datetime.now().hour

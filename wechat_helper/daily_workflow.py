# -*- coding: utf-8 -*-
"""日常任务状态机：主城 → 矿鼠之家 → 收矿 → 雇佣 → 回主城。只产生 `ActionIntent`。

使用者描述的一轮::

    「一键收矿之后，应该马上一键雇佣。一键雇佣后会有狂鼠动画，就可以直接离开。」

状态转移::

    MAIN_CITY         --气泡不是「无」，点矿鼠之家入口-->  MINE_HOME
    MAIN_CITY         --没有气泡/自动采矿关着-->           （这一轮做完，不产生动作）
    MINE_HOME         --底部按钮是「一键收矿」，点它-->     MINE_HOME
    MINE_HOME         --底部按钮是「一键雇佣」，点它-->     MINE_HIRE_DIALOG
    MINE_HIRE_DIALOG  --点弹框自己那颗「一键雇佣」-->       MINE_HOME（雇完了）
    MINE_HOME         --雇完了 / 没有按钮，点返回-->        MAIN_CITY（这一轮做完）

## 三条容易写反的地方

**一、「一键雇佣」是两步。** 页面上那颗只是把弹框打开，弹框里那颗才真正执行。
把 `MINE_HIRE_DIALOG` 写成「关掉它」的话，程序会开→关→再开，永远雇不上一只矿鼠。

**二、雇完就走，不回头看按钮。** 那 5~10 秒狂鼠动画期间，页面上的按钮还停在
「一键雇佣」。回头再看一眼就会把它再点一次、又把弹框开出来。所以 `hired` 一旦
置位，`MINE_HOME` 只剩「走人」这一个分支。

**三、走完要把 `finished` 焊死。** 离开时落在主城，而气泡可能还没消（收矿动画、
缓存）。不设这道闸的话会当场再进去一轮，无限循环。

## 为什么这一段偏向跳过而不是暂停

矿区是**可选日常**。合作模式那边「拿不准就暂停」是对的——停一次的代价是人工按
一次 F8，而盲点的代价可能是一张挑战票。这边反过来：停一次的代价是整条挂机断掉，
而收益只是一轮矿。所以认不出快照就出去，等下一个间隔再来。
"""
from __future__ import annotations

import logging
import time
from datetime import date
from dataclasses import replace

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome, ACTION_UNKNOWN_EDGE_BLANK
from wechat_helper.unknown_recovery import UnknownEdgeRecovery
from wechat_helper import arena_workflow as _arena
from wechat_helper import friend_feed_workflow as _feed
from wechat_helper import play_hall_workflow as _hall
from wechat_helper import gear_daily_workflow as _gear
from wechat_helper import guild_workflow as _guild
from wechat_helper.arena_detector import ArenaSnapshot
from wechat_helper.policy.arena_policy import ArenaSettings
from wechat_helper.config import ClaimSettings
from wechat_helper.policy.mine_policy import (
    MineAction,
    MineBadge,
    MineSnapshot,
    ShopSnapshot,
    compass_purchase,
    next_mine_action,
    should_visit_mine,
)

logger = logging.getLogger(__name__)

#: 「竞技场与挂机奖励」整节缺省时用的那份（两样都不领）。测试里手搓的 settings
#: 也可能没有这个属性，兜一下比让整条流水线抛异常强。
_NO_CLAIMS = ClaimSettings()

#: 主城里「矿鼠之家」那个入口。
ACTION_ENTER_MINE = "矿鼠之家入口"
#: 矿区底部那颗按钮显示「一键收矿」时点它。坐标由视觉层现场给（`CLICK_AT`）——
#: 按钮本身位置固定，但走同一条路是为了让「点的就是刚认出来的那颗」不言自明。
ACTION_COLLECT_ORE = "一键收矿"
#: 同一颗按钮显示「一键雇佣」时点它。**这一下只是把弹框打开。**
ACTION_OPEN_HIRE = "一键雇佣"
#: 弹框里那颗大按钮——真正执行雇佣的是它。
ACTION_CONFIRM_HIRE = "弹框一键雇佣"
#: 「挖矿详情」框（点到单个矿弹出的）：点顶部空白处关掉；点不掉时换右上红叉。两个都是固定坐标。
ACTION_CLOSE_MINE_DETAIL = "挖矿详情关闭空白处"
ACTION_CLOSE_MINE_DETAIL_CROSS = "挖矿详情红叉"
#: 点进矿鼠之家之后等多久再判断有没有矿可收。电脑卡的时候矿区动画还没加载完，
#: 这时截图读底部那颗按钮会读不出来（实机 2026-10-10），白白放弃这一轮。
MINE_ENTER_SETTLE_SECONDS = 3.0
#: 「挖矿详情」框最多关几下（前一半点空白处、后一半点红叉），点不掉就暂停说明原因，
#: 不能让它成为一个「认得出却没人管」的静默黑洞。
MAX_DETAIL_CLOSES = 6
#: 「白银罗盘优先」开着时，在弹框里先点白银／黄金那一块（固定坐标，登记在 regions.json）。
ACTION_PICK_SILVER = "雇佣选白银罗盘"
ACTION_PICK_GOLD = "雇佣选黄金罗盘"
#: 雇佣弹框右上角的红叉。**只在退路梯子走到底时才点**（见 `_decide_hire_dialog`）——
#: 平常这个弹框必须点自己那颗一键雇佣，关掉它会开→关→再开。坐标取签名锚点「右上红叉」的中心。
ACTION_CLOSE_HIRE_DIALOG = "雇佣弹框红叉"
#: 雇佣弹框里最多点几下（选卡 + 一键雇佣都算）。客户 2026-10-13：白银用完之后这一页
#: 「选白银 → 一键雇佣」无限循环——这一支原先没有任何上限。
MAX_HIRE_DIALOG_CLICKS = 6
#: 点了一键雇佣之后，弹框还要再停多久才算「这一档没雇上」。弹框淡出时还会被认出一两帧，
#: 马上判失败的话会改选黄金再雇一次，白花黄金。测试里置 0。
HIRE_CONFIRM_SETTLE_SECONDS = 3.0
#: 左下角那个返回箭头。
#:
#: **合作模式待机页、组队大厅、矿区页三处的它在完全相同的相对位置**（实测三张截图
#: 裁同一块区域，箭头都在），所以只登记一个动作名、一处坐标。分成「矿区返回」
#: 「合作页返回」两个动作的话，坐标就有了两处来源——而它们指的是同一个像素。
#:
#: 用途因此有两种：矿区里点它回领地页（主城）；绕道出发时在合作模式那几页点它，
#: 一层层退到主城。退几层不预设，落到哪一页由状态机接着判。
ACTION_BACK_ARROW = "左下返回箭头"

#: 领地页左上角那座斗兽场——**点的是建筑，不是上面那块「竞技场」文字牌**。
#: 与「矿鼠之家入口」一字不差的坑：点在牌子上时点击发得出去、门控放行、日志写着
#: executed，只是游戏那边什么都没发生。
ACTION_ENTER_ARENA = "竞技场入口"
#: 竞技场页左下角那一大块（带每小时产出与倒计时的那个方块）。点它就把攒着的
#: 竞技币收进来。
ACTION_CLAIM_ARENA_COIN = "竞技币领取"
#: 领完之后那个「恭喜获得」框——点空白处关掉。落点在右侧那块空沙地。
#:
#: **不能与矿区那个落点共用**：那个点在竞技场页上正好压着左下角这一大块和
#: 「大师阶级」横幅，万一弹框已经自己消失，那一下就点在别的东西上了。
ACTION_CLOSE_ARENA_REWARD = "竞技场奖励弹框空白处"

#: 游戏 2026-09 更新后，点斗兽场不再直接进竞技场，先弹「模式选择」框（左「竞技场」／
#: 右「巅峰决斗」）。**点左侧那张**才是原来领竞技币的那一页。
#:
#: 落点取卡面画的正中，躲开下面那排奖励图标——点到图标弹的是道具说明，不是进玩法。
ACTION_PICK_ARENA_MODE = "模式选择竞技场卡片"
#: 「模式选择」框自己写着「点击空白处关闭」。两个版本（竞技场／合作模式）共用这一个
#: 落点：那行提示字本身，两张卡下沿与底栏之间。万一框已经自己没了，那一下落在领地页
#: 玩法大厅下面那片雪坡上，什么都没有。
#:
#: **两台引擎都用它**（`team_workflow` 从这里导入，与 `ACTION_BACK_ARROW` 同一条），
#: 所以名字与坐标只有一份。
ACTION_CLOSE_MODE_SELECT = "模式选择空白处"

#: 首页左侧那只黄金猪，点开「挂机奖励」弹框。
ACTION_ENTER_IDLE_REWARD = "挂机奖励入口"
#: 「挂机奖励」弹框里那颗「领取」。**不看它是金是灰**——灰着点下去什么都不会发生。
ACTION_CLAIM_IDLE_REWARD = "挂机奖励领取"
#: 点空白处。**这一个落点管两件事**：关掉领完弹出的「恭喜获得」，以及关掉
#: 「挂机奖励」弹框本身。落点在顶部那条天空带——它在两种弹框上都是压暗的空处，
#: 而万一弹框都不在了，那一下落在首页的雪山背景上，同样什么都没有。
ACTION_CLOSE_IDLE_REWARD = "挂机奖励弹框空白处"

#: 底栏第 4 格。首页上写着「领地」，领地页上写着「返回」——**同一颗按钮**，
#: 所以名字与坐标都只有一份（`team_workflow.ACTION_RETURN_TO_TERRITORY` 是同一个
#: 字符串，`runner.build` 那份清单里也只登记一次）。
#:
#: 日常任务两个方向都用它：领地页 → 首页去领挂机奖励，领完再点一次回领地页。
#: 回领地页是必须的——合作模式的循环从领地页起步，落在首页的话它得先自愈一趟。
ACTION_NAV_TERRITORY = "领地按钮"

#: 矿区右上角那个「商店」图标，打开兑换商店。
ACTION_OPEN_MINE_SHOP = "矿区商店入口"
#: 兑换商店里「黄金罗盘」那张卡，点开「道具购买」弹框。
ACTION_PICK_GOLD_COMPASS = "黄金罗盘卡片"
#: 「道具购买」弹框里那颗带价格的购买按钮。**一次只买一个**，见 `compass_purchase`。
ACTION_BUY_GOLD_COMPASS = "确认购买罗盘"
#: 关掉兑换商店 / 道具购买弹框（右上角红叉）。两页共用一个动作名，坐标由意图自带。
ACTION_CLOSE_MINE_SHOP = "商店弹框关闭"
#: 买成功之后那个「恭喜获得」框——它自己写着「点击空白处关闭」，所以点空白处。
#:
#: 落点选在底部空白带（使用者指认的那块）。它在弹框上是纯黑的空处，而**万一
#: 弹框已经自己消失**，那一下落在矿区页的井道里——同样什么都没有。两边都查过，
#: 因为「盲点一下」在这条支线上格外贵：底下压着的是刚花钱买完的那个购买弹框。
ACTION_CLOSE_PURCHASE_REWARD = "购买成功弹框空白处"

#: 一轮里最多点多少下就强制收工。
#:
#: 罗盘用光时「一键雇佣」点了不会有任何反应——页面不变、按钮还在，没有上限就会
#: 永远点下去。12 下足够走完「收矿 → 雇佣 → 弹框确认 → 离开」还留一倍余量。
MAX_MINE_ACTIONS = 12

#: 兑换罗盘那条支线一轮里最多点多少下。
#:
#: 与 `MAX_MINE_ACTIONS` 分开计：那个数是按「收矿→雇佣→离开」量的，把买罗盘塞
#: 进同一个预算里，买满 4 个就会把收矿的额度吃光。上限按最坏情况给足——
#: 每买一个要「点卡片 + 点购买」两下，4 个是 8 下，加上进出各一下。
MAX_SHOP_ACTIONS = 14

#: 竞技场那条支线一轮里最多点多少下。
#:
#: 与商店那份分开计，理由一字不差：混进 `MAX_MINE_ACTIONS` 的话，竞技场入口
#: 点不中时会把收矿雇佣的额度一起吃光。这条支线正常要六下（进去、在「模式选择」
#: 框上点竞技场、领、关「恭喜获得」、出来、返回键若退回框上再关掉它），9 留了一半
#: 余量。**原来是按四下量的 6**——游戏多出「模式选择」那一步之后不跟着涨，正常
#: 走一趟就只剩零余量，第一下落在动画里就会半路放弃。
MAX_ARENA_ACTIONS = 9

#: 挂机奖励那条支线一轮里最多点多少下。
#:
#: 它比竞技场长：去首页、点猪、领取、关「恭喜获得」、关挂机奖励框、回领地页，
#: 正常六下。10 留够余量。
MAX_IDLE_ACTIONS = 10

#: **永久性**的拒绝：重试一万次也过不了，与门控拒绝不是一回事。
#:
#: 门控拒绝（窗口失焦、冷却未到）下一帧就可能过，所以不该吃点击预算。而
#: `rejected_unregistered_action` 是装配层漏登记，页面、时机、焦点都无关。它俩
#: 原先走同一条路，实机后果是一进矿区就每帧产生意图、每帧被拒，一屏警告刷到人
#: 按下暂停为止——`MAX_MINE_ACTIONS` 那道「点了没反应就收手」的闸完全没起作用。
_PERMANENT_REJECTIONS = frozenset({ActionOutcome.REJECTED_UNREGISTERED_ACTION})

#: 兑换支线的动作。它们走**自己的**点击预算，见 `notify_result`。
_SHOP_ACTIONS = frozenset(
    {
        ACTION_OPEN_MINE_SHOP,
        ACTION_PICK_GOLD_COMPASS,
        ACTION_BUY_GOLD_COMPASS,
        ACTION_CLOSE_MINE_SHOP,
        ACTION_CLOSE_PURCHASE_REWARD,
    }
)

#: 竞技场支线的动作，走 `_arena_actions` 那份预算。
#:
#: **左下返回箭头不在这里**：它是矿区与竞技场共用的一颗按钮，归哪份预算得看
#: 那一帧站在哪一页（见 `_budget_key`）。
_ARENA_ACTIONS = frozenset(
    {
        ACTION_ENTER_ARENA,
        ACTION_PICK_ARENA_MODE,
        ACTION_CLAIM_ARENA_COIN,
        ACTION_CLOSE_ARENA_REWARD,
    }
)

#: 挂机奖励支线的动作，走 `_idle_actions` 那份预算。
_IDLE_ACTIONS = frozenset(
    {
        ACTION_ENTER_IDLE_REWARD,
        ACTION_CLAIM_IDLE_REWARD,
        ACTION_CLOSE_IDLE_REWARD,
        ACTION_NAV_TERRITORY,
    }
)

#: 主城上连着看不见气泡多少帧，才认定「没矿可做」。
#:
#: **一帧不算数。** 刚点完返回箭头落到主城的那一帧页面还在过渡，气泡往往还没画
#: 出来；拿那一帧下结论，整轮日常当场跳过，而下一次要等满一个检查间隔（默认 30
#: 分钟）。实机上就这么发生过：矿里明明有 1891 个晶体等着收，日志却只说「这一趟
#: 做完了」。
#:
#: 代价不对称，所以宁可多等：多等两帧不过两秒，少等一帧就白跳过一整轮。
MISSING_BADGE_FRAMES = 3

#: 主城上最多点几次「玩法大厅入口」就放弃这一轮。理由同 `MAX_ENTER_ATTEMPTS`。
MAX_HALL_ENTRY_ATTEMPTS = 3

#: 首页上最多点几次「国王图标」就放弃这一轮。
MAX_GEAR_ENTRY_ATTEMPTS = 3

#: 领地页上最多点几次「公会入口」就放弃这一轮。
MAX_GUILD_ENTRY_ATTEMPTS = 3

#: 绕道途中连着几帧认不出页面，就点一下**这条支线登记的空白处**试着把浮层关掉。
#:
#: **这是使用者 2026-10-06 要的保底**：游戏时不时加一个新弹框（那天就加了遗迹夺宝
#: 的「今日Buff」），没补签名之前它就是 UNKNOWN → 宽限 → `pause_unknown_state`，
#: 整条挂机停在那儿。补签名当然要补，但那是事后的事；在那之前，先按既有的、
#: **量过的**空白坐标点一下，多半能把弹框关掉自己走出来。
#:
#: **它不是「认不出也乱点」**，三条闸锁着：
#: 1. 只在**绕道途中**、而且**知道自己在哪条支线**时才点（好友喂养／玩法大厅／工会）；
#: 2. 点的是那条支线自己登记过的空白处（已经按截图量过、避开所有按钮）；
#: 3. 每一轮**只点 `MAX_UNKNOWN_BLANKS` 次**，点完还认不出就按原样交回去
#:    ——该暂停还是暂停，人至少收得到提示。
UNKNOWN_BLANK_FRAMES = 4

#: 一轮里最多这么点几次，见 `UNKNOWN_BLANK_FRAMES`。
MAX_UNKNOWN_BLANKS = 2

#: 主城上最多点几次「矿鼠之家入口」就放弃这一轮。
#:
#: `MAX_MINE_ACTIONS` 只管矿区页里那几下，主城这一支此前**一个上限都没有**。
#: 于是「气泡认得出、入口点不中」时程序会在主城上永远点下去：绕道结束不了
#: （`_end_detour` 等的是 `finished`），副本一局也打不成。三次足够覆盖「第一下
#: 落在动画里」这种偶发，再多就只是重复同一个点不中的坐标。
MAX_ENTER_ATTEMPTS = 3

#: 本引擎认得的页面。其余一律返回 None，交给既有的未知页面宽限逻辑。
#:
#: **这是「哪些页面归日常任务引擎管」的唯一权威。** `engine_router` 曾经手抄了
#: 一份，抄漏「恭喜获得」弹框之后的表现是：页面认出来了、这里也会产生关闭意图，
#: 但那一帧被 router 交给了合作模式引擎，而它不认识这个状态、返回 None——
#: **一条日志都没有**（状态是认出来的，不走未知页面宽限；动作压根没产生，
#: 也没有被拒记录），人看到的就是停在弹框上一动不动。
DAILY_STATES = frozenset(
    {
        "MAIN_CITY",
        "MINE_HOME",
        "MINE_HIRE_DIALOG",
        # 误点到单个矿弹出的「挖矿详情」框，点顶部空白处关掉。
        "MINE_DETAIL",
        # 好友矿场上误点出来的同一个框（底部是「喂养」「拜访」），同样关掉。
        "FRIEND_MINE_DETAIL",
        # 身上一个罗盘都没有时，「一键雇佣」弹出来的「获取途径」框。
        "MINE_NO_COMPASS",
        "MINE_EXCHANGE_SHOP",
        "MINE_ITEM_PURCHASE",
        "MINE_PURCHASE_REWARD",
        # 竞技币那一趟。
        "ARENA",
        # 「模式选择」框的两个版本。**合作模式那个也归这里**：绕道时从合作待机页
        # 点返回键，可能退回这个框（手上没有截图能证明会不会），而绕道途中的页面
        # 只交给日常引擎——不认领的话它就落回合作模式引擎，点左侧合作模式、回到
        # 待机页、再被绕道退出来，永远到不了矿。日常引擎在那个框上只做一件事：关掉。
        "MODE_SELECT_ARENA",
        "MODE_SELECT_COOP",
        # 挂机奖励那一趟。**首页也归这里**：只有这条支线会离开领地页，回不来的话
        # 绕道永远结束不了。不领挂机奖励时它就是一颗「走回领地页」的自愈按钮，
        # 与合作模式引擎在首页上做的事一样。
        "HOME",
        "IDLE_REWARD",
        # 竞技场对战那一趟（`arena_workflow`）：领票面板、买票框、选对手、确认挑战、
        # 快速战斗提示、战斗、结算。「请选择」技能卡不在这里——它是 `UPGRADE_SELECTION`，
        # 绕道途中认不出的页面交回合作模式引擎，它照常按技能优先级选。
        *_arena.ARENA_BATTLE_STATES,
        # 好友喂养那一趟（`friend_feed_workflow`）：好友列表、好友的矿场、
        # 友情萝卜用光时那个「获取途径」框。
        *_feed.FEED_STATES,
        # 玩法大厅那一趟（`play_hall_workflow`）：大厅弹窗、星球矿场、遗迹夺宝。
        *_hall.HALL_STATES,
        # 自动强化／自动洗炼各一次（`gear_daily_workflow`）。**这三页原先归杂项任务
        # （图腾洗炼）管，而那个功能 2026-10-03 整块停用了**——停用之后它们成了
        # 「认得出却没人管」的孤儿，现在由这条支线接手。
        *_gear.GEAR_STATES,
        # 国王视图：进强化页的必经之路。同样是图腾洗炼停用后留下的孤儿。
        "KING_VIEW",
        # 工会任务那一趟（`guild_workflow`）：公会页面、任务弹窗、捐献、砍价、领奖。
        *_guild.GUILD_STATES,
    }
)

#: 「这一页怎么退出去」——**只给 `engine_router` 的孤儿自愈用**。理由与
#: `team_workflow.ESCAPE_ACTIONS` 上方那段一字不差：坐标是这里量的，退法也只有
#: 这里知道，router 手抄一份必然漂移。
#:
#: **两个商店页与雇佣弹框刻意不在表里**：它们的关闭键坐标是**当场量出来的**
#: （`ShopSnapshot.close_point`），孤儿那一帧没有快照可用，按登记坐标盲点等于
#: 在弹框上乱点——「在弹框上乱点比不点危险得多」是这个模块自己的既定取舍。
#: 「恭喜获得」也不在表里：它的落点按**是谁点出来的**分三处（`_reward_origin`），
#: 孤儿那一帧同样答不上来，拿矿区那个落点去点竞技场会正好压在领币按钮上。
#: 「挖矿详情」框的两个版本：自己矿区的、好友矿场的。处理一样——关掉。
_DETAIL_STATES = frozenset({"MINE_DETAIL", "FRIEND_MINE_DETAIL"})

ESCAPE_ACTIONS = {
    "MINE_HOME": ACTION_BACK_ARROW,
    "MINE_NO_COMPASS": ACTION_BACK_ARROW,
    "MINE_DETAIL": ACTION_CLOSE_MINE_DETAIL,
    "FRIEND_MINE_DETAIL": ACTION_CLOSE_MINE_DETAIL,
    "ARENA": ACTION_BACK_ARROW,
    # 关掉它就回到领地页。合作模式那个版本登记在 `team_workflow.ESCAPE_ACTIONS`。
    "MODE_SELECT_ARENA": ACTION_CLOSE_MODE_SELECT,
    "IDLE_REWARD": ACTION_CLOSE_IDLE_REWARD,
    "HOME": ACTION_NAV_TERRITORY,
    **_arena.ESCAPE_ACTIONS,
    **_feed.ESCAPE_ACTIONS,
    **_hall.ESCAPE_ACTIONS,
    **_gear.ESCAPE_ACTIONS,
    # 国王视图底部是导航栏，`左下返回箭头` 的坐标落在第 1 格「商城」上——
    # 想退出去，结果走进商城。所以走底栏「领地」，一步回领地页。
    "KING_VIEW": ACTION_NAV_TERRITORY,
    **_guild.ESCAPE_ACTIONS,
}


class DailyTaskEngine:
    """跑一轮矿鼠之家。一轮结束后 `finished` 置位，由调用方决定何时开下一轮。"""

    def __init__(
        self,
        *,
        controller,
        settings,
        min_confidence: float = 0.88,
        compass_progress=None,
        clock=time.monotonic,
        arena: ArenaSettings | None = None,
        arena_purchases=None,
        feed_progress=None,
        planet_progress=None,
        relic_progress=None,
        enhance_progress=None,
        reforge_progress=None,
        guild_tasks_progress=None,
        guild_donate_progress=None,
        guild_bargain_progress=None,
        today=date.today,
        unknown_grace_seconds: float = 20.0,
    ) -> None:
        self._controller = controller
        self._settings = settings
        self._min_confidence = min_confidence
        self._clock = clock
        self._today = today
        self._round_day = today()
        self._unknown_grace_seconds = unknown_grace_seconds
        self._unknown_since: float | None = None
        self._edge_recovery = UnknownEdgeRecovery()
        #: 竞技币／挂机奖励上一次领的时刻。**只记在内存里，重启就忘。**
        #:
        #: 代价是重启之后会多领一次，而那一次最多是白点两下（没攒够就什么都没有）。
        #: 为它多一个状态文件不划算——那类文件还得管跨天、管损坏兜底，而这里赔得起。
        self._arena_last_at: float | None = None
        self._idle_last_at: float | None = None
        #: 当日已兑换的黄金罗盘个数（鸭子类型，同 `daily_progress.DailyProgress`：
        #: 只要求 `completed` 与 `record_completed()`）。为 None 时视作一个都没买，
        #: 于是配额永远不满——**所以装配层必须接上它**，否则每天会买满配额之后
        #: 第二天…也买满，但同一天内重启程序会重新买一轮。
        self._compass_progress = compass_progress
        #: 见过「获取途径」框＝身上一个罗盘都没有，本次启动期间不再点一键雇佣。
        #: **挂在引擎实例上，`reset_round` 不清它**——罗盘不会自己长出来，
        #: 每一轮重试一次只是每一轮多卡一次那个弹框。买到黄金罗盘时解除
        #: （见 `notify_result`）：不解除就会出现「照买不误、就是不雇」，
        #: 钻石花了、矿鼠没雇上。
        self._no_compass = False
        #: 竞技场对战（用户设置「竞技场」一节）。有自己的开关与检查间隔，与日常任务
        #: 的总开关互不隶属——只开它也能跑。上一次打完的时刻同样只记在内存里。
        self._arena_settings = arena or ArenaSettings()
        self._battle_last_at: float | None = None
        self._arena_flow = _arena.ArenaBattleFlow(
            settings=self._arena_settings, purchases=arena_purchases or _NoCounter()
        )
        #: 好友喂养（矿鼠之家的一条支线）。**当日萝卜用光的记录要跨天清零**，
        #: 所以它吃一个 `DailyProgress`，而不是像 `_no_compass` 那样记在实例上。
        self._feed_flow = _feed.FriendFeedFlow(
            enabled=bool(getattr(self._settings.mine, "feed_friends", False)),
            progress=feed_progress,
            clock=self._clock,
        )
        #: 玩法大厅：星球矿场扫荡与遗迹夺宝扫荡，各自每天一次（跨天清零）。
        _common = getattr(self._settings, "common", None)
        self._hall_flow = _hall.PlayHallFlow(
            planet_mine=bool(_common and _common.planet_mine_sweep),
            relic_hunt=bool(_common and _common.relic_hunt_sweep),
            planet_progress=planet_progress,
            relic_progress=relic_progress,
        )
        #: 自动强化／自动洗炼各一次，同样各自每天一次（跨天清零）。
        self._gear_flow = _gear.GearDailyFlow(
            enhance=bool(_common and _common.enhance_once),
            reforge=bool(_common and _common.reforge_once),
            enhance_progress=enhance_progress,
            reforge_progress=reforge_progress,
        )
        #: 工会任务：领奖按间隔，捐献、砍价各自每天一次（跨天清零）。
        _g = getattr(self._settings, "guild", None)
        self._guild_flow = _guild.GuildFlow(
            claim_tasks=bool(_g and _g.claim_tasks),
            donate=bool(_g and _g.donate),
            bargain=bool(_g and _g.bargain),
            tasks_progress=guild_tasks_progress,
            donate_progress=guild_donate_progress,
            bargain_progress=guild_bargain_progress,
            bargain_after_hour=getattr(_g, "bargain_after_hour", 0) if _g else 0,
            claim_interval_minutes=getattr(_g, "claim_interval_minutes", 120),
            maze_tasks=bool(getattr(_g, "maze_tasks", False)),
            maze_gift=bool(getattr(_g, "maze_gift", False)),
            maze_interval_minutes=getattr(_g, "maze_interval_minutes", 120),
            maze_explore=bool(getattr(_g, "maze_explore", False)),
            maze_explore_max=getattr(_g, "maze_explore_max", 10),
            ad_member=bool(getattr(_g, "ad_member", False)),
            clock=self._clock,
        )
        self._state = ""
        self._state_version = 0
        self.reset_round()

    @property
    def no_compass(self) -> bool:
        """本次启动期间还认不认为身上一个罗盘都没有。"""
        return self._no_compass

    def settle_guild_timers(self) -> None:
        if self._guild_flow.settle_timers():
            logger.warning("这一轮绕道结束时公会／迷宫仍显示到点（没轮到），已重新计时，避免立刻再绕一趟")

    def guild_tasks_due(self) -> bool:
        """公会领奖自己的计时器，可独立触发一轮安全绕道。"""
        return bool(
            self._settings.enabled
            and (self._guild_flow.tasks_due() or self._guild_flow.maze_due())
        )

    # ------------------------------------------------------------------ 状态

    #: 收工后要不要回首页停着。由路由器按「只跑日常任务」设置，默认关（行为与从前相同）。
    park_when_finished = False
    #: 开机第一趟（`启动时先做一遍`）不看气泡、一定进矿区看一眼。由路由器设置。
    force_mine_visit = False

    def reset_round(self) -> None:
        """开一轮新的。调用方在决定「该去看一眼了」时调它。"""
        today = self._today()
        if today != self._round_day:
            self._round_day = today
            self._arena_last_at = self._idle_last_at = self._battle_last_at = None
            self._no_compass = False
            self._guild_flow.reset_claim_timer()
            logger.info("新一天的日常任务重新检查；领奖间隔与本轮次数已刷新")
        self._finished = False
        self._hired = False
        self._actions_taken = 0
        # 未知页宽限与边缘恢复预算按「一次未知页事件」算，不跨轮残留。
        self._unknown_since = None
        self._edge_recovery.reset()
        self._unknown_frames = 0
        #: 主城上连着几帧没看见气泡。见 `MISSING_BADGE_FRAMES`。
        self._missing_badge_frames = 0
        #: 「挖矿详情」框已经点了几下关闭。离开那一页就清零（见 `step`）。
        self._detail_closes = 0
        #: 点进矿鼠之家之后，在这个时刻之前不判断矿区内容（`MINE_ENTER_SETTLE_SECONDS`）。
        self._mine_settle_until = 0.0
        #: 这一轮收工后有没有已经回过首页「停靠」（见 `park_when_finished`）。
        self._parked = False
        #: 这一轮点过几次矿鼠之家入口。见 `MAX_ENTER_ATTEMPTS`。
        self._enter_attempts = 0
        #: 这一轮去过商店没有。**去过就不再去**，哪怕配额还没买满——买不起时
        #: 每一轮都白跑一趟没有意义，等下一轮（钻石可能涨了）再说。
        self._shop_visited = False
        self._shop_actions = 0
        #: 这一轮还要不要去矿区。`自动采矿` 关着就是不去，与另外两样互不隶属。
        #: **日常任务总开关关着时一样都不做**——只开竞技场时这台引擎也会跑。
        daily_on = bool(self._settings.enabled)
        self._compass_picked = False
        #: 雇佣弹框的退路梯子（见 `_decide_hire_dialog`）。按轮清：白银每天免费刷新，
        #: 下一轮值得再试一次白银。
        self._last_pick: str | None = None
        self._hire_failed: set[str] = set()
        self._hire_clicks = 0
        self._hire_given_up = False
        self._hire_confirmed_at = 0.0
        #: 「获取途径」框是换档时退出来的——那一下返回箭头**不算**矿区这一趟走完。
        self._retry_hire = False
        self._mine_pending = daily_on and self._settings.mine.auto_mine
        # **好友喂养自己撑起一趟矿区行程**：它不看气泡（气泡说的是自己的矿收没收），
        # 所以只开喂养、不开采矿时照样要进矿区。
        self._feed_flow.start_round()
        self._feed_pending = daily_on and self._feed_flow.pending
        self._hall_flow.start_round()
        self._hall_pending = daily_on and self._hall_flow.pending
        self._hall_actions = 0
        self._gear_flow.start_round()
        self._gear_pending = daily_on and self._gear_flow.pending
        self._gear_actions = 0
        self._guild_flow.start_round()
        self._guild_pending = daily_on and self._guild_flow.pending
        self._guild_actions = 0
        #: 连着几帧认不出页面了，以及这一轮用掉几次保底点击。见 `UNKNOWN_BLANK_FRAMES`。
        self._unknown_frames = 0
        self._unknown_blanks = 0
        #: 上一个**认得出**的页面。保底落点按它选，见 `_branch_blank_point`。
        self._last_known_state = ""
        # **这一轮做哪几样，在开轮这一刻定死。** 中途再算的话，一趟走到半截时
        # 间隔恰好跨过去，那条支线就会卡在页面深处（人在竞技场，程序却认为
        # 这一轮不做竞技场）。
        claims = self._claims
        self._arena_pending = daily_on and claims.arena_coin and self._claim_due(self._arena_last_at)
        self._idle_pending = daily_on and claims.idle_reward and self._claim_due(self._idle_last_at)
        #: 这一轮要不要打竞技场（同样在开轮这一刻定死）。
        self._battle_pending = self.battle_due()
        self._arena_flow.start_round()
        self._arena_collected = False
        self._arena_actions = 0
        self._idle_claimed = False
        self._idle_actions = 0
        #: 眼下这个「恭喜获得」是谁点出来的。空 = 矿区那条（买罗盘／一键收矿）。
        #: 三条支线共用同一个页面状态，而**点空白处的落点各不相同**：底下压着的
        #: 页面不一样，同一个坐标在别的页面上可能正好压着一颗按钮。
        self._reward_origin = ""

    def battle_due(self) -> bool:
        """竞技场对战到点没有：开着、且离上一轮打完够久（没打过 = 该打）。"""
        a = self._arena_settings
        if not a.enabled:
            return False
        if self._battle_last_at is None:
            return True
        return self._clock() - self._battle_last_at >= a.interval_minutes * 60

    @property
    def arena_enabled(self) -> bool:
        """竞技场对战开没开（router 据此决定这台引擎要不要跑）。"""
        return bool(self._arena_settings.enabled)

    @property
    def battle_pending(self) -> bool:
        return self._battle_pending

    @property
    def mine_pending(self) -> bool:
        return self._mine_pending

    @property
    def _claims(self):
        """竞技币与挂机奖励那一节。老配置里整节可以缺，缺了就是两样都不领。"""
        return getattr(self._settings, "claims", None) or _NO_CLAIMS

    def _claim_due(self, last_at: float | None) -> bool:
        """离上一次领够久了没有。没领过（刚开机）就是该领——**空不等于刚领过**。"""
        if last_at is None:
            return True
        return self._clock() - last_at >= self._claims.interval_minutes * 60

    @property
    def finished(self) -> bool:
        """这一轮做完了没有。做完之后调用方应该把控制权交回去。"""
        return self._finished

    @property
    def current_state(self) -> str:
        return self._state

    @property
    def state_version(self) -> int:
        return self._state_version

    # ------------------------------------------------------------------ 决策

    def step(
        self,
        state: str,
        confidence: float,
        *,
        mine: MineSnapshot | None = None,
        badge: MineBadge = MineBadge.NONE,
        shop: ShopSnapshot | None = None,
        arena: ArenaSnapshot | None = None,
        planet=None,
        relic=None,
        guild_tasks=None,
        guild_bargain=None,
        hit_dialog=None,
    ) -> ActionIntent | None:
        if state != self._state:
            self._state = state
            self._state_version += 1
        if state not in _DETAIL_STATES:
            self._detail_closes = 0

        if state not in DAILY_STATES:
            if state == "UNKNOWN" and self._unknown_grace_seconds > 0:
                now = self._clock()
                if self._unknown_since is None:
                    self._unknown_since = now
                elif now - self._unknown_since >= self._unknown_grace_seconds:
                    self._controller.pause("pause_unknown_state")
                    logger.warning("日常任务页面持续未知，已暂停并保留未完成任务；请查看未识别页面截图")
                    return None
            return self._unknown_fallback(state, confidence)
        self._unknown_since = None
        self._edge_recovery.reset()
        self._unknown_frames = 0
        # **「上一个认得出的页面」比「这一轮还要做哪几样」准**：一轮里三条支线可能
        # 都排着队，而人只可能站在其中一条上。保底落点按它选，见 `_branch_blank_point`。
        self._last_known_state = state
        if confidence < self._min_confidence:
            # **不暂停**，只是这一帧不动。矿区是可选日常，为它停掉整条挂机不划算。
            return None

        if state == "MAIN_CITY":
            return self._decide_main_city(state, confidence, badge)
        if state == "ARENA":
            return self._decide_arena(state, confidence, arena)
        if state in _arena.ARENA_BATTLE_STATES:
            return self._decide_arena_battle_page(state, confidence, arena)
        if state in _feed.FEED_STATES:
            return self._feed_flow.step(state, confidence, self._make_intent)
        if state in _hall.HALL_STATES:
            return self._hall_flow.step(
                state, confidence, self._make_intent, planet=planet, relic=relic
            )
        if state in _gear.GEAR_STATES:
            return self._gear_flow.step(
                state, confidence, self._make_intent, hit_dialog=hit_dialog
            )
        if state in _guild.GUILD_STATES:
            return self._guild_flow.step(
                state, confidence, self._make_intent, tasks=guild_tasks, bargain=guild_bargain
            )
        if state == "MODE_SELECT_ARENA":
            return self._decide_arena_mode(state, confidence)
        if state == "MODE_SELECT_COOP":
            # 日常任务要去的是领地页，点左侧合作模式只会走回合作待机页、原地打转。
            return self._make_intent(ACTION_CLOSE_MODE_SELECT, state, confidence)
        if state == "HOME":
            return self._decide_home(state, confidence)
        if state == "KING_VIEW":
            # **国王视图归这条支线管**（图腾洗炼停用之后它本来就是个孤儿）。
            # 不做强化洗炼时只有一件事：按底栏「领地」退回去——那一页左下角是
            # 导航栏第 1 格「商城」，照返回箭头的坐标点下去会走进商城。
            if self._gear_pending:
                return self._make_intent(_gear.ACTION_OPEN_ENHANCE, state, confidence)
            return self._make_intent(ACTION_NAV_TERRITORY, state, confidence)
        if state == "IDLE_REWARD":
            return self._decide_idle_reward(state, confidence)
        if state == "MINE_HIRE_DIALOG":
            return self._decide_hire_dialog(state, confidence, mine)
        if state in _DETAIL_STATES:
            return self._decide_mine_detail(state, confidence)
        if state == "MINE_NO_COMPASS":
            return self._decide_no_compass(state, confidence)
        if state == "MINE_EXCHANGE_SHOP":
            return self._decide_exchange_shop(state, confidence, shop)
        if state == "MINE_ITEM_PURCHASE":
            return self._decide_item_purchase(state, confidence, shop)
        if state == "MINE_PURCHASE_REWARD" and self._reward_origin == "竞技场对战":
            return self._arena_flow.step(state, confidence, arena, self._flow_intent)
        if state == "MINE_PURCHASE_REWARD":
            # 弹框自己写着「点击空白处关闭」。**不等它自己消失**：它停留约 2.5~3
            # 秒，与未知页面的宽限同一量级，靠运气躲超时的东西迟早会输。
            #
            # 落点按「这一趟是谁点出来的」选，见 `_reward_origin`。
            return self._make_intent(self._reward_close_action(), state, confidence)
        return self._decide_mine_home(state, confidence, mine)

    def _decide_hire_dialog(self, state: str, confidence: float, mine) -> ActionIntent | None:
        """雇佣弹框：「白银罗盘优先」开着时先选白银（0 个就选黄金），再点一键雇佣。

        游戏默认选中数量非 0 的最高一档，白银每天免费刷新、放着不用就浪费。读不出数量
        就照默认走。

        **退路梯子**（客户 2026-10-13：白银用完后这一页「选白银 → 一键雇佣」无限循环）。
        点过一键雇佣、等够 `HIRE_CONFIRM_SETTLE_SECONDS` 弹框还在，或者弹出了「获取途径」，
        就说明刚才那一档没雇上，换下一档：白银 → 黄金 → 不选、按游戏默认直接雇 → 点红叉
        关掉、这一轮不雇（收矿照常）。总共最多点 `MAX_HIRE_DIALOG_CLICKS` 下。**不暂停**：
        少雇一轮的代价远小于整条挂机停掉。
        """
        if self._hired:
            if self._clock() - self._hire_confirmed_at < HIRE_CONFIRM_SETTLE_SECONDS:
                return None  # 弹框可能正在淡出，等一等再下结论
            self._mark_hire_failed("点了一键雇佣，弹框还在")
        if (
            self._no_compass
            or self._hire_given_up
            or "默认" in self._hire_failed
            or self._hire_clicks >= MAX_HIRE_DIALOG_CLICKS
        ):
            return self._give_up_hire(state, confidence)
        if self._compass_picked:
            self._compass_picked = False
            return self._make_intent(ACTION_CONFIRM_HIRE, state, confidence)
        pick = self._choose_compass(mine)
        self._last_pick = pick
        if pick is not None:
            self._compass_picked = True
            logger.info(
                "白银罗盘优先：先选%s", "白银" if pick == ACTION_PICK_SILVER else "黄金"
            )
            return self._make_intent(pick, state, confidence)
        return self._make_intent(ACTION_CONFIRM_HIRE, state, confidence)

    def _choose_compass(self, mine) -> str | None:
        """这一次选哪一档。``None`` = 不选、按游戏默认雇。

        只在**读得出、而且不是 0** 时才主动选：读不出就交给游戏默认（它本来就会选
        数量非 0 的最高一档），不拿猜的数去点。
        """
        if not self._settings.mine.silver_first or mine is None:
            return None
        if "白银" not in self._hire_failed and mine.silver_empty is False:
            return ACTION_PICK_SILVER
        白银走不通 = "白银" in self._hire_failed or mine.silver_empty is True
        if 白银走不通 and "黄金" not in self._hire_failed and mine.gold_empty is False:
            return ACTION_PICK_GOLD
        return None

    def _mark_hire_failed(self, why: str) -> None:
        档 = {ACTION_PICK_SILVER: "白银", ACTION_PICK_GOLD: "黄金"}.get(self._last_pick, "默认")
        self._hire_failed.add(档)
        self._hired = False
        self._compass_picked = False
        下一档 = "按游戏默认直接雇" if 档 != "默认" else "关掉弹框，这一轮不雇"
        logger.warning("雇佣：选「%s」那一档没雇上（%s），改为%s", 档, why, 下一档)

    def _give_up_hire(self, state: str, confidence: float) -> ActionIntent:
        if not self._hire_given_up:
            self._hire_given_up = True
            if self._no_compass:
                logger.warning("雇佣弹框：身上没有罗盘，关掉弹框，这一轮不雇")
            else:
                logger.warning(
                    "雇佣弹框：几档都试过仍没雇上（共点了 %s 下），关掉弹框，这一轮不雇——"
                    "收矿照常，下一轮再试", self._hire_clicks,
                )
        return self._make_intent(ACTION_CLOSE_HIRE_DIALOG, state, confidence)

    def _unknown_fallback(self, state: str, confidence: float) -> ActionIntent | None:
        """未知页连续四帧后点上边缘，两次成功后等宽限暂停，不取消排队任务。"""
        from wechat_helper.page_signatures import UNKNOWN_STATE

        if state != UNKNOWN_STATE:
            self._unknown_frames = 0
            return None
        if not self._edge_recovery.observe():
            return None
        logger.warning("日常页面连续未知，尝试点击上边缘空白处恢复（最多两次）")
        return self._make_intent(ACTION_UNKNOWN_EDGE_BLANK, state, confidence)

    def _branch_blank_point(self) -> str | None:
        """这一帧归哪条支线——据此选一个**量过的**空白落点。

        **先看上一个认得出的页面**：一轮里三条支线可能都排着队（`_*_pending` 同时
        为真），而人只可能站在其中一条上。实机 2026-10-06 卡在好友的矿场上，而当时
        这里只按 `_pending` 猜，好友喂养又根本不在名单里。

        只覆盖「有空白落点可用」的那几条；别的返回 None（照旧走未知页面宽限）。
        """
        空白 = _BRANCH_BLANK_POINTS.get(self._last_known_state)
        if 空白 is not None:
            return 空白
        if self._feed_pending and self._last_known_state == "MINE_HOME":
            # 矿上的事做完了、正要点「好友」去喂，中间卡在一个认不出的页面上。
            return _feed.ACTION_REWARD_BLANK
        return None

    def _give_up_branch(self) -> None:
        """保底点击用完了：把人眼下所在的那条支线放下，让下一个认得出的页面带他出去。

        **一律不记进当天**（三条 `give_up` 都是 `记当天=False`）：与「读不出就走人、
        但不记进当天」一字不差——记了的话一次卡壳就把今天剩下的次数整个丢掉，
        而下一轮重来一趟的代价只是白跑。
        """
        上一页 = self._last_known_state
        理由 = f"认不出页面，已尝试 {MAX_UNKNOWN_BLANKS} 次保底仍未恢复"
        if 上一页 in _feed.FEED_STATES or (self._feed_pending and 上一页 == "MINE_HOME"):
            self._feed_flow.give_up(理由)
            self._feed_pending = self._feed_flow.pending
            return
        if 上一页 in _hall.HALL_STATES:
            self._hall_flow.give_up(理由)
            self._hall_pending = self._hall_flow.pending
            return
        if 上一页 in _guild.GUILD_STATES:
            self._guild_flow.give_up(理由)
            self._guild_pending = self._guild_flow.pending

    def _reward_close_action(self) -> str:
        if self._reward_origin == "星球矿场":
            return _hall.ACTION_REWARD_BLANK
        if self._reward_origin == "好友喂养":
            return _feed.ACTION_REWARD_BLANK
        if self._reward_origin == "竞技场":
            return ACTION_CLOSE_ARENA_REWARD
        if self._reward_origin == "挂机奖励":
            return ACTION_CLOSE_IDLE_REWARD
        return ACTION_CLOSE_PURCHASE_REWARD

    # -------------------------------------------------------------- 领地页

    def _decide_main_city(
        self, state: str, confidence: float, badge: MineBadge
    ) -> ActionIntent | None:
        """一轮的顺序：竞技场 → 矿鼠之家 → 挂机奖励。

        **挂机奖励排最后**，因为只有它要离开领地页（黄金猪在首页）；排在中间的话
        回来还得再走一次来回。竞技场排最前是因为它和矿在同一页上，顺手先点。

        每一段的写法都是「还挂着就归它管」——`_*_pending` 没落下时，哪怕这一帧
        不产生动作（比如气泡还没画出来要多等两帧）也不许往下滑到下一段，否则
        程序会在同一轮里同时开两条支线。
        """
        if self._finished:
            # 走完那一轮之后落在主城，而气泡可能还没消（收矿动画、缓存）。
            # 没这道闸就会当场再进去一轮，无限循环。
            #
            # **只跑日常任务时回首页停着等**（使用者 2026-10-10 方案二）：领地页停久了画面不刷新，
            # 下一轮到点从首页再进领地页，页面是新画的。合作模式开着时不做——那边收工后要接着
            # 点「合作模式」入口，把人带去首页反而打断它。
            if self.park_when_finished and not self._parked:
                self._parked = True
                logger.info("这一轮做完了，回首页等着，到点再进领地页")
                return self._make_intent(ACTION_NAV_TERRITORY, state, confidence)
            return None

        if self._arena_pending or self._battle_pending:
            intent = self._decide_arena_entry(state, confidence)
            if intent is not None or self._arena_pending or self._battle_pending:
                return intent
        if self._mine_pending or self._feed_pending:
            intent = self._decide_mine_entry(state, confidence, badge)
            if intent is not None or self._mine_pending or self._feed_pending:
                return intent
        if self._hall_pending:
            # 玩法大厅与矿鼠之家同在领地页上，排在它后面、挂机奖励前面——
            # 挂机奖励要离开领地页，排中间的话回来还得再走一次来回。
            intent = self._decide_hall_entry(state, confidence)
            if intent is not None or self._hall_pending:
                return intent
        if self._idle_pending:
            intent = self._decide_idle_entry(state, confidence)
            if intent is not None or self._idle_pending:
                return intent
        if self._gear_pending:
            # 强化洗炼在**首页**（领地页底栏第 4 格写着「返回」，点它去首页），
            # 与挂机奖励同一条路，所以排在它后面、顺路。
            return self._make_intent(ACTION_NAV_TERRITORY, state, confidence)
        if self._guild_pending:
            # 工会在领地页底栏第 5 格，**排在最后**：它离开领地页最远，
            # 而前面那几样都在领地页上或首页上。
            if self._guild_actions >= MAX_GUILD_ENTRY_ATTEMPTS:
                logger.warning(
                    "公会入口点了 %s 次仍没进去，这一轮放弃工会任务", self._guild_actions
                )
                self._guild_flow.give_up("公会入口点不中")
                self._guild_pending = False
                self._finish_if_nothing_left()
            else:
                return self._make_intent(_guild.ACTION_ENTER_GUILD, state, confidence)

        self._finished = True
        return None

    def _decide_arena_entry(self, state: str, confidence: float) -> ActionIntent | None:
        if self._arena_actions >= MAX_ARENA_ACTIONS:
            logger.warning(
                "竞技场入口点了 %s 次仍没进去，这一轮放弃领竞技币——多半是那个"
                "坐标点不中（它点的是那座斗兽场，不是上面那块文字牌）",
                self._arena_actions,
            )
            self._give_up_arena()
            return None
        return self._make_intent(ACTION_ENTER_ARENA, state, confidence)

    def _decide_hall_entry(self, state: str, confidence: float) -> ActionIntent | None:
        """站在领地页，去点那座「玩法大厅」。

        点击预算与别处同一条理由：混进 `MAX_MINE_ACTIONS` 的话，入口点不中时会
        把收矿雇佣的额度一起吃光。
        """
        if self._hall_actions >= MAX_HALL_ENTRY_ATTEMPTS:
            logger.warning(
                "玩法大厅入口点了 %s 次仍没进去，这一轮放弃——多半是那个坐标点不中",
                self._hall_actions,
            )
            self._hall_pending = False
            self._finish_if_nothing_left()
            return None
        return self._make_intent(_hall.ACTION_OPEN_HALL, state, confidence)

    def _decide_idle_entry(self, state: str, confidence: float) -> ActionIntent | None:
        if self._idle_actions >= MAX_IDLE_ACTIONS:
            logger.warning(
                "挂机奖励那一趟点了 %s 下还没走完，这一轮放弃", self._idle_actions
            )
            self._give_up_idle()
            return None
        # 领地页底栏第 4 格，这时它写着「返回」，点了去首页。
        return self._make_intent(ACTION_NAV_TERRITORY, state, confidence)

    def _give_up_arena(self) -> None:
        """这一轮不再碰竞技场。**时刻照记**——不记的话下一轮立刻重来一遍，
        而失败的原因（坐标点不中）下一轮同样存在，等于每轮都白烧一份预算。"""
        if self._arena_pending:
            self._arena_pending = False
            self._arena_last_at = self._clock()
        if self._battle_pending:
            self._finish_battle()

    def _give_up_idle(self) -> None:
        self._idle_pending = False
        self._idle_last_at = self._clock()

    # -------------------------------------------------------------- 竞技场

    def _decide_arena_mode(self, state: str, confidence: float) -> ActionIntent:
        """「模式选择」框（竞技场版）：这一轮要领币就点左侧竞技场，否则关掉。

        **不看 `_finished`**：领完点返回键可能退回这个框，那时整轮可能已经做完了
        ——照样得把它关掉，否则绕道已经交回去、合作模式引擎却站在一个框上。
        """
        if (self._arena_pending or self._battle_pending) and self._arena_actions < MAX_ARENA_ACTIONS:
            return self._make_intent(ACTION_PICK_ARENA_MODE, state, confidence)
        return self._make_intent(ACTION_CLOSE_MODE_SELECT, state, confidence)

    def _decide_arena(
        self, state: str, confidence: float, arena: ArenaSnapshot | None = None
    ) -> ActionIntent | None:
        """竞技场页：领一下就走。

        **点过之后不回头看画面。** 这一小时还没攒出币时点下去什么都不会发生，
        而画面上那个数字每分钟都在变——拿它当「领没领过」的判据只会来回点。
        与「雇完就走、不回头看按钮」同一条。
        """
        if self._arena_pending and not self._arena_collected:
            if self._arena_actions < MAX_ARENA_ACTIONS:
                return self._make_intent(ACTION_CLAIM_ARENA_COIN, state, confidence)
            logger.warning("竞技场：领竞技币点击次数到上限，不再领")
            self._arena_collected = True
        if self._battle_pending:
            # 竞技币领完（或这一轮不领）再打。对战那几下有自己的账，不吃上面那份预算。
            intent = self._arena_flow.step(state, confidence, arena, self._flow_intent)
            if not self._arena_flow.finished:
                return intent
            self._finish_battle()
        if not self._arena_pending:
            # 这一轮不领也不打（关着，或间隔没到），却站在这一页上——多半是人手动点
            # 进来的，或者刚打完。**不能顺手点一下**：那一下是有后果的动作。
            return self._leave(state, confidence, "这一轮不领竞技币、也不打竞技场")
        return self._leave(state, confidence, "竞技场这一趟做完了，离开竞技场")

    def _decide_arena_battle_page(
        self, state: str, confidence: float, arena: ArenaSnapshot | None
    ) -> ActionIntent | None:
        """竞技场对战那几页。这一轮在打就交给对战流程；不在打（人手动点进来的、或这一轮
        已经打完）就按退法退出来。战斗与结算页一律交给流程——中途走人白输一局。"""
        if self._battle_pending or state in ("ARENA_BATTLE", "ARENA_VICTORY", "ARENA_DEFEAT_SPLASH", "ARENA_DEFEAT"):
            return self._arena_flow.step(state, confidence, arena, self._flow_intent)
        action = _arena.ESCAPE_ACTIONS.get(state)
        return None if action is None else self._make_intent(action, state, confidence)

    def _flow_intent(self, action: str, state: str, confidence: float, point=None) -> ActionIntent:
        if point is None:
            return self._make_intent(action, state, confidence)
        return ActionIntent(
            action=action, kind=ActionKind.CLICK_AT, state=state,
            state_version=self._state_version, confidence=confidence, point=point,
        )

    def _finish_battle(self) -> None:
        self._battle_pending = False
        self._battle_last_at = self._clock()
        logger.info(
            "竞技场这一轮打完了（%s 局），下一次要等 %s 分钟后",
            self._arena_flow.battles, self._arena_settings.interval_minutes,
        )

    # ------------------------------------------------------------ 挂机奖励

    def _decide_home(self, state: str, confidence: float) -> ActionIntent | None:
        """首页。要领挂机奖励就点黄金猪，否则原路走回领地页。

        **「走回去」这一支不能省。** 误落到首页是常态（点空了、动画中途），而
        合作模式的循环从领地页起步；停在首页的话绕道永远结束不了。
        """
        if self._finished:
            return None
        if self._idle_pending:
            if self._idle_actions >= MAX_IDLE_ACTIONS:
                logger.warning(
                    "挂机奖励那一趟点了 %s 下还没走完，这一轮放弃", self._idle_actions
                )
                self._give_up_idle()
            else:
                return self._make_intent(ACTION_ENTER_IDLE_REWARD, state, confidence)
        if self._gear_pending:
            # 强化洗炼也在首页进去（底栏第 3 格「国王」）。排在挂机奖励后面：
            # 那一样点两下就完，而这一样要走到国王视图里面去。
            if self._gear_actions >= MAX_GEAR_ENTRY_ATTEMPTS:
                logger.warning(
                    "国王图标点了 %s 次仍没进去，这一轮放弃强化洗炼", self._gear_actions
                )
                self._gear_pending = False
                self._finish_if_nothing_left()
            else:
                return self._make_intent(_gear.ACTION_ENTER_KING, state, confidence)
        # 底栏第 4 格，这时它写着「领地」。
        return self._make_intent(ACTION_NAV_TERRITORY, state, confidence)

    def _decide_idle_reward(self, state: str, confidence: float) -> ActionIntent | None:
        """「挂机奖励」弹框：领一下，然后关掉。

        **不看那颗按钮是金是灰。** 没攒出东西时它是灰的，点下去什么都不会发生；
        多认一样东西就多一处会坏，而这里认错的收益是零。
        """
        if not self._idle_pending or self._idle_actions >= MAX_IDLE_ACTIONS:
            return self._make_intent(ACTION_CLOSE_IDLE_REWARD, state, confidence)
        if not self._idle_claimed:
            return self._make_intent(ACTION_CLAIM_IDLE_REWARD, state, confidence)
        return self._make_intent(ACTION_CLOSE_IDLE_REWARD, state, confidence)

    # ------------------------------------------------------------ 矿鼠之家

    def _decide_mine_entry(
        self, state: str, confidence: float, badge: MineBadge
    ) -> ActionIntent | None:
        if self._feed_pending:
            # **喂养不看气泡**：气泡说的是「自己的矿收没收」，而喂养去的是别人的矿。
            # 走这条时连 `MISSING_BADGE_FRAMES` 那三帧都不等——没有什么可等的。
            if self._enter_attempts >= MAX_ENTER_ATTEMPTS:
                logger.warning(
                    "矿鼠之家入口点了 %s 次仍没进去，这一轮放弃（好友喂养也一起放弃）",
                    self._enter_attempts,
                )
                self._mine_pending = False
                self._feed_pending = False
                return None
            return self._make_intent(ACTION_ENTER_MINE, state, confidence)

        # **气泡重新当依据（使用者 2026-12-19）**：领地页上矿鼠之家图标自带气泡（矿石＝有矿可收、
        # 罗盘＝有空坑），没气泡就没事做，不必每次绕道都进去白跑一趟（实机 2026-12-19 就是
        # 每轮都进、每轮都空手出来）。2.10.14 当初不看气泡，是因为人一直停在领地页、气泡不刷新；
        # 现在只跑日常时收工会回首页停靠、下一轮重新进领地页，合作模式的绕道也是刚从待机页退回
        # 来的新画面，那个前提已经不在了。
        # **例外：开机那一趟不看气泡**（`force_mine_visit`），启动后至少进去看一眼。
        if (
            badge is MineBadge.NONE
            and not self.force_mine_visit
            and not self._enter_attempts
        ):
            # **别拿一帧下结论**：刚落到主城那一帧气泡可能还没画出来。
            self._missing_badge_frames += 1
            if self._missing_badge_frames < MISSING_BADGE_FRAMES:
                return None
            self._mine_pending = False
            logger.info("领地页连着 %s 帧没看见矿鼠之家的气泡，这一轮不进矿区", self._missing_badge_frames)
            self._finish_if_nothing_left()
            return None
        self._missing_badge_frames = 0
        if self._enter_attempts >= MAX_ENTER_ATTEMPTS:
            # 入口点了几次都没进去。**必须收手**：主城这一支没有别的上限，
            # 不收手的话绕道永远结束不了，副本一局也打不成。
            logger.warning(
                "矿鼠之家入口点了 %s 次仍没进去，这一轮放弃——多半是那个坐标点不中",
                self._enter_attempts,
            )
            self._mine_pending = False
            return None
        return self._make_intent(ACTION_ENTER_MINE, state, confidence)

    def _decide_mine_detail(self, state: str, confidence: float) -> ActionIntent | None:
        """「挖矿详情」框：点顶部空白处关掉；点不掉就换右上红叉；都不行就暂停。

        这个框是电脑卡了、点歪了才会弹出来的，**不是任何流程要去的地方**，所以不记进任何
        预算，也不能在这里干别的。点了几下仍在，说明坐标不对或者游戏改版——暂停并说明，
        比一直点要好（每一下都可能点在别的东西上）。
        """
        if self._detail_closes >= MAX_DETAIL_CLOSES:
            logger.warning("「挖矿详情」框点了 %s 下关不掉，暂停（空白处与红叉坐标可能要重新量）", self._detail_closes)
            if self._controller is not None:
                self._controller.pause("pause_unknown_state")
            return None
        name = (
            ACTION_CLOSE_MINE_DETAIL
            if self._detail_closes < MAX_DETAIL_CLOSES // 2
            else ACTION_CLOSE_MINE_DETAIL_CROSS
        )
        if not self._detail_closes:
            logger.warning("误点开了「挖矿详情」框（多半是电脑卡了点歪了），点顶部空白处关掉")
        return self._make_intent(name, state, confidence)

    def _decide_no_compass(self, state: str, confidence: float) -> ActionIntent | None:
        """「获取途径」框：身上一个罗盘都没有，`一键雇佣` 点出来的就是它。

        这个框**没有关闭按钮**（只有两行「前往」，去公会商店或深海讨伐），
        所以走的是这一页上确实存在的左下返回箭头——与矿区别处「认不出就出去」
        同一条：出去的代价是少收一轮矿，卡在这里的代价是整条挂机断掉
        （实机 2026-08-13 19:27、08-14 14:03、08-15 22:01 各断过一次）。

        **顺手记下「没有罗盘」**，否则下一轮走到同一步会再点一次一键雇佣、
        再弹一次这个框，每一轮都白烧一趟。

        **例外：刚才是我们自己选了某一档（白银／黄金）才点的一键雇佣。** 那只说明那一档
        用完了，不代表一个罗盘都没有——标成「没有罗盘」会把整次运行的雇佣都停掉。这时
        只记「这一档不通」，退出这个框之后按梯子换下一档（客户 2026-10-13，白银用完）。
        """
        if self._hired and self._last_pick is not None:
            self._mark_hire_failed("弹出了「获取途径」")
            self._retry_hire = True
            return self._make_intent(ACTION_BACK_ARROW, state, confidence)
        if not self._no_compass:
            self._no_compass = True
            logger.warning(
                "身上一个罗盘都没有（「一键雇佣」弹出了「获取途径」），"
                "本次启动期间不再点一键雇佣——兑换商店买到黄金罗盘后会自动恢复"
            )
        return self._leave(state, confidence, "没有罗盘，雇不了")

    def _leave_mine(self, state: str, confidence: float, reason: str) -> ActionIntent:
        """矿上的事做完了——**先去喂好友，喂完再走**。

        喂养是这一趟的最后一段：它要用底部那颗「好友」按钮，而那颗按钮在自己的矿区
        与好友的矿场上是同一颗。排在收矿雇佣后面是因为那两样有气泡当依据、做得更快，
        而喂养最多要点二十来下。
        """
        if self._feed_pending and self._feed_flow.pending:
            return self._make_intent(_feed.ACTION_OPEN_FRIEND_LIST, state, confidence)
        self._feed_pending = False
        return self._leave(state, confidence, reason)

    def _decide_mine_home(
        self, state: str, confidence: float, mine: MineSnapshot | None
    ) -> ActionIntent | None:
        if self._clock() < self._mine_settle_until:
            # 刚点进矿区：动画还在加载，现在读底部那颗按钮会读不出来。等够再看。
            return None
        if self._shop_due():
            # **先买后雇**：罗盘正是「一键雇佣」要消耗的东西，买完再雇才用得上。
            # 反过来的话这一轮买的罗盘要等下一轮才派上用场。
            return self._make_intent(ACTION_OPEN_MINE_SHOP, state, confidence)
        if self._hired:
            # 雇完就走。动画期间按钮还停在「一键雇佣」，回头看一眼就会再点一次。
            return self._leave_mine(state, confidence, "雇佣已完成")
        if self._actions_taken >= MAX_MINE_ACTIONS:
            logger.warning(
                "矿区连点 %s 下仍没走完这一轮，强制收工——多半是罗盘用光了，"
                "「一键雇佣」点了不会有任何反应",
                MAX_MINE_ACTIONS,
            )
            return self._leave_mine(state, confidence, "点击次数到上限")
        if mine is None:
            return self._leave_mine(state, confidence, "这一帧读不出矿区内容")

        action = next_mine_action(mine)
        if action is MineAction.LEAVE:
            return self._leave_mine(state, confidence, "底部没有可点的按钮，没事可做")
        if action is MineAction.HIRE and self._hire_given_up:
            return self._leave_mine(state, confidence, "雇佣几档都试过没雇上，这一轮不雇")
        if action is MineAction.HIRE and self._no_compass:
            # **只挡雇佣这一下，矿该收还是要收**——按钮是同一颗、轮流显示两张脸，
            # 挡整页的话连带把收矿也停了。
            return self._leave_mine(state, confidence, "没有罗盘，这一轮不雇佣")

        name = ACTION_COLLECT_ORE if action is MineAction.COLLECT else ACTION_OPEN_HIRE
        return replace(
            self._make_intent(name, state, confidence),
            kind=ActionKind.CLICK_AT,
            point=mine.button_point,
        )

    # -------------------------------------------------- 兑换黄金罗盘（支线）

    def _shop_due(self) -> bool:
        """这一轮还该不该去买罗盘。

        只看「还没去过」与「点击预算」，**不在这里判断买不买得起**——那要读钻石，
        而钻石只在商店那两页的顶栏读得到。跑一趟空的代价是四次点击，判错的代价
        是永远不去买。
        """
        if self._shop_visited or self._shop_actions >= MAX_SHOP_ACTIONS:
            return False
        settings = self._settings.mine
        if not settings.auto_buy_compass or settings.daily_buy_quantity <= 0:
            return False
        return self._compass_bought() < settings.daily_buy_quantity

    def _compass_bought(self) -> int:
        if self._compass_progress is None:
            return 0
        return self._compass_progress.completed

    def _decide_exchange_shop(
        self, state: str, confidence: float, shop: ShopSnapshot | None
    ) -> ActionIntent | None:
        """兑换商店：要买就点「黄金罗盘」那张卡，不买就退出去。

        这一页读得到钻石数但读不到价格（价格在下一页那颗按钮上），所以这里只做
        「配额还有没有」这层判断，真正的钻石核对留到购买弹框——那里两个数都有。

        **「这一轮不买」的决定，这一页也得认。** `_shop_visited` 原先只挂在
        `_shop_due()` 上，管的是「从矿区页进不进商店」；人已经站在商店里的时候
        它不起作用，于是实机上死循环了：点卡片 → 购买弹框里发现买满了 → 点红叉，
        而**红叉只关掉购买弹框、人落回商店这一页** → 又点卡片，两行日志来回刷。
        """
        if self._shop_visited:
            return self._close_shop(state, confidence, "这一轮已经决定不买了", shop)
        decision = compass_purchase(
            settings=self._settings.mine,
            already_bought=self._compass_bought(),
            diamonds=shop.diamonds if shop else None,
            # 价格这一页读不到。给 0 让它跳过价格那一支：这一页只判配额与开关，
            # 钻石不够的情况下一页会拦住，不会真的买下去。
            unit_price=0 if shop and shop.diamonds is not None else None,
        )
        if not decision.should_buy or shop is None or shop.compass_card_point is None:
            return self._close_shop(state, confidence, decision.reason, shop)
        return replace(
            self._make_intent(ACTION_PICK_GOLD_COMPASS, state, confidence),
            kind=ActionKind.CLICK_AT,
            point=shop.compass_card_point,
        )

    def _decide_item_purchase(
        self, state: str, confidence: float, shop: ShopSnapshot | None
    ) -> ActionIntent | None:
        """道具购买弹框：钻石与价格都在这一页，真正的判断在这里做。

        「今天已经买了几个」**优先用游戏自己那行「今日可购买 N/M」**——它跨重启、
        也算上手动买的那几次，而本地计数文件只知道本程序买过几个。读不出时才退回
        本地计数（字形覆盖还不全，见 `MineQuotaReader`）。
        """
        already = shop.bought_today if shop and shop.bought_today is not None else None
        if already is not None and already != self._compass_bought():
            logger.info(
                "今日已兑换罗盘：游戏里记的是 %s 个，本地计数是 %s 个——按游戏的算",
                already,
                self._compass_bought(),
            )
            # **顺手把本地计数补齐。** 不补的话每一轮都要白跑一趟：`_shop_due()`
            # 看的是本地计数，于是每轮都进商店、点卡片、发现买满、再退出来。
            # 只往上补——游戏那个数跨重启、也算上手动买的那几次，比本地的全。
            # 用**有界**的 for 而不是 while：那个数是 `M − N` 读出来的，读错一位
            # 就可能是几十，而每补一次都要写一次文件。
            if self._compass_progress is not None:
                for _ in range(max(0, already - self._compass_bought())):
                    self._compass_progress.record_completed()
        decision = compass_purchase(
            settings=self._settings.mine,
            already_bought=already if already is not None else self._compass_bought(),
            diamonds=shop.diamonds if shop else None,
            unit_price=shop.unit_price if shop else None,
        )
        if not decision.should_buy or shop is None or shop.buy_point is None:
            return self._close_shop(state, confidence, decision.reason, shop)
        logger.info("兑换黄金罗盘：%s", decision.reason)
        return replace(
            self._make_intent(ACTION_BUY_GOLD_COMPASS, state, confidence),
            kind=ActionKind.CLICK_AT,
            point=shop.buy_point,
        )

    def _close_shop(
        self, state: str, confidence: float, reason: str, shop: ShopSnapshot | None
    ) -> ActionIntent | None:
        """退出商店，并把「这一轮不再来」记上。

        理由一定要打出来：**不买是最常见的结果**（配额满了、钻石不够），静默退出
        会让人以为这个开关根本没生效——那正是本项目一直在防的失效模式。
        """
        if not self._shop_visited:
            logger.info("这一轮不买黄金罗盘：%s", reason)
        self._shop_visited = True
        if shop is None or shop.close_point is None:
            # 连红叉都没量出来：这一帧什么都不点。下一帧还会再来，实在不行由
            # 未知页面宽限逻辑接住——**在弹框上乱点比不点危险得多**，点空会
            # 关掉弹框，也可能落在别的按钮上。
            return None
        return replace(
            self._make_intent(ACTION_CLOSE_MINE_SHOP, state, confidence),
            kind=ActionKind.CLICK_AT,
            point=shop.close_point,
        )

    def _leave(self, state: str, confidence: float, reason: str) -> ActionIntent:
        return replace(
            self._make_intent(ACTION_BACK_ARROW, state, confidence), reason=reason
        )

    def _make_intent(self, action: str, state: str, confidence: float) -> ActionIntent:
        return ActionIntent(
            action=action,
            kind=ActionKind.CLICK,
            state=state,
            state_version=self._state_version,
            confidence=confidence,
        )

    # ------------------------------------------------------------------ 回填

    def notify_result(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        """回填执行结果。**状态变更跟随执行结果，不跟随意图产生。**

        这是 `c5a9ccc` 那次修复留下的规矩：意图产生就置位等于假定动作必然成功，
        而门控拒绝（窗口失焦、冷却未到）时那次点击根本没发出去。这里若照意图计数，
        窗口失焦几秒就能把 `MAX_MINE_ACTIONS` 耗光，然后什么都没做就走人。

        **但「永久拒绝」是另一回事，见 `_PERMANENT_REJECTIONS`。**
        """
        if intent.action in (ACTION_CLOSE_MINE_DETAIL, ACTION_CLOSE_MINE_DETAIL_CROSS):
            if outcome in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
                self._detail_closes += 1
            return
        if intent.action == ACTION_UNKNOWN_EDGE_BLANK:
            self._edge_recovery.notify(outcome)
            return
        if intent.action in _GUILD_ACTIONS or intent.state in _guild.GUILD_STATES or (
            intent.action == _guild.ACTION_ENTER_GUILD
        ):
            if intent.action == _guild.ACTION_ENTER_GUILD and outcome in (
                ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN
            ):
                self._guild_actions += 1
                return
            self._guild_flow.notify(intent, outcome)
            if not self._guild_flow.pending:
                self._guild_pending = False
                if self._guild_flow.finished:
                    self._finish_if_nothing_left()
            return
        if intent.action in _GEAR_ACTIONS or intent.state in _gear.GEAR_STATES or (
            intent.action == _gear.ACTION_ENTER_KING
        ):
            if intent.action == _gear.ACTION_ENTER_KING and outcome in (
                ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN
            ):
                self._gear_actions += 1
                return
            self._gear_flow.notify(intent, outcome)
            if not self._gear_flow.pending:
                self._gear_pending = False
                if self._gear_flow.finished:
                    self._finish_if_nothing_left()
            return
        if intent.action in _HALL_ACTIONS or intent.state in _hall.HALL_STATES or (
            intent.state == "MINE_PURCHASE_REWARD" and self._reward_origin == "星球矿场"
        ):
            self._hall_flow.notify(intent, outcome)
            if outcome in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
                if intent.action == _hall.ACTION_PLANET_SWEEP_CONFIRM:
                    self._reward_origin = "星球矿场"
                elif intent.action in (_hall.ACTION_REWARD_BLANK, _hall.ACTION_CLOSE_HALL):
                    self._reward_origin = ""
            if not self._hall_flow.pending:
                self._hall_pending = False
                if self._hall_flow.finished:
                    self._finish_if_nothing_left()
            return
        if intent.action in _FEED_ACTIONS or intent.state in _feed.FEED_STATES or (
            intent.state == "MINE_PURCHASE_REWARD" and self._reward_origin == "好友喂养"
        ):
            # 好友喂养那几下：交给喂养流程记账，**不碰矿区那份预算与标记**——
            # 底部那颗「好友」按钮在自己的矿区与好友的矿场上是同一颗，按旧逻辑
            # 会把矿区那一趟记成做完（与竞技场那条一字不差）。
            self._feed_flow.notify(intent, outcome)
            if outcome in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
                if intent.action == _feed.ACTION_FEED_ALL:
                    self._reward_origin = "好友喂养"
                elif intent.action in (_feed.ACTION_REWARD_BLANK, _feed.ACTION_GO_HOME):
                    self._reward_origin = ""
            if not self._feed_flow.pending:
                self._feed_pending = False
            return
        if intent.action in _ARENA_FLOW_ACTIONS or intent.state in _arena.ARENA_BATTLE_STATES or (
            intent.state == "MINE_PURCHASE_REWARD" and self._reward_origin == "竞技场对战"
        ):
            # 竞技场对战那几下：交给对战流程记账，**不碰日常任务的任何预算与标记**——
            # 选对手页那颗返回箭头与矿区那颗同名，按旧逻辑会把矿区那一趟记成做完。
            if outcome in _PERMANENT_REJECTIONS:
                logger.warning("竞技场动作「%s」没有登记坐标，这一轮不打了", intent.action)
                self._arena_flow.finished = True
                return
            self._arena_flow.notify(intent, outcome)
            if outcome in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
                if intent.action in (*_arena.ACTION_CLAIM_TICKET, _arena.ACTION_BUY_CONFIRM):
                    self._reward_origin = "竞技场对战"
                elif intent.action == _arena.ACTION_REWARD_BLANK:
                    self._reward_origin = ""
            return
        if outcome in _PERMANENT_REJECTIONS:
            logger.warning(
                "动作「%s」没有登记坐标，这一下永远发不出去——计进预算，"
                "到上限就收工（该补 `runner.build` 那份可点击动作清单）",
                intent.action,
            )
            # **只吃预算，不做任何副作用。** 那一下根本没发出去，把它记成
            # 「买到了」「雇上了」比一直重试还糟。
            self._charge_budget(intent)
            return
        if outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return

        self._charge_budget(intent)
        budget = self._budget_key(intent)
        if budget == "shop":
            if intent.action == ACTION_BUY_GOLD_COMPASS:
                if self._no_compass:
                    # 买到了就不再是「一个都没有」。不解除的话会出现「照买不误、
                    # 就是不雇」——钻石花了、矿鼠没雇上，而那正是买罗盘的目的。
                    self._no_compass = False
                    logger.info("买到黄金罗盘，恢复一键雇佣")
                if self._compass_progress:
                    self._compass_progress.record_completed()
                    logger.info(
                        "已兑换黄金罗盘：今天第 %s 个（上限 %s）",
                        self._compass_bought(),
                        self._settings.mine.daily_buy_quantity,
                    )
            elif intent.action == ACTION_CLOSE_MINE_SHOP:
                self._shop_visited = True
            return
        if budget == "arena":
            self._settle_arena(intent)
            return
        if budget == "idle":
            self._settle_idle(intent)
            return
        if intent.action == _hall.ACTION_OPEN_HALL:
            self._hall_actions += 1
            return
        if intent.action == ACTION_ENTER_MINE:
            self._enter_attempts += 1
            self._mine_settle_until = self._clock() + MINE_ENTER_SETTLE_SECONDS
        if intent.action in (ACTION_PICK_SILVER, ACTION_PICK_GOLD, ACTION_CONFIRM_HIRE):
            self._hire_clicks += 1
        if intent.action == ACTION_CONFIRM_HIRE:
            self._hired = True
            self._hire_confirmed_at = self._clock()
        elif intent.action == ACTION_BACK_ARROW and intent.state == "MINE_NO_COMPASS" and self._retry_hire:
            # 换档时从「获取途径」退出来，矿区这一趟还没完——接着按梯子雇。
            self._retry_hire = False
        elif intent.action == ACTION_BACK_ARROW:
            # 矿区那一趟走完了。**这不等于整轮做完**——后面可能还有挂机奖励，
            # 而这一轮做不做在 `reset_round` 那一刻就定下来了。
            self._mine_pending = False
            self._finish_if_nothing_left()

    def _finish_if_nothing_left(self) -> None:
        """三样都不挂着了就当场收工。

        `_decide_main_city` 走到底也会置位，这里**再置一次**是为了不多等一帧：
        绕道结束得越早，回去打副本就越早。而「一帧」在这里不是小事——那一帧要
        等页面认成 MAIN_CITY，万一返回箭头落到了别的页面，就要多绕一圈自愈。
        """
        # **后面还排着队的支线也要算**（玩法大厅、好友喂养、强化洗炼、公会）：原先只看前四样，
        # 挂机奖励做完、从首页回领地页那一下就把整轮收了，公会永远轮不到，而公会自己的计时器
        # 一直「到点」——于是每次回到合作待机页立刻又绕道，合作模式一局都打不成（实机 2026-12-19）。
        if not (self._arena_pending or self._battle_pending or self._mine_pending or self._idle_pending
                or self._feed_pending or self._hall_pending or self._gear_pending or self._guild_pending):
            self._finished = True

    def _settle_arena(self, intent: ActionIntent) -> None:
        if intent.action == ACTION_CLAIM_ARENA_COIN:
            # 点了就算领过，不回头看画面。见 `_decide_arena`。
            self._arena_collected = True
            self._reward_origin = "竞技场"
        elif intent.action == ACTION_CLOSE_ARENA_REWARD:
            self._reward_origin = ""
        elif intent.action == ACTION_BACK_ARROW:
            self._arena_pending = False
            self._arena_last_at = self._clock()
            logger.info("竞技币这一趟做完了，下一次要等 %s 分钟后",
                        self._claims.interval_minutes)
            self._finish_if_nothing_left()

    def _settle_idle(self, intent: ActionIntent) -> None:
        if intent.action == ACTION_CLAIM_IDLE_REWARD:
            self._idle_claimed = True
            self._reward_origin = "挂机奖励"
        elif intent.action == ACTION_CLOSE_IDLE_REWARD:
            # **同一个落点管两件事**，靠这一帧站在哪一页分辨：站在挂机奖励弹框上
            # 就是把它关掉（这一趟到此为止），站在「恭喜获得」上只是关掉那个框。
            if intent.state == "IDLE_REWARD":
                self._idle_pending = False
                self._idle_last_at = self._clock()
                logger.info(
                    "挂机奖励这一趟做完了，下一次要等 %s 分钟后",
                    self._claims.interval_minutes,
                )
            else:
                self._reward_origin = ""
        elif intent.action == ACTION_NAV_TERRITORY and intent.state == "HOME":
            # 从首页走回领地页，这一趟到此为止。**从领地页点它是相反方向**
            # （去首页领奖），那一下当然不能算做完，所以这里要看 `intent.state`。
            self._finish_if_nothing_left()

    def _budget_key(self, intent: ActionIntent) -> str:
        """这一下算在哪份预算上。

        **左下返回箭头与「领地按钮」都是共用的**，光看动作名分不出来：前者在矿区
        与竞技场各有一颗，后者在领地页与首页各写着一个字。所以共用的那几个按
        **这一帧站在哪一页**归类——页面才是权威。
        """
        if intent.action in _SHOP_ACTIONS:
            return "shop"
        if intent.action in _ARENA_ACTIONS or intent.state in (
            "ARENA",
            "MODE_SELECT_ARENA",
        ):
            return "arena"
        if intent.action in _IDLE_ACTIONS or intent.state in ("HOME", "IDLE_REWARD"):
            return "idle"
        return "mine"

    def _charge_budget(self, intent: ActionIntent) -> None:
        key = self._budget_key(intent)
        if key == "shop":
            self._shop_actions += 1
        elif key == "arena":
            self._arena_actions += 1
        elif key == "idle":
            self._idle_actions += 1
        else:
            self._actions_taken += 1


class _NoCounter:
    """没接买票计数时的占位：一张都没买过，记了也不落盘。"""

    completed = 0

    def record_completed(self) -> None:
        self.completed += 1


#: 认不出页面时，各条支线各用哪一个**量过的**空白落点（见 `UNKNOWN_BLANK_FRAMES`）。
#: 按**上一个认得出的页面**查表——那比「这一轮还要做哪几样」准，理由见
#: `_branch_blank_point`。三个落点都是按截图挑的，各自避开了那条支线上所有的按钮。
_BRANCH_BLANK_POINTS = {
    **{s: _feed.ACTION_REWARD_BLANK for s in _feed.FEED_STATES},
    **{s: _hall.ACTION_RELIC_REWARD_BLANK for s in _hall.HALL_STATES},
    **{s: _guild.blank_action(s) for s in _guild.GUILD_STATES},
}

#: 竞技场对战流程产生的动作（按动作名转交）。返回箭头不在里面——它按**页面**转交。
#: 好友喂养那一趟的动作名。**「矿区好友按钮」也在里面**：它在自己的矿区上按下去
#: 是进场，而那一帧的页面是 `MINE_HOME`——光看页面分不出来，所以按动作名认。
_FEED_ACTIONS = frozenset(
    {
        _feed.ACTION_OPEN_FRIEND_LIST,
        _feed.ACTION_FEED_ALL,
        _feed.ACTION_REWARD_BLANK,
        _feed.ACTION_LEAVE_LIST,
        _feed.ACTION_GO_HOME,
        *_feed.ACTION_FEED_ROWS,
    }
)

#: 玩法大厅那一趟的动作名。「玩法大厅入口」也在里面：它按下去那一帧的页面是
#: `MAIN_CITY`，光看页面分不出来。
_HALL_ACTIONS = frozenset(
    {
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
    }
)

#: 强化洗炼那一趟的动作名。**「左下返回箭头」不在里面**——它在矿区、竞技场、
#: 强化页上各有一颗，按动作名认会把矿区那一趟记成做完；那一下按页面归类
#: （`intent.state in _gear.GEAR_STATES`）。
_GEAR_ACTIONS = frozenset(
    {
        _gear.ACTION_OPEN_ENHANCE,
        _gear.ACTION_ENHANCE,
        _gear.ACTION_OPEN_REFORGE,
        _gear.ACTION_REFORGE,
        _gear.ACTION_CONFIRM_HIT,
        _gear.ACTION_CANCEL_HIT,
    }
)

#: 工会那一趟的动作名。**「领地按钮」不在里面**——那是公会页面与首页共用的一颗，
#: 按动作名认会把挂机奖励那一趟记成做完；那一下按页面归类。
_GUILD_ACTIONS = frozenset(
    {
        _guild.ACTION_OPEN_TASKS,
        _guild.ACTION_OPEN_DONATE,
        _guild.ACTION_OPEN_BARGAIN,
        _guild.ACTION_CLOSE_TASKS,
        _guild.ACTION_DONATE_FREE,
        _guild.ACTION_DONATE_GEM,
        _guild.ACTION_CLOSE_DONATE,
        _guild.ACTION_BARGAIN,
        _guild.ACTION_BARGAIN_BACK,
        _guild.ACTION_REWARD_BLANK,
        *_guild.ACTION_CLAIM_ROWS,
        *_guild.ACTION_CLAIM_CHESTS,
        *_guild.MAZE_ACTIONS,
    }
)

_ARENA_FLOW_ACTIONS = frozenset({
    _arena.ACTION_OPEN_TICKETS, *_arena.ACTION_CLAIM_TICKET, _arena.ACTION_BUY_TICKET,
    _arena.ACTION_CLOSE_TICKETS, _arena.ACTION_BUY_CONFIRM, _arena.ACTION_BUY_CANCEL,
    _arena.ACTION_REWARD_BLANK, _arena.ACTION_START_MATCH, _arena.ACTION_REFRESH,
    *_arena.ACTION_QUICK, *_arena.ACTION_OPPONENT.values(), _arena.ACTION_QUICK_CONFIRM,
    _arena.ACTION_CONFIRM_FIGHT, _arena.ACTION_CONFIRM_CANCEL, _arena.ACTION_SUMMON,
    _arena.ACTION_UPGRADE, _arena.ACTION_VICTORY_RETURN, _arena.ACTION_VICTORY_RETURN_FALLBACK,
    _arena.ACTION_DEFEAT_BLANK,
})

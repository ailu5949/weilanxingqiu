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
from dataclasses import replace

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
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

#: 主城里「矿鼠之家」那个入口。
ACTION_ENTER_MINE = "矿鼠之家入口"
#: 矿区底部那颗按钮显示「一键收矿」时点它。坐标由视觉层现场给（`CLICK_AT`）——
#: 按钮本身位置固定，但走同一条路是为了让「点的就是刚认出来的那颗」不言自明。
ACTION_COLLECT_ORE = "一键收矿"
#: 同一颗按钮显示「一键雇佣」时点它。**这一下只是把弹框打开。**
ACTION_OPEN_HIRE = "一键雇佣"
#: 弹框里那颗大按钮——真正执行雇佣的是它。
ACTION_CONFIRM_HIRE = "弹框一键雇佣"
#: 左下角那个返回箭头。
#:
#: **合作模式待机页、组队大厅、矿区页三处的它在完全相同的相对位置**（实测三张截图
#: 裁同一块区域，箭头都在），所以只登记一个动作名、一处坐标。分成「矿区返回」
#: 「合作页返回」两个动作的话，坐标就有了两处来源——而它们指的是同一个像素。
#:
#: 用途因此有两种：矿区里点它回领地页（主城）；绕道出发时在合作模式那几页点它，
#: 一层层退到主城。退几层不预设，落到哪一页由状态机接着判。
ACTION_BACK_ARROW = "左下返回箭头"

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

#: 主城上连着看不见气泡多少帧，才认定「没矿可做」。
#:
#: **一帧不算数。** 刚点完返回箭头落到主城的那一帧页面还在过渡，气泡往往还没画
#: 出来；拿那一帧下结论，整轮日常当场跳过，而下一次要等满一个检查间隔（默认 30
#: 分钟）。实机上就这么发生过：矿里明明有 1891 个晶体等着收，日志却只说「这一趟
#: 做完了」。
#:
#: 代价不对称，所以宁可多等：多等两帧不过两秒，少等一帧就白跳过一整轮。
MISSING_BADGE_FRAMES = 3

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
        "MINE_EXCHANGE_SHOP",
        "MINE_ITEM_PURCHASE",
        "MINE_PURCHASE_REWARD",
    }
)


class DailyTaskEngine:
    """跑一轮矿鼠之家。一轮结束后 `finished` 置位，由调用方决定何时开下一轮。"""

    def __init__(
        self,
        *,
        controller,
        settings,
        min_confidence: float = 0.88,
        compass_progress=None,
    ) -> None:
        self._controller = controller
        self._settings = settings
        self._min_confidence = min_confidence
        #: 当日已兑换的黄金罗盘个数（鸭子类型，同 `daily_progress.DailyProgress`：
        #: 只要求 `completed` 与 `record_completed()`）。为 None 时视作一个都没买，
        #: 于是配额永远不满——**所以装配层必须接上它**，否则每天会买满配额之后
        #: 第二天…也买满，但同一天内重启程序会重新买一轮。
        self._compass_progress = compass_progress
        self._state = ""
        self._state_version = 0
        self.reset_round()

    # ------------------------------------------------------------------ 状态

    def reset_round(self) -> None:
        """开一轮新的。调用方在决定「该去看一眼了」时调它。"""
        self._finished = False
        self._hired = False
        self._actions_taken = 0
        #: 主城上连着几帧没看见气泡。见 `MISSING_BADGE_FRAMES`。
        self._missing_badge_frames = 0
        #: 这一轮点过几次矿鼠之家入口。见 `MAX_ENTER_ATTEMPTS`。
        self._enter_attempts = 0
        #: 这一轮去过商店没有。**去过就不再去**，哪怕配额还没买满——买不起时
        #: 每一轮都白跑一趟没有意义，等下一轮（钻石可能涨了）再说。
        self._shop_visited = False
        self._shop_actions = 0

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
    ) -> ActionIntent | None:
        if state != self._state:
            self._state = state
            self._state_version += 1

        if state not in DAILY_STATES:
            return None
        if confidence < self._min_confidence:
            # **不暂停**，只是这一帧不动。矿区是可选日常，为它停掉整条挂机不划算。
            return None

        if state == "MAIN_CITY":
            return self._decide_main_city(state, confidence, badge)
        if state == "MINE_HIRE_DIALOG":
            return self._make_intent(ACTION_CONFIRM_HIRE, state, confidence)
        if state == "MINE_EXCHANGE_SHOP":
            return self._decide_exchange_shop(state, confidence, shop)
        if state == "MINE_ITEM_PURCHASE":
            return self._decide_item_purchase(state, confidence, shop)
        if state == "MINE_PURCHASE_REWARD":
            # 弹框自己写着「点击空白处关闭」。**不等它自己消失**：它停留约 2.5~3
            # 秒，与未知页面的宽限同一量级，靠运气躲超时的东西迟早会输。
            return self._make_intent(ACTION_CLOSE_PURCHASE_REWARD, state, confidence)
        return self._decide_mine_home(state, confidence, mine)

    def _decide_main_city(
        self, state: str, confidence: float, badge: MineBadge
    ) -> ActionIntent | None:
        if self._finished:
            # 走完那一轮之后落在主城，而气泡可能还没消（收矿动画、缓存）。
            # 没这道闸就会当场再进去一轮，无限循环。
            return None
        if not self._settings.mine.auto_mine:
            # 配置说了不采矿。这是**配置**决定的，与看不看得见气泡无关，一帧就够。
            self._finished = True
            return None

        if not should_visit_mine(badge=badge, auto_mine=True):
            # **别拿一帧下结论。** 刚落到主城的那一帧页面还在过渡，气泡常常还没画
            # 出来；就此收工的话整轮日常白跳过，而下一次要等满一个检查间隔。
            self._missing_badge_frames += 1
            if self._missing_badge_frames < MISSING_BADGE_FRAMES:
                return None
            self._finished = True
            # 说出来，而且要说对是哪一种。这两种情况要采取的行动完全相反：
            # 一个要补气泡模板，另一个要改点击坐标。
            if self._enter_attempts:
                logger.warning(
                    "点了 %s 次矿鼠之家入口，人还站在主城——多半是那个坐标点不中"
                    "（气泡上一帧还认得出来，所以不是没矿可做）",
                    self._enter_attempts,
                )
            else:
                logger.info(
                    "主城连着 %s 帧没看见矿鼠之家的气泡，这一轮不进矿区"
                    "（矿里确实有东西的话，多半是气泡没认出来）",
                    self._missing_badge_frames,
                )
            return None

        self._missing_badge_frames = 0
        if self._enter_attempts >= MAX_ENTER_ATTEMPTS:
            # 气泡还在、入口却进不去。**必须收手**：主城这一支没有别的上限，
            # 不收手的话绕道永远结束不了，副本一局也打不成。
            logger.warning(
                "矿鼠之家入口点了 %s 次仍没进去，这一轮放弃——气泡认得出来，"
                "所以矿里多半确实有东西，是那个坐标点不中",
                self._enter_attempts,
            )
            self._finished = True
            return None
        return self._make_intent(ACTION_ENTER_MINE, state, confidence)

    def _decide_mine_home(
        self, state: str, confidence: float, mine: MineSnapshot | None
    ) -> ActionIntent | None:
        if self._shop_due():
            # **先买后雇**：罗盘正是「一键雇佣」要消耗的东西，买完再雇才用得上。
            # 反过来的话这一轮买的罗盘要等下一轮才派上用场。
            return self._make_intent(ACTION_OPEN_MINE_SHOP, state, confidence)
        if self._hired:
            # 雇完就走。动画期间按钮还停在「一键雇佣」，回头看一眼就会再点一次。
            return self._leave(state, confidence, "雇佣已完成")
        if self._actions_taken >= MAX_MINE_ACTIONS:
            logger.warning(
                "矿区连点 %s 下仍没走完这一轮，强制收工——多半是罗盘用光了，"
                "「一键雇佣」点了不会有任何反应",
                MAX_MINE_ACTIONS,
            )
            return self._leave(state, confidence, "点击次数到上限")
        if mine is None:
            return self._leave(state, confidence, "这一帧读不出矿区内容")

        action = next_mine_action(mine)
        if action is MineAction.LEAVE:
            return self._leave(state, confidence, "底部没有可点的按钮，没事可做")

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
        if outcome in _PERMANENT_REJECTIONS:
            logger.warning(
                "动作「%s」没有登记坐标，这一下永远发不出去——计进预算，"
                "到上限就收工（该补 `runner.build` 那份可点击动作清单）",
                intent.action,
            )
            # **只吃预算，不做任何副作用。** 那一下根本没发出去，把它记成
            # 「买到了」「雇上了」比一直重试还糟。
            if intent.action in _SHOP_ACTIONS:
                self._shop_actions += 1
            else:
                self._actions_taken += 1
            return
        if outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return
        if intent.action in _SHOP_ACTIONS:
            # 商店那几下走**自己的**预算：塞进 `_actions_taken` 的话，买满 4 个
            # 就把收矿雇佣的额度吃光了。
            self._shop_actions += 1
            if intent.action == ACTION_BUY_GOLD_COMPASS and self._compass_progress:
                self._compass_progress.record_completed()
                logger.info(
                    "已兑换黄金罗盘：今天第 %s 个（上限 %s）",
                    self._compass_bought(),
                    self._settings.mine.daily_buy_quantity,
                )
            elif intent.action == ACTION_CLOSE_MINE_SHOP:
                self._shop_visited = True
            return
        self._actions_taken += 1
        if intent.action == ACTION_ENTER_MINE:
            self._enter_attempts += 1
        if intent.action == ACTION_CONFIRM_HIRE:
            self._hired = True
        elif intent.action == ACTION_BACK_ARROW:
            self._finished = True

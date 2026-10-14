# -*- coding: utf-8 -*-
"""好友喂养：矿鼠之家的一条支线（使用者 2026-10-05 拍板）。

拿友情萝卜去喂好友的矿鼠，换友情币与钻石。流程：

    自己的矿区 →「好友」→ 好友列表（矿场互助）→ 第一行的「喂矿鼠」
    → 那个人的矿场 →「一键喂养」→「恭喜获得」→ 点空白处 → 再点「好友」

三条规则都是使用者定的：

- **萝卜用光才停**，不读「今日还可获取友情币 x/400」那个数。读那个数要多一套字模，
  而萝卜用光本来就有一个确凿的信号（弹出「获取途径」框）。代价是友情币满了之后还会
  白喂几次，而那几次只花萝卜、不花任何硬通货。
- **从上往下挨个喂，只用当前这一屏**（`VISIBLE_ROWS` 行），不往下滚。滚动是这个
  模块里唯一会反复出错的东西（难度列表那一页栽过好几次），而好友列表按亲密度排序，
  最上面那几个本来就是该喂的。
- **「没弹出恭喜获得」就算这个人喂满了。** 游戏那边飘一条「该玩家今日已超过被帮助
  喂养上限」的横幅，只停 2~3 秒——截图间隔 800~1600 毫秒，正好错过那一帧是常事。
  少认一样东西就少一处会坏，与「雇完就走、不回头看按钮」同一条。

## 行号怎么数：成功与失败对列表的影响相反

**喂成了的人会从列表里消失，整个列表往上挪一行**（使用者那两张截图对得上：喂完
「牛牛牛牛」之后第一行变成了原来的第二行）；**喂满了的人留在原地**。所以：

- 成功 → 回到第 1 行（列表已经挪上来了）；
- 失败 → 往下一行。

照「第几个没喂过」去数的话，每成功一次就会跳过一个人，而且日志上看不出来。
"""
from __future__ import annotations

import logging
import time

from wechat_helper.actions import ActionIntent, ActionOutcome

logger = logging.getLogger(__name__)

#: 矿区底部那颗「好友」按钮。**自己的矿区与好友的矿场上是同一颗、同一个位置**，
#: 所以两处共用这一个动作名：在自己这边是进场，在好友那边是换下一个人。
ACTION_OPEN_FRIEND_LIST = "矿区好友按钮"
#: 好友列表里每一行的「喂矿鼠」。按行登记固定坐标，不做识别——这一页的行距是
#: 死的，而「认出第几行是谁」需要名字模板（好友名字因人而异，做不出公共库）。
ACTION_FEED_ROWS = tuple(f"好友列表喂矿鼠第{i + 1}行" for i in range(5))
#: 好友矿场底部正中那颗「一键喂养」。
ACTION_FEED_ALL = "好友矿场一键喂养"
#: 喂成之后那个「恭喜获得」的落点。**不能共用矿区那个**（`购买成功弹框空白处`
#: 在 y 0.79），那儿在好友矿场上贴着「一键喂养」的发光圈，点下去可能再喂一次。
ACTION_REWARD_BLANK = "好友矿场恭喜获得空白处"
#: 好友列表底部那颗「返回」（关掉这个弹窗）。
ACTION_LEAVE_LIST = "好友列表返回"
#: 好友矿场左下角那颗「回家」。**自己的矿区在同一个位置画的是返回箭头**，
#: 所以不共用 `左下返回箭头` 那个名字——两颗按钮做的事不一样。
ACTION_GO_HOME = "好友矿场回家"

#: 本支线认得的页面。
FEED_STATES = frozenset({"FRIEND_LIST", "FRIEND_MINE", "FRIEND_CARROT_EMPTY"})

#: 每一页怎么退出去——只给 `engine_router` 的孤儿自愈用，理由同
#: `daily_workflow.ESCAPE_ACTIONS`：坐标是这里量的，退法也只有这里知道。
ESCAPE_ACTIONS = {
    "FRIEND_LIST": ACTION_LEAVE_LIST,
    "FRIEND_MINE": ACTION_GO_HOME,
    # 这个框没有关闭按钮（与「获取途径·白银罗盘」一样）。「回家」落在框外面，
    # 要么把它关掉、要么直接回自己的矿区——两种结果都是出路。
    "FRIEND_CARROT_EMPTY": ACTION_GO_HOME,
}

#: 好友列表一屏能看到几行。第 6 行只露出一个角，点不着。
VISIBLE_ROWS = len(ACTION_FEED_ROWS)

#: 点了「一键喂养」之后等几帧还没弹出「恭喜获得」，就算这个人喂满了。
#:
#: 与 `team_workflow.TRANSFORM_UNKNOWN_FRAMES`（2）同一路数，这里取 3：截图间隔
#: 800~1600 毫秒，3 帧是 2.4~4.8 秒，够一次喂养动画加弹框。**等久一点的代价只是
#: 慢几秒，而等不够会把喂成了的那次当成失败**——那时列表已经挪上来了，下一行
#: 其实是刚喂过的人的下家，会被跳过。
FEED_WAIT_FRAMES = 3

#: 这一轮最多试几位好友（喂成了与喂满了都算一位）。
#:
#: **成功那条路原先一个上限都没有**：喂成了就把行号退回第 1 行（喂过的人从列表里
#: 消失、整个列表往上挪），于是只要一直喂得成就一直喂下去，兜着它的只有
#: `MAX_FEED_ACTIONS` ——而那个数当初是按「五个人各喂一次失败」算出来的，拿它去拦
#: 成功那条路，日志会说「多半是某个坐标点不中」，一个与事实无关的解释。
#: **真正拦住它的那条闸，必须就是日志里说的那条**（使用者 2026-10-06 要的「保底返回」）。
MAX_FEED_PEOPLE = 8

#: 这一趟最多点几下。按最坏情况给：`MAX_FEED_PEOPLE` 位各一次「喂矿鼠 + 一键喂养
#: + 关恭喜获得 + 回列表」是 32 下，再留点余量。
#:
#: **它比人数上限宽是有意的**：这一条拦的是「点了没反应」（坐标点不中），人数那条
#: 拦的是「一直喂得成」。两条闸的理由不同，所以哪条先响，日志就该说哪一句。
MAX_FEED_ACTIONS = 40

#: 点了好友列表那一行之后，这么久之内还看到列表也不再点。
#:
#: 实机 2026-10-14 18:03：电脑卡，点完「喂矿鼠第1行」之后两三帧截到的还是列表的画面，
#: 于是又点了两下——人其实已经进了好友矿场，那两下落在矿上，弹出「挖矿详情」。
#: 与 `daily_workflow.MINE_ENTER_SETTLE_SECONDS` 同一条：点了换页的按钮，先等画面跟上。
#: 等够了还在列表上，说明那一下真没点进去，再点一次。
FEED_ROW_SETTLE_SECONDS = 3.0

_PERMANENT_REJECTIONS = frozenset({ActionOutcome.REJECTED_UNREGISTERED_ACTION})
_OK = (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN)


class FriendFeedFlow:
    """喂一轮好友。做完 `finished` 置位，`pending` 变假。

    `progress` 是鸭子类型同 `daily_progress.DailyProgress` 的当日计数器（只要求
    `completed` 与 `record_completed()`），用来记「今天萝卜已经用光过了」。
    **萝卜一天一回，所以这件事必须跨天清零**——记在实例上的话（像
    `DailyTaskEngine._no_compass` 那样）程序跑过午夜就再也不喂了，而那条的理由
    恰恰是「罗盘不会自己长出来」，在这里不成立。
    """

    def __init__(self, *, enabled: bool, progress=None, clock=time.monotonic) -> None:
        self._enabled = bool(enabled)
        self._progress = progress
        self._clock = clock
        #: 上一次真正点出去列表那一行的时刻，见 `FEED_ROW_SETTLE_SECONDS`。
        self._row_clicked_at: float | None = None
        self.finished = False
        self._row = 0
        self._actions = 0
        self._people = 0
        self._clicked_feed = False
        self._wait = 0
        self._go_back = False
        self._done = True

    # ------------------------------------------------------------------ 状态

    def start_round(self) -> None:
        """开一轮新的。调用方在决定「这一趟要去喂」时调它。"""
        self.finished = False
        self._row = 0
        self._actions = 0
        #: 这一轮已经试过几位好友，见 `MAX_FEED_PEOPLE`。
        self._people = 0
        #: 点过「一键喂养」没有（点过就开始数帧等「恭喜获得」）。
        self._clicked_feed = False
        self._wait = 0
        #: 该回好友列表换下一个人了。
        self._go_back = False
        self._done = not self._enabled or self._carrots_gone()

    def _carrots_gone(self) -> bool:
        """今天的友情萝卜是不是已经用光过一次了。"""
        return bool(self._progress is not None and self._progress.completed)

    @property
    def pending(self) -> bool:
        """这一轮还要不要喂。"""
        return not self._done

    # ------------------------------------------------------------------ 决策

    def step(self, state: str, confidence: float, make_intent) -> ActionIntent | None:
        """`make_intent(action, state, confidence)` 由调用方给，便于共用它那套记账。"""
        if self._done and state not in FEED_STATES:
            return None

        def 点(action: str) -> ActionIntent:
            return make_intent(action, state, confidence)

        if state == "FRIEND_CARROT_EMPTY":
            # **萝卜用光了，本日喂养到此为止**（使用者拍板）。记进当天的计数器，
            # 下一轮就不会再进来白跑一趟。
            if not self._done:
                self._done = True
                if self._progress is not None:
                    self._progress.record_completed()
                logger.info("友情萝卜用光了，今天不再喂好友的矿鼠")
            return 点(ACTION_GO_HOME)

        if self._done:
            # 收工了但人还站在好友那边，按各自的退法退出去。
            return 点(ESCAPE_ACTIONS[state])

        if self._actions >= MAX_FEED_ACTIONS:
            logger.warning(
                "好友喂养连点 %s 下还没走完，这一趟收手——多半是某个坐标点不中",
                MAX_FEED_ACTIONS,
            )
            self._done = True
            return 点(ESCAPE_ACTIONS[state])

        if state != "FRIEND_LIST":
            self._row_clicked_at = None
        if state == "FRIEND_LIST":
            if (
                self._row_clicked_at is not None
                and self._clock() - self._row_clicked_at < FEED_ROW_SETTLE_SECONDS
            ):
                return None
            if self._row >= VISIBLE_ROWS:
                return self._finish("这一屏的好友都喂满了", 点(ACTION_LEAVE_LIST))
            return 点(ACTION_FEED_ROWS[self._row])

        # FRIEND_MINE
        if self._go_back:
            return 点(ACTION_OPEN_FRIEND_LIST)
        if not self._clicked_feed:
            return 点(ACTION_FEED_ALL)

        self._wait += 1
        if self._wait < FEED_WAIT_FRAMES:
            # **等着，别重点。** 喂养动画正在播时再点一次是白点，而「点过了不重点」
            # 与变身术那条同一路数。
            return None

        # 等满了还没弹「恭喜获得」＝这个人今天被喂满了，换下一个。
        self._clicked_feed = False
        self._wait = 0
        self._row += 1
        self._people += 1
        logger.info("第 %s 位好友今天已经被喂满了，换下一位", self._row)
        if self._row >= VISIBLE_ROWS:
            return self._finish("这一屏的好友都喂满了", 点(ACTION_GO_HOME))
        if self._people >= MAX_FEED_PEOPLE:
            return self._finish(
                f"这一轮已经试过 {self._people} 位好友，先回去做别的", 点(ACTION_GO_HOME)
            )
        self._go_back = True
        return 点(ACTION_OPEN_FRIEND_LIST)

    def _finish(self, reason: str, intent: ActionIntent) -> ActionIntent:
        self._done = True
        logger.info("好友喂养这一趟做完了：%s", reason)
        return intent

    def give_up(self, reason: str) -> None:
        """外面决定这一轮不喂了（眼下只有「认不出页面的保底点完了」这一处）。

        **不记进当天的计数器**，与「读不出就走人、但不记进当天」一字不差：记了的话
        一次卡壳就把今天剩下的萝卜整个丢掉，而下一轮重来一趟的代价只是白跑一趟。

        收工之后 `step` 在好友那几页上产生的是各自的退法，所以人会被带出去，
        而不是接着喂——**「认得出却没人管」的那个黑洞正是这么形成的**。
        """
        if self._done:
            return
        self._done = True
        logger.warning("好友喂养这一轮放弃：%s", reason)

    # ------------------------------------------------------------------ 回填

    def notify(self, intent: ActionIntent, outcome: ActionOutcome) -> None:
        action = intent.action
        if outcome in _PERMANENT_REJECTIONS:
            # 这一下永远发不出去，重试一万次也过不了（与竞技场那条一字不差）。
            logger.warning("好友喂养的动作「%s」没有登记坐标，这一趟不喂了", action)
            self._done = True
            return
        if outcome not in _OK:
            return

        self._actions += 1
        if action in ACTION_FEED_ROWS:
            self._row_clicked_at = self._clock()
        if action == ACTION_FEED_ALL:
            self._clicked_feed = True
            self._wait = 0
        elif action == ACTION_REWARD_BLANK:
            # 弹出了「恭喜获得」＝这一位喂成了。**喂过的人会从列表里消失、列表
            # 往上挪一行**，所以回到第 1 行，而不是往下数。
            self._clicked_feed = False
            self._wait = 0
            self._row = 0
            self._go_back = True
            self._people += 1
            if self._people >= MAX_FEED_PEOPLE:
                # **成功这条路也要有上限**：喂成了就退回第 1 行，不然只要一直喂得成
                # 就一直喂下去，而兜着它的那个点击预算说的是另一件事。
                self._done = True
                logger.info(
                    "好友喂养这一趟做完了：这一轮已经喂了 %s 位好友，先回去做别的",
                    self._people,
                )
        elif action == ACTION_OPEN_FRIEND_LIST:
            self._go_back = False
        elif action == ACTION_GO_HOME:
            self.finished = True
            self._done = True

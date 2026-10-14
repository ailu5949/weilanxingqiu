# -*- coding: utf-8 -*-
"""好友喂养（矿鼠之家的一条支线，使用者 2026-10-05 拍板）。

流程：自己的矿区 → 底部「好友」→ 好友列表（矿场互助）→ 点第一行的「喂矿鼠」→
跳到那个人的矿场 → 「一键喂养」→ 「恭喜获得」→ 点空白处 → 再点「好友」换下一个。

使用者定的三条规则：
- **萝卜用光才停**（不读「今日还可获取友情币 x/400」那个数）；
- **从上往下挨个喂**，只用当前这一屏，不往下滚；
- **没弹出「恭喜获得」就算这个人喂满了**，换下一个——不认那条飘 2~3 秒的横幅。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper import friend_feed_workflow as ff


def _意图(action: str, state: str = "FRIEND_MINE", confidence: float = 0.95) -> ActionIntent:
    return ActionIntent(
        action=action, kind=ActionKind.CLICK, state=state, state_version=1, confidence=confidence
    )


class _计数器:
    """鸭子类型同 `daily_progress.DailyProgress`：只要 `completed` 与 `record_completed()`。"""

    def __init__(self, completed: int = 0) -> None:
        self.completed = completed

    def record_completed(self) -> None:
        self.completed += 1


class 流程Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = ff.FriendFeedFlow(enabled=True, progress=self.计数)
        self.flow.start_round()

    def _走(self, state: str):
        return self.flow.step(state, 0.95, _意图)

    def _点成(self, action: str, state: str = "FRIEND_MINE"):
        self.flow.notify(_意图(action, state), ActionOutcome.EXECUTED)

    # ----------------------------------------------------------- 进场与挑人

    def test_开着就该去喂(self):
        self.assertTrue(self.flow.pending)

    def test_关着就不去(self):
        关 = ff.FriendFeedFlow(enabled=False, progress=_计数器())
        关.start_round()
        self.assertFalse(关.pending)

    def test_今天萝卜已经用光过就不去(self):
        """萝卜一天一回，所以记在跨天清零的文件里，不是记在实例上。"""
        歇 = ff.FriendFeedFlow(enabled=True, progress=_计数器(completed=1))
        歇.start_round()
        self.assertFalse(歇.pending)

    def test_好友列表上点第一行的喂矿鼠(self):
        self.assertEqual(ff.ACTION_FEED_ROWS[0], self._走("FRIEND_LIST").action)

    def test_到了好友矿场就一键喂养(self):
        self.assertEqual(ff.ACTION_FEED_ALL, self._走("FRIEND_MINE").action)

    # ------------------------------------------------------------- 喂养成功

    def test_喂成了就关掉恭喜获得_再回好友列表(self):
        self._点成(ff.ACTION_FEED_ALL)
        self._点成(ff.ACTION_REWARD_BLANK, "MINE_PURCHASE_REWARD")

        self.assertEqual(ff.ACTION_OPEN_FRIEND_LIST, self._走("FRIEND_MINE").action)

    def test_喂成之后仍然点第一行(self):
        """**喂过的人会从列表里消失、整个列表往上挪一行**（使用者的两张截图对得上：
        喂完「牛牛牛牛」之后第一行变成了原来的第二行）。所以成功之后要回到第一行，
        照着「第几个没喂过」数的话会跳过一个人。"""
        self._点成(ff.ACTION_FEED_ALL)
        self._点成(ff.ACTION_REWARD_BLANK, "MINE_PURCHASE_REWARD")
        self._点成(ff.ACTION_OPEN_FRIEND_LIST)

        self.assertEqual(ff.ACTION_FEED_ROWS[0], self._走("FRIEND_LIST").action)

    # ------------------------------------------------------------- 喂养失败

    def test_等满几帧没弹恭喜获得就换下一个人(self):
        self._点成(ff.ACTION_FEED_ALL)
        for _ in range(ff.FEED_WAIT_FRAMES - 1):
            self.assertIsNone(self._走("FRIEND_MINE"), "还没等够就不该动")
        self.assertEqual(ff.ACTION_OPEN_FRIEND_LIST, self._走("FRIEND_MINE").action)

    def test_喂满的人留在列表里_所以换下一行(self):
        """**失败与成功对列表的影响相反**：喂满的人不会消失，还占着第一行。"""
        self._点成(ff.ACTION_FEED_ALL)
        for _ in range(ff.FEED_WAIT_FRAMES):
            self._走("FRIEND_MINE")
        self._点成(ff.ACTION_OPEN_FRIEND_LIST)

        self.assertEqual(ff.ACTION_FEED_ROWS[1], self._走("FRIEND_LIST").action)

    def test_一屏的人全喂满了就收工(self):
        for 行 in range(ff.VISIBLE_ROWS):
            self._点成(ff.ACTION_FEED_ROWS[行], "FRIEND_LIST")
            self._点成(ff.ACTION_FEED_ALL)
            for _ in range(ff.FEED_WAIT_FRAMES):
                意图 = self._走("FRIEND_MINE")
            if 行 < ff.VISIBLE_ROWS - 1:
                self._点成(ff.ACTION_OPEN_FRIEND_LIST)

        self.assertEqual(ff.ACTION_GO_HOME, 意图.action)
        self.assertFalse(self.flow.pending)

    # --------------------------------------------------------- 萝卜用光

    def test_萝卜用光就回家_并且记进当天(self):
        意图 = self._走("FRIEND_CARROT_EMPTY")

        self.assertEqual(ff.ACTION_GO_HOME, 意图.action)
        self.assertFalse(self.flow.pending)
        self.assertEqual(1, self.计数.completed)

    def test_萝卜用光只记一次(self):
        self._走("FRIEND_CARROT_EMPTY")
        self._走("FRIEND_CARROT_EMPTY")

        self.assertEqual(1, self.计数.completed)

    # --------------------------------------------------------- 预算与收尾

    def test_点满预算就收工(self):
        for _ in range(ff.MAX_FEED_ACTIONS):
            self._点成(ff.ACTION_FEED_ALL)

        self.assertEqual(ff.ACTION_GO_HOME, self._走("FRIEND_MINE").action)
        self.assertFalse(self.flow.pending)

    def test_回家点成了这一趟就算完(self):
        self._走("FRIEND_CARROT_EMPTY")
        self._点成(ff.ACTION_GO_HOME)

        self.assertTrue(self.flow.finished)

    def test_没登记坐标就收工_不再重试(self):
        """与竞技场那条一字不差：这一下永远发不出去，重试一万次也过不了。"""
        self.flow.notify(_意图(ff.ACTION_FEED_ALL), ActionOutcome.REJECTED_UNREGISTERED_ACTION)

        self.assertFalse(self.flow.pending)

    def test_不喂的时候人站在好友页上_照样要退出去(self):
        """**不是「不动」**：认得出、却没人管的页面是静默永久卡死
        （CLAUDE.md 那条「孤儿黑洞」）。所以收工／没开时仍按退法退一步。"""
        关 = ff.FriendFeedFlow(enabled=False, progress=_计数器())
        关.start_round()

        self.assertEqual(ff.ACTION_LEAVE_LIST, 关.step("FRIEND_LIST", 0.95, _意图).action)
        self.assertEqual(ff.ACTION_GO_HOME, 关.step("FRIEND_MINE", 0.95, _意图).action)

    def test_不喂的时候别的页面一步都不走(self):
        关 = ff.FriendFeedFlow(enabled=False, progress=_计数器())
        关.start_round()

        self.assertIsNone(关.step("MINE_HOME", 0.95, _意图))


class 禁令Tests(unittest.TestCase):
    def test_不认那条喂养上限的横幅(self):
        """它只飘 2~3 秒，可能正好错过那一帧；判据是「没弹出恭喜获得」。
        认它等于多一样会坏的东西，而兜底本来就够。"""
        源 = (ff.__file__,)
        for 路径 in 源:
            with open(路径, encoding="utf-8") as f:
                内容 = f.read()
        self.assertNotIn("被帮助喂养上限", 内容.split('"""', 2)[-1])


if __name__ == "__main__":
    unittest.main()


class 接进日常引擎Tests(unittest.TestCase):
    """矿上的事做完了才去喂，喂完才离开矿区。"""

    def setUp(self):
        from wechat_helper.config import DailyTaskSettings, MineSettings
        from wechat_helper.daily_workflow import DailyTaskEngine
        from wechat_helper.runtime import RuntimeController

        c = RuntimeController()
        c.start()
        self.计数 = _计数器()
        self.mine = MineSettings(
            auto_mine=True, check_interval_minutes=30, check_every_games=5,
            auto_buy_compass=False, daily_buy_quantity=0, gem_floor=500, feed_friends=True,
        )
        self.engine = DailyTaskEngine(
            controller=c,
            settings=DailyTaskSettings(enabled=True, mine=self.mine),
            feed_progress=self.计数,
        )

    def _走(self, state, **kw):
        intent = self.engine.step(state, 0.95, **kw)
        if intent is not None:
            self.engine.notify_result(intent, ActionOutcome.EXECUTED)
        return None if intent is None else intent.action

    def test_矿上没事做了就去点好友(self):
        """`mine=None`（这一帧读不出矿区内容）走的也是收工那条路。"""
        self.assertEqual(ff.ACTION_OPEN_FRIEND_LIST, self._走("MINE_HOME"))

    def test_不喂的时候照旧直接走人(self):
        from wechat_helper.config import DailyTaskSettings, MineSettings
        from wechat_helper.daily_workflow import ACTION_BACK_ARROW, DailyTaskEngine
        from wechat_helper.runtime import RuntimeController
        from dataclasses import replace as _replace

        c = RuntimeController()
        c.start()
        e = DailyTaskEngine(
            controller=c,
            settings=DailyTaskSettings(enabled=True, mine=_replace(self.mine, feed_friends=False)),
        )
        self.assertEqual(ACTION_BACK_ARROW, e.step("MINE_HOME", 0.95).action)

    def test_喂养那几下不吃矿区的预算(self):
        """底部那颗「好友」在自己的矿区与好友的矿场上是同一颗——按旧逻辑
        会把矿区那一趟记成做完。"""
        from wechat_helper.daily_workflow import MAX_MINE_ACTIONS

        for _ in range(MAX_MINE_ACTIONS + 3):
            self._走("FRIEND_MINE")
            self._走("FRIEND_LIST")

        self.assertTrue(self.engine.mine_pending, "矿区那一趟不该被喂养记成做完")

    def test_喂成了的恭喜获得用好友矿场自己那个落点(self):
        """矿区那个落点在好友矿场上贴着「一键喂养」的发光圈，点下去可能再喂一次。"""
        self._走("MINE_HOME")
        self._走("FRIEND_LIST")
        self._走("FRIEND_MINE")

        self.assertEqual(ff.ACTION_REWARD_BLANK, self._走("MINE_PURCHASE_REWARD"))

    def test_喂完回家才算离开矿区(self):
        self._走("FRIEND_CARROT_EMPTY")
        self._走("FRIEND_MINE")   # 回到自己这边之前先退出去

        from wechat_helper.daily_workflow import ACTION_BACK_ARROW
        self.assertEqual(ACTION_BACK_ARROW, self._走("MINE_HOME"))

    def test_只开喂养不开采矿时_主城没气泡也要进矿区(self):
        """**气泡说的是「自己的矿收没收」**，而喂养去的是别人的矿。"""
        from wechat_helper.config import DailyTaskSettings
        from wechat_helper.daily_workflow import ACTION_ENTER_MINE, DailyTaskEngine
        from wechat_helper.policy.mine_policy import MineBadge
        from wechat_helper.runtime import RuntimeController
        from dataclasses import replace as _replace

        c = RuntimeController()
        c.start()
        e = DailyTaskEngine(
            controller=c,
            settings=DailyTaskSettings(
                enabled=True, mine=_replace(self.mine, auto_mine=False, feed_friends=True)
            ),
            feed_progress=_计数器(),
        )

        self.assertEqual(ACTION_ENTER_MINE, e.step("MAIN_CITY", 0.95, badge=MineBadge.NONE).action)

    def test_三个新页面都归日常任务引擎管(self):
        from wechat_helper.daily_workflow import DAILY_STATES

        self.assertLessEqual(ff.FEED_STATES, DAILY_STATES)


class 路由Tests(unittest.TestCase):
    def test_只开好友喂养_日常引擎也要跑(self):
        """**不能只看「自动采矿」**：喂养去的是别人的矿，与自己的矿收没收无关。
        只看第一个开关的话，「关掉采矿、只喂好友」会静静地不生效——整台引擎
        压根不启动，而日志上一切正常（与「只看自动采矿」那次一字不差）。"""
        from dataclasses import replace as _replace

        from wechat_helper.config import DailyTaskSettings, MineSettings, TeamMode
        from wechat_helper.daily_workflow import DailyTaskEngine
        from wechat_helper.engine_router import EngineRouter
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        c = RuntimeController()
        c.start()
        mine = MineSettings(
            auto_mine=False, check_interval_minutes=30, check_every_games=5,
            auto_buy_compass=False, daily_buy_quantity=0, gem_floor=500, feed_friends=True,
        )
        settings = DailyTaskSettings(enabled=True, mine=mine)
        r = EngineRouter(
            team_engine=TeamWorkflowEngine(
                controller=c, team_mode=TeamMode.CAPTAIN_RECRUIT, min_confidence=0.6
            ),
            daily_engine=DailyTaskEngine(controller=c, settings=settings, feed_progress=_计数器()),
            settings=settings, coop_enabled=True,
        )

        self.assertTrue(r._daily_enabled)


class 喂完那颗按钮就没了Tests(unittest.TestCase):
    """**实机 2026-10-06 15:49 卡死的那一帧**：喂完「牛牛牛牛」之后，底部那颗
    「一键喂养」**整个消失**（底栏只剩 回家 / 好友 / 日志），而它当时是 FRIEND_MINE
    四个锚点之一 → 0.247 → 整页认不出 → 宽限 → `pause_unknown_state`。

    又一次「锚点框进了会变的内容」。换成井道横梁之后它同时还兼任**「没有东西盖住」
    的见证**——与 `MINE_HOME` 那一条一模一样：模板匹配对亮度线性变化免疫，压暗骗
    不过底栏那几个锚点，只有「被挡住」这件事骗得过它。少了这个见证，「恭喜获得」
    （3 个锚点）会输给 FRIEND_MINE（4 个），弹框就再也关不掉了。
    """

    @classmethod
    def setUpClass(cls):
        from PIL import Image

        from wechat_helper.page_signatures import (
            AnchorPageClassifier,
            build_anchor_matcher,
            load_page_signatures,
        )

        sig = load_page_signatures()
        cls.分类 = AnchorPageClassifier(sig, build_anchor_matcher(sig))
        cls.签名 = sig
        cls.开图 = staticmethod(
            lambda 名: Image.open(f"用户游戏截图/好友喂养/{名}").convert("RGB").resize((598, 1116))
        )

    def _认(self, 名: str) -> str:
        return self.分类.classify(self.开图(名)).state

    def test_喂完之后那一页照样认得出(self):
        self.assertEqual("FRIEND_MINE", self._认("好友矿场3_喂完之后没有一键喂养.png"))

    def test_喂之前那两页也还认得出(self):
        self.assertEqual("FRIEND_MINE", self._认("好友矿场1.png"))
        self.assertEqual("FRIEND_MINE", self._认("好友矿场2_喂养上限横幅.png"))

    def test_锚点里不许再有一键喂养(self):
        """它喂完就消失——**会变的内容一个都不能当锚点**。"""
        名字 = [a.name for a in self.签名["FRIEND_MINE"].anchors]
        self.assertNotIn("一键喂养按钮", 名字)

    def test_两个弹框仍然盖得过好友矿场(self):
        """见证锚点落在弹框盖住的位置，所以弹框一开 FRIEND_MINE 就不成立。"""
        self.assertEqual("MINE_PURCHASE_REWARD", self._认("喂养成功_恭喜获得.png"))
        self.assertEqual("FRIEND_CARROT_EMPTY", self._认("友情萝卜用光.png"))


class 保底收手Tests(unittest.TestCase):
    """使用者 2026-10-06：「喂养一定次数后或者查询多个好友后，要保底返回，
    不能卡在那里。」"""

    def setUp(self):
        self.flow = ff.FriendFeedFlow(enabled=True, progress=_计数器())
        self.flow.start_round()

    def _点成(self, action: str, state: str = "FRIEND_MINE"):
        self.flow.notify(_意图(action, state), ActionOutcome.EXECUTED)

    def test_喂成几位之后就收工(self):
        """**成功会把行号退回第 1 行**（喂过的人从列表里消失、列表往上挪），
        所以成功这条路上原先一个上限都没有——只剩点击预算在偶然地兜着。"""
        for _ in range(ff.MAX_FEED_PEOPLE):
            self._点成(ff.ACTION_FEED_ROWS[0], "FRIEND_LIST")
            self._点成(ff.ACTION_FEED_ALL)
            self._点成(ff.ACTION_REWARD_BLANK)

        self.assertEqual(ff.ACTION_GO_HOME, self.flow.step("FRIEND_MINE", 0.95, _意图).action)
        self.assertFalse(self.flow.pending)

    def test_人数上限要先于点击预算触发(self):
        """**真正拦住它的那条闸，必须就是日志里说的那条。** 点击预算当初是按
        「五个人各喂一次」算的，拿它去兜成功那条路，日志会说「多半是某个坐标点
        不中」——一个与事实无关的解释，而排查全靠这句话。"""
        self.assertGreater(ff.MAX_FEED_ACTIONS, ff.MAX_FEED_PEOPLE * 4)

    def test_放弃之后站在好友页上照样退出去(self):
        self.flow.give_up("试一下")

        self.assertFalse(self.flow.pending)
        self.assertEqual(ff.ACTION_GO_HOME, self.flow.step("FRIEND_MINE", 0.95, _意图).action)
        self.assertEqual(ff.ACTION_LEAVE_LIST, self.flow.step("FRIEND_LIST", 0.95, _意图).action)

    def test_放弃不记进当天(self):
        """与「读不出就走人、但不记进当天」一字不差：记了的话一次卡壳就把今天
        剩下的萝卜整个丢掉，而下一轮重来一趟的代价只是白跑。"""
        计数 = _计数器()
        流 = ff.FriendFeedFlow(enabled=True, progress=计数)
        流.start_round()
        流.give_up("试一下")

        self.assertEqual(0, 计数.completed)


class 认不出页面时走好友那条支线Tests(unittest.TestCase):
    """实机那次卡在好友的矿场上，而 `_branch_blank_point` 当时只认得玩法大厅与工会。"""

    def _引擎(self):
        from wechat_helper.config import DailyTaskSettings, MineSettings
        from wechat_helper.daily_workflow import DailyTaskEngine
        from wechat_helper.runtime import RuntimeController

        c = RuntimeController()
        c.start()
        return DailyTaskEngine(
            controller=c,
            settings=DailyTaskSettings(
                enabled=True,
                mine=MineSettings(
                    auto_mine=True, check_interval_minutes=30, check_every_games=5,
                    auto_buy_compass=False, daily_buy_quantity=0, gem_floor=500,
                    feed_friends=True,
                ),
            ),
        )

    def test_上一个认得出的是好友页就用好友那个落点(self):
        from wechat_helper.daily_workflow import UNKNOWN_BLANK_FRAMES
        from wechat_helper.page_signatures import UNKNOWN_STATE

        e = self._引擎()
        e.step("FRIEND_MINE", 0.95)
        for _ in range(UNKNOWN_BLANK_FRAMES - 1):
            self.assertIsNone(e.step(UNKNOWN_STATE, 0.95))

        self.assertEqual("未知页边缘空白", e.step(UNKNOWN_STATE, 0.95).action)

    def test_边缘恢复失败时保留尚未执行的喂养任务(self):
        """**不是接着喂**：下一个认得出的页面要把人带出去，否则一旦真认不出，
        这一轮会在那儿反复试到暂停为止。"""
        from wechat_helper.daily_workflow import MAX_UNKNOWN_BLANKS, UNKNOWN_BLANK_FRAMES
        from wechat_helper.page_signatures import UNKNOWN_STATE

        e = self._引擎()
        e.step("FRIEND_MINE", 0.95)
        for _ in range(MAX_UNKNOWN_BLANKS):
            for _ in range(UNKNOWN_BLANK_FRAMES):
                intent = e.step(UNKNOWN_STATE, 0.95)
                if intent:
                    e.notify_result(intent, ActionOutcome.EXECUTED)
        for _ in range(UNKNOWN_BLANK_FRAMES):
            e.step(UNKNOWN_STATE, 0.95)

        self.assertNotEqual(ff.ACTION_GO_HOME, e.step("FRIEND_MINE", 0.95).action)


class 点了列表那一行先等画面跟上Tests(unittest.TestCase):
    """实机 2026-10-14 18:03：电脑卡，点了「喂矿鼠第1行」之后两三帧还是好友列表的画面，
    又点了两下——人其实已经进了好友矿场，那两下落在矿上，弹出「挖矿详情」。与 2.10.15
    「进矿区后等 3 秒再判断」同一条：点了换页的按钮，先等画面跟上再说。"""

    class _钟:
        def __init__(self):
            self.t = 100.0

        def __call__(self):
            return self.t

    def _流(self):
        钟 = self._钟()
        流 = ff.FriendFeedFlow(enabled=True, progress=_计数器(), clock=钟)
        流.start_round()
        return 流, 钟

    def _点(self, 流, state):
        def make(action, st, conf):
            return ActionIntent(action=action, kind=ActionKind.CLICK, state=st,
                                state_version=1, confidence=conf, reason="")
        return 流.step(state, 0.95, make)

    def test_点完那一行_等够之前不再点(self):
        流, 钟 = self._流()
        第一下 = self._点(流, "FRIEND_LIST")
        self.assertEqual(ff.ACTION_FEED_ROWS[0], 第一下.action)
        流.notify(第一下, ActionOutcome.EXECUTED)

        钟.t += ff.FEED_ROW_SETTLE_SECONDS - 0.5
        self.assertIsNone(self._点(流, "FRIEND_LIST"))

        钟.t += 1.0
        self.assertEqual(ff.ACTION_FEED_ROWS[0], self._点(流, "FRIEND_LIST").action,
                         "等够了还在列表上，说明那一下真没点进去，再点一次")

    def test_没点出去的那一下不等(self):
        流, 钟 = self._流()
        第一下 = self._点(流, "FRIEND_LIST")
        流.notify(第一下, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)
        self.assertEqual(ff.ACTION_FEED_ROWS[0], self._点(流, "FRIEND_LIST").action)

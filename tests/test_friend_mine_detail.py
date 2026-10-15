# -*- coding: utf-8 -*-
"""好友矿场上误点出来的「挖矿详情」框（实机 2026-10-14 18:03）。

好友喂养时电脑卡了一下：「好友列表喂矿鼠第1行」点了三下，第一下已经进了好友矿场，
后两下落在矿上，弹出「挖矿详情」。**好友矿场上的这个框底部是「喂养」＋「拜访」**，
不是自己矿区的「一键喂养」，于是 `MINE_DETAIL` 三缺一认不出；有几帧还被认成了
`BOSS_CHEST`（宝箱底栏 0.82）。绕道途中把它交给合作模式引擎时又没登记交接，那一下
「宝箱关闭空白区」每帧都被 `rejected_stale_intent` 拒掉，直到人按暂停。

两处都要修：认得出这个框（`FRIEND_MINE_DETAIL`，与自己矿区那个同样关掉），以及
router 绕道途中把页面交回合作模式引擎时要记 `_handoff`。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.actions import ActionIntent, ActionKind
from wechat_helper.daily_workflow import (
    ACTION_CLOSE_MINE_DETAIL,
    DAILY_STATES,
    DailyTaskEngine,
    ESCAPE_ACTIONS,
)
from wechat_helper.engine_router import EngineRouter
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import TEAM_STATES

from tests.test_orphan_state import _假引擎, _设置

_截图 = Path(__file__).resolve().parents[1] / "用户游戏截图"


def _分类(相对路径: str) -> str:
    from wechat_helper.workflow import build_page_recognizer

    分类器, _ = build_page_recognizer()
    帧 = Image.open(_截图 / 相对路径).convert("RGB").resize((598, 1116))
    return 分类器.classify(帧).state


class 好友矿场的挖矿详情要认得出Tests(unittest.TestCase):
    def test_实机那一帧认成好友矿场挖矿详情(self):
        self.assertEqual(
            "FRIEND_MINE_DETAIL", _分类("好友喂养/好友矿场_挖矿详情框_被认成宝箱.png")
        )

    def test_自己矿区那个仍是原来的状态(self):
        self.assertEqual("MINE_DETAIL", _分类("矿鼠之家/挖矿详情.png"))

    def test_好友矿场本身不受影响(self):
        import glob

        for 路径 in glob.glob(str(_截图 / "好友喂养" / "*.png")):
            名 = Path(路径).name
            if "挖矿详情" in 名:
                continue
            with self.subTest(名=名):
                self.assertNotEqual("FRIEND_MINE_DETAIL", _分类(f"好友喂养/{名}"))


class 认出来就关掉Tests(unittest.TestCase):
    def test_归日常任务引擎管_点顶部空白处关掉(self):
        self.assertIn("FRIEND_MINE_DETAIL", DAILY_STATES)
        控 = RuntimeController()
        控.start()
        engine = DailyTaskEngine(controller=控, settings=_日常设置())
        intent = engine.step("FRIEND_MINE_DETAIL", 0.95)
        self.assertEqual(ACTION_CLOSE_MINE_DETAIL, intent.action)

    def test_孤儿时也有退法(self):
        self.assertEqual(ACTION_CLOSE_MINE_DETAIL, ESCAPE_ACTIONS["FRIEND_MINE_DETAIL"])


class 绕道途中交回合作模式引擎要登记交接Tests(unittest.TestCase):
    def test_意图与报的状态对得上(self):
        控 = RuntimeController()
        控.start()
        team = _假引擎("队伍", TEAM_STATES)
        daily = _假引擎("日常", DAILY_STATES)
        router = EngineRouter(
            team_engine=team, daily_engine=daily, settings=_设置(enabled=True),
            coop_enabled=True, clock=lambda: 0.0, controller=控,
        )
        router._detouring = True
        daily.step("FRIEND_LIST", 0.95)  # 日常引擎此前停在好友列表（版本号往前走）
        intent = router.step("BOSS_CHEST", 0.95)
        self.assertEqual("队伍的动作", intent.action)
        self.assertEqual(
            (intent.state, intent.state_version),
            (router.current_state, router.state_version),
            "交回合作模式引擎的那一下不登记交接，会被 rejected_stale_intent 每帧拒掉",
        )


def _日常设置():
    from tests.test_daily_workflow import _settings

    return _settings()


if __name__ == "__main__":
    unittest.main()


class 绕道途中交回合作模式引擎的结果要回填给它Tests(unittest.TestCase):
    """实机 2026-10-16 00:29（竞技场）：「刷新按钮」连点四下。竞技场是日常任务那一趟，选卡面板
    交给合作模式引擎，而结果回填按「绕道途中归日常」落空——它永远不知道刷新过了，每帧再刷。"""

    def test_回填给合作模式引擎(self):
        from wechat_helper.actions import ActionOutcome

        控 = RuntimeController()
        控.start()
        team = _假引擎("队伍", TEAM_STATES)
        daily = _假引擎("日常", DAILY_STATES)
        router = EngineRouter(
            team_engine=team, daily_engine=daily, settings=_设置(enabled=True),
            coop_enabled=True, clock=lambda: 0.0, controller=控,
        )
        router._detouring = True
        intent = router.step("UPGRADE_SELECTION", 0.95)
        router.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertEqual(["队伍的动作"], team.回填)
        self.assertEqual([], daily.回填)

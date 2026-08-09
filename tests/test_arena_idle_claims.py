# -*- coding: utf-8 -*-
"""日常任务里顺手领的那两样：竞技场的竞技币、首页黄金猪的挂机奖励。

两条支线都极短，也都**不做任何识别判断**：

- 竞技币：领地页左上角那座斗兽场 → 左下角那一大块 → 「恭喜获得」点空白处 → 返回；
- 挂机奖励：领地页底栏第 4 格去首页 → 黄金猪 → 「领取」 → 「恭喜获得」点空白处
  → 再点空白处关掉挂机奖励框 → 底栏第 4 格回领地页。

## 三条容易写反的地方

**一、「点过了」以点击执行为准，不回头看画面。** 竞技币攒够没有、挂机奖励那颗
按钮是金是灰，都不看——点了没反应是正常结果，回头再看一眼就会再点一次。这与
「雇完就走、不回头看按钮」是同一条。

**二、「恭喜获得」是三条支线共用的一个状态**（买罗盘、一键收矿、这两样），而
**点空白处的落点三处各不相同**：底下压着的页面不一样，同一个坐标在别的页面上
可能正好压着一颗按钮。所以按「这一趟是谁点出来的」选落点。

**三、一轮的顺序是竞技场 → 矿鼠之家 → 挂机奖励。** 挂机奖励排最后是因为只有它
要离开领地页；排在中间的话，回来还得再走一次来回。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import ClaimSettings, DailyTaskSettings, MineSettings
from wechat_helper.daily_workflow import (
    ACTION_BACK_ARROW,
    ACTION_CLAIM_ARENA_COIN,
    ACTION_CLAIM_IDLE_REWARD,
    ACTION_CLOSE_ARENA_REWARD,
    ACTION_CLOSE_IDLE_REWARD,
    ACTION_CLOSE_PURCHASE_REWARD,
    ACTION_ENTER_ARENA,
    ACTION_ENTER_IDLE_REWARD,
    ACTION_ENTER_MINE,
    ACTION_NAV_TERRITORY,
    DAILY_STATES,
    MAX_ARENA_ACTIONS,
    MAX_IDLE_ACTIONS,
    DailyTaskEngine,
)
from wechat_helper.policy.mine_policy import MineBadge
from wechat_helper.runtime import RuntimeController


class _Clock:
    """手推的时钟。间隔判定是这两条支线唯一的「时间」逻辑，得推得动才测得了。"""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, minutes: float) -> None:
        self.now += minutes * 60


def _settings(*, auto_mine=True, arena=False, idle=False, interval=120):
    return DailyTaskSettings(
        enabled=True,
        mine=MineSettings(
            auto_mine=auto_mine,
            check_interval_minutes=30,
            check_every_games=5,
            auto_buy_compass=False,
            daily_buy_quantity=0,
            gem_floor=500,
        ),
        claims=ClaimSettings(
            arena_coin=arena, idle_reward=idle, interval_minutes=interval
        ),
    )


def _engine(clock=None, **kwargs) -> DailyTaskEngine:
    controller = RuntimeController()
    controller.start()
    return DailyTaskEngine(
        controller=controller,
        settings=_settings(**kwargs),
        clock=clock if clock is not None else _Clock(),
    )


def _run(engine: DailyTaskEngine, state: str, **kwargs):
    """走一帧并把结果回填成「已执行」。"""
    intent = engine.step(state, 0.95, **kwargs)
    if intent is not None:
        engine.notify_result(intent, ActionOutcome.EXECUTED)
    return intent


class 页面清单Tests(unittest.TestCase):
    def test_三个新页面都归日常任务引擎管(self):
        """`engine_router` 从这一份推导，漏一个的表现是「页面认出来了、动作压根
        没产生」——一条日志都没有，人看到的就是停在那儿一动不动。"""
        for state in ("ARENA", "IDLE_REWARD", "HOME"):
            self.assertIn(state, DAILY_STATES)


class 竞技币Tests(unittest.TestCase):
    def test_开着就先去竞技场(self):
        """竞技场排在矿之前：它在同一页上，顺手先点。"""
        intent = _engine(arena=True).step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_ARENA)

    def test_关着就不去(self):
        intent = _engine(arena=False).step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_进了竞技场就点那一大块(self):
        engine = _engine(arena=True)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)

        intent = engine.step("ARENA", 0.95)

        self.assertEqual(intent.action, ACTION_CLAIM_ARENA_COIN)

    def test_点过之后就走人不再看画面(self):
        """点了没反应（这一小时还没攒出币）是正常结果。回头再看一眼就会再点。"""
        engine = _engine(arena=True)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "ARENA")

        intent = engine.step("ARENA", 0.95)

        self.assertEqual(intent.action, ACTION_BACK_ARROW)

    def test_恭喜获得用竞技场自己那个落点(self):
        """三条支线共用这一个状态，**落点却不能共用**：底下压着的页面不一样。"""
        engine = _engine(arena=True)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "ARENA")

        intent = engine.step("MINE_PURCHASE_REWARD", 0.95)

        self.assertEqual(intent.action, ACTION_CLOSE_ARENA_REWARD)

    def test_关掉弹框之后回竞技场接着走(self):
        engine = _engine(arena=True)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "ARENA")
        _run(engine, "MINE_PURCHASE_REWARD")

        intent = engine.step("ARENA", 0.95)

        self.assertEqual(intent.action, ACTION_BACK_ARROW)

    def test_回到主城之后接着做矿(self):
        """竞技场的返回箭头**不等于这一轮做完了**——后面还有矿和挂机奖励。"""
        engine = _engine(arena=True)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "ARENA")
        _run(engine, "ARENA")

        self.assertFalse(engine.finished)
        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)
        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_点满预算就放弃这一轮(self):
        """入口点不中时不能永远点下去——主城那一支此前就吃过这个亏。"""
        engine = _engine(arena=True)
        for _ in range(MAX_ARENA_ACTIONS + 2):
            _run(engine, "MAIN_CITY", badge=MineBadge.ORE)

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)


class 挂机奖励Tests(unittest.TestCase):
    def _到主城只剩挂机奖励(self, engine) -> None:
        """把矿那一段走完，只留挂机奖励。"""
        for _ in range(4):
            _run(engine, "MAIN_CITY", badge=MineBadge.NONE)

    def test_矿做完了才去首页(self):
        """挂机奖励排最后：只有它要离开领地页，排中间的话回来还得再走一次来回。"""
        engine = _engine(idle=True)
        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)
        self.assertEqual(intent.action, ACTION_ENTER_MINE)

        self._到主城只剩挂机奖励(engine)
        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)

        self.assertEqual(intent.action, ACTION_NAV_TERRITORY)

    def test_首页上点黄金猪(self):
        engine = _engine(idle=True)
        self._到主城只剩挂机奖励(engine)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)

        intent = engine.step("HOME", 0.95)

        self.assertEqual(intent.action, ACTION_ENTER_IDLE_REWARD)

    def test_弹框里点领取(self):
        engine = _engine(idle=True)
        self._到主城只剩挂机奖励(engine)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "HOME")

        intent = engine.step("IDLE_REWARD", 0.95)

        self.assertEqual(intent.action, ACTION_CLAIM_IDLE_REWARD)

    def test_恭喜获得用挂机奖励自己那个落点(self):
        engine = _engine(idle=True)
        self._到主城只剩挂机奖励(engine)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "HOME")
        _run(engine, "IDLE_REWARD")

        intent = engine.step("MINE_PURCHASE_REWARD", 0.95)

        self.assertEqual(intent.action, ACTION_CLOSE_IDLE_REWARD)

    def test_领过之后只剩关掉它(self):
        """那颗按钮领完就变灰，但程序不看颜色——点过一次就记下来。"""
        engine = _engine(idle=True)
        self._到主城只剩挂机奖励(engine)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "HOME")
        _run(engine, "IDLE_REWARD")
        _run(engine, "MINE_PURCHASE_REWARD")

        intent = engine.step("IDLE_REWARD", 0.95)

        self.assertEqual(intent.action, ACTION_CLOSE_IDLE_REWARD)

    def test_关掉之后回领地页(self):
        engine = _engine(idle=True)
        self._到主城只剩挂机奖励(engine)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "HOME")
        _run(engine, "IDLE_REWARD")
        _run(engine, "MINE_PURCHASE_REWARD")
        _run(engine, "IDLE_REWARD")

        intent = engine.step("HOME", 0.95)

        self.assertEqual(intent.action, ACTION_NAV_TERRITORY)

    def test_回到领地页这一轮就做完了(self):
        engine = _engine(idle=True)
        self._到主城只剩挂机奖励(engine)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "HOME")
        _run(engine, "IDLE_REWARD")
        _run(engine, "MINE_PURCHASE_REWARD")
        _run(engine, "IDLE_REWARD")
        _run(engine, "HOME")

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)

        self.assertIsNone(intent)
        self.assertTrue(engine.finished)

    def test_不做挂机奖励时首页也要自己走回去(self):
        """误落到首页是常态（点空了、动画中）。这一页现在归日常任务引擎管，
        它必须自己认得回领地页的路，否则绕道就永远结束不了。"""
        engine = _engine(idle=False)

        intent = engine.step("HOME", 0.95)

        self.assertEqual(intent.action, ACTION_NAV_TERRITORY)

    def test_点满预算就放弃这一轮(self):
        engine = _engine(idle=True)
        self._到主城只剩挂机奖励(engine)
        for _ in range(MAX_IDLE_ACTIONS + 2):
            _run(engine, "HOME")

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)

        self.assertIsNone(intent)
        self.assertTrue(engine.finished)


class 领取间隔Tests(unittest.TestCase):
    """矿的节奏是 30 分钟一轮，这两样是 120 分钟一次——**它们不该跟着矿跑**。"""

    def test_间隔没到就跳过(self):
        clock = _Clock()
        engine = _engine(clock=clock, arena=True, interval=120)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "ARENA")
        _run(engine, "ARENA")

        clock.advance(30)
        engine.reset_round()
        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_间隔到了就再领一次(self):
        clock = _Clock()
        engine = _engine(clock=clock, arena=True, interval=120)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)
        _run(engine, "ARENA")
        _run(engine, "ARENA")

        clock.advance(121)
        engine.reset_round()
        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_ARENA)

    def test_第一轮就该领_没有上一次(self):
        """刚开机时「上一次」是空的，那不等于「刚领过」。"""
        intent = _engine(arena=True).step("MAIN_CITY", 0.95, badge=MineBadge.NONE)

        self.assertEqual(intent.action, ACTION_ENTER_ARENA)

    def test_这一轮做不做在开轮时定下来(self):
        """中途翻脸会让一趟走到半截的支线卡在那儿。"""
        clock = _Clock()
        engine = _engine(clock=clock, arena=True, interval=120)
        _run(engine, "MAIN_CITY", badge=MineBadge.NONE)

        clock.advance(500)  # 中途时间跳了一大截，这一轮的判定不该跟着变
        intent = engine.step("ARENA", 0.95)

        self.assertEqual(intent.action, ACTION_CLAIM_ARENA_COIN)


class 与矿区互不干扰Tests(unittest.TestCase):
    def test_矿的恭喜获得还是用原来那个落点(self):
        """买罗盘/一键收矿弹出来的那个框，底下压着的是矿区页。"""
        engine = _engine(arena=True, idle=True)

        intent = engine.step("MINE_PURCHASE_REWARD", 0.95)

        self.assertEqual(intent.action, ACTION_CLOSE_PURCHASE_REWARD)

    def test_采矿关掉也照样领这两样(self):
        """`自动采矿` 与这两个开关互不隶属。整块日常还开着就得照做。"""
        engine = _engine(auto_mine=False, arena=True)

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)

        self.assertEqual(intent.action, ACTION_ENTER_ARENA)

    def test_三样都关就当场收工(self):
        engine = _engine(auto_mine=False, arena=False, idle=False)

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertIsNone(intent)
        self.assertTrue(engine.finished)


class 报告Tests(unittest.TestCase):
    """`--check` 与诊断页都要把这两个开关说出来。

    **关着也要说。** 这一节整节可缺，「配置里根本没这一节」与「配了但关着」
    看起来一模一样，而前者要去补一节配置、后者只要拨个开关。
    """

    def test_两样都关也说得出来(self):
        from wechat_helper.app import describe_claims

        text = describe_claims(
            {"自动领取竞技币": False, "自动领取挂机奖励": False, "领取间隔分钟": 120}
        )

        self.assertIn("关", text)

    def test_开着就说清是哪几样与多久一次(self):
        from wechat_helper.app import describe_claims

        text = describe_claims(
            {"自动领取竞技币": True, "自动领取挂机奖励": False, "领取间隔分钟": 240}
        )

        self.assertIn("竞技币", text)
        self.assertNotIn("挂机奖励", text)
        self.assertIn("240", text)

    def test_预检报告里这三项恒存在(self):
        """报的与配的一致，而不是断言使用者当前配了什么——配置是他天天在拨的。"""
        from wechat_helper.app import preflight_check
        from wechat_helper.config import load_runtime_config

        claims = load_runtime_config().daily_tasks.claims
        report = preflight_check()

        self.assertEqual(
            report["竞技场与挂机奖励"],
            {
                "自动领取竞技币": claims.arena_coin,
                "自动领取挂机奖励": claims.idle_reward,
                "领取间隔分钟": claims.interval_minutes,
            },
        )


if __name__ == "__main__":
    unittest.main()

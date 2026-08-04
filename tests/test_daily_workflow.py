# -*- coding: utf-8 -*-
"""日常任务状态机：主城 → 矿鼠之家 → 收矿 → 雇佣 → 回主城。

使用者描述的一轮是：

    「一键收矿之后，应该马上一键雇佣。一键雇佣后会有狂鼠动画，就可以直接离开。」

其中「一键雇佣」是两步：页面上那颗只是**打开弹框**，弹框里那颗才真正执行。
执行完就走——那 5~10 秒动画期间页面上的按钮还停在「一键雇佣」，回头再看一眼
就会把它再点一次、又把弹框开出来。

**这一段偏向跳过而不是暂停。** 矿区是可选日常，卡住不该让整个挂机停摆：认不出
就出去，等下一个间隔再来。这与合作模式「拿不准就暂停」刻意相反——那边停一次的
代价是人工按一次 F8，这边停一次的代价是整条挂机断掉，而收益只是一轮矿。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionKind, ActionOutcome
from wechat_helper.config import DailyTaskSettings, MineSettings
from wechat_helper.daily_workflow import (
    ACTION_COLLECT_ORE,
    ACTION_CONFIRM_HIRE,
    ACTION_ENTER_MINE,
    ACTION_LEAVE_MINE,
    ACTION_OPEN_HIRE,
    MAX_MINE_ACTIONS,
    DailyTaskEngine,
)
from wechat_helper.policy.mine_policy import MineAction, MineBadge, MineSnapshot
from wechat_helper.runtime import RuntimeController, RuntimeState


def _settings(**kwargs) -> DailyTaskSettings:
    mine = dict(
        auto_mine=True,
        check_interval_minutes=30,
        check_every_games=5,
        auto_buy_compass=False,
        daily_buy_quantity=0,
        gem_floor=500,
    )
    mine.update(kwargs)
    return DailyTaskSettings(enabled=True, mine=MineSettings(**mine))


def _engine(**kwargs) -> DailyTaskEngine:
    controller = RuntimeController()
    controller.start()
    return DailyTaskEngine(controller=controller, settings=_settings(**kwargs))


def _snapshot(button: MineAction | None) -> MineSnapshot:
    return MineSnapshot(button=button, button_point=(280, 890) if button else None)


def _run(engine: DailyTaskEngine, state: str, **kwargs):
    """走一帧并把结果回填成「已执行」——门控通过才推进状态。"""
    intent = engine.step(state, 0.95, **kwargs)
    if intent is not None:
        engine.notify_result(intent, ActionOutcome.EXECUTED)
    return intent


class MainCityBranchTests(unittest.TestCase):
    """站在主城，看气泡决定进不进去。"""

    def test_矿石气泡就点进矿鼠之家(self):
        intent = _engine().step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_罗盘气泡也点进去(self):
        intent = _engine().step("MAIN_CITY", 0.95, badge=MineBadge.COMPASS)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_没有气泡就直接算这一轮做完(self):
        """不进去也是一种「做完了」——省掉一次没意义的进出。"""
        engine = _engine()

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)

        self.assertIsNone(intent)
        self.assertTrue(engine.finished)

    def test_自动采矿关掉时主城什么都不做(self):
        engine = _engine(auto_mine=False)

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertIsNone(intent)
        self.assertTrue(engine.finished)


class MineHomeBranchTests(unittest.TestCase):
    """矿区页面：跟着底部那颗按钮走。"""

    def test_认出收矿按钮就点它(self):
        intent = _engine().step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT))

        self.assertEqual(intent.action, ACTION_COLLECT_ORE)
        self.assertIs(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (280, 890))

    def test_认出雇佣按钮就点它(self):
        intent = _engine().step("MINE_HOME", 0.95, mine=_snapshot(MineAction.HIRE))

        self.assertEqual(intent.action, ACTION_OPEN_HIRE)

    def test_没有按钮就点返回并算做完(self):
        engine = _engine()

        intent = _run(engine, "MINE_HOME", mine=_snapshot(None))

        self.assertEqual(intent.action, ACTION_LEAVE_MINE)
        self.assertTrue(engine.finished)

    def test_读不出快照也走人不暂停(self):
        """矿区是可选日常。这里暂停的代价是整条挂机断掉，收益只是一轮矿。"""
        controller = RuntimeController()
        controller.start()
        engine = DailyTaskEngine(controller=controller, settings=_settings())

        intent = engine.step("MINE_HOME", 0.95, mine=None)

        self.assertEqual(intent.action, ACTION_LEAVE_MINE)
        self.assertIs(controller.state, RuntimeState.RUNNING)


class HireDialogTests(unittest.TestCase):
    """弹框里那颗才真正执行雇佣。"""

    def test_弹框里点的是它自己那颗按钮(self):
        """页面上那颗只是把弹框打开。这里若改成「关掉弹框」，就会开→关→再开，
        永远雇不上一只矿鼠。"""
        intent = _engine().step("MINE_HIRE_DIALOG", 0.95)

        self.assertEqual(intent.action, ACTION_CONFIRM_HIRE)

    def test_雇完就走不再回头看按钮(self):
        """使用者原话：一键雇佣后会有狂鼠动画，就可以直接离开。

        动画那 5~10 秒里页面上的按钮还停在「一键雇佣」，回头再看一眼就会把它
        再点一次、又把弹框开出来。
        """
        engine = _engine()
        _run(engine, "MINE_HIRE_DIALOG")

        intent = _run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE))

        self.assertEqual(intent.action, ACTION_LEAVE_MINE)
        self.assertTrue(engine.finished)


class WholeRoundTests(unittest.TestCase):
    """一轮完整的顺序。"""

    def test_收完矿接着雇佣然后离开(self):
        """使用者原话：一键收矿之后，应该马上一键雇佣。

        顺序不是代码编排出来的——收完矿坑位空出来，按钮自己变成雇佣。
        """
        engine = _engine()
        走过 = []

        走过.append(_run(engine, "MAIN_CITY", badge=MineBadge.ORE).action)
        走过.append(_run(engine, "MINE_HOME", mine=_snapshot(MineAction.COLLECT)).action)
        走过.append(_run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE)).action)
        走过.append(_run(engine, "MINE_HIRE_DIALOG").action)
        走过.append(_run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE)).action)

        self.assertEqual(
            走过,
            [
                ACTION_ENTER_MINE,
                ACTION_COLLECT_ORE,
                ACTION_OPEN_HIRE,
                ACTION_CONFIRM_HIRE,
                ACTION_LEAVE_MINE,
            ],
        )
        self.assertTrue(engine.finished)

    def test_做完之后回到主城不再进去(self):
        """离开时落在主城，而气泡可能还没消（收矿动画、缓存）。不设这道闸的话
        会当场再进去一轮，无限循环。"""
        engine = _engine()
        _run(engine, "MINE_HOME", mine=_snapshot(None))

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertIsNone(intent)


class GuardRailTests(unittest.TestCase):
    """点不动的时候要停手。"""

    def test_一直点不动会到上限后强制离开(self):
        """罗盘用光时一键雇佣点了不会有反应，没有上限就会永远点下去。"""
        engine = _engine()
        for _ in range(MAX_MINE_ACTIONS):
            _run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE))

        intent = _run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE))

        self.assertEqual(intent.action, ACTION_LEAVE_MINE)
        self.assertTrue(engine.finished)

    def test_被门控拒绝的点击不计入上限(self):
        """与 `c5a9ccc` 那条同一原则：状态变更跟随**执行结果**，不跟随意图产生。

        拒绝也计数的话，窗口失焦几秒就能把预算耗光，然后什么都没做就走人。
        """
        engine = _engine()
        for _ in range(MAX_MINE_ACTIONS + 5):
            intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.HIRE))
            engine.notify_result(intent, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)

        intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.HIRE))

        self.assertEqual(intent.action, ACTION_OPEN_HIRE)
        self.assertFalse(engine.finished)

    def test_认不出的页面不产生任何动作(self):
        """交给既有的未知页面宽限逻辑，与合作模式一致。"""
        engine = _engine()

        self.assertIsNone(engine.step("BATTLE", 0.95))
        self.assertIsNone(engine.step("UNKNOWN", 0.0))


if __name__ == "__main__":
    unittest.main()

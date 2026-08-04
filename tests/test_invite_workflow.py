# -*- coding: utf-8 -*-
"""接受战斗邀请的状态机：挂件 → 弹框 → 接受 → 交给既有队员路线。

计数与放弃都在这里，纯判定在 `policy/invite_policy`。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionKind, ActionOutcome
from wechat_helper.invite_workflow import (
    ACTION_ACCEPT_INVITE,
    ACTION_CLOSE_BATTLE_INVITE,
    ACTION_OPEN_BATTLE_INVITE,
    INVITE_RETRY_SECONDS,
    InviteEngine,
)
from wechat_helper.policy.invite_policy import MAX_INVITE_ATTEMPTS, InviteSnapshot


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _有挂件() -> InviteSnapshot:
    return InviteSnapshot(widget_present=True, widget_point=(460, 660))


def _弹框(条数: int = 2) -> InviteSnapshot:
    return InviteSnapshot(
        accept_points=tuple((420, 265 + i * 163) for i in range(条数)),
        close_point=(520, 145),
    )


def _engine(clock=None) -> InviteEngine:
    return InviteEngine(clock=clock or _Clock())


def _执行(engine: InviteEngine, intent) -> None:
    """把意图当成真的执行成功了回填一次。"""
    engine.notify_result(intent, ActionOutcome.EXECUTED)


class 一条正常路径Tests(unittest.TestCase):
    def test_看见挂件就去开弹框(self):
        engine = _engine()

        intent = engine.step("HOME", 0.95, snapshot=_有挂件())

        self.assertEqual(intent.action, ACTION_OPEN_BATTLE_INVITE)
        self.assertEqual(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (460, 660))

    def test_弹框里接第一条(self):
        engine = _engine()

        intent = engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框())

        self.assertEqual(intent.action, ACTION_ACCEPT_INVITE)
        self.assertEqual(intent.point, (420, 265), msg="第一条在最上面")

    def test_接完落到队员等待页就交出去(self):
        """那一页在盲区名单里，本引擎不再插手，既有队员路线接管。"""
        engine = _engine()

        self.assertIsNone(engine.step("MEMBER_WAITING", 0.95, snapshot=_有挂件()))

    def test_没有挂件就什么都不做(self):
        engine = _engine()

        self.assertIsNone(engine.step("HOME", 0.95, snapshot=InviteSnapshot()))


class 点了没反应就放弃本轮Tests(unittest.TestCase):
    """队伍已满、邀请过期，或挂件底下压着别的弹框。

    没有这道闸的表现是反复点同一个「接受」；而挂件那一路更隐蔽——点下去落在
    弹框外面把它关掉，下一帧再点，永远循环，日志上看不出异常。
    """

    def test_接受点满次数改成关掉弹框(self):
        engine = _engine()

        for _ in range(MAX_INVITE_ATTEMPTS):
            intent = engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框())
            self.assertEqual(intent.action, ACTION_ACCEPT_INVITE)
            _执行(engine, intent)

        intent = engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框())

        self.assertEqual(intent.action, ACTION_CLOSE_BATTLE_INVITE)

    def test_点挂件点满次数就彻底停手(self):
        engine = _engine()

        for _ in range(MAX_INVITE_ATTEMPTS):
            _执行(engine, engine.step("HOME", 0.95, snapshot=_有挂件()))

        self.assertIsNone(engine.step("HOME", 0.95, snapshot=_有挂件()))

    def test_只按执行结果计数_被门控拒绝的不算(self):
        """意图产生就计数等于假定动作必然成功。

        窗口失焦几秒就能把次数耗光，然后什么都没做就放弃——这个坑本项目在矿区
        那边已经踩过一次（`c5a9ccc`）。
        """
        engine = _engine()

        for _ in range(MAX_INVITE_ATTEMPTS * 2):
            intent = engine.step("HOME", 0.95, snapshot=_有挂件())
            self.assertIsNotNone(intent)
            engine.notify_result(intent, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)

    def test_演练模式也照样计数(self):
        """dry_run 下动作确实「发生」了，只是没发真输入。不计数会让演练永远停不下来。"""
        engine = _engine()

        for _ in range(MAX_INVITE_ATTEMPTS):
            engine.notify_result(
                engine.step("HOME", 0.95, snapshot=_有挂件()), ActionOutcome.DRY_RUN
            )

        self.assertIsNone(engine.step("HOME", 0.95, snapshot=_有挂件()))

    def test_歇一阵之后重新开一轮(self):
        """放弃是「这一轮不试了」，不是「这次运行不再接邀请」。"""
        clock = _Clock()
        engine = _engine(clock)
        for _ in range(MAX_INVITE_ATTEMPTS):
            _执行(engine, engine.step("HOME", 0.95, snapshot=_有挂件()))
        self.assertIsNone(engine.step("HOME", 0.95, snapshot=_有挂件()))

        clock.now += INVITE_RETRY_SECONDS + 1

        intent = engine.step("HOME", 0.95, snapshot=_有挂件())
        self.assertEqual(intent.action, ACTION_OPEN_BATTLE_INVITE)


class 打满局数就不接Tests(unittest.TestCase):
    class _满了:
        reached_limit = True

        def describe(self) -> str:
            return "10/10"

    def test_打满了不开弹框(self):
        engine = InviteEngine(clock=_Clock(), daily_progress=self._满了())

        self.assertIsNone(engine.step("HOME", 0.95, snapshot=_有挂件()))

    def test_打满了把已经开着的弹框关掉(self):
        engine = InviteEngine(clock=_Clock(), daily_progress=self._满了())

        intent = engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框())

        self.assertEqual(intent.action, ACTION_CLOSE_BATTLE_INVITE)


class 接了之后要说一句Tests(unittest.TestCase):
    """本期不按难度筛选，接第一条——**可能被拉进没勾的层**。

    这是个有后果的决定，必须说出来。静默跳过是本项目一直在防的失效模式。
    """

    def test_接受时日志里说明没做难度筛选(self):
        engine = _engine()

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框())

        self.assertTrue(
            any("难度" in line for line in caught.output),
            msg=f"日志里要说清本期不按难度筛选：{caught.output}",
        )


if __name__ == "__main__":
    unittest.main()

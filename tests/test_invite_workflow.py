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


def _弹框带层名(层名: tuple) -> InviteSnapshot:
    """每一条都带上读出来的层名。`None` 表示那一条读不出来。"""
    return InviteSnapshot(
        accept_points=tuple((420, 265 + i * 163) for i in range(len(层名))),
        layers=tuple(层名),
        close_point=(520, 145),
    )


def _engine(clock=None, wanted=()) -> InviteEngine:
    return InviteEngine(clock=clock or _Clock(), wanted_layers=wanted)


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
    """**接的是哪一层必须说出来。**

    这是个有后果的决定（这一局就打那层），而「筛选到底生没生效」光看动作分不出来
    ——静默跳过一个有后果的决定，正是本项目一直在防的失效模式。
    """

    def test_不限难度时说清是不限(self):
        engine = _engine()

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框())

        self.assertTrue(
            any("不限难度" in line for line in caught.output),
            msg=f"一层都没勾时要说清「不限难度」：{caught.output}",
        )

    def test_按难度接时说清接的哪一层(self):
        engine = _engine(wanted=("第12层",))
        snapshot = _弹框带层名(("彩虹3层", "第12层"))

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=snapshot)

        self.assertTrue(
            any("第12层" in line for line in caught.output),
            msg=f"要说清接的是哪一层：{caught.output}",
        )


class 被外部条件挡住时说什么Tests(unittest.TestCase):
    """实机 2026-08-09 19:52~20:14 连喊了七次：

        INFO 19:52:07 这一轮邀请点了 0 下仍没进队，先放下，60 秒后再看——多半是队伍已满或邀请过期
        INFO 19:56:21 （同上）
        …

    **「0 下」就说明这句话是错的**——一下都没点过，何来「队伍已满」。真实原因是
    体力不够（或今日局数满），而那句固定文案把排查引向了完全无关的方向。

    两件事要分开：
    - **说法**：一下都没点过时，不许套「点了没反应」那套话；
    - **频率**：体力要等几十分钟、局数要等到明天，60 秒重试一次只是把同一句话
      再喊一遍。这类条件说一次就够，等它自己变。
    """

    class _体力不够:
        def verdict(self):
            from wechat_helper.policy.stamina_policy import StaminaVerdict

            return StaminaVerdict(
                points=8, can_match=False, can_claim_double=False,
                missing=12, wait_seconds=4320,
            )

    class _体力够:
        def verdict(self):
            from wechat_helper.policy.stamina_policy import StaminaVerdict

            return StaminaVerdict(
                points=60, can_match=True, can_claim_double=True,
                missing=0, wait_seconds=0,
            )

    def _挂件(self):
        return InviteSnapshot(widget_present=True, widget_point=(520, 700))

    def test_体力不够时说的是体力(self):
        engine = InviteEngine(clock=_Clock(), stamina=self._体力不够())

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            engine.step("COOP_IDLE", 0.95, snapshot=self._挂件())

        joined = "\n".join(caught.output)
        self.assertIn("体力", joined)
        self.assertNotIn("队伍已满", joined, msg=f"一下都没点过，不能这么说：{joined}")

    def test_同一个原因只说一次(self):
        """体力要等几十分钟，每分钟喊一遍等于把日志冲掉。"""
        engine = InviteEngine(clock=_Clock(), stamina=self._体力不够())

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            for _ in range(20):
                engine.step("COOP_IDLE", 0.95, snapshot=self._挂件())

        self.assertEqual(len(caught.output), 1, msg=f"说了 {len(caught.output)} 次")

    def test_条件解除再被挡住时重新说(self):
        """不重新说的话，第二次断供就成了一片空白。"""
        stamina = self._体力不够()
        engine = InviteEngine(clock=_Clock(), stamina=stamina)
        engine.step("COOP_IDLE", 0.95, snapshot=self._挂件())

        engine._stamina = self._体力够()  # noqa: SLF001 - 体力恢复了
        engine.step("COOP_IDLE", 0.95, snapshot=self._挂件())
        engine._stamina = stamina  # noqa: SLF001 - 又打空了

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            engine.step("COOP_IDLE", 0.95, snapshot=self._挂件())

        self.assertTrue(any("体力" in line for line in caught.output))

    def test_挡住时不进入六十秒重试(self):
        """那个计时器是给「点了没反应」用的：列表几秒刷新一轮，值得再试。
        体力等的是几十分钟，重试只是空转。"""
        engine = InviteEngine(clock=_Clock(), stamina=self._体力不够())

        engine.step("COOP_IDLE", 0.95, snapshot=self._挂件())

        self.assertIsNone(engine._gave_up_at)  # noqa: SLF001

    def test_真的点满了才说点了几下(self):
        """这条路没坏，别在修上面那条时把它一起改掉。"""
        engine = _engine()
        for _ in range(MAX_INVITE_ATTEMPTS):
            intent = engine.step("COOP_IDLE", 0.95, snapshot=self._挂件())
            _执行(engine, intent)

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            engine.step("COOP_IDLE", 0.95, snapshot=self._挂件())

        self.assertTrue(
            any(f"点了 {MAX_INVITE_ATTEMPTS} 下" in line for line in caught.output),
            msg=f"{caught.output}",
        )

    def test_关弹框时不重复说两遍(self):
        """`关掉战斗邀请弹框：…` 已经带着理由了，紧接着再来一句猜出来的更糟。"""
        engine = InviteEngine(clock=_Clock(), stamina=self._体力不够())

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框())

        self.assertEqual(len(caught.output), 1, msg=f"{caught.output}")
        self.assertIn("体力", caught.output[0])


class 按难度筛选Tests(unittest.TestCase):
    """**复用队员那份难度层名单**（使用者拍板）：接邀请就是以队员身份开打。"""

    def test_只接勾了的那一层(self):
        engine = _engine(wanted=("第12层",))
        snapshot = _弹框带层名(("彩虹3层", "第12层"))

        intent = engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=snapshot)

        self.assertEqual(intent.action, ACTION_ACCEPT_INVITE)
        # **点的必须是第 2 条**。判定与落点各算各的话，会在筛选真生效的那天
        # 悄悄错位——而错位的结果正是「接了一条被筛掉的」。
        self.assertEqual(intent.point, snapshot.accept_points[1])

    def test_一条都不合就关掉弹框(self):
        engine = _engine(wanted=("第12层",))

        intent = engine.step(
            "BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框带层名(("彩虹3层", "第7层"))
        )

        self.assertEqual(intent.action, ACTION_CLOSE_BATTLE_INVITE)

    def test_层数读不出就跳过那一条(self):
        """筛选的本意就是「只进勾了的层」，读不出还接等于筛选形同虚设。"""
        engine = _engine(wanted=("第12层",))
        snapshot = _弹框带层名((None, "第12层"))

        intent = engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=snapshot)

        self.assertEqual(intent.point, snapshot.accept_points[1])

    def test_全都读不出就关掉(self):
        engine = _engine(wanted=("第12层",))

        intent = engine.step(
            "BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框带层名((None, None))
        )

        self.assertEqual(intent.action, ACTION_CLOSE_BATTLE_INVITE)

    def test_一层都不勾就照旧接第一条(self):
        """与队员路线「勾了 `[]` 就是我要不限」同一条。"""
        engine = _engine(wanted=())
        snapshot = _弹框带层名(("彩虹3层", "第7层"))

        intent = engine.step("BATTLE_INVITE_DIALOG", 0.95, snapshot=snapshot)

        self.assertEqual(intent.point, snapshot.accept_points[0])

    def test_筛掉了要与没人邀请分开说(self):
        """两件事要采取的行动完全相反：一个是放宽勾选，一个是等下一波。"""
        engine = _engine(wanted=("第12层",))

        with self.assertLogs("wechat_helper.invite_workflow", level="INFO") as caught:
            engine.step(
                "BATTLE_INVITE_DIALOG", 0.95, snapshot=_弹框带层名(("彩虹3层", "第7层"))
            )

        joined = "\n".join(caught.output)
        self.assertIn("不在勾选的层里", joined)
        self.assertIn("彩虹3层", joined, msg=f"要说出看见了哪几层：{joined}")


if __name__ == "__main__":
    unittest.main()

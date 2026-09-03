# -*- coding: utf-8 -*-
"""抢队节奏：连点几下「加入」就歇、歇多久。

## 为什么把这两个数开出来

它们原先是 `team_workflow` 的模块常量（5 次 / 20 秒）。那道闸本身是必要的——实机
2026-08-06 16:56 连点 11 次「加入」之后游戏窗口没了，对一个**完全没有反馈**的操作
死缠就该收手。但「多积极算合适」是打法偏好：列表几秒刷新一轮，抢不到队的人想点得
勤一点，而这件事程序自己判断不了。

## 下限为什么不是 0 秒

休息 0 秒等于把闸拆掉：点满就立刻清零重来，与「永远点下去」没有区别，而那正是
这道闸当初要挡的形态。所以下限取 3 秒——**能配的最积极姿势也仍然是一道闸**。

## 缺整节要沿用旧值

「新加的配置节一律可缺省」是升级路径本身（见 `paths.py` 与打包那一节）：朋友把旧
`config/` 复制进新文件夹就该能跑。缺省时必须与这个功能上线之前**逐字相同**。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests._live_config import live_user_payload
from wechat_helper import team_workflow
from wechat_helper.config import ConfigError, load_runtime_config

_ROOT = Path(__file__).resolve().parents[1]
_RUNTIME = _ROOT / "config" / "runtime.json"


def _load(节: object | None, *, 带节: bool = True):
    """写一份用户设置（可选地带上「抢队节奏」），走真正的 `load_runtime_config`。"""
    payload = live_user_payload()
    if 带节:
        payload["合作模式"]["队员"]["抢队节奏"] = 节
    else:
        payload["合作模式"]["队员"].pop("抢队节奏", None)

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return load_runtime_config(_RUNTIME, user_path=path)


class 配置Tests(unittest.TestCase):
    def test_整节缺省时沿用出厂那两个数(self) -> None:
        """升级路径：旧配置直接复制进新版本就该能跑，行为与上线前逐字相同。"""
        config = _load(None, 带节=False)

        self.assertEqual(team_workflow.MAX_JOIN_ATTEMPTS, config.join_pace.attempts)
        self.assertEqual(team_workflow.JOIN_RETRY_SECONDS, config.join_pace.rest_seconds)

    def test_配了就按配的来(self) -> None:
        config = _load({"连点几下没进队就歇": 10, "歇多少秒再抢": 8})

        self.assertEqual(10, config.join_pace.attempts)
        self.assertEqual(8.0, config.join_pace.rest_seconds)

    def test_次数下限是1(self) -> None:
        with self.assertRaises(ConfigError) as 报错:
            _load({"连点几下没进队就歇": 0, "歇多少秒再抢": 8})

        # 报错要用**文件里那个中文名**：看到内部字段名的人得先知道它对应哪一项。
        self.assertIn("连点几下没进队就歇", str(报错.exception))

    def test_次数有上限(self) -> None:
        """上限挡的是「配了个大数等于没有闸」——那正是这道闸要防的形态。"""
        with self.assertRaises(ConfigError):
            _load({"连点几下没进队就歇": 21, "歇多少秒再抢": 8})

    def test_休息不能是0秒(self) -> None:
        """0 秒 = 点满立刻重来 = 闸被拆掉，见模块说明。"""
        with self.assertRaises(ConfigError) as 报错:
            _load({"连点几下没进队就歇": 10, "歇多少秒再抢": 0})

        self.assertIn("歇多少秒再抢", str(报错.exception))

    def test_写错类型不放过(self) -> None:
        """静默当成默认值的话，人明明配了却不生效，且没有任何提示。"""
        with self.assertRaises(ConfigError):
            _load({"连点几下没进队就歇": "十", "歇多少秒再抢": 8})

    def test_少写一项就报错(self) -> None:
        """半吊子状态要人同时记住默认值才拼得出「到底配成什么样」。"""
        with self.assertRaises(ConfigError):
            _load({"连点几下没进队就歇": 10})


class 引擎Tests(unittest.TestCase):
    """引擎要按**注入的**值走，不是照着模块常量走。

    漏接的表现很安静：配置里改成 10，日志里也印着 10，实际仍然点 5 下就歇——
    与 `merge_rules` 写死队长那次同一种形态（校验照过、日志照样安静）。
    """

    def _engine(self, *, attempts, rest, clock):
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.config import TeamMode
        from wechat_helper.team_workflow import TeamWorkflowEngine

        controller = RuntimeController()
        controller.start()
        return TeamWorkflowEngine(
            controller=controller,
            clock=clock,
            team_mode=TeamMode.MEMBER_JOIN,
            min_confidence=0.6,
            difficulty_layers=(),
            join_attempts=attempts,
            join_rest_seconds=rest,
        )

    def _spam(self, engine, times):
        from tests.test_member_workflow import _snapshot
        from wechat_helper.actions import ActionOutcome

        for _ in range(times):
            intent = engine.step(
                "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))
            )
            if intent is not None:
                engine.notify_result(intent, ActionOutcome.EXECUTED)

    def _clock(self):
        class 表:
            now = 0.0

            def __call__(self):
                return self.now

        return 表()

    def test_按配的次数收手(self) -> None:
        from tests.test_member_workflow import _snapshot

        engine = self._engine(attempts=2, rest=5.0, clock=self._clock())

        self._spam(engine, 2)
        after = engine.step(
            "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))
        )

        self.assertIsNone(after, msg="配了 2 次就该在第 2 下之后收手")

    def test_按配的秒数恢复(self) -> None:
        from tests.test_member_workflow import _snapshot

        clock = self._clock()
        engine = self._engine(attempts=2, rest=5.0, clock=clock)
        self._spam(engine, 2)

        clock.now += 4.0
        self.assertIsNone(
            engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))),
            msg="还没歇够就不该再点",
        )

        clock.now += 2.0
        self.assertIsNotNone(
            engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))),
            msg="歇够了要接着抢",
        )

    def test_收手那句话印的是配的数(self) -> None:
        """日志印常量而实际按配置走的话，对着日志根本复现不出行为。"""
        engine = self._engine(attempts=2, rest=5.0, clock=self._clock())

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._spam(engine, 3)

        文本 = str(captured.output)
        self.assertIn("2 下", 文本)
        self.assertIn("5 秒", 文本)

    def test_不传就还是老样子(self) -> None:
        """直接构造引擎的老调用方不该因为多了两个参数就改行为。"""
        from tests.test_member_workflow import _engine, _snapshot
        from wechat_helper.actions import ActionOutcome

        clock = self._clock()
        engine = _engine(layers=(), clock=clock)
        for _ in range(team_workflow.MAX_JOIN_ATTEMPTS):
            intent = engine.step(
                "RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806))
            )
            engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertIsNone(
            engine.step("RECRUIT_CHANNEL", 0.95, recruit=_snapshot(join_point=(312, 806)))
        )


class 装配Tests(unittest.TestCase):
    """**漏接一项时校验照过、日志照样安静**，只有白盒测试拦得住——`merge_rules`
    写死队长那次就是这么跑到实机上去的。"""

    def test_装配层把配置传给了引擎(self) -> None:
        from dataclasses import replace

        from wechat_helper.config import JoinPace
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        config = replace(
            load_runtime_config(), join_pace=JoinPace(attempts=9, rest_seconds=7.0)
        )
        runner = AutomationRunner.build(RuntimeController(), runtime_config=config)
        team = runner._engine._team

        self.assertEqual(9, team._join_attempts_limit)
        self.assertEqual(7.0, team._join_rest_seconds)


class 报告Tests(unittest.TestCase):
    def test_check_把抢队节奏说出来(self) -> None:
        """有后果的设置要说得出来（与「未勾任何层 = 不限难度」同类）：
        配得太狠时人得有个地方看得见自己配了什么。"""
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from wechat_helper import app

        report = app.preflight_check()
        # **不许自己塞 `play_as_member`**：第一版就是这么写的，于是
        # `preflight_check` 根本没放这个键这件事被遮住了，打包版实测那一行
        # 一个字都没印出来。测试通过的理由必须是对的。
        self.assertIn("play_as_member", report, "报告里要有这个键，那行才打得出来")
        self.assertIn("抢队节奏", report)
        # **只翻这一个开关，报告里那一项原样用**。第一版连值也自己塞了个二元组，
        # 于是加上「点击速度」变成三元组时，测试与实现是分别错开的——而实现那边
        # 的错要到实机才看得见。
        报的 = report["抢队节奏"]
        self.assertEqual(3, len(报的), "次数、秒数、速度三样都要在报告里")
        report["play_as_member"] = True

        buffer = io.StringIO()
        with mock.patch.object(app, "preflight_check", return_value=report):
            with redirect_stdout(buffer):
                app.main(["--check"])

        输出 = buffer.getvalue()
        self.assertIn("抢队节奏", 输出)
        self.assertIn(str(报的[0]), 输出)
        self.assertIn(str(报的[2]), 输出, "点击速度那一档也要说出来")


class 点击速度Tests(unittest.TestCase):
    """快 / 中 / 慢：**只对「加入」这一颗按钮生效**，而且是基本页那个值的倍率。

    ## 为什么是倍率而不是另一张绝对值表

    「点击后等待」是全局唯一的基准，再写一张 400/800/1600 的表就有了第二份权威，
    改了基本页却发现抢队不跟着变——而两者谁说了算，配置里看不出来。倍率还让
    「中」= 倍率 1.0 = **与这个功能上线前逐字相同**，升级路径是白送的。

    ## 快档的实际收益比看上去小

    真正卡住上限的是 `action_cooldown_seconds`（0.5 秒，**按动作名**算）：同一颗
    「加入」两次之间再快也得隔半秒，早到的那一下会被门控以 `rejected_cooldown`
    挡掉（好在门控拒绝不吃点击预算）。所以 800~1600 → 400~800 是从约 0.95 秒缩到
    约 0.65 秒，不是快一倍。
    """

    def test_缺这一项时是中档(self) -> None:
        """今天写好的配置只有两项，升级后必须逐字不变。"""
        config = _load({"连点几下没进队就歇": 10, "歇多少秒再抢": 8})

        self.assertEqual("中", config.join_pace.click_speed)
        self.assertEqual(1.0, config.join_pace.delay_scale)

    def test_三档都认(self) -> None:
        for 名字, 倍率 in (("快", 0.5), ("中", 1.0), ("慢", 2.0)):
            with self.subTest(档=名字):
                config = _load(
                    {"连点几下没进队就歇": 10, "歇多少秒再抢": 8, "点击速度": 名字}
                )
                self.assertEqual(倍率, config.join_pace.delay_scale)

    def test_写了别的字就报错(self) -> None:
        """静默当成中档的话，人配了「极快」却毫无变化，且没有任何提示。"""
        with self.assertRaises(ConfigError) as 报错:
            _load({"连点几下没进队就歇": 10, "歇多少秒再抢": 8, "点击速度": "极快"})

        self.assertIn("点击速度", str(报错.exception))

    def test_快档只缩短加入那一颗(self) -> None:
        from wechat_helper.team_workflow import ACTION_JOIN_TEAM

        config = _load({"连点几下没进队就歇": 10, "歇多少秒再抢": 8, "点击速度": "快"})
        低 = config.post_action_delay_min_ms / 1000.0
        高 = config.post_action_delay_max_ms / 1000.0

        for _ in range(20):
            加入 = config.next_post_action_delay_seconds(ACTION_JOIN_TEAM)
            别的 = config.next_post_action_delay_seconds("左下返回箭头")
            self.assertTrue(低 * 0.5 <= 加入 <= 高 * 0.5, f"加入这一下应减半，实际 {加入}")
            self.assertTrue(低 <= 别的 <= 高, f"别处点击不该受影响，实际 {别的}")

    def test_不传动作时按原样(self) -> None:
        """老调用方（没传动作名的）行为一字不变。"""
        config = _load({"连点几下没进队就歇": 10, "歇多少秒再抢": 8, "点击速度": "快"})

        for _ in range(20):
            值 = config.next_post_action_delay_seconds()
            self.assertTrue(
                config.post_action_delay_min_ms / 1000.0
                <= 值
                <= config.post_action_delay_max_ms / 1000.0
            )


class 两个入口Tests(unittest.TestCase):
    """**两条主循环都要把「刚点的是哪个动作」传进去。**

    控制台入口与配置界面各有一个 `while`，各自 sleep 一次——这两处历来是最容易
    漂移的地方（「界面里安静、命令行里刷屏」那一类）。漏掉一处的表现是：在那个
    入口下速度档完全不生效，而日志、配置、`--check` 全都显示配着「快」。
    """

    def _源码(self, 相对路径: str) -> str:
        return (Path(__file__).resolve().parents[1] / 相对路径).read_text(encoding="utf-8")

    def test_两处都带着动作名调用(self) -> None:
        import re

        for 路径 in ("wechat_helper/app.py", "wechat_helper/ui/worker.py"):
            with self.subTest(文件=路径):
                调用 = re.findall(
                    r"next_post_action_delay_seconds\(([^)]*)\)", self._源码(路径)
                )
                self.assertTrue(调用, f"{路径} 里没找到这个调用")
                for 实参 in 调用:
                    self.assertTrue(
                        实参.strip(), f"{路径} 调用时没传动作名，速度档在这个入口不生效"
                    )


if __name__ == "__main__":
    unittest.main()

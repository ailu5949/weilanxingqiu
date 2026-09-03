# -*- coding: utf-8 -*-
"""坐骑技能为什么**没**放，必须说出来（结果通道，不是明细）。

## 由来（实机 2026-08-26）

使用者报「仙人天降配了第 7 波，每局都没放」。查下来程序**行为完全正确**：游戏
规则是「用掉前一个，后一个的图标才出现」，而配置里排在它前面的「幽冥践踏」配的
是第 10 波——于是仙人天降在这一局里物理上不可能露面。80 张实机战斗帧里它一次
都没出现过，正是这个原因。

**坏的是日志里一个字都没有。** 引擎只在**真的放出去**时记一句，没放的那一路
一声不响；runner 那句带分数的明细又默认关着。使用者看到的就是「配了没反应」，
而唯一能解释它的那句话不存在。

分界线与 `_log_wait_once` 的 `important` 一样：**不是「频繁不频繁」，是「它解释
的是不是整个程序为什么不动」**。

## 每次图标变化说一句

图标会停几百帧，每帧一句是刷屏；图标一换说明队列往前走了一格，那一刻才是新信息。
一局最多四个技能，所以最多四句。
"""
from __future__ import annotations

import logging
import unittest

from wechat_helper.log_detail import set_verbose
from wechat_helper.policy.battle_policy import BattleSnapshot
from wechat_helper.runtime import RuntimeController
from wechat_helper.team_workflow import TeamMode, TeamWorkflowEngine

#: **别人也没到点**的一份表——否则「挡着别人就提前放」那条会让它当场放掉，
#: 而这一组要测的是「等着的时候说什么」。
_PLAN = {"幽冥践踏": 10, "仙人天降": 7}


def _engine(plan=None) -> TeamWorkflowEngine:
    controller = RuntimeController()
    controller.start()
    return TeamWorkflowEngine(
        controller=controller,
        team_mode=TeamMode.MEMBER_JOIN,
        mount_plan=_PLAN if plan is None else plan,
        slot_point=lambda index: (100 + index, 200),
    )


def _battle(**overrides) -> BattleSnapshot:
    base = dict(
        hero_count=6,
        unlocked_slots=8,
        occupied_slots=6,
        can_afford_summon=False,
        can_afford_upgrade=False,
        min_heroes_on_board=5,
        mount_point=(548, 607),
    )
    base.update(overrides)
    return BattleSnapshot(**base)


class 说明为什么没放Tests(unittest.TestCase):
    def setUp(self) -> None:
        # 精简模式（明细关掉）——这一组要证明的正是「关着也说得出来」。
        set_verbose(False)
        self.addCleanup(set_verbose, True)
        self._engine = _engine()

    def _step(self, **overrides):
        battle = _battle(**overrides)
        self._engine.step("BATTLE", 0.99, battle=battle)
        return self._engine.step("BATTLE", 0.99, battle=battle)

    def _坐骑日志(self, captured) -> list[str]:
        return [line for line in captured.output if "坐骑" in line]

    def test_波次没到时说清在等谁(self) -> None:
        """**这一句就是使用者当时唯一需要的那句话。**"""
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._step(mount_skill="幽冥践踏", wave=3)

        文本 = str(self._坐骑日志(captured))
        self.assertIn("幽冥践踏", 文本)
        self.assertIn("10", 文本, "要说清它配的是第几波")
        self.assertIn("3", 文本, "也要说清现在第几波")

    def test_同一个图标只说一次(self) -> None:
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._step(mount_skill="幽冥践踏", wave=3)
            self._step(mount_skill="幽冥践踏", wave=4)
            self._step(mount_skill="幽冥践踏", wave=5)

        self.assertEqual(1, len(self._坐骑日志(captured)))

    def test_图标换了再说一次(self) -> None:
        """换图标 = 队列往前走了一格，是新信息。"""
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._step(mount_skill="幽冥践踏", wave=3)
            self._step(mount_skill="仙人天降", wave=3)

        self.assertEqual(2, len(self._坐骑日志(captured)))

    def test_没给它配波次时点名(self) -> None:
        """**这是最糟的一种**：没配的技能永远不放，排在它后面的全部轮不到。"""
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._step(mount_skill="雄鹦出击", wave=3)

        文本 = str(self._坐骑日志(captured))
        self.assertIn("雄鹦出击", 文本)
        self.assertIn("没配", 文本)

    def test_波次读不出时要说是波次读不出(self) -> None:
        """**这一条是实机 2026-08-28 那次「一条日志都没有」的直接修复。**

        原先这里断言的是「读不出就什么都不说」，理由写的是「硬说一句『当前第 None 波』
        只会误导」。前半句对、后半句把结论带偏了：不该编造波次，但**必须说「波次
        读不出」**——那正是使用者唯一需要的那句话。

        实机后果：使用者打完第 7 波，日志里坐骑相关**一行都没有**，三个版本的排查
        全落空，因为我加的两条日志都卡在同一句 `if wave is None: return` 上。
        """
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._step(mount_skill="幽冥践踏", wave=None)

        文本 = str(self._坐骑日志(captured))
        self.assertIn("幽冥践踏", 文本)
        self.assertIn("波次", 文本)
        self.assertNotIn("None", 文本, "不许把 None 印成波次")

    def test_两边都读不出也要说(self) -> None:
        engine = _engine({"仙人天降": 7})
        battle = _battle(mount_skill=None, wave=None)

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            engine.step("BATTLE", 0.99, battle=battle)
            engine.step("BATTLE", 0.99, battle=battle)

        文本 = str([l for l in captured.output if "坐骑" in l])
        self.assertIn("仙人天降", 文本, "要点名还差哪个没放")

    def test_真的放出去那一句照旧(self) -> None:
        """原来就有的那句不能被这次改动挤掉。"""
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._step(mount_skill="仙人天降", wave=7)

        self.assertTrue(
            any("放坐骑技能" in line for line in captured.output),
            f"实际：{captured.output}",
        )


    def test_下一局重新说(self) -> None:
        """跨局要重说：人看的是**这一局**的日志，上一局说过不算数。

        与「本局已发布招募」那些幂等标记同一个机制（`reset_session`）。
        """
        self._step(mount_skill="幽冥践踏", wave=3)
        self._engine.reset_session()

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._step(mount_skill="幽冥践踏", wave=3)

        self.assertEqual(1, len(self._坐骑日志(captured)))


class 图标认不出也要说Tests(unittest.TestCase):
    """**「认不出图标」与「四个都放完了」原先长得一模一样：都是一声不响。**

    实机 2026-08-28：使用者第三次报「仙人天降没放」，而他按游戏顺序递增配的波次
    本该正常工作。最可疑的是那个图标压根没被认出来——84 张实机战斗帧里喜从天降、
    雄鹦出击、幽冥践踏都出现过，**仙人天降一次都没有**，而它的图标模板从来没在
    非取材帧上验证过。

    可那时程序什么都不会说：`skill is None` 直接 return。于是使用者只能反复来问，
    而日志里没有任何线索——这正是本项目一再强调的静默失效。

    **只在「这一局还有没放的技能」时说**：四个都放完之后右侧本来就没有图标，
    那时每局喊一句是纯噪声。
    """

    def setUp(self) -> None:
        set_verbose(False)
        self.addCleanup(set_verbose, True)

    def test_有技能没放却看不到图标要说一句(self) -> None:
        engine = _engine({"仙人天降": 7})
        battle = _battle(mount_skill=None, wave=8)

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            engine.step("BATTLE", 0.99, battle=battle)
            engine.step("BATTLE", 0.99, battle=battle)

        文本 = str([l for l in captured.output if "坐骑" in l])
        self.assertIn("认不出", 文本)
        self.assertIn("仙人天降", 文本, "要点名还差哪个技能没放")

    def test_全放完之后不再啰嗦(self) -> None:
        """四个都放完，右侧本来就没有图标——那时说什么都是噪声。"""
        engine = _engine({"雄鹦出击": 4})
        放 = _battle(mount_skill="雄鹦出击", wave=4)
        engine.step("BATTLE", 0.99, battle=放)
        intent = engine.step("BATTLE", 0.99, battle=放)
        from wechat_helper.actions import ActionOutcome
        engine.notify_result(intent, ActionOutcome.EXECUTED)

        import logging
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            engine.step("BATTLE", 0.99, battle=_battle(mount_skill=None, wave=9))
            logging.getLogger("wechat_helper").info("占位")

        self.assertEqual([], [l for l in captured.output if "认不出" in l])

    def test_每局只说一次(self) -> None:
        engine = _engine({"仙人天降": 7})
        battle = _battle(mount_skill=None, wave=8)

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            for _ in range(4):
                engine.step("BATTLE", 0.99, battle=battle)

        self.assertEqual(1, len([l for l in captured.output if "认不出" in l]))


class 提前放要说清Tests(unittest.TestCase):
    """挡着别人而提前放掉时，**日志不能印那句「配置第 N 波起」**——那与事实不符。

    实机场景：`幽冥践踏` 配第 10 波，第 7 波就被放掉了（因为它挡着配第 7 波的
    `仙人天降`）。日志要是仍写「配置第 10 波起」，人对着日志会以为程序读错了配置。
    """

    def setUp(self) -> None:
        set_verbose(False)
        self.addCleanup(set_verbose, True)
        self._engine = _engine({"幽冥践踏": 10, "仙人天降": 7})

    def test_说明是提前放以及为什么(self) -> None:
        battle = _battle(mount_skill="幽冥践踏", wave=7)
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._engine.step("BATTLE", 0.99, battle=battle)
            self._engine.step("BATTLE", 0.99, battle=battle)

        文本 = str([l for l in captured.output if "坐骑" in l])
        self.assertIn("提前", 文本)
        self.assertIn("10", 文本, "要说清它自己配的是第几波")
        self.assertIn("挡", 文本, "要说清为什么提前")

    def test_按自己波次放时不说提前(self) -> None:
        battle = _battle(mount_skill="仙人天降", wave=7)
        with self.assertLogs("wechat_helper", level="INFO") as captured:
            self._engine.step("BATTLE", 0.99, battle=battle)
            self._engine.step("BATTLE", 0.99, battle=battle)

        文本 = str([l for l in captured.output if "坐骑" in l])
        self.assertNotIn("提前", 文本)


class Check提醒Tests(unittest.TestCase):
    """`--check` 要把「顺序」这件事说出来，但**不能替人判断顺序**。

    程序不知道游戏「国王皮肤设置」里的实际顺序（那是账号里的设置，画面上也读不到），
    所以只能提醒机制、不能报错——报错就会拦住一个其实正确的配置。
    """

    def test_波次不一样时提醒一句(self) -> None:
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from wechat_helper import app

        report = app.preflight_check()
        report["坐骑技能波次"] = {"队员": {"喜从天降": 4, "幽冥践踏": 10, "仙人天降": 7}}

        buffer = io.StringIO()
        with mock.patch.object(app, "preflight_check", return_value=report):
            with redirect_stdout(buffer):
                app.main(["--check"])

        输出 = buffer.getvalue()
        self.assertIn("国王皮肤设置", 输出, "要说清顺序是在游戏里定的")
        # 2026-08-28 起程序会自己疏通队列，所以这里要说的不再是「配小了永远轮不到」，
        # 而是**代价**：挡路的那个会比它配的波次更早放掉。
        self.assertIn("提前", 输出, "要说清挡路的那个会被提前放掉")

    def test_波次全一样就不啰嗦(self) -> None:
        """全一样时不可能出现「排在后面的配小了」，说了是纯噪声。"""
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from wechat_helper import app

        report = app.preflight_check()
        report["坐骑技能波次"] = {"队员": {"喜从天降": 4, "幽冥践踏": 4}}

        buffer = io.StringIO()
        with mock.patch.object(app, "preflight_check", return_value=report):
            with redirect_stdout(buffer):
                app.main(["--check"])

        self.assertNotIn("国王皮肤设置", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()

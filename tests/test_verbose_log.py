# -*- coding: utf-8 -*-
"""日志分两类，由「详细日志」这一个开关决定看不看得见明细。

- **结果**：点成了什么、合成了什么、这一局完了、为什么停手——**永远都在**；
- **明细**：这一帧看到的是哪一页、产生了什么意图、这一帧为什么没合成——
  排查时才要，平时是噪声。

实测一局 827 行日志里 **737 行是合成决策的明细**，其余全部加起来才 90 行。
真正有用的那 90 行被淹在里面，而日志的价值恰恰在于出事之后能翻回去看。

**做成开关而不是删掉。** 这套明细此前一次次派上过用场（漏接的配置、点不中的
坐标、假僵局），删掉等于把排查手段一起删了；而它们平时确实没人看。
"""
from __future__ import annotations

import logging
import unittest

from wechat_helper.log_detail import DETAIL_LOGGER_NAME, detail, set_verbose


class _开关(unittest.TestCase):
    """每个用例自己负责把开关拨回去——它是进程级的状态。"""

    def setUp(self) -> None:
        self.addCleanup(set_verbose, False)


#: 断言一律盯**父** logger，不盯明细自己那个。
#:
#: `assertLogs`／`assertNoLogs` 会**把它盯着的那个 logger 的级别强行设成参数里
#: 那个值**——盯 `wechat_helper.明细` 的话，这套用例就把自己要测的那道闸拆掉了：
#: 精简模式下照样能收到记录（实测第一版就是这么红的），而「打开后能收到」那条
#: 反过来变成假绿，开关坏掉也照样过。
#:
#: 盯父节点则两头都对：明细自己的级别先过滤，过得了才传播上来——而且这问的正是
#: 使用者关心的那个问题：「它到底会不会出现在程序日志里」。
_日志根 = "wechat_helper"


class 明细开关Tests(_开关):
    def test_精简时明细不出现(self):
        set_verbose(False)

        with self.assertNoLogs(_日志根, level="INFO"):
            detail("这一帧什么都没合")

    def test_打开后明细出现(self):
        set_verbose(True)

        with self.assertLogs(_日志根, level="INFO") as captured:
            detail("这一帧什么都没合")

        self.assertIn("这一帧什么都没合", captured.output[0])

    def test_明细不挡警告(self):
        """明细这一路只压 INFO。**警告与错误任何时候都不许被开关吞掉**——
        它们正是出事时唯一的线索，而「拨了个开关就再也看不见报错」这种事
        没有任何人会想到去查。"""
        set_verbose(False)

        with self.assertLogs(_日志根, level="WARNING"):
            logging.getLogger(DETAIL_LOGGER_NAME).warning("出事了")

    def test_出厂是精简的(self):
        """默认得是安静的，否则这个开关等于没做。"""
        from wechat_helper.log_detail import verbose_enabled

        set_verbose(False)

        self.assertFalse(verbose_enabled())


def _load_user(user: dict):
    """只改用户设置、别的照旧地加载一次配置。与 `test_daily_task_config` 同款。"""
    import json
    import tempfile
    from pathlib import Path

    from wechat_helper.config import (
        DEFAULT_PRESET_ROOT,
        DEFAULT_RUNTIME_CONFIG_PATH,
        ROLE_NAMES,
        load_runtime_config,
    )

    system = json.loads(DEFAULT_RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "runtime.json").write_text(
            json.dumps(system, ensure_ascii=False), encoding="utf-8"
        )
        (root / "用户设置.json").write_text(
            json.dumps(user, ensure_ascii=False), encoding="utf-8"
        )
        preset_root = root / "方案"
        for role in ROLE_NAMES:
            content = json.loads(
                (DEFAULT_PRESET_ROOT / role / "默认方案.json").read_text(encoding="utf-8")
            )
            target = preset_root / role / "默认方案.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        return load_runtime_config(
            root / "runtime.json",
            user_path=root / "用户设置.json",
            preset_root=preset_root,
        )


class 配置Tests(unittest.TestCase):
    def test_缺省时是关的(self):
        """这一项是后加的，升级前写好的用户设置里没有它——不能因此变成开着。"""
        from tests._live_config import live_user_payload

        user = live_user_payload()
        user.pop("详细日志", None)

        self.assertFalse(_load_user(user).verbose_log)

    def test_写了就读得出来(self):
        from tests._live_config import live_user_payload

        user = live_user_payload()
        user["详细日志"] = True

        self.assertTrue(_load_user(user).verbose_log)

    def test_写错类型当场报错(self):
        """静默当成假的话，人明明配了却不生效，且没有任何提示。"""
        from tests._live_config import live_user_payload
        from wechat_helper.config import ConfigError

        user = live_user_payload()
        user["详细日志"] = "开"

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("详细日志", str(caught.exception))


class 哪几条算明细Tests(_开关):
    """把「精简之后还剩什么」钉死。

    这一条边界靠人记是记不住的：日后任何人加一条 `logger.info`，都得先决定
    它属于哪一类，而这里的用例就是那份判据。
    """

    def _runner(self):
        from tests.test_runner import _FakeTracker, _build_runner
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        controller.start()
        return _build_runner(controller=controller, tracker=_FakeTracker("MAIN_CITY"))

    def test_没合成的那一帧算明细(self):
        from wechat_helper.policy.battle_policy import MergeDecision

        set_verbose(False)
        runner = self._runner()

        with self.assertNoLogs("wechat_helper", level="INFO"):
            runner._log_merge_decision(
                [("安妮", 1)], MergeDecision(pair=None, reason="凑不出任何可合的一对"), 1, 7
            )

    def test_真的合成了永远看得见(self):
        """它是唯一会**改变棋盘构成**的动作，也是事后复盘配置对不对的唯一凭据。
        为了省几行把它压掉，等于把这套日志最有用的部分删了。"""
        from wechat_helper.policy.battle_policy import MergeDecision

        set_verbose(False)
        runner = self._runner()

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            runner._log_merge_decision(
                [("安妮", 1), ("安妮", 1)],
                MergeDecision(pair=(0, 1), reason="安妮 1 星凑成一对"),
                2,
                7,
            )

        self.assertTrue(any("安妮" in line for line in captured.output))

    def test_页面状态与动作意图算明细(self):
        from wechat_helper.actions import ActionIntent, ActionKind

        set_verbose(False)
        runner = self._runner()
        intent = ActionIntent(
            action="挑战按钮",
            kind=ActionKind.CLICK,
            state="TEAM_READY",
            state_version=1,
            confidence=0.95,
        )

        with self.assertNoLogs("wechat_helper", level="INFO"):
            runner._log_state_change("TEAM_READY", 0.95)
            runner._log_intent(intent, "TEAM_READY")

    def test_动作成功永远看得见(self):
        """这正是使用者要留下的那一类——「点成了什么」。"""
        from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome

        set_verbose(False)
        runner = self._runner()
        intent = ActionIntent(
            action="挑战按钮",
            kind=ActionKind.CLICK,
            state="TEAM_READY",
            state_version=1,
            confidence=0.95,
        )

        with self.assertLogs("wechat_helper", level="INFO") as captured:
            runner._log_outcome(intent, ActionOutcome.EXECUTED)

        self.assertTrue(any("挑战按钮" in line for line in captured.output))

    def test_体力不够那句不算明细(self):
        """**它解释的是整个程序为什么几十分钟一动不动**，不是「这一帧在等」。

        压掉之后的实机表现（2026-08-09 19:52~20:14）：日志一片空白，只剩邀请那条
        支路每分钟喊一句「多半是队伍已满或邀请过期」——而那句话本身也是错的。
        真正的原因一个字都没有。
        """
        from wechat_helper.policy.stamina_policy import StaminaVerdict
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        class _体力不够:
            def verdict(self):
                return StaminaVerdict(
                    points=8, can_match=False, can_claim_double=False,
                    missing=12, wait_seconds=4320,
                )

        set_verbose(False)
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(
            controller=controller, min_confidence=0.6, stamina=_体力不够()
        )

        with self.assertLogs(_日志根, level="INFO") as captured:
            engine._stamina_blocks_match()  # noqa: SLF001

        self.assertTrue(
            any("体力" in line for line in captured.output), msg=f"{captured.output}"
        )

    def test_等队长那类还是明细(self):
        """分界线是「解释的是不是整个程序为什么不动」。等队长开局是这一页的
        正常节奏，一局能等出几十条——那才是要压掉的。"""
        from wechat_helper.runtime import RuntimeController
        from wechat_helper.team_workflow import TeamWorkflowEngine

        set_verbose(False)
        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(controller=controller, min_confidence=0.6)

        with self.assertNoLogs(_日志根, level="INFO"):
            engine._log_wait_once("已加入队伍，等队长点挑战——这一页不点任何东西")  # noqa: SLF001

    def test_打开开关之后明细全都回来(self):
        from wechat_helper.policy.battle_policy import MergeDecision

        set_verbose(True)
        runner = self._runner()

        with self.assertLogs(_日志根, level="INFO") as captured:
            runner._log_state_change("TEAM_READY", 0.95)
            runner._log_merge_decision(
                [("安妮", 1)], MergeDecision(pair=None, reason="凑不出任何可合的一对"), 1, 7
            )

        self.assertEqual(len(captured.output), 2)


class 装配接线Tests(_开关):
    """**开关拨了要真的传下去。** 这类接线正是本项目反复出问题的地方——
    技能优先级读错文件、合成规则写死队长那份，两次都是「配置改了没反应」
    而校验照过、日志照样安静。"""

    def test_装配层按配置拨开关(self):
        from wechat_helper.config import load_runtime_config
        from wechat_helper.log_detail import verbose_enabled
        from wechat_helper.loop_assembly import build_capture_step
        from wechat_helper.runtime import RuntimeController

        # 先拨到与配置相反的一侧，这样「装配层压根没调」会红而不是碰巧对。
        expected = load_runtime_config().verbose_log
        set_verbose(not expected)

        build_capture_step(RuntimeController())

        self.assertIs(verbose_enabled(), expected)


if __name__ == "__main__":
    unittest.main()

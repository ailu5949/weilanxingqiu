# -*- coding: utf-8 -*-
"""暂停原因的中文说明。

`RuntimeController.pause(reason)` 收的是英文原因码（`pause_no_challenge_ticket`
之类），日志里打的也是它。界面底栏要显示的是人能看懂的一句话——暂停有十几条
路径，「为什么停了」恰好是使用者唯一需要知道的东西，只显示「已暂停」等于把它
藏起来。

本模块的关键性质是**穷尽**：代码里每一个 `pause("...")` 都必须有对应的中文。
新增一处暂停却忘了配文案时，界面会显示一个英文码——那不致命，但没人会注意到，
于是它会一直那样。所以用一条扫源码的测试盯着。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from wechat_helper.pause_reasons import (
    PAUSE_REASONS,
    USER_REQUEST,
    describe_pause_reason,
)

_PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "wechat_helper"
#: 匹配 `self._controller.pause("xxx")` / `self.pause("xxx")` 里的原因码。
#:
#: 它也会匹配到 docstring 里写的 `.pause("xxx")`。这是有意的：文档提到某个原因码
#: 却没有中文说明，多半意味着两边有一处过时了——实施本模块时就是这样揪出
#: `team_workflow` 里一段描述「超时暂停」的过时文档的（实际行为是重新邀请一轮）。
_PAUSE_CALL = re.compile(r"\.pause\(\s*[\"']([a-z_]+)[\"']")


def _reason_codes_in_source() -> set[str]:
    codes: set[str] = set()
    for path in _PACKAGE_ROOT.rglob("*.py"):
        codes.update(_PAUSE_CALL.findall(path.read_text(encoding="utf-8")))
    return codes


class PauseReasonCoverageTests(unittest.TestCase):
    def test_every_pause_call_in_the_source_has_chinese_text(self):
        """新增一处 pause() 却忘了配文案时，这条会红。"""
        missing = sorted(_reason_codes_in_source() - set(PAUSE_REASONS))

        self.assertEqual(missing, [], f"这些暂停原因没有中文说明：{missing}")

    def test_source_scan_actually_finds_something(self):
        """防止正则写错导致上一条空跑通过——空集合减任何东西都是空集合。"""
        self.assertGreaterEqual(len(_reason_codes_in_source()), 10)

    def test_no_stale_entries(self):
        """映射里不该留代码中已经没有的原因码——留着会让人以为还有这条路径。

        `pause_user_request` 例外：它是配置界面手动暂停用的，不由 wechat_helper
        包内的代码触发。
        """
        stale = sorted(set(PAUSE_REASONS) - _reason_codes_in_source() - {USER_REQUEST})

        self.assertEqual(stale, [], f"这些原因码代码里已经没有了：{stale}")

    def test_every_description_is_chinese_and_not_the_code_itself(self):
        for code, text in PAUSE_REASONS.items():
            self.assertTrue(text.strip(), f"{code} 的说明是空的")
            self.assertNotIn("pause_", text, f"{code} 的说明里还带着原因码")

    def test_user_request_is_present(self):
        """界面手动暂停也要有文案，否则底栏在最常见的那次暂停上反而是空的。"""
        self.assertIn(USER_REQUEST, PAUSE_REASONS)


class DescribePauseReasonTests(unittest.TestCase):
    def test_known_reason_returns_chinese(self):
        self.assertEqual(
            describe_pause_reason("pause_no_challenge_ticket"),
            PAUSE_REASONS["pause_no_challenge_ticket"],
        )

    def test_unknown_reason_falls_back_to_the_raw_code(self):
        """认不出的原因码原样显示。

        显示不出来比显示得不好看糟得多：原样至少还能拿去 grep 源码，而换成
        「未知原因」就把唯一的线索擦掉了。
        """
        self.assertEqual(describe_pause_reason("pause_将来新增的"), "pause_将来新增的")

    def test_none_reason_returns_empty_string(self):
        """`last_action` 在 stop() 之后是 None，那时底栏不该显示任何原因。"""
        self.assertEqual(describe_pause_reason(None), "")

    def test_empty_reason_returns_empty_string(self):
        self.assertEqual(describe_pause_reason(""), "")


class PauseReasonsMatchRuntimeBehaviourTests(unittest.TestCase):
    """映射的键必须真的是 `RuntimeController.pause()` 会收到的东西。"""

    def _pause(self, controller, reason: str) -> str:
        """暂停一次并返回日志文本。用 assertLogs 顺带钉住「暂停绝不静默」。"""
        with self.assertLogs("wechat_helper.runtime", level="WARNING") as captured:
            controller.pause(reason)
        return "\n".join(captured.output)

    def test_controller_records_the_reason_we_then_translate(self):
        from wechat_helper.runtime import RuntimeController, RuntimeState

        controller = RuntimeController()
        self._pause(controller, USER_REQUEST)

        self.assertIs(controller.state, RuntimeState.PAUSED)
        self.assertEqual(
            describe_pause_reason(controller.last_action), PAUSE_REASONS[USER_REQUEST]
        )

    def test_last_action_keeps_the_raw_code_not_the_chinese(self):
        """`last_action` 是给程序看的：现有十几处测试与判断都比对原始码。"""
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        self._pause(controller, "pause_unknown_state")

        self.assertEqual(controller.last_action, "pause_unknown_state")

    def test_log_leads_with_chinese_and_keeps_the_code_for_grepping(self):
        """读日志的是人，但原因码是拿去 grep 源码的唯一线索，两者都要有。"""
        from wechat_helper.runtime import RuntimeController

        output = self._pause(RuntimeController(), "pause_no_challenge_ticket")

        self.assertIn(PAUSE_REASONS["pause_no_challenge_ticket"], output)
        self.assertIn("pause_no_challenge_ticket", output)

    def test_log_does_not_repeat_an_unrecognised_code_twice(self):
        """认不出的码只打一次，别拼成「xxx（xxx）」。"""
        from wechat_helper.runtime import RuntimeController

        output = self._pause(RuntimeController(), "pause_zzz_不认识的")

        self.assertEqual(output.count("pause_zzz_不认识的"), 1)

    def test_stopping_clears_the_reason(self):
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        self._pause(controller, USER_REQUEST)
        controller.stop()

        self.assertEqual(describe_pause_reason(controller.last_action), "")


if __name__ == "__main__":
    unittest.main()

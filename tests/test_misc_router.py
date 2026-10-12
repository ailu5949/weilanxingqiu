# -*- coding: utf-8 -*-
"""杂项任务进来之后的分派。

**它是替换常驻引擎，不是并列的第四条**：开着时 `_coop_enabled` 按 False 算，
三条进副本的路全部不走；日常任务照旧按间隔绕道打断，做完交回。

**跳过合作模式是运行时的**，配置文件一个字不改——关掉杂项就恢复。

**交接帧要报交接用的那个状态**：router 一旦在 step 里换了引擎再交意图，
`current_state` 报的是新引擎那份，与意图的标签对不上，`ActionExecutor` 会判成
rejected_stale_intent 扔掉，而且每帧重来一次。实机上出现过一整屏被拒的日志，
程序卡死——邀请引擎那次是第二次发作，别等第三次。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind
from wechat_helper.engine_router import EngineRouter


class _假引擎:
    def __init__(self, 名字: str, 认得: set[str]) -> None:
        self.名字 = 名字
        self.认得 = 认得
        self.current_state = ""
        self.state_version = 0
        self.finished = False
        self.interruptible = True
        self.团 = []
        self.left = False
        self.resumed = False

    def step(self, state, confidence, *args, **kwargs):
        self.current_state = state
        self.state_version += 1
        self.团.append(state)
        if state not in self.认得:
            return None
        return ActionIntent(
            action=f"{self.名字}的动作", kind=ActionKind.CLICK, state=state,
            state_version=self.state_version, confidence=confidence, reason="",
        )

    def notify_result(self, intent, outcome):
        pass

    def reset_round(self):
        pass

    def leave(self):
        self.left = True

    def resume(self):
        self.resumed = True


class _设置:
    def __init__(self) -> None:
        self.enabled = True
        self.startup_first = False
        self.mine = type("M", (), {"auto_mine": True, "check_interval_minutes": 30,
                                   "check_every_games": 0})()
        self.claims = None


def _路由(*, misc_active=True, 时钟=None):
    team = _假引擎("队伍", {"COOP_IDLE", "TEAM_LOBBY_EMPTY"})
    daily = _假引擎("日常", {"MAIN_CITY", "MINE_HOME"})
    misc = _假引擎("杂项", {"EQUIP_REFORGE", "KING_VIEW", "MAIN_CITY", "HOME"})
    router = EngineRouter(
        team_engine=team, daily_engine=daily, misc_engine=misc,
        settings=_设置(), coop_enabled=True, misc_active=misc_active,
        clock=时钟 or (lambda: 0.0),
    )
    return router, team, daily, misc


class 跳过合作模式Tests(unittest.TestCase):
    def test_杂项开着时合作模式一帧都不走(self):
        router, team, _daily, _misc = _路由()
        router.step("COOP_IDLE", 0.95)
        router.step("TEAM_LOBBY_EMPTY", 0.95)
        self.assertEqual(team.团, [])

    def test_杂项关着时完全等于原来的行为(self):
        router, team, _daily, misc = _路由(misc_active=False)
        router.step("COOP_IDLE", 0.95)
        self.assertEqual(team.团, ["COOP_IDLE"])
        self.assertEqual(misc.团, [])

    def test_洗炼页交给杂项引擎(self):
        router, _team, _daily, misc = _路由()
        intent = router.step("EQUIP_REFORGE", 0.95)
        self.assertEqual(intent.action, "杂项的动作")
        self.assertEqual(misc.团, ["EQUIP_REFORGE"])


class 交接Tests(unittest.TestCase):
    def test_交出杂项引擎的意图时状态也报它那份(self):
        router, _team, _daily, _misc = _路由()
        intent = router.step("KING_VIEW", 0.95)
        self.assertEqual(router.current_state, intent.state)
        self.assertEqual(router.state_version, intent.state_version)


class 兜底状态Tests(unittest.TestCase):
    """`current_state`/`state_version` 在没有交接标识（意图为 None）时的兜底。

    这条路径与「交出意图那一帧」是两回事：`_misc_step` 只在拿到意图时才写
    `_handoff`，而杂项引擎大量分支本来就会返回 None（页面不在 `MISC_STATES`、
    置信度不够、这一帧本来就没有动作——这是常态不是边角情形）。此时兜底靠
    `_active` 属性，它必须知道杂项引擎的存在，否则会报出别的引擎的陈旧状态。
    """

    def test_绕道结束后杂项无动作时状态报的是杂项那份不是日常的陈旧值(self):
        # 复现评审实测的场景：一次真实绕道结束后，`router.detouring` 仍报 True；
        # 紧接着一帧杂项页面无动作，`router.current_state` 报的是绕道时日常引擎
        # 最后停留的状态，而不是当前这一帧真正在看的页面。
        时钟 = [0.0]
        router, _team, daily, misc = _路由(时钟=lambda: 时钟[0])
        时钟[0] = 60.0 * 60
        router.step("EQUIP_REFORGE", 0.95)  # 触发绕道
        router.step("MINE_HOME", 0.95)      # 日常还没做完
        daily.finished = True
        router.step("MINE_HOME", 0.95)      # 日常做完，交回杂项
        self.assertFalse(router.detouring)

        # 绕道结束后，杂项引擎这一帧认不出页面（常态），返回 None。用真正的 UNKNOWN：
        # 原先这里是个签名表里没有的假状态，它被当成孤儿暂停才「碰巧」返回 None。
        intent = router.step("UNKNOWN", 0.95)
        self.assertIsNone(intent)
        self.assertEqual(router.current_state, "UNKNOWN")
        self.assertNotEqual(router.current_state, "MINE_HOME")

    def test_绕道进行中状态报的仍然是日常引擎那份(self):
        # 别把上一条修过头：真绕道时，`_step_misc` 走 `_DAILY_STATES` 分支直接
        # `return intent`、不写 `_handoff`，`current_state` 完全靠 `_active`
        # 兜底报对——这条路径必须继续指向日常引擎。
        时钟 = [0.0]
        router, _team, daily, misc = _路由(时钟=lambda: 时钟[0])
        时钟[0] = 60.0 * 60
        router.step("EQUIP_REFORGE", 0.95)  # 触发绕道
        intent = router.step("MINE_HOME", 0.95)
        self.assertIsNotNone(intent)
        self.assertEqual(router.current_state, "MINE_HOME")
        self.assertEqual(router.current_state, daily.current_state)
        self.assertEqual(router.state_version, daily.state_version)


class 绕道Tests(unittest.TestCase):
    def test_日常到点且可打断时才绕道(self):
        时钟 = [0.0]
        router, _team, daily, misc = _路由(时钟=lambda: 时钟[0])
        misc.interruptible = False
        时钟[0] = 60 * 60
        router.step("EQUIP_REFORGE", 0.95)
        self.assertFalse(misc.left)
        misc.interruptible = True
        router.step("EQUIP_REFORGE", 0.95)
        self.assertTrue(misc.left)

    def test_绕道途中日常的页面归日常(self):
        # **时钟必须在构造之后才推进**：`_last_check_at = clock()` 在 `__init__`
        # 里就会把「已经推到多远」当成起点，若时钟在构造前就已经推大，`elapsed`
        # 永远是 0，`_detour_due()` 永远不成立——与 `test_日常到点且可打断时才绕道`
        # 那条（先构造、再推时钟）刻意保持同一个写法。
        时钟 = [0.0]
        router, _team, daily, misc = _路由(时钟=lambda: 时钟[0])
        时钟[0] = 60.0 * 60
        router.step("EQUIP_REFORGE", 0.95)      # 触发绕道
        router.step("MINE_HOME", 0.95)
        self.assertIn("MINE_HOME", daily.团)

    def test_日常做完把控制权交回杂项(self):
        时钟 = [0.0]
        router, _team, daily, misc = _路由(时钟=lambda: 时钟[0])
        时钟[0] = 60.0 * 60
        router.step("EQUIP_REFORGE", 0.95)
        daily.finished = True
        router.step("MINE_HOME", 0.95)
        self.assertTrue(misc.resumed)
        misc.团.clear()
        router.step("EQUIP_REFORGE", 0.95)
        self.assertEqual(misc.团, ["EQUIP_REFORGE"])


if __name__ == "__main__":
    unittest.main()

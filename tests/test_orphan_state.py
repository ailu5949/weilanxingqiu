# -*- coding: utf-8 -*-
"""「认得出、但没有任何引擎管」的页面——静默永久卡死的那一类。

## 实机 2026-08-12 21:07~22:35：卡在国王页整整一个多小时

图腾洗炼那一期给签名表加了四个页面（`KING_VIEW`/`EQUIP_ENHANCE`/
`EQUIP_REFORGE`/`REFORGE_HIT_DIALOG`），而**只有杂项任务引擎认得它们**。使用者
没开杂项任务，于是 `_step_misc` 整段不走，`KING_VIEW` 一路落到合作模式引擎——
它没有这个分支，返回 `None`。

三样东西同时不发生：

- **没有动作**（谁都不认领）；
- **没有日志**（不是「被拒」，是压根没产生）；
- **不暂停**（状态是**认出来的**，`_unknown_since` 每帧被清掉，20 秒未知页面
  宽限那条 `pause_unknown_state` 永远不触发）。

加这四个签名**之前**，落到国王页会是 `UNKNOWN` → 宽限 → 暂停，人至少收得到一次
提示。加了之后它变成永久静默卡死——**多认识一个页面反而更糟**，这是这一类 bug
最反直觉的地方。

证据留在 `cache/战斗邀请素材/` 那 20 张整帧留档里：底栏第 3 格全是「返回 ✕」、
左侧是武器/披风/皮肤/城墙/藏品那一列，一小时里只有邀请那条支路还在动——因为它
**刻意在任意页面上都工作**。

## 两条防线，一条守运行时、一条守结构

- 运行时：这一帧的已确认状态若不属于**任何一台正在跑的引擎**，就是孤儿。杂项
  那几页交给杂项引擎按 `leave()` 走出去（它本来就知道每一页怎么退），其余一律
  暂停并说清是哪一页、归谁管、那台引擎为什么没跑。
- 结构：签名表里的**每一个**状态都必须至少被一台引擎认领。这一条不依赖运行时
  碰上，加签名而忘了接引擎当场就红——正是这次漏掉的那一步。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from wechat_helper.actions import ActionIntent, ActionKind
from wechat_helper.daily_workflow import (
    ACTION_BACK_ARROW,
    ACTION_NAV_TERRITORY,
    DAILY_STATES,
)
from wechat_helper.team_workflow import (
    ACTION_CLOSE_DIFFICULTY_PICKER,
    ACTION_CLOSE_INVITE_DIALOG,
)
from wechat_helper.engine_router import EngineRouter
from wechat_helper.invite_workflow import INVITE_STATES
from wechat_helper.relogin_workflow import RELOGIN_STATES
from wechat_helper.campaign_workflow import CAMPAIGN_STATES
from wechat_helper.drum_workflow import DRUM_STATES
from wechat_helper.misc_workflow import MISC_STATES
from wechat_helper.page_signatures import load_page_signatures
from wechat_helper.runtime import RuntimeState
from wechat_helper.team_workflow import TEAM_STATES

_源码根 = Path(__file__).resolve().parents[1] / "wechat_helper"


class 每个签名页面都必须有主人Tests(unittest.TestCase):
    """加一个页面签名而忘了接引擎 = 静默永久卡死。这条当场就红。"""

    def test_签名表里没有无人认领的页面(self):
        # `resolves_to` 的签名不是一个独立页面，引擎收到的是它指向的那个状态。
        页面 = {名 for 名, 签名 in load_page_signatures().items() if 签名.resolves_to is None}
        无主 = 页面 - (
            TEAM_STATES | DAILY_STATES | MISC_STATES | INVITE_STATES | RELOGIN_STATES
            | CAMPAIGN_STATES | DRUM_STATES
        )

        self.assertEqual(
            set(),
            无主,
            "这些页面认得出来却没有任何引擎会处理，落上去就是静默永久卡死；"
            "要么接一台引擎，要么把签名删掉",
        )

    def test_洗炼那四页现在归日常任务引擎管(self):
        """**2026-10-05 翻转过一次，翻转的理由要留着。**

        图腾洗炼 2026-10-03 整块停用之后，这四页成了「有主人、而主人永远不跑」的
        孤儿——落上去只能靠 router 那条运行时自愈走出来。自动强化／自动洗炼这条
        支线（`gear_daily_workflow`）走的正是同样这几页，于是它们改由日常任务引擎
        认领：**有人真的要用它们了，自愈就不该再是唯一出路**。

        杂项引擎那份 `MISC_STATES` 一个字没动（代码与测试都留着），所以这四页现在
        是两台引擎都认——而杂项那台永远不跑，实际干活的只有日常这台。
        """
        只有杂项 = MISC_STATES - TEAM_STATES - DAILY_STATES - INVITE_STATES

        self.assertEqual(set(), 只有杂项, "停用的杂项任务不该再独占任何页面")
        for 页 in ("KING_VIEW", "EQUIP_ENHANCE", "EQUIP_REFORGE", "REFORGE_HIT_DIALOG"):
            with self.subTest(页=页):
                self.assertIn(页, DAILY_STATES)


class 队伍引擎那份名单不许手抄Tests(unittest.TestCase):
    """`TEAM_STATES` 是新加的一份名单，而手抄的名单必然漂移。

    `DAILY_STATES`/`MISC_STATES` 是引擎自己 `step` 开头就在查的那一份（漏一个就
    直接不工作，测不测都会暴露）；队伍引擎的分支是一长串 `if state == "..."`，
    没有这样一份自查，所以改用扫源码来钉住两者一致。
    """

    def test_源码里每个分支都在名单里(self):
        源码 = (_源码根 / "team_workflow.py").read_text(encoding="utf-8")
        分支 = set(re.findall(r'state == "([A-Z_]+)"', 源码))

        self.assertTrue(分支, "正则没匹配到任何分支，八成是写法变了、这条测试已经失效")
        self.assertEqual(set(), 分支 - TEAM_STATES)

    def test_名单里没有签名表以外的状态(self):
        from wechat_helper.team_workflow import DERIVED_STATES

        self.assertEqual(set(), TEAM_STATES - set(load_page_signatures()) - DERIVED_STATES)


class _假引擎:
    """只回答「认不认得」，别的都不做。"""

    def __init__(self, 名字: str, 认得: frozenset[str]) -> None:
        self.名字 = 名字
        self.认得 = 认得
        self.current_state = ""
        self.state_version = 0
        self.finished = False
        self.interruptible = True
        self.left = False
        self.resumed = False
        self.看过 = []
        self.回填 = []

    def step(self, state, confidence, *args, **kwargs):
        self.current_state = state
        self.state_version += 1
        self.看过.append(state)
        if state not in self.认得:
            return None
        if self.名字 == "杂项" and self.left:
            # 真引擎在 `_leaving` 时从这几页产出的正是「回领地页 / 退一层」，
            # 这里只要形状对得上就够了。
            return ActionIntent(
                action=ACTION_NAV_TERRITORY, kind=ActionKind.CLICK, state=state,
                state_version=self.state_version, confidence=confidence, reason="",
            )
        return ActionIntent(
            action=f"{self.名字}的动作", kind=ActionKind.CLICK, state=state,
            state_version=self.state_version, confidence=confidence, reason="",
        )

    def notify_result(self, intent, outcome):
        self.回填.append(intent.action)

    def reset_round(self):
        pass

    def leave(self):
        self.left = True

    def resume(self):
        self.resumed = False


class _设置:
    def __init__(self, *, enabled=True) -> None:
        self.enabled = enabled
        self.startup_first = False
        self.mine = type(
            "M", (), {"auto_mine": True, "check_interval_minutes": 30, "check_every_games": 0}
        )()
        self.claims = None


def _路由(*, misc_active=False, coop_enabled=True, daily_enabled=True, controller=None):
    from wechat_helper.runtime import RuntimeController

    controller = controller or RuntimeController()
    controller.start()
    team = _假引擎("队伍", TEAM_STATES)
    daily = _假引擎("日常", DAILY_STATES)
    misc = _假引擎("杂项", MISC_STATES)
    router = EngineRouter(
        team_engine=team,
        daily_engine=daily,
        misc_engine=misc,
        settings=_设置(enabled=daily_enabled),
        coop_enabled=coop_enabled,
        misc_active=misc_active,
        clock=lambda: 0.0,
        controller=controller,
    )
    return router, team, daily, misc, controller


def _孤儿页(*, 有退路: bool) -> str:
    """挑一个孤儿页面来验那条机制本身。**现算，不写死名字。**

    页面归谁管会随功能搬家（国王页 2026-10-05 就从「只有杂项认得」变成了日常
    引擎的领地），写死一个名字的话，这几条会在某次搬家之后**悄悄验不到东西**——
    测试照样绿，而它要守的那条防线已经没人碰了。

    孤儿要靠**配置**造出来：这几条都用 `misc_active=True`（杂项任务当常驻、
    合作模式整块不跑），于是只有合作模式引擎认得的那些页当场变成孤儿——那正是
    实机 2026-08-16 01:23:40 的场面（开着图腾洗炼、游戏停在招募频道）。
    """
    from wechat_helper.engine_router import _ESCAPE_ACTIONS
    from wechat_helper.team_workflow import FINISH_IN_PLACE_STATES

    无主 = TEAM_STATES - MISC_STATES - DAILY_STATES - INVITE_STATES - FINISH_IN_PLACE_STATES
    有 = 无主 & set(_ESCAPE_ACTIONS)
    没有 = 无主 - set(_ESCAPE_ACTIONS)
    候选 = sorted(有 if 有退路 else 没有)
    assert 候选, f"造不出{'有' if 有退路 else '没'}退路的孤儿了——这几条要换别的方式验"
    return 候选[0]


class 落到国王页要自己走出来Tests(unittest.TestCase):
    """落到那四页——这正是实机卡死的那一小时（2026-08-12 21:07~22:35）。

    **2026-10-05 换了接手的人，要求没变：有动作、不暂停。** 自动强化／自动洗炼
    那条支线（`gear_daily_workflow`）走的正是这几页，于是它们从「只有杂项任务
    认得的孤儿」变成了日常任务引擎的领地：不做那条支线时它对每一页产生的也是
    「退出去」，与原先杂项引擎 `leave()` 那条路等效。

    **换人之后差点又漏出同一个洞**：光把页面登记进 `DAILY_STATES`，它就不再算
    孤儿了（结构上有主人），而日常引擎只在绕道途中才被调用——不绕道时这一帧交给
    合作模式引擎，它不认得这些页、返回 None，于是又成了那个「认得出却没人管」的
    黑洞。所以 router 另有一条：**不绕道时落在 `_DAILY_ONLY_STATES` 里的页面上，
    照样交给日常引擎**。下面这几条钉的就是它。
    """

    def test_国王页会产生一个走出去的动作(self):
        router, _team, _daily, misc, _c = _路由(misc_active=False)

        intent = router.step("KING_VIEW", 0.95)

        self.assertIsNotNone(intent, "没有动作 = 永久卡死，这正是实机那一小时")

    def test_洗炼页与出特效弹框同样走得出来(self):
        for state in ("EQUIP_ENHANCE", "EQUIP_REFORGE", "REFORGE_HIT_DIALOG"):
            with self.subTest(state=state):
                router, *_ = _路由(misc_active=False)
                self.assertIsNotNone(router.step(state, 0.95))

    def test_当队长时同样自愈(self):
        """**这条不是凑数的。**「合作模式开始挑战」的落点 (0.533, 0.955) 正好落在
        首页「国王图标」区域 (x 0.4~0.6, y 0.892~0.99) 里面——首页底栏第 3 格就是
        国王。队长路线一旦在首页上被误判成 `COOP_IDLE`，点下去就进国王页。

        坐标改不了（那是 `COOP_IDLE` 上「开始挑战」的正中心），所以这个雷只能由
        自愈兜住。
        """
        router, _team, _daily, misc, _c = _路由(misc_active=False, coop_enabled=True)

        self.assertIsNotNone(router.step("KING_VIEW", 0.95))

    def test_自愈那一下要说清楚为什么(self):
        """一声不响地自愈 = 下次还会进去，而人永远不知道发生过。

        **只对真正的孤儿要求这一句。** 国王页现在有正经主人了（日常引擎按
        `ESCAPE_ACTIONS` 退出去），那是常规流程、不该每次都打警告——会把真正的
        孤儿淹掉。所以这里改用一个仍然没有主人的页面。
        """
        router, *_ = _路由(misc_active=True)
        页 = _孤儿页(有退路=True)

        with self.assertLogs("wechat_helper.engine_router", level="WARNING") as logs:
            router.step(页, 0.95)

        self.assertIn(页, "\n".join(logs.output))

    def test_同一段只说一次(self):
        """每帧刷一行的话，真正的线索会被冲掉——与截图失败那条闩同一个理由。"""
        router, *_ = _路由(misc_active=True)
        页 = _孤儿页(有退路=True)
        router.step(页, 0.95)

        with self.assertNoLogs("wechat_helper.engine_router", level="WARNING"):
            router.step(页, 0.95)

    def test_意图与本帧报的状态对得上(self):
        """换引擎交接那条老规矩：对不上就是 `rejected_stale_intent`，而且每帧
        重来一次——实机上出现过整屏被拒、程序卡死。"""
        router, *_ = _路由(misc_active=False)

        intent = router.step("KING_VIEW", 0.95)

        self.assertEqual(
            (intent.state, intent.state_version), (router.current_state, router.state_version)
        )


class 走不出去就暂停Tests(unittest.TestCase):
    """自愈也是点击，点不中就得有个头。

    杂项引擎的逃生动作**故意不吃它自己那份预算**（预算耗尽正是触发逃生的原因
    之一），所以这份预算只能由 router 来管。
    """

    def test_点满预算就暂停(self):
        router, _team, _daily, _misc, controller = _路由(misc_active=True)

        for _ in range(20):
            router.step(_孤儿页(有退路=False), 0.95)

        self.assertIs(RuntimeState.PAUSED, controller.state)
        self.assertEqual("pause_orphan_state", controller.last_action)

    def test_回到认得的页面之后预算清零(self):
        """走出去过一次就不能再记着旧账，否则第二次落进去时预算已经是空的。"""
        router, *_ = _路由(misc_active=True)
        for _ in range(3):
            router.step(_孤儿页(有退路=False), 0.95)

        router.step("MAIN_CITY", 0.95)

        self.assertEqual(0, router._orphan_escapes)


class 量过退路的孤儿页面要自己退回领地页Tests(unittest.TestCase):
    """实机 2026-08-16 01:23:40：开了图腾洗炼、游戏正停在**招募频道**，当场
    `pause_orphan_state`。

    只开图腾洗炼时，签名表里 31 个页面有 25 个成了孤儿——上一次运行停在哪一页，
    这一次就在哪一页当场暂停。而这些页面里大多数都有一条**量过的**退路：合作
    模式那几页与矿区各页共用左下返回箭头，几个弹框各有自己的关闭键。

    分界线是「有没有一条量过的路走出去」，不是「归谁管」：
    - 有退路 → 自己一层层退回领地页，图腾洗炼的循环从领地页起步，自己就接上了；
    - 没退路（战斗中、等队友、结算页）→ 照旧暂停。**票在开局时就扣掉了，中途
      走人白赔一张**，这与「绕道的接缝只能是 TEAM_LOBBY_EMPTY 与 COOP_IDLE」
      是同一条。
    """

    def test_招募频道自己退出去(self):
        """实机那一帧。"""
        router, _team, _daily, _misc, controller = _路由(misc_active=True)

        intent = router.step("RECRUIT_CHANNEL", 0.95)

        self.assertIsNotNone(intent, "有量过的退路却停下来，等于每次都要人工收拾")
        self.assertEqual(ACTION_BACK_ARROW, intent.action)
        self.assertIsNot(RuntimeState.PAUSED, controller.state)

    def test_合作模式那几页与几个弹框都退得出去(self):
        for state, action in (
            ("COOP_IDLE", ACTION_BACK_ARROW),
            ("TEAM_LOBBY_EMPTY", ACTION_BACK_ARROW),
            ("CHAT_OTHER_CHANNEL", ACTION_BACK_ARROW),
            ("RECRUIT_DIFFICULTY_PICKER", ACTION_CLOSE_DIFFICULTY_PICKER),
            ("INVITE_DIALOG", ACTION_CLOSE_INVITE_DIALOG),
            ("INVITE_DIALOG_FRIENDS", ACTION_CLOSE_INVITE_DIALOG),
        ):
            with self.subTest(state=state):
                router, _t, _d, _m, controller = _路由(misc_active=True)
                intent = router.step(state, 0.95)
                self.assertIsNotNone(intent)
                self.assertEqual(action, intent.action)
                self.assertIsNot(RuntimeState.PAUSED, controller.state)

    def test_日常那几页在日常没跑时也退得出去(self):
        for state, action in (
            ("MINE_HOME", ACTION_BACK_ARROW),
            ("MINE_NO_COMPASS", ACTION_BACK_ARROW),
            ("ARENA", ACTION_BACK_ARROW),
            # `HOME` 不在这里：它同时归杂项引擎认领（洗炼那条路要经过首页），
            # 杂项在跑时它压根不是孤儿。表里仍然给它留了退法，是为了「三台引擎
            # 一台都没跑到它」的场合。
        ):
            with self.subTest(state=state):
                router, _t, _d, _m, controller = _路由(
                    misc_active=True, daily_enabled=False
                )
                intent = router.step(state, 0.95)
                self.assertIsNotNone(intent)
                self.assertEqual(action, intent.action)

    def test_退出去那一下要说清楚(self):
        router, *_ = _路由(misc_active=True)

        with self.assertLogs("wechat_helper.engine_router", level="WARNING") as logs:
            router.step("RECRUIT_CHANNEL", 0.95)

        self.assertIn("RECRUIT_CHANNEL", "\n".join(logs.output))

    def test_意图与本帧报的状态对得上(self):
        """与杂项那条自愈同一条规矩：对不上就是 `rejected_stale_intent`。"""
        router, *_ = _路由(misc_active=True)

        intent = router.step("RECRUIT_CHANNEL", 0.95)

        self.assertEqual(
            (intent.state, intent.state_version), (router.current_state, router.state_version)
        )

    def test_退不出去也有个头(self):
        """自愈也是点击，点不中就得有个头——与杂项那条共用同一份预算。"""
        router, _team, _daily, _misc, controller = _路由(misc_active=True)

        for _ in range(20):
            router.step("RECRUIT_CHANNEL", 0.95)

        self.assertIs(RuntimeState.PAUSED, controller.state)
        self.assertEqual("pause_orphan_state", controller.last_action)


class 战斗那一族交给合作模式引擎打完Tests(unittest.TestCase):
    """客户反复报：`停在「BOSS_CHEST」，没有任何正在跑的引擎认得这一页`，随即暂停。

    原先这几页是「没退路就暂停」——票在开局时已经扣了，中途走人白赔一张。但
    暂停同样走不出这一局，只是让挂机停在那儿。使用者 2026-10-12 拍板：**不要马上
    中断**。这几页本来就有一台会处理它们的引擎（合作模式），只是这一刻没在跑；
    交给它把这一局走完（关宝箱、选卡、点返回），回到大厅之后既有的退路表会把人
    一层层退回领地页。
    """

    def test_战斗那几页不再暂停_交给合作模式引擎(self):
        from wechat_helper.team_workflow import FINISH_IN_PLACE_STATES

        for state in sorted(FINISH_IN_PLACE_STATES):
            with self.subTest(state=state):
                router, team, _d, _m, controller = _路由(misc_active=True)
                for _ in range(30):
                    intent = router.step(state, 0.95)
                self.assertIsNotNone(intent)
                self.assertEqual("队伍的动作", intent.action)
                self.assertIs(RuntimeState.RUNNING, controller.state)

    def test_只开日常时停在宝箱页也一样(self):
        """客户那份配置多半是这样：合作模式关着，只跑日常／竞技场。"""
        router, team, _d, _m, controller = _路由(coop_enabled=False)

        intent = router.step("BOSS_CHEST", 0.95)

        self.assertEqual("队伍的动作", intent.action)
        self.assertIs(RuntimeState.RUNNING, controller.state)

    def test_意图与本帧报的状态对得上(self):
        router, *_ = _路由(coop_enabled=False)

        intent = router.step("BOSS_CHEST", 0.95)

        self.assertEqual(
            (intent.state, intent.state_version), (router.current_state, router.state_version)
        )

    def test_结果回填给合作模式引擎(self):
        """只开日常时 `_detouring_now` 恒为真，而宝箱页不在日常那份名单里——
        不单独接的话这一下回填会落空，合作模式引擎永远不知道宝箱点过了。"""
        from wechat_helper.actions import ActionOutcome

        for kwargs in ({"coop_enabled": False}, {"misc_active": True}):
            with self.subTest(**kwargs):
                router, team, daily, misc, _c = _路由(**kwargs)
                intent = router.step("BOSS_CHEST", 0.95)
                router.notify_result(intent, ActionOutcome.EXECUTED)
                self.assertEqual(["队伍的动作"], team.回填)
                self.assertEqual([], daily.回填)
                self.assertEqual([], misc.回填)

    def test_交接要说清楚是哪一页(self):
        router, *_ = _路由(misc_active=True)

        with self.assertLogs("wechat_helper.engine_router", level="WARNING") as logs:
            router.step("BATTLE", 0.95)

        self.assertIn("BATTLE", "\n".join(logs.output))

    def test_一局里来回换页只说一次(self):
        router, *_ = _路由(misc_active=True)
        router.step("BATTLE", 0.95)

        with self.assertNoLogs("wechat_helper.engine_router", level="WARNING"):
            for state in ("BOSS_CHEST", "BATTLE", "UPGRADE_SELECTION", "BATTLE"):
                router.step(state, 0.95)


class 没退路的孤儿页先点空白处与返回Tests(unittest.TestCase):
    """使用者 2026-10-12 授权：没有量过退路的孤儿页，先点空白处／返回试着走出去，
    点满 `MAX_ORPHAN_ESCAPES` 还在原地才暂停。与 2.9.6「未知页边缘保底」同一套
    落点：「未知页边缘空白」（顶部正中）与「左下返回箭头」。"""

    def test_轮流点空白处与返回(self):
        from wechat_helper.actions import ACTION_UNKNOWN_EDGE_BLANK

        router, _t, _d, _m, controller = _路由(misc_active=True)
        页 = _孤儿页(有退路=False)

        动作 = [router.step(页, 0.95).action for _ in range(4)]

        self.assertEqual(
            [ACTION_UNKNOWN_EDGE_BLANK, ACTION_BACK_ARROW] * 2, 动作
        )
        self.assertIs(RuntimeState.RUNNING, controller.state)

    def test_意图与本帧报的状态对得上(self):
        router, *_ = _路由(misc_active=True)

        intent = router.step(_孤儿页(有退路=False), 0.95)

        self.assertEqual(
            (intent.state, intent.state_version), (router.current_state, router.state_version)
        )

    def test_空白处那一下不回填给任何引擎(self):
        """预算在发出那一刻就记过了。交给 `_active` 的话，它会把这一下记进自己的
        「未知页边缘保底」预算（那份是给 UNKNOWN 用的），白白吃掉两次机会。"""
        from wechat_helper.actions import ActionOutcome

        router, team, daily, misc, _c = _路由(misc_active=True)
        intent = router.step(_孤儿页(有退路=False), 0.95)
        router.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual([], team.回填 + daily.回填 + misc.回填)

    def test_暂停之前要说清楚是哪一页(self):
        router, *_ = _路由(misc_active=True)
        页 = _孤儿页(有退路=False)

        with self.assertLogs("wechat_helper.engine_router", level="WARNING") as logs:
            for _ in range(20):
                router.step(页, 0.95)

        self.assertIn(页, "\n".join(logs.output))


class 正常配置下不许误判Tests(unittest.TestCase):
    """孤儿判定压在每一帧的最前面，误判一次就是整条流水线停摆。"""

    def test_打副本的那些页面都不是孤儿(self):
        router, _team, _daily, _misc, controller = _路由(misc_active=False)

        for state in sorted(TEAM_STATES):
            with self.subTest(state=state):
                router.step(state, 0.95)
                self.assertIsNot(RuntimeState.PAUSED, controller.state, f"{state} 被误判成孤儿了")

    def test_日常那些页面都不是孤儿(self):
        router, _team, _daily, _misc, controller = _路由(misc_active=False)

        for state in sorted(DAILY_STATES):
            with self.subTest(state=state):
                router.step(state, 0.95)
                self.assertIsNot(RuntimeState.PAUSED, controller.state)

    def test_未知页面不算孤儿(self):
        """`UNKNOWN` 有自己那套宽限逻辑（页面切换本来就会经过认不出的画面），
        在这里抢答等于把宽限拆掉。"""
        from wechat_helper.page_signatures import UNKNOWN_STATE

        router, _team, _daily, _misc, controller = _路由(misc_active=False)

        router.step(UNKNOWN_STATE, 0.95)

        self.assertIsNot(RuntimeState.PAUSED, controller.state)

    def test_杂项模式下洗炼那几页照旧归杂项引擎(self):
        router, _team, _daily, misc, controller = _路由(misc_active=True)

        intent = router.step("EQUIP_REFORGE", 0.95)

        self.assertIsNotNone(intent)
        self.assertFalse(misc.left, "正常跑洗炼时不该被当成孤儿、请出去")
        self.assertIsNot(RuntimeState.PAUSED, controller.state)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

# -*- coding: utf-8 -*-
"""队长招募路线（`TeamMode.CAPTAIN_RECRUIT`）的端到端整合测试。

各部件的单元测试已分别覆盖各自职责，本文件专门验证**它们能接在一起**——
这类「接缝」问题（动作名与区域名对不上、状态版本号没同步、执行结果没回填）
恰恰是分头单测各自通过、合起来却跑不通的典型来源。

链路：真实截图 → `TeamLobbyDetector` → `TeamLobbySnapshot`
     → `TeamWorkflowEngine`（产生意图）→ `ActionExecutor`（安全门控）
     → `notify_result` 回填 → 幂等标记置位。

票券数字仍待 Task 7 的数字识别接入，本测试在链路中显式补上票券数量，
以便验证「票券充足」这条主路径；「票券未识别导致暂停」由
`tests/test_team_ready.py` 覆盖。
"""
from __future__ import annotations

from dataclasses import replace
import unittest

from PIL import Image

from wechat_helper.actions import ActionExecutor, ActionOutcome
from wechat_helper.config import DEFAULT_REGIONS_CONFIG_PATH, load_regions_config
from wechat_helper.lobby_detector import DEFAULT_SCREENSHOT_ROOT, TeamLobbyDetector
from wechat_helper.config import load_runtime_config
from wechat_helper.policy.skill_policy import SkillChoice, SkillPriority
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.team_workflow import (
    ACTION_BULK_INVITE,
    ACTION_ENTER_COOP_MODE,
    ACTION_OPEN_INVITE_LIST,
    ACTION_CLOSE_CHEST,
    ACTION_PUBLISH_RECRUIT,
    ACTION_RETURN_TO_LOBBY,
    ACTION_RETURN_TO_TERRITORY,
    ACTION_START_BATTLE,
    ACTION_START_CHALLENGE,
    TeamWorkflowEngine,
)
from wechat_helper.vision import Region

JOINED_LOBBY = DEFAULT_SCREENSHOT_ROOT / "Windows图5_匹配成功.png"

#: 队长招募路线会产生的全部点击动作。
CAPTAIN_RECRUIT_ACTIONS = (
    ACTION_RETURN_TO_TERRITORY,
    ACTION_ENTER_COOP_MODE,
    ACTION_START_CHALLENGE,
    ACTION_OPEN_INVITE_LIST,
    ACTION_PUBLISH_RECRUIT,
    ACTION_BULK_INVITE,
    ACTION_START_BATTLE,
    ACTION_CLOSE_CHEST,
    ACTION_RETURN_TO_LOBBY,
)


def _center(region: Region, width: int, height: int) -> tuple[int, int]:
    left, top, right, bottom = region.to_pixels(width, height)
    return (left + right) // 2, (top + bottom) // 2


def _click_points(regions: dict[str, Region], size: tuple[int, int]) -> dict[str, tuple[int, int]]:
    """按动作名从区域配置生成点击点——动作名与区域名必须一一对应。"""
    return {action: _center(regions[action], *size) for action in CAPTAIN_RECRUIT_ACTIONS}


class ActionNamingConsistencyTests(unittest.TestCase):
    def test_every_captain_recruit_action_has_a_matching_region(self):
        """引擎产生的动作名必须都能在区域配置里找到同名区域。

        两者对不上时，动作会在执行器的「未登记坐标」门控处被拒——流程看起来
        在跑却什么也点不动，且单测各自都是绿的。
        """
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)

        missing = [action for action in CAPTAIN_RECRUIT_ACTIONS if action not in regions]

        self.assertEqual(missing, [], msg=f"这些动作在 config/regions.json 中没有同名区域：{missing}")


class UpgradeStateWiringTests(unittest.TestCase):
    """引擎会选卡的每个页面状态，`runner` 都必须为它跑卡片识别。

    这是同一类「各自单测全绿、接起来却不动」的接缝问题：`runner` 里写死了
    `state == "UPGRADE_SELECTION"` 才调用识别器，新增的满星面板状态不在其中，
    引擎拿到的 `cards` 恒为 `None`，于是每次弹出满星面板都直接暂停
    （`pause_upgrade_snapshot_missing`）——而引擎本身的单测是全绿的。

    改成从引擎导出这份状态集合，两边不可能再各写各的。
    """

    def test_runner_detects_cards_for_every_upgrade_state(self):
        from wechat_helper.runner import UPGRADE_STATES as RUNNER_STATES
        from wechat_helper.team_workflow import UPGRADE_STATES as ENGINE_STATES

        self.assertEqual(set(RUNNER_STATES), set(ENGINE_STATES))

    @staticmethod
    def _engine() -> TeamWorkflowEngine:
        # 优先级表**写在测试里**，不读使用者的实时配置。这一条要证的是
        # 「声明了的状态真的走选卡分支」，与谁在用什么方案无关；挂在使用者的
        # 选择上的话，换一次当前方案就会变红，而那既不是回归也不是配置错误。
        return TeamWorkflowEngine(
            controller=RuntimeController(),
            min_confidence=0.88,
            skill_priorities=(
                SkillPriority(rank=2, skill_name="风如刀刃", hero_name="暴风"),
            ),
        )

    def test_engine_handles_every_declared_upgrade_state(self):
        """声明了的状态必须真的走选卡分支，不能只是个没人用的常量。"""
        from wechat_helper.team_workflow import UPGRADE_STATES

        cards = [SkillChoice(skill_name="风如刀刃", hero_name="暴风", card_index=2)]
        for state in UPGRADE_STATES:
            with self.subTest(状态=state):
                engine = self._engine()
                intent = engine.step(state, confidence=0.95, cards=cards)
                self.assertIsNotNone(intent, msg=f"状态「{state}」没有走选卡分支")
                self.assertEqual(intent.action, "强化卡片_右")


class TeamReadyToChallengeTests(unittest.TestCase):
    def test_real_screenshot_drives_challenge_click_through_executor(self):
        frame = Image.open(JOINED_LOBBY)
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)
        detector = TeamLobbyDetector.build(
            regions=regions, screenshot_root=DEFAULT_SCREENSHOT_ROOT
        )
        # 票券数字待 Task 7 接入，这里显式补齐以验证「票券充足」主路径。
        lobby = replace(detector.detect(frame), challenge_tickets=3)

        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(controller=controller, min_confidence=0.88)
        clicks: list[tuple[int, int, int]] = []
        executor = ActionExecutor(
            controller=controller,
            click_points=_click_points(regions, frame.size),
            window_titles="永远的蔚蓝星球",
            find_window=lambda title: 100,
            is_window_foreground=lambda hwnd: True,
            click=lambda hwnd, x, y: clicks.append((hwnd, x, y)),
            dry_run=False,
            min_confidence=0.88,
        )

        intent = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)
        self.assertIsNotNone(intent, msg="队友已加入且票券充足时应产生挑战意图")

        executor.confirm_state(engine.current_state, engine.state_version)
        outcome = executor.execute(intent)
        engine.notify_result(intent, outcome)

        self.assertEqual(outcome, ActionOutcome.EXECUTED)
        self.assertEqual(len(clicks), 1)
        self.assertEqual(controller.state, RuntimeState.RUNNING)
        self.assertTrue(engine.session.challenge_started)

    def test_second_tick_does_not_click_challenge_again(self):
        """挑战成功后再来一帧 TEAM_READY，不得重复点击（一局只挑战一次）。"""
        frame = Image.open(JOINED_LOBBY)
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)
        detector = TeamLobbyDetector.build(
            regions=regions, screenshot_root=DEFAULT_SCREENSHOT_ROOT
        )
        lobby = replace(detector.detect(frame), challenge_tickets=3)

        controller = RuntimeController()
        controller.start()
        engine = TeamWorkflowEngine(controller=controller, min_confidence=0.88)
        clicks: list[tuple[int, int, int]] = []
        executor = ActionExecutor(
            controller=controller,
            click_points=_click_points(regions, frame.size),
            window_titles="永远的蔚蓝星球",
            find_window=lambda title: 100,
            is_window_foreground=lambda hwnd: True,
            click=lambda hwnd, x, y: clicks.append((hwnd, x, y)),
            dry_run=False,
            min_confidence=0.88,
        )

        first = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)
        executor.confirm_state(engine.current_state, engine.state_version)
        engine.notify_result(first, executor.execute(first))

        second = engine.step("TEAM_READY", confidence=0.95, lobby=lobby)

        self.assertIsNone(second)
        self.assertEqual(len(clicks), 1)


if __name__ == "__main__":
    unittest.main()


class EveryFixedPointActionIsRegisteredTests(unittest.TestCase):
    """引擎能产生的**每一个固定坐标动作**都必须登记过坐标。

    这条测试的由来：队员路线实机第一次跑，在合作待机页产生「聊天入口」意图，
    然后每一帧都被拒——`rejected_unregistered_action`。区域早就配进
    `config/regions.json` 了，漏的是 `runner.build` 里那份**手工维护的可点击
    动作清单**。四个新动作（聊天入口、招募页签、选择难度控件、难度弹框外空白处）
    一个都没加进去。

    所以这里不再逐个列举，而是**把清单反过来查**：从各条流水线里所有 `ACTION_*`
    常量出发，凡是走固定坐标的，都必须能在点击点表里找到。将来再加动作，忘了登记
    就会在这里红，而不是在实机上刷一屏警告。

    **它只扫 `team_workflow` 一个模块的那段时间里，这条闸对日常任务与邀请两条
    流水线是形同虚设的。** 代价当场兑现：矿区那颗「矿区商店入口」漏登记，实机上
    一进矿区就每帧被拒，一屏 `rejected_unregistered_action`，收矿雇佣一样都做不成
    ——而这正是它写出来要防的那个失效模式，一字不差。所以模块清单本身也要断言
    （`test_三条流水线都在扫描范围里`）：漏掉一条模块的表现，与漏掉一个动作一模一样。
    """

    #: 扫哪几个模块。四条流水线各一个，缺一条这条闸就对那条形同虚设。
    #: `misc_workflow`（图腾洗炼）是第四条，Task 9 补上——道理与当年漏扫
    #: `daily_workflow`/`invite_workflow` 一模一样。
    _WORKFLOW_MODULES = (
        "wechat_helper.team_workflow",
        "wechat_helper.daily_workflow",
        "wechat_helper.invite_workflow",
        "wechat_helper.misc_workflow",
        "wechat_helper.arena_workflow",
        "wechat_helper.friend_feed_workflow",
        "wechat_helper.play_hall_workflow",
        "wechat_helper.gear_daily_workflow",
        "wechat_helper.guild_workflow",
        "wechat_helper.relogin_workflow",
        "wechat_helper.campaign_workflow",
        "wechat_helper.drum_workflow",
    )

    #: 坐标由意图自带、不查表的动作，不参与本条校验。
    _CARRIES_ITS_OWN_POINT = frozenset(
        {
            "合成拖动",  # 棋盘格位随决策变化
            "洛基复制拖动",  # 独立源位置与同星主C目标，由意图携带起止坐标
            "加入按钮",  # 招募列表在滚，位置每帧不同
            "难度层勾选",  # 弹框里的行随拖动而变
            "难度列表拖动",  # 拖动手势，起止点由视觉层量出
            "准备按钮",  # 彩虹层的队员等待页，落点由 MemberWaitingDetector 现场量
            "坐骑技能",  # 战斗页右侧那个图标，落点由 MountSkillDetector 现场量
            "机关技能",  # 战斗页左侧两颗机关图标，落点由 MechanismDetector 给（固定两格）
            "一键收矿",  # 矿区底部那颗按钮，落点由 MineDetector 现场量
            "一键雇佣",  # 同上，与「一键收矿」轮流显示在同一位置
            "黄金罗盘卡片",  # 兑换商店里那张卡，落点由 MineShopDetector 现场量
            "确认购买罗盘",  # 道具购买弹框里那颗按钮，同上
            "商店弹框关闭",  # 两页共用一个动作名，红叉坐标由意图自带
            "邀请挂件",  # 浮层，盖在任意页面上，落点由 InviteDetector 现场量
            "接受邀请",  # 弹框里每条一个，落点随列表变化
            "战斗邀请弹框关闭",  # 同上，红叉由 InviteDetector 量出
            "邀请指定好友",  # 好友列表在滚，那一行的位置由 InviteDialogDetector 现场量
            "好友列表拖动",  # 拖动手势，起止点由 InviteDialogDetector 量出
            "结算宝箱",  # 彩虹层结算页上那个箱子，落点由 ResultDetector 现场量
            "点赞队友",  # 结算页队友头像旁的大拇指，落点由 ResultDetector 现场量
            "洗炼部位",  # 洗炼页左侧那一排部位，落点由 ReforgeDetector 现场量
            "自动洗炼勾选框",  # 同上，`reforge.auto_point`
            "洗炼按钮",  # 同上，`reforge.reforge_point`
            "替换按钮",  # 同上，`reforge.replace_point`
            "点英雄准备变身",  # 那一格的坐标由 `slot_point` 按格位现算，与合成拖动同源
            "变身术",  # 英雄详情页上的按钮，落点由 TransformButtonDetector 现场量
            "迷宫翻开方块",  # 地图上没翻开的方块，落点由 MazeDetector.map 现场量
            "历史关卡领宝箱",  # 哪个宝箱有红点由 CampaignDetector 现场读
            "历史关卡合成拖动",  # 格位随决策变化
            "主线机关技能",  # 落点由 CampaignDetector 给
            "主线宠物技能",  # 同上
            "主线结算返回",  # 结算页按钮随版式挪，由 CampaignDetector 现找
            "主线结算双倍奖励",  # 同上
            "竞技场胜利返回",  # 竞技场胜利页「返回」随上面内容多少上下挪，由 ArenaDetector 现找
        }
    )

    @classmethod
    def _declared_actions(cls) -> dict[str, str]:
        """三条流水线里所有 `ACTION_*` 常量 → 动作名。"""
        import importlib

        actions: dict[str, str] = {}
        for module_name in cls._WORKFLOW_MODULES:
            workflow = importlib.import_module(module_name)
            for name in dir(workflow):
                if not name.startswith("ACTION_"):
                    continue
                value = getattr(workflow, name)
                if isinstance(value, str):
                    actions[f"{module_name}.{name}"] = value
                elif isinstance(value, tuple):  # 三张强化卡片
                    for index, item in enumerate(value):
                        actions[f"{module_name}.{name}[{index}]"] = item
        return actions

    def test_三条流水线都在扫描范围里(self):
        """漏掉一条模块，与漏掉一个动作的后果完全一样，所以模块清单也要守着。

        判据不是「名单长这样」而是「凡是会产生动作意图的模块都在名单里」——
        照名单比名单等于把同一个错误抄两遍。
        """
        import pkgutil

        import wechat_helper

        producing = {
            f"wechat_helper.{info.name}"
            for info in pkgutil.iter_modules(wechat_helper.__path__)
            if info.name.endswith("_workflow")
        }

        self.assertEqual(producing, set(self._WORKFLOW_MODULES))

    def test_every_fixed_point_action_has_a_click_point(self):
        from wechat_helper.actions import FORBIDDEN_CLICK_ACTIONS
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        controller.start()
        runner = AutomationRunner.build(controller)
        points = runner._executor._click_points  # noqa: SLF001

        missing = {
            constant: action
            for constant, action in self._declared_actions().items()
            if action not in self._CARRIES_ITS_OWN_POINT
            and action not in FORBIDDEN_CLICK_ACTIONS
            and action not in points
        }

        self.assertEqual(
            missing,
            {},
            msg="这些动作引擎会产生，但没有登记坐标，实机上会每帧被拒："
            f"{sorted(missing.values())}",
        )

    def test_every_fixed_point_action_has_a_region(self):
        """漏在 `regions.json` 里的话，上一条会在装配时就 KeyError 而不是断言失败。"""
        from wechat_helper.actions import FORBIDDEN_CLICK_ACTIONS
        from wechat_helper.config import load_regions_config

        regions = load_regions_config()

        missing = sorted(
            action
            for action in self._declared_actions().values()
            if action not in self._CARRIES_ITS_OWN_POINT
            and action not in FORBIDDEN_CLICK_ACTIONS
            and action not in regions
        )

        self.assertEqual(missing, [])


class 代点退路必须有固定坐标Tests(unittest.TestCase):
    """router 代点退路（孤儿、主线让路、卡住换路）发的是普通 `CLICK`，不带坐标。

    实机 2026-12-27 06:05：「战斗邀请弹框关闭」平时由视觉层给坐标，没登记固定点，
    router 代点那一下每帧 `rejected_unregistered_action`，刷了几分钟。
    """

    def test_每一条退法都点得出去(self):
        from wechat_helper import engine_router as er
        from wechat_helper.runner import AutomationRunner
        from wechat_helper.runtime import RuntimeController

        controller = RuntimeController()
        controller.start()
        points = AutomationRunner.build(controller)._executor._click_points  # noqa: SLF001

        self.assertEqual(
            sorted({a for a in er._ESCAPE_ACTIONS.values() if a not in points}), []
        )


class ActionStringCollisionTests(unittest.TestCase):
    """同一个动作字符串不许被两个不同模块**各自定义**——除非显式登记为刻意共用。

    由来：`misc_workflow.ACTION_OPEN_EQUIP_ENHANCE` 与
    `team_workflow.ACTION_OPEN_UPGRADE` 曾经都叫「强化按钮」。`_click_points`
    是按动作字符串本身扁平存放的单一张表，撞名的两个动作会静默共用同一组
    坐标——从国王视图点「强化」实际点到的是战斗页强化选卡面板那个位置，
    表现正是「点击发得出去、门控放行、日志写着 executed，只是游戏那边什么
    都没发生」那一类，与矿鼠之家入口点在牌子上是同一类缺陷。

    **`EveryFixedPointActionIsRegisteredTests` 那两条姊妹测试结构性看不见
    这类问题**：它们只检查「动作字符串在不在表/regions 里」，检查不出
    「是哪个模块登记的、坐标语义对不对」——两个模块的同名动作只要有一方
    登记过坐标，那两条测试就都是绿的。这条测试反过来查：从各模块的
    `ACTION_*` 常量出发，同一个字符串值若被两个不同模块各自定义，一律报错，
    除非在 `_INTENTIONALLY_SHARED_VALUES` 里显式登记过。
    """

    #: **只有这里列出的字符串值允许被多个模块共用**——都对应同一颗物理按钮，
    #: 新增一项前必须先确认这一点，而不是图省事把撞车加进来当「已知情况」。
    _INTENTIONALLY_SHARED_VALUES = frozenset(
        {
            # 底栏第 4 格：一个上下文写「领地」（daily_workflow/misc_workflow
            # 从 HOME 进入合作模式或洗炼时用它进领地）、一个写「返回」
            # （team_workflow 从组队大厅退回领地），三处指的是同一颗按钮。
            "领地按钮",
            # `misc_workflow` 直接 `from daily_workflow import ACTION_BACK_ARROW`
            # 复用，不是另起一份同名字符串——两处引用的是同一个对象。
            "左下返回箭头",
            # 「模式选择」框底部那行「点击空白处关闭」。竞技场版与合作模式版两个框
            # 在同一位置，`team_workflow` 直接 `from daily_workflow import
            # ACTION_CLOSE_MODE_SELECT` 复用，同一个对象、同一处坐标。
            "模式选择空白处",
            # 未知页上边缘保底：两个引擎都从 `actions` 导入同一个常量，同一个对象、同一处坐标。
            "未知页边缘空白",
            # 自动强化／自动洗炼那条支线（`gear_daily_workflow`，2026-10-05）走的
            # 就是图腾洗炼那几页，下面五个全是**同一颗物理按钮**：首页底栏第 3 格
            # 「国王」、国王视图右侧那颗「强化」、强化页底部那个「洗炼」页签，以及
            # 「出特效」闸门框上那一对确认／取消。
            #
            # 两边各写一份而不是 import 过去，是因为图腾洗炼 2026-10-03 整块停用了，
            # **那个模块迟早要删**；到那天只要删掉它，这条支线一个字都不用动。
            "国王图标",
            "国王视图强化按钮",
            "洗炼页签",
            "出特效弹框确认",
            "出特效弹框取消",
            # 局内那几页（宝箱、选卡、单卡浮窗、英雄详情、结算）主线关卡与合作模式是同一批
            # 页面，`campaign_workflow` 直接从 `team_workflow` 导入，同一个对象、同一处坐标。
            "宝箱关闭空白区",
            "英雄详情空白处",
            "单卡浮窗点击",
            "刷新按钮",
            "返回按钮",
            "强化卡片_左",
            "强化卡片_中",
            "强化卡片_右",
        }
    )

    def test_没有两个不同模块各自定义同一个动作字符串(self):
        import importlib
        from collections import defaultdict

        by_value: dict[str, list[str]] = defaultdict(list)
        for module_name in EveryFixedPointActionIsRegisteredTests._WORKFLOW_MODULES:
            module = importlib.import_module(module_name)
            for name in dir(module):
                if not name.startswith("ACTION_"):
                    continue
                value = getattr(module, name)
                items = value if isinstance(value, tuple) else (value,)
                for item in items:
                    if isinstance(item, str):
                        by_value[item].append(f"{module_name}.{name}")

        collisions: dict[str, list[str]] = {}
        for value, owners in by_value.items():
            if value in self._INTENTIONALLY_SHARED_VALUES:
                continue
            owning_modules = {owner.rsplit(".", 1)[0] for owner in owners}
            if len(owning_modules) > 1:
                collisions[value] = sorted(owners)

        self.assertEqual(
            collisions,
            {},
            msg="以下动作字符串被两个不同模块各自定义，会在点击点表里静默共用同一组"
            "坐标——点击照常 executed，游戏那边可能什么都没发生（详见本类的"
            f"docstring）：{collisions}；若两边真的指的是同一颗物理按钮，加进"
            "_INTENTIONALLY_SHARED_VALUES 并写清楚为什么",
        )

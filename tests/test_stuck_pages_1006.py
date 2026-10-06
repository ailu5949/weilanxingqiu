# -*- coding: utf-8 -*-
"""实机 2026-10-06 下午连卡三页，三次都是「锚点框进了会变的内容」。

- 17:16 竞技场「选择对手」：三个对手战力都比我低，三张卡全变成蓝色的「快速战斗」，
  而第四个锚点取的正是**中间那张卡的按钮**（绿色双剑）→ 0.389 → UNKNOWN → 暂停。
  使用者报的是「我开了快速战斗的，为什么不会战斗」——那一页正是要点快速战斗的页面。
- 17:21 公会任务弹窗：底下多出一行「藏品【狮心纹章】…」（取决于你有哪些藏品），
  把「每日0点重置进度」顶上去 25 像素 → 0.351；同一帧「公会任务」四个字 0.879、
  **差 0.001** 过不了门槛 → 5 中 3 → UNKNOWN → 暂停。
- 15:49 好友矿场那次见 `tests/test_friend_feed.py`。

这一组钉的是**那三张实机帧**，以及修的时候差点捅出来的两个窟窿。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)


class _认页(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.签名 = load_page_signatures()
        cls.分类 = AnchorPageClassifier(cls.签名, build_anchor_matcher(cls.签名))

    def 认(self, 路径: str) -> str:
        帧 = Image.open(f"用户游戏截图/{路径}").convert("RGB").resize((598, 1116))
        return self.分类.classify(帧).state


class 选择对手Tests(_认页):
    def test_三张卡全是快速战斗时也认得出(self):
        self.assertEqual(
            "ARENA_PICK_OPPONENT", self.认("竞技场对战/选择对手_三个都能快速战斗.png")
        )

    def test_原先那几张照样认得出(self):
        for 名 in ("匹配不满意，点击右下角换一批1次后画面",
                   "匹配不满意，点击右下角换一批3次后画面",
                   "点击匹配画面1",
                   "点击匹配会匹配到三个人，三个人战力都不同，加分也不同"):
            self.assertEqual("ARENA_PICK_OPPONENT", self.认(f"竞技场对战/{名}.png"), 名)

    def test_卡片上的东西一个都不许当锚点(self):
        """头像、名字、战力、加分、以及那颗按钮——全都随对手变。

        **四张取材截图里中间那张卡恰好全是绿剑**，所以这件事一直没被发现：
        又一次「留出集里变的不是我假设不变的那一维」。
        """
        名字 = [a.name for a in self.签名["ARENA_PICK_OPPONENT"].anchors]
        self.assertNotIn("中间剑图标", 名字)
        卡片区 = [a.name for a in self.签名["ARENA_PICK_OPPONENT"].anchors
                  if 0.20 <= a.region.y <= 0.86]
        self.assertEqual([], 卡片区, "锚点落进了三张卡的范围")

    def test_快速战斗提示框仍然盖得过它(self):
        """点了快速战斗会弹确认框；它比本页多一个锚点，所以照样赢。"""
        self.assertEqual(
            "ARENA_QUICK_PROMPT",
            self.认("竞技场对战/点击蓝色的【快速战斗】图标说明我战力远高于对手，弹出快速战斗提示.png"),
        )


class 公会任务弹窗Tests(_认页):
    def test_底下多一行藏品说明时也认得出(self):
        self.assertEqual(
            "GUILD_TASKS", self.认("工会任务/工会任务弹窗_全部做完_多一行藏品说明.png")
        )

    def test_原先那两张照样认得出(self):
        for 名 in ("工会任务​-完成公会任务后，点开工会任务弹窗，逐个领取",
                   "工会任务​-完成公会任务后，点开工会任务弹窗，全部领取完，"
                   "上面宝箱待领取（简化操作可以从左到右三个宝箱依次点击一次）"):
            self.assertEqual("GUILD_TASKS", self.认(f"工会任务/{名}.png"), 名[:30])

    def test_底下那块会变的文字不许当锚点(self):
        名字 = [a.name for a in self.签名["GUILD_TASKS"].anchors]
        self.assertNotIn("每日0点重置进度", 名字)

    def test_标题那个锚点必须留着(self):
        """**四个角与底部丝带都只是「深色背景上的一块浅色面板角」，一点区分度都没有。**

        实测竞技场「确认挑战」页在那五处分别是 0.971/0.963/0.933/0.888/0.915——
        五个全中。修这一页时一度把标题换成第四个角，当场把确认挑战认成了公会任务。
        """
        名字 = [a.name for a in self.签名["GUILD_TASKS"].anchors]
        self.assertIn("公会任务标题", 名字)

    def test_确认挑战页不许被认成公会任务(self):
        for 名 in ("对手战力比自己高", "对手战力比自己低"):
            self.assertEqual("ARENA_CONFIRM", self.认(f"竞技场对战/{名}.png"), 名)

    def test_宝箱领取成功弹窗仍然盖得过它(self):
        self.assertEqual(
            "GUILD_REWARD",
            self.认("工会任务/工会任务​-完成公会任务后，点开工会任务弹窗，"
                   "宝箱领取成功弹窗，点空白处关闭.png"),
        )


class 没有可领的就走人Tests(unittest.TestCase):
    """使用者 2026-10-06：「如果没有可以领取的奖励，可以返回，不应该中断。」

    流程本来就是这么写的——真正卡住的是上面那一页认不出来。这一组把它钉死。
    """

    def test_四行都不是领取时读成没有可领的(self):
        """那一帧两行是青绿的「前往」、两行是浅底绿字的**「已完成」**。

        「已完成」是按钮的**第三张脸**，黄、青占比都不够，所以读成 `None`
        ——预期之内，不是缺素材（见 `GuildTasksSnapshot.claimable`）。
        """
        from wechat_helper.guild_detector import GuildDetector

        帧 = Image.open("用户游戏截图/工会任务/工会任务弹窗_全部做完_多一行藏品说明.png")
        快照 = GuildDetector().tasks(帧.convert("RGB"))

        self.assertEqual((False, False, None, None), 快照.claimable)
        self.assertIsNone(快照.next_row())

    def test_没有可领的就点完宝箱关掉弹窗(self):
        from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
        from wechat_helper import guild_workflow as gw

        def 意图(action, state="GUILD_TASKS", confidence=0.95):
            return ActionIntent(action=action, kind=ActionKind.CLICK, state=state,
                                state_version=1, confidence=confidence)

        class _计数器:
            completed = 0

            def record_completed(self):
                type(self).completed += 1

        流 = gw.GuildFlow(claim_tasks=True, donate=False, bargain=False,
                          tasks_progress=_计数器())
        流.start_round()

        空 = type("空", (), {"next_row": lambda self: None})()
        点过 = []
        for _ in range(len(gw.ACTION_CLAIM_CHESTS)):
            意 = 流.step("GUILD_TASKS", 0.95, 意图, tasks=空)
            点过.append(意.action)
            流.notify(意, ActionOutcome.EXECUTED)

        self.assertEqual(list(gw.ACTION_CLAIM_CHESTS), 点过, "三个进度宝箱各点一次")
        self.assertEqual(
            gw.ACTION_CLOSE_TASKS,
            流.step("GUILD_TASKS", 0.95, 意图, tasks=空).action,
            "没有可领的就该关掉弹窗走人，不是停在那儿",
        )


if __name__ == "__main__":
    unittest.main()


class 换满五次之后Tests(_认页):
    """实机 2026-10-06 22:00：开着快速战斗，五批都没碰到能快速战斗的对手。

    第 5 次「换一批」之后，右下角那颗按钮变成「✕ 放弃」，而「换一批」三个字当时是
    锚点之一 → 0.280 → UNKNOWN → 暂停——**那一刻正是该按「中→左→右」点开看战力的
    时候**。使用者原话：「此时应该按照中-左-右的方式点战斗图标来匹配战力，跟比自己
    战力低的人打」。挑人的逻辑本来就是这么写的，卡住的又只是认页面这一步。
    """

    def test_变成放弃之后照样认得出(self):
        self.assertEqual(
            "ARENA_PICK_OPPONENT", self.认("竞技场对战/选择对手_换满5次变成放弃_9比16.png")
        )

    def test_右下角那颗按钮不许当锚点(self):
        """它有两张脸：「换一批（N/5）」与「✕ 放弃」。"""
        名字 = [a.name for a in self.签名["ARENA_PICK_OPPONENT"].anchors]
        self.assertNotIn("换一批文字", 名字)
        右下 = [a.name for a in self.签名["ARENA_PICK_OPPONENT"].anchors
                if a.region.x >= 0.65 and a.region.y >= 0.85]
        self.assertEqual([], 右下)

    def test_换满五次就按中左右挨个点开看战力(self):
        from wechat_helper.policy import arena_policy as ap

        挑 = ap.OpponentPicker(quick_battle=True)
        for _ in range(ap.MAX_REFRESHES):
            self.assertEqual(ap.PICK_REFRESH, 挑.on_pick_page(quick_left=False, quick_right=False))
            挑.on_refreshed()

        self.assertEqual(ap.PICK_INSPECT_MIDDLE, 挑.on_pick_page(quick_left=False, quick_right=False))
        self.assertEqual(ap.CONFIRM_CANCEL, 挑.on_confirm_page(enemy_power=1404, my_power=1200))
        self.assertEqual(ap.PICK_INSPECT_LEFT, 挑.on_pick_page(quick_left=False, quick_right=False))
        self.assertEqual(ap.CONFIRM_FIGHT, 挑.on_confirm_page(enemy_power=1023, my_power=1200),
                         "比我低就打")

    def test_中左都比我高就打右边那个(self):
        """兜底：换满之后中、左都比我高，右边那个**不比战力**直接打
        （2026-10-05 竞技场设计里使用者定的，免得一张票白白耗着不打）。"""
        from wechat_helper.policy import arena_policy as ap

        挑 = ap.OpponentPicker(quick_battle=True)
        for _ in range(ap.MAX_REFRESHES):
            挑.on_pick_page(quick_left=False, quick_right=False)
            挑.on_refreshed()
        for 位 in (ap.PICK_INSPECT_MIDDLE, ap.PICK_INSPECT_LEFT):
            self.assertEqual(位, 挑.on_pick_page(quick_left=False, quick_right=False))
            挑.on_confirm_page(enemy_power=9999, my_power=1200)

        self.assertEqual(ap.PICK_INSPECT_RIGHT, 挑.on_pick_page(quick_left=False, quick_right=False))
        self.assertEqual(ap.CONFIRM_FIGHT, 挑.on_confirm_page(enemy_power=9999, my_power=1200))


class 挂机奖励新版Tests(_认页):
    """实机 2026-10-06 22:06（9:16 画面）：领地页点「挂机奖励入口」之后卡住。

    左下那颗按钮有两张脸：旧版写着「快速扫荡」，有特权的号上是「使用特权」并多一个
    「特权额外扫荡次数」气泡。它曾是三个锚点之一（0.357），三缺一 → UNKNOWN → 暂停，
    而这一页正是要点「领取」的那一页。
    """

    def test_新版有特权按钮时也认得出(self):
        self.assertEqual("IDLE_REWARD", self.认("9比16/挂机奖励_新版_有特权按钮.png"))

    def test_旧版两张照样认得出(self):
        for 名 in ("02挂机奖励领取页，当前显示有可以领取的奖励",
                   "04领取完毕后没有可领取，按钮灰色，点空白处关闭即完成"):
            self.assertEqual("IDLE_REWARD", self.认(f"挂机奖励/{名}.png"), 名[:12])

    def test_左下那颗按钮与关卡名都不许当锚点(self):
        名字 = [a.name for a in self.签名["IDLE_REWARD"].anchors]
        self.assertNotIn("快速扫荡按钮", 名字)
        self.assertEqual(3, len(名字))

    def test_领取成功提示仍然盖得过它(self):
        self.assertEqual(
            "MINE_PURCHASE_REWARD",
            self.认("挂机奖励/03点击领取弹出的领取成功提示，点击底部空白处关闭.png"),
        )

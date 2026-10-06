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


class 队友已进来Tests(_认页):
    """实机 2026-10-06 22:56（9:16 画面）：队友已经进来、页面停在「挑战」按钮前，程序一个
    动作都没产生，17 秒后被人按了暂停。

    `TEAM_READY` 三个锚点里的「方案图标」框的是**右下角那颗「方案」按钮**，而有的账号
    （第 1 层版面）那里根本没有这颗按钮 → 0.092 → 整页 UNKNOWN。它当初是为了和队员等待页
    区分开才加的，但真正管区分的是「请离」与「挑战」那两个。
    """

    _帧 = "合作补充/队友已进来_停在挑战按钮前_已归一化598x1116.png"

    def test_没有方案按钮的版面也认得出(self):
        self.assertEqual("TEAM_READY", self.认(self._帧))

    def test_原先两张取材照样认得出(self):
        self.assertEqual("TEAM_READY", self.认("Windows图5_匹配成功.png"))
        self.assertEqual("TEAM_READY", self.认("匹配到队友.png"))

    def test_方案图标不许再当锚点(self):
        """账号不同、版面不同，右下角那颗按钮有没有都不一定。"""
        名字 = [a.name for a in self.签名["TEAM_READY"].anchors]
        self.assertNotIn("方案图标", 名字)
        self.assertEqual({"请离按钮", "挑战按钮"}, {"请离按钮", "挑战按钮"} & set(名字))

    def test_队员等待页仍然不会被认成它(self):
        """队员页同样有「队长」牌子（0.948），所以区分仍靠「请离」与「挑战」按钮——
        队员页那里是「退队」与「等待队长进入挑战」。点了挑战的位置只会点到别处。"""
        for 名 in ("加入队伍后_合作券文字移到按钮下方", "加入队伍后_合作券文字移到按钮下方_留出"):
            self.assertEqual("MEMBER_WAITING", self.认(f"组队当队员/{名}.png"), 名)

    def test_空大厅仍然认成空大厅(self):
        self.assertEqual("TEAM_LOBBY_EMPTY", self.认("Windows图3_组队大厅.png"))


class 点开对手的落点Tests(_认页):
    """实机 2026-10-06 23:15：换满 5 批之后按「中→左→右」点开看战力，程序点的是**卡片
    上半部分的人物立绘**（y≈0.34／0.40），弹出的是对手的**详情卡**（有「放弃」「挑战他！」，
    不显示战力对比），而不是使用者截图里那个能比战力的「确认挑战」页 → 认不出 → 暂停。
    正确的落点是卡片**下面那颗两把剑的绿色按钮**（有快速战斗的卡上它是蓝色的）。

    **登记的坐标是「按截图量」的，这类错误没有任何自动手段能发现**——点击照常 executed，
    游戏那边打开了另一个页面。所以这里拿一张真实帧去验：落点中心的像素必须是那颗按钮的颜色。
    """

    _帧 = "竞技场对战/选择对手_换满5次变成放弃_9比16.png"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import json

        with open("config/regions.json", encoding="utf-8") as f:
            cls.区域 = json.load(f)
        cls.像素 = Image.open(f"用户游戏截图/{cls._帧}").convert("RGB").resize((598, 1116))

    def _绿色重心偏差(self, 名: str) -> float:
        """以落点中心为中心取一个比按钮略大的窗口，算窗口里绿色像素的重心与落点中心差几个像素。

        **不看中心那一个像素**：按钮正中是一把白色的剑，不是绿底。按钮是个圆，绿色部分的
        重心就是圆心；落点要是压在人物立绘上，窗口里几乎没有绿色，或者重心偏得很远。
        """
        import numpy as np

        x, y, w, h = self.区域[名]
        cx, cy = (x + w / 2) * 598, (y + h / 2) * 1116
        x0, x1 = int(cx - 60), int(cx + 60)
        y0, y1 = int(cy - 60), int(cy + 60)
        a = np.asarray(self.像素).astype(int)[y0:y1, x0:x1]
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        绿 = (g > r + 25) & (g > b + 20) & (g > 170)
        self.assertGreater(int(绿.sum()), 1500, f"{名} 附近几乎没有绿色——落点不在剑按钮上")
        ys, xs = np.nonzero(绿)
        return float(np.hypot(xs.mean() + x0 - cx, ys.mean() + y0 - cy))

    def test_三个落点都压在绿色的剑按钮上(self):
        for 名 in ("竞技场对手左", "竞技场对手中", "竞技场对手右"):
            self.assertLess(self._绿色重心偏差(名), 8.0, 名)

    def test_不再点卡片上半部分的立绘(self):
        for 名 in ("竞技场对手左", "竞技场对手中", "竞技场对手右"):
            self.assertGreater(self.区域[名][1], 0.65, 名)

    def test_中间那张卡的按钮比两边高(self):
        """中间的卡整体抬高了一截，三个落点不能共用一个 y。"""
        self.assertLess(self.区域["竞技场对手中"][1], self.区域["竞技场对手左"][1])

    def test_落点不会掉进9比16的白边(self):
        for 名 in ("竞技场对手左", "竞技场对手中", "竞技场对手右"):
            self.assertGreater(self.区域[名][1], 0.055, 名)

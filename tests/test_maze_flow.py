# -*- coding: utf-8 -*-
"""迷宫寻宝（公会 → 远征大厅）：只领任务奖励与免费礼包。

实机 2026-12-18 走过一遍：

    公会页 →「远征大厅」→ 弹窗里点「迷宫寻宝」卡 → 探索页
        →「任务」页签：逐条点金黄「领取」→ 弹「恭喜获得」→ 点空白处
        →「探索」页签 →「礼包」按钮 → 每日福利（免费）、每日特权礼（要看广告，广告会员可直接点）
        → 红叉 → 左下返回箭头（回到公会页）

输入来自 `用户游戏截图/迷宫寻宝/` 的实机截图。**这些截图都是取材，识别分数是自比，不能当
作未见画面上的准确率。**
"""
import unittest
from pathlib import Path

from PIL import Image

from tests.test_guild import _意图
from wechat_helper import guild_workflow as gw
from wechat_helper.actions import ActionOutcome
from wechat_helper.config import ConfigError, GuildSettings, _parse_guild
from wechat_helper.maze_detector import MazeDetector, MazeGiftSnapshot, MazeTasksSnapshot

_根 = Path(__file__).resolve().parents[1] / "用户游戏截图" / "迷宫寻宝"


def _图(名: str) -> Image.Image:
    return Image.open(_根 / f"{名}.png").convert("RGB")


class 识别Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.检测 = MazeDetector()

    def test_任务页只把金黄的领取读成可点(self):
        # 06：两条可领、三条「前往」；11：领完一条后只剩一条可领；13：一条都没有。
        self.assertEqual((True, True, False, False, False),
                         self.检测.tasks(_图("06_任务页")).claimable)
        self.assertEqual((True, False, False, False, False),
                         self.检测.tasks(_图("11_任务页_领完一个后")).claimable)
        self.assertIsNone(self.检测.tasks(_图("13_关弹框后任务页")).next_row())

    def test_前往按钮永远不是可点(self):
        for 名 in ("06_任务页", "11_任务页_领完一个后", "13_关弹框后任务页"):
            行 = self.检测.tasks(_图(名)).claimable
            self.assertEqual(行.count(True), sum(1 for x in 行 if x is True))
            self.assertFalse(any(x for x in 行[2:]), 名)

    def test_礼包页按行标题认人_领完后特权礼上移(self):
        self.assertEqual(MazeGiftSnapshot(welfare_row=1, privilege_row=2),
                         self.检测.gift(_图("16_礼包")))
        self.assertEqual(MazeGiftSnapshot(welfare_row=None, privilege_row=1),
                         self.检测.gift(_图("18_关弹框后礼包")))

    def test_别的页面读不出礼包行(self):
        for 名 in ("14_探索页", "06_任务页", "02_远征大厅"):
            self.assertEqual(MazeGiftSnapshot(None, None), self.检测.gift(_图(名)), 名)


class 页面签名Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from wechat_helper import page_signatures as ps

        sigs = ps.load_page_signatures()
        cls.分类 = ps.AnchorPageClassifier(sigs, ps.build_anchor_matcher(sigs))

    def _认(self, 名: str) -> str:
        return self.分类.classify(_图(名).resize((598, 1116), Image.LANCZOS)).state

    def test_各页认得出(self):
        期望 = {
            "02_远征大厅": "MAZE_HALL",
            "14_探索页": "MAZE_HOME",
            "37_继续翻开": "MAZE_HOME",
            "06_任务页": "MAZE_TASKS",
            "13_关弹框后任务页": "MAZE_TASKS",
            "16_礼包": "MAZE_GIFT",
            "18_关弹框后礼包": "MAZE_GIFT",
            "07_领取任务奖励后": "MAZE_REWARD",
            "17_领每日福利后": "MAZE_REWARD",
            "38_奖励页": "MAZE_REWARD_TRACK",
            "40_关弹框后奖励条": "MAZE_REWARD_TRACK",
            "39_领进度奖励": "MAZE_REWARD",
            "41_关奖励条后": "MAZE_HOME",
            "47_迷宫返回箭头实测": "GUILD_HOME",
            "ScreenShot_2026-12-18_124146_857": "MAZE_THORN",
            "ScreenShot_2026-12-18_124156_878": "MAZE_HOME",
        }
        for 名, 状态 in 期望.items():
            self.assertEqual(状态, self._认(名), 名)

    def test_荆棘弹框先请求互助再红叉_不碰花钻石的按钮(self):
        from wechat_helper import guild_workflow as gw
        self.assertIn(gw.ACTION_MAZE_THORN_CLOSE, gw.MAZE_ACTIONS)
        self.assertEqual(gw.ACTION_MAZE_THORN_CLOSE, gw.ESCAPE_ACTIONS["MAZE_THORN"])
        名单 = [n for n in gw.MAZE_ACTIONS if "恢复行动" in n or "脱困" in n]
        self.assertEqual([], 名单)
        self.assertIn(gw.ACTION_MAZE_THORN_HELP, gw.MAZE_ACTIONS)

    def test_请求互助的落点在按钮里_且不压到恢复行动(self):
        import json
        区 = json.load(open(_根.parents[1] / "config" / "regions.json", encoding="utf-8"))
        x, y, w, h = 区[gw.ACTION_MAZE_THORN_HELP]
        中 = (x + w / 2, y + h / 2)
        # 124146 那张：请求互助 x 349~544 / 629，y 797~862 / 1172；恢复行动 x 84~279。
        self.assertTrue(349 / 629 <= 中[0] <= 544 / 629)
        self.assertTrue(797 / 1172 <= 中[1] <= 862 / 1172)
        self.assertGreater(x, 279 / 629)

    def test_荆棘弹框点一次互助_还在就红叉(self):
        流程 = _流程()
        流程.start_round()
        第一下 = 流程.step("MAZE_THORN", 0.95, _意图, tasks=None, bargain=None)
        self.assertEqual(gw.ACTION_MAZE_THORN_HELP, 第一下.action)
        流程.notify(第一下, ActionOutcome.EXECUTED)
        第二下 = 流程.step("MAZE_THORN", 0.95, _意图, tasks=None, bargain=None)
        self.assertEqual(gw.ACTION_MAZE_THORN_CLOSE, 第二下.action)

    def test_迷宫的恭喜获得不再被认成矿区那个(self):
        self.assertNotEqual("MINE_PURCHASE_REWARD", self._认("07_领取任务奖励后"))

    def test_每个迷宫状态都归公会流程管(self):
        for 状态 in gw.MAZE_STATES:
            self.assertIn(状态, gw.GUILD_STATES)
            self.assertIn(状态, gw.ESCAPE_ACTIONS)


class _模拟游戏:
    """按实机走过的路径做的极简游戏：只回答「点了这个之后到哪一页」。"""

    def __init__(self, *, 可领=2, 福利=True, 特权礼=True, 红点=((0, 2), (1, 0))):
        self.红点 = list(红点)
        self.页 = "GUILD_HOME"
        self.可领 = 可领
        self.福利 = 福利
        self.特权礼 = 特权礼
        self.返回页 = "MAZE_HOME"
        self.点击: list[str] = []

    def 读数(self):
        if self.页 == "MAZE_TASKS":
            行 = tuple(True if i < self.可领 else False for i in range(5))
            return MazeTasksSnapshot(claimable=行), None
        if self.页 == "MAZE_GIFT":
            行 = [n for n, 在 in (("福利", self.福利), ("特权礼", self.特权礼)) if 在]
            快照 = MazeGiftSnapshot(
                welfare_row=(行.index("福利") + 1) if "福利" in 行 else None,
                privilege_row=(行.index("特权礼") + 1) if "特权礼" in 行 else None,
            )
            return None, 快照
        if self.页 == "MAZE_REWARD_TRACK":
            from wechat_helper.maze_detector import MazeTrackSnapshot
            格 = tuple(tuple((r, c) in self.红点 for c in range(5)) for r in range(2))
            return MazeTrackSnapshot(dots=格), None
        return None, None

    def 点(self, 动作: str):
        self.点击.append(动作)
        转移 = {
            ("GUILD_HOME", gw.ACTION_OPEN_MAZE_HALL): "MAZE_HALL",
            ("MAZE_HALL", gw.ACTION_MAZE_CARD): "MAZE_HOME",
            ("MAZE_HALL", gw.ACTION_CLOSE_MAZE_HALL): "GUILD_HOME",
            ("MAZE_HOME", gw.ACTION_MAZE_TASKS_TAB): "MAZE_TASKS",
            ("MAZE_HOME", gw.ACTION_MAZE_GIFT_BUTTON): "MAZE_GIFT",
            ("MAZE_HOME", gw.ACTION_MAZE_BACK): "GUILD_HOME",
            ("MAZE_TASKS", gw.ACTION_MAZE_EXPLORE_TAB): "MAZE_HOME",
            ("MAZE_GIFT", gw.ACTION_MAZE_GIFT_CLOSE): "MAZE_HOME",
            ("MAZE_REWARD", gw.ACTION_MAZE_BLANK): self.返回页,
            ("MAZE_HOME", gw.ACTION_MAZE_REWARD_BUTTON): "MAZE_REWARD_TRACK",
            ("MAZE_REWARD_TRACK", gw.ACTION_MAZE_TRACK_CLOSE): "MAZE_HOME",
        }
        格 = [(r, c) for r in range(2) for c in range(5)
              if 动作 == gw.ACTION_MAZE_TRACK_CELLS[r * 5 + c]]
        if 格 and self.页 == "MAZE_REWARD_TRACK":
            self.红点.remove(格[0])
            self.返回页, self.页 = "MAZE_REWARD_TRACK", "MAZE_REWARD"
            return
        if 动作 in gw.ACTION_MAZE_CLAIM_ROWS and self.页 == "MAZE_TASKS":
            self.可领 -= 1
            self.返回页, self.页 = "MAZE_TASKS", "MAZE_REWARD"
        elif 动作 in gw.ACTION_MAZE_GIFT_ROWS and self.页 == "MAZE_GIFT":
            行 = int(动作[-2]) if 动作[-2].isdigit() else 1
            名单 = [n for n, 在 in (("福利", self.福利), ("特权礼", self.特权礼)) if 在]
            谁 = 名单[行 - 1]
            if 谁 == "福利":
                self.福利 = False
            else:
                self.特权礼 = False
            self.返回页, self.页 = "MAZE_GIFT", "MAZE_REWARD"
        elif (self.页, 动作) in 转移:
            self.页 = 转移[(self.页, 动作)]
        elif 动作 == gw.ACTION_LEAVE_GUILD:
            self.页 = "领地"


def _跑(游戏: _模拟游戏, 流程: "gw.GuildFlow", *, 最多=80):
    流程.start_round()
    for _ in range(最多):
        if 游戏.页 == "领地":
            return
        任务, 礼包 = 游戏.读数()
        意图 = 流程.step(游戏.页, 0.95, _意图, tasks=任务, bargain=礼包)
        if 意图 is None:
            raise AssertionError(f"停在 {游戏.页} 没有动作")
        游戏.点(意图.action)
        流程.notify(意图, ActionOutcome.EXECUTED)
    raise AssertionError(f"走了 {最多} 步还没回到领地页：{游戏.点击[-12:]}")


def _流程(**kw) -> "gw.GuildFlow":
    参数 = dict(claim_tasks=False, donate=False, bargain=False, maze_tasks=True, maze_gift=True)
    参数.update(kw)
    return gw.GuildFlow(**参数)


class 流程Tests(unittest.TestCase):
    def test_进度条有红点的格逐个领完再关面板(self):
        游戏 = _模拟游戏(可领=0)
        _跑(游戏, _流程(maze_gift=False))
        格 = [a for a in 游戏.点击 if a in gw.ACTION_MAZE_TRACK_CELLS]
        self.assertEqual(
            [gw.ACTION_MAZE_TRACK_CELLS[2], gw.ACTION_MAZE_TRACK_CELLS[5]], 格)
        self.assertEqual([], 游戏.红点)
        self.assertIn(gw.ACTION_MAZE_TRACK_CLOSE, 游戏.点击)

    def test_进度条没有红点只开关一下(self):
        游戏 = _模拟游戏(可领=0, 红点=())
        _跑(游戏, _流程(maze_gift=False))
        self.assertEqual(1, 游戏.点击.count(gw.ACTION_MAZE_REWARD_BUTTON))
        self.assertFalse(any(a in gw.ACTION_MAZE_TRACK_CELLS for a in 游戏.点击))

    def test_关掉领取任务奖励就不碰进度条(self):
        游戏 = _模拟游戏()
        _跑(游戏, _流程(maze_tasks=False))
        self.assertNotIn(gw.ACTION_MAZE_REWARD_BUTTON, 游戏.点击)

    def test_红点点了不消失_点满上限就收手(self):
        class 卡住(_模拟游戏):
            def 点(self, 动作):
                super().点(动作)
                if self.页 == "MAZE_REWARD" and self.返回页 == "MAZE_REWARD_TRACK":
                    self.红点 = [(0, 0)]
        游戏 = 卡住(可领=0)
        _跑(游戏, _流程(maze_gift=False), 最多=200)
        格 = [a for a in 游戏.点击 if a in gw.ACTION_MAZE_TRACK_CELLS]
        self.assertEqual(gw.MAX_MAZE_TRACK_CLAIMS, len(格))

    def test_任务逐条领完_礼包福利领了_广告会员再领特权礼(self):
        游戏 = _模拟游戏(可领=2)
        _跑(游戏, _流程(ad_member=True))
        领 = [a for a in 游戏.点击 if a in gw.ACTION_MAZE_CLAIM_ROWS]
        self.assertEqual(2, len(领))
        self.assertEqual(0, 游戏.可领)
        self.assertFalse(游戏.福利)
        self.assertFalse(游戏.特权礼)
        self.assertEqual(gw.ACTION_LEAVE_GUILD, 游戏.点击[-1])

    def test_不是广告会员就不碰每日特权礼(self):
        游戏 = _模拟游戏()
        _跑(游戏, _流程(ad_member=False))
        self.assertFalse(游戏.福利)
        self.assertTrue(游戏.特权礼, "特权礼要看广告，非会员不点")

    def test_只开任务不进礼包页(self):
        游戏 = _模拟游戏()
        _跑(游戏, _流程(maze_gift=False))
        self.assertNotIn(gw.ACTION_MAZE_GIFT_BUTTON, 游戏.点击)
        self.assertEqual(0, 游戏.可领)

    def test_只开礼包不进任务页(self):
        游戏 = _模拟游戏()
        _跑(游戏, _流程(maze_tasks=False))
        self.assertNotIn(gw.ACTION_MAZE_TASKS_TAB, 游戏.点击)
        self.assertFalse(游戏.福利)

    def test_都关着就不进远征大厅(self):
        游戏 = _模拟游戏()
        _跑(游戏, _流程(maze_tasks=False, maze_gift=False))
        self.assertNotIn(gw.ACTION_OPEN_MAZE_HALL, 游戏.点击)

    def test_从不点付费礼包行_也没有第三行的动作(self):
        self.assertEqual(2, len(gw.ACTION_MAZE_GIFT_ROWS))
        游戏 = _模拟游戏()
        _跑(游戏, _流程(ad_member=True))
        for 动作 in 游戏.点击:
            self.assertNotIn("第3行", 动作)

    def test_青绿前往行永远不点(self):
        游戏 = _模拟游戏(可领=0)
        _跑(游戏, _流程(maze_gift=False))
        self.assertEqual([], [a for a in 游戏.点击 if a in gw.ACTION_MAZE_CLAIM_ROWS])

    def test_间隔内不再去_到点再去(self):
        时钟 = [0.0]
        流程 = _流程(maze_interval_minutes=60, clock=lambda: 时钟[0])
        _跑(_模拟游戏(), 流程)
        时钟[0] = 3599
        流程.start_round()
        self.assertFalse(流程.pending)
        时钟[0] = 3600
        流程.start_round()
        self.assertTrue(流程.pending)

    def test_同一天特权礼点过就不再点(self):
        流程 = _流程(ad_member=True, today=lambda: "2026-12-18")
        _跑(_模拟游戏(), 流程)
        流程._maze_last_at = None
        游戏 = _模拟游戏()  # 列表里又出现了两份（比如游戏刷新）
        _跑(游戏, 流程)
        self.assertTrue(游戏.福利 and 游戏.特权礼, "当天点过的不再点")

    def test_大厅点不进去三次就放弃并关掉大厅(self):
        class 点不进(_模拟游戏):
            def 点(self, 动作):
                self.点击.append(动作)
                if 动作 == gw.ACTION_OPEN_MAZE_HALL:
                    self.页 = "MAZE_HALL"
                elif 动作 == gw.ACTION_CLOSE_MAZE_HALL:
                    self.页 = "GUILD_HOME"
                elif 动作 == gw.ACTION_LEAVE_GUILD:
                    self.页 = "领地"

        游戏 = 点不进()
        _跑(游戏, _流程())
        self.assertLessEqual(游戏.点击.count(gw.ACTION_MAZE_CARD), gw.MAX_MAZE_ENTRY_CLICKS)
        self.assertIn(gw.ACTION_CLOSE_MAZE_HALL, 游戏.点击)

    def test_孤儿页自愈每页都有退路(self):
        for 状态 in gw.MAZE_STATES:
            self.assertIn(gw.ESCAPE_ACTIONS[状态], gw.MAZE_ACTIONS)

    def test_迷宫恭喜获得用迷宫自己的空白处(self):
        self.assertEqual(gw.ACTION_MAZE_BLANK, gw.blank_action("MAZE_REWARD"))
        self.assertEqual(gw.ACTION_REWARD_BLANK, gw.blank_action("GUILD_REWARD"))


class 自动探索Tests(unittest.TestCase):
    """2026-12-20：翻开没翻开的方块把行动力花掉。实机一块 1 点、翻开前走路不耗。"""

    @classmethod
    def setUpClass(cls):
        cls.检测 = MazeDetector()

    def test_地图上找得到没翻开的方块_且不把冰面水晶当格子(self):
        for 名 in ("26_点远处蘑菇怪", "33_战斗返回后", "14_探索页"):
            快照 = self.检测.map(_图(名))
            self.assertGreaterEqual(快照.count, 12, 名)
            if 名 != "14_探索页":  # 26／33 地图在最底，顶上全是冰面水晶，一块都不能算
                self.assertTrue(all(y > 0.38 * 1116 for _, y in 快照.tile_points), 名)
            for x, y in 快照.tile_points:
                self.assertGreater(y, 0.15 * 1116, 名)  # 标题栏以上不算
                self.assertFalse(x > 0.62 * 598 and y > 0.825 * 1116, 名)  # 右下三颗圆按钮

    def test_别的页面读不出方块(self):
        for 名 in ("06_任务页", "16_礼包", "01_公会页"):
            self.assertEqual(0, self.检测.map(_图(名)).count, 名)

    def _流程(self, **kw):
        时钟 = [0.0]
        流程 = gw.GuildFlow(
            claim_tasks=False, donate=False, bargain=False, maze_tasks=False, maze_gift=False,
            maze_explore=True, clock=lambda: 时钟[0], **kw,
        )
        流程.start_round()
        return 流程, 时钟

    def _看(self, 流程, 数):
        from wechat_helper.maze_detector import MazeMapSnapshot
        点 = tuple((100 + i * 70, 800) for i in range(数))
        return 流程.step("MAZE_HOME", 0.95, _意图, tasks=MazeMapSnapshot(tile_points=点))

    def test_翻方块点的是现场量的坐标_点完等画面变(self):
        from wechat_helper.actions import ActionKind
        流程, 时钟 = self._流程()
        第一下 = self._看(流程, 5)
        self.assertEqual(gw.ACTION_MAZE_OPEN_TILE, 第一下.action)
        self.assertIs(ActionKind.CLICK_AT, 第一下.kind)
        self.assertIsNotNone(第一下.point)
        流程.notify(第一下, ActionOutcome.EXECUTED)
        self.assertIsNone(self._看(流程, 5))  # 3 秒内不重点
        时钟[0] += 4
        第二下 = self._看(流程, 4)  # 少了一块：成功
        self.assertEqual(gw.ACTION_MAZE_OPEN_TILE, 第二下.action)

    def test_方块数不少连着三次就收手_转去领奖励(self):
        流程, 时钟 = self._流程()
        点过 = 0
        for _ in range(12):
            意图 = self._看(流程, 5)
            if 意图 is not None and 意图.action == gw.ACTION_MAZE_OPEN_TILE:
                点过 += 1
                流程.notify(意图, ActionOutcome.EXECUTED)
            elif 意图 is not None:
                break
            时钟[0] += 4
        self.assertLessEqual(点过, gw.MAX_MAZE_EXPLORE_STALLS + 1)
        self.assertFalse(流程._maze_explore_todo)

    def test_每轮最多翻几块(self):
        流程, 时钟 = self._流程(maze_explore_max=2)
        数, 点过 = 20, 0
        for _ in range(10):
            意图 = self._看(流程, 数)
            if 意图 is not None and 意图.action == gw.ACTION_MAZE_OPEN_TILE:
                点过 += 1
                数 -= 1
                流程.notify(意图, ActionOutcome.EXECUTED)
            时钟[0] += 4
        self.assertEqual(2, 点过)

    def test_没开自动探索就不翻(self):
        流程 = _流程()
        流程.start_round()
        self.assertFalse(流程._maze_explore_todo)

    def test_配置读得进来_默认关(self):
        关 = _parse_guild({
            "领取任务奖励": False, "检查间隔分钟": 180, "每日捐献": False, "美人鱼砍价": False,
            "砍价时间": 0, "迷宫寻宝": {"领取任务奖励": True},
        })
        self.assertFalse(关.maze_explore)
        self.assertEqual(10, 关.maze_explore_max)
        开 = _parse_guild({
            "领取任务奖励": False, "检查间隔分钟": 180, "每日捐献": False, "美人鱼砍价": False,
            "砍价时间": 0, "迷宫寻宝": {"自动探索": True, "每轮最多翻几块": 6},
        })
        self.assertTrue(开.maze_explore)
        self.assertEqual(6, 开.maze_explore_max)
        with self.assertRaises(ConfigError):
            _parse_guild({
                "领取任务奖励": False, "检查间隔分钟": 180, "每日捐献": False, "美人鱼砍价": False,
                "砍价时间": 0, "迷宫寻宝": {"每轮最多翻几块": 0},
            })


class 配置Tests(unittest.TestCase):
    _基础 = {"领取任务奖励": False, "每日捐献": False, "美人鱼砍价": False}

    def test_整个迷宫子节可缺(self):
        设置 = _parse_guild(self._基础)
        self.assertFalse(设置.maze_tasks or 设置.maze_gift)
        self.assertEqual(120, 设置.maze_interval_minutes)

    def test_读得进来(self):
        设置 = _parse_guild({**self._基础, "迷宫寻宝": {"领取任务奖励": True, "领取礼包": True,
                                                    "检查间隔分钟": 30}})
        self.assertEqual((True, True, 30),
                         (设置.maze_tasks, 设置.maze_gift, 设置.maze_interval_minutes))

    def test_写错类型当场报错(self):
        for 坏 in ({"领取任务奖励": "是"}, {"检查间隔分钟": 0}, {"检查间隔分钟": 1441},
                  {"检查间隔分钟": True}):
            with self.assertRaises(ConfigError, msg=str(坏)):
                _parse_guild({**self._基础, "迷宫寻宝": 坏})
        with self.assertRaises(ConfigError):
            _parse_guild({**self._基础, "迷宫寻宝": []})

    def test_广告会员是顶层全局开关_默认否(self):
        self.assertFalse(GuildSettings().ad_member)


if __name__ == "__main__":
    unittest.main()


class 广告会员界面Tests(unittest.TestCase):
    def test_基本页开关写进顶层键(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        import json, tempfile
        from pathlib import Path
        from tests._live_config import live_user_payload
        from wechat_helper.config_io import load_document
        from wechat_helper.ui.page_basic import BasicPage
        QApplication.instance() or QApplication([])
        payload = live_user_payload()
        payload.pop("广告会员", None)
        path = Path(tempfile.mkdtemp()) / "用户设置.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        doc = load_document(path)
        页 = BasicPage(doc)
        页._ad_member.setChecked(True)
        self.assertIs(True, doc.data["广告会员"])
        页.deleteLater()


class 进度条识别Tests(unittest.TestCase):
    def test_红点只在能领的格上(self):
        from wechat_helper.maze_detector import MazeDetector
        检 = MazeDetector()
        有 = 检.track(_图("38_奖励页").resize((598, 1116), Image.LANCZOS))
        self.assertEqual((0, 2), 有.next_cell())
        self.assertEqual(1, sum(sum(行) for 行 in 有.dots))
        无 = 检.track(_图("40_关弹框后奖励条").resize((598, 1116), Image.LANCZOS))
        self.assertIsNone(无.next_cell())

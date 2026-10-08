# -*- coding: utf-8 -*-
"""玩法大厅两条支线：星球矿场扫荡、遗迹夺宝扫荡（使用者 2026-10-05）。

路线：领地页 →「玩法大厅」→ 两张卡 → 各自的页面 → 扫荡 → 确认 →「恭喜获得」→ 返回。

使用者拍板的四条：
- 星球矿场**扫到剩余次数为 0**，**绝不点那颗买次数的「+」**（花钻石）；
- **不管层数**，进去停在哪层就扫哪层（弹框里本来也只有「扫荡上一层」一个选项）；
- 遗迹夺宝**每天扫一次就够**，按钮变成「挑战」就说明扫过了，直接返回；
- 两样都**每天一次**，做过当天不再做（跨天清零）。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper import play_hall_workflow as ph
from wechat_helper.play_hall_detector import PlanetMineSnapshot, RelicSnapshot


def _意图(action: str, state: str = "PLANET_MINE", confidence: float = 0.95) -> ActionIntent:
    return ActionIntent(
        action=action, kind=ActionKind.CLICK, state=state, state_version=1, confidence=confidence
    )


class _计数器:
    def __init__(self, completed: int = 0) -> None:
        self.completed = completed

    def record_completed(self) -> None:
        self.completed += 1


def _流程(*, 矿场=True, 遗迹=True, 矿场计数=None, 遗迹计数=None):
    流 = ph.PlayHallFlow(
        planet_mine=矿场, relic_hunt=遗迹,
        planet_progress=矿场计数 or _计数器(), relic_progress=遗迹计数 or _计数器(),
    )
    流.start_round()
    return 流


class 待做Tests(unittest.TestCase):
    def test_当天矿场已完成_跳过时说清楚原因(self):
        with self.assertLogs("wechat_helper.play_hall_workflow", level="INFO") as logs:
            flow = _流程(遗迹=False, 矿场计数=_计数器(1))
        self.assertFalse(flow.pending)
        self.assertIn("星球矿场", "\n".join(logs.output))
        self.assertIn("跳过", "\n".join(logs.output))

    def test_两样都开着就该去(self):
        self.assertTrue(_流程().pending)

    def test_两样都关着就不去(self):
        self.assertFalse(_流程(矿场=False, 遗迹=False).pending)

    def test_只开一样也要去(self):
        self.assertTrue(_流程(矿场=False).pending)
        self.assertTrue(_流程(遗迹=False).pending)

    def test_今天两样都做过了就不去(self):
        self.assertFalse(
            _流程(矿场计数=_计数器(1), 遗迹计数=_计数器(1)).pending
        )

    def test_今天只做过一样_还要去做另一样(self):
        self.assertTrue(_流程(矿场计数=_计数器(1)).pending)


class 星球矿场Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(遗迹=False, 矿场计数=self.计数)

    def _走(self, state, **kw):
        return self.flow.step(state, 0.95, _意图, **kw)

    def _点成(self, action, state="PLANET_MINE"):
        self.flow.notify(_意图(action, state), ActionOutcome.EXECUTED)

    def test_大厅上点星球矿场那张卡(self):
        self.assertEqual(ph.ACTION_OPEN_PLANET_MINE, self._走("PLAY_HALL").action)

    def test_还有次数就点扫荡(self):
        意 = self._走("PLANET_MINE", planet=PlanetMineSnapshot(sweeps_left=True))
        self.assertEqual(ph.ACTION_PLANET_SWEEP, 意.action)

    def test_弹框里点扫荡上一层(self):
        self.assertEqual(
            ph.ACTION_PLANET_SWEEP_CONFIRM, self._走("PLANET_MINE_SWEEP_PROMPT").action
        )

    def test_次数用光就走人_并记进当天(self):
        意 = self._走("PLANET_MINE", planet=PlanetMineSnapshot(sweeps_left=False))

        self.assertEqual(ph.ACTION_PLANET_BACK, 意.action)
        self.assertEqual(1, self.计数.completed)

    def test_读不出次数也走人_但不记当天(self):
        """**读不出与「没次数」要分开**：一个该去补素材，一个是真扫完了。
        记进当天的话，一次读不出就会把今天剩下的次数整个丢掉。"""
        意 = self._走("PLANET_MINE", planet=PlanetMineSnapshot(sweeps_left=None))

        self.assertEqual(ph.ACTION_PLANET_BACK, 意.action)
        self.assertEqual(0, self.计数.completed)

    def test_没有快照也走人(self):
        self.assertEqual(ph.ACTION_PLANET_BACK, self._走("PLANET_MINE").action)

    def test_绝不点那颗买次数的加号(self):
        """它花钻石。与「投降」「本次登录不再提醒」同一条：**连坐标都不存在**。"""
        with open(ph.__file__, encoding="utf-8") as f:
            源 = f.read()
        self.assertNotIn("买次数", 源.split('"""', 2)[-1])

    def test_扫完一次回到页面_还有次数就接着扫(self):
        self._点成(ph.ACTION_PLANET_SWEEP_CONFIRM, "PLANET_MINE_SWEEP_PROMPT")
        self._点成(ph.ACTION_REWARD_BLANK, "MINE_PURCHASE_REWARD")

        意 = self._走("PLANET_MINE", planet=PlanetMineSnapshot(sweeps_left=True))
        self.assertEqual(ph.ACTION_PLANET_SWEEP, 意.action)


class 遗迹夺宝Tests(unittest.TestCase):
    def setUp(self):
        self.计数 = _计数器()
        self.flow = _流程(矿场=False, 遗迹计数=self.计数)

    def _走(self, state, **kw):
        return self.flow.step(state, 0.95, _意图, **kw)

    def _点成(self, action, state="RELIC_HUNT"):
        self.flow.notify(_意图(action, state), ActionOutcome.EXECUTED)

    def test_大厅上点遗迹夺宝那张卡(self):
        self.assertEqual(ph.ACTION_OPEN_RELIC, self._走("PLAY_HALL").action)

    def test_按钮是扫荡就点它(self):
        意 = self._走("RELIC_HUNT", relic=RelicSnapshot(can_sweep=True))
        self.assertEqual(ph.ACTION_RELIC_SWEEP, 意.action)

    def test_确认框点确定(self):
        self.assertEqual(ph.ACTION_RELIC_CONFIRM, self._走("RELIC_SWEEP_PROMPT").action)

    def test_奖励页点空白处(self):
        self.assertEqual(ph.ACTION_RELIC_REWARD_BLANK, self._走("RELIC_REWARD").action)

    def test_按钮变成挑战说明扫过了_走人并记当天(self):
        """**不继续挑战**（使用者拍板）：那要真打一局，而这条支线只为每日任务。"""
        意 = self._走("RELIC_HUNT", relic=RelicSnapshot(can_sweep=False))

        self.assertEqual(ph.ACTION_RELIC_BACK, 意.action)
        self.assertEqual(1, self.计数.completed)

    def test_读不出按钮也走人_但不记当天(self):
        意 = self._走("RELIC_HUNT", relic=RelicSnapshot(can_sweep=None))

        self.assertEqual(ph.ACTION_RELIC_BACK, 意.action)
        self.assertEqual(0, self.计数.completed)

    def test_扫完点掉奖励页就记当天(self):
        self._点成(ph.ACTION_RELIC_REWARD_BLANK, "RELIC_REWARD")

        self.assertEqual(1, self.计数.completed)


class 收尾Tests(unittest.TestCase):
    def test_两样都做完就关掉大厅(self):
        流 = _流程(矿场计数=_计数器(1), 遗迹计数=_计数器(1))
        self.assertEqual(ph.ACTION_CLOSE_HALL, 流.step("PLAY_HALL", 0.95, _意图).action)

    def test_关掉大厅就算这一趟做完(self):
        流 = _流程(矿场计数=_计数器(1), 遗迹计数=_计数器(1))
        流.notify(_意图(ph.ACTION_CLOSE_HALL, "PLAY_HALL"), ActionOutcome.EXECUTED)

        self.assertTrue(流.finished)

    def test_点满预算就收手(self):
        流 = _流程()
        for _ in range(ph.MAX_HALL_ACTIONS):
            流.notify(_意图(ph.ACTION_PLANET_SWEEP), ActionOutcome.EXECUTED)

        self.assertEqual(ph.ACTION_PLANET_BACK, 流.step("PLANET_MINE", 0.95, _意图).action)
        self.assertFalse(流.pending)

    def test_没登记坐标就收手(self):
        流 = _流程()
        流.notify(_意图(ph.ACTION_PLANET_SWEEP), ActionOutcome.REJECTED_UNREGISTERED_ACTION)

        self.assertFalse(流.pending)

    def test_不做的时候站在这些页上照样要退出去(self):
        """认得出、却没人管的页面是静默永久卡死。"""
        流 = _流程(矿场=False, 遗迹=False)
        for state, 应 in (
            ("PLAY_HALL", ph.ACTION_CLOSE_HALL),
            ("PLANET_MINE", ph.ACTION_PLANET_BACK),
            ("RELIC_HUNT", ph.ACTION_RELIC_BACK),
        ):
            with self.subTest(页=state):
                self.assertEqual(应, 流.step(state, 0.95, _意图).action)

    def test_别的页面一步都不走(self):
        self.assertIsNone(_流程().step("MAIN_CITY", 0.95, _意图))


class 接线Tests(unittest.TestCase):
    def test_六个新页面都归日常任务引擎管(self):
        from wechat_helper.daily_workflow import DAILY_STATES

        self.assertLessEqual(ph.HALL_STATES, DAILY_STATES)

    def test_每一页都有退法(self):
        self.assertEqual(ph.HALL_STATES, set(ph.ESCAPE_ACTIONS))


if __name__ == "__main__":
    unittest.main()


class 禁令Tests(unittest.TestCase):
    def test_买扫荡次数那颗加号连坐标都没登记(self):
        """它花钻石。与「投降」「本次登录不再提醒」同一条：不是「认了但不点」，
        是从一开始就没量过、没进 `regions.json`，物理上点不到。"""
        import json
        from pathlib import Path

        regions = json.loads(
            Path("config/regions.json").read_text(encoding="utf-8")
        )
        for 名 in regions:
            with self.subTest(动作=名):
                self.assertNotIn("买次数", 名)
                self.assertNotIn("星球矿场加号", 名)

    def test_遗迹夺宝不会去点挑战(self):
        """「挑战」要真打一局，而这条支线只为完成每日任务（使用者拍板）。"""
        with open(ph.__file__, encoding="utf-8") as f:
            源 = f.read()
        self.assertNotIn('"遗迹夺宝挑战"', 源)


class 九比十六Tests(unittest.TestCase):
    """**登记的点击坐标一个都不许落在 9:16 的白边里。**

    9:16 模式下，程序把那个软件的壳裁掉、在**上方补一条白边**回到标准比例
    （`frame_profile.top_pad`），点击时再把那段 y 减回去；落在补边里的点
    **会被 `window._to_screen` 拒绝**——那块屏幕上是人家的顶栏甚至桌面。

    白边有多高取决于游戏区的实际比例：使用者那台模拟器实测 721x1288，白边占
    4.31%；**正正好 9:16 的窗口是 4.74%**，那是最坏情况。所以门槛按 4.74% 再
    留一点余量取 0.055。

    这条当场抓到过一个：`竞技券面板空白处` 原先在 y=0.0493，离最坏情况的白边
    只差 0.0019（约 2 像素）——在小程序窗口上一直好好的，换到 9:16 就会静静地
    点不出去。现在挪到 0.0788。
    """

    #: 正正好 9:16 的窗口上，白边占画面高度的比例。
    最坏白边 = 0.0474
    门槛 = 0.055

    def test_白边比例就是这么算的(self):
        """标准比例是 598:1116；9:16 的窗口要补到这个比例，补的那一条就是白边。"""
        宽 = 598
        标准高 = 宽 * 1116 / 598
        九比十六高 = 宽 * 16 / 9
        白边 = (标准高 - 九比十六高) / 标准高

        self.assertAlmostEqual(self.最坏白边, 白边, places=4)
        self.assertGreater(self.门槛, 白边, "门槛必须高过最坏情况，否则等于没守")

    def test_没有点击坐标落在白边里(self):
        import json
        from pathlib import Path

        regions = json.loads(Path("config/regions.json").read_text(encoding="utf-8"))
        太靠上 = {
            名: round(框[1] + 框[3] / 2, 4)
            for 名, 框 in regions.items()
            if isinstance(框, list) and len(框) == 4 and 框[1] + 框[3] / 2 < self.门槛
        }

        self.assertEqual({}, 太靠上, "这些点在 9:16 下会落进上方白边、点不出去")


class 新页面在九比十六下照样认得出Tests(unittest.TestCase):
    """9:16 的画面 = 小程序画面**去掉最上面那条微信标题栏**，其余排版一模一样。

    所以这里把新加的那几页按同一条路走一遍：裁掉标题栏 → 上方补白回到标准比例 →
    丢给分类器。这与 `window.capture_client` 在 9:16 模式下交给识别层的东西同构。

    **它证明不了点击坐标对不对**（那要在那个软件里真点一下），只证明锚点扛得住
    这一次裁 + 补——而那正是 2026-10-04 做 9:16 时逼出 6 个「框进可变内容」锚点的
    那道工序。
    """

    #: 小程序那条白色标题栏在参考尺度上的高度（9:16 实测偏移 ≈50）。
    标题栏 = 50

    @classmethod
    def setUpClass(cls):
        from wechat_helper.page_signatures import (
            AnchorPageClassifier, build_anchor_matcher, load_page_signatures,
        )

        sig = load_page_signatures()
        cls.分类器 = AnchorPageClassifier(sig, build_anchor_matcher(sig))

    def test_裁掉标题栏补白之后判定不变(self):
        import glob

        from PIL import Image

        样本 = []
        for 名 in ("好友喂养", "玩法大厅", "强化洗炼", "工会任务"):
            样本 += sorted(glob.glob(f"用户游戏截图/{名}/*.png"))
        self.assertGreater(len(样本), 30, "取材没找着，这条测试会变成空跑")

        for f in 样本:
            with self.subTest(图=f.rsplit("\\", 1)[-1][:30]):
                im = Image.open(f).convert("RGB").resize((598, 1116))
                游 = im.crop((0, self.标题栏, 598, 1116))
                补 = Image.new("RGB", (598, 1116), (255, 255, 255))
                补.paste(游, (0, 1116 - 游.height))

                self.assertEqual(self.分类器.classify(im).state, self.分类器.classify(补).state)


class 今日BuffTests(unittest.TestCase):
    """每天第一次进遗迹夺宝弹的「今日Buff」（使用者 2026-10-06）。"""

    def test_点知道了(self):
        流 = _流程(矿场=False)
        self.assertEqual(ph.ACTION_RELIC_BUFF_OK, 流.step("RELIC_BUFF", 0.95, _意图).action)

    def test_不做遗迹的时候也要退出去(self):
        """认得出、却没人管的页面是静默永久卡死。"""
        流 = _流程(矿场=False, 遗迹=False)
        self.assertEqual(ph.ACTION_RELIC_BUFF_OK, 流.step("RELIC_BUFF", 0.95, _意图).action)

    def test_不读那条buff(self):
        """它每天都变，而我们对它不做任何决策——读它只是多一处会坏。"""
        with open(ph.__file__, encoding="utf-8") as f:
            源 = f.read()
        for 词 in ("格挡", "概率", "buff文字"):
            self.assertNotIn(词, 源.split('"""', 2)[-1])


class 认不出页面的保底Tests(unittest.TestCase):
    """**使用者 2026-10-06 要的**：游戏时不时加个新弹框，没补签名之前它就是
    UNKNOWN → 宽限 → 暂停，整条挂机停在那儿。先按量过的空白坐标点一下试试。

    它**不是「认不出也乱点」**，三条闸锁着：只在绕道途中且知道自己在哪条支线时才点、
    点的是那条支线自己登记过的空白处、每轮只点几次。
    """

    def _引擎(self, *, 玩法=True):
        from dataclasses import replace as _replace

        from wechat_helper.config import CommonSettings, DailyTaskSettings, MineSettings
        from wechat_helper.daily_workflow import DailyTaskEngine
        from wechat_helper.runtime import RuntimeController

        c = RuntimeController()
        c.start()
        mine = MineSettings(
            auto_mine=False, check_interval_minutes=30, check_every_games=5,
            auto_buy_compass=False, daily_buy_quantity=0, gem_floor=500,
        )
        return DailyTaskEngine(
            controller=c,
            settings=DailyTaskSettings(
                enabled=True, mine=mine,
                common=CommonSettings(relic_hunt_sweep=玩法),
            ),
        )

    def test_连着几帧认不出就点一下空白处(self):
        from wechat_helper.daily_workflow import UNKNOWN_BLANK_FRAMES
        from wechat_helper.page_signatures import UNKNOWN_STATE

        e = self._引擎()
        e.step("RELIC_HUNT", 0.95)
        for _ in range(UNKNOWN_BLANK_FRAMES - 1):
            self.assertIsNone(e.step(UNKNOWN_STATE, 0.95), "还没等够就不该动")

        意图 = e.step(UNKNOWN_STATE, 0.95)
        self.assertIsNotNone(意图)
        self.assertEqual("未知页边缘空白", 意图.action)

    def test_点满次数就不再点_交回去照旧暂停(self):
        from wechat_helper.daily_workflow import MAX_UNKNOWN_BLANKS, UNKNOWN_BLANK_FRAMES
        from wechat_helper.page_signatures import UNKNOWN_STATE

        e = self._引擎()
        e.step("RELIC_HUNT", 0.95)
        for _ in range(MAX_UNKNOWN_BLANKS):
            for _ in range(UNKNOWN_BLANK_FRAMES):
                intent = e.step(UNKNOWN_STATE, 0.95)
                if intent:
                    e.notify_result(intent, ActionOutcome.EXECUTED)

        for _ in range(UNKNOWN_BLANK_FRAMES * 2):
            self.assertIsNone(e.step(UNKNOWN_STATE, 0.95))

    def test_不知道在哪条支线上也只做两次边缘恢复(self):
        from wechat_helper.daily_workflow import UNKNOWN_BLANK_FRAMES
        from wechat_helper.page_signatures import UNKNOWN_STATE

        e = self._引擎(玩法=False)
        actions = []
        for _ in range(UNKNOWN_BLANK_FRAMES * 4):
            intent = e.step(UNKNOWN_STATE, 0.95)
            if intent:
                actions.append(intent.action)
                e.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertEqual(["未知页边缘空白", "未知页边缘空白"], actions)

    def test_中间认出页面就重新数(self):
        """页面切换途中蹦一帧 UNKNOWN 是常态，不该攒进去。"""
        from wechat_helper.daily_workflow import UNKNOWN_BLANK_FRAMES
        from wechat_helper.page_signatures import UNKNOWN_STATE

        e = self._引擎()
        for _ in range(UNKNOWN_BLANK_FRAMES - 1):
            e.step(UNKNOWN_STATE, 0.95)
        e.step("RELIC_HUNT", 0.95)

        self.assertIsNone(e.step(UNKNOWN_STATE, 0.95), "认出一帧之后应该重新开始数")

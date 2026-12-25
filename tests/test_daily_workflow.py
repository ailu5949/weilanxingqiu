# -*- coding: utf-8 -*-
"""日常任务状态机：主城 → 矿鼠之家 → 收矿 → 雇佣 → 回主城。

使用者描述的一轮是：

    「一键收矿之后，应该马上一键雇佣。一键雇佣后会有狂鼠动画，就可以直接离开。」

其中「一键雇佣」是两步：页面上那颗只是**打开弹框**，弹框里那颗才真正执行。
执行完就走——那 5~10 秒动画期间页面上的按钮还停在「一键雇佣」，回头再看一眼
就会把它再点一次、又把弹框开出来。

**这一段偏向跳过而不是暂停。** 矿区是可选日常，卡住不该让整个挂机停摆：认不出
就出去，等下一个间隔再来。这与合作模式「拿不准就暂停」刻意相反——那边停一次的
代价是人工按一次 F8，这边停一次的代价是整条挂机断掉，而收益只是一轮矿。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
from wechat_helper.config import DailyTaskSettings, MineSettings
from wechat_helper.daily_workflow import (
    ACTION_NAV_TERRITORY,
    ACTION_BUY_GOLD_COMPASS,
    ACTION_CLOSE_MINE_SHOP,
    ACTION_CLOSE_PURCHASE_REWARD,
    ACTION_OPEN_MINE_SHOP,
    ACTION_PICK_GOLD_COMPASS,
    ACTION_COLLECT_ORE,
    ACTION_CONFIRM_HIRE,
    ACTION_ENTER_MINE,
    MISSING_BADGE_FRAMES,
    ACTION_BACK_ARROW,
    ACTION_OPEN_HIRE,
    MAX_ENTER_ATTEMPTS,
    MAX_MINE_ACTIONS,
    MAX_SHOP_ACTIONS,
    DailyTaskEngine,
)
from wechat_helper.policy.mine_policy import MineAction, MineBadge, MineSnapshot
from wechat_helper.runtime import RuntimeController, RuntimeState

import wechat_helper.daily_workflow as _dw

#: 点进矿区后的等待（`MINE_ENTER_SETTLE_SECONDS`，实机 3 秒）在这份测试里关掉：这里的整轮流程
#: 用的是真实时钟，不关的话每个进矿区的用例都得真等 3 秒。专门测它的那条用例自己把它拨回 3 秒。
_dw.MINE_ENTER_SETTLE_SECONDS = 0.0


def _settings(**kwargs) -> DailyTaskSettings:
    mine = dict(
        auto_mine=True,
        check_interval_minutes=30,
        check_every_games=5,
        auto_buy_compass=False,
        daily_buy_quantity=0,
        gem_floor=500,
    )
    mine.update(kwargs)
    return DailyTaskSettings(enabled=True, mine=MineSettings(**mine))


def _engine(**kwargs) -> DailyTaskEngine:
    controller = RuntimeController()
    controller.start()
    return DailyTaskEngine(controller=controller, settings=_settings(**kwargs))


def _snapshot(button: MineAction | None) -> MineSnapshot:
    return MineSnapshot(button=button, button_point=(280, 890) if button else None)


def _run(engine: DailyTaskEngine, state: str, **kwargs):
    """走一帧并把结果回填成「已执行」——门控通过才推进状态。"""
    intent = engine.step(state, 0.95, **kwargs)
    if intent is not None:
        engine.notify_result(intent, ActionOutcome.EXECUTED)
    return intent


class MainCityBranchTests(unittest.TestCase):
    """站在主城，看气泡决定进不进去。"""

    def test_矿石气泡就点进矿鼠之家(self):
        intent = _engine().step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_罗盘气泡也点进去(self):
        intent = _engine().step("MAIN_CITY", 0.95, badge=MineBadge.COMPASS)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_没有气泡_连着几帧看不见就不进矿区(self):
        """使用者 2026-12-19：领地页上有气泡，没气泡就没事做，别每次绕道都白进一趟。"""
        engine = _engine()
        for _ in range(MISSING_BADGE_FRAMES - 1):
            self.assertIsNone(engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE))
        self.assertIsNone(engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE))
        self.assertFalse(engine._mine_pending)

    def test_开机那一趟没气泡也进去看一眼(self):
        engine = _engine()
        engine.force_mine_visit = True
        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)
        self.assertEqual(intent.action, ACTION_ENTER_MINE)

    def test_中途看见气泡就照常进去(self):
        """过渡帧看不见、下一帧看见了——必须进去，而不是接着数。"""
        engine = _engine()
        engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertEqual(intent.action, ACTION_ENTER_MINE)
        self.assertFalse(engine.finished)

    def test_没气泡收工时要说一句(self):
        """不说的话，「没矿可收」和「气泡没认出来」在日志上一模一样，而这两种
        情况要采取的行动完全相反。"""
        engine = _engine()

        with self.assertLogs("wechat_helper.daily_workflow", level="INFO") as logs:
            for _ in range(MISSING_BADGE_FRAMES):
                engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE)

        self.assertIn("气泡", "\n".join(logs.output))

    def test_点了入口还停在主城_不会一直点下去(self):
        """**这是一条防死循环的闸，此前根本不存在。**

        `MAX_MINE_ACTIONS` 只管矿区页那几下（`_decide_mine_home`），主城这一支
        一个上限都没有。于是「气泡认得出、入口点不中」时，程序会在主城上永远点
        下去——绕道永远不结束（`_end_detour` 要等 `finished`），副本一局也打不成。
        实机上正是这个坐标点不中（点在「矿鼠之家」那块牌子上，建筑在它下面）。
        """
        engine = _engine()

        attempts = 0
        for _ in range(MAX_ENTER_ATTEMPTS * 3):
            intent = _run(engine, "MAIN_CITY", badge=MineBadge.ORE)
            if intent is None:
                break
            self.assertEqual(intent.action, ACTION_ENTER_MINE)
            attempts += 1

        self.assertEqual(attempts, MAX_ENTER_ATTEMPTS)
        self.assertTrue(engine.finished, "点满上限还不收工，绕道就永远结束不了")

    def test_点满入口上限还在主城就收手_日志说的是入口(self):
        engine = _engine()
        for _ in range(MAX_ENTER_ATTEMPTS):
            self.assertEqual(
                _run(engine, "MAIN_CITY", badge=MineBadge.ORE).action, ACTION_ENTER_MINE
            )

        with self.assertLogs("wechat_helper.daily_workflow", level="WARNING") as logs:
            intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertIsNone(intent)
        self.assertIn("入口", "\n".join(logs.output))
        self.assertTrue(engine.finished)

    def test_只跑日常时收工后回首页停着等_下一轮再从首页进领地页(self):
        """使用者 2026-10-10 方案二：领地页停久了画面不刷新，所以收工后回首页等。"""
        engine = _engine()
        engine.park_when_finished = True
        engine._finished = True
        self.assertEqual(ACTION_NAV_TERRITORY, _run(engine, "MAIN_CITY", badge=MineBadge.NONE).action)
        self.assertIsNone(engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE))   # 只回一次
        self.assertIsNone(engine.step("HOME", 0.95))                              # 停在首页不动
        engine.reset_round()
        self.assertEqual(ACTION_NAV_TERRITORY, engine.step("HOME", 0.95).action)  # 新一轮从首页进领地页

    def test_合作模式开着时收工不回首页(self):
        engine = _engine()
        engine._finished = True
        self.assertIsNone(engine.step("MAIN_CITY", 0.95, badge=MineBadge.NONE))

    def test_自动采矿关掉时主城什么都不做(self):
        """这一条是**配置**决定的，不是看不看得见气泡，所以一帧就够、不必连帧确认。"""
        engine = _engine(auto_mine=False)

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertIsNone(intent)
        self.assertTrue(engine.finished)


class MineHomeBranchTests(unittest.TestCase):
    """矿区页面：跟着底部那颗按钮走。"""

    def test_认出收矿按钮就点它(self):
        intent = _engine().step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT))

        self.assertEqual(intent.action, ACTION_COLLECT_ORE)
        self.assertIs(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (280, 890))

    def test_认出雇佣按钮就点它(self):
        intent = _engine().step("MINE_HOME", 0.95, mine=_snapshot(MineAction.HIRE))

        self.assertEqual(intent.action, ACTION_OPEN_HIRE)

    def test_没有按钮就点返回并算做完(self):
        engine = _engine()

        intent = _run(engine, "MINE_HOME", mine=_snapshot(None))

        self.assertEqual(intent.action, ACTION_BACK_ARROW)
        self.assertTrue(engine.finished)

    def test_读不出快照也走人不暂停(self):
        """矿区是可选日常。这里暂停的代价是整条挂机断掉，收益只是一轮矿。"""
        controller = RuntimeController()
        controller.start()
        engine = DailyTaskEngine(controller=controller, settings=_settings())

        intent = engine.step("MINE_HOME", 0.95, mine=None)

        self.assertEqual(intent.action, ACTION_BACK_ARROW)
        self.assertIs(controller.state, RuntimeState.RUNNING)


class HireDialogTests(unittest.TestCase):
    """弹框里那颗才真正执行雇佣。"""

    def test_弹框里点的是它自己那颗按钮(self):
        """页面上那颗只是把弹框打开。这里若改成「关掉弹框」，就会开→关→再开，
        永远雇不上一只矿鼠。"""
        intent = _engine().step("MINE_HIRE_DIALOG", 0.95)

        self.assertEqual(intent.action, ACTION_CONFIRM_HIRE)

    def test_雇完就走不再回头看按钮(self):
        """使用者原话：一键雇佣后会有狂鼠动画，就可以直接离开。

        动画那 5~10 秒里页面上的按钮还停在「一键雇佣」，回头再看一眼就会把它
        再点一次、又把弹框开出来。
        """
        engine = _engine()
        _run(engine, "MINE_HIRE_DIALOG")

        intent = _run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE))

        self.assertEqual(intent.action, ACTION_BACK_ARROW)
        self.assertTrue(engine.finished)


class WholeRoundTests(unittest.TestCase):
    """一轮完整的顺序。"""

    def test_收完矿接着雇佣然后离开(self):
        """使用者原话：一键收矿之后，应该马上一键雇佣。

        顺序不是代码编排出来的——收完矿坑位空出来，按钮自己变成雇佣。
        """
        engine = _engine()
        走过 = []

        走过.append(_run(engine, "MAIN_CITY", badge=MineBadge.ORE).action)
        走过.append(_run(engine, "MINE_HOME", mine=_snapshot(MineAction.COLLECT)).action)
        走过.append(_run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE)).action)
        走过.append(_run(engine, "MINE_HIRE_DIALOG").action)
        走过.append(_run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE)).action)

        self.assertEqual(
            走过,
            [
                ACTION_ENTER_MINE,
                ACTION_COLLECT_ORE,
                ACTION_OPEN_HIRE,
                ACTION_CONFIRM_HIRE,
                ACTION_BACK_ARROW,
            ],
        )
        self.assertTrue(engine.finished)

    def test_做完之后回到主城不再进去(self):
        """离开时落在主城，而气泡可能还没消（收矿动画、缓存）。不设这道闸的话
        会当场再进去一轮，无限循环。"""
        engine = _engine()
        _run(engine, "MINE_HOME", mine=_snapshot(None))

        intent = engine.step("MAIN_CITY", 0.95, badge=MineBadge.ORE)

        self.assertIsNone(intent)


class GuardRailTests(unittest.TestCase):
    """点不动的时候要停手。"""

    def test_一直点不动会到上限后强制离开(self):
        """罗盘用光时一键雇佣点了不会有反应，没有上限就会永远点下去。"""
        engine = _engine()
        for _ in range(MAX_MINE_ACTIONS):
            _run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE))

        intent = _run(engine, "MINE_HOME", mine=_snapshot(MineAction.HIRE))

        self.assertEqual(intent.action, ACTION_BACK_ARROW)
        self.assertTrue(engine.finished)

    def test_没登记坐标的动作要计入上限_否则会一直重试(self):
        """**永久性的拒绝与门控拒绝不是一回事，不能一起放行。**

        门控拒绝（窗口失焦、冷却未到）下一帧就可能过，所以不计数；而
        `rejected_unregistered_action` 是装配层漏了登记，重试一万次也过不了。
        它却和门控拒绝走了同一条路，于是实机上一进矿区就每帧产生意图、每帧被拒，
        一屏警告刷到人按下暂停为止——`MAX_MINE_ACTIONS` 这道「点了没反应就收手」
        的闸完全没起作用，而这正是它存在的理由。

        实机重现的就是这一幕：`矿区商店入口` 漏了登记，而它排在收矿前面
        （先买后雇），于是矿区那一屏永远走不到收矿这一步。
        """
        engine = _engine(auto_buy_compass=True, daily_buy_quantity=4)

        asked = 0
        for _ in range(MAX_SHOP_ACTIONS * 3):
            intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT))
            if intent.action != ACTION_OPEN_MINE_SHOP:
                break
            engine.notify_result(intent, ActionOutcome.REJECTED_UNREGISTERED_ACTION)
            asked += 1
        else:
            self.fail("商店入口一直重试，永远收不了手")

        self.assertLessEqual(asked, MAX_SHOP_ACTIONS)
        # 收手之后要**接着干活**，不是整轮作废：漏登记的只有商店那一颗。
        self.assertEqual(intent.action, ACTION_COLLECT_ORE)

    def test_被门控拒绝的点击不计入上限(self):
        """与 `c5a9ccc` 那条同一原则：状态变更跟随**执行结果**，不跟随意图产生。

        拒绝也计数的话，窗口失焦几秒就能把预算耗光，然后什么都没做就走人。
        """
        engine = _engine()
        for _ in range(MAX_MINE_ACTIONS + 5):
            intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.HIRE))
            engine.notify_result(intent, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)

        intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.HIRE))

        self.assertEqual(intent.action, ACTION_OPEN_HIRE)
        self.assertFalse(engine.finished)

    def test_认不出的页面不产生任何动作(self):
        """交给既有的未知页面宽限逻辑，与合作模式一致。"""
        engine = _engine()

        self.assertIsNone(engine.step("BATTLE", 0.95))
        self.assertIsNone(engine.step("UNKNOWN", 0.0))


if __name__ == "__main__":
    unittest.main()


class _假计数:
    """当日已兑换个数的替身。"""

    def __init__(self, completed: int = 0) -> None:
        self.completed = completed

    def record_completed(self) -> None:
        self.completed += 1

    def describe(self) -> str:
        return str(self.completed)


def _shop_engine(bought: int = 0, **kwargs) -> DailyTaskEngine:
    kwargs.setdefault("auto_buy_compass", True)
    kwargs.setdefault("daily_buy_quantity", 4)
    kwargs.setdefault("gem_floor", 500)
    controller = RuntimeController()
    controller.start()
    return DailyTaskEngine(
        controller=controller,
        settings=_settings(**kwargs),
        compass_progress=_假计数(bought),
    )


def _shop(**kwargs):
    from wechat_helper.policy.mine_policy import ShopSnapshot

    base = dict(
        diamonds=1376,
        unit_price=48,
        compass_card_point=(204, 568),
        buy_point=(301, 708),
        close_point=(553, 370),
    )
    base.update(kwargs)
    return ShopSnapshot(**base)


class 兑换黄金罗盘Tests(unittest.TestCase):
    """矿区 → 商店 → 黄金罗盘卡片 → 购买弹框 → 买 → 退出。

    **先买后雇**：罗盘正是「一键雇佣」要消耗的东西，买完再雇才用得上。
    """

    def test_进矿区先去商店(self):
        intent = _shop_engine().step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT))

        self.assertEqual(intent.action, ACTION_OPEN_MINE_SHOP)

    def test_开关关着就不去商店_照常收矿(self):
        intent = _engine().step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT))

        self.assertEqual(intent.action, ACTION_COLLECT_ORE)

    def test_买满配额就不去商店(self):
        engine = _shop_engine(bought=4)

        intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT))

        self.assertEqual(intent.action, ACTION_COLLECT_ORE)

    def test_商店里点黄金罗盘那张卡(self):
        intent = _shop_engine().step("MINE_EXCHANGE_SHOP", 0.95, shop=_shop())

        self.assertEqual(intent.action, ACTION_PICK_GOLD_COMPASS)
        self.assertEqual(intent.kind, ActionKind.CLICK_AT)
        self.assertEqual(intent.point, (204, 568))

    def test_购买弹框里点购买(self):
        intent = _shop_engine().step("MINE_ITEM_PURCHASE", 0.95, shop=_shop())

        self.assertEqual(intent.action, ACTION_BUY_GOLD_COMPASS)
        self.assertEqual(intent.point, (301, 708))

    def test_买一个记一笔(self):
        engine = _shop_engine()

        _run(engine, "MINE_ITEM_PURCHASE", shop=_shop())

        self.assertEqual(engine._compass_progress.completed, 1)  # noqa: SLF001

    def test_钻石不够就退出去不买(self):
        engine = _shop_engine(gem_floor=1400)

        intent = engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop())

        self.assertEqual(intent.action, ACTION_CLOSE_MINE_SHOP)
        self.assertEqual(intent.point, (553, 370))

    def test_钻石读不出来绝不买(self):
        """那是唯一的刹车。读不出还买 = 无限制花钱。"""
        engine = _shop_engine()

        intent = engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop(diamonds=None))

        self.assertEqual(intent.action, ACTION_CLOSE_MINE_SHOP)

    def test_价格读不出来也不买(self):
        engine = _shop_engine()

        intent = engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop(unit_price=None))

        self.assertEqual(intent.action, ACTION_CLOSE_MINE_SHOP)

    def test_连红叉都没量出来就什么都不点(self):
        """在弹框上乱点比不点危险：点空会关掉它，也可能落在别的按钮上。"""
        engine = _shop_engine(gem_floor=9999)

        intent = engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop(close_point=None))

        self.assertIsNone(intent)

    def test_退出商店之后这一轮不再去(self):
        engine = _shop_engine(gem_floor=9999)

        _run(engine, "MINE_EXCHANGE_SHOP", shop=_shop())
        intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT))

        self.assertEqual(intent.action, ACTION_COLLECT_ORE)

    def test_商店的点击不吃收矿的预算(self):
        """两份预算分开。混在一起的话，买满 4 个就把收矿雇佣的额度吃光了。"""
        engine = _shop_engine()

        for _ in range(6):
            _run(engine, "MINE_ITEM_PURCHASE", shop=_shop())

        self.assertEqual(engine._actions_taken, 0)  # noqa: SLF001
        self.assertGreater(engine._shop_actions, 0)  # noqa: SLF001

    def test_买满之后退出商店(self):
        engine = _shop_engine(bought=4)

        intent = engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop())

        self.assertEqual(intent.action, ACTION_CLOSE_MINE_SHOP)


class 商店里的死循环Tests(unittest.TestCase):
    """**「这一轮不买」这个决定，商店那一页也得认。**

    实机死循环：点「黄金罗盘卡片」→ 购买弹框里发现游戏说今天已经买满 4 个 →
    点红叉关掉 → 红叉只关掉购买弹框，**人落回兑换商店那一页** → 又点卡片 → 再关
    → 无穷无尽，日志里两行来回刷。

    `_shop_visited` 这道闸只挂在 `_shop_due()` 上，管的是「从矿区页进不进商店」；
    而 `_decide_exchange_shop` 压根没看它，于是人已经在商店里的时候那道闸不起作用。
    """

    def test_已经决定不买就别再点卡片(self):
        engine = _shop_engine(bought=0)
        engine.step("MINE_EXCHANGE_SHOP", 0.95, shop=_shop())
        # 购买弹框里游戏说买满了 → 关掉。红叉只关这一层，落回商店页。
        closing = engine.step(
            "MINE_ITEM_PURCHASE", 0.95, shop=_shop(bought_today=4)
        )
        engine.notify_result(closing, ActionOutcome.EXECUTED)

        again = engine.step("MINE_EXCHANGE_SHOP", 0.95, shop=_shop())

        self.assertEqual(again.action, ACTION_CLOSE_MINE_SHOP)

    def test_游戏说买满了就把本地计数补齐(self):
        """本地计数落后（手动买过、或重启丢了）时，不补齐的话**每一轮都要白跑一趟**：
        `_shop_due()` 看的是本地计数，于是每轮都进商店、点卡片、发现买满、退出来。

        权威是游戏那行「今日可购买 N/M」——既然这一帧已经读到了，就该记下来。
        """
        engine = _shop_engine(bought=3)

        engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop(bought_today=4))

        self.assertEqual(engine._compass_progress.completed, 4)  # noqa: SLF001


class 买成功之后那个弹框Tests(unittest.TestCase):
    """买完罗盘弹出的「恭喜获得」，底下写着「点击空白处关闭」。

    它此前整个不在签名表里，实机上买完就是 UNKNOWN、宽限一到直接暂停。弹框停留
    约 2.5~3 秒，与未知页面的宽限同一量级，于是**有时躲得过、有时躲不过**——实测
    买第 2 个时它刚好在超时前自己消失了，第 3 个就没躲过去。
    """

    def test_点空白处关掉它(self):
        engine = _engine(auto_buy_compass=True, daily_buy_quantity=4)

        intent = engine.step("MINE_PURCHASE_REWARD", 0.95)

        self.assertEqual(intent.action, ACTION_CLOSE_PURCHASE_REWARD)

    def test_走商店那份预算(self):
        """塞进 `_actions_taken` 的话，买满 4 个就把收矿雇佣的额度吃光了。

        判据取「关满 `MAX_MINE_ACTIONS + 1` 次之后还收不收矿」：吃错预算的话
        这时已经到上限，`_decide_mine_home` 会直接点返回走人。
        """
        engine = _engine()

        for _ in range(MAX_MINE_ACTIONS + 1):
            intent = engine.step("MINE_PURCHASE_REWARD", 0.95)
            engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(
            engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT)).action,
            ACTION_COLLECT_ORE,
        )


class 游戏自己那行配额是权威Tests(unittest.TestCase):
    """「今日可购买 N/M」读得出时按它算，读不出才退回本地计数。

    游戏那个数跨重启、也算上手动买的那几次；本地计数文件只知道本程序买过几个。
    原先设计写的是「这行读不出来」——那是错的，错在掩码：默认掩码只留白字与红字，
    而这行是浅底深字，整行被滤成空白。
    """

    def test_游戏说买满了就不买_哪怕本地计数是0(self):
        engine = _shop_engine(bought=0)

        intent = engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop(bought_today=4))

        self.assertEqual(intent.action, ACTION_CLOSE_MINE_SHOP)

    def test_游戏说还没买就买_哪怕本地计数已满(self):
        """同一天重启程序、或本地文件被删，都不该白白少买。"""
        engine = _shop_engine(bought=4)

        intent = engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop(bought_today=0))

        self.assertEqual(intent.action, ACTION_BUY_GOLD_COMPASS)

    def test_读不出就退回本地计数(self):
        engine = _shop_engine(bought=4)

        intent = engine.step("MINE_ITEM_PURCHASE", 0.95, shop=_shop(bought_today=None))

        self.assertEqual(intent.action, ACTION_CLOSE_MINE_SHOP)


class 配额行的实机读数Tests(unittest.TestCase):
    def test_从实机截图读出已买4个(self):
        from PIL import Image

        from wechat_helper.mine_detector import MineQuotaReader
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE

        path = (
            "用户游戏截图/矿鼠之家/"
            "商店点击道具购买页，如图95-99则表示已经购买4次当日不再购买.png"
        )
        with Image.open(path) as source:
            frame = source.convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)

        reader = MineQuotaReader()

        self.assertEqual(reader.read(frame), (95, 99))
        self.assertEqual(reader.bought_today(frame), 4)


class 一个罗盘都没有Tests(unittest.TestCase):
    """身上一个罗盘都没有时点「一键雇佣」，游戏弹的是「获取途径」框。

    实机 2026-08-13 19:27、08-14 14:03、08-15 22:01 各卡死一次：这一页当时
    整个不在签名表里，于是 `UNKNOWN` → 宽限 → `pause_unknown_state`。

    使用者拍板：认出它就**本次启动期间不再点一键雇佣**，但兑换商店买到黄金
    罗盘之后解除——不解除的话会出现「照买不误、就是不雇」，钻石花了、矿鼠
    没雇上。所以这条记忆挂在引擎实例上（跟着进程走），`reset_round` 不清它。
    """

    def test_认出获取途径框就走人并记下没有罗盘(self):
        engine = _engine()
        engine.reset_round()
        intent = _run(engine, "MINE_NO_COMPASS")
        self.assertIsNotNone(intent)
        self.assertEqual(intent.action, ACTION_BACK_ARROW)
        self.assertTrue(engine.no_compass)

    def test_记下之后这一轮不再点一键雇佣(self):
        engine = _engine()
        engine.reset_round()
        _run(engine, "MINE_NO_COMPASS")
        intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.HIRE))
        self.assertEqual(intent.action, ACTION_BACK_ARROW)

    def test_下一轮也不再点_这条记忆跨轮活着(self):
        engine = _engine()
        engine.reset_round()
        _run(engine, "MINE_NO_COMPASS")
        engine.reset_round()  # 新的一轮
        self.assertTrue(engine.no_compass)
        intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.HIRE))
        self.assertEqual(intent.action, ACTION_BACK_ARROW)

    def test_收矿不受影响(self):
        """挡的只是雇佣那一下，矿该收还是要收。"""
        engine = _engine()
        engine.reset_round()
        _run(engine, "MINE_NO_COMPASS")
        intent = engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT))
        self.assertEqual(intent.action, ACTION_COLLECT_ORE)

    def test_买到黄金罗盘就解除(self):
        engine = _engine(auto_buy_compass=True, daily_buy_quantity=4)
        engine.reset_round()
        _run(engine, "MINE_NO_COMPASS")
        self.assertTrue(engine.no_compass)
        engine.notify_result(
            ActionIntent(
                action=ACTION_BUY_GOLD_COMPASS,
                kind=ActionKind.CLICK,
                state="MINE_ITEM_PURCHASE",
                state_version=engine.state_version,
                confidence=0.95,
            ),
            ActionOutcome.EXECUTED,
        )
        self.assertFalse(engine.no_compass)


class 矿区卡顿保护Tests(unittest.TestCase):
    """使用者 2026-10-10：电脑卡，进矿区后动画没加载完；还可能误点出「挖矿详情」框。"""

    def test_点进矿区后等3秒再判断矿区内容(self):
        from unittest import mock

        MINE_ENTER_SETTLE_SECONDS = 3.0
        补丁 = mock.patch.object(_dw, "MINE_ENTER_SETTLE_SECONDS", MINE_ENTER_SETTLE_SECONDS)
        补丁.start()
        self.addCleanup(补丁.stop)
        时钟 = [100.0]
        控 = RuntimeController()
        控.start()
        engine = DailyTaskEngine(controller=控, settings=_settings(), clock=lambda: 时钟[0])
        _run(engine, "MAIN_CITY", badge=MineBadge.ORE)               # 点了入口
        self.assertIsNone(engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT)))
        时钟[0] += MINE_ENTER_SETTLE_SECONDS - 0.1
        self.assertIsNone(engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT)))
        时钟[0] += 0.2
        self.assertEqual(
            engine.step("MINE_HOME", 0.95, mine=_snapshot(MineAction.COLLECT)).action, ACTION_COLLECT_ORE
        )

    def test_挖矿详情框先点空白处_点不掉换红叉_再不行就暂停(self):
        from wechat_helper.daily_workflow import (
            ACTION_CLOSE_MINE_DETAIL,
            ACTION_CLOSE_MINE_DETAIL_CROSS,
            MAX_DETAIL_CLOSES,
        )
        from wechat_helper.runtime import RuntimeState

        控 = RuntimeController()
        控.start()
        engine = DailyTaskEngine(controller=控, settings=_settings())
        动作 = [_run(engine, "MINE_DETAIL").action for _ in range(MAX_DETAIL_CLOSES)]
        self.assertEqual(
            [ACTION_CLOSE_MINE_DETAIL] * (MAX_DETAIL_CLOSES // 2)
            + [ACTION_CLOSE_MINE_DETAIL_CROSS] * (MAX_DETAIL_CLOSES - MAX_DETAIL_CLOSES // 2),
            动作,
        )
        self.assertIsNone(engine.step("MINE_DETAIL", 0.95))
        self.assertIs(RuntimeState.PAUSED, 控.state)

    def test_关掉之后计数清零(self):
        from wechat_helper.daily_workflow import ACTION_CLOSE_MINE_DETAIL

        engine = _engine()
        _run(engine, "MINE_DETAIL")
        engine.step("MINE_HOME", 0.95, mine=_snapshot(None))
        self.assertEqual(ACTION_CLOSE_MINE_DETAIL, _run(engine, "MINE_DETAIL").action)

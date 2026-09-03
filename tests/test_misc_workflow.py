# -*- coding: utf-8 -*-
"""图腾洗炼状态机。只产生动作意图，不执行。

## 三条最容易踩的

**「等这一轮洗完再走」**：日常任务到点了也不能在自动洗炼跑到一半时离开——
那可能扔掉一次**已经花了材料**洗出来的好属性。与「票在开局就扣掉了，中途离开
白赔一张」一字不差。

**「本次登录不再提醒」绝对不点**：勾上之后弹框再也不出现，而自动洗炼会一路烧到
材料见底。这是整段里唯一一个不可逆且代价很大的误点。

**点击预算**：进场那几下、切部位、勾自动洗炼、替换，都够得着「点了没反应还死缠」
那个坑——招募频道那个「加入」连点 11 下、矿区商店两行日志来回刷，都是这么来的。

**逃生路径不能被同一份预算堵死**：预算耗尽会把 `_leaving` 顺带置位，但退路
本身（从 HOME/KING_VIEW/EQUIP_ENHANCE 任意一页往回走）如果还查同一份已经
耗尽的预算，就会一起被挡回 `None`——`finished=True` 但画面根本没回到领地页，
调用方却以为「安全交出去了」。
"""
from __future__ import annotations

import unittest

from wechat_helper.actions import ActionOutcome
from wechat_helper.config import MiscTaskSettings, TotemReforgeSettings
from wechat_helper.misc_workflow import (
    ACTION_CANCEL_HIT,
    ACTION_ENTER_KING,
    ACTION_OPEN_EQUIP_ENHANCE,
    ACTION_OPEN_REFORGE_TAB,
    ACTION_PICK_SLOT,
    ACTION_REFORGE,
    ACTION_REPLACE,
    ACTION_TICK_AUTO,
    MAX_REFORGE_ACTIONS,
    MiscTaskEngine,
)
from wechat_helper.daily_workflow import ACTION_BACK_ARROW, ACTION_NAV_TERRITORY
from wechat_helper.policy.reforge_policy import EffectPanel, ReforgeSnapshot


class _假时钟:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def 前进(self, 秒: float) -> None:
        self.now += 秒


def _设置(*, slots=("项链", "戒指"), targets=("银币装",), match_all=False) -> MiscTaskSettings:
    return MiscTaskSettings(
        enabled=True,
        reforge=TotemReforgeSettings(
            enabled=True, slots=slots, targets=targets, match_all=match_all
        ),
    )


def _快照(
    *,
    selected="项链",
    auto=True,
    before=EffectPanel(),
    after=EffectPanel(),
    owned=19885,
    cost=430,
) -> ReforgeSnapshot:
    return ReforgeSnapshot(
        selected_slot=selected,
        auto_checked=auto,
        before=before,
        after=after,
        material_owned=owned,
        material_cost=cost,
        slot_points={名: (100 + i * 40, 900) for i, 名 in enumerate(
            ("项链", "戒指", "皇冠", "号角", "靴子", "铠甲"))},
        auto_point=(470, 700),
        reforge_point=(400, 750),
        replace_point=(160, 750),
    )


def _面板(*names: str) -> EffectPanel:
    return EffectPanel(present=True, count=len(names), names=frozenset(names))


class _假控制器:
    """只记下暂停理由。引擎在别处根本不碰 controller，所以这点就够了。"""

    def __init__(self) -> None:
        self.暂停理由: list[str] = []

    def pause(self, reason: str) -> None:
        self.暂停理由.append(reason)


def _引擎(设置=None, 时钟=None, 控制器=None) -> MiscTaskEngine:
    engine = MiscTaskEngine(
        controller=控制器, settings=设置 or _设置(), clock=时钟 or _假时钟()
    )
    engine.reset_round()
    return engine


class 进场Tests(unittest.TestCase):
    def test_领地页点领地按钮去首页(self):
        self.assertEqual(_引擎().step("MAIN_CITY", 0.95).action, ACTION_NAV_TERRITORY)

    def test_首页点国王图标(self):
        self.assertEqual(_引擎().step("HOME", 0.95).action, ACTION_ENTER_KING)

    def test_国王视图点强化(self):
        self.assertEqual(_引擎().step("KING_VIEW", 0.95).action, ACTION_OPEN_EQUIP_ENHANCE)

    def test_强化页点洗炼页签(self):
        self.assertEqual(
            _引擎().step("EQUIP_ENHANCE", 0.95).action, ACTION_OPEN_REFORGE_TAB
        )

    def test_不认识的页面返回None(self):
        self.assertIsNone(_引擎().step("BATTLE", 0.95))

    def test_置信度不够就不动而且不暂停(self):
        self.assertIsNone(_引擎().step("EQUIP_REFORGE", 0.10, reforge=_快照()))


class 逃生路径Tests(unittest.TestCase):
    """`leave()` 或点击预算耗尽可能发生在进场途中的任意一页，每一页都必须有
    一条真正产生动作的退路——空手 `return None` 会让引擎永久卡在半路。
    """

    def test_leave之后国王视图走底栏领地而不是左下返回箭头(self):
        """**国王视图那一页底部是导航栏，没有左下返回箭头。**

        `左下返回箭头` 的坐标是 (0.122, 0.945)，在国王视图上那儿是底栏第 1 格
        「商城」——退出去的动作反而会走进商城。强化页与洗炼页确实有真的 ←
        箭头（截图核对过），只有这一页不一样。

        底栏「领地」一步就回领地页，比逐层退更短、也更确定。
        """
        engine = _引擎()
        engine.leave()
        self.assertEqual(engine.step("KING_VIEW", 0.95).action, ACTION_NAV_TERRITORY)

    def test_leave之后强化页走返回箭头(self):
        engine = _引擎()
        engine.leave()
        self.assertEqual(engine.step("EQUIP_ENHANCE", 0.95).action, ACTION_BACK_ARROW)

    def test_首页进场点不中预算耗尽后仍能从首页逃生(self):
        # 国王图标点不中、预算烧光，`_finish()` 顺带把 `_leaving` 置位；
        # 下一帧从 HOME 逃生用的是与进场共用的同一个动作名
        # （ACTION_NAV_TERRITORY），它不能被同一份已经耗尽的预算挡住。
        engine = _引擎()
        for _ in range(MAX_REFORGE_ACTIONS + 2):
            intent = engine.step("HOME", 0.95)
            if intent is None:
                break
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertTrue(engine.finished)
        escape = engine.step("HOME", 0.95)
        self.assertIsNotNone(escape)
        self.assertEqual(escape.action, ACTION_NAV_TERRITORY)

    def test_国王视图进场点不中预算耗尽后仍能逃生(self):
        engine = _引擎()
        for _ in range(MAX_REFORGE_ACTIONS + 2):
            intent = engine.step("KING_VIEW", 0.95)
            if intent is None:
                break
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertTrue(engine.finished)
        escape = engine.step("KING_VIEW", 0.95)
        self.assertIsNotNone(escape)
        self.assertEqual(escape.action, ACTION_NAV_TERRITORY)

    def test_强化页进场点不中预算耗尽后仍能逃生(self):
        engine = _引擎()
        for _ in range(MAX_REFORGE_ACTIONS + 2):
            intent = engine.step("EQUIP_ENHANCE", 0.95)
            if intent is None:
                break
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertTrue(engine.finished)
        escape = engine.step("EQUIP_ENHANCE", 0.95)
        self.assertIsNotNone(escape)
        self.assertEqual(escape.action, ACTION_BACK_ARROW)

    def test_领地页进场点不中预算耗尽后原地停手(self):
        # MAIN_CITY 本身就是逃生的终点：进场那颗按钮点不中、预算耗尽之后，
        # 不该再产生任何动作（与前面几页不同，这里没有更外层可退）。
        engine = _引擎()
        for _ in range(MAX_REFORGE_ACTIONS + 2):
            intent = engine.step("MAIN_CITY", 0.95)
            if intent is None:
                break
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertTrue(engine.finished)
        self.assertIsNone(engine.step("MAIN_CITY", 0.95))

    def test_自动洗炼勾选框点不中预算耗尽就收手(self):
        # ACTION_TICK_AUTO 原先完全不进预算，坐标点不中会每帧无限重复点——
        # 与招募频道「加入」连点 11 次同一类失效。
        engine = _引擎()
        for _ in range(MAX_REFORGE_ACTIONS + 2):
            intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(auto=False))
            if intent is None:
                break
            self.assertEqual(intent.action, ACTION_TICK_AUTO)
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertTrue(engine.finished)
        # 收手之后这一页也要能真正走出去，不是卡死在原地。
        escape = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(auto=False))
        self.assertEqual(escape.action, ACTION_BACK_ARROW)


class 洗炼页决策Tests(unittest.TestCase):
    """命中即止，顺序见规格第四节。"""

    def test_材料不够就收手(self):
        engine = _引擎()
        self.assertIsNone(engine.step("EQUIP_REFORGE", 0.95,
                                      reforge=_快照(owned=100, cost=430)))
        self.assertTrue(engine.finished)

    def test_材料读不出也收手(self):
        engine = _引擎()
        self.assertIsNone(engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=None)))
        self.assertTrue(engine.finished)

    def test_选中的不是要洗的那个就去点它(self):
        engine = _引擎(_设置(slots=("戒指",)))
        intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(selected="项链"))
        self.assertEqual(intent.action, ACTION_PICK_SLOT)
        self.assertEqual(intent.point, (140, 900))

    def test_洗炼前已达成就跳过这个部位一点材料都不花(self):
        engine = _引擎(_设置(slots=("项链", "戒指")))
        intent = engine.step("EQUIP_REFORGE", 0.95,
                             reforge=_快照(selected="项链", before=_面板("银币装")))
        # 直接去切下一个部位，不点洗炼。
        self.assertEqual(intent.action, ACTION_PICK_SLOT)
        self.assertEqual(intent.point, (140, 900))

    def test_洗炼后达成就点替换(self):
        intent = _引擎().step("EQUIP_REFORGE", 0.95,
                              reforge=_快照(after=_面板("银币装")))
        self.assertEqual(intent.action, ACTION_REPLACE)

    def test_洗炼后没达成就继续洗(self):
        intent = _引擎().step("EQUIP_REFORGE", 0.95,
                              reforge=_快照(after=_面板("最强控制")))
        self.assertEqual(intent.action, ACTION_REFORGE)

    def test_自动洗炼没勾就先勾上(self):
        intent = _引擎().step("EQUIP_REFORGE", 0.95, reforge=_快照(auto=False))
        self.assertEqual(intent.action, ACTION_TICK_AUTO)

    def test_勾选读不出时按没勾处理(self):
        # 点错的代价是取消勾选、下一帧再勾回来；漏勾会让洗炼变成一次一抽。
        intent = _引擎().step("EQUIP_REFORGE", 0.95, reforge=_快照(auto=None))
        self.assertEqual(intent.action, ACTION_TICK_AUTO)

    def test_什么都齐了就点洗炼(self):
        self.assertEqual(
            _引擎().step("EQUIP_REFORGE", 0.95, reforge=_快照()).action, ACTION_REFORGE
        )

    def test_全部部位做完就收手(self):
        engine = _引擎(_设置(slots=("项链",)))
        engine.step("EQUIP_REFORGE", 0.95,
                    reforge=_快照(selected="项链", before=_面板("银币装")))
        self.assertTrue(engine.finished)


class 弹框Tests(unittest.TestCase):
    def test_弹框上一律点取消(self):
        self.assertEqual(
            _引擎().step("REFORGE_HIT_DIALOG", 0.95).action, ACTION_CANCEL_HIT
        )

    def test_没有任何动作会去点不再提醒(self):
        # 白名单式断言：勾上之后弹框再也不出现，自动洗炼会一路烧到材料见底。
        from wechat_helper import misc_workflow
        源码 = (misc_workflow.__file__)
        with open(源码, encoding="utf-8") as f:
            文本 = f.read()
        self.assertNotIn("不再提醒", 文本.split('"""', 2)[-1])


class 等待Tests(unittest.TestCase):
    """点完洗炼之后 15 秒，用材料行当心跳。"""

    def test_等待期间不再点洗炼(self):
        时钟 = _假时钟()
        engine = _引擎(时钟=时钟)
        engine.notify_result(
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照()), ActionOutcome.EXECUTED
        )
        时钟.前进(5)
        self.assertIsNone(engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=19700)))

    def test_材料在掉就接着等(self):
        时钟 = _假时钟()
        engine = _引擎(时钟=时钟)
        engine.notify_result(
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照()), ActionOutcome.EXECUTED
        )
        时钟.前进(16)
        self.assertIsNone(engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=19000)))
        self.assertFalse(engine.finished)

    def test_材料没变就重新点洗炼(self):
        时钟 = _假时钟()
        engine = _引擎(时钟=时钟)
        engine.notify_result(
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照()), ActionOutcome.EXECUTED
        )
        时钟.前进(16)
        intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=19885))
        self.assertEqual(intent.action, ACTION_REFORGE)

    def test_没启动重试三次就收手(self):
        时钟 = _假时钟()
        engine = _引擎(时钟=时钟)
        for _ in range(4):
            intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=19885))
            if intent is None:
                break
            engine.notify_result(intent, ActionOutcome.EXECUTED)
            时钟.前进(16)
        self.assertTrue(engine.finished)

    def test_材料掉到不够就收手(self):
        时钟 = _假时钟()
        engine = _引擎(时钟=时钟)
        engine.notify_result(
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照()), ActionOutcome.EXECUTED
        )
        时钟.前进(16)
        engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=200))
        self.assertTrue(engine.finished)


class 打断接缝Tests(unittest.TestCase):
    def test_刚开一轮时可以打断(self):
        self.assertTrue(_引擎().interruptible)

    def test_自动洗炼等待中不许打断(self):
        engine = _引擎()
        engine.notify_result(
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照()), ActionOutcome.EXECUTED
        )
        self.assertFalse(engine.interruptible)

    def test_处理完一次弹框之后可以打断(self):
        engine = _引擎()
        engine.notify_result(
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照()), ActionOutcome.EXECUTED
        )
        engine.notify_result(
            engine.step("REFORGE_HIT_DIALOG", 0.95), ActionOutcome.EXECUTED
        )
        self.assertTrue(engine.interruptible)

    def test_收手之后随时可以打断(self):
        engine = _引擎()
        engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=0))
        self.assertTrue(engine.interruptible)


class 走出去Tests(unittest.TestCase):
    def test_leave之后洗炼页点返回箭头(self):
        engine = _引擎()
        engine.leave()
        self.assertEqual(
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照()).action, ACTION_BACK_ARROW
        )

    def test_leave之后首页走回领地页(self):
        engine = _引擎()
        engine.leave()
        self.assertEqual(engine.step("HOME", 0.95).action, ACTION_NAV_TERRITORY)

    def test_leave之后到了领地页就停手(self):
        engine = _引擎()
        engine.leave()
        self.assertIsNone(engine.step("MAIN_CITY", 0.95))

    def test_resume之后接着洗原来那个部位(self):
        engine = _引擎(_设置(slots=("戒指",)))
        engine.leave()
        engine.resume()
        intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(selected="项链"))
        self.assertEqual(intent.action, ACTION_PICK_SLOT)

    def test_收手之后自己走回领地页停着(self):
        # 不停在洗炼页：日常任务的绕道要从领地页起步。
        engine = _引擎()
        engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=0))
        self.assertEqual(
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(owned=0)).action,
            ACTION_BACK_ARROW,
        )


class 点击预算Tests(unittest.TestCase):
    def test_进场点不中时点满就收手(self):
        engine = _引擎()
        for _ in range(MAX_REFORGE_ACTIONS + 2):
            intent = engine.step("KING_VIEW", 0.95)
            if intent is None:
                break
            engine.notify_result(intent, ActionOutcome.EXECUTED)
        self.assertTrue(engine.finished)
        # 收手之后不能停在原地：必须产生逃生动作，不能是 None——否则会永久
        # 卡在这一页，回不到领地页（详见 `逃生路径Tests`）。
        self.assertEqual(engine.step("KING_VIEW", 0.95).action, ACTION_NAV_TERRITORY)

    def test_永久拒绝只吃预算不做副作用(self):
        # rejected_unregistered_action 是装配层漏登记，重试一万次也过不了；
        # 混进门控拒绝里会让这道闸完全失效（矿区那次刷屏就是这么来的）。
        engine = _引擎()
        for _ in range(MAX_REFORGE_ACTIONS + 2):
            intent = engine.step("KING_VIEW", 0.95)
            if intent is None:
                break
            engine.notify_result(intent, ActionOutcome.REJECTED_UNREGISTERED_ACTION)
        self.assertTrue(engine.finished)
        self.assertEqual(engine.step("KING_VIEW", 0.95).action, ACTION_NAV_TERRITORY)

    def test_门控拒绝不吃预算(self):
        engine = _引擎()
        for _ in range(MAX_REFORGE_ACTIONS + 5):
            intent = engine.step("KING_VIEW", 0.95)
            self.assertIsNotNone(intent)
            engine.notify_result(intent, ActionOutcome.REJECTED_WINDOW_LOST_FOCUS)


class 闸门弹框Tests(unittest.TestCase):
    """「当前洗炼获得特殊效果，是否确认继续洗炼？」——这个框有**两种来路**。

    实机 2026-08-18 15:27 刷了一整屏「洗炼 → 取消 → 洗炼 → 取消」，而两小时前后
    材料行都是 `507366/526` ——**一分材料都没花，说明根本没有洗炼发生过**。

    根因是那个框不止一种含义：

    - **闸门**：当前「洗炼后」已经带着一条特效了，再点洗炼会把它覆盖掉，所以
      游戏先问一句。此时点「取消」＝这次洗炼作废，什么都不发生；于是回到页面
      一比对「不是目标」，又去点洗炼，又弹同一个框——死循环，零材料、零进展。
    - **结果**：确实洗出了一条新特效，问你要不要接着洗掉它继续。这时才该点取消，
      回页面比对目标。

    两者长得一模一样，而弹框把「洗炼后」面板整个盖住了，材料行也因为压暗读不出
    （实测 `ReforgeDetector` 在这一帧上 `material_owned=None`）。**唯一可靠的
    判据是我们自己点洗炼那一刻「洗炼后」面板有没有内容**：有内容 → 这一下必然
    只弹闸门；没内容 → 是真的在洗。
    """

    def _到弹框(self, *, after):
        """点一次洗炼，把引擎推到弹框那一帧。返回引擎。"""
        engine = _引擎()
        intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(after=after))
        self.assertEqual(intent.action, ACTION_REFORGE)
        engine.notify_result(intent, ActionOutcome.EXECUTED)
        return engine

    def test_洗炼后已经有特效时_弹框上点确认(self):
        """这一下点洗炼只可能弹闸门——点取消等于原地打转。"""
        from wechat_helper.misc_workflow import ACTION_CONFIRM_HIT

        engine = self._到弹框(after=_面板("射手增伤"))

        self.assertEqual(engine.step("REFORGE_HIT_DIALOG", 0.95).action, ACTION_CONFIRM_HIT)

    def test_洗炼后是空的时候_弹框仍然点取消(self):
        """这一下是真的在洗，弹出来的是结果，要取消掉才能回页面比对目标。"""
        engine = self._到弹框(after=EffectPanel())

        self.assertEqual(engine.step("REFORGE_HIT_DIALOG", 0.95).action, ACTION_CANCEL_HIT)

    def test_确认只点一次_接下来的弹框回到取消(self):
        """点完确认，自动洗炼就开始滚了——**再弹出来的那个是结果，不是闸门**。

        一直当闸门点确认的话，真洗出目标属性的那一次会被当场洗掉。
        """
        from wechat_helper.misc_workflow import ACTION_CONFIRM_HIT

        engine = self._到弹框(after=_面板("射手增伤"))
        intent = engine.step("REFORGE_HIT_DIALOG", 0.95)
        self.assertEqual(intent.action, ACTION_CONFIRM_HIT)
        engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertEqual(engine.step("REFORGE_HIT_DIALOG", 0.95).action, ACTION_CANCEL_HIT)

    def test_材料一直没掉就收手_不再无限打转(self):
        """**保险丝原先被自己拆掉了。**

        代码里本来有「点了洗炼但材料没变化，试 `MAX_NOT_STARTED_RETRIES` 次就
        放弃」这道闸，可点取消那一支写着「弹框出现过 ⇒ 洗炼确实启动了」，于是
        每一轮都把计数清零——保险丝永远烧不断。那句假设是错的：闸门弹框不花
        一分材料。

        现在的判据是**材料有没有真的掉**，而不是「弹框出没出现」。
        """
        from wechat_helper.misc_workflow import (
            MAX_NOT_STARTED_RETRIES,
            REFORGE_WAIT_SECONDS,
        )

        时钟 = _假时钟()
        engine = _引擎(时钟=时钟)
        for _ in range((MAX_NOT_STARTED_RETRIES + 1) * 2):
            快照 = _快照(after=_面板("射手增伤"), owned=507366)
            intent = engine.step("EQUIP_REFORGE", 0.95, reforge=快照)
            if intent is not None:
                engine.notify_result(intent, ActionOutcome.EXECUTED)
                dialog = engine.step("REFORGE_HIT_DIALOG", 0.95)
                if dialog is not None:
                    engine.notify_result(dialog, ActionOutcome.EXECUTED)
            # 心跳等满一轮才判「到底洗没洗」——闸门这条路 2 秒就走完了，
            # 所以实机上是「等 15 秒 → 材料没动 → 记一次没启动」。
            时钟.前进(REFORGE_WAIT_SECONDS + 1)
            engine.step("EQUIP_REFORGE", 0.95, reforge=快照)
            if engine.finished:
                break

        self.assertTrue(engine.finished, "材料一直没变化，早就该收手了")

    def test_材料掉了就把计数清零(self):
        """真的在洗的时候不许把这一轮误判成「没启动」——正常一轮会洗很多次。"""
        engine = _引擎()
        owned = 507366
        for _ in range(6):
            intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(after=EffectPanel(), owned=owned))
            self.assertIsNotNone(intent, "材料在掉，不该收手")
            engine.notify_result(intent, ActionOutcome.EXECUTED)
            owned -= 526
            dialog = engine.step("REFORGE_HIT_DIALOG", 0.95)
            engine.notify_result(dialog, ActionOutcome.EXECUTED)

        self.assertFalse(engine.finished)


class 弹框按钮落点Tests(unittest.TestCase):
    """弹框会随「当前：」下面列了几条特效往下长，按钮跟着挪——**坐标要现量**。

    实机 2026-08-18 15:55:21~33 连点 9 下「取消」，弹框纹丝不动：三条特效那一版
    的按钮比登记坐标低了半颗按钮高，点击落在上沿之外。识别层那一半在
    `tests/test_reforge_detector.出特效弹框按钮Tests`，这里管接线。
    """

    def _到弹框(self, *, after):
        engine = _引擎()
        intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(after=after))
        engine.notify_result(intent, ActionOutcome.EXECUTED)
        return engine

    def test_量出来的取消坐标压过登记坐标(self):
        from wechat_helper.reforge_detector import HitDialogSnapshot

        engine = self._到弹框(after=EffectPanel())
        intent = engine.step(
            "REFORGE_HIT_DIALOG",
            0.95,
            hit_dialog=HitDialogSnapshot(cancel_point=(163, 646), confirm_point=(399, 646)),
        )
        self.assertEqual(intent.action, ACTION_CANCEL_HIT)
        self.assertEqual(intent.point, (163, 646))

    def test_量出来的确认坐标压过登记坐标(self):
        from wechat_helper.misc_workflow import ACTION_CONFIRM_HIT
        from wechat_helper.reforge_detector import HitDialogSnapshot

        engine = self._到弹框(after=_面板("射手增伤"))
        intent = engine.step(
            "REFORGE_HIT_DIALOG",
            0.95,
            hit_dialog=HitDialogSnapshot(cancel_point=(163, 646), confirm_point=(399, 646)),
        )
        self.assertEqual(intent.action, ACTION_CONFIRM_HIT)
        self.assertEqual(intent.point, (399, 646))

    def test_量不出来时退回登记坐标而不是不点(self):
        """**这一页唯一的出路就是这两颗按钮，「量不出来就不动」＝永久卡死。**

        与难度列表那条一字不差：那一页唯一的出路是拖动，所以读不出来也要照
        上一次的方向再拖一行。何况登记坐标本身是照真弹框量出来的（只是照着
        「一条特效」那一版），不是盲点；而新加的弹框点击预算给它兜了底。
        """
        from wechat_helper.reforge_detector import HitDialogSnapshot

        engine = self._到弹框(after=EffectPanel())
        intent = engine.step("REFORGE_HIT_DIALOG", 0.95, hit_dialog=HitDialogSnapshot())
        self.assertEqual(intent.action, ACTION_CANCEL_HIT)
        self.assertIsNone(intent.point, "退回登记坐标 = 不带 point")

    def test_没接识别器时照旧走登记坐标(self):
        engine = self._到弹框(after=EffectPanel())
        intent = engine.step("REFORGE_HIT_DIALOG", 0.95)
        self.assertEqual(intent.action, ACTION_CANCEL_HIT)
        self.assertIsNone(intent.point)


class 弹框点击预算Tests(unittest.TestCase):
    """**这两颗按钮原先一份预算都没有。**

    当初豁免的理由写着「洗炼/取消那一对已经有 `judge_wait` +
    `MAX_NOT_STARTED_RETRIES` 这条专属的『点了没反应』判据」——可那条判据只在
    **洗炼页**上跑。人卡在弹框页时它一次都轮不到，于是点空之后没有任何东西
    拦得住，实机连点 9 下直到人按暂停。与「加入按钮连点 11 下」同一类。
    """

    def _到弹框(self, 控制器):
        engine = _引擎(控制器=控制器)
        intent = engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(after=EffectPanel()))
        engine.notify_result(intent, ActionOutcome.EXECUTED)
        return engine

    def test_同一个弹框连点到上限就暂停(self):
        from wechat_helper.misc_workflow import MAX_HIT_DIALOG_CLICKS

        控制器 = _假控制器()
        engine = self._到弹框(控制器)
        for _ in range(MAX_HIT_DIALOG_CLICKS):
            intent = engine.step("REFORGE_HIT_DIALOG", 0.95)
            self.assertIsNotNone(intent)
            engine.notify_result(intent, ActionOutcome.EXECUTED)

        self.assertIsNone(engine.step("REFORGE_HIT_DIALOG", 0.95))
        self.assertEqual(控制器.暂停理由, ["pause_reforge_dialog_stuck"])

    def test_弹框关掉了预算就清零(self):
        """点一下就关掉是正常节奏，几十轮下来不该累积成「卡住」。"""
        from wechat_helper.misc_workflow import MAX_HIT_DIALOG_CLICKS

        控制器 = _假控制器()
        engine = self._到弹框(控制器)
        for _ in range(MAX_HIT_DIALOG_CLICKS * 3):
            intent = engine.step("REFORGE_HIT_DIALOG", 0.95)
            self.assertIsNotNone(intent, "正常一点就关，不该被预算拦下")
            engine.notify_result(intent, ActionOutcome.EXECUTED)
            # 回到洗炼页 = 弹框确实关掉了。
            engine.step("EQUIP_REFORGE", 0.95, reforge=_快照(after=EffectPanel()))
        self.assertEqual(控制器.暂停理由, [])

    def test_暂停理由有中文说明(self):
        from wechat_helper.pause_reasons import describe_pause_reason

        self.assertIn("弹框", describe_pause_reason("pause_reforge_dialog_stuck"))

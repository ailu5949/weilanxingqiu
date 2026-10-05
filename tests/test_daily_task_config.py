# -*- coding: utf-8 -*-
"""日常任务配置：目前只有「矿鼠之家」一项。

**它不进打法方案。** 方案是按角色分的「这个角色怎么打副本」，而日常任务不分角色、
是账号级的事——队长队员共用同一个矿。混进方案的话，换个方案就会换掉采矿设置，
而那两件事之间没有任何关系。

这一节的加入还顺带解开了一个此前写死的限制：`合作模式 → 启用` 原先一旦为 false
就报错，理由是「目前只实现了合作模式这一项，关掉它等于什么都不做」。现在不再等于
什么都不做了——只跑采矿是个合理用法。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from wechat_helper.config import (
    DEFAULT_PRESET_ROOT,
    DEFAULT_RUNTIME_CONFIG_PATH,
    DEFAULT_USER_CONFIG_PATH,
    ROLE_NAMES,
    ConfigError,
    load_runtime_config,
)

from tests._live_config import live_user_payload


def _valid_user_payload() -> dict:
    """方案名由 `tests._live_config` 钉回「默认方案」，见该模块。"""
    return live_user_payload()


def _load_user(user: dict):
    """只改用户设置、别的照旧地加载一次配置。"""
    system = json.loads(DEFAULT_RUNTIME_CONFIG_PATH.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "runtime.json").write_text(
            json.dumps(system, ensure_ascii=False), encoding="utf-8"
        )
        (root / "用户设置.json").write_text(
            json.dumps(user, ensure_ascii=False), encoding="utf-8"
        )
        preset_root = root / "方案"
        for role in ROLE_NAMES:
            content = json.loads(
                (DEFAULT_PRESET_ROOT / role / "默认方案.json").read_text(encoding="utf-8")
            )
            target = preset_root / role / "默认方案.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        return load_runtime_config(
            root / "runtime.json",
            user_path=root / "用户设置.json",
            preset_root=preset_root,
        )


def _mine(user: dict) -> dict:
    return user["日常任务"]["矿鼠之家"]


class MineSettingsTests(unittest.TestCase):
    """出厂配置读得出矿鼠之家这一节。"""

    def test_默认配置带着矿鼠之家设置(self):
        config = load_runtime_config()

        self.assertTrue(config.daily_tasks.mine.auto_mine)

    def test_检查间隔按分钟读出来(self):
        user = _valid_user_payload()
        _mine(user)["检查间隔分钟"] = 45

        config = _load_user(user)

        self.assertEqual(config.daily_tasks.mine.check_interval_minutes, 45)

    def test_按局数触发填零表示关掉这一路(self):
        """两个触发条件是「或」，关掉一个不等于配置有错。"""
        user = _valid_user_payload()
        _mine(user)["每打完几局检查一次"] = 0

        config = _load_user(user)

        self.assertEqual(config.daily_tasks.mine.check_every_games, 0)


class 好友喂养Tests(unittest.TestCase):
    """矿鼠之家下面那一项（使用者 2026-10-05）。**可缺省、默认关**——设成必填会让
    升级前写好的配置直接起不来，与「坐骑技能波次可以整节缺」同一条。"""

    def test_没写就是关着(self):
        user = _valid_user_payload()
        _mine(user).pop("好友喂养", None)

        self.assertFalse(_load_user(user).daily_tasks.mine.feed_friends)

    def test_写了就照写的来(self):
        user = _valid_user_payload()
        _mine(user)["好友喂养"] = True

        self.assertTrue(_load_user(user).daily_tasks.mine.feed_friends)

    def test_写错类型当场报错_不静默当假(self):
        """静默当假的话，人明明配了却不生效，而且没有任何提示。"""
        user = _valid_user_payload()
        _mine(user)["好友喂养"] = "是"

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("好友喂养", str(caught.exception))


class 通用设置Tests(unittest.TestCase):
    """「日常任务 → 通用」：每天做一次就够的那几样（使用者 2026-10-05）。
    **整节可缺 = 都不做**；写了就得写全。"""

    @staticmethod
    def _四项(common):
        return (common.planet_mine_sweep, common.relic_hunt_sweep,
                common.enhance_once, common.reforge_once)

    def test_整节可缺_等于都不做(self):
        user = _valid_user_payload()
        user["日常任务"].pop("通用", None)

        self.assertEqual((False,) * 4, self._四项(_load_user(user).daily_tasks.common))

    def test_写全了照写的来(self):
        user = _valid_user_payload()
        user["日常任务"]["通用"] = {
            "星球矿场扫荡": True, "遗迹夺宝扫荡": False,
            "自动强化一次": True, "自动洗炼一次": False,
        }

        self.assertEqual(
            (True, False, True, False), self._四项(_load_user(user).daily_tasks.common)
        )

    def test_写了就得写全(self):
        user = _valid_user_payload()
        user["日常任务"]["通用"] = {"星球矿场扫荡": True}

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)
        self.assertIn("遗迹夺宝扫荡", str(caught.exception))

    def test_少写新加的那两项也报错(self):
        """老配置里只有前两项时，缺的那两项要点名——不然人看到的是
        「拨了个开关就存不进去」，而报错指不到这里。"""
        user = _valid_user_payload()
        user["日常任务"]["通用"] = {"星球矿场扫荡": False, "遗迹夺宝扫荡": False}

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)
        self.assertIn("自动强化一次", str(caught.exception))

    def test_写错类型当场报错(self):
        user = _valid_user_payload()
        user["日常任务"]["通用"] = {
            "星球矿场扫荡": "开", "遗迹夺宝扫荡": False,
            "自动强化一次": False, "自动洗炼一次": False,
        }

        with self.assertRaises(ConfigError):
            _load_user(user)


class MineSettingsValidationTests(unittest.TestCase):
    """写错了要当场报错，且报错用文件里那个中文名。"""

    def test_检查间隔为零被拒(self):
        """间隔 0 等于每一帧都想绕道，那会把整个挂机变成来回跑路。"""
        user = _valid_user_payload()
        _mine(user)["检查间隔分钟"] = 0

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("检查间隔分钟", str(caught.exception))

    def test_每天兑换个数超过经济上限被拒(self):
        """上限 4 **不是游戏规则**——游戏那边写的是「今日可购买 95/99」。

        4 是经济上限：每买一个，下一个的钻石价就往上涨，买到第 5 个就不划算。
        拿它当校验上限而不是只写进说明，是因为这一项**花的是钻石**：配错的代价
        是真金白银，而且花出去收不回来。能填 99 的话，手滑多打一个 0 就是一次
        没法撤销的损失。
        """
        user = _valid_user_payload()
        _mine(user)["每天兑换个数"] = 5

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        message = str(caught.exception)
        self.assertIn("每天兑换个数", message)
        self.assertIn("4", message)

    def test_钻石保留下限不能为负(self):
        user = _valid_user_payload()
        _mine(user)["钻石保留下限"] = -1

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("钻石保留下限", str(caught.exception))

    def test_缺少整节时报中文名(self):
        user = _valid_user_payload()
        del user["日常任务"]

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("日常任务", str(caught.exception))

    def test_缺一项时报的是那一项的中文名(self):
        """半吊子状态（少写一项、悄悄取默认）会让「这项到底怎么设的」需要
        同时记住默认值才拼得出来——与英雄合成规则那四项同一条。"""
        user = _valid_user_payload()
        del _mine(user)["自动采矿"]

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("自动采矿", str(caught.exception))

    def test_报错不拿内部字段名说话(self):
        user = _valid_user_payload()
        _mine(user)["检查间隔分钟"] = "半小时"

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertNotIn("check_interval", str(caught.exception))


class CoopCanNowBeTurnedOffTests(unittest.TestCase):
    """加了日常任务之后，「只跑采矿」成了合理用法。

    `合作模式 → 启用` 原先一旦为 false 就报错，理由写在代码里：「目前只实现了
    合作模式这一项，关掉它等于什么都不做」。那个理由随本节的加入而失效——
    现在关掉合作模式、只让程序去收矿，是个说得通的配置。

    但「两个都关掉」仍然要报错：那才是真正的什么都不做。
    """

    def test_关掉合作模式只跑日常任务是合法的(self):
        user = _valid_user_payload()
        user["合作模式"]["启用"] = False

        config = _load_user(user)

        # 断言的是**这条用例自己改的那一项**：合作模式关掉了、日常任务照开。
        #
        # 原先这里写的是 `assertFalse(play_as_captain and play_as_member)`——那读的
        # 是使用者当前把两个角色开关拨成了什么，与本用例要证明的事毫无关系。
        # 两个同时打开是合法配置（用户设置的「说明」里写着它们不互斥），使用者
        # 2026-08-10 真把它们都打开之后这条就红了，而那既不是回归也不是配置错误。
        self.assertFalse(config.coop_enabled)
        self.assertTrue(config.daily_tasks.enabled)

    def test_两个都关掉才报错(self):
        user = _valid_user_payload()
        user["合作模式"]["启用"] = False
        user["日常任务"]["启用"] = False

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        message = str(caught.exception)
        self.assertIn("合作模式", message)
        self.assertIn("日常任务", message)

    def test_合作模式关着时不再要求选角色(self):
        """当队长/当队员只对合作模式有意义，关着的时候强求选一个是无谓的门槛。"""
        user = _valid_user_payload()
        user["合作模式"]["启用"] = False
        user["合作模式"]["当队长"] = False
        user["合作模式"]["当队员"] = False

        config = _load_user(user)

        self.assertTrue(config.daily_tasks.enabled)

    def test_合作模式开着时仍然要求选角色(self):
        """「启用」显式写成 True——它是使用者随时会拨的开关，靠仓库里那份的
        当前值当前提，测试就会随配置改动时红时绿。"""
        user = _valid_user_payload()
        user["合作模式"]["启用"] = True
        user["合作模式"]["当队长"] = False
        user["合作模式"]["当队员"] = False
        # 第三个开关也要显式关掉，理由与上面同一条：三个开关**只要开着一个就算数**
        # （只开「接受战斗邀请」＝纯被动挂机，是合法配置），它开着时前两个都关并不
        # 构成错误。不写这一行就等于拿仓库里那份的当前值当前提。
        user["合作模式"]["接受战斗邀请"] = False

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("当队长", str(caught.exception))




class CoopEnabledReachesTheConfigTests(unittest.TestCase):
    """「合作模式 → 启用」必须真的装进 RuntimeConfig。

    实机第一次跑就栽在这里：使用者按说明把「合作模式 → 启用」关成 false、只留
    日常任务，程序却照样在主城点了「合作模式入口」去打副本。

    根因是这一层**只被读来做校验、读完就丢了**，装配层于是拿「当队长 or 当队员」
    去代替它——而那是**下一层**的两个开关。两者含义不同：关掉整块与「两个角色
    都不跑」在配置文件里是不同的表达，界面上也是两个不同的开关。
    """

    def test_关掉的整块启用读得出来(self):
        user = _valid_user_payload()
        user["合作模式"]["启用"] = False

        config = _load_user(user)

        self.assertFalse(config.coop_enabled)

    def test_开着的整块启用读得出来(self):
        """显式构造而不是读仓库里那份——「启用」是使用者随时会拨的开关，
        照它写死断言等于每次改配置都要顺带改测试。"""
        user = _valid_user_payload()
        user["合作模式"]["启用"] = True

        config = _load_user(user)

        self.assertTrue(config.coop_enabled)

    def test_整块关掉时角色开关不再代表要跑副本(self):
        """当队员还开着，但整块是关的——这时程序绝不能去打副本。"""
        user = _valid_user_payload()
        user["合作模式"]["启用"] = False
        user["合作模式"]["当队员"] = True

        config = _load_user(user)

        self.assertFalse(config.coop_enabled)
        self.assertTrue(config.play_as_member)


def _claims(user: dict) -> dict:
    return user["日常任务"].setdefault("竞技场与挂机奖励", {})


class 竞技场与挂机奖励设置Tests(unittest.TestCase):
    """顺手领的那两样：竞技币与挂机奖励。共用一个间隔。

    **整节可缺**，与「坐骑技能波次可以整节缺」同一条：设成必填会让升级前写好的
    用户设置直接起不来。但**节里的三项一旦有这一节就必须写全**——半吊子状态
    （只写一半、剩下的悄悄取默认）会让「这项到底怎么设的」需要同时记住默认值
    才拼得出来，与「英雄合成规则」那四项、与矿鼠之家那六项是同一条。
    """

    def test_整节缺了也起得来_两项都当关(self):
        user = _valid_user_payload()
        user["日常任务"].pop("竞技场与挂机奖励", None)

        config = _load_user(user)

        self.assertFalse(config.daily_tasks.claims.arena_coin)
        self.assertFalse(config.daily_tasks.claims.idle_reward)

    def test_两个开关与间隔读得出来(self):
        user = _valid_user_payload()
        _claims(user).update(
            {"自动领取竞技币": True, "自动领取挂机奖励": False, "领取间隔分钟": 240}
        )

        config = _load_user(user)

        self.assertTrue(config.daily_tasks.claims.arena_coin)
        self.assertFalse(config.daily_tasks.claims.idle_reward)
        self.assertEqual(config.daily_tasks.claims.interval_minutes, 240)

    def test_写了这一节就得写全(self):
        user = _valid_user_payload()
        user["日常任务"]["竞技场与挂机奖励"] = {"自动领取竞技币": True}

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("自动领取挂机奖励", str(caught.exception))

    def test_开关不是布尔就报错(self):
        user = _valid_user_payload()
        _claims(user).update(
            {"自动领取竞技币": "是", "自动领取挂机奖励": True, "领取间隔分钟": 120}
        )

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("自动领取竞技币", str(caught.exception))

    def test_间隔必须是正整数(self):
        """0 会让程序每一轮都去领一次，等于把间隔取消掉。"""
        user = _valid_user_payload()
        _claims(user).update(
            {"自动领取竞技币": True, "自动领取挂机奖励": True, "领取间隔分钟": 0}
        )

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("领取间隔分钟", str(caught.exception))

    def test_报错说的是文件里那个中文名(self):
        """看到「缺少 arena_coin」的人得先知道它对应哪一项才找得到地方改。"""
        user = _valid_user_payload()
        user["日常任务"]["竞技场与挂机奖励"] = {}

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        message = str(caught.exception)
        self.assertIn("日常任务 → 竞技场与挂机奖励", message)
        self.assertNotIn("arena", message)


if __name__ == "__main__":
    unittest.main()


class 工会任务设置Tests(unittest.TestCase):
    """与「日常任务」并列的一节（使用者 2026-10-05）。**整节可缺 = 都不做**。"""

    @staticmethod
    def _三项(g):
        return (g.claim_tasks, g.donate, g.bargain)

    def test_整节可缺_等于都不做(self):
        user = _valid_user_payload()
        user.pop("工会任务", None)

        self.assertEqual((False,) * 3, self._三项(_load_user(user).daily_tasks.guild))

    def test_写全了照写的来(self):
        user = _valid_user_payload()
        user["工会任务"] = {"领取任务奖励": True, "每日捐献": False, "美人鱼砍价": True}

        self.assertEqual((True, False, True), self._三项(_load_user(user).daily_tasks.guild))

    def test_写了就得写全(self):
        user = _valid_user_payload()
        user["工会任务"] = {"领取任务奖励": True}

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)
        self.assertIn("每日捐献", str(caught.exception))

    def test_写错类型当场报错(self):
        user = _valid_user_payload()
        user["工会任务"] = {"领取任务奖励": "开", "每日捐献": False, "美人鱼砍价": False}

        with self.assertRaises(ConfigError):
            _load_user(user)

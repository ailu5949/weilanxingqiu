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


def _valid_user_payload() -> dict:
    return json.loads(DEFAULT_USER_CONFIG_PATH.read_text(encoding="utf-8"))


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

        self.assertFalse(config.play_as_captain and config.play_as_member)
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
        user = _valid_user_payload()
        user["合作模式"]["当队长"] = False
        user["合作模式"]["当队员"] = False

        with self.assertRaises(ConfigError) as caught:
            _load_user(user)

        self.assertIn("当队长", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""兑换黄金罗盘的纯逻辑：这一帧买不买、为什么不买。

**这条支线会真的花钱**，所以判定比别处保守得多：任何一个决定安全边界的数读不出来
就不买，而不是「先买了再说」。

一次只买一个：每买一个下一个就涨价，逐个买才能每次都拿**当前真实价格**去核对钻石
下限。一次买 N 个的话，弹框上那个单价对不上总价，下限就形同虚设。
"""
from __future__ import annotations

import unittest

from wechat_helper.config import MineSettings
from wechat_helper.policy.mine_policy import compass_purchase


def _settings(**overrides) -> MineSettings:
    base = dict(
        auto_mine=True,
        check_interval_minutes=30,
        check_every_games=0,
        auto_buy_compass=True,
        daily_buy_quantity=4,
        gem_floor=500,
    )
    base.update(overrides)
    return MineSettings(**base)


def _decide(**overrides):
    kwargs = dict(
        settings=_settings(),
        already_bought=0,
        diamonds=1376,
        unit_price=48,
    )
    kwargs.update(overrides)
    return compass_purchase(**kwargs)


class 正常情况Tests(unittest.TestCase):
    def test_钱够就买(self):
        self.assertTrue(_decide().should_buy)

    def test_理由里带上钻石与价格(self):
        """日志要能自己解释清楚，否则「为什么没买」只能靠猜。"""
        reason = _decide().reason

        self.assertIn("1376", reason)
        self.assertIn("48", reason)


class 开关与配额Tests(unittest.TestCase):
    def test_开关关着不买(self):
        decision = _decide(settings=_settings(auto_buy_compass=False))

        self.assertFalse(decision.should_buy)

    def test_每天兑换个数为0等于不买(self):
        decision = _decide(settings=_settings(daily_buy_quantity=0))

        self.assertFalse(decision.should_buy)

    def test_买满当日配额就停(self):
        decision = _decide(already_bought=4)

        self.assertFalse(decision.should_buy)
        self.assertIn("4", decision.reason)

    def test_差一个时还买(self):
        self.assertTrue(_decide(already_bought=3).should_buy)


class 钻石保留下限是唯一的刹车Tests(unittest.TestCase):
    def test_买完会跌破下限就不买(self):
        """1376 - 48 = 1328，下限 1300 时还买得起；下限 1340 就不该买。"""
        self.assertTrue(_decide(settings=_settings(gem_floor=1300)).should_buy)
        self.assertFalse(_decide(settings=_settings(gem_floor=1340)).should_buy)

    def test_正好等于下限算买得起(self):
        """下限的语义是「不能低于」，等于它不算低于。"""
        decision = _decide(diamonds=1348, settings=_settings(gem_floor=1300))

        self.assertTrue(decision.should_buy)

    def test_钻石读不出来就绝不买(self):
        """读不出钻石 = 那道刹车整个失效，此时买等于无限制花钱。"""
        decision = _decide(diamonds=None)

        self.assertFalse(decision.should_buy)
        self.assertIn("钻石", decision.reason)

    def test_价格读不出来也不买(self):
        """没有价格就没法判断买完会不会跌破下限，同样是刹车失效。"""
        decision = _decide(unit_price=None)

        self.assertFalse(decision.should_buy)
        self.assertIn("价格", decision.reason)

    def test_下限为0时仍然要求读得出钻石(self):
        """0 表示「不留」，不表示「不用看」——读不出仍然是识别出了问题。"""
        decision = _decide(diamonds=None, settings=_settings(gem_floor=0))

        self.assertFalse(decision.should_buy)


if __name__ == "__main__":
    unittest.main()

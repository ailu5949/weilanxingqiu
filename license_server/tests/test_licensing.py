# -*- coding: utf-8 -*-
"""到期日的四条算式。**这是唯一会算错钱的地方**，所以穷举地测。

每条都对应 spec 里一个明确的决定，注释写的是「为什么是这个数」而不是
「这个函数做什么」——数值本身看代码就知道，理由丢了才是灾难。
"""
from __future__ import annotations

import datetime as dt

import pytest

from app import licensing

UTC = dt.timezone.utc
现在 = dt.datetime(2026, 9, 3, 12, 0, tzinfo=UTC)


def test_首次激活从当天起算():
    """spec：卡片以**首次激活日期**当天为起始日，不是购买日、不是发货日。"""
    assert licensing.first_activation(30, 现在) == 现在 + dt.timedelta(days=30)


def test_换机扣一天():
    """spec 2.1：不分新旧机器，只要绑定目标变了就扣 1 天。"""
    到期 = 现在 + dt.timedelta(days=30)
    assert licensing.on_switch(到期) == 到期 - dt.timedelta(days=1)


def test_扣到负数也照扣_由到期判定去处理():
    """扣成过去时刻就是「这张卡没了」，这是对的。

    在这里夹到「不小于现在」是错的：那等于**换机送时长**——剩半天的卡换一次机
    反而回到「现在」。判定过没过期是 `is_expired` 的事，一个函数只做一件事。
    """
    快到期 = 现在 + dt.timedelta(hours=1)
    assert licensing.on_switch(快到期) < 现在


def test_到期当天仍可用_过了那一刻才不可用():
    """spec 前台 2：到期日当天软件仍可用。边界用 `>` 不是 `>=`。"""
    到期 = 现在
    assert licensing.is_expired(到期, 现在 - dt.timedelta(seconds=1)) is False
    assert licensing.is_expired(到期, 现在) is False
    assert licensing.is_expired(到期, 现在 + dt.timedelta(seconds=1)) is True


def test_换卡时旧卡余额自动结转():
    """spec 2.4：`新到期日 = max(旧到期日, 现在) + 新卡天数`。

    公式而不是「先算还剩几天再相加」：后者要处理「剩负几天」「剩零点几天」，
    而这条公式对两者天然正确。
    """
    旧到期 = 现在 + dt.timedelta(days=5)
    assert licensing.exchange_expiry(旧到期, 30, 现在) == 旧到期 + dt.timedelta(days=30)


def test_换卡时已过期的旧卡不结转():
    """`max` 天然处理掉——过期的卡没有余额可转，不能倒扣新卡。"""
    旧到期 = 现在 - dt.timedelta(days=5)
    assert licensing.exchange_expiry(旧到期, 30, 现在) == 现在 + dt.timedelta(days=30)


def test_全部时刻都带时区():
    """裸 datetime 与带时区的一比就抛 TypeError，而那会在**服务器换时区**
    那天才发作——最难查的时机。"""
    结果 = licensing.first_activation(30, 现在)
    assert 结果.tzinfo is not None


class Test裸时刻当场拒绝:
    """上面那条 `test_全部时刻都带时区` **自己什么都验不到**，所以另有这一组。

    `now + timedelta` 恒等地保留 `tzinfo`，于是那条断言对**任何**实现都成立
    ——包括一个把裸 datetime 原样收下的实现。它描述的意图是对的，但它不是
    一道闸。而 Task 4 刚栽过一次假绿（`ORDER BY` 那条），判据一样：
    **这条断言换个实现会不会变红？**

    真正要挡的是「裸时刻混进来」。不挡的话它照样能一路算下去
    （`first_activation` 与 `on_switch` 只做加减法，裸的进、裸的出），
    直到 `is_expired`／`exchange_expiry` 拿它去**比较**才抛 `TypeError:
    can't compare offset-naive and offset-aware datetimes`——那时报错点离
    真正的源头已经隔了一次 HTTP 往返和一次落库，而症状是「换了台服务器就
    崩」。所以在**入口**就拒绝，并且说清是哪个参数。
    """

    裸的 = dt.datetime(2026, 9, 3, 12, 0)

    def test_首次激活拒绝裸时刻(self):
        with pytest.raises(ValueError, match="now"):
            licensing.first_activation(30, self.裸的)

    def test_换机扣天拒绝裸时刻(self):
        with pytest.raises(ValueError, match="expires_at"):
            licensing.on_switch(self.裸的)

    def test_过期判定两个参数都要查(self):
        """两个都要查：只查一个的话，另一个裸着进来仍然是那句难懂的 TypeError。"""
        with pytest.raises(ValueError, match="expires_at"):
            licensing.is_expired(self.裸的, 现在)
        with pytest.raises(ValueError, match="now"):
            licensing.is_expired(现在, self.裸的)

    def test_换卡结转两个参数都要查(self):
        with pytest.raises(ValueError, match="old_expires_at"):
            licensing.exchange_expiry(self.裸的, 30, 现在)
        with pytest.raises(ValueError, match="now"):
            licensing.exchange_expiry(现在, 30, self.裸的)

    def test_报错要说清是哪个参数(self):
        """错误消息里没有参数名的话，四个函数十个参数得挨个试。"""
        with pytest.raises(ValueError) as 记录:
            licensing.is_expired(现在, self.裸的)
        assert "now" in str(记录.value)
        assert "时区" in str(记录.value)


class Test天数本身不合法:
    """天数是**从卡片记录里读出来**的，不是常量——读错一位就是白送几个月。

    `gen_cards.py` 那边按档位写死，但这四个函数是 HTTP 层唯一的算钱入口，
    而 spec 里「换卡」那条允许任意一张新卡进来。0 天与负数都不是合法卡片，
    静静地算下去只会得出一个「已经过期」或者倒退的到期日，而账面上看不出
    任何异常。
    """

    @pytest.mark.parametrize("天数", [0, -1, -365])
    def test_首次激活拒绝非正天数(self, 天数):
        with pytest.raises(ValueError, match="天数"):
            licensing.first_activation(天数, 现在)

    @pytest.mark.parametrize("天数", [0, -1])
    def test_换卡也拒绝非正天数(self, 天数):
        with pytest.raises(ValueError, match="天数"):
            licensing.exchange_expiry(现在, 天数, 现在)

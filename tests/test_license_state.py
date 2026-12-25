# -*- coding: utf-8 -*-
"""授权状态机。**纯逻辑：不联网、不读盘、不看系统时间**，全部输入由参数给。

这样它能被穷举地测，而它恰恰是最容易出错的地方——四个状态、三种输入来源
（缓存、服务器答复、现在几点）交叉。

## 四个状态对应的行为（spec 6.1）

| 状态 | 界面 | F8 |
|---|---|---|
| 未激活 | 停在授权页 | ✗ |
| 有效 | 正常 | ✓ |
| 宽限中 | 正常 + 提示还能用多久 | ✓ |
| 失效 | 授权页，说明原因 | ✗ |

## 一条贯穿的取舍：联不上 ≠ 没授权

网络故障与「服务器说你不行」是两件事，处置完全相反——前者要继续跑（挂机的
前提是人不在电脑前），后者要停手。混成一句话会把排查引向完全错误的方向，
这与项目里「气泡没认出来 / 点了入口没进去不能共用一句话」是同一条。
"""
from __future__ import annotations

import datetime as dt
import unittest

from license_protocol import errors
from wechat_helper.license import state

UTC = dt.timezone.utc
现在 = dt.datetime(2026, 9, 3, 12, 0, tzinfo=UTC)


def _载荷(expires_days=30, issued_hours_ago=0, **kw):
    p = {
        "code": "XLZS-AAAA-BBBB-CCCC",
        "machine_id": "M1",
        "tier": "月卡",
        "expires_at": (现在 + dt.timedelta(days=expires_days)).isoformat(),
        "issued_at": (现在 - dt.timedelta(hours=issued_hours_ago)).isoformat(),
        "policy": {"heartbeat_min": 60, "grace_hours": 24},
    }
    p.update(kw)
    return p


def _缓存(**kw):
    return {"payload": _载荷(**kw), "sig": "s"}


def _总是通过(payload, sig, **_):
    return True


def _总是不过(payload, sig, **_):
    return False


def _判(cached=None, reply=None, now=现在, verifier=_总是通过):
    return state.decide(cached, reply, now, verifier=verifier)


class 未激活Tests(unittest.TestCase):
    def test_没有缓存也没有答复就是未激活(self):
        self.assertIs(_判().status, state.LicenseStatus.未激活)

    def test_未激活时理由要说人话(self):
        self.assertIn("激活", _判().reason)


class 在线Tests(unittest.TestCase):
    def test_服务器答复里载荷已过期也判到期(self):
        """被录下来重放的旧答复，签名照样对——所以到期必须自己再核一遍。"""
        d = _判(reply={"ok": True, "payload": _载荷(expires_days=-1), "sig": "s"})

        self.assertIs(d.status, state.LicenseStatus.失效)
        self.assertEqual(d.error_code, errors.EXPIRED)

    def test_服务器说好就是有效(self):
        d = _判(reply={"ok": True, "payload": _载荷(), "sig": "s"})

        self.assertIs(d.status, state.LicenseStatus.有效)
        self.assertEqual(d.payload["tier"], "月卡")

    def test_服务器说到期就是失效(self):
        d = _判(cached=_缓存(), reply={"ok": False, "error": errors.EXPIRED})

        self.assertIs(d.status, state.LicenseStatus.失效)
        self.assertEqual(d.error_code, errors.EXPIRED)

    def test_服务器说被踢就是失效_且理由要说清是被踢(self):
        """到期和被踢的处置一样（停手），但要做的事完全不同：一个去续费，
        一个去查是谁抢了。共用一句话会把排查引偏。"""
        d = _判(cached=_缓存(), reply={"ok": False, "error": errors.KICKED})

        self.assertIs(d.status, state.LicenseStatus.失效)
        self.assertEqual(d.error_code, errors.KICKED)
        self.assertIn("别的电脑", d.reason)

    def test_服务器说好但签名验不过_当作失效(self):
        """验签是防伪造响应的最后一关，验不过绝不能放行。"""
        d = _判(reply={"ok": True, "payload": _载荷(), "sig": "假的"}, verifier=_总是不过)

        self.assertIs(d.status, state.LicenseStatus.失效)

    def test_服务器回了个没见过的错误码_也要说得出话(self):
        """服务端加了新错误码而客户端还是旧版——这在「发出去的 exe」上是常态。

        理由是空串的话，界面上就是一片空白，而使用者唯一能做的事是截图来问。
        """
        d = _判(cached=_缓存(), reply={"ok": False, "error": "some_new_code"})

        self.assertIs(d.status, state.LicenseStatus.失效)
        self.assertEqual(d.error_code, "some_new_code")
        self.assertIn("some_new_code", d.reason)


class 断网Tests(unittest.TestCase):
    def test_联不上但缓存还新_是宽限中(self):
        d = _判(cached=_缓存(issued_hours_ago=3), reply=None)

        self.assertIs(d.status, state.LicenseStatus.宽限中)

    def test_宽限中要说还剩多久(self):
        """不说的话使用者不知道什么时候会停，只会在停的那一刻莫名其妙。"""
        d = _判(cached=_缓存(issued_hours_ago=3), reply=None)

        self.assertIn("21", d.reason)  # 24 − 3

    def test_联不上且缓存超过宽限_是失效(self):
        d = _判(cached=_缓存(issued_hours_ago=25), reply=None)

        self.assertIs(d.status, state.LicenseStatus.失效)

    def test_联不上时缓存自己也过期了_按到期算不按断网算(self):
        """两个原因同时成立时要报「到期」——那才是使用者要去做的事。"""
        d = _判(cached=_缓存(expires_days=-1, issued_hours_ago=1), reply=None)

        self.assertIs(d.status, state.LicenseStatus.失效)
        self.assertEqual(d.error_code, errors.EXPIRED)

    def test_联不上且缓存签名验不过_是失效(self):
        d = _判(cached=_缓存(issued_hours_ago=1), reply=None, verifier=_总是不过)

        self.assertIs(d.status, state.LicenseStatus.失效)

    def test_宽限时长用服务端下发的值(self):
        """spec 2.3：这两个数由服务端下发，客户端不写死。"""
        缓存 = _缓存(issued_hours_ago=30)
        缓存["payload"]["policy"]["grace_hours"] = 72

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.宽限中)

    def test_下发的宽限被钳到上限(self):
        """服务端配错一个大数会让所有客户端永久离线可用。"""
        缓存 = _缓存(issued_hours_ago=1000)
        缓存["payload"]["policy"]["grace_hours"] = 999999

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.失效)

    def test_下发的宽限被钳到下限(self):
        """配成 0（或负数）会让所有人一断网就立刻停手，而断网是常态。

        上下限是一对，只钉上限的话下限那半改坏了没人知道。
        """
        缓存 = _缓存(issued_hours_ago=0)
        缓存["payload"]["policy"]["grace_hours"] = 0

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.宽限中)

    def test_宽限时长是个乱值时退回默认_不抛(self):
        """缓存被改过、或者服务端配了个字符串。抛异常会让界面打不开。"""
        缓存 = _缓存(issued_hours_ago=3)
        缓存["payload"]["policy"]["grace_hours"] = "很久"

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.宽限中)


class 时钟回拨Tests(unittest.TestCase):
    def test_回拨时拒绝离线放行(self):
        """`now` 比签发时刻还早，说明时钟被调回去了——断网宽限就是靠时间算的。"""
        d = _判(cached=_缓存(issued_hours_ago=0), reply=None, now=现在 - dt.timedelta(days=2))

        self.assertIs(d.status, state.LicenseStatus.失效)
        self.assertIn("时间", d.reason)


class 坏数据Tests(unittest.TestCase):
    def test_载荷缺字段不抛异常(self):
        """缓存文件被改过、或者服务端换了协议版本。抛异常会让界面打不开。"""
        d = _判(cached={"payload": {"code": "X"}, "sig": "s"}, reply=None)

        self.assertIs(d.status, state.LicenseStatus.失效)

    def test_到期时刻不是合法时间格式不抛(self):
        缓存 = _缓存()
        缓存["payload"]["expires_at"] = "明天"

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.失效)

    def test_到期时刻是裸时刻也不抛(self):
        """**最容易漏的一种**：它 `fromisoformat` 得出来，等到 `now > 到期`
        那一句才抛 `can't compare offset-naive and offset-aware datetimes`。
        上面那条「明天」验不到它——那种在解析那一步就挂了。
        """
        缓存 = _缓存()
        缓存["payload"]["expires_at"] = "2026-10-01T00:00:00"

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.失效)

    def test_签发时刻是裸时刻也不抛(self):
        缓存 = _缓存()
        缓存["payload"]["issued_at"] = "2026-09-03T12:00:00"

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.失效)

    def test_时刻是个数字也不抛(self):
        缓存 = _缓存()
        缓存["payload"]["expires_at"] = 1756900000

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.失效)

    def test_policy_整个不是字典也不抛(self):
        缓存 = _缓存(issued_hours_ago=3)
        缓存["payload"]["policy"] = "没有"

        self.assertIs(_判(cached=缓存, reply=None).status, state.LicenseStatus.宽限中)


class 能不能跑Tests(unittest.TestCase):
    """`can_run` 是**除了这个模块之外整个程序唯一会问的那个问题**（F8 门控、
    底栏摘要都读它），所以四个状态一个都不能漏。

    尤其「宽限中能跑」这一条：漏了它，使用者一断网就按不动 F8，而断网正是
    这套宽限机制存在的全部理由。
    """

    def test_有效能跑(self):
        d = _判(reply={"ok": True, "payload": _载荷(), "sig": "s"})
        self.assertTrue(d.can_run)

    def test_宽限中能跑(self):
        d = _判(cached=_缓存(issued_hours_ago=3), reply=None)
        self.assertTrue(d.can_run)

    def test_未激活不能跑(self):
        self.assertFalse(_判().can_run)

    def test_失效不能跑(self):
        d = _判(cached=_缓存(), reply={"ok": False, "error": errors.EXPIRED})
        self.assertFalse(d.can_run)


if __name__ == "__main__":
    unittest.main()

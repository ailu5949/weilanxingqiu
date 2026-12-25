# -*- coding: utf-8 -*-
"""把状态机、缓存、网络三样接起来的那层薄壳，以及 frozen-only 那条纪律。

## 为什么必须 frozen-only

与 `expiry.py` 一字不差：漏掉这半的后果是**某天全套单测因为没网而集体变红**，
而那一天没有任何代码改动，排查会从最近的提交找起——那里什么都没有。

## 缓存什么时候该清

「这份缓存已经永久作废」和「这份缓存还有用」要分开：被踢／被作废／被换卡是
服务端的**明确且不可逆**的动作，留着它等于让这台机器再白跑一整个宽限期；而
到期是正常状态，界面还要靠它显示「你的月卡已于 X 日到期」。

两个暂停原因码（`pause_license_expired` / `pause_license_kicked`）**不在这一
任务里**——`tests/test_pause_reasons.py::test_no_stale_entries` 要求
`PAUSE_REASONS` 里的每一条都真的被某处 `.pause("...")` 调用到，而调用点在心跳
那一任务。提前加进去会让那条穷尽性测试当场变红。（见 ledger Ruling R23）
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from license_protocol import errors
from wechat_helper.license import gate, state
from wechat_helper.license.fingerprint import Fingerprint
from wechat_helper.license.store import LicenseStore

UTC = dt.timezone.utc
现在 = dt.datetime(2026, 9, 3, 12, 0, tzinfo=UTC)
指纹 = Fingerprint(board="B", disk="D", guid="G", mac_list=("AA",))
卡密 = "XLZS-AAAA-BBBB-CCCC"


class _假客户端:
    def __init__(self, 答复=None):
        self.答复 = 答复
        self.调用 = []

    def activate(self, code, fp, mac_list, app_version):
        self.调用.append(("activate", code))
        return self.答复

    def check(self, code, machine_id, fp, mac_list, app_version, purpose):
        self.调用.append(("check", purpose))
        return self.答复


def _成功答复(days=30, issued_hours_ago=0):
    return {
        "ok": True,
        "payload": {
            "code": 卡密, "machine_id": "M1", "tier": "月卡",
            "expires_at": (现在 + dt.timedelta(days=days)).isoformat(),
            "issued_at": (现在 - dt.timedelta(hours=issued_hours_ago)).isoformat(),
            "policy": {"heartbeat_min": 60, "grace_hours": 24},
        },
        "sig": "s",
    }


def _门(答复=None, 缓存路径=None, now=现在, fp=指纹):
    return gate.LicenseGate(
        client=_假客户端(答复),
        store=LicenseStore(缓存路径),
        fingerprint=fp,
        app_version="1.4.0",
        clock=lambda: now,
        verifier=lambda p, s, **k: True,
    )


class _带缓存目录(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.路径 = Path(self.tmp.name) / "授权.json"


class 时钟回拨Tests(_带缓存目录):
    def test_断网时把系统时间调回去不能续宽限(self):
        _门(_成功答复(), self.路径).activate(卡密)  # 水位 = 现在
        回拨 = 现在 - dt.timedelta(hours=2)

        d = _门(None, self.路径, now=回拨).refresh("open")

        self.assertIs(d.status, state.LicenseStatus.失效)

    def test_断网且时间正常仍在宽限内放行(self):
        _门(_成功答复(), self.路径).activate(卡密)

        d = _门(None, self.路径, now=现在 + dt.timedelta(hours=1)).refresh("open")

        self.assertIs(d.status, state.LicenseStatus.宽限中)


class 激活Tests(_带缓存目录):
    def test_激活成功会写缓存(self):
        """不写的话下次打开又要重输卡密，而挂机的人可能几周不碰它。"""
        d = _门(_成功答复(), self.路径).activate(卡密)

        self.assertIs(d.status, state.LicenseStatus.有效)
        self.assertIsNotNone(LicenseStore(self.路径).load())

    def test_激活失败不写缓存(self):
        """写进去的话，下次断网启动会拿一份失败的答复当成有效授权。"""
        _门({"ok": False, "error": errors.CODE_NOT_FOUND}, self.路径).activate("X")

        self.assertIsNone(LicenseStore(self.路径).load())

    def test_联不上时激活不写缓存(self):
        """`None` 与「服务器拒绝」是两条不同的路，两条都不能写缓存。"""
        _门(None, self.路径).activate(卡密)

        self.assertIsNone(LicenseStore(self.路径).load())

    def test_指纹不够两项时不发请求(self):
        """服务器一定会拒，白跑一趟；而且本地就能给出准确的提示。"""
        弱 = _门(_成功答复(), self.路径, fp=Fingerprint(board="B", disk=None, guid=None))

        d = 弱.activate(卡密)

        self.assertIs(d.status, state.LicenseStatus.失效)
        self.assertEqual(d.error_code, errors.FINGERPRINT_TOO_WEAK)
        self.assertEqual(弱._client.调用, [])


class 刷新Tests(_带缓存目录):
    def test_没缓存也没网就是未激活(self):
        d = _门(None, self.路径).refresh("open")

        self.assertIs(d.status, state.LicenseStatus.未激活)

    def test_没缓存时压根不发请求(self):
        """没有 code／machine_id 可发，发出去也只会被判成 code_not_found。"""
        门 = _门(_成功答复(), self.路径)

        门.refresh("open")

        self.assertEqual(门._client.调用, [])

    def test_到期时保留缓存(self):
        """到期是正常状态，界面还要靠它显示「你的月卡已于 X 日到期」。"""
        门 = _门(_成功答复(), self.路径)
        门.activate(卡密)
        门._client.答复 = {"ok": False, "error": errors.EXPIRED}

        门.refresh("open")

        self.assertIsNotNone(LicenseStore(self.路径).load())

    def test_刷新会把_purpose_传下去(self):
        门 = _门(_成功答复(), self.路径)
        门.activate(卡密)

        门.refresh("start")

        self.assertIn(("check", "start"), 门._client.调用)

    def test_刷新成功会把缓存更新掉(self):
        """不更新的话，`issued_at` 永远停在第一次激活那一刻，
        **断网宽限从激活当天起算**——挂机跑上一个月之后，一断网立刻就失效。
        """
        门 = _门(_成功答复(issued_hours_ago=100), self.路径)
        门.activate(卡密)
        门._client.答复 = _成功答复(issued_hours_ago=0)

        门.refresh("heartbeat")

        新签发 = LicenseStore(self.路径).load()["payload"]["issued_at"]
        self.assertEqual(新签发, 现在.isoformat())


class 什么时候清缓存Tests(_带缓存目录):
    """**三种「永久作废」要清，「到期」不清。**

    不清的后果是同一条：下次断网启动会拿作废前那份缓存继续跑满整个宽限期，
    而那正是这三种状态各自要防的事——被别人抢了、卖家作废了、已经换成新卡了。
    到期不同：它是正常状态，而且续费走的是换卡，界面还要靠缓存说清「哪张卡、
    什么时候到的期」。
    """

    def _踢一下(self, 错误码):
        门 = _门(_成功答复(), self.路径)
        门.activate(卡密)
        门._client.答复 = {"ok": False, "error": 错误码}

        d = 门.refresh("heartbeat")

        self.assertEqual(d.error_code, 错误码)
        return LicenseStore(self.路径).load()

    def test_被踢时清掉缓存(self):
        self.assertIsNone(self._踢一下(errors.KICKED))

    def test_被作废时清掉缓存(self):
        """作废是卖家的明确动作（退款、滥用），与被踢是同一类。"""
        self.assertIsNone(self._踢一下(errors.CODE_REVOKED))

    def test_已换成新卡时清掉缓存(self):
        """旧卡的绑定已经失去意义，留着只会让旧机器多跑一个宽限期。"""
        self.assertIsNone(self._踢一下(errors.CODE_EXCHANGED))

    def test_到期不清(self):
        self.assertIsNotNone(self._踢一下(errors.EXPIRED))

    def test_没找到这张卡时不清(self):
        """**这一条与上面三条刻意相反。** `code_not_found` 多半是服务端出了
        状况（还原了旧库、连错了库），不是使用者做错了什么；那种时候把人家
        本地唯一的凭据删掉，等于让一次服务端事故变成一堆「要重新激活」的售后。
        """
        self.assertIsNotNone(self._踢一下(errors.CODE_NOT_FOUND))


class Frozen门Tests(unittest.TestCase):
    def test_源码模式下门是关的(self):
        """这条守的是「全套单测不需要网络」——它一旦坏掉，某天测试会集体变红，
        而那一天没有任何代码改动能解释。"""
        self.assertFalse(gate.enabled())

    def test_enabled_只看_is_frozen(self):
        import inspect

        self.assertIn("is_frozen", inspect.getsource(gate.enabled))


if __name__ == "__main__":
    unittest.main()

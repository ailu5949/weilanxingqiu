# -*- coding: utf-8 -*-
"""机器指纹：三项分开取，取不到如实报 `None`。

## 为什么不用 MAC 参与判定

这个产品的使用者正是会装雷电模拟器的人，而模拟器会装虚拟网卡——MAC 列表当场
就变。而换机策略是「每次切换扣 1 天」，那就成了「装个模拟器扣客户一天」。
MAC 仍然采集，但只上报给客服看，绝不参与判定。

## 为什么取不到必须报 None，不能编一个值

编出来的常量会让**不同机器撞成同一台**——客户 A 的卡会被客户 B 的机器当成
自己的，那是「一码多机」的反面，比认不出严重得多。这与项目里「读出一个确定的
错数，比读不出来危险得多」是同一条。

## 为什么依赖要能注入

三项都靠 WMI 与注册表，在 CI、在 Linux、在没装 WMI 的精简系统上都取不到。
测试必须能脱开真机跑。
"""
from __future__ import annotations

import unittest

from wechat_helper.license import fingerprint


def _读取器(board=None, disk=None, guid=None, mac=()):
    return {
        "board": lambda: board,
        "disk": lambda: disk,
        "guid": lambda: guid,
        "mac": lambda: mac,
    }


class 采集Tests(unittest.TestCase):
    def test_三项都取到(self):
        fp = fingerprint.collect(_读取器(board="B", disk="D", guid="G"))

        self.assertEqual(fp.usable_count(), 3)

    def test_取不到的报_None_不编值(self):
        fp = fingerprint.collect(_读取器(board="B", disk=None, guid="G"))

        self.assertIsNone(fp.disk)
        self.assertEqual(fp.usable_count(), 2)

    def test_读取器抛异常也当成取不到(self):
        """WMI 在某些精简系统上直接抛。抛出去会让激活页整个崩掉。"""
        def 会抛():
            raise OSError("WMI 没起来")

        fp = fingerprint.collect({**_读取器(board="B"), "disk": 会抛})

        self.assertIsNone(fp.disk)

    def test_全_0_的主板_UUID_当成取不到(self):
        """厂商没填时 WMI 返回全 0 或全 F。那是个常量，会让所有这类机器撞成一台。"""
        fp = fingerprint.collect(_读取器(board="00000000-0000-0000-0000-000000000000"))

        self.assertIsNone(fp.board)

    def test_空白字符串当成取不到(self):
        fp = fingerprint.collect(_读取器(board="   "))

        self.assertIsNone(fp.board)


class 哈希Tests(unittest.TestCase):
    def test_上报的是哈希不是原值(self):
        """硬件标识是个人信息，没必要让服务器持有原文。"""
        fp = fingerprint.collect(_读取器(board="ABC-123", disk="D", guid="G"))

        载荷 = fp.as_payload()
        self.assertNotEqual(载荷["board"], "ABC-123")
        self.assertEqual(len(载荷["board"]), 64)  # sha256 的十六进制

    def test_同一个值哈希一致_大小写与空白不影响(self):
        """WMI 在不同 Windows 版本上返回的大小写不一致，实测见过两种。"""
        甲 = fingerprint.collect(_读取器(board=" abc-123 ")).as_payload()["board"]
        乙 = fingerprint.collect(_读取器(board="ABC-123")).as_payload()["board"]

        self.assertEqual(甲, 乙)

    def test_取不到的那项在载荷里是_None(self):
        载荷 = fingerprint.collect(_读取器(board="B")).as_payload()

        self.assertIsNone(载荷["disk"])


class MAC只作展示Tests(unittest.TestCase):
    def test_mac_不进签名载荷(self):
        """进了载荷就等于参与判定，而装个模拟器它就变了。"""
        fp = fingerprint.collect(_读取器(board="B", mac=("AA-BB",)))

        self.assertNotIn("mac", fp.as_payload())
        self.assertEqual(fp.mac_list, ("AA-BB",))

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

import json
import unittest
from unittest import mock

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


def _假进程(returncode=0, stdout=""):
    """伪造 `subprocess.run` 的返回对象，只有下游会读的两个属性。"""
    进程 = mock.Mock()
    进程.returncode = returncode
    进程.stdout = stdout
    return 进程


class WMI边界层Tests(unittest.TestCase):
    """`_query_wmi()`／`_default_readers()` 是本模块风险最高的一段
    （外部进程 + JSON 解析 + 形状归一），而上面全部测试都在注入假 `readers`，
    一条都没有真正走过这一层。这里用 `mock.patch("subprocess.run")` 假造
    PowerShell 的输出，把「PowerShell 在某台客户机上出岔子」这几种已知会
    发生的场景钉住——它们正是「两项一起取不到 → usable_count()=1 →
    拒绝激活 → 单元测试却全绿」这个灾难与现实之间唯一的防线。
    """

    def setUp(self):
        # `_read_guid()` 直接读真实注册表，与这里要测的 PowerShell 边界无关；
        # 不隔离掉的话，这组用例的断言会被本机真实的 MachineGuid 污染，
        # 也会让「三项都是 None」这句断言在真机上失真。
        patcher = mock.patch(
            "wechat_helper.license.fingerprint._read_guid", return_value=None
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    @mock.patch("subprocess.run")
    def test_单网卡时PowerShell把数组坍缩成裸字符串不能被拆成单字符(self, mock_run):
        """PowerShell 的 `ConvertTo-Json` 在数组只有一个元素时会把它坍缩成
        裸字符串，这是 PowerShell 自身的行为、不受我们控制。`_default_readers`
        里 `isinstance(..., str)` 那一支就是专门接住它的；这条分支若被删掉
        或写反，`tuple("AA-BB-CC-DD-EE-FF")` 会把整条 MAC 按字符拆成 17 个
        单字母元组——而 MAC 恰恰是留给客服排查的唯一线索，拆碎之后就什么
        都看不出来了。真机上 10 张网卡走的是多网卡分支，这一支此前从未
        被真正执行过。"""
        mock_run.return_value = _假进程(
            0, json.dumps({"board": "B", "disk": "D", "mac": "AA-BB-CC-DD-EE-FF"})
        )

        fp = fingerprint.collect()

        self.assertEqual(fp.mac_list, ("AA-BB-CC-DD-EE-FF",))

    @mock.patch("subprocess.run")
    def test_多网卡时数组原样保留(self, mock_run):
        """与单网卡那条对照：多张网卡时 PowerShell 给的本来就是数组，
        这是真机上（10 张网卡）实际走的分支。两条测试放在一起，才能
        确认 `isinstance` 判断是『专门接住坍缩』而不是碰巧把多网卡也
        处理对了。"""
        mock_run.return_value = _假进程(
            0, json.dumps({"board": "B", "disk": "D", "mac": ["AA-AA", "BB-BB"]})
        )

        fp = fingerprint.collect()

        self.assertEqual(fp.mac_list, ("AA-AA", "BB-BB"))

    @mock.patch("subprocess.run")
    def test_stdout不是JSON时三项都取不到而不抛(self, mock_run):
        """使用者的 PowerShell profile 可能自己打印一行欢迎语，把 stdout
        污染成不是纯 JSON——这是我们控制不了的环境噪声，不是我们的 bug。
        `_query_wmi()` 必须把这种情况安静地退化成『取不到』，而不是让
        `json.loads` 抛出的异常一路传到激活流程里把界面崩掉。"""
        mock_run.return_value = _假进程(0, "不是 JSON 的一行输出")

        fp = fingerprint.collect()

        self.assertIsNone(fp.board)
        self.assertIsNone(fp.disk)
        self.assertEqual(fp.mac_list, ())

    @mock.patch("subprocess.run")
    def test_返回码非0时三项都取不到而不抛(self, mock_run):
        """执行策略被组策略拦掉、脚本本身报错等情况会让返回码非 0，
        这时 stdout 里即便碰巧是合法 JSON 也不可信，必须整段丢弃，
        不能尝试硬解析后当真——那样等于用一份不完整或过期的数据去做
        『这台机器是谁』的判断。"""
        mock_run.return_value = _假进程(1, json.dumps({"board": "B", "disk": "D"}))

        fp = fingerprint.collect()

        self.assertIsNone(fp.board)
        self.assertIsNone(fp.disk)

    @mock.patch("subprocess.run", side_effect=FileNotFoundError("系统上没有 powershell.exe"))
    def test_subprocess本身抛异常时三项都取不到而不抛(self, mock_run):
        """精简系统上可能连 `powershell.exe` 都没有，`subprocess.run` 会
        直接抛 `FileNotFoundError`。模块注释里写着『PowerShell 起不来，
        指纹取不到』这句话，但此前只是写在注释里、从没被真正验证过；
        这条测试才是那句注释的证据。"""
        fp = fingerprint.collect()

        self.assertIsNone(fp.board)
        self.assertIsNone(fp.disk)


class 注册表读取Tests(unittest.TestCase):
    def test_MachineGuid键不存在时返回None而不抛(self):
        """`_read_guid()` 直接读真实注册表，完全绕开了 `readers` 注入这条路，
        所以主测试组一条都没有覆盖到它。极端精简的系统、或重装系统中途
        被打断时这个键可能不存在；读不到必须是 `None`，不能让 `OSError`
        一路抛穿到激活页把界面崩掉——这与『读取器抛异常也当成取不到』
        是同一条纪律，只是这次要验证的是真实调用 `winreg` 那一层。"""
        try:
            import winreg
        except ImportError:
            self.skipTest("非 Windows 环境没有 winreg 模块")

        with mock.patch.object(
            winreg, "OpenKey", side_effect=FileNotFoundError("注册表键不存在")
        ):
            self.assertIsNone(fingerprint._read_guid())

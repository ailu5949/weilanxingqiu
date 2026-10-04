# -*- coding: utf-8 -*-
"""发行前自检：占位值没换掉的包，不许启动。

## 它挡的是什么

授权要能用，发版前必须换掉两个占位值：公钥与服务器地址。忘了任何一个，
**包照样打得出来、界面照样打得开**，出错要到客户输入卡密那一刻才发生：

- 公钥没换 → 服务端签什么都验不过 → 每个人都看到「服务器返回的授权签名不对
  ——可能是网络被劫持」，而那句话把人引去查自己的网络；
- 地址没换 → 连不上 → 每个人都是「未激活」并报网络错误，同样引向网络。

两种都是「发出去之后才发现，而且提示把排查引向完全错误的方向」。

## 为什么不做成「不许是占位值」的普通测试

那种测试跑在源码模式，而那时占位值本来就该在——仓库里不放真公钥，更不放私钥。
它会在开发期一直红，然后被加进豁免名单，那就等于没有。真正管用的位置是打包版
的入口，与有效期那道闸同一处、同一条理由。
"""
from __future__ import annotations

import unittest
from unittest import mock

from wechat_helper.license import gate, shipcheck, verify


class 源码模式Tests(unittest.TestCase):
    """**这个文件里最要紧的一条。**

    漏掉 `is_frozen()` 那半的后果是全套单测集体变红，而那一天没有任何代码改动
    ——排查会从最近的提交找起，那里什么都没有。与 `expiry.py` 一字不差。
    """

    def test_源码模式下永远不拦(self):
        self.assertFalse(shipcheck.not_configured())

    def test_源码模式下就算占位值全在也不拦(self):
        """**两个占位值都由这条测试自己拨进去**，不读仓库现在放的是什么：服务器地址
        2026-10-04 已经换成真域名，这一条若还靠仓库里恰好是占位值，就会因为「碰巧
        已经换过了」而失去意义。"""
        with mock.patch.object(verify, "PUBLIC_KEY_B64", shipcheck.占位公钥),                 mock.patch.object(gate, "SERVER_URL", shipcheck.占位地址):
            self.assertFalse(shipcheck.not_configured())


class 正式公钥Tests(unittest.TestCase):
    def test_内置的是正式部署那一把(self):
        """2026-10-04 部署 license.schome.vip 时用 `gen_keys.py` 生成的那一对的公钥。
        服务器 `.env` 里的私钥与它必须是同一对，否则每个客户都是「授权签名不对」。
        换服务器、重新生成密钥时，这里与已经发出去的客户端**一起**作废，要重新打包。"""
        self.assertEqual("5gFF+AEFqGjk05JOZEQxKcfSp2N0b3Ti6VGl9wqpVK4=", verify.PUBLIC_KEY_B64)
        self.assertIsNotNone(verify.load_builtin_public_key())


class 服务器地址Tests(unittest.TestCase):
    def test_所有客户端包都连这一台(self):
        """使用者 2026-10-04 定的：后续所有客户端打包，服务器地址默认就是它。
        **端口不能漏**——那台服务器的 443 被 xray 占着、8443 被 x-ui 占着，授权服务在
        9443；漏了端口客户端会去连 443，撞上代理，表现是「所有人都联不上」。"""
        self.assertEqual("https://license.schome.vip:9443", gate.SERVER_URL)


def _拨回占位值(case: unittest.TestCase) -> None:
    """两个值都由测试自己拨成占位值，不读仓库现在放的是什么。

    服务器地址 2026-10-04 已换成真域名（`gate.SERVER_URL`），公钥迟早也会换。这几组测的
    是「占位值在时怎么拦、怎么提示」，输入要写在测试里——挂在仓库当前值上的话，一换
    真值就整组变红，而那既不是回归也不是配置错误（CLAUDE.md「测试不许挂在使用者的
    配置选择上」）。
    """
    for 补丁 in (
        mock.patch.object(verify, "PUBLIC_KEY_B64", shipcheck.占位公钥),
        mock.patch.object(gate, "SERVER_URL", shipcheck.占位地址),
    ):
        补丁.start()
        case.addCleanup(补丁.stop)


class 打包版Tests(unittest.TestCase):
    def setUp(self):
        _拨回占位值(self)
        补丁 = mock.patch.object(shipcheck, "is_frozen", return_value=True)
        补丁.start()
        self.addCleanup(补丁.stop)

    def test_占位值全在时拦下(self):
        self.assertTrue(shipcheck.not_configured())

    def test_两处都换掉才放行(self):
        with mock.patch.object(verify, "PUBLIC_KEY_B64", "换过了"), \
                mock.patch.object(gate, "SERVER_URL", "https://真的域名"):
            self.assertFalse(shipcheck.not_configured())

    def test_只换公钥还是拦(self):
        with mock.patch.object(verify, "PUBLIC_KEY_B64", "换过了"):
            self.assertTrue(shipcheck.not_configured())

    def test_只换地址还是拦(self):
        with mock.patch.object(gate, "SERVER_URL", "https://真的域名"):
            self.assertTrue(shipcheck.not_configured())


class 提示Tests(unittest.TestCase):
    def setUp(self):
        _拨回占位值(self)

    def test_把每一处都列出来_不是碰上的第一处(self):
        """只说第一处的话，人改完再打一次包又被第二处拦住，而两次提示长得一样。"""
        文本 = shipcheck.message()

        self.assertIn("PUBLIC_KEY_B64", 文本)
        self.assertIn("SERVER_URL", 文本)

    def test_点名文件路径_不只说个名字(self):
        """收到这句话的人要去改文件，而这个仓库里同名的东西不止一处。"""
        self.assertIn("wechat_helper/license/verify.py", shipcheck.message())
        self.assertIn("wechat_helper/license/gate.py", shipcheck.message())

    def test_提醒要带_clean_重新打包(self):
        """PyInstaller 会缓存分析结果，不 clean 打出来的仍是旧的那份，
        而那时源码看着完全正确——本项目实测栽过一次（2026-08-24）。"""
        self.assertIn("--clean", shipcheck.message())

    def test_都配好时列表是空的(self):
        with mock.patch.object(verify, "PUBLIC_KEY_B64", "换过了"), \
                mock.patch.object(gate, "SERVER_URL", "https://真的域名"):
            self.assertEqual(shipcheck.missing_pieces(), [])


class 退出码Tests(unittest.TestCase):
    def test_命令行支路返回非零(self):
        """返回 0 的话，调用方（脚本、CI）会以为一切正常。"""
        with mock.patch("builtins.print"):
            self.assertNotEqual(shipcheck.notify_console(), 0)

    def test_弹框炸了也不放行(self):
        """Qt 起不来只说明 Qt 有问题，不说明这个包配好了。"""
        with mock.patch("builtins.print"), \
                mock.patch("wechat_helper.ui.expiry_notice.show_plain_box",
                           side_effect=RuntimeError("没有桌面")):
            self.assertNotEqual(shipcheck.notify_gui(), 0)


class 打包入口Tests(unittest.TestCase):
    """闸接在 `打包/启动.py` 上——这是打包版专属入口，源码模式物理上不经过它。

    与有效期那组一样：只证明「那个文件里有这道闸」，证明不了「打出来的 exe 真的
    经过那个文件」——后者由 `test_expiry.py::打包脚本Tests` 钉着 spec 的
    `Analysis()` 指向。
    """

    def test_启动脚本里查了这道闸(self):
        from pathlib import Path

        源 = (Path(__file__).resolve().parents[1] / "打包" / "启动.py").read_text(
            encoding="utf-8"
        )

        self.assertIn("shipcheck", 源)
        self.assertIn("not_configured", 源)

    def test_排在有效期之后(self):
        """两道闸都拦下时先说哪一句无所谓，但顺序要是定的：有效期是对**使用者**
        的承诺，占位值是对**自己**的提醒，先说前者更合乎那一刻的场景。"""
        from pathlib import Path

        源 = (Path(__file__).resolve().parents[1] / "打包" / "启动.py").read_text(
            encoding="utf-8"
        )

        self.assertLess(源.index("expiry.is_expired"), 源.index("not_configured"))


class 发行说明Tests(unittest.TestCase):
    """两节新内容：怎么激活、采集了什么信息。

    **后一节是《个人信息保护法》的告知义务**（spec 8.5），不是可选的润色。
    前一节挡的是售后：「一张卡为什么只能一台电脑用」「换电脑为什么少了一天」
    这两个问题不写清楚，每卖一张卡就要答一次。
    """

    def setUp(self):
        from pathlib import Path

        self.文本 = (
            Path(__file__).resolve().parents[1] / "打包" / "发行说明.md"
        ).read_text(encoding="utf-8")

    def test_写了怎么激活(self):
        self.assertIn("## 怎么激活", self.文本)

    def test_说清换电脑扣一天(self):
        """不说的话，买家看到时长少了会以为程序有 bug 或者卖家做了手脚。"""
        self.assertIn("扣 1 天", self.文本)

    def test_说清重装系统不算换机(self):
        """这是最容易被误解的一条——不说清，每个重装过系统的人都会来问。"""
        self.assertIn("重装系统", self.文本)

    def test_说清断网还能跑(self):
        self.assertIn("断网", self.文本)

    def test_写了采集哪些信息(self):
        self.assertIn("采集", self.文本)

    def test_逐项列出发了什么(self):
        for 项 in ("硬件标识", "MAC", "IP"):
            with self.subTest(项=项):
                self.assertIn(项, self.文本)

    def test_说明硬件标识存的是哈希不是原值(self):
        """这是这一节里最能让人放心的一句，也是事实——不写等于白做了这个设计。"""
        self.assertIn("哈希", self.文本)

    def test_说清不采集什么(self):
        """只说「采集了 A B C」的人，读者会自己脑补 D E F。"""
        self.assertIn("不采集", self.文本)


if __name__ == "__main__":
    unittest.main()

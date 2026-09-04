# -*- coding: utf-8 -*-
"""本地授权缓存，以及时钟回拨检测。

## 缓存放哪、丢了会怎样

放 exe 旁边、**不在 `config/` 里**：升级时使用者只复制 `config`，而授权绑机器，
跟着走反而制造困惑。丢了也无所谓——权威在服务器，联网就能恢复。

## 为什么要防时钟回拨

断网宽限判的是「距上次成功校验 ≤ 24 小时」，而「现在几点」来自本机时钟。
把系统时间往回调，缓存就永远显得很新，宽限期变成无限。

存一个「见过的最晚时刻」，本机时钟比它还早就判定被回拨、拒绝离线放行。
**改缓存文件能绕过去，这是明说的取舍**（spec 8.4）——客户端在使用者手里，
任何本地判定最终都能被改，这里做的是抬高门槛。

## 坏文件必须当成「没有缓存」，绝不抛

磁盘写到一半断电、杀软隔离一半、使用者好奇打开编辑过——都会得到一个坏文件。
抛异常会让程序连激活页都打不开，而那时使用者连「重新激活」这条路都走不了。
"""
from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wechat_helper.license.store import LicenseStore

UTC = dt.timezone.utc
现在 = dt.datetime(2026, 9, 3, 12, 0, tzinfo=UTC)


class 读写Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.路径 = Path(self.tmp.name) / "授权.json"

    def test_没有文件时返回_None(self):
        self.assertIsNone(LicenseStore(self.路径).load())

    def test_存了能读回来(self):
        s = LicenseStore(self.路径)
        s.save({"code": "X", "expires_at": "2026-10-01T00:00:00+00:00"}, "sig", 现在)

        读回 = LicenseStore(self.路径).load()
        self.assertEqual(读回["payload"]["code"], "X")
        self.assertEqual(读回["sig"], "sig")

    def test_坏文件当成没有缓存_不抛(self):
        self.路径.write_text("这不是 JSON{{{", encoding="utf-8")

        self.assertIsNone(LicenseStore(self.路径).load())

    def test_缺字段的文件也当成没有缓存(self):
        self.路径.write_text(json.dumps({"payload": {}}), encoding="utf-8")

        self.assertIsNone(LicenseStore(self.路径).load())

    def test_clear_之后读不到(self):
        s = LicenseStore(self.路径)
        s.save({"code": "X"}, "sig", 现在)
        s.clear()

        self.assertIsNone(s.load())

    def test_clear_对不存在的文件不抛(self):
        LicenseStore(self.路径).clear()

    def test_没有签名的缓存也当成没有缓存(self):
        """没有 `sig` 的缓存**验不了**，下游会拿着 `None` 去验签。

        这条与 `test_缺字段的文件也当成没有缓存` 不是一回事：那条写的是空 payload，
        被后面那道「payload 里得有 code」挡下了，于是**前面那道闸有没有都一样**
        ——实测把它删掉那条照样绿。少一条独立的负例，一道闸就白站着。
        """
        self.路径.write_text(json.dumps({"payload": {"code": "X"}}), encoding="utf-8")

        self.assertIsNone(LicenseStore(self.路径).load())

    def test_文件里是个数组也当成没有缓存(self):
        """合法 JSON 但不是对象。没有这道闸的话 `data.get` 直接 AttributeError
        ——而这个模块的全部承诺就是「坏文件绝不抛」。"""
        self.路径.write_text("[1, 2, 3]", encoding="utf-8")

        self.assertIsNone(LicenseStore(self.路径).load())

    def test_写到一半失败不毁掉已有的好缓存(self):
        """**先写 `.tmp` 再 `replace` 的全部意义就在这一条。**

        直接往目标文件写的话，`write_text` 会先把它截断再写；写到一半失败
        （磁盘满、杀软插手、断电）就只剩一个空文件——**旧的好缓存被这次失败的
        保存毁掉了**，而使用者下次打开软件看到的是「未激活」。

        下面那条 `test_写完不留下临时文件` 验不到这件事：直接覆盖同样不留 `.tmp`，
        实测把 tmp 那两句换成直接写，它照样绿。
        """
        s = LicenseStore(self.路径)
        s.save({"code": "好的"}, "sig", 现在)
        真写 = Path.write_text

        def 截断了再失败(self, *a, **k):
            真写(self, "", encoding="utf-8")     # 模拟「先清空、还没写完就断了」
            raise OSError("磁盘满了")

        with mock.patch.object(Path, "write_text", 截断了再失败):
            s.save({"code": "新的"}, "sig", 现在 + dt.timedelta(hours=1))

        读回 = s.load()
        self.assertIsNotNone(读回, "上一次的好缓存被这次失败的保存毁掉了")
        self.assertEqual(读回["payload"]["code"], "好的")

    def test_写完不留下临时文件(self):
        """留下一堆 `.tmp` 说明 `replace` 那一步没走完。

        **这条只管「不留垃圾」，不验原子性**——原子性由上面那条管。
        """
        s = LicenseStore(self.路径)
        s.save({"code": "X"}, "sig", 现在)

        剩下 = [p.name for p in self.路径.parent.iterdir()]
        self.assertEqual(剩下, ["授权.json"], f"目录里还剩别的：{剩下}")

    def test_写不进去也不抛(self):
        """磁盘满、杀软锁文件、目录只读——**写不进去只是这次没缓存上**，
        绝不能让程序起不来。这里拿「路径本身是个目录」来制造写失败。
        """
        目录 = Path(self.tmp.name) / "偏偏是个目录"
        目录.mkdir()

        LicenseStore(目录).save({"code": "X"}, "sig", 现在)   # 不抛就算过


class 时钟回拨Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.路径 = Path(self.tmp.name) / "授权.json"
        self.store = LicenseStore(self.路径)

    def test_时间正常前进不算回拨(self):
        self.store.save({"code": "X"}, "sig", 现在)

        self.assertFalse(self.store.clock_rolled_back(现在 + dt.timedelta(hours=1)))

    def test_时间倒退算回拨(self):
        self.store.save({"code": "X"}, "sig", 现在)

        self.assertTrue(self.store.clock_rolled_back(现在 - dt.timedelta(days=1)))

    def test_几秒的倒退不算_那是校时(self):
        """NTP 校时经常把时钟往回拨几秒。按秒判会天天误报。"""
        self.store.save({"code": "X"}, "sig", 现在)

        self.assertFalse(self.store.clock_rolled_back(现在 - dt.timedelta(seconds=30)))

    def test_没有缓存时不算回拨(self):
        """第一次运行没有任何参照，判成回拨会让人永远激活不了。"""
        self.assertFalse(self.store.clock_rolled_back(现在))

    def test_见过的最晚时刻只升不降(self):
        """存一个更早的时刻不能把水位拉低——否则先调早再存一次就绕过去了。"""
        self.store.save({"code": "X"}, "sig", 现在)
        self.store.save({"code": "X"}, "sig", 现在 - dt.timedelta(days=5))

        self.assertTrue(self.store.clock_rolled_back(现在 - dt.timedelta(days=1)))


class 水位读不出来时Tests(unittest.TestCase):
    """**这一组测的全是「文件被人改过」**，而那正是回拨检测唯一会遇到的场合。

    `dt.datetime.fromisoformat` 有两种失败方式，而计划里只接住了一种：
    字符串不合法抛 `ValueError`，而**根本不是字符串**（数字、`null`、列表）
    抛 `TypeError`。只接 `ValueError` 的话，把 `high_water` 改成一个数字就能让
    程序当场崩在启动路径上——比「绕过检测」严重得多，而改这个文件的人本来就是
    想绕过它。

    还有第三种：合法但**裸**的时刻（没有时区）。它 parse 得出来，然后在
    `now < 水位 - 容差` 那一步抛 `TypeError: can't compare offset-naive and
    offset-aware datetimes`——与 Task 5 里那条一模一样，只是发作点在这儿。

    三种一律当成「没有水位」（返回 False，即不算回拨）。这个方向是有意选的：
    判成回拨会让人**永远激活不了**，而放过一次的代价只是这一台机器的宽限被
    多给了一轮——而缓存文件本来就能整个删掉。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.路径 = Path(self.tmp.name) / "授权.json"
        self.store = LicenseStore(self.路径)

    def _写(self, 水位):
        self.路径.write_text(
            json.dumps({"payload": {"code": "X"}, "sig": "s", "high_water": 水位}),
            encoding="utf-8",
        )

    def test_水位是数字不抛(self):
        self._写(1756900000)

        self.assertFalse(self.store.clock_rolled_back(现在 - dt.timedelta(days=9)))

    def test_水位是_null_不抛(self):
        self._写(None)

        self.assertFalse(self.store.clock_rolled_back(现在 - dt.timedelta(days=9)))

    def test_水位是乱字符串不抛(self):
        self._写("昨天下午")

        self.assertFalse(self.store.clock_rolled_back(现在 - dt.timedelta(days=9)))

    def test_水位是裸时刻不抛(self):
        """parse 得出来，比较时才抛——最容易漏的一种。"""
        self._写("2026-09-03T12:00:00")

        self.assertFalse(self.store.clock_rolled_back(现在 - dt.timedelta(days=9)))

    def test_存的时候读到坏水位也不抛_并且重新起算(self):
        """`save` 也要读一次旧水位（为了「只升不降」），同一个坑在那边也有。"""
        self._写(1756900000)

        self.store.save({"code": "X"}, "sig", 现在)      # 不抛就算过

        self.assertTrue(self.store.clock_rolled_back(现在 - dt.timedelta(days=1)))


if __name__ == "__main__":
    unittest.main()

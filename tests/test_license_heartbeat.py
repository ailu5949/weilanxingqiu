# -*- coding: utf-8 -*-
"""心跳。**挂在「正在跑」上，不挂在「软件开着」上。**

要防的是两台机器同时**在跑**，不是同时开着窗口；顺带把外联频率降到最低
（截屏 + 模拟点击 + 全局热键已经很像木马了，定期外联是最后一样）。

## 暂停时仍然发心跳

这个程序暂停是常态（认不出页面就暂停），暂停时被别的机器抢走会很意外。
只有 F9 或关软件才算「不用了」。

## `tick()` 绝不抛

它跑在后台线程里。漏出来的异常会让线程静默消失——表现是「心跳停了但没人
知道」，而那意味着被踢之后再也不会停手。与 `CaptureLoopStep.run_once` 同一条。

## 分钟与秒必须换算，而且要有测试钉着

服务端下发的 `heartbeat_min` 是**分钟**，而 `Heartbeat` 收的是**秒**。直接把
60 传进去的话，下限（300 秒）会把它抬成 5 分钟——**每小时一次变成每 12 分钟
一次，外联频率翻 5 倍**，而日志上什么都看不出来，`--check` 也查不到。
这类「两个数各自都说得通、合起来才错」的单位坑，本项目已经栽过一次
（`MAX_DIFFICULTY_SCROLLS` 被「一次一行」悄悄改掉含义）。
"""
from __future__ import annotations

import threading
import unittest

from license_protocol import errors
from wechat_helper.license import state
from wechat_helper.license.heartbeat import Heartbeat, interval_from_policy, 间隔上下限


class _假门:
    def __init__(self, 决定):
        self.决定 = 决定
        self.次数 = 0
        self.用途 = []

    def refresh(self, purpose):
        self.次数 += 1
        self.用途.append(purpose)
        return self.决定


def _决定(status, code=None):
    return state.Decision(status, "", None, code)


class 心跳Tests(unittest.TestCase):
    def test_有效时不通知失败(self):
        坏了 = []
        Heartbeat(_假门(_决定(state.LicenseStatus.有效)), 坏了.append, 600).tick()

        self.assertEqual(坏了, [])

    def test_用的是_heartbeat_这个用途(self):
        """服务端靠它区分「开软件」「按 F8」「心跳」三种来源，出问题时那是唯一线索。"""
        门 = _假门(_决定(state.LicenseStatus.有效))
        Heartbeat(门, lambda d: None, 600).tick()

        self.assertEqual(门.用途, ["heartbeat"])

    def test_被踢时通知失败(self):
        坏了 = []
        Heartbeat(_假门(_决定(state.LicenseStatus.失效, errors.KICKED)), 坏了.append, 600).tick()

        self.assertEqual(len(坏了), 1)
        self.assertEqual(坏了[0].error_code, errors.KICKED)

    def test_到期时也通知失败(self):
        """到期与被踢走同一条通知，由回调那边按 error_code 分成两个暂停原因。"""
        坏了 = []
        Heartbeat(_假门(_决定(state.LicenseStatus.失效, errors.EXPIRED)), 坏了.append, 600).tick()

        self.assertEqual([d.error_code for d in 坏了], [errors.EXPIRED])

    def test_宽限中不通知失败(self):
        """断网是常态，挂机的前提正是人不在电脑前——这时停手等于整晚白挂。"""
        坏了 = []
        Heartbeat(_假门(_决定(state.LicenseStatus.宽限中)), 坏了.append, 600).tick()

        self.assertEqual(坏了, [])

    def test_未激活时不通知失败(self):
        """已经在跑却读到「未激活」，多半是缓存被清了。停手要有明确的服务端答复。"""
        坏了 = []
        Heartbeat(_假门(_决定(state.LicenseStatus.未激活)), 坏了.append, 600).tick()

        self.assertEqual(坏了, [])

    def test_门抛异常时不往外抛(self):
        class _会抛:
            def refresh(self, purpose):
                raise RuntimeError("谁知道呢")

        Heartbeat(_会抛(), lambda d: None, 600).tick()  # 不抛就算过

    def test_回调抛异常也不往外抛(self):
        def 会抛(_d):
            raise RuntimeError("界面那边炸了")

        Heartbeat(_假门(_决定(state.LicenseStatus.失效, errors.KICKED)), 会抛, 600).tick()

    def test_停了之后不再_tick(self):
        门 = _假门(_决定(state.LicenseStatus.有效))
        hb = Heartbeat(门, lambda d: None, 600, sleeper=lambda s: None)
        hb.stop()
        hb.tick()

        self.assertEqual(门.次数, 0)


class 间隔Tests(unittest.TestCase):
    def test_间隔被钳进上下限(self):
        """服务端配错一个 0 会让客户端每秒打一次，配错一个大数等于没有心跳。"""
        self.assertGreaterEqual(Heartbeat(_假门(None), lambda d: None, 0).interval, 间隔上下限[0])
        self.assertLessEqual(
            Heartbeat(_假门(None), lambda d: None, 999999).interval, 间隔上下限[1]
        )

    def test_正常值原样保留(self):
        """只钳两头——中间的值被悄悄改掉的话，服务端下发这件事就白做了。"""
        self.assertEqual(Heartbeat(_假门(None), lambda d: None, 3600).interval, 3600)

    def test_读不出来的间隔按默认算_不抛(self):
        self.assertGreaterEqual(
            Heartbeat(_假门(None), lambda d: None, None).interval, 间隔上下限[0]
        )


class 分钟换秒Tests(unittest.TestCase):
    """**这是整个心跳里唯一会算错、而且算错了完全看不出来的地方。**

    服务端给的是分钟，`Heartbeat` 收的是秒。直接把 `heartbeat_min` 当秒传，
    默认的 60 会被下限抬成 300 秒——**每小时一次变成每 12 分钟一次**，日志上
    什么都看不出来。
    """

    def test_六十分钟是三千六百秒(self):
        载荷 = {"policy": {"heartbeat_min": 60}}

        self.assertEqual(interval_from_policy(载荷), 3600)

    def test_默认也是分钟(self):
        """`policy` 整个缺失时的默认值同样是分钟，不能一处按分钟一处按秒。"""
        self.assertEqual(interval_from_policy({}), interval_from_policy({"policy": {}}))
        self.assertGreaterEqual(interval_from_policy({}), 间隔上下限[0])

    def test_policy_不是字典也不抛(self):
        self.assertGreaterEqual(interval_from_policy({"policy": "没有"}), 间隔上下限[0])

    def test_值是乱七八糟的东西也不抛(self):
        self.assertGreaterEqual(
            interval_from_policy({"policy": {"heartbeat_min": "一小时"}}), 间隔上下限[0]
        )

    def test_载荷是_None_也不抛(self):
        """断网启动时压根没有载荷，而心跳照样要起。"""
        self.assertGreaterEqual(interval_from_policy(None), 间隔上下限[0])


class 线程Tests(unittest.TestCase):
    def test_start_之后真的会跑起来(self):
        """光有 `tick()` 的测试证明不了 `_loop` 接对了——线程没起来的话，
        表现是「心跳一次都没发过」，而这与「发了但服务端没记」在本地完全一样。
        """
        到了 = threading.Event()
        门 = _假门(_决定(state.LicenseStatus.有效))

        def _立刻醒(_秒):
            return False        # Event.wait 的替身：永远「没被 set」，于是立刻进下一轮

        hb = Heartbeat(门, lambda d: None, 600, sleeper=_立刻醒)
        原tick = hb.tick

        def _记一笔():
            原tick()
            到了.set()
            hb.stop()

        hb.tick = _记一笔
        hb.start()
        self.addCleanup(hb.stop)

        self.assertTrue(到了.wait(5), "心跳线程没跑起来")
        self.assertGreaterEqual(门.次数, 1)

    def test_停了之后线程会退出(self):
        hb = Heartbeat(_假门(_决定(state.LicenseStatus.有效)), lambda d: None, 600,
                       sleeper=lambda _秒: False)
        hb.start()
        线程 = hb._thread

        hb.stop()

        线程.join(timeout=5)
        self.assertFalse(线程.is_alive(), "F9 之后心跳还在跑，等于软件关了还在外联")

    def test_是守护线程(self):
        """不是的话，关窗口时进程会挂在那儿等它——而它最长要等一个间隔。"""
        hb = Heartbeat(_假门(None), lambda d: None, 600, sleeper=lambda _秒: False)
        hb.start()
        self.addCleanup(hb.stop)

        self.assertTrue(hb._thread.daemon)


if __name__ == "__main__":
    unittest.main()

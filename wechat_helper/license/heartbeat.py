# -*- coding: utf-8 -*-
"""心跳线程。**挂在「正在跑」上，不挂在「软件开着」上。**

要防的是两台机器同时**在跑**；顺带把外联频率降到最低——截屏 + 模拟点击 +
全局热键已经很像木马了，定期外联是最后一样，而误报是「发出去」这件事最容易
失败的一环。

**暂停时仍然发心跳**：这个程序暂停是常态（认不出页面就暂停），暂停时被别的
机器抢走会很意外。只有 F9 或关软件才停。

**`tick()` 绝不抛。** 它跑在后台线程里，漏出来的异常会让线程静默消失——表现是
「心跳停了但没人知道」，那意味着被踢之后再也不会停手。

## 单位：服务端给分钟，这里收秒

`policy.heartbeat_min` 是**分钟**，`Heartbeat` 的 `interval_seconds` 是**秒**。
直接把 60 当秒传进来的话，下限会把它抬成 300 秒——**每小时一次变成每 12 分钟
一次，外联频率翻 5 倍**，而日志上什么都看不出来。所以换算只有 `interval_from_policy`
一处，并且有测试钉着它。这类「两个数各自都说得通、合起来才错」的坑，本项目在
`MAX_DIFFICULTY_SCROLLS` 上栽过一次。
"""
from __future__ import annotations

import logging
import threading

from wechat_helper.license import state

logger = logging.getLogger(__name__)

#: 心跳间隔的上下限（秒）。服务端配错一个 0 会让客户端每秒打一次，
#: 配错一个大数等于没有心跳。
间隔上下限 = (300, 14400)

#: 服务端没给（或者给了个读不出来的值）时按这个算，单位**分钟**。
默认心跳分钟 = 60


def _钳(秒: int) -> int:
    return max(间隔上下限[0], min(间隔上下限[1], 秒))


def interval_from_policy(payload) -> int:
    """从授权载荷里取心跳间隔，**分钟换成秒**。

    载荷可能整个是 `None`（断网启动时压根没有），`policy` 可能不是字典，
    值可能是个字符串——三种都按默认走，绝不抛：心跳起不来的表现是「被踢之后
    再也不会停手」，而那比间隔不准严重得多。
    """
    policy = payload.get("policy") if isinstance(payload, dict) else None
    raw = policy.get("heartbeat_min", 默认心跳分钟) if isinstance(policy, dict) else 默认心跳分钟
    try:
        分钟 = int(raw)
    except (TypeError, ValueError):
        分钟 = 默认心跳分钟
    return _钳(分钟 * 60)


class Heartbeat:
    def __init__(self, gate, on_failure, interval_seconds, *, sleeper=None) -> None:
        self._gate = gate
        self._on_failure = on_failure
        try:
            秒 = int(interval_seconds or 0)
        except (TypeError, ValueError):
            秒 = 0
        self.interval = _钳(秒)
        self._stopped = threading.Event()
        #: 睡一觉，返回「期间是不是被叫停了」。默认就是那个事件的 `wait`——
        #: 用它而不是 `time.sleep`，F9 才能**立刻**停下来，而不是最多等一个间隔。
        self._sleep = sleeper or self._stopped.wait
        self._thread: threading.Thread | None = None

    def tick(self) -> None:
        """跑一次心跳。**任何异常都吞掉**——见模块说明。"""
        if self._stopped.is_set():
            return
        try:
            d = self._gate.refresh("heartbeat")
        except Exception:  # noqa: BLE001
            logger.debug("心跳出错，忽略这一次", exc_info=True)
            return
        # **只有「失效」才停手。** 宽限中是断网，未激活多半是缓存被清了——
        # 那两种都不是服务端的明确答复，而挂机的前提正是人不在电脑前。
        if d is None or d.status is not state.LicenseStatus.失效:
            return
        try:
            self._on_failure(d)
        except Exception:  # noqa: BLE001
            logger.exception("心跳回调抛异常")

    def _loop(self) -> None:
        # 循环顶上也查一次：`sleeper` 被注入成「立刻返回」时，
        # 只靠它的返回值判停会在停下之后继续空转。
        while not self._stopped.is_set():
            if self._sleep(self.interval):
                return
            self.tick()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stopped.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="授权心跳")
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._thread = None

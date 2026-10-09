# -*- coding: utf-8 -*-
"""到期日的四条算式——**这是唯一会算错钱的地方**。

四个函数都是纯的：不碰 DB、不碰 HTTP、不读系统时间（`now` 由调用方给）。
这样才能穷举地测，而这几条算错了不会报错，只会让客户少几天或多几天。

## 全部时刻带时区（UTC），裸时刻在入口就拒绝

裸 `datetime` 与带时区的一比就抛 `TypeError: can't compare offset-naive and
offset-aware datetimes`，而**加减法不会抛**——`first_activation` 与 `on_switch`
只做加减，裸的进、裸的出，一路算下去毫无异常，直到某次**比较**才炸。那时报错
点离真正的源头已经隔了一次 HTTP 往返和一次落库，症状是「换了台服务器就崩」。

所以在入口 `_要带时区()` 当场拒绝，并且**说清是哪个参数**：四个函数十个参数，
消息里没有参数名的话只能挨个试。

## 天数也要查

天数是从卡片记录里**读出来**的，不是常量。0 或负数不是合法卡片，静静地算下去
只会得出一个已经过期或者倒退的到期日，而账面上看不出任何异常。
"""
from __future__ import annotations

import calendar
import datetime as dt

#: 「往后 N 个月的同一天」按**北京时间**的日历算：卖家和买家说的「几号」都是这个。
_北京 = dt.timezone(dt.timedelta(hours=8))


def _要带时区(值: dt.datetime, 参数名: str) -> None:
    """裸时刻当场拒绝。

    判据是 `utcoffset() is None` 而不只是 `tzinfo is None`：`tzinfo` 挂着一个
    对该时刻返回 `None` 的 tzinfo 子类时，比较照样抛 `TypeError`——认的应该是
    「这个时刻到底算不算得出偏移」，而不是「有没有挂东西」。
    """
    if 值.tzinfo is None or 值.utcoffset() is None:
        raise ValueError(f"{参数名} 必须带时区（UTC），收到的是裸时刻：{值!r}")


def _要正天数(天数: int, 参数名: str) -> None:
    """0 天和负数都不是合法卡片，白算下去只会得出一个看不出异常的错到期日。"""
    if 天数 <= 0:
        raise ValueError(f"{参数名} 必须是正整数天数，收到 {天数!r}")


def add_months(t: dt.datetime, months: int) -> dt.datetime:
    """往后 N 个月的**同一天**（北京时间日历，时分秒不变）。

    目标月没有那一天时取该月最后一天：1 月 31 日 +3 个月 = 4 月 30 日，
    11 月 30 日 +3 个月 = 2 月 28 日（闰年 29 日）。
    """
    _要带时区(t, "t")
    本地 = t.astimezone(_北京)
    序 = 本地.month - 1 + months
    年, 月 = 本地.year + 序 // 12, 序 % 12 + 1
    日 = min(本地.day, calendar.monthrange(年, 月)[1])
    return 本地.replace(year=年, month=月, day=日).astimezone(t.tzinfo)


def first_activation(days: int, now: dt.datetime, months: int = 0) -> dt.datetime:
    """首次激活：从**这一刻**起算。`months > 0`（季卡）按「N 个月后的同一天」，否则 N 天。

    spec 明确「以首次激活日期当天为起始日」——不是购买日，也不是发货日。
    卡在仓库里躺三个月不消耗任何东西。**按月的卡 `days` 只是显示用的约数**，
    到期日以 `months` 为准。
    """
    _要正天数(days, "days")
    _要带时区(now, "now")
    if months < 0:
        raise ValueError(f"months 不能是负数，收到 {months!r}")
    if months > 0:
        return add_months(now, months)
    return now + dt.timedelta(days=days)


def on_switch(expires_at: dt.datetime) -> dt.datetime:
    """换机：扣 1 天（spec 2.1，不分新旧机器）。

    **扣成过去时刻也照扣**，不在这里夹到「不小于现在」：那等于换机送时长
    ——剩半天的卡换一次机反而回到「现在」。过没过期是 `is_expired` 的事。
    """
    _要带时区(expires_at, "expires_at")
    return expires_at - dt.timedelta(days=1)


def is_expired(expires_at: dt.datetime, now: dt.datetime) -> bool:
    """过期了吗。**到期那一刻仍算没过期**（`>` 不是 `>=`）。

    与 `expiry.EXPIRES_ON` 用 `today > EXPIRES_ON` 是同一条：使用者的原话是
    「到期日当天软件仍可用」。
    """
    _要带时区(expires_at, "expires_at")
    _要带时区(now, "now")
    return now > expires_at


def exchange_expiry(
    old_expires_at: dt.datetime, new_days: int, now: dt.datetime
) -> dt.datetime:
    """换卡：`max(旧到期日, 现在) + 新卡天数`。

    这条公式自动完成余额结转，不必先算「还剩几天」——后者要处理「剩负几天」
    和「剩零点几天」两种边界，而这条对两者天然正确；旧卡已过期时 `max` 也
    天然不结转。
    """
    _要正天数(new_days, "new_days")
    _要带时区(old_expires_at, "old_expires_at")
    _要带时区(now, "now")
    return max(old_expires_at, now) + dt.timedelta(days=new_days)

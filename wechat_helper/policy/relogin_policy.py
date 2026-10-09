# -*- coding: utf-8 -*-
"""顶号重连的设置。只放数据，判定在 `relogin_workflow`。"""
from __future__ import annotations

from dataclasses import dataclass

#: 等待分钟数的合法范围。0 = 看到被顶号立刻顶回去；上限一天。
MAX_WAIT_MINUTES = 1440


@dataclass(frozen=True)
class ReloginSettings:
    """被别处登录顶下线之后，要不要自己顶回来、等多久再顶。

    默认关：不开的时候，被顶号的那一页会让程序**暂停并说明原因**（而不是装作没
    看见）——别人在用你的号时自动顶回去，是要使用者自己点头的事。
    """

    enabled: bool = False
    wait_minutes: int = 10

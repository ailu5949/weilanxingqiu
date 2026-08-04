# -*- coding: utf-8 -*-
"""测试夹具与**使用者实时配置**之间的那道隔离层。

好几个测试模块的夹具都抄自仓库里那份真实的 `config/用户设置.json`——这是有意的，
抄一份假的就会与真配置各自漂移，改了字段名时测试照样绿。代价是那份文件**是使用者
天天在改的**，于是他们的日常操作会把测试带倒。

实机上真的发生过：在配置界面里另存了一个方案「暴风主攻」并切过去之后，`config`、
`test_user_config`、`test_daily_task_config` 三个模块共 14 条用例集体报「方案不存在」
——因为夹具往临时目录里只写得出 `默认方案.json`，而抄来的用户设置指着另一个名字。
报错跟被测的东西毫无关系，排查方向会被整个带偏。

**为什么不让夹具跟着「当前方案」走**：那样一来，把「当前方案」改成一个不存在的名字
时夹具会顺手把文件造出来，于是「方案不存在」这条用例永远测不到（`test_user_config`
里写那个 helper 时就踩过一次）。所以隔离放在**读取处**：读进来先把方案名钉回
「默认方案」，各用例要测别的名字时改的是自己手里那份副本，钉不着。
"""
from __future__ import annotations

import json

from wechat_helper.config import DEFAULT_USER_CONFIG_PATH, ROLE_NAMES


def pin_preset_names(user: dict) -> dict:
    """把两个角色的「当前方案」钉回「默认方案」。就地修改并返回同一个字典。"""
    for role in ROLE_NAMES:
        section = user.get("合作模式", {}).get(role)
        if isinstance(section, dict) and "当前方案" in section:
            section["当前方案"] = "默认方案"
    return user


def live_user_payload() -> dict:
    """真实用户设置的副本，方案名已钉回「默认方案」。"""
    return pin_preset_names(
        json.loads(DEFAULT_USER_CONFIG_PATH.read_text(encoding="utf-8"))
    )

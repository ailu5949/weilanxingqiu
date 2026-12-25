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


#: 钉回什么状态：**出厂配置里那一套**（`git show HEAD:config/用户设置.json`）。
#:
#: **必须整组钉，不能只钉「启用」。** 第一版只钉了三个总开关，结果钉出一个
#: 校验都过不了的半成品：使用者当时把「当队长／当队员／接受战斗邀请」也全关了，
#: 而 `config.py` 有一条「合作模式开着时这三个至少要开一个」——于是
#: `test_user_config` 从 1 条失败变成 12 条。**钉出来的状态本身必须是合法配置。**
_PINNED_SWITCHES = (
    (("合作模式", "启用"), True),
    (("合作模式", "当队长"), True),
    (("合作模式", "当队员"), True),
    (("合作模式", "接受战斗邀请"), True),
    (("日常任务", "启用"), True),
    (("杂项任务", "启用"), False),
)


def pin_feature_switches(user: dict) -> dict:
    """把「合作模式／日常任务／杂项任务」三个总开关钉回出厂姿势。就地修改。

    **理由与钉方案名一字不差**：这三个开关同样是使用者天天在拨的，而一大批夹具
    抄的是那份实时配置。实机 2026-08-18 12:57 使用者在界面上关掉合作模式与日常
    任务、只留图腾洗炼，当场带红 16 条用例——全部与被测的东西无关：

    - 界面上那几条（`保存方案可点`、`默认方案删得掉`、`兑换罗盘那组可编辑`）红在
      **Qt 的父子关系**上：整节关掉时 `page._body.setEnabled(False)`，而
      `isEnabled()` 对「父控件被禁用的子控件」返回 False。实测同一份代码只翻这一个
      开关，结果就从 True 变 False。
    - `test_disabling_coop_is_fine_now_that_daily_tasks_exist` 直接断言
      `config.daily_tasks.enabled`——那句话描述的是「使用者现在配成什么样」。

    判据见 CLAUDE.md：**「这条断言描述的是『代码该怎么样』还是『使用者现在配成
    什么样』？」** 后者一律要改。要测某个开关本身的用例，在自己那份副本上改回去
    即可——钉的是**读取处**，钉不着调用方手里的副本。
    """
    for (节, 键), 值 in _PINNED_SWITCHES:
        section = user.get(节)
        if isinstance(section, dict) and 键 in section:
            section[键] = 值
    # 「画面规格」是使用者按自己的窗口选的（小程序／9:16），可缺省 = 小程序窗口；
    # 钉回缺省，免得「首帧量壳」这类只在小程序规格下成立的用例跟着使用者的选择红。
    user.pop("画面规格", None)
    # 「历史关卡」（自动推主线）开着时独占窗口，缺省 = 关。
    user.pop("历史关卡", None)
    # 「先打保卫宠物」同样是使用者随时会拨的，缺省 = 关。
    if isinstance(user.get("合作模式"), dict):
        user["合作模式"].pop("先打保卫宠物", None)
    return user


def live_user_payload() -> dict:
    """真实用户设置的副本，方案名与三个功能开关都已钉回出厂姿势。"""
    return pin_feature_switches(
        pin_preset_names(
            json.loads(DEFAULT_USER_CONFIG_PATH.read_text(encoding="utf-8"))
        )
    )


def write_pinned_user_config(destination) -> "Path":
    """把钉好的用户设置写到 `destination`，供**复制文件**的那类夹具用。

    界面那几个夹具是 `shutil.copy(config/用户设置.json, tmp)` ——绕过了
    `live_user_payload()`，于是隔离层对它们完全不起作用。这个函数补上那条路。
    """
    from pathlib import Path

    path = Path(destination)
    path.write_text(
        json.dumps(live_user_payload(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path

# -*- coding: utf-8 -*-
"""试用期的计时起点：**首次战斗那一天**，记在 exe 旁边的一个小文件里。

## 为什么起点是「首次战斗」而不是「首次启动」

装好之后可能先摆着几天不用。按首次启动算，光是打开看一眼界面就开始烧天数；按
首次**战斗**算，计时从真正开始用的那一刻起。判据取「认到战斗页」——那是一局
必经的页面，而且识别层本来就每帧在答这个问题，不需要新增任何识别。

## 这一段一个字都不进日志（使用者要求）

它只控制**打开软件时那句提示**，运行日志里不留痕迹。所以写记录失败也只能静静
咽掉——与 `daily_progress` 刻意相反：那个读写失败会告警，因为它解释的是「今天
为什么只打了几局」，是使用者需要知道的事；这里不是。

有一条测试扫这个文件的源码，禁止出现记日志的那几个名字，免得日后有人「顺手加
一条 warning」。

## 记录放在 exe 旁边，不放 `cache/`、也不进 `runtime.json`

- 不放 `cache/`：那是使用者会整个删掉的目录（清缓存、腾空间），而这条记录必须
  活过那件事。
- 不进 `runtime.json`：它不是一项设置，没有「该配成多少」这回事；加个键进去还
  得过配置校验、还会出现在配置界面上。

## 它绕得过去，这是明说的取舍

删掉这个文件、或者把系统时间往回调，都能重新开始计。要真拦住得联网校时或者往
注册表里埋东西，而这两样都给「发出去给别人用」引入新的故障模式（断网就打不开、
杀软把写注册表当可疑行为），而这个程序本来就已经很像被误报的样子。判据与
`expiry` 那条一字不差，那里也是这么定的。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from wechat_helper.paths import is_frozen, runtime_root

#: 记录文件名。内容是可读的 UTF-8 JSON：``{"启用日期": "2026-09-12"}``。
RECORD_NAME = "启用记录.json"

_FIELD = "启用日期"


def record_path() -> Path:
    """记录文件的位置：exe 旁边（源码模式下是项目根）。"""
    return runtime_root() / RECORD_NAME


def first_battle_on() -> date | None:
    """首次战斗是哪一天；没有记录、读不出、或内容坏掉都报 ``None``。

    **坏掉当作没有记录**，与 `daily_progress` 那条同源：状态文件不能让程序起不来。
    方向也是安全的一侧——报 ``None`` 等于「试用期还没开始计」，不会把人误拦在外面。
    """
    try:
        data = json.loads(record_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        return date.fromisoformat(str(data.get(_FIELD)))
    except (TypeError, ValueError):
        return None


def mark_first_battle(today: date | None = None) -> None:
    """记下首次战斗的日期。**只记第一次**，源码模式下什么都不做。

    第二局、第三局都不许把起点往后推——那样试用期永远用不完。幂等靠文件本身：
    已经有记录就直接回。

    源码模式连文件都不写（`is_frozen()` 那一问），否则开发机上跑一次就在仓库里
    留下一个文件。这与 `expiry.is_expired` 自查 `is_frozen()` 是同一条纪律。

    调用点在 `runner.tick` 认到战斗页那一处，每帧都会调；已有记录时只是一次几十
    字节的读取，与那一帧的图像识别（实测 54~82 毫秒）相比可以忽略，所以不另外
    维护一个「本次运行记过没有」的标志——少一处状态就少一处会错。
    """
    if not is_frozen():
        return
    if first_battle_on() is not None:
        return
    当天 = today or date.today()
    try:
        路径 = record_path()
        路径.parent.mkdir(parents=True, exist_ok=True)
        路径.write_text(
            json.dumps({_FIELD: 当天.isoformat()}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        # 写不进去就算了：记不下来的后果是试用期从下一局重新计，
        # 而抛异常的后果是整个主循环那一帧挂掉。
        return

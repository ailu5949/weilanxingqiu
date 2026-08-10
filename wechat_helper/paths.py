# -*- coding: utf-8 -*-
"""配置与可写数据放哪——**源码运行时与今天一字不差**，冻结后落在 exe 旁边。

## 素材与配置是两个根，别混成一个

- **素材**（`英雄/`、`技能/`、`用户游戏截图/`……）跟着**程序**走。它们是只读的，
  打进包里即可；各识别器写的 `Path(__file__).resolve().parents[1] / "英雄"`
  在 PyInstaller 下正好指向解包根目录，**一个字都不用改**。
- **配置与产物**（`config/`、`cache/`、`战斗记录/`）跟着**使用者**走，必须留在
  exe 外面：界面要就地改写 `用户设置.json`、方案要能另存与删除、每日局数与
  罗盘数要跨天记账。

把两者当成同一个「项目根」是打包时最容易犯的错，而它的表现极难认：朋友在界面上
改了配置、点了保存、也没报错，**重启之后全部复原**——因为那份配置写进了下次启动
就会被重建的解包目录。

## 源码模式下什么都不改，这是使用者的硬要求

打包不能影响现在的用法，所以非冻结分支返回的就是原来那个值，相对路径也保持
「相对当前工作目录」的老行为——把它改成相对项目根虽然更稳，但那是**行为改变**，
不该混进打包这件事里。有测试逐条盯着这一点。
"""
from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """现在跑的是打包版吗（PyInstaller 会设 `sys.frozen`）。"""
    return bool(getattr(sys, "frozen", False))


def runtime_root() -> Path:
    """配置与可写数据的根。

    冻结时是 **exe 所在目录**；否则是项目根（`wechat_helper` 的上一级），
    与改动之前逐字相同。
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def writable_path(value: str | Path) -> Path:
    """把配置里那些**要写入**的路径（`cache_dir`、`战斗记录` 等）落到实处。

    绝对路径原样返回——使用者写了绝对路径就是明确的意愿。相对路径：

    - 源码模式**保持原样**（照旧相对当前工作目录），见模块说明；
    - 冻结后挂到 exe 旁边。双击 exe 时当前工作目录并不确定（可能是桌面，
      也可能是 `C:\\Windows\\System32`），照老规矩解析会把缓存写到莫名其妙的
      地方，甚至因为没有写权限而失败。
    """
    path = Path(value)
    if path.is_absolute() or not is_frozen():
        return path
    return runtime_root() / path

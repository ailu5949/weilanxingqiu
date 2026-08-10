# -*- coding: utf-8 -*-
"""识别异常时把**整帧**留档，供事后补模板／查原因。

## 为什么要有它

2026-08-10 14:32 的日志报「强化面板有 1 张卡认不出」，使用者当场看到那张是
「风如刀刃_暴风」——而模板库里**有**这张图，留一法重放也认得出（0.995~0.999、
领先次高 0.17），把取材帧降到 561×1040 再走实机链路照样认得出。剩下的可能
（动画中途、面板位移、被别的东西挡住、其实是个还没入库的新技能）**全都要看到
那一帧才能分辨**。日志说得出「认不出」，说不出「当时看见的是什么」。

所以存的是**整帧**而不是裁好的小图：裁框本身就可能是病因，裁了就再也验不了。
与之配套的 `.txt` 记下「哪一格、当时别的认出来的是什么」——查的时候要的正是
这两样，而它们只存在于产生异常的那一刻。

## 每局每类一张

棋盘每帧都识别，不节流一局能写几百张。「一局」的边界由调用方在进入战斗时
`new_round()` 给出（与开局体力记账同一个信号）。

**「星级认不出」那一类基本每局都会有一张**——星级未知率实测约 12.5%，那是这个
游戏的常态而不是故障。翻这些图时要按这个预期看。

## 绝不打断主流程

存盘失败只记一条警告，与 `未识别页面`、`战斗邀请素材` 两处一致：留档是附带功能，
为它赔掉一局不值得。**闩只在真的存下来时才落**，否则一次磁盘抖动就吃掉这一局的
名额，而那一局恰恰可能是唯一一次复现。
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

#: 每一类最多留多少张，超了删最旧的。**按类各算**——一类堆满不该挤掉别类，
#: 与商店那份点击预算不混进 `MAX_MINE_ACTIONS` 是同一条道理。
DEFAULT_MAX_PER_CATEGORY = 40

#: 四个类别名。它们同时是目录名，所以别用路径里不能出现的字符。
SKILL_CARD = "技能卡认不出"
HERO = "英雄认不出"
STAR = "星级认不出"
TOP_BAR_NUMBER = "顶栏数字读不出"


class AnomalyArchive:
    """识别异常的现场留档。`root` 为 ``None`` 时整个功能关掉。"""

    def __init__(
        self,
        *,
        root: str | Path | None,
        max_per_category: int = DEFAULT_MAX_PER_CATEGORY,
        timestamp: Callable[[], str] | None = None,
    ) -> None:
        self._root = Path(root) if root is not None else None
        self._max = max_per_category
        #: 注入是为了让测试不依赖当前时刻（与 runner 的 `now` 同一路数）。
        self._timestamp = timestamp or (lambda: time.strftime("%Y%m%d_%H%M%S"))
        #: 这一局已经留过档的类别。
        self._noted: set[str] = set()

    def new_round(self) -> None:
        """新的一局：每一类的名额重新开始。"""
        self._noted = set()

    def note(self, category: str, frame, detail: str) -> Path | None:
        """留一帧。已经留过（或没开）时返回 ``None``，什么都不做。"""
        if self._root is None or category in self._noted:
            return None
        try:
            directory = self._root / category
            directory.mkdir(parents=True, exist_ok=True)
            path = self._unique_path(directory, category)
            frame.save(path)
            path.with_suffix(".txt").write_text(
                f"{self._timestamp()}｜{category}｜{detail}\n", encoding="utf-8"
            )
        except Exception as exc:  # noqa: BLE001 - 留档失败不该影响本局
            logger.warning("留档「%s」失败（不影响本局）：%s", category, exc)
            return None
        # **存下来了才落闩**：失败就不算用掉这一局的名额。
        self._noted.add(category)
        logger.warning("已留档一张「%s」现场（%s）：%s", category, detail, path)
        self._sweep(directory)
        return path

    def _unique_path(self, directory: Path, category: str) -> Path:
        """同秒撞名往后加序号，**绝不静默覆盖**。

        覆盖掉的那张恰恰可能是唯一一张带着某个新技能／新形态的，与战斗留档、
        邀请素材两处同一条。
        """
        base = f"{self._timestamp()}_{category}"
        path = directory / f"{base}.png"
        serial = 2
        while path.exists():
            path = directory / f"{base}_{serial}.png"
            serial += 1
        return path

    def _sweep(self, directory: Path) -> None:
        """按类滚动清理，说明文件跟着图一起删——只删图会剩一堆孤儿 txt。"""
        existing = sorted(directory.glob("*.png"), key=lambda p: p.stat().st_mtime)
        for stale in existing[: max(0, len(existing) - self._max)]:
            stale.unlink(missing_ok=True)
            stale.with_suffix(".txt").unlink(missing_ok=True)

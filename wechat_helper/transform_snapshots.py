# -*- coding: utf-8 -*-
"""变身现场留图：点英雄、点「变身术」时各存一整帧，下一局开打时清掉。

使用者 2026-12-27 反映 3 星主C 像是被变掉了，而日志只有「认成了谁」，没有当时的画面，
没法核对认得对不对。留图只保最近一局：刚打完、或中途暂停时都还看得到。
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Callable

from wechat_helper.actions import ActionOutcome
from wechat_helper.team_workflow import ACTION_PICK_HERO, ACTION_TRANSFORM

logger = logging.getLogger(__name__)

_NAMES = {ACTION_PICK_HERO: "1点英雄前", ACTION_TRANSFORM: "2点变身术前"}
_BATTLE_STATES = frozenset({"BATTLE", "CAMPAIGN_BATTLE"})
#: 见到这些页面就说明上一局结束了。
_ENDED_STATES = frozenset({
    "HOME", "MAIN_CITY", "COOP_IDLE", "TEAM_LOBBY_EMPTY", "TEAM_READY", "MEMBER_WAITING",
    "VICTORY_RESULT", "FAILURE_RESULT", "MAIN_VICTORY", "MAIN_DEFEAT",
})


class TransformSnapshots:
    def __init__(self, root: str | Path, *, timestamp: Callable[[], str] | None = None) -> None:
        self._root = Path(root)
        self._timestamp = timestamp or (lambda: time.strftime("%Y%m%d_%H%M%S"))
        self._ended = False
        self._serial = 0

    def observe(self, state: str) -> None:
        if state in _ENDED_STATES:
            self._ended = True
        elif state in _BATTLE_STATES and self._ended:
            self._ended = False
            self._clear()

    def record(self, frame, intent, outcome) -> None:
        name = _NAMES.get(intent.action)
        if name is None or outcome not in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            return
        # 存盘失败只记一句，绝不打断主流程。
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            self._serial += 1
            path = self._root / f"{self._timestamp()}_{self._serial}_{name}.png"
            frame.save(path)
            path.with_suffix(".txt").write_text(f"{intent.state}｜{intent.reason}\n", encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            logger.warning("变身现场没存下来（不影响本局）：%s", exc)

    def _clear(self) -> None:
        try:
            for pattern in ("*.png", "*.txt"):
                for path in self._root.glob(pattern):
                    path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("旧的变身现场没清掉：%s", exc)

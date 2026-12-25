# -*- coding: utf-8 -*-
"""失败复盘证据：只保留一张战场和有限操作，失败时随结算图落盘。"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import json
from pathlib import Path

from PIL import Image


class BattleReview:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.frame: Image.Image | None = None
        self.snapshot: dict | None = None
        self.actions: deque[dict] = deque(maxlen=40)

    def observe(self, frame: Image.Image, snapshot: dict) -> None:
        self.frame = frame.copy()
        self.snapshot = deepcopy(snapshot)

    def action(self, entry: dict) -> None:
        self.actions.append(deepcopy(entry))

    def save(self, result_path: Path) -> None:
        folder = result_path.parent / "失败现场"
        folder.mkdir(parents=True, exist_ok=True)
        battle_path = folder / f"{result_path.stem}_战场.png"
        if self.frame is not None:
            self.frame.save(battle_path)
        data = {
            "结算截图": result_path.name,
            "战场截图": battle_path.name if self.frame is not None else None,
            "说明": "最后一次识别为战斗页的画面；识别读数可能未知，不代表真实死亡瞬间。操作只记最近40条。",
            "最后战场": self.snapshot,
            "近期操作": list(self.actions),
        }
        (folder / f"{result_path.stem}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )

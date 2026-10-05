# -*- coding: utf-8 -*-
"""竞技场页：`config/用户设置.json` 的「竞技场」一节（使用者 2026-10-05）。

与日常任务并列的一条绕道流水线：开着就按间隔从合作副本绕过去，进去先领票、有票就打，
票打完就回来。流程见 `docs/superpowers/specs/2026-10-05-竞技场-design.md`。

写法照杂项任务页：读只走 `.get()`（这一节还不存在时不建键，半吊子的一节比缺失更糟），
改任何一项就把整节五项写全（写了就得写全，否则保存被试解析挡下）。界面不做校验，校验
的唯一权威是 `config._parse_arena`。
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from wechat_helper.config_io import UserDocument
from wechat_helper.ui.spin import Spin
from wechat_helper.ui.switch import Switch

_SECTION = "竞技场"
_DEFAULTS = {"启用": False, "检查间隔分钟": 60, "快速战斗": True, "每天买票次数": 0, "竞技扫荡": False}

_HINT = (
    "开着时，在合作副本的空隙按间隔绕到竞技场：先把能领的竞技券领了（按设置用钻石买），"
    "有票就打，票打完就回来。挑对手：有快速战斗先快速战斗；否则先看中间、再看左侧，"
    "对手战力比我高就换一个，每次匹配最多换 5 批，最右侧的平时不打。"
    "战斗里只召唤和强化，暂不合成。"
)


class ArenaPage(QWidget):
    changed = Signal()

    def __init__(self, doc: UserDocument, parent=None) -> None:
        super().__init__(parent)
        self._doc = doc
        self._loading = False
        self._build()
        self.reload_from_document()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)
        hint = QLabel(_HINT)
        hint.setProperty("role", "dim")
        hint.setWordWrap(True)
        outer.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)

        self._enabled = Switch()
        self._enabled.toggled.connect(lambda on: self._set("启用", on))
        self._row(grid, 0, "打竞技场", self._enabled, "关着就完全不去竞技场打（领竞技币在日常任务页，与这里无关）")

        self._interval = Spin()
        self._interval.setRange(1, 1440)
        self._interval.setSuffix(" 分钟")
        self._interval.valueChanged.connect(lambda v: self._set("检查间隔分钟", v))
        self._row(grid, 1, "检查间隔", self._interval, "打完多久再去看一次：有没有新的票能领、有没有票能用")

        self._quick = Switch()
        self._quick.toggled.connect(lambda on: self._set("快速战斗", on))
        self._row(grid, 2, "快速战斗", self._quick,
                  "有快速战斗就直接一键获胜；没有就换一批（每次匹配最多 5 批），换满再比战力")

        self._buy = Spin()
        self._buy.setRange(0, 5)
        self._buy.setSpecialValueText("不买")
        self._buy.setSuffix(" 次")
        self._buy.valueChanged.connect(lambda v: self._set("每天买票次数", v))
        self._row(grid, 3, "每天钻石买票", self._buy,
                  "票用完后每天最多用钻石买几次（40→60→100 钻，越买越贵）；0 = 不买")

        self._sweep = Switch()
        self._sweep.toggled.connect(lambda on: self._set("竞技扫荡", on))
        # **解灰与接线是两件事**：先接好信号，等功能做好只去掉下面这一句。
        self._sweep.setEnabled(False)
        self._row(grid, 4, "竞技扫荡", self._sweep, "待实现：快速战斗赢了之后有扫荡票就直接扫荡")

        outer.addLayout(grid)
        outer.addStretch(1)

    def _row(self, grid: QGridLayout, row: int, label: str, control: QWidget, note: str) -> None:
        name = QLabel(label)
        name.setFixedWidth(110)
        grid.addWidget(name, row, 0)
        grid.addWidget(control, row, 1)
        tip = QLabel(note)
        tip.setProperty("role", "dim")
        tip.setWordWrap(True)
        grid.addWidget(tip, row, 2)

    def reload_from_document(self) -> None:
        v = {**_DEFAULTS, **(self._doc.data.get(_SECTION) or {})}
        self._loading = True
        try:
            self._enabled.setChecked(bool(v["启用"]))
            self._interval.setValue(int(v["检查间隔分钟"]))
            self._quick.setChecked(bool(v["快速战斗"]))
            self._buy.setValue(int(v["每天买票次数"]))
            self._sweep.setChecked(bool(v["竞技扫荡"]))
        finally:
            self._loading = False

    def _current(self) -> dict:
        return {
            "启用": self._enabled.isChecked(),
            "检查间隔分钟": self._interval.value(),
            "快速战斗": self._quick.isChecked(),
            "每天买票次数": self._buy.value(),
            "竞技扫荡": self._sweep.isChecked(),
        }

    def _set(self, key: str, value) -> None:
        if self._loading:
            return
        section = self._doc.data.setdefault(_SECTION, {})
        section.update(self._current())
        section[key] = value
        self.changed.emit()

    # 供测试
    def values(self) -> tuple:
        c = self._current()
        return (c["启用"], c["检查间隔分钟"], c["快速战斗"], c["每天买票次数"])

    def set_enabled(self, on: bool) -> None:
        self._enabled.setChecked(on)

    def set_interval(self, minutes: int) -> None:
        self._interval.setValue(minutes)

    def set_quick_battle(self, on: bool) -> None:
        self._quick.setChecked(on)

    def set_buy_per_day(self, n: int) -> None:
        self._buy.setValue(n)

    def sweep_switch(self) -> Switch:
        return self._sweep

# -*- coding: utf-8 -*-
"""通用页：`config/用户设置.json` 的「日常任务 → 通用」一节（使用者 2026-10-05）。

每天做一次就够的那几样。现在有两项，后面还会加（自动强化、自动洗炼一次）。

写法照竞技场页：读只走 `.get()`（这一节还不存在时不建键，半吊子的一节比缺失更糟），
改任何一项就把整节写全（写了就得写全，否则保存被试解析挡下）。界面不做校验，
校验的唯一权威是 `config._parse_common`。
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from wechat_helper.config_io import UserDocument
from wechat_helper.ui.switch import Switch

_SECTION = "日常任务"
_COMMON = "通用"
_DEFAULTS = {"星球矿场扫荡": False, "遗迹夺宝扫荡": False,
             "自动强化一次": False, "自动洗炼一次": False}

_HINT = (
    "每天做一次就够的那几样。做过就当天不再做（跨天自动清零）；跟着日常任务那一趟走，"
    "从领地页的「玩法大厅」进去。"
)


class CommonPage(QWidget):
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

        self._planet = Switch()
        self._planet.toggled.connect(lambda on: self._set("星球矿场扫荡", on))
        self._row(
            grid, 0, "星球矿场扫荡", self._planet,
            "进去停在哪层就扫哪层，扫到「剩余次数」为 0 为止。"
            "**绝不点那颗买次数的「+」**——它花钻石，程序里连坐标都没登记",
        )

        self._relic = Switch()
        self._relic.toggled.connect(lambda on: self._set("遗迹夺宝扫荡", on))
        self._row(
            grid, 1, "遗迹夺宝扫荡", self._relic,
            "每天扫一次。右下角那颗圆按钮写着「挑战」就说明今天扫过了，直接返回"
            "——**不会去真打一局**",
        )

        self._enhance = Switch()
        self._enhance.toggled.connect(lambda on: self._set("自动强化一次", on))
        self._row(
            grid, 2, "自动强化一次", self._enhance,
            "首页 →「国王」→「强化」，点一次就走。**只为完成每日任务**"
            "——不会一直强化到金币不够",
        )

        self._reforge = Switch()
        self._reforge.toggled.connect(lambda on: self._set("自动洗炼一次", on))
        self._row(
            grid, 3, "自动洗炼一次", self._reforge,
            "同上，切到「洗炼」页签点一次。**绝不会点「替换」**"
            "——那会把装备上已有的特效不可逆地换掉",
        )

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
        section = self._doc.data.get(_SECTION) or {}
        v = {**_DEFAULTS, **(section.get(_COMMON) or {})}
        self._loading = True
        try:
            self._planet.setChecked(bool(v["星球矿场扫荡"]))
            self._relic.setChecked(bool(v["遗迹夺宝扫荡"]))
            self._enhance.setChecked(bool(v["自动强化一次"]))
            self._reforge.setChecked(bool(v["自动洗炼一次"]))
        finally:
            self._loading = False

    def _set(self, key: str, value) -> None:
        """**一改就把整节写全。** 校验那边要求「写了这一节就得写全」，而只写一项的话
        保存会被试解析挡下来，人看到的是「拨了个开关就存不进去」——那种报错完全
        指不到这里（与「竞技场与挂机奖励」那条一字不差）。"""
        if self._loading:
            return
        common = self._doc.data.setdefault(_SECTION, {}).setdefault(_COMMON, {})
        common["星球矿场扫荡"] = self._planet.isChecked()
        common["遗迹夺宝扫荡"] = self._relic.isChecked()
        common["自动强化一次"] = self._enhance.isChecked()
        common["自动洗炼一次"] = self._reforge.isChecked()
        common[key] = value
        self.changed.emit()

    # 供测试
    def values(self) -> tuple:
        return (self._planet.isChecked(), self._relic.isChecked(),
                self._enhance.isChecked(), self._reforge.isChecked())

    def set_planet_mine(self, on: bool) -> None:
        self._planet.setChecked(on)

    def set_relic_hunt(self, on: bool) -> None:
        self._relic.setChecked(on)

    def set_enhance_once(self, on: bool) -> None:
        self._enhance.setChecked(on)

    def set_reforge_once(self, on: bool) -> None:
        self._reforge.setChecked(on)

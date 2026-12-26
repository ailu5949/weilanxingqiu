# -*- coding: utf-8 -*-
"""主线关卡页：`config/用户设置.json` 的「历史关卡」一节（使用者 2026-12-24）。

写法照竞技场页：读只走 `.get()`，改任何一项就把整节写全；校验只在 `config._parse_campaign`。
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from wechat_helper.config_io import UserDocument
from wechat_helper.policy.campaign_policy import (
    MODE_HISTORY, MODES, SCHEME_CHOICES, SCHEME_FOLLOW, TRIGGERS, TRIGGER_OFF,
)
from wechat_helper.ui.spin import Spin
from wechat_helper.ui.switch import Switch

_SECTION = "历史关卡"
_DEFAULTS = {"启用": False, "推图方式": MODE_HISTORY, "每关最多打几次": 3, "最多打几局": 0,
             "领取双倍奖励": False, "宠物第几波全放": 0}
_SKILLS = ("爆燃改装", "定格时钟")

_HINT = (
    "推历史关卡：从「上一个未完美通关」的关开始一关一关打，打完把宝箱领掉。"
    "推主线：在首页直接点「开始挑战」往后推，能打赢就行。"
    "开着时先推图，停下来之后才轮到合作和日常。每局 10 点体力。"
    "选技能的优先级和合成规则用下面「使用方案」指定角色的当前方案，方案在合作模式页里改。"
)


class CampaignPage(QWidget):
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
        self._row(grid, 0, "自动推图", self._enabled, "关着就完全不碰主线关卡")

        self._mode = QComboBox()
        self._mode.addItems(list(MODES))
        self._mode.currentTextChanged.connect(lambda text: self._set("推图方式", text))
        self._row(grid, 1, "推哪个", self._mode, "主线不追求满血；历史关卡是回头补满血")

        self._attempts = Spin()
        self._attempts.setRange(1, 20)
        self._attempts.setSuffix(" 次")
        self._attempts.valueChanged.connect(lambda v: self._set("每关最多打几次", v))
        self._row(grid, 2, "每关最多打", self._attempts,
                  "历史关卡：同一关打这么多次还没满血就停；主线：连着输这么多局就停")

        self._battles = Spin()
        self._battles.setRange(0, 999)
        self._battles.setSpecialValueText("不限制")
        self._battles.setSuffix(" 局")
        self._battles.valueChanged.connect(lambda v: self._set("最多打几局", v))
        self._row(grid, 3, "这次最多打", self._battles, "想留点体力就填个数；重新启动后重新计")

        self._double = Switch()
        self._double.toggled.connect(lambda on: self._set("领取双倍奖励", on))
        self._row(grid, 4, "领双倍奖励", self._double,
                  "推主线：胜负都领，每天 5 次。还要开着「广告会员」，否则不领")

        #: {技能名: (时机下拉框, 第几波)}
        self._skills = {}
        for row, name in enumerate(_SKILLS, start=5):
            when = QComboBox()
            when.addItems(list(TRIGGERS))
            wave = Spin()
            wave.setRange(1, 99)
            wave.setPrefix("第 ")
            wave.setSuffix(" 波起")
            box = QWidget()
            line = QHBoxLayout(box)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(when)
            line.addWidget(wave)
            self._skills[name] = (when, wave)
            when.currentTextChanged.connect(lambda _text, n=name: self._set_skill(n))
            wave.valueChanged.connect(lambda _value, n=name: self._set_skill(n))
            note = "冷却好了就再放" if name == "爆燃改装" else "一局一次"
            self._row(grid, row, name, box, note + "；波数只在「按波次」时有用")

        self._pet = Spin()
        self._pet.setRange(0, 99)
        self._pet.setSpecialValueText("不放")
        self._pet.setPrefix("第 ")
        self._pet.setSuffix(" 波全放")
        self._pet.valueChanged.connect(lambda v: self._set("宠物第几波全放", v))
        self._row(grid, 7, "宠物技能", self._pet, "到这一波起，右侧露出一个放一个")

        self._scheme = QComboBox()
        self._scheme.addItems(list(SCHEME_CHOICES))
        self._scheme.currentTextChanged.connect(lambda text: self._set("使用方案", text))
        self._row(grid, 8, "使用方案", self._scheme,
                  "选队长或队员，就用那个角色页签里当前选中的方案")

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
            self._mode.setCurrentText(str(v["推图方式"]))
            self._attempts.setValue(int(v["每关最多打几次"]))
            self._battles.setValue(int(v["最多打几局"]))
            self._double.setChecked(bool(v["领取双倍奖励"]))
            self._pet.setValue(int(v["宠物第几波全放"]))
            self._scheme.setCurrentText(str(v.get("使用方案", SCHEME_FOLLOW)))
            for name, (when, wave) in self._skills.items():
                rule = v.get(name) or {}
                when.setCurrentText(str(rule.get("时机", TRIGGER_OFF)))
                wave.setValue(int(rule.get("第几波", 3)))
        finally:
            self._loading = False

    def _set(self, key: str, value) -> None:
        if self._loading:
            return
        section = self._doc.data.setdefault(_SECTION, {})
        section.update({
            "启用": self._enabled.isChecked(),
            "推图方式": self._mode.currentText(),
            "每关最多打几次": self._attempts.value(),
            "最多打几局": self._battles.value(),
        })
        section.update({
            "领取双倍奖励": self._double.isChecked(),
            "宠物第几波全放": self._pet.value(),
        })
        section[key] = value
        self.changed.emit()

    def _set_skill(self, name: str) -> None:
        when, wave = self._skills[name]
        self._set(name, {"时机": when.currentText(), "第几波": wave.value()})

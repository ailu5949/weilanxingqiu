# -*- coding: utf-8 -*-
"""工会任务页：`config/用户设置.json` 的「工会任务」一节（使用者 2026-10-05）。

**与「日常任务」并列、不在它下面**——左侧导航上也是同级菜单（使用者指定）。
任务奖励按配置间隔复查，捐献和砍价仍每天一次；在安全页面跟着日常绕道执行。

写法照竞技场页：读只走 `.get()`（这一节还不存在时不建键），改任何一项就把整节写全。
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QVBoxLayout, QWidget

from wechat_helper.config_io import UserDocument
from wechat_helper.ui.switch import Switch
from wechat_helper.ui.spin import Spin

_SECTION = "工会任务"
_DEFAULTS = {"领取任务奖励": False, "每日捐献": False, "美人鱼砍价": False,
             "砍价时间": 0, "检查间隔分钟": 120}

_HINT = (
    "任务奖励启动先检查一次，再按间隔复查；捐献和砍价每天一次（跨天自动清零）。"
    "战斗、等队友和结算中途不打断，等安全页面再检查，"
    "从领地页底栏的「公会」进去。"
    "先捐献和砍价，任务奖励放在整轮日常任务最后领取。"
)


class GuildPage(QWidget):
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

        self._tasks = Switch()
        self._tasks.toggled.connect(lambda on: self._set("领取任务奖励", on))
        self._row(
            grid, 0, "领取任务奖励", self._tasks,
            "打开「公会任务」弹窗，把能领的逐条领掉，再把上面三个进度宝箱各点一次。"
            "**只点金黄的「领取」**——青绿的「前往」会跳到别的页面去",
        )

        self._claim_interval = Spin()
        self._claim_interval.setObjectName("公会领奖检查间隔分钟")
        self._claim_interval.setRange(1, 1440)
        self._claim_interval.setSuffix(" 分钟")
        self._claim_interval.valueChanged.connect(
            lambda value: self._set("检查间隔分钟", value)
        )
        self._row(
            grid, 1, "检查间隔", self._claim_interval,
            "只管任务奖励，默认 120 分钟。每趟结束后起算；重启会先检查一次。"
            "本次进入失败也等这个间隔再试，避免连续绕道",
        )

        self._donate = Switch()
        self._donate.toggled.connect(lambda on: self._set("每日捐献", on))
        self._row(
            grid, 2, "每日捐献", self._donate,
            "免费捐一次，再用钻石捐两次（次数写死，不可调）。"
            "**这是自动花钻石的地方**，不想花就别开",
        )

        self._bargain = Switch()
        self._bargain.toggled.connect(lambda on: self._set("美人鱼砍价", on))
        self._row(
            grid, 3, "美人鱼砍价", self._bargain,
            "公会页面右下角那位美人鱼，每天砍一次价。"
            "**砍完直接返回，绝不点「我要购买」**",
        )

        self._bargain_hour = QComboBox()
        self._bargain_hour.addItem("立即购买", 0)
        for 时 in range(1, 25):
            self._bargain_hour.addItem(f"{时}点以后", 时)
        self._bargain_hour.currentIndexChanged.connect(
            lambda _i: self._set("砍价时间", self._bargain_hour.currentData())
        )
        self._row(
            grid, 4, "砍价时间", self._bargain_hour,
            "几点以后才去砍。**砍价是公会里所有人一起砍同一件商品，砍得越晚价格越低**，"
            "所以可以把自己这一刀留到晚上。判据是「到点或已过点」——挂机不保证那一刻"
            "恰好在跑，所以之后的任何一轮日常都会把它做掉，每天仍只砍一次",
        )

        self._maze_tasks = Switch()
        self._maze_tasks.toggled.connect(lambda on: self._set("迷宫:领取任务奖励", on))
        self._row(
            grid, 5, "迷宫·任务奖励", self._maze_tasks,
            "公会 → 远征大厅 → 迷宫寻宝 → 任务页，只点金黄的「领取」，不点「前往」。"
            "只做任务与礼包，不走格子、不打怪",
        )

        self._maze_gift = Switch()
        self._maze_gift.toggled.connect(lambda on: self._set("迷宫:领取礼包", on))
        self._row(
            grid, 6, "迷宫·免费礼包", self._maze_gift,
            "只领礼包页最上面的免费项（每日福利；开了「广告会员」才领每日特权礼）。"
            "**付费礼包连坐标都没登记，点不到**",
        )

        self._maze_interval = Spin()
        self._maze_interval.setObjectName("迷宫检查间隔分钟")
        self._maze_interval.setRange(1, 1440)
        self._maze_interval.setSuffix(" 分钟")
        self._maze_interval.valueChanged.connect(
            lambda value: self._set("迷宫:检查间隔分钟", value)
        )
        self._row(
            grid, 7, "迷宫检查间隔", self._maze_interval,
            "默认 120 分钟。迷宫每周二 10:00 开放到周日 23:00，关闭期间进不去会放弃本轮",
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
        v = {**_DEFAULTS, **(self._doc.data.get(_SECTION) or {})}
        self._loading = True
        try:
            self._tasks.setChecked(bool(v["领取任务奖励"]))
            self._claim_interval.setValue(int(v["检查间隔分钟"]))
            self._donate.setChecked(bool(v["每日捐献"]))
            self._bargain.setChecked(bool(v["美人鱼砍价"]))
            i = self._bargain_hour.findData(int(v["砍价时间"]))
            self._bargain_hour.setCurrentIndex(i if i >= 0 else 0)
            m = {"领取任务奖励": False, "领取礼包": False, "检查间隔分钟": 120,
                 **(v.get("迷宫寻宝") or {})}
            self._maze_tasks.setChecked(bool(m["领取任务奖励"]))
            self._maze_gift.setChecked(bool(m["领取礼包"]))
            self._maze_interval.setValue(int(m["检查间隔分钟"]))
        finally:
            self._loading = False

    def _set(self, key: str, value) -> None:
        """**一改就把整节写全**，理由与别处一字不差。"""
        if self._loading:
            return
        section = self._doc.data.setdefault(_SECTION, {})
        section["领取任务奖励"] = self._tasks.isChecked()
        section["检查间隔分钟"] = self._claim_interval.value()
        section["每日捐献"] = self._donate.isChecked()
        section["美人鱼砍价"] = self._bargain.isChecked()
        section["砍价时间"] = self._bargain_hour.currentData()
        section["迷宫寻宝"] = {
            "领取任务奖励": self._maze_tasks.isChecked(),
            "领取礼包": self._maze_gift.isChecked(),
            "检查间隔分钟": self._maze_interval.value(),
        }
        if not key.startswith("迷宫:"):
            section[key] = value
        self.changed.emit()

    # 供测试
    def values(self) -> tuple:
        return (self._tasks.isChecked(), self._donate.isChecked(), self._bargain.isChecked())

    def bargain_hour(self) -> int:
        return self._bargain_hour.currentData()

    def set_bargain_hour(self, 时: int) -> None:
        self._bargain_hour.setCurrentIndex(self._bargain_hour.findData(时))

    def set_claim_tasks(self, on: bool) -> None:
        self._tasks.setChecked(on)

    def claim_interval_value(self) -> int:
        return self._claim_interval.value()

    def set_claim_interval(self, minutes: int) -> None:
        self._claim_interval.setValue(minutes)

    def set_maze(self, tasks: bool, gift: bool, minutes: int = 120) -> None:
        self._maze_tasks.setChecked(tasks)
        self._maze_gift.setChecked(gift)
        self._maze_interval.setValue(minutes)

    def maze_values(self) -> tuple:
        return (self._maze_tasks.isChecked(), self._maze_gift.isChecked(),
                self._maze_interval.value())

    def set_donate(self, on: bool) -> None:
        self._donate.setChecked(on)

    def set_bargain(self, on: bool) -> None:
        self._bargain.setChecked(on)

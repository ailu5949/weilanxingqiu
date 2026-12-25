"""战斗节奏设置（全部战斗共用）；每项独立覆盖，关闭后继续跟随既有节奏。"""
import json
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QGridLayout, QHBoxLayout, QLabel

from wechat_helper.battle_pace import DELAY_KEYS, SCALAR_RANGES, SPEND_KEYS
from wechat_helper.ui.spin import Spin
from wechat_helper.ui.switch import Switch
from wechat_helper.team_workflow import FAST_SUMMON_DELAY_SCALE, READY_SUMMON_MAX_SECONDS


class BattlePaceWidget(QWidget):
    changed = Signal()

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self._doc = doc
        self._loading = False
        self._switches = {}
        self._delays = {}
        self._scalars = {}
        outer = QVBoxLayout(self)
        note = QLabel("合作、保卫宠物、主线／历史关卡、竞技场的战斗共用这一份，包括选卡和英雄详情页。每项打开后单独设置，关闭则跟随原有等待。动作等待可设为0；动画回看和结果确认照常执行。")
        note.setWordWrap(True)
        outer.addWidget(note)
        grid = QGridLayout()
        for row, key in enumerate((*DELAY_KEYS, *SCALAR_RANGES)):
            grid.addWidget(QLabel(key.removesuffix("毫秒")), row, 0)
            switch = Switch()
            switch.toggled.connect(lambda on, k=key: self._toggle(k, on))
            self._switches[key] = switch
            grid.addWidget(switch, row, 1)
            holder = QWidget()
            layout = QHBoxLayout(holder)
            layout.setContentsMargins(0, 0, 0, 0)
            if key in DELAY_KEYS:
                pair = []
                for side in range(2):
                    spin = Spin()
                    spin.setRange(0, 10000)
                    spin.setFixedWidth(100)
                    spin.valueChanged.connect(lambda value, k=key, s=side: self._delay_changed(k, s))
                    pair.append(spin)
                    if side:
                        layout.addWidget(QLabel("～"))
                    layout.addWidget(spin)
                self._delays[key] = tuple(pair)
            else:
                spin = Spin()
                spin.setRange(*SCALAR_RANGES[key])
                spin.setFixedWidth(100)
                spin.valueChanged.connect(lambda value, k=key: self._scalar_changed(k, value))
                self._scalars[key] = spin
                layout.addWidget(spin)
            layout.addWidget(QLabel("毫秒"))
            layout.addStretch(1)
            grid.addWidget(holder, row, 2)
        outer.addLayout(grid)
        spend_hint = QLabel("召唤与强化：开局先招满不强化；招满过一次后按「成型前」的比例穿插强化；"
                            "主C到过成型星级后以强化为主。场上英雄少于下限一律先招。次数设 0 表示那一段不做另一样。")
        spend_hint.setWordWrap(True)
        outer.addWidget(spend_hint)
        self._spend = {}
        for key, (_name, _default, low, high, unit) in SPEND_KEYS.items():
            row_box = QHBoxLayout()
            row_box.addWidget(QLabel(key))
            spin = Spin()
            spin.setRange(low, high)
            spin.setSuffix(f" {unit}")
            spin.setFixedWidth(100)
            spin.valueChanged.connect(lambda value, k=key: self._spend_changed(k, value))
            self._spend[key] = spin
            row_box.addWidget(spin)
            row_box.addStretch(1)
            outer.addLayout(row_box)
        fill_row = QHBoxLayout()
        fill_row.addWidget(QLabel("准备阶段招满即开战"))
        self._fill_only = Switch()
        self._fill_only.toggled.connect(self._fill_changed)
        fill_row.addWidget(self._fill_only)
        fill_row.addStretch(1)
        outer.addLayout(fill_row)
        fill_hint = QLabel("招满即开战开启时：准备阶段先召唤，招满或银币不足就准备；不提前复制、变身或强化，不受准备阶段最长时间影响。连续无效召唤的保护仍生效。")
        fill_hint.setWordWrap(True)
        outer.addWidget(fill_hint)
        hint = QLabel("截图间隔是每轮识别后的额外等待；召唤冷却限制连续召唤的最短间隔。宝箱关闭等待也用于关闭失败后的重试；准备阶段最长时间限制开局铺场，设为0则直接准备。日常任务与招募节奏使用原有设置。宝箱关闭等待、准备阶段两项只对合作有效。保存设置并重新启动运行后生效。")
        hint.setWordWrap(True)
        hint.setProperty("role", "dim")
        outer.addWidget(hint)
        outer.addStretch(1)
        self.reload_from_document()

    def _spend_changed(self, key, value):
        if not self._loading:
            self._section()[key] = value
            self.changed.emit()

    def _fill_changed(self, on):
        if not self._loading:
            self._section()["准备阶段招满即开战"] = on
            self.changed.emit()

    def _section(self):
        section = self._doc.data.get("战斗节奏")
        if section is None:
            # 第一次改：把旧位置「合作模式 → 战斗节奏」里的值搬到顶层。
            section = self._doc.data.get("合作模式", {}).pop("战斗节奏", None) or {}
            self._doc.data["战斗节奏"] = section
        section.setdefault("说明", ["各项可不写，不写时沿用原有等待；单位为毫秒。", "动作等待区间包含最短和最长；合成、复制回看与防白召唤确认照常执行。"])
        return section

    def reload_from_document(self):
        self._loading = True
        try:
            section = self._doc.data.get("战斗节奏")
            if section is None:
                section = self._doc.data.get("合作模式", {}).get("战斗节奏")
            section = section or {}
            delay = self._doc.data.get("点击后等待毫秒", {"最短": 800, "最长": 1600})
            try:
                runtime = json.loads(self._doc.path.with_name("runtime.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                runtime = {}
            inherited_scalars = {
                "截图间隔毫秒": runtime.get("capture_interval_ms", 150),
                "召唤冷却毫秒": round(runtime.get("action_cooldown_seconds", .5) * 1000),
                "宝箱关闭等待毫秒": round(runtime.get("chest_retry_seconds", 2.) * 1000),
                "准备阶段最长毫秒": round(READY_SUMMON_MAX_SECONDS * 1000),
            }
            for key, (low, high) in self._delays.items():
                scale = FAST_SUMMON_DELAY_SCALE if key == "准备阶段召唤等待毫秒" else 1
                inherited = {name: round(delay[name] * scale) for name in ("最短", "最长")}
                value = section.get(key, inherited)
                low.setValue(value["最短"])
                high.setValue(value["最长"])
            for key, spin in self._scalars.items():
                spin.setValue(section.get(key, inherited_scalars[key]))
            for key, spin in self._spend.items():
                spin.setValue(section.get(key, SPEND_KEYS[key][1]))
            self._fill_only.setChecked(section.get("准备阶段招满即开战", False))
            for key, switch in self._switches.items():
                switch.setChecked(key in section)
                self._enable_controls(key, key in section)
        finally:
            self._loading = False

    def _enable_controls(self, key, on):
        controls = self._delays.get(key, (self._scalars.get(key),))
        for control in controls:
            control.setEnabled(on)

    def _toggle(self, key, on):
        if self._loading:
            return
        self._enable_controls(key, on)
        if not on:
            self._section().pop(key, None)
        elif key in self._delays:
            self._write_delay(key)
        else:
            self._section()[key] = self._scalars[key].value()
        self.changed.emit()

    def _write_delay(self, key):
        low, high = self._delays[key]
        self._section()[key] = {"最短": low.value(), "最长": high.value()}

    def _delay_changed(self, key, side):
        if self._loading or not self._switches[key].isChecked():
            return
        low, high = self._delays[key]
        self._loading = True
        try:
            if low.value() > high.value():
                (high if side == 0 else low).setValue((low if side == 0 else high).value())
        finally:
            self._loading = False
        self._write_delay(key)
        self.changed.emit()

    def _scalar_changed(self, key, value):
        if not self._loading and self._switches[key].isChecked():
            self._section()[key] = value
            self.changed.emit()

    def override_switch(self, key):
        return self._switches[key]

    def delay_spins(self, key):
        return self._delays[key]

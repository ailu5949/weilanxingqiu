# -*- coding: utf-8 -*-
"""逐英雄合成规则表。

**行集合 = 素材目录里扫到的英雄 ∪ 配置里已列出的英雄。** 不维护一份英雄名单：
名单要跟着游戏更新，而忘记更新的表现是「新英雄根本配不了」。素材目录本来就得放
模板图才能识别，拿它当来源等于让「能识别的英雄」和「能配置的英雄」自动一致。

**没配置的英雄显示成灰色的「使用默认值」行。** 这是本控件最要紧的一件事：
`config.py` 的语义是「没写进表的英雄整组用默认值」，而设计原型假设 12 个英雄各占
一行全量落盘——那样「默认值」这个概念就消失了，谁也说不清某个英雄是自己设成 4 星
还是恰好等于默认。灰行 + 「恢复默认」按钮让这个语义在界面上可见、可逆。

**改动灰行的任一项就把该英雄四项一起落盘。** `config.py:_parse_hero_rule` 要求
列出的英雄必须写全四项，缺一项启动即报错。只写被改的那一项会造出一份下次启动就
起不来的配置。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from wechat_helper.policy.battle_policy import (
    BOARD_SLOT_COUNT,
    DEFAULT_MAX_STAR,
    DEFAULT_MIN_KEEP,
    HeroMergeRule,
)
from wechat_helper.ui.spin import Spin
from wechat_helper.game_catalog import DEFAULT_HERO_ASSET_ROOT, heroes
from wechat_helper.ui.switch import Switch

#: 表里那四项的中文名与取值范围，与 `config.py:_HERO_RULE_FIELDS` 一致。
#: **不可自行放宽**：放宽只会让界面配得出保存时被拒的值。
FIELD_MAX_STAR = "最高星级"
FIELD_MIN_KEEP = "最少保留"
FIELD_MAX_TOTAL_STAR = "总星级上限"
FIELD_ONLY_WHEN_FULL = "棋盘未满不合成"
#: 可以不写的那一项（`config.py:_HERO_RULE_OPTIONAL`），0 表示不限。
FIELD_STOP_AFTER = "出现几星后停合"
#: 同样可以不写的开关（`config.py:_HERO_RULE_OPTIONAL_FLAGS`），不写取 false。
FIELD_NEED_CONNECTED = "需要相连"
FIELD_RELAX_KEEP = "僵局放宽最少保留"

_RANGES = {
    FIELD_MAX_STAR: (1, DEFAULT_MAX_STAR),
    FIELD_MIN_KEEP: (0, BOARD_SLOT_COUNT),
    FIELD_MAX_TOTAL_STAR: (0, BOARD_SLOT_COUNT * DEFAULT_MAX_STAR),
    FIELD_STOP_AFTER: (0, DEFAULT_MAX_STAR),
}

#: 默认值。与 `HeroMergeRule` 的字段默认值同源，不另写一份数字。
_DEFAULTS = {
    FIELD_MAX_STAR: DEFAULT_MAX_STAR,
    FIELD_MIN_KEEP: DEFAULT_MIN_KEEP,
    FIELD_MAX_TOTAL_STAR: HeroMergeRule().max_total_star,
    FIELD_ONLY_WHEN_FULL: HeroMergeRule().merge_only_when_full,
    FIELD_STOP_AFTER: HeroMergeRule().stop_after_star,
    FIELD_NEED_CONNECTED: HeroMergeRule().need_connected,
    FIELD_RELAX_KEEP: HeroMergeRule().relax_keep_when_stuck,
}

_COLUMNS = (
    "英雄", FIELD_MAX_STAR, FIELD_MIN_KEEP, FIELD_MAX_TOTAL_STAR, "几星后停合",
    FIELD_ONLY_WHEN_FULL, FIELD_NEED_CONNECTED, "僵局放宽保留", "说明", "",
)
#: 各列的下标。列多了一项之后，散落的数字字面量最容易错位。
_COL_SWITCH, _COL_CONNECT, _COL_RELAX, _COL_NOTE, _COL_RESET = 5, 6, 7, 8, 9

#: 英雄名单来自公共库（`game_catalog`），界面不自己扫素材——那是业务知识，
#: 而 `ui/` 不放业务判定。留这个别名只为不改本文件里的默认参数写法。
_HERO_ASSET_ROOT = DEFAULT_HERO_ASSET_ROOT


def describe_rule(rule: dict) -> str:
    """把一行设置复述成中文。

    措辞刻意与 `config/用户设置.json` 里「说明」块对齐（「未满不动」／「未满也合」），
    否则界面和配置文件读起来像在讲两套规则。
    """
    max_star = rule.get(FIELD_MAX_STAR, _DEFAULTS[FIELD_MAX_STAR])
    min_keep = rule.get(FIELD_MIN_KEEP, _DEFAULTS[FIELD_MIN_KEEP])
    total = rule.get(FIELD_MAX_TOTAL_STAR, _DEFAULTS[FIELD_MAX_TOTAL_STAR])
    only_full = rule.get(FIELD_ONLY_WHEN_FULL, _DEFAULTS[FIELD_ONLY_WHEN_FULL])
    stop_after = rule.get(FIELD_STOP_AFTER, _DEFAULTS[FIELD_STOP_AFTER])

    parts = [
        "完全不合" if max_star <= 1 else f"升到 {max_star} 星停手",
        "不必保留" if not min_keep else f"保留 {min_keep} 个",
        "总星级不限" if not total else f"总星级 ≤ {total}",
        "未满不动" if only_full else "未满也合",
    ]
    if stop_after:
        parts.append(f"出现 {stop_after} 星后停合")
    if rule.get(FIELD_NEED_CONNECTED, _DEFAULTS[FIELD_NEED_CONNECTED]):
        parts.append("需要相连（相连的最后才合/变）")
    if rule.get(FIELD_RELAX_KEEP, _DEFAULTS[FIELD_RELAX_KEEP]):
        parts.append("僵局时放宽最少保留")
    return " · ".join(parts)


def scan_hero_names(asset_root: Path = _HERO_ASSET_ROOT) -> tuple[str, ...]:
    """有模板图的英雄名。**转调公共库**，本模块不自己扫目录。

    英雄名单是游戏事实，属于公共库（`game_catalog`）而不是某一份配置——换配置方案
    不该改变游戏里有几个英雄。界面另扫一遍的话，哪天改了取名规则就会出现「程序
    认得出、界面列不出」这种对不上的状态。
    """
    return heroes(asset_root=asset_root)


class HeroRulesTable(QWidget):
    """逐英雄合成规则表。直接改传进来的 `rules` 字典（即配置里的「英雄合成规则」节）。"""

    changed = Signal()

    def __init__(self, rules: dict, parent=None, asset_root: Path = _HERO_ASSET_ROOT) -> None:
        super().__init__(parent)
        self._rules = rules
        self._asset_root = asset_root
        self._loading = False
        #: 英雄名 → 该行的行号与控件引用。有了它就不必从布局里把控件「捞」出来，
        #: 而捞控件的写法（layout().itemAt(0).widget()）一旦布局变动就会静默取错。
        self._rows: dict[str, dict] = {}
        #: 灰行（「使用默认值」）的文字颜色，由 QSS 用 `qproperty-dimColor` 注入。
        #: 兜底值只在样式还没套上时用得到。
        self._dim_color = QColor("#6e6c66")
        self._build()
        self.reload()

    def _get_dim_color(self) -> QColor:
        return self._dim_color

    def _set_dim_color(self, color: QColor) -> None:
        """QSS 注入灰行颜色。切主题时 Qt 会重新调它，这里顺手把所有行刷一遍。"""
        self._dim_color = QColor(color)
        for hero in list(self._rows):
            self._refresh_row_view(hero)

    dimColor = Property(QColor, _get_dim_color, _set_dim_color)

    # ---------- 装配 ----------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        header = QHBoxLayout()
        title = QLabel("逐英雄合成规则")
        title.setProperty("role", "group")
        header.addWidget(title)
        self._summary = QLabel("")
        self._summary.setProperty("role", "dim")
        header.addWidget(self._summary)
        header.addStretch(1)
        outer.addLayout(header)

        self._table = QTableWidget(0, len(_COLUMNS))
        self._table.setHorizontalHeaderLabels(_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionMode(QAbstractItemView.NoSelection)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        head = self._table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Fixed)
        self._table.setColumnWidth(0, 82)
        for column in range(1, _COL_NOTE):
            head.setSectionResizeMode(column, QHeaderView.Fixed)
            self._table.setColumnWidth(column, 92)
        head.setSectionResizeMode(_COL_NOTE, QHeaderView.Stretch)
        head.setSectionResizeMode(_COL_RESET, QHeaderView.Fixed)
        self._table.setColumnWidth(_COL_RESET, 84)
        outer.addWidget(self._table)

        note = QLabel(
            "灰色的行表示这个英雄没写进配置、整组用默认值；改动其中任何一项就会把它"
            "全部设置一起写进配置。「恢复默认」把该英雄整节删掉，回到默认值。"
            "「几星后停合」：场上这个英雄只要有一个到了这个星级，它就不再合成（0 = 不限）。"
            "「需要相连」：打开后这个英雄已经上下左右相连的个体，合成与变身的优先级放到最低"
            "（先合、先变不相连的；雷神的电弧只在相连时才有）。"
            "「僵局放宽保留」：棋盘坐满而格子没开满时，这个英雄的「最少保留」让位于开格子"
            "（雷神的优先级是相连、星级、数量；剑仙、强袭数量一到就出战斗力，别开）。"
        )
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        outer.addWidget(note)

    # ---------- 数据 ----------

    def hero_names(self) -> tuple[str, ...]:
        """表里所有英雄名。僵局合成顺序控件与本表共用这一份，不另抄。"""
        configured = self._rules.get("英雄", {})
        names = set(scan_hero_names(self._asset_root)) | set(configured)
        return tuple(sorted(names))

    def _hero_rules(self) -> dict:
        return self._rules.setdefault("英雄", {})

    def reload(self) -> None:
        """按当前 `rules` 重建整张表。

        **只在行集合可能变化时调用**（首次构建、撤销修改、从磁盘重新加载）。编辑
        单元格时**绝不**走这里：`reload` 会 `setCellWidget` 覆盖旧控件，而覆盖等于
        销毁——从某个 spinbox 自己的 `valueChanged` 里销毁它是未定义行为，实测表现
        是整行单元格内容错位（英雄名那一格变成了按钮），顺带还丢焦点。编辑走
        :meth:`_refresh_row_view`，它只改文字与颜色，不碰控件。
        """
        self._loading = True
        try:
            names = self.hero_names()
            self._table.setRowCount(0)  # 先清空，避免旧控件残留在超出新行数的位置
            self._table.setRowCount(len(names))
            self._rows = {}
            for row, hero in enumerate(names):
                self._build_row(row, hero)
        finally:
            self._loading = False
        self._refresh_summary()

    def _build_row(self, row: int, hero: str) -> None:
        rule = self._effective_rule(hero)

        name_item = QTableWidgetItem(hero)
        name_item.setFlags(Qt.ItemIsEnabled)
        self._table.setItem(row, 0, name_item)

        spins: dict[str, Spin] = {}
        for column, field in enumerate(
            (FIELD_MAX_STAR, FIELD_MIN_KEEP, FIELD_MAX_TOTAL_STAR, FIELD_STOP_AFTER), start=1
        ):
            low, high = _RANGES[field]
            spin = Spin()
            spin.setRange(low, high)
            if field in (FIELD_MAX_TOTAL_STAR, FIELD_STOP_AFTER):
                # 0 显示成「不限」，与配置里「0 表示不限制」的约定一致。
                spin.setSpecialValueText("不限")
            spin.setValue(int(rule[field]))
            spin.valueChanged.connect(
                lambda value, h=hero, f=field: self._on_field_changed(h, f, value)
            )
            spins[field] = spin
            self._table.setCellWidget(row, column, self._center(spin))

        switch = Switch()
        switch.setChecked(bool(rule[FIELD_ONLY_WHEN_FULL]))
        switch.toggled.connect(
            lambda on, h=hero: self._on_field_changed(h, FIELD_ONLY_WHEN_FULL, on)
        )
        self._table.setCellWidget(row, _COL_SWITCH, self._center(switch))

        connect = Switch()
        connect.setChecked(bool(rule[FIELD_NEED_CONNECTED]))
        connect.toggled.connect(
            lambda on, h=hero: self._on_field_changed(h, FIELD_NEED_CONNECTED, on)
        )
        self._table.setCellWidget(row, _COL_CONNECT, self._center(connect))

        relax = Switch()
        relax.setChecked(bool(rule[FIELD_RELAX_KEEP]))
        relax.toggled.connect(
            lambda on, h=hero: self._on_field_changed(h, FIELD_RELAX_KEEP, on)
        )
        self._table.setCellWidget(row, _COL_RELAX, self._center(relax))

        note_item = QTableWidgetItem("")
        note_item.setFlags(Qt.ItemIsEnabled)
        self._table.setItem(row, _COL_NOTE, note_item)

        reset = QPushButton("恢复默认")
        reset.clicked.connect(lambda _checked=False, h=hero: self._reset_hero(h))
        self._table.setCellWidget(row, _COL_RESET, self._center(reset))
        self._table.setRowHeight(row, 30)

        self._rows[hero] = {
            "row": row,
            "spins": spins,
            "switch": switch,
            "connect": connect,
            "relax": relax,
            "reset": reset,
        }
        self._refresh_row_view(hero)

    def _effective_rule(self, hero: str) -> dict:
        """该英雄实际生效的四项：配置里有就用它，没有则整组用默认值。"""
        configured = self._hero_rules().get(hero)
        if isinstance(configured, dict):
            return {field: configured.get(field, _DEFAULTS[field]) for field in _DEFAULTS}
        return dict(_DEFAULTS)

    def _refresh_row_view(self, hero: str) -> None:
        """只刷新一行的文字、颜色与按钮状态。**不创建也不销毁任何控件。**"""
        entry = self._rows.get(hero)
        if entry is None:
            return
        row = entry["row"]
        is_default = not isinstance(self._hero_rules().get(hero), dict)
        rule = self._effective_rule(hero)

        # 正常行**清掉**显式前景色，交给 QSS 决定；灰行用由 QSS 注入的 dim 色。
        #
        # 原先这里取 `self.palette().text()` 写成显式前景色，结果在主窗口里整列几乎
        # 看不见：主窗口是先建页面、后套 QSS 的，构造时取到的是 Qt 默认调色板，而
        # 一旦写成显式前景色，之后 QSS 再也覆盖不了。单独冒烟时先套了样式所以没暴露。
        brush = QBrush(self._dim_color) if is_default else QBrush()
        for column in (0, _COL_NOTE):
            item = self._table.item(row, column)
            if item is not None:
                item.setForeground(brush)

        note = self._table.item(row, _COL_NOTE)
        if note is not None:
            text = (
                f"使用默认值（{describe_rule(rule)}）" if is_default else describe_rule(rule)
            )
            note.setText(text)
            # 列宽不够时 Qt 会把尾部截成「…」，而被截掉的恰是「棋盘未满合不合」
            # 这一项。tooltip 留一份完整的。
            note.setToolTip(text)
        entry["reset"].setEnabled(not is_default)

    def _center(self, widget: QWidget) -> QWidget:
        holder = QWidget()
        box = QHBoxLayout(holder)
        box.setContentsMargins(4, 2, 4, 2)
        box.addWidget(widget)
        box.addStretch(1)
        return holder

    # ---------- 改动 ----------

    def _on_field_changed(self, hero: str, field: str, value) -> None:
        if self._loading:
            return
        rules = self._hero_rules()
        entry = rules.get(hero)
        if not isinstance(entry, dict):
            # 从灰行转成真实小节：**四项一起写**。`config.py:_parse_hero_rule` 要求
            # 列出的英雄必须写全四项，缺一项启动即报错——只写被改的那一项会造出一份
            # 下次启动就起不来的配置。写入的另外三项取自「当前生效值」，也就是默认值，
            # 所以落盘后的行为与落盘前完全一致，只是从此显式可见。
            entry = dict(self._effective_rule(hero))
            rules[hero] = entry
        entry[field] = value
        self._refresh_row_view(hero)
        self._refresh_summary()
        self.changed.emit()

    def _reset_hero(self, hero: str) -> None:
        rules = self._hero_rules()
        if hero in rules:
            del rules[hero]
        # 控件要回到默认值，但这一步不能被当成使用者的改动，否则刚删掉的小节会被
        # 立刻写回去。
        entry = self._rows.get(hero)
        if entry is not None:
            self._loading = True
            try:
                for field, spin in entry["spins"].items():
                    spin.setValue(int(_DEFAULTS[field]))
                entry["switch"].setChecked(bool(_DEFAULTS[FIELD_ONLY_WHEN_FULL]))
                entry["connect"].setChecked(bool(_DEFAULTS[FIELD_NEED_CONNECTED]))
                entry["relax"].setChecked(bool(_DEFAULTS[FIELD_RELAX_KEEP]))
            finally:
                self._loading = False
        self._refresh_row_view(hero)
        self._refresh_summary()
        self.changed.emit()

    def _refresh_summary(self) -> None:
        configured = len(
            [h for h, v in self._hero_rules().items() if isinstance(v, dict)]
        )
        total = len(self.hero_names())
        self._summary.setText(f"已单独配置 {configured} 个，其余 {total - configured} 个用默认值")

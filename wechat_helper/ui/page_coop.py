# -*- coding: utf-8 -*-
"""合作模式页：整块启停、当队长/当队员、以及两个角色各自的打法配置。

自上而下：启用开关 → 角色页签 → 该角色的启用开关 → 技能优先级文件行 →
英雄合成规则（场上下限 + 僵局顺序双栏 + 逐英雄表）。队员页签额外有难度层数。

**队长页签不显示难度层数。** `config.py:_ROLE_REQUIRED_FIELDS` 刻意只让队员有这
一项——队长自己发起，不进招募频道筛难度；给队长也画一个等于逼人填一个不会被读的值。
"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from wechat_helper.config_io import UserDocument
from wechat_helper.difficulty_catalog import (
    LayerStatus,
    classify_layer,
    load_difficulty_catalog,
)
from wechat_helper.policy.battle_policy import BOARD_SLOT_COUNT
from wechat_helper.skill_catalog import read_priority_entries, write_priority_entries
from wechat_helper.ui.spin import Spin
from wechat_helper.ui.switch import Switch
from wechat_helper.ui.widget_hero_rules import HeroRulesTable
from wechat_helper.ui.widget_skill_order import SkillOrderWidget

#: 配置里的键名。集中在这里，免得散落在各处拼字符串。
_COOP = "合作模式"
_ENABLED = "启用"
_AS_CAPTAIN = "当队长"
_AS_MEMBER = "当队员"
_SKILL_FILE = "技能优先级文件"
_MERGE_RULES = "英雄合成规则"
_DIFFICULTY = "难度层数"
_MIN_ON_BOARD = "场上英雄数下限"
_DEADLOCK_ORDER = "僵局合成顺序"

_ROLE_CAPTAIN = "队长"
_ROLE_MEMBER = "队员"

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


class CoopPage(QWidget):
    """合作模式页。直接改 `doc.data["合作模式"]`。"""

    changed = Signal()

    def __init__(self, doc: UserDocument, parent=None) -> None:
        super().__init__(parent)
        self._doc = doc
        self._loading = False
        self._role_widgets: dict[str, RoleSection] = {}
        #: `{配置键: 开关}`，三个键与配置里同一层的三项一一对应。
        self._switches: dict[str, Switch] = {}
        self._build()
        self.reload_from_document()

    # ---------- 装配 ----------

    def _coop(self) -> dict:
        return self._doc.data.setdefault(_COOP, {})

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(8)

        outer.addLayout(self._build_header())
        self._disabled_hint = QLabel(
            "「启用」已关闭。目前只实现了合作模式这一项，关掉它等于什么都不做"
            "——这份设置也存不进去（启动时会被拦下）。"
        )
        self._disabled_hint.setProperty("role", "error")
        self._disabled_hint.setWordWrap(True)
        outer.addWidget(self._disabled_hint)

        self._role_hint = QLabel("")
        self._role_hint.setProperty("role", "dim")
        self._role_hint.setWordWrap(True)
        outer.addWidget(self._role_hint)

        self._tabs = QTabWidget()
        for role in (_ROLE_CAPTAIN, _ROLE_MEMBER):
            section = RoleSection(self._doc, role)
            section.changed.connect(self._on_section_changed)
            self._role_widgets[role] = section
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(section)
            self._tabs.addTab(scroll, role)
        outer.addWidget(self._tabs, stretch=1)

    def _build_header(self) -> QVBoxLayout:
        """三个开关摞在一起：启用 / 当队长 / 当队员。

        **摆在一起是因为配置里它们本来就是同一层的三个兄弟。** `用户设置.json` 的
        「合作模式」下并列着 `启用`、`当队长`、`当队员`，而 `队长`／`队员` 那两个
        小节装的是各自的**打法配置**（技能优先级、合成规则、难度层）。

        原先「当队长」被画进了队长页签里，看起来像是队长小节的一个字段——而它并不是。
        于是「这个开关在哪儿改」和「改了它影响哪一块」都对不上号，还得为了关掉队员
        先切到队员页签。现在三个一眼看全、一处切换。
        """
        box = QVBoxLayout()
        box.setSpacing(4)
        box.addLayout(
            self._switch_row(
                _ENABLED,
                "启用合作模式",
                "这一整块要不要跑。将来别的活动各占一节，届时可以只开某一项",
            )
        )
        box.addLayout(
            self._switch_row(
                _AS_CAPTAIN, _AS_CAPTAIN, "自己发起招募、花自己的挑战票"
            )
        )
        box.addLayout(
            self._switch_row(
                _AS_MEMBER, _AS_MEMBER, "去招募频道抢别人开好的队，花的是队长的票"
            )
        )
        return box

    def _switch_row(self, key: str, label_text: str, note_text: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)

        label = QLabel(label_text)
        label.setFixedWidth(110)
        row.addWidget(label)

        switch = Switch()
        switch.toggled.connect(lambda on, k=key: self._set_coop(k, on))
        self._switches[key] = switch
        row.addWidget(switch)

        note = QLabel(note_text)
        note.setProperty("role", "dim")
        row.addWidget(note)
        row.addStretch(1)
        return row

    # ---------- 供外部与测试用的读法 ----------

    def role_section(self, role: str) -> "RoleSection":
        """取某个角色（`队长`／`队员`）的那一块打法配置。"""
        return self._role_widgets[role]

    def header_switches(self) -> tuple[str, ...]:
        """页头那几个开关对应的配置键。"""
        return tuple(self._switches)

    def role_switch(self, role: str) -> Switch:
        """某个角色的启停开关。它在页头，不在页签里。"""
        return self._switches[_AS_CAPTAIN if role == _ROLE_CAPTAIN else _AS_MEMBER]

    def set_coop_enabled(self, on: bool) -> None:
        """等价于人手拨「启用合作模式」那个开关。"""
        self._switches[_ENABLED].setChecked(bool(on))

    def set_role_enabled(self, role: str, on: bool) -> None:
        """等价于人手拨「当队长」／「当队员」那个开关。"""
        self.role_switch(role).setChecked(bool(on))

    # ---------- 读写 ----------

    def reload_from_document(self) -> None:
        coop = self._coop()
        self._loading = True
        try:
            self._switches[_ENABLED].setChecked(bool(coop.get(_ENABLED, True)))
            self._switches[_AS_CAPTAIN].setChecked(bool(coop.get(_AS_CAPTAIN, False)))
            self._switches[_AS_MEMBER].setChecked(bool(coop.get(_AS_MEMBER, False)))
            for section in self._role_widgets.values():
                section.reload_from_document()
        finally:
            self._loading = False
        self._refresh_state()

    def _set_coop(self, key: str, value) -> None:
        if self._loading:
            return
        self._coop()[key] = value
        self._refresh_state()
        self.changed.emit()

    def _on_section_changed(self) -> None:
        self._refresh_state()
        self.changed.emit()

    def _refresh_state(self) -> None:
        """刷新提示文案、页签上的启用状态、以及整块的可用性。"""
        coop = self._coop()
        enabled = bool(coop.get(_ENABLED, True))
        as_captain = bool(coop.get(_AS_CAPTAIN, False))
        as_member = bool(coop.get(_AS_MEMBER, False))

        self._disabled_hint.setVisible(not enabled)
        self._tabs.setEnabled(enabled)

        if as_captain and as_member:
            hint = (
                "两个都开：既定设计是按票券驱动轮换（有票当队长发起，票用完转当队员"
                "去蹭别人的队）。轮换尚未实现，本次会按队长跑，启动时也会提示一句。"
            )
        elif as_captain:
            hint = "仅以队长身份运行：自己发起招募，花自己的挑战票。"
        elif as_member:
            hint = "仅以队员身份运行：去招募频道抢别人开好的队，花的是队长的票。"
        else:
            hint = "两个角色都关着，等于什么都不做——这份设置存不进去，至少打开一个。"
        self._role_hint.setText(hint)
        self._role_hint.setProperty(
            "role", "error" if not (as_captain or as_member) else "dim"
        )
        self._role_hint.style().unpolish(self._role_hint)
        self._role_hint.style().polish(self._role_hint)

        for index, role in enumerate((_ROLE_CAPTAIN, _ROLE_MEMBER)):
            on = as_captain if role == _ROLE_CAPTAIN else as_member
            self._tabs.setTabText(index, f"{role}（{'启用' if on else '停用'}）")
            # 角色关掉时那一页整块置灰。页签标题上的「停用」两个字太轻——原先只有它，
            # 于是关着的角色照样能点能改，「这一节到底跑不跑」看不出来。
            self._role_widgets[role].set_active(on)


class RoleSection(QWidget):
    """一个角色（队长／队员）的全部打法配置。"""

    changed = Signal()

    def __init__(self, doc: UserDocument, role: str, parent=None) -> None:
        super().__init__(parent)
        self._doc = doc
        self._role = role
        self._is_member = role == _ROLE_MEMBER
        self._loading = False
        self._layer_buttons: dict[str, QPushButton] = {}
        self._catalog = load_difficulty_catalog()
        self._build()
        self.reload_from_document()

    # ---------- 取数 ----------

    def _coop(self) -> dict:
        return self._doc.data.setdefault(_COOP, {})

    def _section(self) -> dict:
        return self._coop().setdefault(self._role, {})

    def _rules(self) -> dict:
        return self._section().setdefault(_MERGE_RULES, {})

    # ---------- 装配 ----------

    def _build(self) -> None:
        """角色区 = 这个角色的**打法配置**（技能文件行 + 若干子页签）。

        **不含启停开关**：`当队长`／`当队员` 在配置里是「合作模式」下与 `启用` 并列
        的兄弟，不是 `队长`／`队员` 小节的字段。把它画进页签里会让人以为它属于这一节，
        而且要关掉队员还得先切到队员页签。三个开关统一在页头，见 `CoopPage._build_header`。

        分子页签是因为几块内容都很高：技能优先级要左右双栏，合成规则要一张表加僵局
        顺序双栏，硬塞在同一页会让两边都只剩几行可见（P1 时就是那样，实测两处都得滚）。

        **主体单独装进 `self._body`，是为了让页头那个开关真的管事。** 原先它只写配置、
        界面纹丝不动：队员关着，队员页里的技能表、合成规则、难度层照样能点能改。于是
        「这一节到底跑不跑」在界面上无从判断，只能回去读 JSON。
        """
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)

        self._off_hint = QLabel("")
        self._off_hint.setProperty("role", "dim")
        self._off_hint.setWordWrap(True)
        outer.addWidget(self._off_hint)

        self._body = QWidget()
        body = QVBoxLayout(self._body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        body.addLayout(self._build_skill_file_row())
        body.addWidget(self._separator())

        self._sub_tabs = QTabWidget()
        if self._is_member:
            # 排在最前：难度层是队员路线最常改的一项。它曾被塞在「英雄合成规则」
            # 子页签的顶部——和合成毫无关系，还要点两层才看得到。
            self._sub_tabs.addTab(self._build_difficulty_tab(), "难度层数")
        self._sub_tabs.addTab(self._build_skill_tab(), "技能优先级")
        self._merge_tab = self._build_merge_tab()
        self._sub_tabs.addTab(self._merge_tab, "英雄合成规则")
        body.addWidget(self._sub_tabs, stretch=1)
        outer.addWidget(self._body, stretch=1)

    def _build_difficulty_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(10, 10, 10, 10)
        box.addLayout(self._build_difficulty_block())
        box.addStretch(1)
        return page

    def _build_skill_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(10, 10, 10, 10)
        self._skill_order = SkillOrderWidget()
        self._skill_order.changed.connect(self._on_skill_order_changed)
        box.addWidget(self._skill_order)
        hint = QLabel(
            "这一页的改动会立刻写回上面那个 TXT，不经过「保存设置」——那个按钮管的是"
            "用户设置.json，两个文件挂同一个按钮会让「点了保存到底存了哪些」说不清。"
            "因此技能顺序没有「撤销修改」；写回是原子的，且注释头原样保留，随时可以直接"
            "编辑那个 TXT。"
        )
        hint.setProperty("role", "dim")
        hint.setWordWrap(True)
        box.addWidget(hint)
        return page

    def _build_merge_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(10, 10, 10, 10)
        box.setSpacing(10)
        box.addLayout(self._build_merge_head())

        self._hero_table = HeroRulesTable(self._rules())
        self._hero_table.changed.connect(self._on_hero_table_changed)
        box.addWidget(self._hero_table, stretch=1)
        return page

    def _separator(self) -> QWidget:
        line = QFrame()
        line.setProperty("role", "sep")
        line.setFixedHeight(1)
        return line

    def _build_skill_file_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        label = QLabel("技能优先级文件")
        label.setFixedWidth(110)
        row.addWidget(label)

        self._skill_path = QLabel("")
        self._skill_path.setProperty("role", "monoText")
        self._skill_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self._skill_path)

        self._skill_count = QLabel("")
        self._skill_count.setProperty("role", "dim")
        row.addWidget(self._skill_count)

        self._open_skill = QPushButton("打开文件")
        self._open_skill.clicked.connect(self._open_skill_file)
        row.addWidget(self._open_skill)
        row.addStretch(1)
        return row

    def _build_difficulty_block(self) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(4)

        head = QHBoxLayout()
        title = QLabel("难度层数（可多选）")
        title.setProperty("role", "group")
        head.addWidget(title)
        self._difficulty_summary = QLabel("")
        self._difficulty_summary.setProperty("role", "dim")
        head.addWidget(self._difficulty_summary)
        head.addStretch(1)
        box.addLayout(head)

        if not self._catalog.available:
            # 清单读不到时退化为手工输入，而不是显示一个空列表——空列表看起来像
            # 「没有任何层可选」，那是个误导。
            self._layer_edit = QLineEdit()
            self._layer_edit.setPlaceholderText("第10层, 第11层, 彩虹1层")
            self._layer_edit.editingFinished.connect(self._on_layer_text_changed)
            box.addWidget(self._layer_edit)
            fallback = QLabel(
                "难度层清单（config/难度层清单.json）读不到，已退化为手工输入，"
                "用逗号分隔。格式形如「第10层」或「彩虹1层」。"
            )
            fallback.setProperty("role", "error")
            fallback.setWordWrap(True)
            box.addWidget(fallback)
            return box

        self._layer_edit = None
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        for index, layer in enumerate(self._catalog.layers):
            button = QPushButton(layer)
            button.setCheckable(True)
            status = classify_layer(layer, self._catalog)
            # 缺字模走属性而不是靠 `:disabled` 认：角色开关关掉时整块也会 disabled，
            # 那时若共用一种外观，每个选中的层都会变成「缺字模」的红框——纯误报。
            button.setProperty("noTemplate", status is LayerStatus.NO_TEMPLATE)
            if status is LayerStatus.NO_TEMPLATE:
                # 没字模的层配了也勾不上，而且不报错。置灰是不让人配出一个必然
                # 无效的值——这正是难度层清单存在的理由。
                button.setEnabled(False)
                button.setText(f"{layer}（缺字模）")
                button.setToolTip(
                    "招募频道里认不出这一层，配了也永远勾不上（不会报错）。"
                    "要用它得先补 recruit_detector 的字模取材。"
                )
            else:
                button.setToolTip("有字模，可以勾上")
            button.clicked.connect(
                lambda _checked=False, l=layer: self._toggle_layer(l)
            )
            self._layer_buttons[layer] = button
            grid.addWidget(button, index // 6, index % 6)
        box.addLayout(grid)

        note = QLabel(
            "只加入所选层数的房间。灰掉的层是没有字模的：招募频道里认不出来，"
            "配了也永远勾不上。清单在 config/难度层清单.json，游戏加层就改它。"
        )
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        box.addWidget(note)
        return box

    def _build_merge_head(self) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(6)

        row = QHBoxLayout()
        label = QLabel("场上英雄数下限")
        label.setFixedWidth(110)
        row.addWidget(label)
        self._min_on_board = Spin()
        self._min_on_board.setRange(0, BOARD_SLOT_COUNT)
        self._min_on_board.setSpecialValueText("不限制")
        self._min_on_board.setSuffix(" 个")
        self._min_on_board.valueChanged.connect(
            lambda value: self._set_rule(_MIN_ON_BOARD, value)
        )
        row.addWidget(self._min_on_board)
        note = QLabel("场上英雄总数低于它，谁都不合，先把场面铺开")
        note.setProperty("role", "dim")
        row.addWidget(note)
        row.addStretch(1)
        box.addLayout(row)

        box.addLayout(self._build_deadlock_order())
        return box

    def _build_deadlock_order(self) -> QHBoxLayout:
        """僵局合成顺序：左「已排序」、右「未列入」。

        做成双栏而不是要求全排列，是为了保住现有语义——`config.py` 允许部分列表，
        表外英雄自动排最后。强制全排列会在游戏出新英雄时启动即失败。
        """
        row = QHBoxLayout()
        row.setSpacing(10)

        left = QVBoxLayout()
        left_title = QLabel("僵局合成顺序（拖动排序，越靠上越先合）")
        left_title.setProperty("role", "group")
        left.addWidget(left_title)
        self._order_list = QListWidget()
        self._order_list.setDragDropMode(QAbstractItemView.InternalMove)
        # 高度要放得下常见的英雄数（现在 4 个）。118px 时第 4 行被截在滚动条里，
        # 而「顺序」这件事恰恰要一眼看到全部才判断得出来。
        self._order_list.setFixedHeight(152)
        self._order_list.model().rowsMoved.connect(lambda *_: self._on_order_changed())
        left.addWidget(self._order_list)
        move_out = QPushButton("移出 →")
        move_out.clicked.connect(self._move_out)
        left.addWidget(move_out)
        row.addLayout(left, stretch=1)

        right = QVBoxLayout()
        right_title = QLabel("未列入（自动排最后）")
        right_title.setProperty("role", "group")
        right.addWidget(right_title)
        self._unlisted_list = QListWidget()
        self._unlisted_list.setFixedHeight(152)
        right.addWidget(self._unlisted_list)
        move_in = QPushButton("← 加入顺序")
        move_in.clicked.connect(self._move_in)
        right.addWidget(move_in)
        row.addLayout(right, stretch=1)

        wrapper = QHBoxLayout()
        wrapper.addLayout(row)
        hint = QLabel(
            "棋盘坐满且格子未开满 12 时，按这个顺序强行合成第一个凑得齐的英雄"
            "（那时其余限制全部让路，否则再也召唤不了）。顺序表外的英雄排在最后。"
        )
        hint.setProperty("role", "dim")
        hint.setWordWrap(True)
        hint.setFixedWidth(300)
        wrapper.addWidget(hint)
        return wrapper

    # ---------- 供外部与测试用的读法 ----------

    def sub_tabs(self) -> QTabWidget:
        """这个角色的子页签容器。"""
        return self._sub_tabs

    def merge_tab(self) -> QWidget:
        """「英雄合成规则」那一页。"""
        return self._merge_tab

    def layer_buttons(self) -> dict[str, QPushButton]:
        """`{层名: 按钮}`；清单读不到而退化成手工输入时为空。"""
        return dict(self._layer_buttons)

    def body_enabled(self) -> bool:
        """这个角色的设置此刻能不能改。合作模式总开关关着时也是 False。"""
        return self._body.isEnabled()

    def set_active(self, on: bool) -> None:
        """按页头那个角色开关启停整块主体，并给出停用的原因。

        由 `CoopPage._refresh_state` 统一调用——开关不在这里，状态就不该在这里自己算。
        """
        self._body.setEnabled(bool(on))
        self._off_hint.setVisible(not on)
        key = _AS_CAPTAIN if self._role == _ROLE_CAPTAIN else _AS_MEMBER
        self._off_hint.setText(
            ""
            if on
            else f"「{key}」已关闭，下面这些设置本次不会被用到。"
            "打开页头那个开关即可编辑。"
        )

    def toggle_layer(self, layer: str) -> None:
        """等价于人手点一下那个层的标签。"""
        button = self._layer_buttons[layer]
        button.setChecked(not button.isChecked())
        self._toggle_layer(layer)

    # ---------- 读写 ----------

    def reload_from_document(self) -> None:
        section = self._section()
        self._loading = True
        try:
            self._reload_skill_file(section)
            self._min_on_board.setValue(int(self._rules().get(_MIN_ON_BOARD, 0)))
            self._skill_order.set_entries(
                read_priority_entries(self._skill_file_path)
                if self._skill_file_path.is_file()
                else ()
            )
            self._reload_order()
            if self._is_member:
                self._reload_layers()
            self._hero_table.reload()
        finally:
            self._loading = False

    def _reload_skill_file(self, section: dict) -> None:
        raw = section.get(_SKILL_FILE, "")
        self._skill_path.setText(str(raw))
        resolved = _PROJECT_ROOT / str(raw)
        self._skill_file_path = resolved
        if not raw:
            self._skill_count.setText("（没有配置）")
            self._skill_count.setProperty("role", "error")
        elif not resolved.is_file():
            self._skill_count.setText("← 这个文件不存在")
            self._skill_count.setProperty("role", "error")
        else:
            try:
                from wechat_helper.policy.skill_policy import load_skill_priorities

                count = len(load_skill_priorities(resolved))
                self._skill_count.setText(f"读到 {count} 条")
                self._skill_count.setProperty("role", "dim")
            except Exception as exc:  # noqa: BLE001 - 读不出来只影响这一行的提示
                self._skill_count.setText(f"读不出来：{exc}")
                self._skill_count.setProperty("role", "error")
        self._skill_count.style().unpolish(self._skill_count)
        self._skill_count.style().polish(self._skill_count)
        self._open_skill.setEnabled(resolved.is_file())

    def _open_skill_file(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._skill_file_path)))

    def _reload_order(self) -> None:
        order = [
            name
            for name in self._rules().get(_DEADLOCK_ORDER, [])
            if isinstance(name, str)
        ]
        known = list(self._hero_table.hero_names())
        self._order_list.clear()
        self._unlisted_list.clear()
        for name in order:
            self._order_list.addItem(QListWidgetItem(name))
        for name in known:
            if name not in order:
                self._unlisted_list.addItem(QListWidgetItem(name))

    def _reload_layers(self) -> None:
        configured = [
            layer
            for layer in self._section().get(_DIFFICULTY, [])
            if isinstance(layer, str)
        ]
        if self._layer_edit is not None:
            self._layer_edit.setText("， ".join(configured))
            return

        for layer, button in self._layer_buttons.items():
            button.setChecked(layer in configured)

        # 清单外的层照样显示出来并注明，不报错——游戏加层时程序必须还能跑。
        outside = [
            layer
            for layer in configured
            if classify_layer(layer, self._catalog) is LayerStatus.NOT_IN_CATALOG
        ]
        no_template = [
            layer
            for layer in configured
            if classify_layer(layer, self._catalog) is LayerStatus.NO_TEMPLATE
        ]
        parts = [f"已选 {len(configured)} 层"]
        if outside:
            parts.append(f"不在清单里：{'、'.join(outside)}（可补进清单）")
        if no_template:
            parts.append(f"缺字模、勾不上：{'、'.join(no_template)}")
        self._difficulty_summary.setText("　·　".join(parts))
        self._difficulty_summary.setProperty(
            "role", "error" if no_template else "dim"
        )
        self._difficulty_summary.style().unpolish(self._difficulty_summary)
        self._difficulty_summary.style().polish(self._difficulty_summary)

    def _set_rule(self, key: str, value) -> None:
        if self._loading:
            return
        self._rules()[key] = value
        self.changed.emit()

    def _on_skill_order_changed(self) -> None:
        """技能顺序改动**立刻写回 TXT**，不等「保存设置」。

        与其余设置不同：那些都在 `用户设置.json` 里，由主窗口那个保存按钮统一落盘；技能
        优先级在另一个文件（TXT），若也挂到那个按钮上，就会出现「点了保存，一半存进
        JSON、一半存进 TXT」这种要解释的行为。写回是原子的（先写 .tmp 再替换）且保留
        注释头，所以立刻写是安全的。

        代价是技能顺序没有「撤销修改」。已在界面上写明。
        """
        if self._loading:
            return
        if not self._skill_file_path.is_file():
            return
        try:
            write_priority_entries(self._skill_file_path, self._skill_order.entries())
        except OSError as exc:
            logger.warning("技能优先级写不进去：%s（%s）", self._skill_file_path, exc)
            return
        self._reload_skill_file(self._section())

    def _on_hero_table_changed(self) -> None:
        if self._loading:
            return
        # 英雄集合可能变了（灰行转成真实小节不改变集合，但为稳妥仍同步一次两栏）。
        self._loading = True
        try:
            self._reload_order()
        finally:
            self._loading = False
        self.changed.emit()

    def _on_order_changed(self) -> None:
        if self._loading:
            return
        self._rules()[_DEADLOCK_ORDER] = [
            self._order_list.item(i).text() for i in range(self._order_list.count())
        ]
        self.changed.emit()

    def _move_out(self) -> None:
        item = self._order_list.currentItem()
        if item is None:
            return
        self._unlisted_list.addItem(
            QListWidgetItem(self._order_list.takeItem(self._order_list.row(item)).text())
        )
        self._on_order_changed()

    def _move_in(self) -> None:
        item = self._unlisted_list.currentItem()
        if item is None:
            return
        self._order_list.addItem(
            QListWidgetItem(
                self._unlisted_list.takeItem(self._unlisted_list.row(item)).text()
            )
        )
        self._on_order_changed()

    def _toggle_layer(self, layer: str) -> None:
        if self._loading:
            return
        button = self._layer_buttons[layer]
        configured = [
            item
            for item in self._section().get(_DIFFICULTY, [])
            if isinstance(item, str)
        ]
        if button.isChecked():
            if layer not in configured:
                # 按清单顺序插入，而不是追加：弹框里自上而下难度递增，配置顺序与它
                # 一致才好核对。
                configured.append(layer)
                order = {name: i for i, name in enumerate(self._catalog.layers)}
                configured.sort(key=lambda name: order.get(name, len(order)))
        else:
            configured = [item for item in configured if item != layer]
        self._section()[_DIFFICULTY] = configured
        self._loading = True
        try:
            self._reload_layers()
        finally:
            self._loading = False
        self.changed.emit()

    def _on_layer_text_changed(self) -> None:
        if self._loading or self._layer_edit is None:
            return
        text = self._layer_edit.text().replace("，", ",")
        layers = [part.strip() for part in text.split(",") if part.strip()]
        self._section()[_DIFFICULTY] = layers
        self.changed.emit()

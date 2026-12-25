# -*- coding: utf-8 -*-
"""合作模式页：整块启停、当队长/当队员、以及两个角色各自的打法配置。

自上而下：三个开关（启用／当队长／当队员）→ 角色页签 → 该角色的打法配置
（难度层数 / 技能优先级 / 英雄合成规则三个子页签）。难度层数只有队员有。

**队长页签不显示难度层数。** `config.py:_ROLE_REQUIRED_FIELDS` 刻意只让队员有这
一项——队长自己发起，不进招募频道筛难度；给队长也画一个等于逼人填一个不会被读的值。
"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from wechat_helper.config import MERGE_PRIORITY_KEY, MERGE_PRIORITY_LEGACY_KEY
from wechat_helper.config_io import UserDocument
from wechat_helper.difficulty_catalog import (
    LayerStatus,
    classify_layer,
    load_difficulty_catalog,
)
from wechat_helper.friend_catalog import available_friends, has_template
from wechat_helper.game_catalog import mount_skills
from wechat_helper.policy.battle_policy import BOARD_SLOT_COUNT
from wechat_helper.ui.spin import Spin
from wechat_helper.ui.switch import Switch
from wechat_helper.ui.widget_hero_rules import HeroRulesTable
from wechat_helper.ui.widget_skill_order import SkillOrderWidget

#: 配置里的键名。集中在这里，免得散落在各处拼字符串。
_COOP = "合作模式"
_ENABLED = "启用"
_AS_CAPTAIN = "当队长"
_AS_MEMBER = "当队员"

#: 「合作模式 → 队员 → 抢队节奏」那一节的键名。**整节可缺省**（缺了按出厂值跑），
#: 所以页面要么显示出厂值、要么把整节写全——不能写一半。
_MEMBER = "队员"
_PACE = "抢队节奏"
_PACE_ATTEMPTS = "连点几下没进队就歇"
_PACE_REST = "歇多少秒再抢"
_PACE_SPEED = "点击速度"
_ACCEPT_INVITE = "接受战斗邀请"
_PET_FIRST = "先打保卫宠物"
_SKILL_ORDER = "技能优先级"
_MERGE_RULES = "英雄合成规则"
#: 队长这一轮用哪几种方式招人。住在**用户设置的角色小节**里，不在方案文件里——
#: 它不是「怎么打」而是「怎么找人」，换打法方案不该换掉招募方式。
_RECRUIT_MODES = "招募方式"
_RECRUIT_SWITCHES = (
    ("公开招募", "邀请窗「推荐」页签：发布招募 + 一键邀请"),
    ("工会招募", "切到「好友」页签，点底部的『公会招募』"),
    ("好友招募", "切到「好友」页签，点底部的『一键邀请』"),
    ("指定好友招募", "在好友列表里找到那个人，点他那一行的『邀请』"),
)
_NAMED_FRIEND = "指定好友"
_DIFFICULTY = "难度层数"
_MIN_ON_BOARD = "场上英雄数下限"
_MAIN_CARRY = "主C"
_CARRY_ENOUGH = "主C攒够后停合"
#: 主C 下拉框第一项：不冲三星。落盘写空串（`config.py` 认空串 = 不用）。
_NO_CARRY = "（不用）"
#: 合成优先级那一项的键名。**旧名 `僵局合成顺序` 仍然读得进来**（见
#: `config.MERGE_PRIORITY_KEY`）；界面这边只认新名去读、保存时也只写新名，
#: 于是使用者随手保存一次就完成了迁移，不必手工改文件。
_MERGE_PRIORITY = MERGE_PRIORITY_KEY
_MERGE_PRIORITY_LEGACY = MERGE_PRIORITY_LEGACY_KEY
_MOUNT_PLAN = "坐骑技能波次"
_MECH_PLAN = "机关技能"
_MECH_GUARD = "开局保护秒数"
_MECH_BELOW = "城墙血量低于"
_MECH_DROP = "十秒内掉血超过"
#: 技能名 → 缺省触发条件（与出厂方案一致）。
_MECH_DEFAULTS = {
    "爆燃改装": (0.95, 0.03),
    "定格时钟": (0.60, 0.10),
}

_ROLE_CAPTAIN = "队长"
_ROLE_MEMBER = "队员"

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


class CoopPage(QWidget):
    """合作模式页。直接改 `doc.data["合作模式"]`。"""

    changed = Signal()
    #: `(角色, 方案名)`：使用者想把某个角色切到另一份方案。
    presetRequested = Signal(str, str)
    #: `(角色)`：想把某个角色当前这份打法另存为新方案 / 删掉选中的方案。
    saveAsRequested = Signal(str)
    deleteRequested = Signal(str)
    #: `(角色)`：只把这个角色的打法写回它自己的方案文件。
    presetSaveRequested = Signal(str)

    def __init__(self, doc: UserDocument, presets: dict[str, dict], parent=None) -> None:
        super().__init__(parent)
        self._doc = doc
        #: `{角色: 该角色当前方案的内容}`。主窗口持有同一批字典对象，换方案时
        #: 就地 clear+update，本页不必重建控件。
        self._presets = presets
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
            section = RoleSection(self._doc, role, self._presets.setdefault(role, {}))
            section.changed.connect(self._on_section_changed)
            section.presetRequested.connect(
                lambda name, r=role: self.presetRequested.emit(r, name)
            )
            section.saveAsRequested.connect(lambda r=role: self.saveAsRequested.emit(r))
            section.deleteRequested.connect(lambda r=role: self.deleteRequested.emit(r))
            section.presetSaveRequested.connect(
                lambda r=role: self.presetSaveRequested.emit(r)
            )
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
                _PET_FIRST,
                _PET_FIRST,
                "宠物币打满后转打合作，第二天再先打它；打的局不算进每天局数",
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
        box.addLayout(self._build_join_pace_row())
        box.addLayout(self._build_difficulty_recheck_row())
        box.addLayout(
            self._switch_row(
                _ACCEPT_INVITE,
                _ACCEPT_INVITE,
                "别人邀请就接，作为队员开打。当队长开着时不看邀请",
            )
        )
        return box

    def _build_join_pace_row(self) -> QHBoxLayout:
        """抢队节奏：连点 N 下没进队就歇 M 秒。**只对队员有意义**，所以画在
        「当队员」那一行下面。

        点击的**快慢**不在这里——那由基本页的「点击后等待」加截图间隔叠出来
        （约 1.0~1.8 秒一下）。这里管的只是「连点几下算够了」与「歇多久」。
        """
        from wechat_helper.config import (
            JOIN_ATTEMPTS_RANGE,
            JOIN_REST_RANGE,
            JOIN_SPEED_DEFAULT,
            JOIN_SPEED_SCALES,
        )
        from wechat_helper.team_workflow import JOIN_RETRY_SECONDS, MAX_JOIN_ATTEMPTS

        row = QHBoxLayout()
        row.setSpacing(8)

        label = QLabel("抢队节奏")
        label.setFixedWidth(110)
        row.addWidget(label)

        pace = self._pace()
        self._join_attempts = Spin()
        self._join_attempts.setRange(*JOIN_ATTEMPTS_RANGE)
        self._join_attempts.setValue(int(pace.get(_PACE_ATTEMPTS, MAX_JOIN_ATTEMPTS)))
        # **接上信号**：漏掉的话这个框看着能编辑，值却只停在屏幕上。
        self._join_attempts.valueChanged.connect(self._on_pace_changed)
        row.addWidget(QLabel("连点"))
        row.addWidget(self._join_attempts)
        row.addWidget(QLabel("下没进队就歇"))

        self._join_rest = Spin()
        self._join_rest.setRange(int(JOIN_REST_RANGE[0]), int(JOIN_REST_RANGE[1]))
        self._join_rest.setValue(int(pace.get(_PACE_REST, JOIN_RETRY_SECONDS)))
        self._join_rest.valueChanged.connect(self._on_pace_changed)
        row.addWidget(self._join_rest)
        row.addWidget(QLabel("秒"))

        row.addSpacing(12)
        row.addWidget(QLabel("点击速度"))
        # **三选一互斥要靠 QButtonGroup**，光靠同一个父控件在这一行里不成立
        # （这一行里还有别的控件，而 Qt 的自动分组是按父控件算的）。
        from PySide6.QtWidgets import QButtonGroup

        self._speed_group = QButtonGroup(self)
        self._speed_buttons = {}
        当前 = pace.get(_PACE_SPEED, JOIN_SPEED_DEFAULT)
        for 名字 in JOIN_SPEED_SCALES:
            button = QRadioButton(名字)
            button.setChecked(名字 == 当前)
            # **接上信号**——与两个 Spin 同一条纪律。
            button.toggled.connect(self._on_speed_toggled)
            self._speed_group.addButton(button)
            self._speed_buttons[名字] = button
            row.addWidget(button)

        note = QLabel("快 = 基本页「点击后等待」减半；受 0.5 秒动作冷却限制，最快约 0.65 秒一下")
        note.setProperty("role", "dim")
        row.addWidget(note)
        row.addStretch(1)
        return row

    def _build_difficulty_recheck_row(self) -> QHBoxLayout:
        """难度筛选每隔几局复核一次。**只对队员有意义**，画在抢队节奏下面。

        难度筛选是游戏里的持久设置：确认过一次之后，上一局勾好的下一局还在，每局都去打开
        弹框读一遍是白花时间（使用者 2026-10-09）。被请离、换角色时照样立刻重新确认。
        """
        from wechat_helper.config import (
            DEFAULT_DIFFICULTY_RECHECK_GAMES,
            DIFFICULTY_RECHECK_KEY,
            DIFFICULTY_RECHECK_RANGE,
        )

        row = QHBoxLayout()
        row.setSpacing(8)
        label = QLabel("难度筛选")
        label.setFixedWidth(110)
        row.addWidget(label)
        self._difficulty_recheck = Spin()
        self._difficulty_recheck.setRange(*DIFFICULTY_RECHECK_RANGE)
        self._difficulty_recheck.setValue(
            int(self._pace().get(DIFFICULTY_RECHECK_KEY, DEFAULT_DIFFICULTY_RECHECK_GAMES))
        )
        # **接上信号**：漏掉的话这个框看着能编辑，值却只停在屏幕上。
        self._difficulty_recheck.valueChanged.connect(self._on_pace_changed)
        row.addWidget(QLabel("每"))
        row.addWidget(self._difficulty_recheck)
        row.addWidget(QLabel("局复核一次"))
        note = QLabel("确认过一次就沿用（游戏里的筛选是持久的）；1 = 每局都确认，0 = 只确认一次；被请离时照样重新确认")
        note.setProperty("role", "dim")
        row.addWidget(note)
        row.addStretch(1)
        return row

    def difficulty_recheck_spin(self) -> "Spin":
        """供测试与外部读：难度筛选每几局复核一次。"""
        return self._difficulty_recheck

    def _on_speed_toggled(self, checked: bool) -> None:
        """`toggled` 一次切换会来两下（旧的取消、新的选中），只认选中那一下。"""
        if checked:
            self._on_pace_changed(0)

    def join_speed_buttons(self) -> dict:
        """供测试与外部读：`{档名: QRadioButton}`，顺序与 `JOIN_SPEED_SCALES` 一致。"""
        return self._speed_buttons

    def _pace(self) -> dict:
        member = self._coop().setdefault(_MEMBER, {})
        section = member.get(_PACE)
        return section if isinstance(section, dict) else {}

    def _on_pace_changed(self, _value: int) -> None:
        """**整节一起写。** 只写一项的话校验会拒（那一节要求写全），而人看到的是
        「拨了个数就存不进去」——那种报错完全指不到这里。"""
        if self._loading:
            return
        选中 = next(
            (名 for 名, 钮 in self._speed_buttons.items() if 钮.isChecked()),
            None,
        )
        section = {
            _PACE_ATTEMPTS: self._join_attempts.value(),
            _PACE_REST: self._join_rest.value(),
            "难度每几局复核一次": self._difficulty_recheck.value(),
        }
        if 选中 is not None:
            section[_PACE_SPEED] = 选中
        self._coop().setdefault(_MEMBER, {})[_PACE] = section
        self._refresh_state()
        self.changed.emit()

    def join_attempts_spin(self) -> "Spin":
        """供测试与外部读：连点几下就歇。"""
        return self._join_attempts

    def join_rest_spin(self) -> "Spin":
        """供测试与外部读：歇多少秒。"""
        return self._join_rest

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

    def set_accept_invite(self, on: bool) -> None:
        """等价于人手拨「接受战斗邀请」那个开关。"""
        self._switches[_ACCEPT_INVITE].setChecked(bool(on))

    def role_hint_text(self) -> str:
        """页头那句提示的文字。测试用。"""
        return self._role_hint.text()

    def role_hint_role(self) -> str:
        """那句提示当前是普通说明（`dim`）还是报错（`error`）。测试用。"""
        return self._role_hint.property("role")

    # ---------- 读写 ----------

    def reload_from_document(self) -> None:
        coop = self._coop()
        self._loading = True
        try:
            self._switches[_ENABLED].setChecked(bool(coop.get(_ENABLED, True)))
            self._switches[_AS_CAPTAIN].setChecked(bool(coop.get(_AS_CAPTAIN, False)))
            self._switches[_AS_MEMBER].setChecked(bool(coop.get(_AS_MEMBER, False)))
            self._switches[_ACCEPT_INVITE].setChecked(
                bool(coop.get(_ACCEPT_INVITE, False))
            )
            self._switches[_PET_FIRST].setChecked(bool(coop.get(_PET_FIRST, False)))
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
        accept_invite = bool(coop.get(_ACCEPT_INVITE, False))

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
        elif accept_invite:
            # 纯被动挂机：不主动找队，有人邀请就打。与「只跑采矿」同理，是合法配置。
            hint = "纯被动：自己不找队，只在别人邀请时应邀，作为队员开打。"
        else:
            hint = (
                "「当队长」「当队员」「接受战斗邀请」三个都关着，等于什么都不做"
                "——这份设置存不进去，至少打开一个。"
            )

        if accept_invite:
            # **必须说出来**：接邀请按**队员那一页**勾的难度层筛。这条接线不说的话
            # 「我在队员页勾的层，怎么连接邀请也管着」永远要靠猜；而队员一层都不勾
            # 时它等于不限难度，那是个有后果的状态（会被拉进任意层）。
            hint += "　接受邀请按「队员」页勾的难度层筛；那一页一层都不勾 = 不限难度。"

        self._role_hint.setText(hint)
        self._role_hint.setProperty(
            "role",
            "error" if not (as_captain or as_member or accept_invite) else "dim",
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
    """一个角色（队长／队员）的打法配置，内容来自它**当前选中的方案**。

    `preset` 是那份方案的内容字典，本控件就地改它；换方案时由主窗口把同一个字典
    `clear()` + `update()` 成新内容再让本控件重载——保持对象不变，省掉重建整页控件。
    """

    changed = Signal()
    #: 使用者在下拉框里选了另一份方案。参数是新方案名，由主窗口负责真正切过去
    #: （要先问「没保存的改动怎么办」，那是跨文档的事，本控件管不了）。
    presetRequested = Signal(str)
    #: 点了「另存为」／「删除」。同样只发信号：落盘与确认框归主窗口管。
    saveAsRequested = Signal()
    deleteRequested = Signal()
    #: 点了「保存方案」：只把这个角色的打法写回它自己的方案文件。
    presetSaveRequested = Signal()

    def __init__(self, doc: UserDocument, role: str, preset: dict, parent=None) -> None:
        super().__init__(parent)
        self._doc = doc
        self._role = role
        self._preset = preset
        self._is_member = role == _ROLE_MEMBER
        self._loading = False
        self._layer_buttons: dict[str, QPushButton] = {}
        self._catalog = load_difficulty_catalog()
        self._build()
        self.reload_from_document()

    # ---------- 取数 ----------

    def _coop(self) -> dict:
        return self._doc.data.setdefault(_COOP, {})

    def _role_entry(self) -> dict:
        """用户设置里这个角色的小节。如今只装一个「当前方案」。"""
        return self._coop().setdefault(self._role, {})

    def _section(self) -> dict:
        """打法内容所在的字典——即当前方案的内容，不在用户设置里。"""
        return self._preset

    def _rules(self) -> dict:
        return self._preset.setdefault(_MERGE_RULES, {})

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

        outer.addLayout(self._build_preset_row())
        self._off_hint = QLabel("")
        self._off_hint.setProperty("role", "dim")
        self._off_hint.setWordWrap(True)
        outer.addWidget(self._off_hint)

        self._body = QWidget()
        body = QVBoxLayout(self._body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        self._sub_tabs = QTabWidget()
        if not self._is_member:
            # 排在最前：招募方式是队长最常改的一项，与队员的「难度层数」对称。
            self._sub_tabs.addTab(self._build_recruit_tab(), _RECRUIT_MODES)
        if self._is_member:
            # 排在最前：难度层是队员路线最常改的一项。它曾被塞在「英雄合成规则」
            # 子页签的顶部——和合成毫无关系，还要点两层才看得到。
            self._sub_tabs.addTab(self._build_difficulty_tab(), "难度层数")
        self._sub_tabs.addTab(self._build_skill_tab(), "技能优先级")
        self._merge_tab = self._build_merge_tab()
        self._sub_tabs.addTab(self._merge_tab, "英雄合成规则")
        self._sub_tabs.addTab(self._build_mount_tab(), "坐骑技能")
        self._sub_tabs.addTab(self._build_mechanism_tab(), "机关技能")
        body.addWidget(self._sub_tabs, stretch=1)
        outer.addWidget(self._body, stretch=1)

    def _build_preset_row(self) -> QHBoxLayout:
        """这个角色的方案：选哪一份、另存、删除。

        **方案是按角色分的**，队长跑队长那份、队员跑队员那份，因此选择器就画在各自
        页签里，而不是窗口顶部一个全局的。全局那种做法把「队长用冲榜打法、队员用
        稳健打法」这件事表达不出来。
        """
        row = QHBoxLayout()
        row.setSpacing(6)
        label = QLabel(f"{self._role}方案")
        label.setFixedWidth(70)
        row.addWidget(label)

        self._preset_box = QComboBox()
        self._preset_box.setMinimumWidth(160)
        self._preset_box.setToolTip(
            f"这一份决定{self._role}怎么打：技能强化顺序、英雄合成规则"
            + ("、难度层数。" if self._is_member else "。")
            + "两个角色各自独立，可以用不同的方案。"
        )
        self._preset_box.activated.connect(self._on_preset_picked)
        row.addWidget(self._preset_box)

        # 「保存方案」排在「另存为」前面：改完想存回原处是常态，另存为是偶尔为之。
        # 顶上那个「保存设置」其实一直也在写方案，但方案行上不摆一个，没人看得出来
        # ——于是「改了打法只能另存为」成了很自然的误解，代价是方案越存越多。
        self._save_preset_button = QPushButton("保存方案")
        self._save_preset_button.setToolTip(
            f"把当前这份打法写回{self._role}的这个方案文件（不动其它设置）"
        )
        self._save_preset_button.setEnabled(False)
        self._save_preset_button.clicked.connect(self.presetSaveRequested)
        row.addWidget(self._save_preset_button)

        self._save_as_button = QPushButton("另存为")
        self._save_as_button.setToolTip("把当前这份打法存成一个新方案")
        self._save_as_button.clicked.connect(self.saveAsRequested)
        row.addWidget(self._save_as_button)

        self._delete_button = QPushButton("删除")
        self._delete_button.setToolTip("删掉选中的方案。每个角色至少要留一份")
        self._delete_button.clicked.connect(self.deleteRequested)
        row.addWidget(self._delete_button)

        row.addStretch(1)
        return row

    def _on_preset_picked(self, _index: int) -> None:
        """只发信号，不自己切。

        切方案要先问「这份还有没保存的改动怎么办」，而那是跨文档的判断——本控件
        只看得见自己这一份。自作主张切过去会让人丢改动。
        """
        if self._loading:
            return
        self.presetRequested.emit(self._preset_box.currentText())

    def set_preset_names(self, names, current: str) -> None:
        """刷新下拉框。`current` 不在列表里时也照样显示出来并选中——那种情况
        （配置指向一份被删掉的方案）必须看得见，静默换成别的只会让人以为没事。"""
        self._loading = True
        try:
            items = list(names)
            if current and current not in items:
                items.insert(0, current)
            self._preset_box.clear()
            self._preset_box.addItems(items)
            if current:
                self._preset_box.setCurrentText(current)
        finally:
            self._loading = False
        # 能不能删只看**还剩几份**，不看叫什么：删到一份不剩时「当前方案」就指向一个
        # 不存在的文件。名字不再是判据——出厂那个名早就可能被改掉了。
        self._delete_button.setEnabled(bool(current) and len(items) > 1)

    def current_preset_name(self) -> str:
        return self._preset_box.currentText()

    # ---------- 「保存方案」的启用状态 ----------
    #
    # 由主窗口驱动：脏没脏要拿内存里的方案与**已落盘的那份**比，而那两份都在主窗口
    # 手里。本控件不自己算——它连「已保存的样子」都看不到。

    def set_save_preset_enabled(self, enabled: bool) -> None:
        self._save_preset_button.setEnabled(bool(enabled))

    def save_preset_enabled(self) -> bool:
        return self._save_preset_button.isEnabled()

    def delete_enabled(self) -> bool:
        return self._delete_button.isEnabled()

    # ---------- 招募方式（只有队长有） ----------

    def _build_recruit_tab(self) -> QWidget:
        """队长这一轮用哪几种方式招人。四个开关不互斥、至少开一个。

        **这一节写进用户设置的角色小节，不进方案文件**：它不是「怎么打」而是
        「怎么找人」，换打法方案不该换掉招募方式。

        指定好友那一项后面跟一个名字框。**「解灰」和「接线」是两件事**——兑换
        黄金罗盘那三项就是只去掉了 `setEnabled(False)`、没补 connect，整组三个
        控件静默失效过。这里两样都做。
        """
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(10, 10, 10, 10)
        box.setSpacing(6)

        self._recruit_switches: dict[str, Switch] = {}
        for key, note in _RECRUIT_SWITCHES:
            row = QHBoxLayout()
            row.setSpacing(8)
            label = QLabel(key)
            label.setFixedWidth(96)
            row.addWidget(label)
            switch = Switch()
            switch.setChecked(bool(self._recruit_entry().get(key, key == "公开招募")))
            switch.toggled.connect(lambda on, k=key: self._set_recruit(k, on))
            self._recruit_switches[key] = switch
            row.addWidget(switch)
            hint = QLabel(note)
            hint.setProperty("role", "dim")
            row.addWidget(hint)
            row.addStretch(1)
            box.addLayout(row)

        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_label = QLabel(_NAMED_FRIEND)
        name_label.setFixedWidth(96)
        name_row.addWidget(name_label)
        # **名单来自公共库**，界面不自己扫 `好友/`——另扫一遍的话，哪天改了取名
        # 规则就会出现「程序认得出、界面列不出」这种对不上的状态。
        self._friend_edit = QComboBox()
        self._friend_edit.setEditable(True)
        self._friend_edit.addItems(available_friends())
        self._friend_edit.setCurrentText(str(self._recruit_entry().get(_NAMED_FRIEND, "")))
        self._friend_edit.currentTextChanged.connect(self._on_friend_name_changed)
        self._friend_edit.setFixedWidth(200)
        name_row.addWidget(self._friend_edit)
        name_row.addStretch(1)
        box.addLayout(name_row)

        self._recruit_hint = QLabel("")
        self._recruit_hint.setProperty("role", "dim")
        self._recruit_hint.setWordWrap(True)
        box.addWidget(self._recruit_hint)
        box.addStretch(1)

        self._sync_recruit_hint()
        return page

    def _recruit_entry(self) -> dict:
        return self._role_entry().setdefault(_RECRUIT_MODES, {})

    def _set_recruit(self, key: str, on: bool) -> None:
        if self._loading:
            return
        self._recruit_entry()[key] = bool(on)
        self._sync_recruit_hint()
        self.changed.emit()

    def _on_friend_name_changed(self, text: str) -> None:
        if self._loading:
            return
        self._recruit_entry()[_NAMED_FRIEND] = text.strip()
        self._sync_recruit_hint()
        self.changed.emit()

    def _sync_recruit_hint(self) -> None:
        """解灰 + 提示。两件事写在一起，改其一必然想到另一件。"""
        entry = self._recruit_entry()
        named_on = bool(entry.get("指定好友招募"))
        self._friend_edit.setEnabled(named_on)

        chosen = [key for key, _note in _RECRUIT_SWITCHES if entry.get(key)]
        if not chosen:
            self._recruit_hint.setText(
                "⚠ 四个开关至少要开一个，否则这一局永远等不到队友——程序起不来。"
            )
            return
        name = str(entry.get(_NAMED_FRIEND, "")).strip()
        if named_on and not name:
            self._recruit_hint.setText("⚠ 开了「指定好友招募」就得填名字。")
            return
        if named_on and not has_template(name):
            self._recruit_hint.setText(
                f"⚠ 没有「{name}」的名字截图，这一项永远轮不到而且不报错。"
                f"请把名字那一小块裁下来存成 好友/{name}.png（在 598×1116 上裁）。"
            )
            return
        self._recruit_hint.setText("这一轮会用：" + "、".join(chosen))

    # ---------- 供测试用的读法 ----------

    def recruit_switches(self) -> dict:
        return dict(getattr(self, "_recruit_switches", {}))

    def friend_name_edit(self):
        return self._friend_edit

    def recruit_hint(self) -> str:
        return self._recruit_hint.text()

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
            "顺序即优先级，越靠上越先选。改动和本页其余设置一样，点「保存设置」才落盘，"
            "点「撤销修改」可以退回。这份表属于上面选中的那个方案——换方案它就跟着换。"
        )
        hint.setProperty("role", "dim")
        hint.setWordWrap(True)
        box.addWidget(hint)
        return page

    def _build_mount_tab(self) -> QWidget:
        """坐骑技能：每个技能一行，填「从第几波起放」，0 表示不放。

        **两个角色都有这一页。** 四个坐骑属于账号（顺序还在游戏的「国王皮肤设置」
        里定死），但「第几波放」是打法——冲榜与蹭车想放的时机不一样，所以它进方案，
        与技能优先级同一类。

        名单来自公共库 `game_catalog.mount_skills`，本控件不扫素材目录：另扫一遍
        会长出「程序认得出、界面列不出」的对不上状态。名单为空（还没裁图标）时
        这一页只剩说明文字——那正是此刻的实情，比画几个空行诚实。
        """
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(10, 10, 10, 10)
        box.setSpacing(8)

        how = QLabel(
            "战斗页右侧那个六边形图标就是当前能放的坐骑技能。顺序在游戏的"
            "「国王皮肤设置」里定死、战斗中改不了，而且用掉前一个后一个才出现，"
            "所以这里只需要说「轮到它时第几波放」。"
        )
        how.setProperty("role", "dim")
        how.setWordWrap(True)
        box.addWidget(how)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)
        self._mount_spins = {}
        for row, skill in enumerate(mount_skills()):
            name = QLabel(skill)
            name.setFixedWidth(110)
            grid.addWidget(name, row, 0)
            spin = Spin()
            # 0 是个**有含义**的值（这个技能不放），显示成 0 会被当成没填。
            spin.setRange(0, 99)
            spin.setSpecialValueText("不放")
            spin.setPrefix("第 ")
            spin.setSuffix(" 波")
            spin.setFixedWidth(140)
            spin.valueChanged.connect(
                lambda wave, s=skill: self._set_mount_wave(s, wave)
            )
            self._mount_spins[skill] = spin
            grid.addWidget(spin, row, 1)
        box.addLayout(grid)

        self._mount_note = QLabel("")
        self._mount_note.setProperty("role", "dim")
        self._mount_note.setWordWrap(True)
        box.addWidget(self._mount_note)
        box.addStretch(1)
        return page

    def _set_mount_wave(self, skill: str, wave: int) -> None:
        """写回方案。**0 是删掉这一条，不是存一个 0**。

        存 0 的话配置里会留下「第 0 波放」，而那个波次不存在、`config.py` 会当场
        报错——使用者只是在界面上把它调回了不放，却换来一个起不来的配置。
        """
        if self._loading:
            return
        plan = self._preset.setdefault(_MOUNT_PLAN, {})
        if wave <= 0:
            plan.pop(skill, None)
        else:
            plan[skill] = wave
        self._refresh_mount_note()
        self.changed.emit()

    def _refresh_mount_note(self) -> None:
        """把「这一局到底会不会放技能」说出来。

        一条都没配与配了三条在界面上长得几乎一样（都是几个数字框），不说的话
        「我明明配了坐骑」和「我没配」分不开——与「未勾任何层 = 不限难度」
        同一条：有后果的状态必须在界面上出声。
        """
        self._mount_note.setText(self.mount_summary())

    def mount_summary(self) -> str:
        plan = self._preset.get(_MOUNT_PLAN) or {}
        planned = {
            skill: plan[skill] for skill in self._mount_spins if skill in plan
        }
        if not planned:
            return "一条都没配 = 这一局不放任何坐骑技能。"
        return "会放：" + "，".join(
            f"{skill} 第{wave}波" for skill, wave in planned.items()
        ) + "。没列出的技能不放；波次到了或已经过了都会放。"

    def mount_spins(self) -> dict:
        """技能名 → 那个数字框。供测试与主窗口取用。"""
        return dict(self._mount_spins)

    def _reload_mount(self) -> None:
        plan = self._preset.get(_MOUNT_PLAN) or {}
        for skill, spin in self._mount_spins.items():
            value = plan.get(skill)
            spin.setValue(int(value) if isinstance(value, int) and value > 0 else 0)
        self._refresh_mount_note()

    def _build_mechanism_tab(self) -> QWidget:
        """机关技能：战斗页左侧两颗圆图标（爆燃改装、定格时钟），按城墙血量放。

        每个技能一行：开关 + 两个触发条件（血量低于 X%、十秒内掉血超过 Y%，满足
        任一就放）。**两个开关都关 = 整节不写 = 一个都不放**，与配置文件的
        「整节可缺」一致。定格时钟每局只能放一次（放了图标就消失）。
        """
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(10, 10, 10, 10)
        box.setSpacing(8)
        how = QLabel(
            "战斗页左侧有两颗圆形机关技能：爆燃改装（有冷却）、定格时钟（每局只能放一次）。"
            "程序读下方的城墙血条：血量低于设定值，或者十秒内掉血超过设定值，满足任一就放。"
            "没勾选的技能不放。阈值是估的、还没经过大量实战验证，建议先看日志里"
            "「放机关技能」那一行再微调。"
        )
        how.setProperty("role", "dim")
        how.setWordWrap(True)
        box.addWidget(how)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(4, 1)
        self._mech_switch = {}
        self._mech_below = {}
        self._mech_drop = {}
        for row, (skill, (below, drop)) in enumerate(_MECH_DEFAULTS.items()):
            sw = Switch()
            sw.toggled.connect(lambda _on, s=skill: self._on_mech_changed(s))
            self._mech_switch[skill] = sw
            grid.addWidget(sw, row, 0)
            name = QLabel(skill)
            name.setFixedWidth(90)
            grid.addWidget(name, row, 1)
            sb = Spin()
            sb.setRange(1, 100)
            sb.setPrefix("城墙血量低于 ")
            sb.setSuffix(" %")
            sb.setFixedWidth(190)
            sb.valueChanged.connect(lambda _v, s=skill: self._on_mech_changed(s))
            self._mech_below[skill] = sb
            grid.addWidget(sb, row, 2)
            sd = Spin()
            sd.setRange(1, 100)
            sd.setPrefix("十秒内掉血超过 ")
            sd.setSuffix(" %")
            sd.setFixedWidth(210)
            sd.valueChanged.connect(lambda _v, s=skill: self._on_mech_changed(s))
            self._mech_drop[skill] = sd
            grid.addWidget(sd, row, 3)
        box.addLayout(grid)

        guard_row = QHBoxLayout()
        guard_row.addWidget(QLabel("开局保护"))
        self._mech_guard = Spin()
        self._mech_guard.setRange(0, 300)
        self._mech_guard.setSuffix(" 秒")
        self._mech_guard.setFixedWidth(110)
        self._mech_guard.valueChanged.connect(lambda _v: self._on_mech_changed(None))
        guard_row.addWidget(self._mech_guard)
        guard_row.addWidget(QLabel("开局这么久内不放（刚开局怪少、血条还在变化）"))
        guard_row.addStretch(1)
        box.addLayout(guard_row)

        self._mech_note = QLabel("")
        self._mech_note.setProperty("role", "dim")
        self._mech_note.setWordWrap(True)
        box.addWidget(self._mech_note)
        box.addStretch(1)
        return page

    def _on_mech_changed(self, _skill) -> None:
        """把界面状态整体写回方案。两个技能都没勾 = 删掉整节。"""
        if self._loading:
            return
        plan: dict = {}
        for skill, sw in self._mech_switch.items():
            if sw.isChecked():
                plan[skill] = {
                    _MECH_BELOW: round(self._mech_below[skill].value() / 100, 4),
                    _MECH_DROP: round(self._mech_drop[skill].value() / 100, 4),
                }
        if plan:
            plan[_MECH_GUARD] = self._mech_guard.value()
            self._preset[_MECH_PLAN] = plan
        else:
            self._preset.pop(_MECH_PLAN, None)
        self._refresh_mech_note()
        self.changed.emit()

    def _refresh_mech_note(self) -> None:
        self._mech_note.setText(self.mechanism_summary())

    def mechanism_summary(self) -> str:
        plan = self._preset.get(_MECH_PLAN) or {}
        on = [s for s in _MECH_DEFAULTS if isinstance(plan.get(s), dict)]
        if not on:
            return "一个都没勾 = 这一局不放任何机关技能。"
        return "会放：" + "，".join(on) + "。"

    def mechanism_controls(self) -> dict:
        """供测试取用：开关、两个阈值框、开局保护框。"""
        return {
            "switch": dict(self._mech_switch),
            "below": dict(self._mech_below),
            "drop": dict(self._mech_drop),
            "guard": self._mech_guard,
        }

    def _reload_mechanism(self) -> None:
        plan = self._preset.get(_MECH_PLAN) or {}
        for skill, (below, drop) in _MECH_DEFAULTS.items():
            rule = plan.get(skill) if isinstance(plan, dict) else None
            on = isinstance(rule, dict)
            rule = rule if on else {}
            self._mech_switch[skill].setChecked(on)
            self._mech_below[skill].setValue(round(float(rule.get(_MECH_BELOW, below)) * 100))
            self._mech_drop[skill].setValue(round(float(rule.get(_MECH_DROP, drop)) * 100))
        guard = plan.get(_MECH_GUARD, 20) if isinstance(plan, dict) else 20
        self._mech_guard.setValue(int(guard) if isinstance(guard, (int, float)) else 20)
        self._refresh_mech_note()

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
            "只加入所选层数的房间；一层都不勾就是不限难度，有队就进。"
            "灰掉的层是没有字模的：招募频道里认不出来，"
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

        carry_row = QHBoxLayout()
        carry_label = QLabel("主C")
        carry_label.setFixedWidth(110)
        carry_row.addWidget(carry_label)
        self._main_carry = QComboBox()
        self._main_carry.setMinimumWidth(110)
        # 选项要到 `reload_from_document` 才填：英雄名单由规则表提供，此时它还没建。
        self._main_carry.currentTextChanged.connect(self._on_main_carry_changed)
        carry_row.addWidget(self._main_carry)
        carry_note = QLabel(
            "场上还没有 3 星主C时，先合2星升3星，其次合1星；3星对子不会为了冲三星而提前。"
            "有了三星主C就回到下面的合成优先级。开了「需要相连」的英雄仍从最低星合起"
        )
        carry_note.setProperty("role", "dim")
        carry_note.setWordWrap(True)
        carry_row.addWidget(carry_note, stretch=1)
        box.addLayout(carry_row)

        copy_row = QHBoxLayout()
        copy_row.addWidget(QLabel("幻洛基复制"))
        self._loki_copy = Switch()
        self._loki_copy.toggled.connect(lambda on: self._set_rule("幻洛基复制", on))
        copy_row.addWidget(self._loki_copy)
        copy_note = QLabel("开启：优先复制同星主C；关闭：把幻洛基当普通洛基，按洛基规则合成和变身。")
        copy_note.setWordWrap(True)
        copy_row.addWidget(copy_note, stretch=1)
        box.addLayout(copy_row)

        enough_row = QHBoxLayout()
        enough_label = QLabel("主C攒够后停合")
        enough_label.setFixedWidth(110)
        enough_row.addWidget(enough_label)
        self._enough_count = Spin()
        self._enough_count.setRange(0, BOARD_SLOT_COUNT)
        self._enough_count.setSpecialValueText("不用")
        self._enough_count.setSuffix(" 个")
        self._enough_count.valueChanged.connect(lambda _v: self._on_enough_changed())
        enough_row.addWidget(self._enough_count)
        enough_row.addWidget(QLabel("且有一个 ≥"))
        self._enough_star = Spin()
        self._enough_star.setRange(1, 4)
        self._enough_star.setSuffix(" 星")
        self._enough_star.valueChanged.connect(lambda _v: self._on_enough_changed())
        enough_row.addWidget(self._enough_star)
        enough_note = QLabel("够了就谁都不合（僵局也不破例）：空格招满，钱全留给升级技能；变身术照常")
        enough_note.setProperty("role", "dim")
        enough_note.setWordWrap(True)
        enough_row.addWidget(enough_note, stretch=1)
        box.addLayout(enough_row)

        box.addLayout(self._build_deadlock_order())
        return box

    def _reload_main_carry(self) -> None:
        current = str(self._rules().get(_MAIN_CARRY, "") or "")
        names = list(self._hero_table.hero_names())
        if current and current not in names:
            names.append(current)  # 配了一个现在没有素材的英雄：照实显示，不悄悄改掉
        self._main_carry.clear()
        self._main_carry.addItems([_NO_CARRY, *names])
        self._main_carry.setCurrentText(current or _NO_CARRY)

    def _reload_carry_enough(self) -> None:
        enough = self._rules().get(_CARRY_ENOUGH)
        enough = enough if isinstance(enough, dict) else {}
        self._enough_count.setValue(int(enough.get("数量", 0) or 0))
        self._enough_star.setValue(int(enough.get("星级", 3) or 3))
        self._enough_star.setEnabled(self._enough_count.value() > 0)

    def _on_enough_changed(self) -> None:
        self._enough_star.setEnabled(self._enough_count.value() > 0)
        if self._enough_count.value() == 0:
            if self._loading or _CARRY_ENOUGH not in self._rules():
                return
            del self._rules()[_CARRY_ENOUGH]
            self.changed.emit()
            return
        self._set_rule(
            _CARRY_ENOUGH, {"数量": self._enough_count.value(), "星级": self._enough_star.value()}
        )

    def _on_main_carry_changed(self, text: str) -> None:
        self._set_rule(_MAIN_CARRY, "" if text == _NO_CARRY else text)

    def _build_deadlock_order(self) -> QHBoxLayout:
        """合成优先级：左「已排序」、右「未列入」。

        做成双栏而不是要求全排列，是为了保住现有语义——`config.py` 允许部分列表，
        表外英雄自动排最后。强制全排列会在游戏出新英雄时启动即失败。
        """
        row = QHBoxLayout()
        row.setSpacing(10)

        left = QVBoxLayout()
        left_title = QLabel("合成优先级（拖动排序，越靠上越先合；僵局与常规局面都按它）")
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

    def difficulty_summary_text(self) -> str:
        """难度层标题旁那行摘要。队长没有这一页，返回空串。"""
        summary = getattr(self, "_difficulty_summary", None)
        return summary.text() if summary is not None else ""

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
            self._min_on_board.setValue(int(self._rules().get(_MIN_ON_BOARD, 0)))
            self._skill_order.set_entries(self._configured_entries())
            self._reload_order()
            if self._is_member:
                self._reload_layers()
            self._reload_mount()
            self._reload_mechanism()
            self._hero_table.reload()
            self._reload_main_carry()
            self._reload_carry_enough()
            self._loki_copy.setChecked(self._rules().get("幻洛基复制", True))
        finally:
            self._loading = False

    def _configured_entries(self) -> tuple[str, ...]:
        """本角色配置里的技能优先级条目，按顺序。"""
        return tuple(
            item
            for item in self._section().get(_SKILL_ORDER, [])
            if isinstance(item, str)
        )

    def loki_copy_switch(self) -> Switch:
        return self._loki_copy

    def _reload_order(self) -> None:
        rules = self._rules()
        # 旧名兜底：这一项刚改过名，使用者手上的方案文件里多半还是旧名。
        raw = rules.get(_MERGE_PRIORITY, rules.get(_MERGE_PRIORITY_LEGACY, []))
        order = [name for name in raw if isinstance(name, str)]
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
            # 退化成手工输入时不做清单核对（清单本来就读不到，核对只会把每一层都
            # 报成「不在清单里」），但「空 = 不限难度」这句照说——它与清单无关。
            self._difficulty_summary.setText(
                "" if configured else "未填 = 不限难度，有队就进"
            )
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
        if configured:
            parts = [f"已选 {len(configured)} 层"]
        else:
            # 0 层是个**有后果的合法选择**（会进到任意难度的房间），不是漏勾。
            # 只显示「已选 0 层」的话，它和「忘了配」长得一模一样，而这两件事的
            # 区别恰恰是这一页最要紧的。
            parts = ["未勾任何层 = 不限难度，有队就进"]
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
        """技能顺序改动写回 `doc.data`，和别的设置一样等「保存设置」。

        原先它是**立刻写盘**的，因为技能表住在另一个 TXT 里，挂到那个保存按钮上
        会出现「点了保存，一半存进 JSON、一半存进 TXT」这种要解释的行为。表搬进
        用户设置.json 之后这个理由不存在了，于是它也一并有了「撤销修改」。
        """
        if self._loading:
            return
        self._section()[_SKILL_ORDER] = list(self._skill_order.entries())
        self.changed.emit()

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
        rules = self._rules()
        rules[_MERGE_PRIORITY] = [
            self._order_list.item(i).text() for i in range(self._order_list.count())
        ]
        # **旧名要删掉**，不然两个键并存，而校验层会警告「旧名那份不生效」——
        # 那条警告本身没错，但它是我们自己留下的，没道理让使用者去清。
        rules.pop(_MERGE_PRIORITY_LEGACY, None)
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

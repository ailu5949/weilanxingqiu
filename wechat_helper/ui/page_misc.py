# -*- coding: utf-8 -*-
"""杂项任务页：`config/用户设置.json` 的「杂项任务」一节：「擂鼓招募」与停用的「图腾洗炼」。

结构照日常任务页的写法：页头一个总开关（对应「杂项任务 → 启用」），下面是
「图腾洗炼」自己的子开关，再往下是洗炼位置 / 洗炼目标 / 目标判定三组选择。

**与合作模式互斥、不是合作模式的一部分**：这一页开着时本次运行会跳过合作模式
（当队长/当队员/接受战斗邀请都不走），所以它在导航栏与合作模式、日常任务并列，
不挂在合作模式下面。

与别的页一样**不做任何业务判定**，只把值显示成控件、把改动写回 `doc.data`。
校验的唯一权威是保存时的试解析（`config_io.save_document` 内部用真正的
`load_runtime_config()`）——这里的红字只是提前反馈，不复述解析器的规则。

洗炼目标里「有没有模板」只能问公共库（`effect_catalog`），**不许自己扫素材
目录**：界面另扫一遍的话，哪天改了取名规则就会出现「程序认得出、界面列不出」
这种对不上的状态。缺模板的目标用 `noTemplate` 属性标灰，不挂 `:disabled`——
停用不是出错，两者不能共用一种外观，难度层标签就这么误报过一次。

## 一个容易踩的坑：只是打开这一页就把配置写坏

「杂项任务」与它里面的「图腾洗炼」在 `config.py` 里都是**可以整节缺**的
（缺 = 关掉），但**一旦这个键存在就必须写全**——`_parse_misc_tasks` 见到
一个字典就要求「启用」是 bool，`_parse_totem_reforge` 同理要求四项写全。
如果 `reload_from_document()` 用 `doc.data.setdefault(...)` 去读，哪怕
一个控件都没碰，光是打开这一页就会在 `doc.data` 里种下一个只有部分字段、
甚至完全空的字典——那种半吊子对象比缺失更糟：解析器一看到对象存在就要求
写全，「一个字段都没碰过」反而会在保存时报错，而且这个坑不需要使用者做
任何事就会踩上（仓库里那份 `用户设置.json` 现在就没有「杂项任务」这一节）。

所以本页**读写分离**：读（`reload_from_document`）一律走只读的 `.get()`，
绝不创建键；只有真的因为使用者操作而要落一个值时（`_section()` /
`_reforge_data()`，只在 `_on_*` 回调里用），才用 `setdefault()` 建键，
而且建键之后同一次调用里立刻把同层要求的其余字段一并补齐
（`_set_reforge` 一次补全「启用/洗炼位置/洗炼目标/目标判定」四项），
不会有任何一帧把半吊子对象留在 `doc.data` 里等着被保存。
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from wechat_helper import effect_catalog
from wechat_helper.config import (
    REFORGE_MATCH_ALL,
    REFORGE_MATCH_ANY,
    REFORGE_SLOTS,
    REFORGE_TARGETS,
    TOTEM_REFORGE_RETIRED,
)
from wechat_helper.config_io import UserDocument
from wechat_helper.ui.switch import Switch

_SECTION = "杂项任务"
_REFORGE = "图腾洗炼"
_DRUM = "擂鼓招募"
_LABEL_WIDTH = 90

_TOP_HINT = "与日常任务并列，不分角色。"
_DRUM_HINT = (
    "首页 → 商城 → 擂鼓招募，一直招到招募券不足 10 张（每次花 10 张），再做别的功能。"
)

_RETIRED_NOTICE = "官方已改版，图腾洗炼已停用。配置里开着也一律按关闭处理。"

_REFORGE_NOTE = (
    "进度只记在内存，重启会把每个勾中的部位重看一遍（已达成的直接跳过，"
    "一点材料都不花）。"
)


class MiscPage(QWidget):
    """杂项任务页。`doc.data` 会被就地修改，保存由主窗口发起。"""

    changed = Signal()

    def __init__(self, doc: UserDocument, parent=None) -> None:
        super().__init__(parent)
        self._doc = doc
        #: 载入时不该把控件的信号当成使用者的改动，否则一打开界面就显示
        #: 「有 N 处未保存的修改」。
        self._loading = False
        self._slot_boxes: dict[str, QCheckBox] = {}
        self._target_boxes: dict[str, QCheckBox] = {}
        self._build()
        self.reload_from_document()

    # ---------------------------------------------------------------- 装配

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("启用杂项任务")
        title.setProperty("role", "group")
        head.addWidget(title)
        self._enabled = Switch()
        self._enabled.toggled.connect(self._on_enabled_toggled)
        head.addWidget(self._enabled)
        head.addStretch(1)
        outer.addLayout(head)

        top_hint = QLabel(_TOP_HINT)
        top_hint.setProperty("role", "dim")
        top_hint.setWordWrap(True)
        outer.addWidget(top_hint)

        # 整块启停开关下面的所有内容——关掉总开关时**这一整块**置灰，
        # 而不是逐个控件去 disable：新加一项内容才不会漏接。
        self._body = QWidget()
        body_box = QVBoxLayout(self._body)
        body_box.setContentsMargins(0, 4, 0, 0)
        body_box.setSpacing(10)
        drum_row = QHBoxLayout()
        drum_title = QLabel(_DRUM)
        drum_title.setProperty("role", "group")
        drum_row.addWidget(drum_title)
        self._drum_enabled = Switch()
        self._drum_enabled.toggled.connect(self._on_drum_toggled)
        drum_row.addWidget(self._drum_enabled)
        drum_row.addStretch(1)
        body_box.addLayout(drum_row)
        drum_hint = QLabel(_DRUM_HINT)
        drum_hint.setProperty("role", "dim")
        drum_hint.setWordWrap(True)
        body_box.addWidget(drum_hint)

        # 图腾洗炼已停用（`config.TOTEM_REFORGE_RETIRED`）：写明并整组置灰。
        self._retired_notice = QLabel(_RETIRED_NOTICE if TOTEM_REFORGE_RETIRED else "")
        self._retired_notice.setProperty("role", "error")
        self._retired_notice.setWordWrap(True)
        self._retired_notice.setVisible(TOTEM_REFORGE_RETIRED)
        body_box.addWidget(self._retired_notice)
        group = self._build_reforge_group()
        group.setEnabled(not TOTEM_REFORGE_RETIRED)
        body_box.addWidget(group)
        outer.addWidget(self._body)
        outer.addStretch(1)

    def _build_reforge_group(self) -> QWidget:
        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel(_REFORGE)
        title.setProperty("role", "group")
        head.addWidget(title)
        self._reforge_enabled = Switch()
        self._reforge_enabled.toggled.connect(self._on_reforge_toggled)
        head.addWidget(self._reforge_enabled)
        head.addStretch(1)
        box.addLayout(head)

        # 图腾洗炼开关下面的位置/目标/判定——关掉它时这一块单独置灰，
        # 与总开关的置灰是两层独立的（都关才是「彻底不可编辑」）。
        self._reforge_body = QWidget()
        reforge_box = QVBoxLayout(self._reforge_body)
        reforge_box.setContentsMargins(0, 0, 0, 0)
        reforge_box.setSpacing(8)
        reforge_box.addLayout(self._build_slots_row())
        reforge_box.addLayout(self._build_targets_row())
        missing = effect_catalog.effects_without_templates(REFORGE_TARGETS)
        if missing:
            missing_hint = QLabel(
                f"没有模板的目标：{'、'.join(missing)}——配了也永远达不成，不会报错"
            )
            missing_hint.setProperty("role", "dim")
            missing_hint.setWordWrap(True)
            reforge_box.addWidget(missing_hint)
        reforge_box.addLayout(self._build_match_row())

        self._warning = QLabel("")
        self._warning.setProperty("role", "error")
        self._warning.setWordWrap(True)
        reforge_box.addWidget(self._warning)

        note = QLabel(_REFORGE_NOTE)
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        reforge_box.addWidget(note)

        box.addWidget(self._reforge_body)
        return holder

    def _build_slots_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel("洗炼位置")
        label.setFixedWidth(_LABEL_WIDTH)
        row.addWidget(label)

        # 六个都必须各自接信号——「解灰」和「接线」是两件事，兑换黄金罗盘
        # 那三项就是解了灰、没接信号，值只停在屏幕上、保存按钮一直是灰的。
        self._slot_necklace = QCheckBox(REFORGE_SLOTS[0])
        self._slot_necklace.toggled.connect(self._on_slots_changed)
        self._slot_ring = QCheckBox(REFORGE_SLOTS[1])
        self._slot_ring.toggled.connect(self._on_slots_changed)
        self._slot_crown = QCheckBox(REFORGE_SLOTS[2])
        self._slot_crown.toggled.connect(self._on_slots_changed)
        self._slot_horn = QCheckBox(REFORGE_SLOTS[3])
        self._slot_horn.toggled.connect(self._on_slots_changed)
        self._slot_boots = QCheckBox(REFORGE_SLOTS[4])
        self._slot_boots.toggled.connect(self._on_slots_changed)
        self._slot_armor = QCheckBox(REFORGE_SLOTS[5])
        self._slot_armor.toggled.connect(self._on_slots_changed)

        self._slot_boxes = {
            REFORGE_SLOTS[0]: self._slot_necklace,
            REFORGE_SLOTS[1]: self._slot_ring,
            REFORGE_SLOTS[2]: self._slot_crown,
            REFORGE_SLOTS[3]: self._slot_horn,
            REFORGE_SLOTS[4]: self._slot_boots,
            REFORGE_SLOTS[5]: self._slot_armor,
        }
        for name in REFORGE_SLOTS:
            row.addWidget(self._slot_boxes[name])
        row.addStretch(1)
        return row

    def _build_targets_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel("洗炼目标")
        label.setFixedWidth(_LABEL_WIDTH)
        row.addWidget(label)

        self._target_two_attrs = QCheckBox(REFORGE_TARGETS[0])
        self._target_two_attrs.toggled.connect(self._on_targets_changed)
        self._target_three_attrs = QCheckBox(REFORGE_TARGETS[1])
        self._target_three_attrs.toggled.connect(self._on_targets_changed)
        self._target_silver = QCheckBox(REFORGE_TARGETS[2])
        self._target_silver.toggled.connect(self._on_targets_changed)
        self._target_totem = QCheckBox(REFORGE_TARGETS[3])
        self._target_totem.toggled.connect(self._on_targets_changed)

        self._target_boxes = {
            REFORGE_TARGETS[0]: self._target_two_attrs,
            REFORGE_TARGETS[1]: self._target_three_attrs,
            REFORGE_TARGETS[2]: self._target_silver,
            REFORGE_TARGETS[3]: self._target_totem,
        }
        for name in REFORGE_TARGETS:
            box = self._target_boxes[name]
            # 缺模板走属性而不是靠 `:disabled` 认：图腾洗炼整块关掉时这一行
            # 也会被置灰，若共用一种外观，每个正常目标都会变成「缺模板」的
            # 误报——难度层标签就是这么栽过一次的。
            no_template = (
                effect_catalog.classify_effect(name) == effect_catalog.EFFECT_NO_TEMPLATE
            )
            box.setProperty("noTemplate", no_template)
            if no_template:
                box.setToolTip("没有这个特效的模板，配了也永远达不成（不会报错）")
            row.addWidget(box)
        row.addStretch(1)
        return row

    def _build_match_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel("目标判定")
        label.setFixedWidth(_LABEL_WIDTH)
        row.addWidget(label)

        self._match_any = QRadioButton(REFORGE_MATCH_ANY)
        self._match_any.toggled.connect(self._on_match_changed)
        self._match_all = QRadioButton(REFORGE_MATCH_ALL)
        self._match_all.toggled.connect(self._on_match_changed)
        # 显式分组：不依赖「两个单选钮恰好共用同一个直接父控件」这条隐式
        # 规则——布局嵌套一深就容易踩空，写明才不必去猜 Qt 的默认行为。
        group = QButtonGroup(self)
        group.setExclusive(True)
        group.addButton(self._match_any)
        group.addButton(self._match_all)
        self._match_group = group

        row.addWidget(self._match_any)
        row.addWidget(self._match_all)
        row.addStretch(1)
        return row

    # ---------------------------------------------------------------- 读写

    def reload_from_document(self) -> None:
        """把 `doc.data` 的值刷进控件。撤销修改后也走这里。

        **只读，绝不新建键**——见模块说明「一个容易踩的坑」。
        """
        section = self._section_readonly()
        reforge = self._reforge_readonly()
        self._loading = True
        try:
            self._enabled.setChecked(bool(section.get("启用", False)))
            self._reforge_enabled.setChecked(bool(reforge.get("启用", False)))
            drum = section.get(_DRUM)
            self._drum_enabled.setChecked(bool(isinstance(drum, dict) and drum.get("启用")))
            selected_slots = set(reforge.get("洗炼位置", []))
            for name, box in self._slot_boxes.items():
                box.setChecked(name in selected_slots)
            selected_targets = set(reforge.get("洗炼目标", []))
            for name, box in self._target_boxes.items():
                box.setChecked(name in selected_targets)
            mode = reforge.get("目标判定", REFORGE_MATCH_ANY)
            if mode == REFORGE_MATCH_ALL:
                self._match_all.setChecked(True)
            else:
                self._match_any.setChecked(True)
        finally:
            self._loading = False
        self._refresh_body_enabled()
        self._refresh_warnings()

    def _section_readonly(self) -> dict:
        value = self._doc.data.get(_SECTION)
        return value if isinstance(value, dict) else {}

    def _reforge_readonly(self) -> dict:
        value = self._section_readonly().get(_REFORGE)
        return value if isinstance(value, dict) else {}

    def _section(self) -> dict:
        """写路径专用：确保「杂项任务」这一层存在。只从 `_on_*` 回调里调用，
        调用之后必须在同一次调用里把值补齐——不能留出一帧半吊子状态。"""
        return self._doc.data.setdefault(_SECTION, {})

    def _reforge_data(self) -> dict:
        """写路径专用：确保「图腾洗炼」这一层存在，规则与 `_section()` 一样。"""
        return self._section().setdefault(_REFORGE, {})

    def _selected_slots(self) -> list[str]:
        return [name for name in REFORGE_SLOTS if self._slot_boxes[name].isChecked()]

    def _selected_targets(self) -> list[str]:
        return [name for name in REFORGE_TARGETS if self._target_boxes[name].isChecked()]

    def _selected_mode(self) -> str:
        return REFORGE_MATCH_ALL if self._match_all.isChecked() else REFORGE_MATCH_ANY

    def _set_reforge(self, key: str, value) -> None:
        """写「图腾洗炼」这一层。**一改就把四项一起补齐**：校验要求「写了
        这一节就得写全」，界面上只改一项时其余三项可能还不在文件里——写法
        与日常任务页 `_set_claims` 同一条。
        """
        if self._loading:
            return
        data = self._reforge_data()
        data[key] = value
        data.setdefault("启用", self._reforge_enabled.isChecked())
        data.setdefault("洗炼位置", self._selected_slots())
        data.setdefault("洗炼目标", self._selected_targets())
        data.setdefault("目标判定", self._selected_mode())
        self._refresh_warnings()
        self.changed.emit()

    def _on_enabled_toggled(self, on: bool) -> None:
        self._refresh_body_enabled()
        if self._loading:
            return
        self._section()["启用"] = on
        self.changed.emit()

    def _on_drum_toggled(self, on: bool) -> None:
        if self._loading:
            return
        section = self._section()
        section.setdefault("启用", self._enabled.isChecked())
        section[_DRUM] = {"启用": on}
        self.changed.emit()

    def _on_reforge_toggled(self, on: bool) -> None:
        self._refresh_body_enabled()
        if self._loading:
            return
        self._set_reforge("启用", on)

    def _on_slots_changed(self, _on: bool) -> None:
        if self._loading:
            return
        self._set_reforge("洗炼位置", self._selected_slots())

    def _on_targets_changed(self, _on: bool) -> None:
        if self._loading:
            return
        self._set_reforge("洗炼目标", self._selected_targets())

    def _on_match_changed(self, on: bool) -> None:
        if self._loading or not on:
            return
        self._set_reforge("目标判定", self._selected_mode())

    def _refresh_body_enabled(self) -> None:
        """整块关掉时把下层置灰，但**开关本身不灰**——否则就再也开不回来了。"""
        self._body.setEnabled(self._enabled.isChecked())
        self._reforge_body.setEnabled(
            self._enabled.isChecked() and self._reforge_enabled.isChecked()
        )

    def _refresh_warnings(self) -> None:
        """一个都不勾时提前说一声。**这不是校验**——保存时真正拦下来的是
        `config.py` 那次试解析，这里只是不必等到点保存才发现。"""
        problems = []
        if not self._selected_slots():
            problems.append("一个洗炼位置都没勾")
        if not self._selected_targets():
            problems.append("一个洗炼目标都没勾")
        self._warning.setText("、".join(problems) + "，保存时会被拦下" if problems else "")

    # ------------------------------------------------------- 供测试与主窗口

    def retired_notice_text(self) -> str:
        return self._retired_notice.text()

    def enabled_switch(self) -> Switch:
        return self._enabled

    def drum_switch(self) -> Switch:
        return self._drum_enabled

    def set_drum_enabled(self, on: bool) -> None:
        self._drum_enabled.setChecked(on)

    def reforge_switch(self) -> Switch:
        return self._reforge_enabled

    def body_widget(self) -> QWidget:
        return self._body

    def reforge_body_widget(self) -> QWidget:
        return self._reforge_body

    def warning_text(self) -> str:
        return self._warning.text()

    def enabled_checked(self) -> bool:
        return self._enabled.isChecked()

    def set_enabled(self, on: bool) -> None:
        self._enabled.setChecked(on)

    def set_reforge_enabled(self, on: bool) -> None:
        self._reforge_enabled.setChecked(on)

    def set_slot(self, name: str, on: bool) -> None:
        self._slot_boxes[name].setChecked(on)

    def slot_checked(self, name: str) -> bool:
        return self._slot_boxes[name].isChecked()

    def set_target(self, name: str, on: bool) -> None:
        self._target_boxes[name].setChecked(on)

    def target_checked(self, name: str) -> bool:
        return self._target_boxes[name].isChecked()

    def target_checkbox(self, name: str) -> QCheckBox:
        return self._target_boxes[name]

    def set_match_all(self, on: bool) -> None:
        if on:
            self._match_all.setChecked(True)
        else:
            self._match_any.setChecked(True)

    def match_all_selected(self) -> bool:
        return self._match_all.isChecked()

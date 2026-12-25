# -*- coding: utf-8 -*-
"""基本页：`config/用户设置.json` 顶层那八项日常设置。

页面只做三件事：把配置里的值显示成控件、把控件的改动写回 `doc.data`、改完发一个
`changed` 信号让主窗口刷新未保存计数。**不做校验**——校验的唯一权威是保存时用
`load_runtime_config()` 试解析（见 `config_io.save_document`）。

这里的控件约束（`Spin.setRange`）与页内的红字提示只是**提前反馈**，让人不必
点了保存才知道填错；它们不是权威，也刻意不去复述解析器的全部规则——复述就会有
两份规则各自漂移的那天。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from wechat_helper.config import ConfigError, load_runtime_config
from wechat_helper.config_io import UserDocument
from wechat_helper.frame_profile import PROFILE_MINI, PROFILES
from wechat_helper.ui.spin import Spin
from wechat_helper.ui.switch import Switch

#: 三列栅格的列宽：标签 | 控件 | 说明（自适应）。取自设计规范。
_LABEL_WIDTH = 150
_CONTROL_WIDTH = 190

#: 「点击后等待毫秒」那个嵌套小节的键名。
_DELAY_KEY = "点击后等待毫秒"
#: 「变身术」一节（`config._parse_transform`）。整节可缺，缺了按这组默认值显示——
#: 与 `TransformSettings()` 是同一组数，界面不另写一份规则（校验仍只在 config.py）。
_TRANSFORM_KEY = "变身术"
_TRANSFORM_DEFAULTS = {"启用": True, "每局次数": 2, "最高可变星级": 3, "从几星开始变": 3}
#: 「顶号重连」一节（`config._parse_relogin`）。整节可缺 = 关；缺了按这组默认值显示。
_RELOGIN_KEY = "顶号重连"
_RELOGIN_DEFAULTS = {"启用": False, "等待分钟": 10}
_DELAY_MIN = "最短"
_DELAY_MAX = "最长"


class BasicPage(QWidget):
    """基本页。`doc.data` 会被就地修改，保存由主窗口发起。"""

    changed = Signal()

    def __init__(self, doc: UserDocument, parent=None) -> None:
        super().__init__(parent)
        self._doc = doc
        #: 载入配置时不该把控件的 valueChanged 当成使用者的改动，否则一打开界面
        #: 就显示「有 8 处未保存的修改」。
        self._loading = False
        self._build()
        self.reload_from_document()

    # ---------- 装配 ----------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        outer.addWidget(self._build_group_title("运行方式"))
        outer.addLayout(self._build_run_group())
        outer.addWidget(self._build_separator())
        outer.addWidget(self._build_group_title("时间与节奏"))
        outer.addLayout(self._build_timing_group())
        outer.addWidget(self._build_separator())
        outer.addWidget(self._build_group_title("变身术（按你这个号的实际情况填）"))
        outer.addLayout(self._build_transform_group())
        outer.addWidget(self._build_separator())
        outer.addWidget(self._build_group_title("顶号重连（被别处登录顶下线之后）"))
        outer.addLayout(self._build_relogin_group())
        outer.addStretch(1)
        outer.addWidget(self._build_separator())
        outer.addWidget(self._build_system_params())

    def _build_group_title(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", "group")
        return label

    def _build_separator(self) -> QWidget:
        line = QFrame()
        line.setProperty("role", "sep")
        line.setFixedHeight(1)
        return line

    def _row(
        self, grid: QGridLayout, row: int, label: str, control: QWidget, hint: str
    ) -> None:
        """一行三列：标签 | 控件 | 一句话说明。"""
        name = QLabel(label)
        name.setFixedWidth(_LABEL_WIDTH)
        grid.addWidget(name, row, 0)

        holder = QWidget()
        holder.setFixedWidth(_CONTROL_WIDTH)
        box = QHBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(control)
        box.addStretch(1)
        grid.addWidget(holder, row, 1)

        note = QLabel(hint)
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        grid.addWidget(note, row, 2)

    def _build_run_group(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)

        self._dry_run = Switch()
        self._dry_run.toggled.connect(
            lambda on: self._set_value("演练模式", on)
        )
        self._row(
            grid, 0, "演练模式", self._dry_run,
            "开启后只把判断结果写进日志，不执行任何点击，用来核对规则与坐标是否正确",
        )

        # 局数按角色拆成两个：对应的合作模式开关开着才按它限制，打满就不再匹配
        # 合作战斗。0 直接显示成「不限制」。**每个数字框都要接上信号**——漏接的
        # 框看着能编辑、值却停在屏幕上（有扫源码的测试守着）。
        self._captain_limit = Spin()
        self._captain_limit.setRange(0, 999)
        self._captain_limit.setSpecialValueText("不限制")
        self._captain_limit.setSuffix(" 局")
        self._captain_limit.valueChanged.connect(
            lambda value: self._set_value("队长每天最多局数", value)
        )
        self._member_limit = Spin()
        self._member_limit.setRange(0, 999)
        self._member_limit.setSpecialValueText("不限制")
        self._member_limit.setSuffix(" 局")
        self._member_limit.valueChanged.connect(
            lambda value: self._set_value("队员每天最多局数", value)
        )
        self._row(
            grid, 1, "队长每天最多局数", self._captain_limit,
            "「当队长」开着时生效：打满就不再当队长（有「当队员」且队员没满就改当队员），"
            "票券还有也不打；日常任务照常运行，跨天自动恢复合作",
        )
        self._row(
            grid, 2, "队员每天最多局数", self._member_limit,
            "「当队员」或「接受战斗邀请」开着时生效：打满就不再抢队、不再接邀请；"
            "队长与队员各算各的；日常任务照常运行，跨天自动恢复合作",
        )

        self._record_results = Switch()
        self._record_results.toggled.connect(
            lambda on: self._set_value("记录战斗结果", on)
        )
        self._row(
            grid, 3, "记录战斗结果", self._record_results,
            "每局打完把结算页存一张到 战斗记录/年-月-日/；关掉则完全不写盘（一天几十局就是几十张图）",
        )

        self._double_reward = Switch()
        self._double_reward.toggled.connect(
            lambda on: self._set_value("领取双倍奖励", on)
        )
        self._row(
            grid, 4, "领取双倍奖励", self._double_reward,
            "胜利结算是否领双倍。默认关：它会额外消耗每日次数",
        )

        self._ad_member = Switch()
        self._ad_member.setObjectName("广告会员")
        self._ad_member.toggled.connect(lambda on: self._set_value("广告会员", on))
        self._row(
            grid, 5, "广告会员", self._ad_member,
            "账号是广告会员（可点广告快捷按钮直接领奖、不看广告）才开。"
            "目前只影响迷宫寻宝的「每日特权礼」，默认关",
        )

        self._verbose_log = Switch()
        self._verbose_log.setObjectName("详细日志")
        self._verbose_log.toggled.connect(
            lambda on: self._set_value("详细日志", on)
        )
        self._row(
            grid, 6, "详细日志", self._verbose_log,
            "关着时只留「结果」：点成了什么、合成了什么、这一局完了、为什么停手。"
            "打开再加上「明细」（现在停在哪一页、这一帧为什么没合成）——查问题时才用，"
            "平时一局能刷出几百行。警告与错误不受这个开关影响",
        )
        return grid

    def _build_timing_group(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)

        self._invite_timeout = Spin()
        self._invite_timeout.setRange(5, 600)
        self._invite_timeout.setSuffix(" 秒")
        self._invite_timeout.valueChanged.connect(
            lambda value: self._set_value("等待队友超时秒数", value)
        )
        self._row(
            grid, 0, "等待队友超时", self._invite_timeout,
            "发完邀请等多久没人来就重新邀请一轮（不暂停——等不到野队队友是常态）",
        )

        delay_holder = QWidget()
        delay_box = QHBoxLayout(delay_holder)
        delay_box.setContentsMargins(0, 0, 0, 0)
        delay_box.setSpacing(4)
        self._delay_min = Spin()
        self._delay_max = Spin()
        for spin in (self._delay_min, self._delay_max):
            spin.setRange(0, 10000)
            # 96 而不是 74：加减按钮那一列占掉 20px（见 `theme.py` 的 padding-right），
            # 74 时四位数会被截成三位——「1600」显示成「160」，而这一项恰恰常年是四位数，
            # 且截掉的是个位，看起来完全像个合法的值。
            spin.setFixedWidth(96)
        self._delay_min.valueChanged.connect(self._on_delay_changed)
        self._delay_max.valueChanged.connect(self._on_delay_changed)
        delay_box.addWidget(self._delay_min)
        delay_box.addWidget(QLabel("～"))
        delay_box.addWidget(self._delay_max)
        delay_box.addWidget(QLabel("毫秒"))
        self._row(
            grid, 1, "点击后等待", delay_holder,
            "每次点击后在区间内随机取值，避免固定间隔那种机械节奏；两端填相同的数即关掉波动",
        )

        # 错误提示插在对应行下方，左侧留出与控件列对齐的缩进。
        self._delay_error = QLabel("")
        self._delay_error.setProperty("role", "error")
        grid.addWidget(self._delay_error, 2, 1, 1, 2)

        self._focus_window = Switch()
        self._focus_window.toggled.connect(
            lambda on: self._set_value("启动时切到前台", on)
        )
        self._row(
            grid, 3, "启动时切到前台", self._focus_window,
            "按下 F8 时把游戏窗口切到最前。关掉的话需要自己先点一下游戏窗口",
        )

        self._frame_profile = QComboBox()
        self._frame_profile.addItems(list(PROFILES))
        self._frame_profile.currentTextChanged.connect(
            lambda text: self._set_value("画面规格", text)
        )
        self._row(
            grid, 4, "画面规格", self._frame_profile,
            "在微信电脑版里玩选「小程序窗口」；在带右侧工具栏、画面 9:16 的那种应用里玩选"
            "「9:16应用窗口」——程序会自己量掉那个软件的顶栏和工具栏",
        )
        return grid

    def _build_system_params(self) -> QWidget:
        """只读显示 `runtime.json` 的三项。

        选这三项是因为识别不准时它们是第一批要看的值。**只读**是因为本期不写
        `runtime.json`——那份文件里有说明注释与手工配置，程序反复重写有毁配置的
        风险（与每日局数进度另存一个文件是同一个理由）。
        """
        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)

        title = QLabel("系统参数（config/runtime.json，本页不可改）")
        title.setProperty("role", "group")
        box.addWidget(title)

        try:
            config = load_runtime_config()
            lines = [
                f"客户区尺寸　{config.client_size[0]}x{config.client_size[1]}"
                "　← 实机首帧会自检，不符会告警",
                f"置信度阈值　{config.min_state_confidence}"
                "　← 低于它就不敢按识别结果下判断",
                f"未知页面宽限　{config.unknown_grace_seconds} 秒"
                "　← 认不出的画面等这么久才暂停",
            ]
        except ConfigError as exc:
            # 这三项读不出来不该影响本页其余部分：它们只是参考信息。
            lines = [f"读不出来：{exc}"]

        for line in lines:
            label = QLabel(line)
            label.setProperty("role", "mono")
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            box.addWidget(label)
        return holder

    # ---------- 读写 ----------

    def reload_from_document(self) -> None:
        """把 `doc.data` 的值刷进控件。撤销修改后也走这里。"""
        data = self._doc.data
        self._loading = True
        try:
            self._dry_run.setChecked(bool(data.get("演练模式", False)))
            # 新键优先；只有旧的「每天最多局数」时两个角色都显示它（与解析一致）。
            legacy = int(data.get("每天最多局数", 0))
            self._captain_limit.setValue(int(data.get("队长每天最多局数", legacy)))
            self._member_limit.setValue(int(data.get("队员每天最多局数", legacy)))
            self._record_results.setChecked(bool(data.get("记录战斗结果", False)))
            self._double_reward.setChecked(bool(data.get("领取双倍奖励", False)))
            self._ad_member.setChecked(bool(data.get("广告会员", False)))
            # 可缺省、默认关：升级前写好的配置里没有这一项，它不该因此变成开着。
            self._verbose_log.setChecked(bool(data.get("详细日志", False)))
            # 容忍浮点：现有配置里「等待队友超时秒数」是 45.0，而数字框只收
            # 整数。不容忍的话界面根本打不开，而那个值本来就是人随手写的。
            self._invite_timeout.setValue(
                int(round(float(data.get("等待队友超时秒数", 45))))
            )
            delay = data.get(_DELAY_KEY, {})
            self._delay_min.setValue(int(delay.get(_DELAY_MIN, 800)))
            self._delay_max.setValue(int(delay.get(_DELAY_MAX, 1600)))
            self._focus_window.setChecked(bool(data.get("启动时切到前台", True)))
            # 只读 `.get()`：没写这一项时显示默认值，不往配置里建键。
            self._frame_profile.setCurrentText(str(data.get("画面规格", PROFILE_MINI)))
            # 只读 `.get()`：没有这一节时显示默认值，**绝不往配置里建键**——半吊子的
            # 一节比缺失更糟（解析器见到对象就要求写全）。
            t = {**_TRANSFORM_DEFAULTS, **(data.get(_TRANSFORM_KEY) or {})}
            self._transform_enabled.setChecked(bool(t["启用"]))
            self._transform_per_battle.setValue(int(t["每局次数"]))
            self._transform_max_star.setValue(int(t["最高可变星级"]))
            self._transform_min_star.setValue(int(t["从几星开始变"]))
            r = {**_RELOGIN_DEFAULTS, **(data.get(_RELOGIN_KEY) or {})}
            self._relogin_enabled.setChecked(bool(r["启用"]))
            self._relogin_minutes.setValue(int(r["等待分钟"]))
        finally:
            self._loading = False
        self._refresh_delay_error()
        self._refresh_transform_error()

    # ---------- 供测试与主窗口 ----------

    def frame_profile_value(self) -> str:
        return self._frame_profile.currentText()

    def set_frame_profile(self, profile: str) -> None:
        self._frame_profile.setCurrentText(profile)

    def set_verbose_log(self, on: bool) -> None:
        self._verbose_log.setChecked(on)

    def verbose_log_checked(self) -> bool:
        return self._verbose_log.isChecked()

    def _set_value(self, key: str, value) -> None:
        if self._loading:
            return
        self._doc.data[key] = value
        self.changed.emit()

    def _on_delay_changed(self, _value: int) -> None:
        if self._loading:
            self._refresh_delay_error()
            return
        # 写回时保持原有的嵌套结构与键名，不把它拍平——那份文件是人在读的。
        delay = self._doc.data.setdefault(_DELAY_KEY, {})
        delay[_DELAY_MIN] = self._delay_min.value()
        delay[_DELAY_MAX] = self._delay_max.value()
        self._refresh_delay_error()
        self.changed.emit()

    def _build_transform_group(self) -> QGridLayout:
        """变身术是**账号能力**，因人而异（使用者 2026-10-04）：有的号没有、有的每局只能
        变 1 次，能变的星级也不同。所以放在不分角色的基本页，不进打法方案。"""
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)

        self._transform_enabled = Switch()
        self._transform_enabled.toggled.connect(
            lambda on: self._set_transform("启用", on)
        )
        self._row(
            grid, 0, "使用变身术", self._transform_enabled,
            "号上没有变身术就关掉，免得每局点开英雄面板白找一次按钮",
        )

        self._transform_per_battle = Spin()
        self._transform_per_battle.setRange(0, 2)
        self._transform_per_battle.setSuffix(" 次")
        self._transform_per_battle.valueChanged.connect(
            lambda v: self._set_transform("每局次数", v)
        )
        self._row(
            grid, 1, "每局次数", self._transform_per_battle,
            "所有英雄加起来每局能变几次（游戏上限 2 次）；用到这个数就不再去点",
        )

        self._transform_max_star = Spin()
        self._transform_max_star.setRange(1, 4)
        self._transform_max_star.setSuffix(" 星")
        self._transform_max_star.valueChanged.connect(
            lambda v: self._set_transform("最高可变星级", v)
        )
        self._row(
            grid, 2, "最高可变星级", self._transform_max_star,
            "这个号最高能变几星（变身是同星级随机换成别的英雄）",
        )

        self._transform_min_star = Spin()
        self._transform_min_star.setRange(1, 4)
        self._transform_min_star.setSuffix(" 星")
        self._transform_min_star.valueChanged.connect(
            lambda v: self._set_transform("从几星开始变", v)
        )
        self._row(
            grid, 3, "从几星开始变", self._transform_min_star,
            "低于这个星级的不去变，免得开局场上全是 1 星时把次数一口气用掉。"
            "非主C符合星级就优先变身，再合成或召唤；星级相同时按合成优先级从后往前变"
            "（排得靠前的、比如辅助天使，最后才动）",
        )

        self._transform_error = QLabel("")
        self._transform_error.setProperty("role", "error")
        grid.addWidget(self._transform_error, 4, 1, 1, 2)
        return grid

    def _build_relogin_group(self) -> QGridLayout:
        """被别处登录顶下线（提示框「当前角色已经在别处登录」）之后，等一阵再自己登回去。"""
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)

        self._relogin_enabled = Switch()
        self._relogin_enabled.toggled.connect(lambda on: self._set_relogin("启用", on))
        self._row(
            grid, 0, "被顶号后自动重新登录", self._relogin_enabled,
            "关着时被顶号会暂停并说明原因；开着时等够下面的分钟数，点「确定」、关公告、点「进入游戏」",
        )

        self._relogin_minutes = Spin()
        self._relogin_minutes.setRange(0, 1440)
        self._relogin_minutes.setSuffix(" 分钟")
        self._relogin_minutes.valueChanged.connect(lambda v: self._set_relogin("等待分钟", v))
        self._row(
            grid, 1, "被顶号后等待", self._relogin_minutes,
            "给别人用号留的时间；0 = 看到被顶号立刻顶回去",
        )
        return grid

    def _set_relogin(self, key: str, value) -> None:
        """写了就得写全：拨任何一项都把整节两项一起写。"""
        if self._loading:
            return
        section = self._doc.data.setdefault(_RELOGIN_KEY, {})
        section["启用"] = self._relogin_enabled.isChecked()
        section["等待分钟"] = self._relogin_minutes.value()
        section[key] = value
        self.changed.emit()

    def relogin_values(self) -> tuple:
        return (self._relogin_enabled.isChecked(), self._relogin_minutes.value())

    def set_relogin_enabled(self, on: bool) -> None:
        self._relogin_enabled.setChecked(on)

    def set_relogin_minutes(self, n: int) -> None:
        self._relogin_minutes.setValue(n)

    def _set_transform(self, key: str, value) -> None:
        """拨任何一项都把整节四项写全——写了就得写全，只写一项会被保存时的试解析挡下，
        而人看到的是「拨了个开关就存不进去」，那句报错完全指不到这里。"""
        self._refresh_transform_error()
        if self._loading:
            return
        section = self._doc.data.setdefault(_TRANSFORM_KEY, {})
        for k, v in self._transform_from_controls().items():
            section[k] = v
        section[key] = value
        self.changed.emit()

    def _transform_from_controls(self) -> dict:
        return {
            "启用": self._transform_enabled.isChecked(),
            "每局次数": self._transform_per_battle.value(),
            "最高可变星级": self._transform_max_star.value(),
            "从几星开始变": self._transform_min_star.value(),
        }

    def _refresh_transform_error(self) -> None:
        """提前反馈，不是校验（权威在 `config._parse_transform`）。"""
        low, high = self._transform_min_star.value(), self._transform_max_star.value()
        self._transform_error.setText(
            f"「从几星开始变」不能高于「最高可变星级」（当前 {low} > {high}），那样一个都挑不出来"
            if low > high else ""
        )

    # 供测试
    def transform_values(self) -> tuple:
        v = self._transform_from_controls()
        return (v["启用"], v["每局次数"], v["最高可变星级"], v["从几星开始变"])

    def transform_error_text(self) -> str:
        return self._transform_error.text()

    def set_transform_enabled(self, on: bool) -> None:
        self._transform_enabled.setChecked(on)

    def set_transform_per_battle(self, n: int) -> None:
        self._transform_per_battle.setValue(n)

    def set_transform_max_star(self, n: int) -> None:
        self._transform_max_star.setValue(n)

    def set_transform_min_star(self, n: int) -> None:
        self._transform_min_star.setValue(n)

    def _refresh_delay_error(self) -> None:
        """最短大于最长时标红并给出中文原因。

        这是**提前反馈**，不是校验：真正拦住它的是保存时的试解析。做提前反馈是
        因为这一项两个框互相约束，等点了保存才报会让人来回猜是哪个填错了。
        """
        low = self._delay_min.value()
        high = self._delay_max.value()
        invalid = low > high
        self._delay_error.setText(
            f"最短不能大于最长（当前 {low} > {high}）" if invalid else ""
        )
        for spin in (self._delay_min, self._delay_max):
            spin.setProperty("invalid", invalid)
            spin.style().unpolish(spin)
            spin.style().polish(spin)

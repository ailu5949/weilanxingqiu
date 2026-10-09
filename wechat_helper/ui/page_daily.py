# -*- coding: utf-8 -*-
"""日常任务页：`config/用户设置.json` 的「日常任务」一节。目前只有「矿鼠之家」。

结构照着配置文件的层级来：页头一个「启用」开关（对应 `日常任务 → 启用`），
底下按子分类分页签（对应 `日常任务 → 矿鼠之家`）。将来加别的日常就多一个页签，
不必动页头——这与合作模式页把三个同层开关放在页头是同一条：**界面的层级要和
配置的层级对得上**，否则「这一项到底管哪一块」永远要靠猜。

与别的页一样**不做任何业务判定**，只把值显示成控件、把改动写回 `doc.data`。
校验的唯一权威是保存时的试解析（`config_io.save_document`）；这里的 `setRange`
只是提前反馈，不复述解析器的规则——复述就会有两份规则各自漂移的那天。

## 兑换黄金罗盘那一组

原先整组置灰，理由是「属于第二期、还没实现」。**已经实现了**，所以解灰。

当初判定「素材不够」是错的：`用户游戏截图/矿鼠之家/` 里那两张（兑换商店、道具
购买弹框）正好覆盖完整流程。真正缺的只有一样——「今日可购买 95/99」读不出来
（浅底深字，现有数字字模的掩码只留白字与红字），所以「今天已经买了几个」改用
本地当日计数，而不是从游戏里读。钻石数读得出，因此「钻石保留下限」这道刹车成立。

QSS 里凡是想标「这个值有问题」
的规则都不挂在 `:disabled` 上：整块置灰（整节关掉时）会让每一个正常值都套上
错误色，难度层标签就这么误报过一次。
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from wechat_helper.config_io import UserDocument
from wechat_helper.ui.spin import Spin
from wechat_helper.ui.switch import Switch

_SECTION = "日常任务"
_MINE = "矿鼠之家"
_CLAIMS = "竞技场与挂机奖励"
_COMMON = "通用"
_LABEL_WIDTH = 150
_CONTROL_WIDTH = 190

#: 这一组是怎么工作的。写成常量是因为测试要核对它确实说清楚了。
_COMPASS_NOTE = (
    "罗盘用完了就去兑换商店买。一次只买一个：每买一个下一个就涨价，逐个买才能"
    "每次都拿当前真实价格去核对保留下限。买来的罗盘紧接着给「一键雇佣」用，"
    "所以进矿区是先买后雇。"
    "「钻石保留下限」是这里唯一的刹车——读不出钻石数就一个都不买。"
)

#: 顺手领的那两样是怎么工作的。同样写成常量，测试要核对它说清楚了两件事：
#: 挂机奖励在首页（所以要多走一趟），以及上一次领的时刻不落盘。
_CLAIMS_NOTE = (
    "隔一阵顺手领两样东西，两条支线都只是进去点一下就走，**不做任何识别判断**："
    "竞技币点了就领（攒多少领多少），挂机奖励那颗「领取」灰着点下去也什么都不会"
    "发生。所以不需要认「有没有可领」。"
    "上一次领的时刻只记在内存里，重启程序会多领一次——那一次最多是白点两下。"
)


class DailyPage(QWidget):
    """日常任务页。`doc.data` 会被就地修改，保存由主窗口发起。"""

    changed = Signal()

    def __init__(self, doc: UserDocument, parent=None) -> None:
        super().__init__(parent)
        self._doc = doc
        #: 载入时不该把控件的 valueChanged 当成使用者的改动，否则一打开界面就
        #: 显示「有 N 处未保存的修改」。
        self._loading = False
        self._build()
        self.reload_from_document()

    # ---------------------------------------------------------------- 装配

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("日常任务")
        title.setProperty("role", "group")
        head.addWidget(title)
        self._enabled = Switch()
        self._enabled.toggled.connect(self._on_enabled_toggled)
        head.addWidget(self._enabled)
        hint = QLabel("整块启停。它与「合作模式」可以只开一个——只跑采矿是合理用法")
        hint.setProperty("role", "dim")
        head.addWidget(hint)
        head.addStretch(1)
        outer.addLayout(head)

        # 摆在整块启停下面、子页签**外面**：它管的是整块日常任务什么时候做，
        # 不属于「矿鼠之家」这一个子分类。日后加别的日常任务，这一项照样适用。
        startup = QHBoxLayout()
        startup_label = QLabel("启动时先做一遍")
        startup_label.setFixedWidth(_LABEL_WIDTH)
        startup.addWidget(startup_label)
        self._startup_first = Switch()
        self._startup_first.toggled.connect(
            lambda on: self._set_section("启动时先做一遍", on)
        )
        startup.addWidget(self._startup_first)
        startup_hint = QLabel(
            "开着就先把日常任务做完再去打副本。不开的话两个计时器都从启动那一刻起算，"
            "刚开机反而一定不去看矿，要先打满一个检查间隔"
        )
        startup_hint.setProperty("role", "dim")
        startup_hint.setWordWrap(True)
        startup.addWidget(startup_hint, 1)
        outer.addLayout(startup)

        self._sub_tabs = QTabWidget()
        # 「通用」那几样（星球矿场扫荡／遗迹夺宝扫荡／自动强化／自动洗炼）**跟着
        # 日常任务那一趟走，配置也住在「日常任务」这一节里面**，所以它是这里的
        # 一个子页签，而不是左侧导航上的同级菜单（使用者 2026-10-06 改的）。
        self._sub_tabs.addTab(self._build_common_tab(), _COMMON)
        self._sub_tabs.addTab(self._build_mine_tab(), _MINE)
        self._sub_tabs.addTab(self._build_claims_tab(), _CLAIMS)
        outer.addWidget(self._sub_tabs, 1)

    def _build_common_tab(self) -> QWidget:
        """「通用」子页签——内容整个交给 `CommonPage`，这里只套一层。"""
        from wechat_helper.ui.page_common import CommonPage

        self._common_page = CommonPage(self._doc)
        self._common_page.changed.connect(self.changed.emit)
        return self._common_page

    def common_page(self):
        """供测试与主窗口取用。"""
        return self._common_page

    def _build_claims_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(10)

        how = QLabel(_CLAIMS_NOTE)
        how.setProperty("role", "dim")
        how.setWordWrap(True)
        box.addWidget(how)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)

        # 三个都必须接信号。少接一个的表现格外难认：控件看着能编辑、也显示着你填
        # 的数，但值只停在屏幕上——保存按钮一直是灰的，人只会得出「这一页没有
        # 保存的地方」。兑换罗盘那一组正是这么静默失效过一整组。
        self._arena_coin = Switch()
        self._arena_coin.setObjectName("自动领取竞技币")
        self._arena_coin.toggled.connect(lambda on: self._set_claims("自动领取竞技币", on))
        self._row(
            grid, 0, "自动领取竞技币", self._arena_coin,
            "领地页左上角那座斗兽场 → 左下角那一大块 → 关掉「恭喜获得」→ 返回",
        )

        self._idle_reward = Switch()
        self._idle_reward.setObjectName("自动领取挂机奖励")
        self._idle_reward.toggled.connect(
            lambda on: self._set_claims("自动领取挂机奖励", on)
        )
        self._row(
            grid, 1, "自动领取挂机奖励", self._idle_reward,
            "它在**首页**不在领地页，所以这一趟要多走一次来回：底栏第 4 格去首页 → "
            "左侧那只黄金猪 → 「领取」 → 关掉两个框 → 底栏第 4 格回来",
        )

        self._claim_interval = Spin()
        self._claim_interval.setObjectName("领取间隔分钟")
        self._claim_interval.setRange(1, 1440)
        self._claim_interval.setSuffix(" 分钟")
        self._claim_interval.valueChanged.connect(
            lambda value: self._set_claims("领取间隔分钟", value)
        )
        self._row(
            grid, 2, "领取间隔", self._claim_interval,
            "两样共用这一个间隔。挂机奖励最多攒 12 小时，竞技币按小时产出，"
            "两小时一次绰绰有余；它与上一页矿的检查间隔互不相干",
        )
        box.addLayout(grid)
        box.addStretch(1)
        return page

    def _build_mine_tab(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(10)

        how = QLabel(
            "隔一阵去主城看一眼矿鼠之家图标上的气泡：罗盘 = 有空坑要雇佣，"
            "矿石 = 有采完的矿要收，没气泡 = 什么都不用做。要进去就跟着矿区底部"
            "那颗按钮走，收完矿坑位空出来按钮自己会变成雇佣，雇完就直接离开。"
        )
        how.setProperty("role", "dim")
        how.setWordWrap(True)
        box.addWidget(how)

        box.addLayout(self._build_mine_grid())
        box.addWidget(self._build_compass_group())
        box.addStretch(1)
        return page

    def _build_mine_grid(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)

        self._auto_mine = Switch()
        self._auto_mine.toggled.connect(
            lambda on: self._set_mine("自动采矿", on)
        )
        self._row(grid, 0, "自动采矿", self._auto_mine, "关掉之后这一页其余设置都不生效")

        self._interval = Spin()
        self._interval.setRange(1, 600)
        self._interval.setSuffix(" 分钟")
        self._interval.valueChanged.connect(
            lambda value: self._set_mine("检查间隔分钟", value)
        )
        self._row(
            grid, 1, "检查间隔", self._interval,
            "距上次检查超过这么久就去看一眼。矿的计时器实测 1~5 小时，30 分钟绰绰有余",
        )

        self._every_games = Spin()
        # 0 是个**有含义**的值（关掉这一路、只看时间），显示成 0 会被当成没填。
        self._every_games.setRange(0, 99)
        self._every_games.setSpecialValueText("不按局数")
        self._every_games.setSuffix(" 局")
        self._every_games.valueChanged.connect(
            lambda value: self._set_mine("每打完几局检查一次", value)
        )
        self._row(
            grid, 2, "每打完几局看一次", self._every_games,
            "与上面那项是「或」的关系，任一到点就去看一眼；填 0 表示只看时间。"
            "只会在刚回到组队大厅、本局还没发邀请时绕道——中途离开会赔掉一张已扣的挑战票",
        )

        self._feed_friends = Switch()
        self._feed_friends.toggled.connect(
            lambda on: self._set_mine("好友喂养", on)
        )
        self._row(
            grid, 3, "好友喂养", self._feed_friends,
            "矿上的事做完之后，拿友情萝卜去喂好友的矿鼠（底部「好友」→ 从上往下挨个喂）。"
            "萝卜用光才停；有人被喂满了就换下一个。**它自己撑得起一趟**——"
            "关掉「自动采矿」也照样会进矿区去喂",
        )

        self._silver_first = Switch()
        self._silver_first.toggled.connect(
            lambda on: self._set_mine("白银罗盘优先", on)
        )
        self._row(
            grid, 4, "白银罗盘优先", self._silver_first,
            "雇佣时先用白银罗盘（每天免费刷新），白银用完再用黄金；关掉＝游戏默认的从高到低",
        )
        return grid

    def _build_compass_group(self) -> QWidget:
        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 6, 0, 0)
        box.setSpacing(6)

        title = QLabel("商店兑换黄金罗盘")
        title.setProperty("role", "group")
        box.addWidget(title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(2, 1)

        # 这三个都必须接信号。整组曾经置灰（功能还没实现），解灰时只去掉了
        # `setEnabled(False)`，**没有补上 connect**——于是它们变成了「能编辑、
        # 会显示、但存不下来」：值只停在屏幕上，既不写进 doc.data 也不算未保存，
        # 保存按钮一直是灰的，人只能得出「这一页没有保存的地方」这个结论。
        self._auto_buy = Switch()
        self._auto_buy.setObjectName("自动兑换黄金罗盘")
        self._auto_buy.toggled.connect(
            lambda on: self._set_mine("自动兑换黄金罗盘", on)
        )
        self._row(grid, 0, "自动兑换", self._auto_buy, "罗盘用完了就去兑换商店买")

        self._buy_quantity = Spin()
        self._buy_quantity.setObjectName("每天兑换个数")
        self._buy_quantity.setRange(0, 4)
        self._buy_quantity.setSpecialValueText("不买")
        self._buy_quantity.setSuffix(" 个")
        self._buy_quantity.valueChanged.connect(
            lambda value: self._set_mine("每天兑换个数", value)
        )
        self._row(
            grid, 1, "每天兑换个数", self._buy_quantity,
            "上限 4 不是游戏规则（游戏写的是「今日可购买 95/99」），是买多了不划算",
        )

        self._gem_floor = Spin()
        self._gem_floor.setObjectName("钻石保留下限")
        self._gem_floor.setRange(0, 99999)
        self._gem_floor.setSuffix(" 钻")
        self._gem_floor.valueChanged.connect(
            lambda value: self._set_mine("钻石保留下限", value)
        )
        self._row(grid, 2, "钻石保留下限", self._gem_floor, "钻石低于这个数就不买")
        box.addLayout(grid)

        note = QLabel(_COMPASS_NOTE)
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        box.addWidget(note)

        return holder

    def _row(self, grid: QGridLayout, row: int, label: str, control, hint: str) -> None:
        name = QLabel(label)
        name.setFixedWidth(_LABEL_WIDTH)
        grid.addWidget(name, row, 0)
        control.setFixedWidth(_CONTROL_WIDTH)
        grid.addWidget(control, row, 1)
        note = QLabel(hint)
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        grid.addWidget(note, row, 2)

    # ---------------------------------------------------------------- 读写

    def reload_from_document(self) -> None:
        """把 `doc.data` 的值刷进控件。撤销修改后也走这里。"""
        section = self._section()
        mine = self._mine()
        self._loading = True
        try:
            self._enabled.setChecked(bool(section.get("启用", True)))
            # 可缺省、默认关：升级前写好的配置里没有这一项，它不该因此变成「开着」。
            self._startup_first.setChecked(bool(section.get("启动时先做一遍", False)))
            self._auto_mine.setChecked(bool(mine.get("自动采矿", True)))
            self._interval.setValue(int(mine.get("检查间隔分钟", 30)))
            self._every_games.setValue(int(mine.get("每打完几局检查一次", 0)))
            # 可缺省、默认关：升级前写好的配置里没有这一项。
            self._feed_friends.setChecked(bool(mine.get("好友喂养", False)))
            self._silver_first.setChecked(bool(mine.get("白银罗盘优先", False)))
            self._auto_buy.setChecked(bool(mine.get("自动兑换黄金罗盘", False)))
            self._buy_quantity.setValue(int(mine.get("每天兑换个数", 0)))
            self._gem_floor.setValue(int(mine.get("钻石保留下限", 0)))
            # 整节可缺（升级前写好的配置里没有它），缺了就是两样都不领。
            claims = self._claims_data()
            self._arena_coin.setChecked(bool(claims.get("自动领取竞技币", False)))
            self._idle_reward.setChecked(bool(claims.get("自动领取挂机奖励", False)))
            self._claim_interval.setValue(int(claims.get("领取间隔分钟", 120)))
        finally:
            self._loading = False
        self._refresh_body_enabled()

    def _section(self) -> dict:
        return self._doc.data.setdefault(_SECTION, {})

    def _mine(self) -> dict:
        return self._section().setdefault(_MINE, {})

    def _claims_data(self) -> dict:
        return self._section().setdefault(_CLAIMS, {})

    def _set_mine(self, key: str, value) -> None:
        if self._loading:
            return
        self._mine()[key] = value
        self.changed.emit()

    def _set_claims(self, key: str, value) -> None:
        """写「竞技场与挂机奖励」那一层。

        **一改就把三项一起补齐。** 校验那边要求「写了这一节就得写全」，而界面上
        只拨一个开关时另外两项可能根本不在文件里——只写一项的话保存会被试解析
        挡下来，人看到的是「拨了个开关就存不进去」。
        """
        if self._loading:
            return
        data = self._claims_data()
        data[key] = value
        data.setdefault("自动领取竞技币", self._arena_coin.isChecked())
        data.setdefault("自动领取挂机奖励", self._idle_reward.isChecked())
        data.setdefault("领取间隔分钟", self._claim_interval.value())
        self.changed.emit()

    def _set_section(self, key: str, value) -> None:
        """写「日常任务」这一层的项（不是「矿鼠之家」那一层）。"""
        if self._loading:
            return
        self._section()[key] = value
        self.changed.emit()

    def _on_enabled_toggled(self, on: bool) -> None:
        self._refresh_body_enabled()
        if self._loading:
            return
        self._section()["启用"] = on
        self.changed.emit()

    def _refresh_body_enabled(self) -> None:
        """整节关掉时把子页签置灰，但**开关本身不灰**——否则就再也开不回来了。"""
        self._sub_tabs.setEnabled(self._enabled.isChecked())

    # ------------------------------------------------------- 供测试与主窗口

    def sub_tabs(self) -> QTabWidget:
        return self._sub_tabs

    def compass_widgets(self) -> tuple:
        """第二期那一组的三个控件。整组一起置灰、一起解禁。"""
        return (self._auto_buy, self._buy_quantity, self._gem_floor)

    def compass_note(self) -> str:
        return _COMPASS_NOTE

    def every_games_text(self) -> str:
        return self._every_games.text()

    def check_interval_value(self) -> int:
        return self._interval.value()

    def set_enabled(self, on: bool) -> None:
        self._enabled.setChecked(on)

    def set_auto_mine(self, on: bool) -> None:
        self._auto_mine.setChecked(on)

    def set_check_interval(self, minutes: int) -> None:
        self._interval.setValue(minutes)

    def set_check_every_games(self, games: int) -> None:
        self._every_games.setValue(games)

    # 兑换黄金罗盘那三项。有 setter 才测得到「改了会不会写回配置」——
    # 这一组正是因为没人这么测过，解灰之后少接信号的事拖了很久才发现。

    def set_startup_first(self, on: bool) -> None:
        self._startup_first.setChecked(on)

    def set_silver_first(self, on: bool) -> None:
        self._silver_first.setChecked(on)

    def set_auto_buy_compass(self, on: bool) -> None:
        self._auto_buy.setChecked(on)

    def set_compass_quantity(self, count: int) -> None:
        self._buy_quantity.setValue(count)

    def set_gem_floor(self, gems: int) -> None:
        self._gem_floor.setValue(gems)

    def gem_floor_value(self) -> int:
        return self._gem_floor.value()

    # 顺手领的那两样。有 setter 才测得到「改了会不会写回配置」。

    def claims_note(self) -> str:
        return _CLAIMS_NOTE

    def set_arena_coin(self, on: bool) -> None:
        self._arena_coin.setChecked(on)

    def set_idle_reward(self, on: bool) -> None:
        self._idle_reward.setChecked(on)

    def set_claim_interval(self, minutes: int) -> None:
        self._claim_interval.setValue(minutes)

    def claim_interval_value(self) -> int:
        return self._claim_interval.value()

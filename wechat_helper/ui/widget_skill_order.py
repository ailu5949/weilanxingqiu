# -*- coding: utf-8 -*-
"""技能优先级双栏：左「英雄 → 该英雄的技能」，右「释放顺序」。

顺序即优先级，越靠上越先选。落盘在 `config/用户设置.json` 的对应角色小节
（`合作模式 → 队长/队员 → 技能优先级`），和本页其余设置一样走「保存设置／撤销修改」。

原先它另存在 `技能/技能选择优先级_角色.txt` 里，理由是「调优先级就是上下移动整行，
JSON 里每行带引号逗号更容易改坏」。有了拖拽界面之后那个理由不再成立，而留着 TXT 的
代价是实打实的：配置方案快照带不走技能顺序（配置里存的是路径）、这一页的改动不得不
立刻写盘（没有「撤销修改」），以及 `runner.py` 曾经读错文件、让角色各自的表**从来
没生效过**。不开界面也能编辑这条没丢——直接改那个 JSON 数组即可。

**左栏只列有卡片模板的技能。** 没有模板的技能配了也永远选不上（强化面板会把那张卡判成
「认不出」），列出来只会让人配出一个无效值。已经在右栏里、但没有模板的条目**照样显示**
并标红注明——那种条目实际存在（出厂配置里就有 14 条），藏起来等于替使用者做了删除决定。

拖拽用 Qt 自带的 `InternalMove` 与跨列表拖放，不手写命中测试：插入指示线与落点计算 Qt
已经做好了，手写一遍只会多一处会错的地方。
"""
from __future__ import annotations

from PySide6.QtCore import Property, QTimer, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# 「有哪些英雄、每个英雄有哪些技能」走公共库；「配了能不能用」（缺卡片模板）
# 走 skill_catalog。前者是游戏事实，后者是这份配置的体检结论，别混。
from wechat_helper.game_catalog import hero_skills
from wechat_helper.skill_catalog import (
    card_template_path,
    entries_without_templates,
    templates_not_configured,
)

#: 悬停预览里卡片图的显示宽度（像素）。卡片原图约 183x366，原尺寸弹出来会盖住
#: 半个窗口；150 宽足够看清标题条与美术图，正是「这是哪张」要确认的东西。
_PREVIEW_WIDTH = 150


def _preview_html(key: str, caption: str) -> str:
    """悬停提示：一行说明 + 那张卡的图。没有模板图时返回空串。

    走 Qt 自带的 tooltip 而不是另做「查看」按钮：25 条的表再加一列按钮会把行挤窄，
    而悬停本来就是「我想确认一下这是哪张」的动作。
    """
    path = card_template_path(key)
    if path is None:
        return ""
    return (
        f"{caption}<br><img src='{path.as_uri()}' width='{_PREVIEW_WIDTH}'>"
    )


class SkillOrderWidget(QWidget):
    """技能优先级编辑器。`entries` 是当前顺序，改动后发 `changed`。"""

    changed = Signal()

    def __init__(self, entries: tuple[str, ...] = (), parent=None) -> None:
        super().__init__(parent)
        self._entries = list(entries)
        self._loading = False
        #: 缺卡片模板条目的文字色，由 QSS 注入（同 HeroRulesTable 的 dimColor）。
        self._warn_color = QColor("#a8231d")
        self._by_hero = hero_skills()
        self._build()
        self.reload()

    # ---------- 供 QSS 注入 ----------

    def _get_warn_color(self) -> QColor:
        return self._warn_color

    def _set_warn_color(self, color: QColor) -> None:
        self._warn_color = QColor(color)
        self.reload()

    warnColor = Property(QColor, _get_warn_color, _set_warn_color)

    # ---------- 装配 ----------

    def _build(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        # 左侧：英雄列表 + 该英雄的技能
        left = QVBoxLayout()
        left.setSpacing(4)
        hero_title = QLabel("英雄")
        hero_title.setProperty("role", "group")
        left.addWidget(hero_title)

        self._hero_list = QListWidget()
        self._hero_list.setFixedHeight(104)
        self._hero_list.currentTextChanged.connect(self._on_hero_changed)
        left.addWidget(self._hero_list)

        self._pool_title = QLabel("技能")
        self._pool_title.setProperty("role", "group")
        left.addWidget(self._pool_title)

        self._pool = QListWidget()
        self._pool.setDragEnabled(True)
        self._pool.setDragDropMode(QAbstractItemView.DragOnly)
        self._pool.itemDoubleClicked.connect(self._on_pool_double_clicked)
        left.addWidget(self._pool, stretch=1)

        add_button = QPushButton("加入顺序末尾 →")
        add_button.clicked.connect(self._add_selected)
        left.addWidget(add_button)

        left_holder = QWidget()
        left_holder.setLayout(left)
        left_holder.setFixedWidth(272)
        outer.addWidget(left_holder)

        # 右侧：释放顺序
        right = QVBoxLayout()
        right.setSpacing(4)
        head = QHBoxLayout()
        order_title = QLabel("释放顺序")
        order_title.setProperty("role", "group")
        head.addWidget(order_title)
        self._order_hint = QLabel("")
        self._order_hint.setProperty("role", "dim")
        head.addWidget(self._order_hint)
        head.addStretch(1)
        right.addLayout(head)

        self._order = QListWidget()
        self._order.setDragDropMode(QAbstractItemView.DragDrop)
        self._order.setDefaultDropAction(Qt.MoveAction)
        self._order.setDropIndicatorShown(True)
        self._order.setAcceptDrops(True)
        # **必须延后到拖放结束再同步。** Qt 是先插入空行、再填 item 数据，信号到达
        # 时那一行的 UserRole 还是空的：同步逻辑读不到 key 就跳过它，算出来的键列表
        # 与旧的 `_entries` 相等，于是提前 return——新条目既没收进配置，列表也没重建。
        # 实机症状就是「拖进来的那行没有序号」，以及随后点置顶「那个技能不见了」
        # （置顶按 `_entries` 重建，而它里面从来没有这一条）。
        self._order.model().rowsMoved.connect(self._schedule_sync)
        self._order.model().rowsInserted.connect(self._schedule_sync)
        # 拖出去（移到别处）同样要同步，否则删掉的那条会留在配置里。
        self._order.model().rowsRemoved.connect(self._schedule_sync)
        right.addWidget(self._order, stretch=1)

        buttons = QHBoxLayout()
        top = QPushButton("置顶")
        top.setToolTip("把选中的技能挪到第一位，其余顺序不变")
        top.clicked.connect(self.promote_selected)
        buttons.addWidget(top)
        up = QPushButton("上移")
        up.clicked.connect(lambda: self._move_selected(-1))
        buttons.addWidget(up)
        down = QPushButton("下移")
        down.clicked.connect(lambda: self._move_selected(1))
        buttons.addWidget(down)
        remove = QPushButton("移除")
        remove.clicked.connect(self._remove_selected)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        right.addLayout(buttons)

        note = QLabel(
            "越靠上越优先：三张卡里排名最靠前的那张会被选中；三张都不在表里时每局自动"
            "刷新一次，刷新后仍无匹配则选左侧第一张。鼠标停在任一条上可以看到那张卡的图。"
            "标红的条目没有卡片模板，"
            "强化面板认不出、永远选不上——要用它得先往 技能/提取卡片/英雄名/ 补图。"
        )
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        right.addWidget(note)

        right_holder = QWidget()
        right_holder.setLayout(right)
        outer.addWidget(right_holder, stretch=1)

    # ---------- 数据 ----------

    def entries(self) -> tuple[str, ...]:
        return tuple(self._entries)

    def set_entries(self, entries: tuple[str, ...] | list[str]) -> None:
        self._entries = list(entries)
        self.reload()

    def reload(self) -> None:
        """按当前 `_entries` 重建两栏。"""
        self._loading = True
        try:
            current_hero = self._hero_list.currentItem()
            # 显示文本带着「已用/可用」计数，英雄名是它的第一段。
            hero_name = (
                current_hero.data(Qt.UserRole) if current_hero is not None else None
            )
            self._hero_list.clear()
            for hero in self._by_hero:
                enabled = sum(
                    1 for key in self._by_hero[hero] if key in self._entries
                )
                total = len(self._by_hero[hero])
                item = QListWidgetItem(f"{hero}　{enabled}/{total}")
                item.setData(Qt.UserRole, hero)
                item.setToolTip(
                    f"{hero} 有 {total} 个技能有卡片模板，其中 {enabled} 个已在顺序里。"
                    + ("剩下的加进去就能用，不需要任何新素材。" if enabled < total else "")
                )
                self._hero_list.addItem(item)
            if self._by_hero:
                target = hero_name if hero_name in self._by_hero else next(iter(self._by_hero))
                self._hero_list.setCurrentRow(list(self._by_hero).index(target))

            self._fill_order()
            self._fill_pool()
        finally:
            self._loading = False

    def _fill_pool(self) -> None:
        item = self._hero_list.currentItem()
        hero = item.data(Qt.UserRole) if item is not None else ""
        self._pool_title.setText(f"{hero} 的技能（拖到右侧，或双击加入末尾）" if hero else "技能")
        self._pool.clear()
        for key in self._by_hero.get(hero, ()):
            skill = key.rsplit("_", 1)[0]
            entry = QListWidgetItem(skill)
            entry.setData(Qt.UserRole, key)
            # 左栏列的都是有模板的技能，正是「这是哪张」最需要确认的地方。
            entry.setToolTip(_preview_html(key, f"{skill}（{hero}）"))
            if key in self._entries:
                # 已在顺序中的置灰、禁止再拖：重复条目里后面那个永远轮不到，
                # 而它看起来像是「配了两次所以更优先」。
                entry.setFlags(Qt.NoItemFlags)
                entry.setText(f"{skill}　（已在顺序中 · 第 {self._entries.index(key) + 1} 位）")
            self._pool.addItem(entry)

    def _fill_order(self) -> None:
        self._order.clear()
        missing = set(entries_without_templates(tuple(self._entries)))
        for index, key in enumerate(self._entries, start=1):
            skill, hero = key.rsplit("_", 1)
            item = QListWidgetItem(f"{index:02d}　{skill}　（{hero}）")
            item.setData(Qt.UserRole, key)
            if key in missing:
                item.setForeground(QBrush(self._warn_color))
                # **这条提示不能被图片顶掉**：缺模板意味着该条目永远选不上，比
                # 「这张卡长什么样」重要得多；何况它本来也没有图可显示。
                item.setToolTip(
                    "没有卡片模板：强化面板会把这张卡判成「认不出」，这一条永远选不上。"
                    "要用它得先往 技能/提取卡片/英雄名/ 里补 技能名_英雄名.png"
                )
            else:
                item.setToolTip(_preview_html(key, f"{skill}（{hero}）"))
            self._order.addItem(item)
        parts = [f"共 {len(self._entries)} 条"]
        if missing:
            parts.append(f"其中 {len(missing)} 条缺卡片模板、永远选不上")
        unused = templates_not_configured(tuple(self._entries))
        if unused:
            # 反方向的缺口：有模板、认得出，但没进表。不是错误而是选择，所以只说一句，
            # 不标红——但值得说，因为它不需要任何新素材，左栏加一下就能用。
            parts.append(f"另有 {len(unused)} 个技能有模板但没加进来")
        self._order_hint.setText("　·　".join(parts))
        self._order_hint.setProperty("role", "error" if missing else "dim")
        self._order_hint.style().unpolish(self._order_hint)
        self._order_hint.style().polish(self._order_hint)

    # ---------- 改动 ----------

    def _schedule_sync(self, *_args) -> None:
        """把同步排到当前事件处理之后。

        `singleShot(0)` 而不是直接调：拖放期间控件还在改自己的模型，此刻重建列表
        既读不到完整数据，也会把 Qt 正在用的那些 item 抽掉。
        """
        if self._loading:
            return
        QTimer.singleShot(0, self._sync_from_widget)

    def _sync_from_widget(self) -> None:
        """列表被拖动过之后，把控件里的顺序读回 `_entries`。

        读的是每一项的 `UserRole`（原始 `技能_英雄` 键）而不是显示文本——显示文本带着
        序号和英雄括号，解析它等于把展示格式变成数据格式，改一次排版就会崩。
        """
        if self._loading:
            return
        keys = []
        for row in range(self._order.count()):
            key = self._order.item(row).data(Qt.UserRole)
            if key:
                keys.append(key)
        if keys == self._entries:
            return
        self._entries = keys
        self.reload()
        self.changed.emit()

    def _add(self, key: str) -> None:
        if key in self._entries:
            return
        self._entries.append(key)
        self.reload()
        self.changed.emit()

    def _add_selected(self) -> None:
        item = self._pool.currentItem()
        if item is None or not (item.flags() & Qt.ItemIsEnabled):
            return
        self._add(item.data(Qt.UserRole))

    def _on_pool_double_clicked(self, item: QListWidgetItem) -> None:
        if item.flags() & Qt.ItemIsEnabled:
            self._add(item.data(Qt.UserRole))

    def _on_hero_changed(self, _text: str) -> None:
        if self._loading:
            return
        self._fill_pool()

    def _remove_selected(self) -> None:
        item = self._order.currentItem()
        if item is None:
            return
        key = item.data(Qt.UserRole)
        self._entries = [entry for entry in self._entries if entry != key]
        self.reload()
        self.changed.emit()

    def promote_selected(self) -> None:
        """把选中那条挪到第一位。

        **不是「一路上移」**：上移是与相邻项对调，对调着走到顶会把原来的第一名换到
        中间去，整张表的顺序全乱。这里取出再插到最前，其余条目相对次序原样不动——
        这张表整体就是优先级，动了别处等于顺手改了别的技能的优先级。

        提供它是因为表实测 25 条，把最底下那条挪到第一位要点 24 次上移，而「换一个
        最优先的技能」恰恰是这一页最常做的事。
        """
        row = self._selected_index()
        if row is None or row == 0:
            # 没选中与已经在第一位都是「什么都不用做」。此时不发 changed：把没变的
            # 东西标成有改动，会让人对着一份没差别的配置纠结要不要保存。
            return
        self._entries.insert(0, self._entries.pop(row))
        self.reload()
        self._order.setCurrentRow(0)
        self.changed.emit()

    def _selected_index(self) -> int | None:
        """选中那一条在 `_entries` 里的下标，**按技能键找，不按行号**。

        行号只在控件与 `_entries` 完全一致时才等价于下标，而那个前提被拖放破坏过
        （见 `_schedule_sync`）。不一致时按行号去 `pop` 会移走**另一个**技能，而且
        列表一重建，使用者选中的那条就凭空消失了——正是实机上报出来的样子。
        按 key 找的话，最坏也只是这一次不动。
        """
        item = self._order.currentItem()
        if item is None:
            return None
        key = item.data(Qt.UserRole)
        try:
            return self._entries.index(key)
        except ValueError:
            return None

    def _move_selected(self, delta: int) -> None:
        """上移/下移。提供按钮而不是只靠拖拽：25 条列表里精确拖一位很难，
        而「把这条往上挪一格」是最常做的操作。"""
        row = self._selected_index()
        if row is None:
            return
        target = row + delta
        if not (0 <= target < len(self._entries)):
            return
        self._entries[row], self._entries[target] = (
            self._entries[target],
            self._entries[row],
        )
        self.reload()
        self._order.setCurrentRow(target)
        self.changed.emit()

# -*- coding: utf-8 -*-
"""主窗口骨架：标题栏 + 左侧导航 + 页面区 + 底栏。

本任务（T6）只搭骨架与主题切换，三个页面都是占位；页面内容由后续任务填进
`_pages` 里对应的位置。刻意先把骨架单独立起来，是为了让「窗口能开、主题能切、
导航能点」这件事在没有任何页面逻辑的情况下先成立——页面出问题时才分得清是页面
的事还是骨架的事。

窗口尺寸 1000×760 取自设计规范。这里用 `resize` 而不是 `setFixedSize`：固定尺寸
在高 DPI 或大字号环境下会把内容截掉，而这个窗口里有表格和日志，宁可让人拉大。
"""
from __future__ import annotations

import copy
import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from wechat_helper.config import DEFAULT_USER_CONFIG_PATH, ConfigError
from wechat_helper.config_io import (
    detect_external_change,
    diff_count,
    load_document,
    save_document,
)
from wechat_helper.ui.log_bridge import LogBridge
from wechat_helper.ui.page_basic import BasicPage
from wechat_helper.ui.page_coop import CoopPage
from wechat_helper.ui.page_log import LogPage
from wechat_helper.ui.theme import DEFAULT_THEME, PALETTES, build_qss, other_theme

logger = logging.getLogger(__name__)

#: 标题栏路径栏的最大宽度（像素）。超出的部分中间省略，完整路径看 tooltip。
_PATH_LABEL_MAX_WIDTH = 560

#: 左侧导航项：(内部键, 显示名)。顺序即显示顺序。
_NAV_ITEMS = (
    ("basic", "基本"),
    ("coop", "合作模式"),
    ("log", "运行日志"),
)


class MainWindow(QMainWindow):
    def __init__(self, user_path=DEFAULT_USER_CONFIG_PATH) -> None:
        super().__init__()
        self._theme = DEFAULT_THEME
        self._nav_buttons: dict[str, QPushButton] = {}
        self._pages: dict[str, QWidget] = {}
        self._current = _NAV_ITEMS[0][0]
        self._user_path = Path(user_path)
        #: 每页顶部各有一份保存行；它们控制同一份文档，统一刷新。
        self._save_bars: list[dict] = []
        #: 日志页有没有「没看过的警告」。在这里显式初始化，不靠 getattr 兜——
        #: 兜出来的 AttributeError 发生在 Qt 槽函数里，而槽里的异常不会往外抛：
        #: 表现是程序卡住不动而终端一声不响，排查会绕很久（实测就绕了一次）。
        self._log_unread = False

        # 载入配置。**失败也要把窗口建起来**：配置坏掉的那一刻恰恰最需要界面，
        # 因为配置坏了就打不开等于把唯一的修复工具锁在门后。
        self._doc = None
        self._saved_snapshot: dict = {}
        self._load_error: str | None = None
        try:
            self._doc = load_document(self._user_path)
            self._saved_snapshot = copy.deepcopy(self._doc.data)
        except ConfigError as exc:
            self._load_error = str(exc)
            logger.error("用户设置载入失败：%s", exc)

        self.setWindowTitle("挂机脚本 · 设置")
        self.resize(1000, 760)
        self._build()
        self.apply_theme(self._theme)
        self._select("basic")
        self._refresh_dirty()

    # ---------- 装配 ----------

    def _build(self) -> None:
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_title_bar())

        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        middle.addWidget(self._build_nav())
        middle.addWidget(self._build_pages(), stretch=1)
        outer.addLayout(middle, stretch=1)

        outer.addWidget(self._build_foot_placeholder())
        self.setCentralWidget(root)

    def _build_title_bar(self) -> QWidget:
        bar = QFrame()
        bar.setProperty("role", "head")
        bar.setFixedHeight(32)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(8)

        title = QLabel("挂机脚本 · 设置")
        title.setProperty("role", "title")
        layout.addWidget(title)

        # 配置文件路径用等宽字体显示：出问题时第一件要确认的就是「它到底在读哪个
        # 文件」，而路径里的分隔符在比例字体下容易看错。
        #
        # 显示的必须是 `self._user_path`（本实例实际读的那个），不是默认常量——
        # 用常量的话在副本上跑时标题栏会指向仓库里那份，而这一栏存在的唯一理由
        # 就是回答「读的是哪个文件」，指错等于比不显示更糟。
        # 限宽 + 中间省略：路径可能很长（临时目录动辄上百字符），不限宽它会把整个
        # 窗口横向撑开——一栏参考信息不该反过来决定窗口尺寸。完整路径挂在 tooltip 上，
        # 省略在中间而不是末尾，因为文件名恰恰是最需要看清的那一截。
        path_label = QLabel()
        path_label.setProperty("role", "mono")
        path_label.setMaximumWidth(_PATH_LABEL_MAX_WIDTH)
        full = str(self._user_path)
        path_label.setText(
            path_label.fontMetrics().elidedText(
                full, Qt.ElideMiddle, _PATH_LABEL_MAX_WIDTH
            )
        )
        path_label.setToolTip(full)
        layout.addWidget(path_label)

        layout.addStretch(1)

        self._theme_button = QPushButton()
        self._theme_button.clicked.connect(self._toggle_theme)
        layout.addWidget(self._theme_button)
        return bar

    def _build_nav(self) -> QWidget:
        nav = QFrame()
        nav.setProperty("role", "nav")
        nav.setFixedWidth(126)
        layout = QVBoxLayout(nav)
        layout.setContentsMargins(0, 6, 0, 6)
        layout.setSpacing(2)

        for key, label in _NAV_ITEMS:
            button = QPushButton(label)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, k=key: self._select(k))
            self._nav_buttons[key] = button
            layout.addWidget(button)

        layout.addStretch(1)
        return nav

    def _build_pages(self) -> QWidget:
        self._stack = QStackedWidget()
        for key, label in _NAV_ITEMS:
            if key == "basic":
                page = self._build_basic_page()
            elif key == "coop":
                page = self._build_coop_page()
            elif key == "log":
                page = self._build_log_page()
            else:
                page = self._build_placeholder_page(label)
            page.setProperty("role", "page")
            self._pages[key] = page
            self._stack.addWidget(page)
        return self._stack

    def _build_basic_page(self) -> QWidget:
        """基本页 = 顶部保存行 + `BasicPage`。

        配置载入失败时这里放的是错误说明而不是页面：没有 `doc` 就没有可编辑的东西，
        而假装显示一个空页面会让人以为配置是空的。
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_save_bar())

        if self._doc is None:
            box = QVBoxLayout()
            box.setContentsMargins(14, 14, 14, 14)
            title = QLabel("用户设置读不出来，界面暂时无法编辑")
            title.setProperty("role", "error")
            detail = QLabel(self._load_error or "")
            detail.setProperty("role", "mono")
            detail.setWordWrap(True)
            detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
            hint = QLabel(
                f"改好 {self._user_path} 之后重开界面即可。"
                "报错里的名字就是文件里那一项的中文名。"
            )
            hint.setProperty("role", "dim")
            hint.setWordWrap(True)
            box.addWidget(title)
            box.addWidget(detail)
            box.addWidget(hint)
            box.addStretch(1)
            layout.addLayout(box)
            return page

        self._basic_page = BasicPage(self._doc)
        self._basic_page.changed.connect(self._refresh_dirty)
        layout.addWidget(self._basic_page, stretch=1)
        return page

    def _build_coop_page(self) -> QWidget:
        """合作模式页 = 顶部保存行 + `CoopPage`。

        保存行与基本页那份**行为完全相同**（都写整份文档）；两页各放一份只是为了
        不必来回切页。见 `_build_save_bar` 的说明。
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_save_bar(secondary=True))

        if self._doc is None:
            hint = QLabel("用户设置读不出来，先修好配置再回来")
            hint.setProperty("role", "error")
            box = QVBoxLayout()
            box.setContentsMargins(14, 14, 14, 14)
            box.addWidget(hint)
            box.addStretch(1)
            layout.addLayout(box)
            return page

        self._coop_page = CoopPage(self._doc)
        self._coop_page.changed.connect(self._refresh_dirty)
        layout.addWidget(self._coop_page, stretch=1)
        return page

    def _build_log_page(self) -> QWidget:
        """运行日志页。这里把 `LogBridge` 挂到 root logger 上。

        信号用 `QueuedConnection` 连：`LogBridge.emit()` 在产生日志的那个线程里执行，
        而 `LogPage.append` 会碰控件，只能在主线程跑。默认的 AutoConnection 在同线程
        时是直连，跨线程才排队——写成显式的 Queued 是为了让「这里有个线程边界」在
        代码上看得见，而不是依赖 Qt 猜对。
        """
        self._log_page = LogPage()
        self._log_page.unreadWarning.connect(self._mark_log_unread)
        self._log_bridge = LogBridge()
        self._log_bridge.recordArrived.connect(
            self._log_page.append, Qt.QueuedConnection
        )
        self._log_bridge.install()
        return self._log_page

    def _mark_log_unread(self) -> None:
        """有 WARNING 及以上时在导航项上点个红点；切到该页即清除。"""
        if self._current == "log":
            return
        self._log_unread = True
        self._refresh_nav_badges()

    def _refresh_nav_badges(self) -> None:
        button = self._nav_buttons.get("log")
        if button is None:
            return
        button.setText("运行日志 ●" if self._log_unread else "运行日志")

    def _build_save_bar(self, *, secondary: bool = False) -> QWidget:
        """保存行。

        **保存范围只有一个**：这一行的按钮把整份文档写回磁盘，未保存计数也是全局的。
        设计原型里保存是分范围的（基本设置一处、模板一处），那是为多模板准备的；
        本期没有模板，若还留两个作用域不同的保存按钮，「我在那页点了保存，这页的
        改动到底存没存」就成了一个必须靠记忆回答的问题。
        """
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 10, 14, 8)
        layout.setSpacing(8)

        save = QPushButton("保存设置")
        save.setProperty("role", "primary")
        save.clicked.connect(self.save)
        layout.addWidget(save)

        undo = QPushButton("撤销修改")
        undo.clicked.connect(self.undo)
        layout.addWidget(undo)

        dirty = QLabel("")
        dirty.setProperty("role", "dim")
        layout.addWidget(dirty)
        layout.addStretch(1)

        if secondary:
            note = QLabel("与「基本」页那个保存按钮完全等价：都保存整份设置")
            note.setProperty("role", "dim")
            layout.addWidget(note)

        # 每页一份保存行，但它们控制的是同一份文档。登记进列表统一刷新——原先直接
        # 存在 self._save_button 上，第二次调用会覆盖第一次，于是基本页那两个按钮
        # 再也不会被 _refresh_dirty 更新（永远停在初始的置灰状态）。
        self._save_bars.append({"save": save, "undo": undo, "dirty": dirty})
        return bar

    def _build_placeholder_page(self, label: str) -> QWidget:
        """占位页。后续任务把真实页面替换进 `_pages`，见 :meth:`replace_page`。"""
        page = QWidget()
        page.setProperty("role", "page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        placeholder = QLabel(f"「{label}」页还没做")
        placeholder.setProperty("role", "dim")
        layout.addWidget(placeholder)
        layout.addStretch(1)
        return page

    def _build_foot_placeholder(self) -> QWidget:
        foot = QFrame()
        foot.setProperty("role", "foot")
        foot.setFixedHeight(36)
        layout = QHBoxLayout(foot)
        layout.setContentsMargins(10, 0, 10, 0)
        hint = QLabel("运行控制还没做（F8 启动／暂停 · F9 停止）")
        hint.setProperty("role", "dim")
        layout.addWidget(hint)
        layout.addStretch(1)
        return foot

    # ---------- 行为 ----------

    def replace_page(self, key: str, page: QWidget) -> None:
        """把某个占位页换成真实页面。供后续任务装配用。

        这里替调用方设上 `role="page"`（页面区的底色靠它），页面自己不必记得——
        忘一个就会有一页颜色和别的不一样，而这种差异要两页并排看才发现。
        """
        page.setProperty("role", "page")
        old = self._pages[key]
        index = self._stack.indexOf(old)
        self._stack.removeWidget(old)
        old.deleteLater()
        self._stack.insertWidget(index, page)
        self._pages[key] = page
        if self._current == key:
            self._stack.setCurrentWidget(page)

    # ---------- 保存与撤销 ----------

    def _refresh_dirty(self) -> None:
        """刷新每一份保存行的未保存计数与按钮可用性。"""
        if self._doc is None:
            for bar in self._save_bars:
                bar["save"].setEnabled(False)
                bar["undo"].setEnabled(False)
                bar["dirty"].setText("")
            return
        count = diff_count(self._doc.data, self._saved_snapshot)
        text = (
            f"有 {count} 处未保存的修改"
            if count
            else f"与磁盘上的 {self._user_path.name} 一致"
        )
        for bar in self._save_bars:
            bar["dirty"].setText(text)
            bar["save"].setEnabled(bool(count))
            bar["undo"].setEnabled(bool(count))

    def save(self) -> bool:
        """保存整份文档。返回是否真的写进去了。"""
        if self._doc is None:
            return False

        # 界面开着时用编辑器改配置是很自然的事，闷头覆盖会静默吃掉那些改动。
        if detect_external_change(self._doc):
            choice = QMessageBox.question(
                self,
                "磁盘上的文件已被改动",
                f"{self._user_path.name} 在你编辑期间被别的程序或编辑器改过。\n\n"
                "「覆盖」用界面上的内容盖掉磁盘上的；\n"
                "「重新加载」丢掉界面上的改动、读回磁盘上的那份。",
                QMessageBox.Save | QMessageBox.Reset | QMessageBox.Cancel,
            )
            if choice == QMessageBox.Cancel:
                return False
            if choice == QMessageBox.Reset:
                self.reload_from_disk()
                return False

        try:
            save_document(self._doc)
        except ConfigError as exc:
            # 试解析没过：原文件一点没动。中文原文直接显示，它用的就是使用者在
            # 配置文件里看到的那些名字。
            QMessageBox.warning(self, "这份设置存不进去", str(exc))
            return False
        except OSError as exc:
            QMessageBox.warning(self, "写不进磁盘", f"{self._user_path}\n\n{exc}")
            return False

        self._saved_snapshot = copy.deepcopy(self._doc.data)
        self._refresh_dirty()
        logger.info("已保存用户设置：%s", self._user_path)
        return True

    def undo(self) -> None:
        """回到上次保存的状态。只动内存，不碰磁盘。"""
        if self._doc is None:
            return
        self._doc.data.clear()
        self._doc.data.update(copy.deepcopy(self._saved_snapshot))
        self._reload_pages()
        self._refresh_dirty()

    def reload_from_disk(self) -> None:
        """丢掉界面上的改动，读回磁盘上那份。"""
        try:
            fresh = load_document(self._user_path)
        except ConfigError as exc:
            QMessageBox.warning(self, "重新加载失败", str(exc))
            return
        self._doc.data.clear()
        self._doc.data.update(fresh.data)
        self._doc.digest = fresh.digest
        self._saved_snapshot = copy.deepcopy(fresh.data)
        self._reload_pages()
        self._refresh_dirty()

    def _reload_pages(self) -> None:
        for attr in ("_basic_page", "_coop_page"):
            page = getattr(self, attr, None)
            if page is not None:
                page.reload_from_document()

    # ---------- 导航与主题 ----------

    def _select(self, key: str) -> None:
        self._current = key
        if key == "log":
            self._log_unread = False
            self._refresh_nav_badges()
        self._stack.setCurrentWidget(self._pages[key])
        for item_key, button in self._nav_buttons.items():
            # 选中态靠 role 属性切换，而不是逐个改 styleSheet——后者会覆盖整份 QSS。
            button.setProperty("role", "navOn" if item_key == key else "nav")
            self._repolish(button)

    def _toggle_theme(self) -> None:
        self.apply_theme(other_theme(self._theme))

    def apply_theme(self, theme: str) -> None:
        """换配色。重设整份 QSS 后必须 polish，否则已经显示出来的控件不重画。"""
        self._theme = theme
        self._theme_button.setText(
            "切换为浅色" if theme == "dark" else "切换为深色"
        )
        # QSS 设在 QApplication 上而不是本窗口：将来的托盘菜单、弹出对话框都不是
        # 本窗口的子控件，设在窗口上它们会退回系统默认配色，深色下格外突兀。
        instance = QApplication.instance()
        if instance is not None:
            instance.setStyleSheet(build_qss(PALETTES[theme]))
        self._repolish(self)

    def _repolish(self, widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()

    def closeEvent(self, event) -> None:
        """关窗前把日志 handler 摘下来。

        留在 root logger 上而目标控件已经销毁的话，之后任何一条日志都会崩——而那时
        窗口已经不在了，异常只会打在终端上，看起来像是「关掉界面后程序莫名报错」。
        """
        bridge = getattr(self, "_log_bridge", None)
        if bridge is not None:
            bridge.uninstall()
        super().closeEvent(event)

    @property
    def theme(self) -> str:
        return self._theme

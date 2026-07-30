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

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from wechat_helper.config import DEFAULT_USER_CONFIG_PATH
from wechat_helper.ui.theme import DEFAULT_THEME, PALETTES, build_qss, other_theme

#: 左侧导航项：(内部键, 显示名)。顺序即显示顺序。
_NAV_ITEMS = (
    ("basic", "基本"),
    ("coop", "合作模式"),
    ("log", "运行日志"),
)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self._theme = DEFAULT_THEME
        self._nav_buttons: dict[str, QPushButton] = {}
        self._pages: dict[str, QWidget] = {}
        self._current = _NAV_ITEMS[0][0]

        self.setWindowTitle("挂机脚本 · 设置")
        self.resize(1000, 760)
        self._build()
        self.apply_theme(self._theme)
        self._select("basic")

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
        path_label = QLabel(str(DEFAULT_USER_CONFIG_PATH))
        path_label.setProperty("role", "mono")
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
            page = self._build_placeholder_page(label)
            self._pages[key] = page
            self._stack.addWidget(page)
        return self._stack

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

    def _select(self, key: str) -> None:
        self._current = key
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

    @property
    def theme(self) -> str:
        return self._theme

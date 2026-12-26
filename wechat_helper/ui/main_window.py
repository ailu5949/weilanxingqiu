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
import sys
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QScrollArea,
    QApplication,
    QComboBox,
    QFrame,
    QInputDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSystemTrayIcon,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from wechat_helper.config import (
    DEFAULT_PRESET_ROOT,
    DEFAULT_USER_CONFIG_PATH,
    ROLE_NAMES,
    ConfigError,
    load_runtime_config,
)
from wechat_helper.daily_progress import DailyProgress
from wechat_helper.pause_reasons import USER_REQUEST
from license_protocol import errors as license_errors
from wechat_helper.license import gate as license_gate
from wechat_helper.license.heartbeat import Heartbeat, interval_from_policy
from wechat_helper.runtime import RuntimeController, RuntimeState
from wechat_helper.ui.page_license import LicensePage, 可以启动
from wechat_helper.version import __version__ as APP_VERSION
from wechat_helper.config_io import (
    detect_external_change,
    diff_count,
    load_document,
    save_document,
)
from wechat_helper.config_presets import (
    DEFAULT_PRESET_NAME,
    list_presets,
)
from wechat_helper.config_presets import delete_preset as remove_preset
from wechat_helper.config_presets import load_preset as read_preset
from wechat_helper.config_presets import save_preset as write_preset
from wechat_helper.version import credit_line
from wechat_helper import updater
from wechat_helper.ui.log_bridge import LogBridge
from wechat_helper.ui.update_controller import UpdateController
from wechat_helper.ui.page_basic import BasicPage
from wechat_helper.ui.page_coop import CoopPage
from wechat_helper.ui.page_daily import DailyPage
from wechat_helper.ui.page_diagnostics import DiagnosticsPage
from wechat_helper.ui.page_log import LogPage
from wechat_helper.ui.page_misc import MiscPage
from wechat_helper.ui.hotkeys import HotkeyFilter
from wechat_helper.ui.runbar import RunBar
from wechat_helper.ui.theme import DEFAULT_THEME, PALETTES, build_qss, other_theme
from wechat_helper.ui.worker import AutomationWorker

logger = logging.getLogger(__name__)

#: 标题栏路径栏的最大宽度（像素）。超出的部分中间省略，完整路径看 tooltip。
_PATH_LABEL_MAX_WIDTH = 560

#: 左侧导航项：(内部键, 显示名)。顺序即显示顺序。
_NAV_ITEMS = (
    # 授权排第一：没激活时别的页都白配。排在后面的话，使用者打开软件按 F8 没反应，
    # 而原因藏在一个要滚动才看得见的页签里。
    ("license", "授权"),
    ("basic", "基本"),
    ("coop", "合作模式"),
    # 与合作模式并列，不在它下面：日常任务不分角色、也不消耗挑战票，
    # 两者可以只开一个（只跑采矿是合理用法）。
    ("daily", "日常任务"),
    # 工会任务：**与日常任务同级**（使用者 2026-10-05 指定）。跑的时候跟着日常
    # 那一趟走，但配置与界面都是独立的一节。
    ("guild", "工会任务"),
    # 竞技场对战：与日常任务一样是绕道流水线，放在它下面（使用者 2026-10-05）。
    ("arena", "竞技场"),
    ("campaign", "主线关卡"),
    # 全部战斗共用的等待设置。
    ("pace", "战斗节奏"),
    # 与日常任务并列：杂项任务不分角色，且它开着时合作模式整块不跑——
    # 放在合作模式下面会让人以为它是合作模式的一部分。
    ("misc", "杂项任务"),
    ("log", "运行日志"),
    ("diag", "诊断"),
)


class MainWindow(QMainWindow):
    #: 心跳线程发现授权没了，借它回到界面线程再弹框（后台线程不许碰控件）。
    _license_lost = Signal(object)

    def __init__(
        self, user_path=DEFAULT_USER_CONFIG_PATH, preset_root=DEFAULT_PRESET_ROOT
    ) -> None:
        super().__init__()
        self._theme = DEFAULT_THEME
        self._nav_buttons: dict[str, QPushButton] = {}
        self._pages: dict[str, QWidget] = {}
        self._current = _NAV_ITEMS[0][0]
        self._user_path = Path(user_path)
        #: 方案根目录。必须跟着 `user_path` 走——「当前方案」是靠它解析的。
        self._preset_root = Path(preset_root)
        #: 每页顶部各有一份保存行；它们控制同一份文档，统一刷新。
        self._save_bars: list[dict] = []
        #: 日志页有没有「没看过的警告」。在这里显式初始化，不靠 getattr 兜——
        #: 兜出来的 AttributeError 发生在 Qt 槽函数里，而槽里的异常不会往外抛：
        #: 表现是程序卡住不动而终端一声不响，排查会绕很久（实测就绕了一次）。
        self._log_unread = False
        #: `{角色: 该角色当前方案的内容}`，与 `_preset_saved` 一起构成第二、三份
        #: 「文档」。保存/撤销/未保存计数都必须**跨这三份**算——一份配置如今分散在
        #: 用户设置与两份方案里，只盯着用户设置会让「改了合成规则却显示已保存」。
        self._presets: dict[str, dict] = {}
        self._preset_saved: dict[str, dict] = {}
        self._preset_names: dict[str, str] = {}

        #: 授权门。源码模式下是 `None`——**不是一台「不查」的假门**：假门会让
        #: 调用方以为授权系统在跑而它什么都不做，那种「看着有、其实没有」正是本
        #: 项目反复吃亏的形态。
        self._license_gate = license_gate.build_default(APP_VERSION)
        #: 版本检查与一键下载（`updater`）。**只在打包版联网查**：源码模式和全套界面
        #: 测试都不该每次起窗口就去敲授权服务。
        self._update_info = None
        self._update_ready = False
        self._update_checked = False
        self._license_page = None
        #: 心跳线程。**挂在「正在跑」上**：要防的是两台机器同时在跑，不是同时
        #: 开着窗口；顺带把外联频率降到最低。
        self._heartbeat = None
        #: 最近一次授权判定。`None` = 源码模式，`可以启动()` 恒放行。
        self._license_decision = None
        self._renew_box = None
        self._license_lost.connect(self._prompt_renew)

        #: 运行状态与工作线程。controller 是界面与自动化之间唯一的共享状态。
        self._controller = RuntimeController()
        self._worker: AutomationWorker | None = None
        #: 工作线程报错后的中文说明；下一次成功启动时清掉。
        self._worker_error: str | None = None
        #: 本次运行的计时。今日局数另由 DailyProgress 持久化，不受启停影响。
        self._elapsed = QElapsedTimer()
        self._elapsed_running = False

        # 载入配置。**失败也要把窗口建起来**：配置坏掉的那一刻恰恰最需要界面，
        # 因为配置坏了就打不开等于把唯一的修复工具锁在门后。
        self._doc = None
        self._saved_snapshot: dict = {}
        self._load_error: str | None = None
        try:
            self._doc = load_document(self._user_path)
            self._saved_snapshot = copy.deepcopy(self._doc.data)
            self._load_role_presets()
        except ConfigError as exc:
            self._load_error = str(exc)
            logger.error("用户设置载入失败：%s", exc)

        # 版本号进标题栏：朋友截图报问题时，那一行几乎总在画面里，
        # 而「你用的是哪一版」是排查的第一句话。
        self.setWindowTitle(f"{credit_line()} · 设置")
        self.resize(1000, 760)
        self._build()
        self.apply_theme(self._theme)
        self._select("basic")
        self._refresh_dirty()

        # 底栏每秒刷一次：计时要走，暂停原因也可能在任意一帧被自动化改写
        # （认不出页面、票不够……），只在按钮被点时刷新会让底栏停在旧状态上。
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh_run_bar)
        self._tick.start()
        self._refresh_run_bar()

        self._hotkeys = HotkeyFilter()
        self._hotkeys.startPausePressed.connect(self.toggle_start_pause)
        self._hotkeys.stopPressed.connect(self.stop_automation)
        self._hotkeys_registered = False
        self._build_tray()

    # ---------- 角色方案 ----------

    def _load_role_presets(self) -> None:
        """把两个角色各自的「当前方案」读进内存。

        读不出来（文件被删、JSON 坏了）时**退回默认方案并记一条 WARNING**，不抛异常：
        界面必须打得开，否则配置坏掉的那一刻恰恰把唯一的修复工具锁在了门后。默认方案
        本身也可能被改或被删（它没有特权），所以这里还有第二层退路：连它都读不出来时
        退成空方案。守住「至少剩一份」的是 `config_presets.delete_preset`。
        """
        coop = self._doc.data.setdefault("合作模式", {})
        for role in ROLE_NAMES:
            entry = coop.setdefault(role, {})
            name = entry.get("当前方案") or DEFAULT_PRESET_NAME
            try:
                data = read_preset(role, name, root=self._preset_root)
            except ConfigError as exc:
                logger.warning("%s 的方案「%s」读不出来，退回默认方案：%s", role, name, exc)
                name = DEFAULT_PRESET_NAME
                try:
                    data = read_preset(role, name, root=self._preset_root)
                except ConfigError as fallback_exc:
                    logger.error("%s 连默认方案都读不出来：%s", role, fallback_exc)
                    data = {}
            self._preset_names[role] = name
            self._presets[role] = data
            self._preset_saved[role] = copy.deepcopy(data)

    def _refresh_preset_boxes(self) -> None:
        page = getattr(self, "_coop_page", None)
        if page is None:
            return
        for role in ROLE_NAMES:
            page.role_section(role).set_preset_names(
                list_presets(role, root=self._preset_root), self._preset_names.get(role, "")
            )

    def switch_preset(self, role: str, name: str) -> bool:
        """把某个角色切到另一份方案。只改内存，落盘仍要点「保存设置」。"""
        if self._doc is None or name == self._preset_names.get(role):
            return False
        if diff_count(self._presets[role], self._preset_saved[role]):
            choice = QMessageBox.question(
                self,
                "这份方案还有没保存的改动",
                f"{role}的方案「{self._preset_names[role]}」有没保存的改动，"
                f"切到「{name}」会丢掉它们。要继续吗？",
                QMessageBox.Yes | QMessageBox.No,
            )
            if choice != QMessageBox.Yes:
                self._refresh_preset_boxes()  # 把下拉框拨回原来那份
                return False
        try:
            data = read_preset(role, name, root=self._preset_root)
        except ConfigError as exc:
            QMessageBox.warning(self, "这份方案加载不了", str(exc))
            self._refresh_preset_boxes()
            return False

        # 就地换内容而不是换字典对象：控件持有的是同一个引用。
        self._presets[role].clear()
        self._presets[role].update(data)
        self._preset_saved[role] = copy.deepcopy(data)
        self._preset_names[role] = name
        self._doc.data["合作模式"].setdefault(role, {})["当前方案"] = name
        self._coop_page.role_section(role).reload_from_document()
        self._refresh_preset_boxes()
        self._refresh_dirty()
        logger.info("%s 切换到方案「%s」（还需点「保存设置」才生效）", role, name)
        return True

    def save_role_preset(self, role: str) -> bool:
        """只把某个角色的打法写回它自己的方案文件，**不碰用户设置**。

        与顶上那个「保存设置」的区别只在作用域。顶上那个一直也在写方案，但方案行上
        不摆一个按钮，没人看得出来——于是「改了打法只能另存为」成了很自然的误解。

        作用域小还有个实际好处：使用者常常是在别的页面改到一半时想先把打法存下来，
        顺手把用户设置一起写了就成了一次意料之外的落盘。
        """
        if self._doc is None or role not in self._presets:
            return False
        try:
            write_preset(
                role, self._presets[role], self._preset_names[role], root=self._preset_root
            )
        except ConfigError as exc:
            QMessageBox.warning(self, f"{role}的方案存不进去", str(exc))
            return False
        except OSError as exc:
            QMessageBox.warning(self, "写不进磁盘", str(exc))
            return False

        self._preset_saved[role] = copy.deepcopy(self._presets[role])
        self._refresh_dirty()
        logger.info("已保存%s方案「%s」", role, self._preset_names[role])
        return True

    def save_preset_as(self, role: str) -> bool:
        """把某个角色当前这份打法另存为新方案，并立刻切过去。"""
        if self._doc is None:
            return False
        name, ok = QInputDialog.getText(self, f"另存为{role}方案", "方案名")
        if not ok:
            return False
        try:
            path = write_preset(role, self._presets[role], name, root=self._preset_root)
        except ConfigError as exc:
            QMessageBox.warning(self, "这个方案存不进去", str(exc))
            return False
        except OSError as exc:
            QMessageBox.warning(self, "写不进磁盘", str(exc))
            return False

        self._preset_names[role] = path.stem
        self._preset_saved[role] = copy.deepcopy(self._presets[role])
        self._doc.data["合作模式"].setdefault(role, {})["当前方案"] = path.stem
        self._refresh_preset_boxes()
        self._refresh_dirty()
        logger.info("已另存%s方案：%s", role, path)
        return True

    def delete_preset(self, role: str) -> bool:
        name = self._preset_names.get(role, "")
        if not name:
            return False
        choice = QMessageBox.question(
            self,
            "删除方案",
            f"确定删掉{role}的方案「{name}」吗？这个动作不可撤销。",
            QMessageBox.Yes | QMessageBox.No,
        )
        if choice != QMessageBox.Yes:
            return False
        try:
            remove_preset(role, name, root=self._preset_root)
        except (ConfigError, OSError) as exc:
            QMessageBox.warning(self, "删不掉", str(exc))
            return False
        logger.info("已删除%s方案：%s", role, name)
        # 删掉的正是当前那份，必须切到一个还在的——留着会让配置指向一个不存在的方案。
        self._preset_names[role] = ""
        self.switch_preset(role, DEFAULT_PRESET_NAME)
        return True

    def _build_tray(self) -> None:
        """托盘图标。挂机时窗口占着任务栏没意义，收进托盘更合适。

        菜单里带启动/暂停/停止，是为了不必先把窗口叫回来才能操作——虽然有全局热键，
        但热键注册失败时托盘菜单就是唯一的备用操作入口。

        图标用文字画：项目里没有 .ico 素材，而托盘没有图标时 Qt 会给一个空白方块，
        那东西在托盘里根本认不出是谁。
        """
        pixmap = QPixmap(16, 16)
        pixmap.fill(QColor(PALETTES[self._theme]["accent"]))
        self._tray = QSystemTrayIcon(QIcon(pixmap), self)
        self._tray.setToolTip("挂机脚本 · 设置")

        menu = QMenu()
        menu.addAction("显示配置窗口", self._restore_from_tray)
        menu.addSeparator()
        menu.addAction("启动／暂停　F8", self.toggle_start_pause)
        menu.addAction("停止　F9", self.stop_automation)
        menu.addSeparator()
        menu.addAction("退出", self._quit_from_tray)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.DoubleClick:
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self) -> None:
        """从托盘退出。走 close() 而不是直接 quit：closeEvent 里有停线程、注销热键、
        摘日志 handler 那一整套清理，绕过它会留下一个还在跑的线程。

        close() 若被使用者在确认框里否掉（还在跑、选了「不退出」），下面的 quit() 就
        不该执行——所以看 close() 的返回值。"""
        if not self.close():
            return
        instance = QApplication.instance()
        if instance is not None:
            instance.quit()

    def minimize_to_tray(self) -> None:
        self.hide()
        self._tray.showMessage(
            "挂机脚本",
            "窗口已收进托盘，双击托盘图标可以叫回来。F8／F9 照样有效。",
            QSystemTrayIcon.Information,
            3000,
        )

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

        outer.addWidget(self._build_run_bar())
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

        # 白蛇推荐只给本地源码运行使用：打包发布版（冻结）一律不出现这个入口。
        self._white_button = None
        if not getattr(sys, "frozen", False):
            from wechat_helper.ui.white_entry import make_white_button

            self._white_button = make_white_button()
            layout.addWidget(self._white_button)

        self._update_button = QPushButton()
        self._update_button.setVisible(False)
        self._update_button.clicked.connect(self._on_update_clicked)
        layout.addWidget(self._update_button)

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
            if key == "license":
                page = self._build_license_page()
            elif key == "basic":
                page = self._build_basic_page()
            elif key == "coop":
                page = self._build_coop_page()
            elif key == "daily":
                page = self._build_daily_page()
            elif key == "misc":
                page = self._build_misc_page()
            elif key == "guild":
                page = self._build_guild_page()
            elif key == "arena":
                page = self._build_arena_page()
            elif key == "campaign":
                page = self._build_campaign_page()
            elif key == "pace":
                page = self._build_pace_page()
            elif key == "log":
                page = self._build_log_page()
            elif key == "diag":
                page = DiagnosticsPage()
            else:
                page = self._build_placeholder_page(label)
            page.setProperty("role", "page")
            self._pages[key] = page
            self._stack.addWidget(page)
        return self._stack

    def _build_license_page(self) -> QWidget:
        """授权页。机器码取 `guid` 的前 16 位——够客服辨识，又不至于长到没法念。"""
        指纹文本 = ""
        if self._license_gate is not None:
            指纹文本 = (self._license_gate._fp.as_payload().get("guid") or "")[:16]
        page = LicensePage(self._license_gate, fingerprint_text=指纹文本)
        page.授权变化.connect(self._on_license_changed)
        self._license_page = page
        return page

    def _on_license_changed(self, decision) -> None:
        self._license_decision = decision
        self._refresh_run_bar()

    def _license_bar_text(self) -> tuple[str, bool]:
        """底栏那段授权摘要。源码模式返回空串——不查授权时留一段空白只会让人猜。"""
        if self._license_gate is None or self._license_page is None:
            return "", True
        return self._license_page.摘要文本(), 可以启动(self._license_decision)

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

        self._coop_page = CoopPage(self._doc, self._presets)
        self._coop_page.changed.connect(self._refresh_dirty)
        self._coop_page.presetRequested.connect(self.switch_preset)
        self._coop_page.saveAsRequested.connect(self.save_preset_as)
        self._coop_page.deleteRequested.connect(self.delete_preset)
        self._coop_page.presetSaveRequested.connect(self.save_role_preset)
        layout.addWidget(self._coop_page, stretch=1)
        self._refresh_preset_boxes()
        return page

    def _build_daily_page(self) -> QWidget:
        """日常任务页 = 顶部保存行 + `DailyPage`。与合作模式页同构。"""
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

        self._daily_page = DailyPage(self._doc)
        self._daily_page.changed.connect(self._refresh_dirty)
        layout.addWidget(self._daily_page, stretch=1)
        return page

    def _build_misc_page(self) -> QWidget:
        """杂项任务页 = 顶部保存行 + `MiscPage`。与日常任务页同构。"""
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

        self._misc_page = MiscPage(self._doc)
        self._misc_page.changed.connect(self._refresh_dirty)
        layout.addWidget(self._misc_page, stretch=1)
        return page

    def _build_arena_page(self) -> QWidget:
        """竞技场页 = 顶部保存行 + `ArenaPage`。与杂项任务页同构。"""
        from wechat_helper.ui.page_arena import ArenaPage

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
        self._arena_page = ArenaPage(self._doc)
        self._arena_page.changed.connect(self._refresh_dirty)
        layout.addWidget(self._arena_page, stretch=1)
        return page

    def _build_pace_page(self) -> QWidget:
        """战斗节奏页 = 顶部保存行 + 可滚动的 `BattlePaceWidget`。"""
        from wechat_helper.ui.widget_battle_pace import BattlePaceWidget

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
        self._pace_page = BattlePaceWidget(self._doc)
        self._pace_page.changed.connect(self._refresh_dirty)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._pace_page)
        layout.addWidget(scroll, stretch=1)
        return page

    def _build_campaign_page(self) -> QWidget:
        """主线关卡页 = 顶部保存行 + `CampaignPage`。与竞技场页同构。"""
        from wechat_helper.ui.page_campaign import CampaignPage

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
        self._campaign_page = CampaignPage(self._doc)
        self._campaign_page.changed.connect(self._refresh_dirty)
        layout.addWidget(self._campaign_page, stretch=1)
        return page

    def _build_guild_page(self) -> QWidget:
        """工会任务页 = 顶部保存行 + `GuildPage`。与通用页同构。"""
        from wechat_helper.ui.page_guild import GuildPage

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
        self._guild_page = GuildPage(self._doc)
        self._guild_page.changed.connect(self._refresh_dirty)
        layout.addWidget(self._guild_page, stretch=1)
        return page

    def nav_keys(self) -> list[str]:
        """左侧导航的键，按显示顺序。供测试核对页签有没有漏。"""
        return [key for key, _label in _NAV_ITEMS]

    def daily_page(self) -> "DailyPage":
        return self._daily_page

    def misc_page(self) -> "MiscPage":
        return self._misc_page

    def coop_page(self) -> "CoopPage":
        return self._coop_page

    def dirty_count(self) -> int:
        """未保存的修改处数。供测试与外部查询，内部仍走 `_dirty_count`。"""
        return self._dirty_count()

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

    def _build_run_bar(self) -> QWidget:
        self._run_bar = RunBar()
        self._run_bar.set_theme(self._theme)
        self._run_bar.startPauseRequested.connect(self.toggle_start_pause)
        self._run_bar.stopRequested.connect(self.stop_automation)
        self._run_bar.trayRequested.connect(self.minimize_to_tray)
        return self._run_bar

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

    # ---------- 运行控制 ----------

    def toggle_start_pause(self) -> None:
        """F8 / 启动暂停按钮。

        三态转移：未运行 → 跑起来；运行中 → 暂停（可续算）；已暂停 → 继续。

        **刻意不用 `RuntimeController.toggle()`**：那个方法是 `RUNNING/PAUSED → stop()`，
        配合控制台「F8 跑/不跑、F9 退出」的两态模型。界面有独立的停止按钮，需要的是
        `RUNNING → PAUSED`。`CaptureLoopStep.run_once` 只认 `is RUNNING`，PAUSED 与
        STOPPED 对循环完全等价，所以直接调 start()/pause() 就够，不必改共用代码。
        """
        if self._config_error():
            return
        # 授权门排在配置检查之后、真正起跑之前：这一下要现查一次，
        # 不能用打开软件时那一次的结论——中间可能已经被别的机器抢走了。
        if not self._check_license("start"):
            return
        state = self._controller.state
        if state is RuntimeState.RUNNING:
            self._controller.pause(USER_REQUEST)
        else:
            if self._worker is None or not self._worker.isRunning():
                self._start_worker()
            self._controller.start()
            self._start_heartbeat()
            if state is RuntimeState.STOPPED:
                # 计时只清零**本次运行**。今日局数由 DailyProgress 按日期持久化，
                # 启动/停止一律不影响它——否则按一次停止再启动就能抹掉每日上限，
                # 那条唯一的刹车就形同虚设。
                self._elapsed.restart()
                self._elapsed_running = True
        self._refresh_run_bar()

    def _check_license(self, purpose: str) -> bool:
        """现查一次授权。源码模式恒放行。

        **暂停不查**：已经在跑的那一局停不停由心跳决定，而这里查的是「能不能
        起跑」——按 F8 想暂停时被授权拦住，人会以为界面卡死了。
        """
        if self._license_gate is None:
            return True
        if self._controller.state is RuntimeState.RUNNING:
            return True
        决定 = self._license_gate.refresh(purpose)
        if self._license_page is not None:
            self._license_page.apply(决定)
        else:
            self._on_license_changed(决定)
        if 可以启动(决定):
            return True
        self._prompt_renew(决定)
        self._select("license")
        return False

    def _start_heartbeat(self) -> None:
        """起心跳。**暂停不停它**——暂停是这个程序的常态（认不出页面就暂停），
        暂停期间被别的机器抢走会很意外；只有 F9 或关软件才算「不用了」。"""
        if self._license_gate is None or self._heartbeat is not None:
            return
        载荷 = getattr(self._license_decision, "payload", None)
        self._heartbeat = Heartbeat(
            self._license_gate, self._on_license_lost, interval_from_policy(载荷)
        )
        self._heartbeat.start()

    def _stop_heartbeat(self) -> None:
        if self._heartbeat is not None:
            self._heartbeat.stop()
            self._heartbeat = None

    def _prompt_renew(self, decision) -> None:
        """授权到期：弹框提示续费，点「立即购买」用系统浏览器打开购买页。

        用 `open()`（非阻塞）而不是 `exec()`：界面线程不能被卡住，测试也不会挂住。
        已经有一个框开着就不重复弹。
        """
        if getattr(decision, "error_code", None) != license_errors.EXPIRED:
            return
        if self._renew_box is not None and self._renew_box.isVisible():
            return
        from wechat_helper.ui.page_license import 续费网址, _系统浏览器打开

        box = QMessageBox(self)
        from wechat_helper.license import trial_auto

        试用 = getattr(decision, "reason", None) == trial_auto.ENDED_REASON
        box.setWindowTitle("试用已结束" if 试用 else "授权已到期")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("免费试用已结束，已停止运行。" if 试用 else "授权已到期，已停止运行。")
        box.setInformativeText(
            ("购买后在「授权」页输入激活码即可继续使用。" if 试用
             else "续费后输入新的激活码即可继续使用。")
            + "点「立即购买」打开购买页面。"
        )
        buy = box.addButton("立即购买", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        buy.clicked.connect(lambda: _系统浏览器打开(续费网址))
        self._renew_box = box
        box.open()

    def _on_license_lost(self, decision) -> None:
        """心跳发现授权没了。**跑在后台线程里，所以只碰 controller、不碰控件。**

        底栏自己有个 QTimer 每秒刷一次，状态会跟着显示出来；在这里直接改控件
        是跨线程操作 Qt，那种崩溃时机随机、栈也指不到这儿。

        **三个原因码而不是一个**：到期要去续费、被踢要去查是谁在用、别的
        （作废、换卡、验签不过）要去「授权」页看那句具体原因——三种行动完全
        不同，共用一句话会把排查引偏。

        **原因码写成字面量、不经过一个返回字符串的函数**：
        `tests/test_pause_reasons.py` 靠扫源码里 pause 调用的**字面量参数**来
        保证「每一处暂停都配了中文」，绕过它等于让那道穷尽性守卫对这三条失效
        ——而漏配文案的表现是底栏显示一个英文码，没人会注意到。
        （那条扫描连注释里的写法都会算进去，所以这段话里不能出现示例。）
        """
        码 = getattr(decision, "error_code", None)
        self._license_lost.emit(decision)
        if 码 == license_errors.KICKED:
            self._controller.pause("pause_license_kicked")
        elif 码 == license_errors.EXPIRED:
            self._controller.pause("pause_license_expired")
        else:
            self._controller.pause("pause_license_invalid")

    def stop_automation(self) -> None:
        """F9 / 停止按钮。回到未运行，**不退出窗口**。"""
        self._controller.stop()
        self._stop_heartbeat()
        if self._worker is not None:
            self._worker.request_stop()
        self._elapsed_running = False
        self._refresh_run_bar()

    def _start_worker(self) -> None:
        self._worker_error = None
        worker = AutomationWorker(self._controller)
        worker.failed.connect(self._on_worker_failed)
        self._worker = worker
        worker.start()

    def _on_worker_failed(self, message: str) -> None:
        """工作线程报错：状态回未运行，并把原因显示出来。

        不弹模态框：挂机时人可能不在电脑前，一个等着点确定的对话框会把后续所有日志
        都堵住。日志面板 + 底栏足够，而 `AutomationWorker` 已经把异常栈打进日志了。
        """
        self._controller.stop()
        self._elapsed_running = False
        self._worker_error = message
        self._select("log")
        self._refresh_run_bar()

    def _config_error(self) -> str | None:
        """当前配置能不能起飞。返回中文原因，或 `None` 表示可以。

        唯一的拦截条件是「配置读不出来」。**有未保存的改动不算错误**——工作线程读的是
        磁盘上那份，照样跑得起来；但那意味着界面上看到的和实际跑的不是一回事，所以
        另有一句提示（见 `_unsaved_note`），而不是拦着不让启动。
        """
        if self._doc is None:
            return "用户设置读不出来"
        return None

    def _unsaved_note(self) -> str:
        """有未保存改动时的提醒。

        工作线程通过 `load_runtime_config()` 读磁盘，拿不到界面里还没保存的改动。不说
        清这件事的话，人会以为刚调的参数已经生效了，然后对着「怎么没变化」查半天。
        """
        if self._doc is None:
            return ""
        if self._dirty_count():
            return "有未保存的修改：正在跑的是磁盘上那份"
        return ""

    def _refresh_run_bar(self) -> None:
        state = self._controller.state
        if self._elapsed_running and state is not RuntimeState.STOPPED:
            seconds = self._elapsed.elapsed() // 1000
            elapsed_text = "%02d:%02d:%02d" % (
                seconds // 3600,
                seconds % 3600 // 60,
                seconds % 60,
            )
        else:
            elapsed_text = ""

        self._run_bar.apply_state(
            state,
            pause_reason=self._controller.last_action,
            elapsed_text=elapsed_text,
            daily_text=self._daily_text(),
            role_text=self._role_text(),
            dry_run=self._dry_run_flag(),
            note=self._unsaved_note(),
            config_error=self._worker_error or self._config_error(),
        )
        文本, 能跑 = self._license_bar_text()
        self._run_bar.show_license(文本, ok=能跑)

    def _daily_text(self) -> str:
        """今日 N/M 局。读 `DailyProgress`——底栏只显示「本次运行 N 局」是不够的：
        每日上限是连输时唯一拦得住继续消耗票的东西，看不到今日累计等于看不到它。"""
        try:
            config = load_runtime_config()
            from wechat_helper.daily_progress import role_progress_path

            parts = []
            if config.play_as_captain:
                captain = DailyProgress(
                    role_progress_path(config.daily_progress_file, "队长"),
                    limit=config.captain_battle_limit,
                )
                parts.append(f"队长 {captain.describe()}")
            if config.play_as_member or config.accept_battle_invite:
                member = DailyProgress(
                    role_progress_path(config.daily_progress_file, "队员"),
                    limit=config.member_battle_limit,
                )
                parts.append(f"队员 {member.describe()}")
            # 主线／历史关卡：开着就显示；关了但今天打过的也留着。
            campaign = DailyProgress(
                role_progress_path(config.daily_progress_file, "主线"), limit=0
            )
            if config.campaign.enabled or campaign.completed:
                parts.append(f"主线 {campaign.completed}")
            return "今日 " + "　".join(parts) + " 局" if parts else ""
        except Exception:  # noqa: BLE001 - 这一栏是参考信息，读不出来不该影响别的
            return ""

    def _role_text(self) -> str:
        if self._doc is None:
            return ""
        coop = self._doc.data.get("合作模式", {})
        if coop.get("当队长") and coop.get("当队员"):
            return "队长（轮换未实现）"
        if coop.get("当队长"):
            return "队长"
        if coop.get("当队员"):
            return "队员"
        return ""

    def _dry_run_flag(self) -> bool:
        return bool(self._doc is not None and self._doc.data.get("演练模式", False))

    # ---------- 保存与撤销 ----------

    def _refresh_dirty(self) -> None:
        """刷新每一份保存行的未保存计数与按钮可用性。"""
        if self._doc is None:
            for bar in self._save_bars:
                bar["save"].setEnabled(False)
                bar["undo"].setEnabled(False)
                bar["dirty"].setText("")
            return
        # **跨三份文档算**：一份配置如今分散在用户设置与两份角色方案里，只盯着
        # 用户设置会出现「改了合成规则却显示已保存」，而那正是最要命的一种谎报。
        count = self._dirty_count()
        text = (
            f"有 {count} 处未保存的修改"
            if count
            else f"与磁盘上的 {self._user_path.name} 一致"
        )
        for bar in self._save_bars:
            bar["dirty"].setText(text)
            bar["save"].setEnabled(bool(count))
            bar["undo"].setEnabled(bool(count))

        # 每个角色的「保存方案」跟着**自己那份**脏不脏，与总计数无关：只改了基本页
        # 的时候两个「保存方案」都该是灰的，否则点下去写回一份没变过的内容，看起来
        # 像是做了什么、其实什么也没做。
        page = getattr(self, "_coop_page", None)
        if page is not None:
            dirty = set(self._dirty_roles())
            for role in ROLE_NAMES:
                page.role_section(role).set_save_preset_enabled(role in dirty)

    def _dirty_count(self) -> int:
        """未保存的修改处数，**含两个角色的方案**。"""
        if self._doc is None:
            return 0
        count = diff_count(self._doc.data, self._saved_snapshot)
        for role in ROLE_NAMES:
            count += diff_count(
                self._presets.get(role, {}), self._preset_saved.get(role, {})
            )
        return count

    def _dirty_roles(self) -> list[str]:
        return [
            role
            for role in ROLE_NAMES
            if diff_count(self._presets.get(role, {}), self._preset_saved.get(role, {}))
        ]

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

        # **先存方案再存用户设置。** 用户设置里那个「当前方案」名指向方案文件，
        # 反过来的顺序会短暂出现「配置指着一份还没写出来的方案」——中途崩溃就留下
        # 一个起不来的配置。先写被指的一方，任何时刻的磁盘状态都是自洽的。
        for role in self._dirty_roles():
            try:
                write_preset(
                    role,
                    self._presets[role],
                    self._preset_names[role],
                    root=self._preset_root,
                )
            except ConfigError as exc:
                QMessageBox.warning(self, f"{role}的方案存不进去", str(exc))
                return False
            except OSError as exc:
                QMessageBox.warning(self, "写不进磁盘", str(exc))
                return False
            self._preset_saved[role] = copy.deepcopy(self._presets[role])

        try:
            save_document(self._doc, preset_root=self._preset_root)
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
        """回到上次保存的状态。只动内存，不碰磁盘。**三份一起撤。**"""
        if self._doc is None:
            return
        self._doc.data.clear()
        self._doc.data.update(copy.deepcopy(self._saved_snapshot))
        for role in ROLE_NAMES:
            preset = self._presets.setdefault(role, {})
            preset.clear()
            preset.update(copy.deepcopy(self._preset_saved.get(role, {})))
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
        # 用户设置里那个「当前方案」可能也被改过，方案内容要跟着重读。
        self._load_role_presets()
        self._reload_pages()
        self._refresh_preset_boxes()
        self._refresh_dirty()

    def _reload_pages(self) -> None:
        # 漏掉一页的表现是：撤销修改之后 `doc.data` 已经回到旧值，而那一页的控件
        # 还显示着新值——界面与配置从此对不上，而且不会有任何提示。
        for attr in ("_basic_page", "_coop_page", "_daily_page", "_misc_page", "_arena_page",
                     "_campaign_page", "_pace_page"):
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
        # 状态灯是自绘的，拿不到 QSS，得把主题名单独告诉底栏。
        run_bar = getattr(self, "_run_bar", None)
        if run_bar is not None:
            run_bar.set_theme(theme)
            self._refresh_run_bar()
        self._repolish(self)

    def _repolish(self, widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()

    # ---------- 版本更新 ----------

    def _start_update_check(self) -> None:
        if self._update_checked or not updater.can_self_update():
            return
        self._update_checked = True
        from wechat_helper.license.client import LicenseClient
        from wechat_helper.paths import runtime_root

        self._updates = UpdateController(
            self, client=LicenseClient(license_gate.SERVER_URL),
            current_version=APP_VERSION, root=runtime_root(),
        )
        self._updates.found.connect(self._on_update_found)
        self._updates.progress.connect(self._on_update_progress)
        self._updates.downloaded.connect(self._on_update_downloaded)
        self._updates.start_check()

    def _on_update_found(self, info) -> None:
        from wechat_helper.paths import runtime_root

        self._update_info = info
        # 上次已经下好、还没重启的：直接显示成「重启生效」，别让人再下一遍。
        if updater.pending_update(runtime_root(), APP_VERSION) is not None:
            self._update_ready = True
            self._update_button.setText(f"新版本 {info.version} 已下载 · 点此重启更新")
        else:
            self._update_button.setText(f"有新版本 {info.version} · 一键下载")
        self._update_button.setToolTip(info.notes or "")
        self._update_button.setVisible(True)

    def _on_update_clicked(self) -> None:
        info = self._update_info
        if info is None:
            return
        if self._update_ready:
            self._restart_to_update()
            return
        if self._updates.busy:
            return
        notes = f"\n\n更新内容：\n{info.notes}" if info.notes else ""
        choice = QMessageBox.question(
            self, "下载新版本",
            f"发现新版本 {info.version}（当前 {APP_VERSION}），约 {info.size // 1048576} MB。"
            f"\n下载完成后重启即可生效，配置会合并——你调过的值保留，新版新增的参数自动补上，并另备份一份。{notes}"
            "\n\n现在下载吗？",
            QMessageBox.Yes | QMessageBox.No,
        )
        if choice != QMessageBox.Yes:
            return
        self._update_button.setEnabled(False)
        self._update_button.setText("下载中 0%")
        self._updates.start_download(info)

    def _on_update_progress(self, done: int, total: int) -> None:
        if total:
            self._update_button.setText(f"下载中 {done * 100 // total}%")

    def _on_update_downloaded(self, error: str) -> None:
        self._update_button.setEnabled(True)
        info = self._update_info
        if error:
            self._update_button.setText(f"有新版本 {info.version} · 重试下载")
            QMessageBox.warning(self, "下载失败", error)
            return
        self._update_ready = True
        self._update_button.setText(f"新版本 {info.version} 已下载 · 点此重启更新")
        choice = QMessageBox.question(
            self, "下载完成", "新版本已下载，重启后生效。现在重启吗？",
            QMessageBox.Yes | QMessageBox.No,
        )
        if choice == QMessageBox.Yes:
            self._restart_to_update()

    def _restart_to_update(self) -> None:
        from wechat_helper.paths import runtime_root

        if self._controller.state is not RuntimeState.STOPPED:
            QMessageBox.warning(self, "先停止脚本", "脚本还在运行，请先按 F9 停止，再重启更新。")
            return
        root = runtime_root()
        pending = updater.pending_update(root, APP_VERSION)
        if pending is None:
            QMessageBox.warning(self, "更新包不见了", "待安装的更新包找不到或校验不对，请重新下载。")
            self._update_ready = False
            self._update_button.setText(f"有新版本 {self._update_info.version} · 一键下载")
            return
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            script = updater.prepare_apply(root, pending, APP_VERSION)
        except Exception as exc:  # noqa: BLE001
            logger.exception("准备更新失败")
            QMessageBox.warning(self, "更新失败", f"{exc}\n当前版本不受影响，可以继续使用。")
            return
        finally:
            QApplication.restoreOverrideCursor()
        updater.launch(script)
        self._quit_from_tray()

    def showEvent(self, event) -> None:
        """窗口显示后注册全局热键。

        必须等到显示之后：`winId()` 在窗口真正创建之前拿不到有效句柄。注册失败**不**
        中断启动——热键没了三个按钮照样能点，如实提示比打不开好。
        """
        super().showEvent(event)
        # 打开软件先查一次（spec 6.1 的 `open`）。放在热键那段前面，
        # 免得注册失败提前 return 时把它整个跳过。
        self._check_license("open")
        self._start_update_check()
        if self._hotkeys_registered:
            return
        self._hotkeys_registered = True
        instance = QApplication.instance()
        if instance is not None:
            instance.installNativeEventFilter(self._hotkeys)
        ok_start, ok_stop = self._hotkeys.register(int(self.winId()))
        if not (ok_start and ok_stop):
            missing = " ".join(
                name for name, ok in (("F8", ok_start), ("F9", ok_stop)) if not ok
            )
            message = f"{missing} 注册失败（可能是命令行入口还在运行）"
            logger.warning("全局热键 %s", message)
            self._run_bar.show_hotkey_problem(message)

    def closeEvent(self, event) -> None:
        """关窗前把日志 handler 摘下来。

        留在 root logger 上而目标控件已经销毁的话，之后任何一条日志都会崩——而那时
        窗口已经不在了，异常只会打在终端上，看起来像是「关掉界面后程序莫名报错」。
        """
        if self._controller.state is not RuntimeState.STOPPED:
            choice = QMessageBox.question(
                self,
                "脚本正在运行",
                "自动化还在跑，是否停止并退出？",
                QMessageBox.Yes | QMessageBox.No,
            )
            if choice != QMessageBox.Yes:
                event.ignore()
                return
        self.stop_automation()
        if self._worker is not None:
            # 等线程收工再走。不等的话 Qt 会打出「QThread: Destroyed while thread is
            # still running」，而且那一帧的点击可能断在中间。
            self._worker.wait(3000)
        self._hotkeys.unregister()
        bridge = getattr(self, "_log_bridge", None)
        if bridge is not None:
            bridge.uninstall()
        super().closeEvent(event)

    @property
    def theme(self) -> str:
        return self._theme

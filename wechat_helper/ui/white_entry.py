"""本地独立观察器的启动菜单，和助手自动化流程隔离。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QSettings, QTimer
from PySide6.QtWidgets import QMenu, QMessageBox, QPushButton, QWidget

ENTRY = Path(os.environ.get(
    "WHITE_REA_HOME",
    Path(__file__).resolve().parents[4] / "REA" / "演练" / "蔚蓝星球-102",
)) / "white_host107.pyw"


BUNDLED = Path(sys.executable).resolve().parent / "_internal" / "white" / "白蛇推荐.exe"


LOCAL_TOOL = Path(__file__).resolve().parents[2] / "独立工具" / "白蛇推荐" / "白蛇推荐.exe"


def pythonw() -> str:
    local = Path(sys.executable).with_name("pythonw.exe")
    installed = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Python/Python311/pythonw.exe"
    for path in (local, installed):
        if path.is_absolute() and path.is_file():
            return str(path)
    return ""


def launch(parent: QWidget | None, channel: str) -> None:
    frozen = getattr(sys, "frozen", False)
    if frozen or (LOCAL_TOOL.is_file() and not os.environ.get("WHITE_REA_HOME")):
        companion = BUNDLED if frozen else LOCAL_TOOL
        if not companion.is_file():
            QMessageBox.warning(parent, "白蛇推荐", "缺少白蛇推荐组件，请完整解压发布包。")
            return
        ok, _ = QProcess.startDetached(str(companion), [channel], str(companion.parent))
        if not ok:
            QMessageBox.warning(parent, "白蛇推荐", "内置白蛇推荐启动失败，请检查解压目录。")
        return
    executable = pythonw()
    if not executable or not ENTRY.is_file():
        QMessageBox.warning(parent, "白蛇推荐", f"未找到 Python 3.11 或独立观察器。请检查\n{ENTRY}")
        return
    ok, _ = QProcess.startDetached(executable, [str(ENTRY), channel], str(ENTRY.parent))
    if not ok:
        QMessageBox.warning(parent, "白蛇推荐", "独立观察器启动失败，请检查本机 Python 环境。")


def make_white_button() -> QPushButton:
    button = QPushButton("白蛇推荐")
    button.setToolTip("可分别设置微信和应用宝的白蛇卡池与优先级。默认只读，开启锁定会临时修改游戏权重。")
    menu = QMenu(button)
    switch = menu.addAction("随助手启动白蛇推荐并自动跟随游戏")
    switch.setCheckable(True)
    switch.setChecked(settings().value("auto_follow", True, type=bool))
    button.monitor = WhiteMonitor(button, switch)
    menu.addSeparator()
    for label, channel in (("跟随微信小游戏", "wechat"), ("跟随应用宝小游戏", "androws"), ("离线技能图鉴", "book")):
        menu.addAction(label).triggered.connect(lambda checked=False, host=channel: launch(button, host))
    menu.addSeparator()
    for label, channel in (
        ("微信 · 卡池与优先级", "edit-wechat"),
        ("应用宝 · 卡池与优先级", "edit-androws"),
    ):
        menu.addAction(label).triggered.connect(lambda checked=False, host=channel: launch(button, host))
    button.setMenu(menu)
    return button


def settings() -> QSettings:
    return QSettings("WechatHelper", "WhiteRecommendation")


def classify(path: str) -> str | None:
    path = path.casefold().replace("/", "\\")
    if path.endswith(r"\tencent\xwechat\xplugin\plugins\radiumwmpf\wechatappex.exe"):
        return "wechat"
    if re.search(r"\\tencent\\androws\\wmpfruntime\\[\d.]+\\runtime\\wechatappex\.exe$", path):
        return "androws"
    return None


def companion_channel(title: str) -> str | None:
    match = re.fullmatch(r"白蛇推荐 · (微信|应用宝)(?: · v\d+\.\d+\.\d+)?", title)
    if not match:
        return None
    return "wechat" if match[1] == "微信" else "androws"


def scan_windows() -> tuple[dict[str, int], set[str]]:
    """只枚举游戏和推荐窗的窗口信息，不访问游戏数据。"""
    from wechat_helper.window import get_window_title, window_process_path

    games: dict[str, int] = {}
    opened: set[str] = set()
    user = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if not user.IsWindowVisible(hwnd):
            return True
        title = get_window_title(hwnd)
        companion = companion_channel(title)
        if companion:
            opened.add(companion)
        elif title == "永远的蔚蓝星球":
            channel = classify(window_process_path(hwnd))
            if channel:
                pid = wintypes.DWORD()
                user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value:
                    games[channel] = min(pid.value, games.get(channel, pid.value))
        return True

    user.EnumWindows(visit, 0)
    return games, opened


class WhiteMonitor(QObject):
    """每次游戏进程出现时触发一次，手动关窗后不打扰本局。"""

    def __init__(self, button, switch):
        super().__init__(button)
        self.button = button
        self.switch = switch
        self.first_poll = True
        self.seen: dict[str, int] = {}
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.poll)
        switch.toggled.connect(self.toggle)
        if switch.isChecked():
            self.timer.start()
            QTimer.singleShot(0, self, self.poll)

    def toggle(self, enabled: bool) -> None:
        prefs = settings()
        prefs.setValue("auto_follow", enabled)
        prefs.sync()
        self.seen.clear()
        self.first_poll = True
        if enabled:
            self.timer.start()
            self.poll()
        else:
            self.timer.stop()

    def poll(self) -> None:
        if not self.timer.isActive():
            return
        games, opened = scan_windows()
        first, self.first_poll = self.first_poll, False
        if first and not games and not opened:
            launch(self.button, "wechat")
        previous, self.seen = self.seen, games.copy()
        for channel, pid in games.items():
            if channel not in opened and previous.get(channel) != pid:
                launch(self.button, channel)

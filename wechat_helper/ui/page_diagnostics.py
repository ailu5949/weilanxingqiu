# -*- coding: utf-8 -*-
"""诊断页：把 `--check` 的结论和「认不出的现场帧」摆在同一页。

**为什么值得单独一页：** 这些信息本来只在终端里（`python -m wechat_helper --check`），
而界面化之后终端就没了。更要紧的是那批现场帧——程序认不出页面时会把当帧存进
`cache/未识别页面/`，那是排查识别问题唯一的一手材料，但至今只能自己去翻文件夹。

**检查跑在后台线程里。** `preflight_check()` 要建星级识别器、跑整条主循环装配，实测
约 1.5 秒；放在界面线程里会让点开这一页时窗口僵住，而僵住和「卡死了」看起来一模一样。
"""
from __future__ import annotations

from pathlib import Path
import logging

from wechat_helper.paths import runtime_root

from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger(__name__)

#: 报告里角色的固定次序。与 `config.ROLE_NAMES` 一致。
_ROLE_ORDER = ("队长", "队员")

#: 现场帧目录，与 `runner.py` 里 `unknown_capture_dir` 的算法一致。
#: 可写数据（`cache/` 那些现场帧）的根。**不是素材根**——冻结后两者分家：
#: 素材在包内，而这些是运行时产物，跟着 exe 走。见 `wechat_helper.paths`。
_PROJECT_ROOT = runtime_root()

#: 预览图的最大边长。原图是整窗截图（约 598x1116），按这个高度缩放后仍看得清页面轮廓。
_PREVIEW_HEIGHT = 420

#: 长清单每行放几个。
#:
#: 自己折行而不是靠 QLabel 的 wordWrap：这一页在 `setWidgetResizable(True)` 的滚动区
#: 里，body 被压到视口高度，wordWrap 标签算不出该有的高度，结果是**不换行直接裁掉**
#: （实测 14 个名字的那行断在「乾坤万身 哪」）。写死换行符后 sizeHint 就是准的。
#: 顺带也解决可读性：14 个名字挤一行本来就没法看。
_ITEMS_PER_LINE = 5


def _wrap_items(items, per_line: int = _ITEMS_PER_LINE) -> str:
    """把一串名字折成多行，每行 `per_line` 个，用「、」连接。"""
    items = list(items)
    lines = [
        "、".join(items[start : start + per_line])
        for start in range(0, len(items), per_line)
    ]
    return "\n".join(lines)


class _CheckWorker(QThread):
    """在后台跑一次起飞前检查。"""

    finished_ok = Signal(dict)
    failed = Signal(str)

    def run(self) -> None:  # noqa: D401
        try:
            from wechat_helper.app import preflight_check

            self.finished_ok.emit(preflight_check())
        except Exception as exc:  # noqa: BLE001 - 检查本身失败也要显示出来
            logger.exception("起飞前检查失败")
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class DiagnosticsPage(QWidget):
    """诊断页。首次显示时自动跑一次检查，之后靠「重新检查」按钮。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._worker: _CheckWorker | None = None
        self._checked_once = False
        self._frames: list[Path] = []
        self._build()

    # ---------- 装配 ----------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(8)

        bar = QHBoxLayout()
        self._recheck = QPushButton("重新检查")
        self._recheck.clicked.connect(self.run_check)
        bar.addWidget(self._recheck)
        self._status = QLabel("还没检查")
        self._status.setProperty("role", "dim")
        bar.addWidget(self._status)
        bar.addStretch(1)
        outer.addLayout(bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self._body = QVBoxLayout(body)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(6)
        scroll.setWidget(body)
        outer.addWidget(scroll, stretch=1)

        self._report_box = QVBoxLayout()
        self._report_box.setSpacing(4)
        self._body.addLayout(self._report_box)

        self._body.addWidget(self._separator())
        self._body.addLayout(self._build_frames_block())
        self._body.addStretch(1)

    def _separator(self) -> QWidget:
        line = QFrame()
        line.setProperty("role", "sep")
        line.setFixedHeight(1)
        return line

    def _build_frames_block(self) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(4)

        head = QHBoxLayout()
        title = QLabel("认不出的现场帧")
        title.setProperty("role", "group")
        head.addWidget(title)
        self._frame_summary = QLabel("")
        self._frame_summary.setProperty("role", "dim")
        head.addWidget(self._frame_summary)
        head.addStretch(1)

        self._frame_picker = QComboBox()
        self._frame_picker.setMinimumWidth(240)
        self._frame_picker.currentIndexChanged.connect(self._show_frame)
        head.addWidget(self._frame_picker)

        open_dir = QPushButton("打开目录")
        open_dir.clicked.connect(self._open_frames_dir)
        head.addWidget(open_dir)

        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.reload_frames)
        head.addWidget(refresh)
        box.addLayout(head)

        note = QLabel(
            "程序认不出页面时会把当帧存到这里，是排查识别问题唯一的一手材料。"
            "文件名是「时间_状态」。"
        )
        note.setProperty("role", "dim")
        note.setWordWrap(True)
        box.addWidget(note)

        self._frame_view = QLabel("（还没有现场帧）")
        self._frame_view.setProperty("role", "dim")
        self._frame_view.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self._frame_view.setMinimumHeight(_PREVIEW_HEIGHT)
        box.addWidget(self._frame_view)
        return box

    # ---------- 检查 ----------

    def showEvent(self, event) -> None:
        """首次显示时自动跑一次。之后不自动重跑——检查要一秒多，每次切页都跑很烦。"""
        super().showEvent(event)
        if not self._checked_once:
            self._checked_once = True
            self.run_check()
            self.reload_frames()

    def run_check(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._status.setText("正在检查……（要跑一遍真实装配，约一两秒）")
        self._recheck.setEnabled(False)
        worker = _CheckWorker()
        worker.finished_ok.connect(self._render_report)
        worker.failed.connect(self._render_failure)
        worker.finished.connect(lambda: self._recheck.setEnabled(True))
        self._worker = worker
        worker.start()

    def _clear_report(self) -> None:
        while self._report_box.count():
            item = self._report_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _line(self, text: str, role: str = "") -> None:
        label = QLabel(text)
        if role:
            label.setProperty("role", role)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._report_box.addWidget(label)

    def _by_role(self, per_role: dict) -> list[tuple[str, tuple]]:
        """把「每个角色一份」的清单整理成要显示的若干组，跳过空的。

        两个角色的清单**完全相同时合并成一组**（出厂配置就是这样：两个角色的优先级内容
        一致）。合并不只是省地方——两份文件本来就可能分歧，合着显示的时候一旦分开列出
        来，那本身就是个值得注意的信号；各列各的反而让「相同」和「不同」长得一样。

        角色次序固定按「队长、队员」，不跟字典的插入顺序走。
        """
        values = {role: tuple(per_role.get(role, ())) for role in _ROLE_ORDER}
        non_empty = [(role, items) for role, items in values.items() if items]
        if len(non_empty) == len(_ROLE_ORDER) and len({items for _r, items in non_empty}) == 1:
            return [("队长与队员（两份配置相同）", non_empty[0][1])]
        return non_empty

    def _render_failure(self, message: str) -> None:
        self._clear_report()
        self._status.setText("检查没跑完")
        self._line(f"起飞前检查失败：{message}", "error")
        self._line(
            "这本身就是个结论：装配失败的话程序也起不来。日志页里有完整异常栈。", "dim"
        )

    def _render_report(self, report: dict) -> None:
        self._clear_report()
        self._status.setText("检查完成")

        self._line("主循环装配", "group")
        if report.get("runner_ok"):
            self._line("通过——识别、决策、执行三层都能加载")
        else:
            self._line(f"失败：{report.get('runner_error', '')}", "error")
            self._line("装配不过的话程序根本起不来，这是最该先修的一条。", "dim")

        self._line("", "dim")
        self._line("素材覆盖", "group")
        covered = report.get("star_class_covered", 0)
        total = report.get("star_class_total", 0)
        synthetic = report.get("star_class_synthetic", [])
        text = f"星级模板：{report.get('star_template_count', 0)} 条真实取材，覆盖 {covered}/{total} 类"
        if synthetic:
            text += f"（其中 {'、'.join(synthetic)} 由手工精灵图合成）"
        self._line(text)

        from wechat_helper.skill_catalog import scan_card_templates

        self._line(f"技能卡片模板：{len(scan_card_templates())} 个")

        self._line("", "dim")
        self._line("技能优先级的两个缺口", "group")
        missing_any = False
        for who, missing in self._by_role(report.get("技能缺卡片模板", {})):
            missing_any = True
            self._line(f"{who}：{len(missing)} 条没有卡片模板、永远选不上", "error")
            self._line(_wrap_items(missing), "error")
        # 打了必抢标记却没有模板：糟一档——它永远认不出来，于是**每局白烧一次
        # 刷新**去找它。混进上面那批「永远选不上」里就没人看得见这个区别了。
        for who, missing in self._by_role(report.get("必抢技能缺卡片模板", {})):
            missing_any = True
            self._line(
                f"{who}：{len(missing)} 条标了必抢却没有卡片模板，每局白烧一次刷新",
                "error",
            )
            self._line(_wrap_items(missing), "error")
        for who, unused in self._by_role(report.get("有模板未进优先级", {})):
            missing_any = True
            self._line(
                f"{who}：{len(unused)} 个技能认得出、但没进优先级表，因而不会被主动选"
            )
            self._line(_wrap_items(unused))
        if not missing_any:
            self._line("两边都对得上：表里每条都有模板，库里每个模板也都用上了。")
        else:
            # 拆成两句而不是一长串：这一页的标签在 setWidgetResizable 的滚动区里
            # 不会自动换行（见 `_wrap_items` 的说明），超过约 60 字就会被裁掉。
            self._line(
                "标红那类要补图：技能/提取卡片/英雄名/ 下放 技能名_英雄名.png", "dim"
            )
            self._line(
                "另一类不需要任何素材，在「合作模式 → 技能优先级」页加进去即可。", "dim"
            )

        layer_gaps = {
            role: layers
            for role, layers in report.get("难度层缺字模", {}).items()
            if layers
        }
        if layer_gaps:
            self._line("", "dim")
            self._line("难度层", "group")
            for who, layers in self._by_role(layer_gaps):
                self._line(
                    f"{who} 配了没有字模的层：{_wrap_items(layers)}"
                    "　← 招募频道里认不出，配了也永远勾不上",
                    "error",
                )

        mine = report.get("矿鼠之家")
        if mine is not None:
            self._line("", "dim")
            self._line("日常任务·矿鼠之家", "group")
            if not mine.get("整节启用"):
                self._line("整节关闭", "mono")
            else:
                from wechat_helper.app import describe_mine_task

                self._line(describe_mine_task(mine), "mono")
            # 这里原先写着「兑换黄金罗盘属于第二期、还没实现」——**早就实现了**，
            # 而诊断页说的假话比不说更贵：人会照着它去别处找原因。
            self._line(
                "兑换黄金罗盘一次只买一个；钻石数或价格任一读不出就一个都不买", "dim"
            )

        claims = report.get("竞技场与挂机奖励")
        if claims is not None:
            from wechat_helper.app import describe_claims

            self._line("", "dim")
            self._line("日常任务·竞技场与挂机奖励", "group")
            self._line(describe_claims(claims), "mono")
            self._line(
                "上一次领的时刻只记在内存里，重启会多领一次（最多白点两下）", "dim"
            )

        self._line("", "dim")
        self._line("识别相关的系统参数（config/runtime.json，界面不改）", "group")
        size = report.get("client_size", ("?", "?"))
        self._line(
            f"客户区尺寸 {size[0]}x{size[1]}　← 实机首帧会自检，不符会告警", "mono"
        )
        self._line(f"组队路线 {report.get('team_mode', '')}", "mono")
        self._line(f"今日局数 {report.get('daily_progress', '')}", "mono")
        if "verbose_log" in report:
            # 日志少了一大半是个**看得见的变化**，不说的话人会以为程序出了问题。
            self._line(
                "详细日志 开　← 页面状态、动作意图、每一帧的合成决策都记"
                if report["verbose_log"]
                else "详细日志 关　← 只留结果；查问题时到「基本」页打开它",
                "mono",
            )
        if "role_rotation_pending" in report:
            self._line(report["role_rotation_pending"], "error")

    # ---------- 现场帧 ----------

    def _frames_dir(self) -> Path:
        try:
            from wechat_helper.config import load_runtime_config

            return Path(load_runtime_config().cache_dir) / "未识别页面"
        except Exception:  # noqa: BLE001 - 配置坏掉时退回默认位置，不影响这一页
            return _PROJECT_ROOT / "cache" / "未识别页面"

    def reload_frames(self) -> None:
        directory = self._frames_dir()
        if not directory.is_absolute():
            directory = _PROJECT_ROOT / directory
        # 新的在前：排查看的永远是最近那次。
        self._frames = sorted(
            directory.glob("*.png"), key=lambda p: p.name, reverse=True
        )
        self._frame_picker.blockSignals(True)
        self._frame_picker.clear()
        self._frame_picker.addItems([path.name for path in self._frames])
        self._frame_picker.blockSignals(False)
        self._frame_summary.setText(f"{len(self._frames)} 张　{directory}")
        if self._frames:
            self._frame_picker.setCurrentIndex(0)
            self._show_frame(0)
        else:
            self._frame_view.setPixmap(QPixmap())
            self._frame_view.setText("（还没有现场帧——说明至今没遇到认不出的页面）")

    def _show_frame(self, index: int) -> None:
        if not (0 <= index < len(self._frames)):
            return
        path = self._frames[index]
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            self._frame_view.setPixmap(QPixmap())
            self._frame_view.setText(f"读不出这张图：{path}")
            return
        self._frame_view.setText("")
        self._frame_view.setPixmap(
            pixmap.scaled(
                QSize(pixmap.width(), _PREVIEW_HEIGHT),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        )

    def _open_frames_dir(self) -> None:
        directory = self._frames_dir()
        if not directory.is_absolute():
            directory = _PROJECT_ROOT / directory
        directory.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

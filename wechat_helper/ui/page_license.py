# -*- coding: utf-8 -*-
"""授权页：级别、到期日、机器码、输入卡密激活。

**页面不含任何授权判断**，与 `ui/` 其余各页同一条纪律：状态由
`license.state.decide` 算好，这里只负责把它画出来。失效时**原样显示状态机给的
那句话**——界面再编一句，就会出现两种说法，而使用者截图来问的时候你分不清他
看到的是哪一句。

**机器码要能一键复制**：指纹三项全变时（换主板 + 重装 + 换盘）客服要靠它手工
绑定，而让人用鼠标去选一串十六进制是不现实的。

## 时钟要能注入

「还剩几天」得有个「现在」。写死 `datetime.now()` 的话，任何一条断言这个数的
测试都只在某一天绿——次日变红，而排查会从最近的提交找起，那里什么都没有。
"""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from license_protocol.timeutil import parse_aware
from wechat_helper.license.state import LicenseStatus

#: 源码模式（没有门）时显示的那句话。**不能显示「未激活」**：那会让开发者
#: 以为得先弄一张卡密才能跑，而实际上源码模式压根不查。
源码模式提示 = "源码模式，不校验授权"

#: 「立即续费」打开的店铺页（使用者 2026-10-04 给的）。交给系统默认浏览器打开——
#: 程序自己不联网，「只有授权模块能 import 网络栈」那条照旧成立。
续费网址 = (
    "https://item.taobao.com/item.htm?id=1083334389729"
    "&mi_id=0000NcC_1CY2s9ur2K7FryJXV-v3NOKaJCQHStOpSz24OUY"
    "&spm=a21xtw.29178619.0.0&xxc=shop&skuId=6301052715520"
)


def _系统浏览器打开(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


def 可以启动(decision) -> bool:
    """F8 门控。`None` = 源码模式，恒放行。

    与 `gate.enabled()` 同一条纪律：开发时不该被授权拦住，否则全套手工验证
    都得先激活一次。
    """
    if decision is None:
        return True
    return decision.can_run


def _剩余天数(到期: dt.datetime, now: dt.datetime) -> int:
    """还剩几天，**向上取整、不小于 0**。

    **向下取整会让每一个刚买卡的人都觉得被少给了一天。** 30 天卡在激活那一刻
    还剩 29.9999 天，`.days` 截断成 29——而买家刚付完钱，第一眼看到的就是
    「月卡 · 还剩 29 天」。这不是小数点问题，是每一单都会发生的信任问题。
    （2026-09-04 端到端追一遍才看出来：单元测试用的是整 12 天，向上向下取整
    得数一样，**那一维恰好从没变过**。）

    向上取整的代价是最后那半天显示成「还剩 1 天」——只在一张卡的最后一天发生
    一次，而旁边就写着准确的到期日期。两个方向的误差不对称，选这一边。
    """
    余 = 到期 - now
    if 余 <= dt.timedelta(0):
        return 0
    return -(-余 // dt.timedelta(days=1))      # 向上取整


class LicensePage(QWidget):
    """授权页。`gate` 为 `None` 表示源码模式。"""

    #: 每次 `apply()` 都发一次，底栏靠它跟着更新。
    授权变化 = Signal(object)

    def __init__(
        self, gate, *, fingerprint_text: str = "", clock=None, open_url=None, parent=None
    ) -> None:
        super().__init__(parent)
        self._gate = gate
        #: 打开网页的函数，测试里换成记录用的假函数，免得跑测试时真弹浏览器。
        self._open_url = open_url or _系统浏览器打开
        self._机器码 = fingerprint_text
        self._clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
        self._决定 = None
        self._build()
        self._刷新()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # 到期日那一行：左边是「级别 · 到期 … （还剩 N 天）」，紧跟着「立即续费」。
        摘要行 = QHBoxLayout()
        self._摘要 = QLabel("")
        self._摘要.setWordWrap(True)
        摘要行.addWidget(self._摘要, stretch=1)
        self._续费按钮 = QPushButton("立即续费")
        self._续费按钮.setProperty("role", "primary")
        self._续费按钮.clicked.connect(self._点续费)
        # 打包版里一直显示（有效、宽限、到期、没激活都在）；源码模式没有授权这回事。
        self._续费按钮.setVisible(self._gate is not None)
        摘要行.addWidget(self._续费按钮)
        layout.addLayout(摘要行)

        一行 = QHBoxLayout()
        一行.addWidget(QLabel("激活码"))
        self._输入框 = QLineEdit()
        self._输入框.setPlaceholderText("XLZS-XXXX-XXXX-XXXX")
        # 回车等于点激活：输入卡密之后最自然的动作就是按回车。
        self._输入框.returnPressed.connect(self._点激活)
        一行.addWidget(self._输入框, stretch=1)
        self._激活按钮 = QPushButton("激活")
        self._激活按钮.setProperty("role", "primary")
        self._激活按钮.clicked.connect(self._点激活)
        一行.addWidget(self._激活按钮)
        layout.addLayout(一行)

        机器码行 = QHBoxLayout()
        机器码行.addWidget(QLabel("本机机器码"))
        码 = QLabel(self._机器码 or "取不到")
        码.setProperty("role", "mono")
        机器码行.addWidget(码, stretch=1)
        复制 = QPushButton("复制")
        复制.clicked.connect(self._复制机器码)
        复制.setEnabled(bool(self._机器码))
        机器码行.addWidget(复制)
        layout.addLayout(机器码行)

        说明 = QLabel(
            "换电脑时直接在新机器上输入同一张卡密即可，旧机器会自动解绑并扣 1 天。\n"
            "指纹全部变了（换主板 + 重装 + 换硬盘）而卡还没到期时，把上面这串机器码"
            "发给提供激活码的人手工处理。"
        )
        说明.setProperty("role", "dim")
        说明.setWordWrap(True)
        layout.addWidget(说明)
        layout.addStretch(1)

    # ---------- 呈现 ----------

    def 摘要文本(self) -> str:
        return self._摘要.text()

    def 摘要标签(self) -> QLabel:
        return self._摘要

    def 续费按钮(self) -> QPushButton:
        return self._续费按钮

    def apply(self, decision) -> None:
        """把状态机算出来的结论画上去，并通知底栏。"""
        self._决定 = decision
        self._刷新()
        self.授权变化.emit(decision)

    def _刷新(self) -> None:
        if self._gate is None:
            self._摘要.setText(源码模式提示)
            self._摘要.setProperty("role", "dim")
            self._激活按钮.setEnabled(False)
            self._输入框.setEnabled(False)
            self._repolish()
            return

        self._激活按钮.setEnabled(True)
        self._输入框.setEnabled(True)
        d = self._决定
        if d is None:
            self._摘要.setText("正在查询授权…")
            self._摘要.setProperty("role", "dim")
        elif d.status in (LicenseStatus.有效, LicenseStatus.宽限中) and d.payload:
            self._摘要.setText(self._有效摘要(d))
            self._摘要.setProperty("role", "" if d.status is LicenseStatus.有效 else "tagInfo")
        else:
            # 失效／未激活：**原样显示状态机那句话**，界面不另写一句。
            self._摘要.setText(d.reason)
            self._摘要.setProperty(
                "role", "error" if d.status is LicenseStatus.失效 else "dim"
            )
        self._repolish()

    def _有效摘要(self, d) -> str:
        级别 = d.payload.get("tier") or "授权"
        到期 = parse_aware(d.payload.get("expires_at"))
        if 到期 is None:
            # 载荷读不出来时**不编一个日期**，只说状态——编出来的那个会被当真。
            return f"{级别} · 到期日读不出来，请重新激活"
        # 按**本机时区**显示：使用者关心的是自己日历上的哪一天。
        本地 = 到期.astimezone()
        一句 = f"{级别} · 到期 {本地:%Y-%m-%d}（还剩 {_剩余天数(到期, self._clock())} 天）"
        if d.status is LicenseStatus.宽限中:
            return f"{一句}　·　{d.reason}"
        return 一句

    def _repolish(self) -> None:
        self._摘要.style().unpolish(self._摘要)
        self._摘要.style().polish(self._摘要)

    # ---------- 动作 ----------

    def _点激活(self) -> None:
        if self._gate is None:
            return
        码 = self._输入框.text().strip().upper()
        if not 码:
            return
        self.apply(self._gate.activate(码))

    def _点续费(self) -> None:
        self._open_url(续费网址)

    def _复制机器码(self) -> None:
        剪贴板 = QApplication.clipboard()
        if 剪贴板 is not None:
            剪贴板.setText(self._机器码)

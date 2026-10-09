# -*- coding: utf-8 -*-
"""界面上的「有新版本 → 一键下载 → 重启生效」。业务在 `wechat_helper.updater`，这里只管线程与信号。

网络请求与下载都放后台线程，界面线程只收信号——下载一百多兆，卡在界面线程里窗口就「未响应」。
"""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Signal

from wechat_helper import updater

logger = logging.getLogger(__name__)


class UpdateController(QObject):
    found = Signal(object)  # ReleaseInfo
    progress = Signal(int, int)  # 已下、总共（字节）
    downloaded = Signal(str)  # 空串 = 成功；否则是中文原因

    def __init__(self, parent, *, client, current_version: str, root) -> None:
        super().__init__(parent)
        self._client = client
        self._current = current_version
        self._root = root
        self._busy = False

    @property
    def busy(self) -> bool:
        return self._busy

    def start_check(self) -> None:
        threading.Thread(target=self._check, daemon=True, name="检查更新").start()

    def _check(self) -> None:
        info = updater.fetch_latest(self._client, self._current)
        if info is not None:
            self.found.emit(info)

    def start_download(self, info) -> None:
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._download, args=(info,), daemon=True, name="下载更新").start()

    def _download(self, info) -> None:
        message = ""
        try:
            updater.download(
                info, self._root, progress=lambda done, total: self.progress.emit(done, total)
            )
        except updater.UpdateError as exc:
            message = str(exc)
        except Exception as exc:  # noqa: BLE001
            logger.exception("下载更新时出错")
            message = f"下载出错：{exc}"
        finally:
            self._busy = False
        self.downloaded.emit(message)

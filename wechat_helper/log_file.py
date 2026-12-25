# -*- coding: utf-8 -*-
"""运行日志同时存成文件：`运行日志/年-月-日.log`。

窗口里的日志关掉就没了，而「为什么没合成」这类问题只能事后翻。文件里的内容与窗口
一致（同样受「详细日志」开关控制），按天分文件，只留最近 `KEEP_DAYS` 天。

**写日志绝不能影响程序**：目录建不出来、磁盘写不进去都只是没有日志文件。
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from wechat_helper.paths import runtime_root
from wechat_helper.version import __version__

LOG_DIR_NAME = "运行日志"
KEEP_DAYS = 14
#: 只清自己按天生成的文件，目录里别的东西不碰。
_DAILY_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})\.log$")
_FORMAT = "%(asctime)s %(levelname)s %(message)s"


def _prune(folder: Path, today: date) -> None:
    oldest = today - timedelta(days=KEEP_DAYS - 1)
    for path in folder.glob("*.log"):
        match = _DAILY_NAME.match(path.name)
        if match is None:
            continue
        try:
            if date.fromisoformat(match.group(1)) < oldest:
                path.unlink()
        except (ValueError, OSError):
            continue


class DailyFileHandler(logging.FileHandler):
    """按记录发生的日期写文件，跨天自动换一个。"""

    def __init__(self, folder: Path, day: date) -> None:
        self._folder = folder
        self._day = day
        super().__init__(folder / f"{day.isoformat()}.log", encoding="utf-8")
        self.setFormatter(logging.Formatter(_FORMAT))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            day = datetime.fromtimestamp(record.created).date()
            if day != self._day:
                if self.stream is not None:
                    self.stream.close()
                    self.stream = None  # 下一次写入时按新文件名打开
                self._day = day
                self.baseFilename = str((self._folder / f"{day.isoformat()}.log").resolve())
                _prune(self._folder, day)
            super().emit(record)
        except Exception:  # noqa: BLE001 - 日志通道自己绝不能把程序搞崩
            self.handleError(record)


def _installed(logger: logging.Logger) -> DailyFileHandler | None:
    return next((h for h in logger.handlers if isinstance(h, DailyFileHandler)), None)


def install(
    root: Path | None = None,
    *,
    logger: logging.Logger | None = None,
    today: Callable[[], date] = date.today,
) -> DailyFileHandler | None:
    """挂到 root logger 上；装过就返回原来那个，装不上返回 ``None``。"""
    target = logger or logging.getLogger()
    existing = _installed(target)
    if existing is not None:
        return existing
    folder = Path(root or runtime_root()) / LOG_DIR_NAME
    try:
        folder.mkdir(parents=True, exist_ok=True)
        day = today()
        _prune(folder, day)
        handler = DailyFileHandler(folder, day)
    except OSError as exc:
        target.warning("运行日志写不进文件（不影响使用）：%s", exc)
        return None
    target.addHandler(handler)
    # 代码改过之后要重启才生效：这一行能看出当时跑的是哪一版、什么时候启动的。
    target.info("===== 助手启动：版本 %s，运行日志同时保存在 %s =====", __version__, folder)
    return handler


def uninstall(logger: logging.Logger | None = None) -> None:
    target = logger or logging.getLogger()
    handler = _installed(target)
    if handler is not None:
        target.removeHandler(handler)
        handler.close()

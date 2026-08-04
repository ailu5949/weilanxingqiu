# -*- coding: utf-8 -*-
"""每日局数计数：打满设定的局数就停手，跨天自动清零。

**进度刻意不写回 `config/runtime.json`。** 那份文件里有「说明」注释块和使用者
手工维护的配置，程序反复重写它有三重风险：

- 写入中途崩溃会毁掉**整份**配置，而里面还有窗口标题、区域坐标这些让程序能跑
  起来的东西——为了一个计数器赌上全部配置不划算；
- 使用者正在编辑配置时程序写入，两边互相覆盖；
- 每局一次的重写会不断改动一个本该稳定的文件（也会让 git 一直有改动）。

因此**上限留在配置里（人写、程序只读），进度单独存一个只有程序写的小文件**。
文件内容仍是可读的 UTF-8 JSON，随时能打开看：``{"日期": "2026-07-29", "已完成": 3}``。
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable
import json
import logging

logger = logging.getLogger(__name__)

#: 进度文件里的两个字段名，用中文与其余配置保持一致。
_FIELD_DATE = "日期"
_FIELD_COMPLETED = "已完成"


def _today() -> str:
    """今天的日期（``YYYY-MM-DD``）。抽成函数是为了让测试能注入固定日期。"""
    return date.today().isoformat()


class DailyProgress:
    """当天已完成的局数，以及是否已达上限。

    `limit` 为 0 表示不限制，与其余配置里「0 = 这条规则不生效」保持一致。
    """

    def __init__(
        self,
        path: str | Path,
        *,
        limit: int,
        today: Callable[[], str] = _today,
        create_parents: bool = True,
        label: str = "每日局数",
    ) -> None:
        #: 这个计数器数的是什么，只进日志。
        #:
        #: 加它是因为本类被复用来数**当日兑换的黄金罗盘个数**了——同一套「另存
        #: 文件、跨天清零、坏掉就当新的一天」的语义，但日志里还说「每日局数文件
        #: 读不出来」的话，排查会被引到完全无关的地方。
        self._label = label
        self._path = Path(path)
        self._limit = limit
        self._today = today
        self._create_parents = create_parents
        self._date = today()
        self._completed = self._load()

    def _load(self) -> int:
        """读取进度；文件不存在、坏掉或不是今天的，一律从 0 开始。

        坏掉的状态文件**不能让整个程序起不来**——它只是个计数器，最坏的后果是
        今天多打几局，而抛异常的后果是根本跑不起来。
        """
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return 0
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("%s文件读不出来（%s），按今天从 0 开始：%s", self._label, exc, self._path)
            return 0

        if not isinstance(data, dict) or data.get(_FIELD_DATE) != self._date:
            return 0  # 不是今天的记录 → 新的一天，清零
        completed = data.get(_FIELD_COMPLETED)
        if not isinstance(completed, int) or isinstance(completed, bool) or completed < 0:
            return 0
        return completed

    def _save(self) -> None:
        """写回进度。**写不进去也不中断自动化**——记不下来总比停机好。"""
        try:
            if self._create_parents:
                self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps(
                    {_FIELD_DATE: self._date, _FIELD_COMPLETED: self._completed},
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("每日局数写不进去（%s），本次计数只留在内存里：%s", exc, self._path)

    @property
    def completed(self) -> int:
        """今天已完成的局数。"""
        return self._completed

    @property
    def limit(self) -> int:
        """今天最多打几局；0 表示不限制。"""
        return self._limit

    @property
    def reached_limit(self) -> bool:
        """是否已达上限。`limit` 为 0 时恒为假。"""
        return bool(self._limit) and self._completed >= self._limit

    def record_completed(self) -> None:
        """记一局完成。跨天时先清零再计数，长时间挂机也能正确跨过零点。"""
        today = self._today()
        if today != self._date:
            self._date = today
            self._completed = 0
        self._completed += 1
        self._save()

    def describe(self) -> str:
        """供日志与起飞前检查显示，例如 ``3/20``。"""
        if not self._limit:
            return f"{self._completed}（不限制）"
        return f"{self._completed}/{self._limit}"

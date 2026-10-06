# -*- coding: utf-8 -*-
"""本地授权缓存 + 时钟回拨检测。

**缓存放在 `config/授权.json`（`gate.py` 里就是这么接的）**，所以升级时「把旧的
`config/` 复制进新文件夹」会把它一起带过去，**不用重新激活**。没复制也无所谓——
权威在服务器：重新输同一个码，服务器认出是同一台机器，不扣天数、到期日不变
（到期日在首次激活那一刻就定死了，与客户端版本无关）。

这一段原先写的是「缓存放 exe 旁边，不在 `config/` 里」，**与代码不符**
（2026-10-06 核对时发现）。实际行为对升级有利，所以改的是注释而不是位置：挪位置
会让已经激活的用户丢掉缓存。缓存里没有任何机器无关的东西——换了机器，服务器
那边 `/api/check` 会因为 machine_id 对不上而判 KICKED，复制过去也用不了。

**坏文件一律当成「没有缓存」，绝不抛。** 写到一半断电、杀软隔离一半、使用者
好奇编辑过——都会得到坏文件；抛异常会让程序连激活页都打不开，那时使用者连
「重新激活」这条路都走不了。

## 时刻一律走 `license_protocol.timeutil.parse_aware`，不直接 `fromisoformat`

这个文件**唯一会被改的场合就是有人想绕过回拨检测**，所以「坏水位」不是罕见
情况，是预期情况；`fromisoformat` 的三种翻车方式见那个模块的说明。

读不出来时一律当成「没有水位」。**方向是有意选的**：判成回拨会让人永远激活
不了，而放过一次的代价只是这台机器多得一轮宽限，何况缓存文件本来就能整个
删掉（spec 8.4 明说这只是抬高门槛）。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path

from license_protocol.timeutil import parse_aware as _读时刻

logger = logging.getLogger(__name__)

#: 比这更小的倒退不算回拨。NTP 校时经常往回拨几秒，按秒判会天天误报。
时钟容差 = dt.timedelta(minutes=5)


class LicenseStore:
    """授权缓存文件的读写。"""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)

    def load(self) -> dict | None:
        """读缓存；没有、坏了、缺字段一律返回 ``None``。"""
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except Exception:  # noqa: BLE001 - 见模块说明
            logger.warning("授权缓存读不出来，当作未激活处理：%s", self._path)
            return None
        if not isinstance(data, dict) or not data.get("payload") or not data.get("sig"):
            return None
        if not isinstance(data["payload"], dict) or not data["payload"].get("code"):
            return None
        return data

    def save(self, payload: dict, sig: str, now: dt.datetime) -> None:
        """写缓存，并把「见过的最晚时刻」往上抬。

        **只升不降**：允许它变小的话，先把系统时间调早、再触发一次保存，
        水位就被拉低了，回拨检测形同虚设。

        旧水位读不出来时**从这一刻重新起算**，而不是保留一个读不懂的值——
        与其带着一个不知道是什么的数，不如承认参照丢了。
        """
        旧 = self.load()
        上次 = _读时刻((旧 or {}).get("high_water"))
        水位 = max(now, 上次) if 上次 else now
        内容 = {
            "payload": payload,
            "sig": sig,
            "saved_at": now.isoformat(),
            "high_water": 水位.isoformat(),
        }
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(内容, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._path)
        except Exception:  # noqa: BLE001
            logger.warning("授权缓存写不进去（不影响本次运行）：%s", self._path)

    def clear(self) -> None:
        self._path.unlink(missing_ok=True)

    def clock_rolled_back(self, now: dt.datetime) -> bool:
        """本机时钟比「见过的最晚时刻」还早吗。

        没有缓存、或水位读不出来时返回假——第一次运行没有任何参照，
        判成回拨会让人永远激活不了。
        """
        data = self.load()
        水位 = _读时刻((data or {}).get("high_water"))
        if 水位 is None:
            return False
        return now < 水位 - 时钟容差

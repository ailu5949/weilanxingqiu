# -*- coding: utf-8 -*-
"""免卡试用：打开即在本机开始 N 天试用，到期后回到正常的激活流程。

**只在「免卡试用包」里生效。** `DAYS` 默认 `None`（正式包、源码模式都是它），由打包时
的运行时钩子（`tools/trial_build.py`）设成天数。正式包里这个模块虽然存在，但
`gate` 看到 `DAYS is None` 就一步都不走——`--check` 的抬头也会照实印出「免卡试用」
一行，用来验包。

## 为什么不是服务端发试用码

服务端发码要改线上授权服务，一次部署出错会让所有付费客户都激活不了。这里的取舍是
先做纯本机、不动服务端：代价是**可以被有心人重置**（见下），好处是出错只影响试用包。

## 防重置做了什么、没做什么

- 试用起点写 **三处**（exe 旁 `config/`、`%LOCALAPPDATA%`、`%APPDATA%`），每份都带
  HMAC 签名。只删 exe 旁的、换个文件夹重装、手改日期，都不会重新开始。
- 记录里还有「见过的最晚时刻」，系统时间调回去会被拦住（与 `store.clock_rolled_back`
  同一条思路，容差同为 5 分钟）。
- 有记录文件但**签名不对**（被改过）→ 按试用已结束处理，不放行。
- **没做**：三处全删、或者重装系统，仍可重新开始；密钥写在程序里，能逆向的人能伪造。
  联网校验与写注册表都会给「发给别人用」引入新的故障（断网打不开、杀软误报），所以
  不做——与 `trial.py`、`expiry.py` 明说的取舍一致。要彻底防只能服务端发码。

## 一律不抛

读写失败、文件坏了、目录不可写都不能让界面起不来；但「完全写不下记录」时**不放行**
（否则每次启动都是一次全新的试用）。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from pathlib import Path

from license_protocol import errors
from license_protocol.timeutil import parse_aware
from wechat_helper.license.state import Decision, LicenseStatus

#: 试用天数。`None` = 本包没有免卡试用（正式包／源码模式）。**只由打包钩子设置。**
DAYS: int | None = None

#: 试用结束时给使用者看的那句话；界面按它认出「这是试用到期」好换标题。
ENDED_REASON = "免费试用已结束，购买激活码后输入即可继续使用"

#: 签名密钥。写在程序里只是不让人随手改日期，不是防逆向（见模块说明）。
_KEY = b"maotouying-trial-v1-7f3a9c"

#: 比这更小的倒退不算回拨（NTP 校时常往回拨几秒）。
时钟容差 = dt.timedelta(minutes=5)

#: 水位往上抬的最小步长：心跳每几分钟一次，没必要每次都写三份文件。
_写盘间隔 = dt.timedelta(minutes=1)

RECORD_NAME = "试用记录.json"
_DIR_NAME = "猫头鹰蔚蓝助手"


def enabled() -> bool:
    return DAYS is not None and DAYS > 0


def default_paths() -> list[Path]:
    """三处记录位置。环境变量缺失的位置直接略过。"""
    from wechat_helper.paths import runtime_root

    位置 = [runtime_root() / "config" / RECORD_NAME]
    for 变量 in ("LOCALAPPDATA", "APPDATA"):
        根 = os.environ.get(变量)
        if 根:
            位置.append(Path(根) / _DIR_NAME / RECORD_NAME)
    return 位置


def _签名(start: str, high_water: str) -> str:
    return hmac.new(_KEY, f"{start}|{high_water}".encode("utf-8"), hashlib.sha256).hexdigest()


def _读(path: Path):
    """返回 (状态, start, high_water)。状态：``"无"`` / ``"好"`` / ``"坏"``。"""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return "无", None, None
    except OSError:
        return "坏", None, None
    try:
        data = json.loads(text)
        start, hw, mac = data["start"], data["high_water"], data["mac"]
        if not hmac.compare_digest(str(mac), _签名(str(start), str(hw))):
            return "坏", None, None
        s, h = parse_aware(start), parse_aware(hw)
        if s is None or h is None:
            return "坏", None, None
        return "好", s, h
    except Exception:  # noqa: BLE001 - 坏文件一律当「坏」，不抛
        return "坏", None, None


def _写(path: Path, start: dt.datetime, high_water: dt.datetime) -> bool:
    s, h = start.isoformat(), high_water.isoformat()
    内容 = json.dumps({"start": s, "high_water": h, "mac": _签名(s, h)}, ensure_ascii=False)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        临时 = path.with_suffix(".tmp")
        临时.write_text(内容 + "\n", encoding="utf-8")
        os.replace(临时, path)
        return True
    except OSError:
        return False


def _结束(reason: str = ENDED_REASON) -> Decision:
    return Decision(LicenseStatus.失效, reason, error_code=errors.EXPIRED)


def evaluate(now: dt.datetime, *, days: int | None = None, paths=None) -> Decision:
    """算出试用状态。有效时 `payload` 里带 `tier=试用` 与到期时刻，界面照常显示。"""
    天数 = days if days is not None else DAYS
    if not 天数:
        return Decision(LicenseStatus.未激活, "请输入激活码激活后使用")
    位置 = list(paths) if paths is not None else default_paths()

    结果 = [(p, *_读(p)) for p in 位置]
    好的 = [(p, s, h) for p, st, s, h in 结果 if st == "好"]
    坏的 = [p for p, st, _, _ in 结果 if st == "坏"]

    if not 好的:
        if 坏的:
            # 有记录却对不上签名：被改过或被破坏。不重新开始，免得「改坏一下就重置」。
            return _结束()
        # 三处都没有：这台机器第一次打开，试用从现在起算。
        成功 = [p for p in 位置 if _写(p, now, now)]
        if not 成功:
            return Decision(
                LicenseStatus.失效, "无法保存试用记录（目录不可写），请换个可写的位置运行"
            )
        start, hw = now, now
    else:
        start = min(s for _, s, _ in 好的)
        hw = max(h for _, _, h in 好的)

    if now < hw - 时钟容差:
        return Decision(
            LicenseStatus.失效, "本机时间早于上次运行时间，请把系统时间调回正确值后重试"
        )

    到期 = start + dt.timedelta(days=天数)
    新水位 = max(hw, now)
    # 缺的／坏的那几份补回去（到期之后也补，免得删光之后靠剩下的一份撑不住）。
    if 坏的 or len(好的) < len(位置) or 新水位 - hw >= _写盘间隔:
        for p in 位置:
            _写(p, start, 新水位)
    if now >= 到期:
        return _结束()

    载荷 = {
        "tier": "试用",
        "expires_at": 到期.isoformat(),
        "issued_at": start.isoformat(),
        # 心跳按分钟读；钳到下限 300 秒，所以试用到期最多晚 5 分钟发现。
        "policy": {"heartbeat_min": 5},
    }
    return Decision(LicenseStatus.有效, "免费试用中", 载荷)

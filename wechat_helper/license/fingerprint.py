# -*- coding: utf-8 -*-
"""三项机器指纹。

| 分量 | 来源 | 什么时候会变 |
|---|---|---|
| `board` | `Win32_ComputerSystemProduct.UUID` | 换主板 |
| `disk` | 系统盘序列号 | 换系统盘 |
| `guid` | `HKLM\\SOFTWARE\\Microsoft\\Cryptography\\MachineGuid` | 重装系统 |

服务端按「至少两项相同」认同一台机器，于是重装系统、换硬盘、装模拟器都不算换机。

**MAC 采集但不参与判定**：这个产品的使用者正是会装雷电模拟器的人，而模拟器会
装虚拟网卡，MAC 列表当场就变；换机要扣 1 天，那就成了「装个模拟器扣一天」。

**取不到就报 `None`，绝不编一个值。** 编出来的常量会让不同机器撞成同一台
——客户 A 的卡被客户 B 的机器当成自己的，比认不出严重得多。
"""
from __future__ import annotations

import hashlib
import logging
import subprocess
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

#: 厂商没填 UUID 时 WMI 会返回这些。它们是常量，会让所有这类机器撞成一台。
_无效值 = {
    "00000000-0000-0000-0000-000000000000",
    "FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF",
    "03000200-0400-0500-0006-000700080009",  # 某些主板的出厂占位值
}


def _归一(value: str | None) -> str | None:
    """去空白、转大写；空的或已知无效的一律当成取不到。"""
    if not value:
        return None
    text = value.strip().upper()
    if not text or text in _无效值:
        return None
    return text


def _hash(value: str | None) -> str | None:
    return None if value is None else hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Fingerprint:
    board: str | None
    disk: str | None
    guid: str | None
    mac_list: tuple[str, ...] = field(default_factory=tuple)

    def usable_count(self) -> int:
        """取到了几项。少于 2 项时服务端会拒绝激活——见 spec 2.2。"""
        return sum(1 for v in (self.board, self.disk, self.guid) if v is not None)

    def as_payload(self) -> dict:
        """上报给服务端的形态：**哈希，不是原值**。

        硬件标识属于个人信息，没必要让服务器持有原文；比对哈希一样能做 3 选 2。
        **`mac_list` 不在这里**——进了载荷就等于参与判定。
        """
        return {"board": _hash(self.board), "disk": _hash(self.disk), "guid": _hash(self.guid)}


#: 一次 PowerShell 调用取回三项硬件标识 + 全部 MAC。
#:
#: **不能用 `wmic`。** 计划初稿写的是它，而 Windows 11 已经把 wmic 移除了
#: （实测本机 26200：`wmic: command not found`）。照初稿写的后果最坏：主板 UUID
#: 与磁盘序列号**两项一起取不到**，只剩 MachineGuid 一项，而「少于两项拒绝激活」
#: 是硬规则——等于**所有客户都激活不了**，而单元测试全绿（它们注入假读取器）。
#:
#: **合成一次调用而不是三次**：PowerShell 启动约 0.5~1 秒，分三次就是启动三次。
#: `-NoProfile` 是必须的——使用者的 profile 可能打印东西，那会污染 JSON。
_PS_QUERY = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$r=[ordered]@{
  board=(Get-CimInstance Win32_ComputerSystemProduct).UUID
  disk=(Get-CimInstance Win32_DiskDrive | Where-Object {$_.Index -eq 0}).SerialNumber
  mac=@(Get-CimInstance Win32_NetworkAdapter |
        Where-Object {$_.MACAddress} | ForEach-Object {$_.MACAddress})
}
$r | ConvertTo-Json -Compress
"""


def _query_wmi() -> dict:
    """跑那一段 PowerShell，返回 `{"board","disk","mac"}`；任何失败都返回空字典。

    **绝不抛**——见模块说明。取不到就让上层按「这一项是 None」处理。
    """
    import json

    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_QUERY],
            capture_output=True, text=True, timeout=20, encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:  # noqa: BLE001
        logger.debug("PowerShell 起不来，指纹取不到", exc_info=True)
        return {}
    if out.returncode != 0 or not out.stdout.strip():
        return {}
    try:
        data = json.loads(out.stdout)
    except Exception:  # noqa: BLE001
        logger.debug("PowerShell 返回的不是 JSON：%r", out.stdout[:200])
        return {}
    return data if isinstance(data, dict) else {}


def _read_guid() -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography"
        ) as key:
            return winreg.QueryValueEx(key, "MachineGuid")[0]
    except Exception:  # noqa: BLE001
        return None


def _default_readers() -> dict:
    """出厂读取器。**一次 PowerShell 调用，三项共用那一份结果。**

    仍然做成 `readers` 字典是为了可注入：三项都靠 WMI 与注册表，在 CI、在 Linux、
    在没装 WMI 的精简系统上都取不到，测试必须能脱开真机跑。

    `collect()` 由装配层**每个进程只调一次**（结果存在 `LicenseGate` 里），
    所以这里不必再加缓存。
    """
    wmi = _query_wmi()
    return {
        "board": lambda: wmi.get("board"),
        "disk": lambda: wmi.get("disk"),
        "guid": _read_guid,
        # 全部网卡的 MAC，**只给客服看**。PowerShell 那边单个网卡时返回字符串、
        # 多个时返回数组，两种都要认。
        "mac": lambda: (
            [wmi["mac"]] if isinstance(wmi.get("mac"), str) else (wmi.get("mac") or [])
        ),
    }


def collect(readers: dict | None = None) -> Fingerprint:
    """采集三项指纹 + MAC。任何一项失败都只是那一项为 ``None``。"""
    src = readers if readers is not None else _default_readers()

    def 安全取(名: str):
        try:
            return src[名]()
        except Exception:  # noqa: BLE001 - WMI 在精简系统上会直接抛
            logger.debug("指纹分量 %s 取不到", 名, exc_info=True)
            return None

    mac = 安全取("mac") or ()
    return Fingerprint(
        board=_归一(安全取("board")),
        disk=_归一(安全取("disk")),
        guid=_归一(安全取("guid")),
        mac_list=tuple(mac),
    )

# -*- coding: utf-8 -*-
"""发布的版本记录：每次打完包登记一条「版本号 + 下载链接 + 校验值」，客户端据此检查更新。

**这里只存、只查，不下载任何东西**——zip 放在你自己的文件服务器上，这里记的只是
指向它的链接和它的 sha256。客户端下载后按 sha256 与 size 核对，所以文件服务器就算被
换了内容也装不进去（整份记录还有服务器签名，见 `api.latest`）。
"""
from __future__ import annotations

import datetime as dt
import re
import sqlite3

_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def version_key(version: str) -> tuple[int, int, int]:
    a, b, c = version.split(".")
    return int(a), int(b), int(c)


def publish(conn: sqlite3.Connection, *, version: str, url: str, sha256: str, size: int,
            notes: str = "", now: dt.datetime | None = None) -> None:
    """登记一个版本；同一版本号重复登记就覆盖（链接换了、重新上传了都常见）。"""
    if not _VERSION.match(version):
        raise ValueError(f"版本号要写成 主.次.修订，收到 {version!r}")
    if not url.startswith("https://"):
        raise ValueError("下载链接必须是 https:// 开头（客户端只下载加密连接上的包）")
    sha256 = sha256.lower()
    if not _SHA256.match(sha256):
        raise ValueError("sha256 必须是 64 位十六进制")
    if size <= 0:
        raise ValueError("size 必须是正整数")
    stamp = (now or dt.datetime.now(dt.timezone.utc)).isoformat()
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO releases(version,url,sha256,size,notes,published_at)"
            " VALUES(?,?,?,?,?,?)",
            (version, url, sha256, size, notes, stamp),
        )


def latest(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """版本号最大的那条（按数字比，2.10.8 > 2.9.9）。"""
    rows = conn.execute("SELECT * FROM releases").fetchall()
    return max(rows, key=lambda r: version_key(r["version"]), default=None)

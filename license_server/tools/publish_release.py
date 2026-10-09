# -*- coding: utf-8 -*-
"""登记一次发布：版本号 + 下载链接 + zip 的校验值。**每次打完包、传完文件服务器后跑一次。**

两种用法：

1. 在你的电脑上先算校验值（不带 `--db` 只打印，不写库），拿到一条可以直接贴到服务器上的命令::

       python -m tools.publish_release --zip 蔚蓝助手-2.10.8.zip --version 2.10.8 --url https://你的文件服务器/xxxx --notes "更新说明"

2. 在服务器上（license_server 目录里）登记::

       python -m tools.publish_release --db data/license.db --version 2.10.8 --url https://... --sha256 <64位> --size <字节数> --notes "..."

   在服务器上也可以直接 `--zip` 指向已下载的包，由它自己算。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shlex
import sys

import urllib.parse

from app import db, releases


def _切utf8() -> None:
    for 流 in (sys.stdout, sys.stderr):
        try:
            流.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _算(path: str) -> tuple[str, int]:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest(), os.path.getsize(path)


def main(argv=None) -> int:
    _切utf8()
    p = argparse.ArgumentParser(description="登记发布的版本")
    p.add_argument("--db")
    p.add_argument("--version", required=True)
    p.add_argument("--url", required=True)
    p.add_argument("--zip")
    p.add_argument("--sha256")
    p.add_argument("--size", type=int)
    p.add_argument("--notes", default="")
    a = p.parse_args(argv)

    # 链接里的中文先编码成 %XX 再登记（已经编码的原样保留），客户端与浏览器都能直接用
    a.url = urllib.parse.quote(a.url, safe=":/?&=%#+@~!$'()*,;-._")
    sha, size = a.sha256, a.size
    if a.zip:
        sha, size = _算(a.zip)
    if not sha or not size:
        p.error("要么给 --zip，要么同时给 --sha256 和 --size")

    if not a.db:
        print("校验值已算好。在服务器上（license_server 目录里）执行：\n")
        print(
            "python -m tools.publish_release --db data/license.db "
            f"--version {a.version} --url {shlex.quote(a.url)} "
            f"--sha256 {sha} --size {size} --notes {shlex.quote(a.notes)}"
        )
        return 0
    conn = db.connect(a.db)
    try:
        releases.publish(conn, version=a.version, url=a.url, sha256=sha, size=size, notes=a.notes)
    except ValueError as e:
        p.error(str(e))
    print(f"已登记 {a.version}（{size} 字节，sha256 {sha[:12]}…）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

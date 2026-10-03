# -*- coding: utf-8 -*-
"""IP → 地区，离线查（ip2region，`ipdb/ip2region_v4.xdb`）。

只给统计用。IP 是服务器自己看到的对方地址，客户端什么都不用发；查询全在本机，
不调任何第三方接口。

**查询时就分好「组」与「全称」两段**，不拼成一个字符串再拆：库里省名的写法并不
统一（广西就写「广西」、北京是「北京市|北京市」、香港没有市一级），拆回省份必然
拆错。

**库文件进版本库、随镜像走**，不在构建时现下载：大陆服务器拉 GitHub 经常失败。
数据会过时（IP 段会重新分配），想更新就从 ip2region 仓库的 `data/` 下载新的
`ip2region_v4.xdb` 覆盖掉、重新构建镜像。

只带了 IPv4 库：部署文档只让配 A 记录，客户端连进来的都是 IPv4。
"""
from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

#: 镜像里的位置（Dockerfile 把 `license_server/ipdb` 拷到 `/srv/ipdb`）。
默认库 = Path(__file__).resolve().parents[1] / "ipdb" / "ip2region_v4.xdb"

未知 = "未知"
保留 = "内网/保留地址"
未查v6 = "IPv6（未查地区）"


@dataclass(frozen=True)
class 地区:
    #: 统计按它归组：国内是省（照库里原样），国外是国家。
    组: str
    #: 给人看的：国内到市，国外到省州。不含运营商。
    全称: str


def _有(x: str) -> str:
    return "" if x in ("", "0") else x


def 解析(原文: str) -> 地区:
    """ip2region 的一行（`国家|省|市|运营商|国家代码`）→ 地区。"""
    段 = (原文.split("|") + [""] * 5)[:5]
    国家, 省, 市 = _有(段[0]), _有(段[1]), _有(段[2])
    if 国家 == "Reserved" or 省 == "Reserved":
        return 地区(保留, 保留)
    if not 国家:
        return 地区(未知, 未知)
    if 国家 == "中国":
        if not 省:
            return 地区("中国", "中国")
        全称 = 省 if not 市 or 市 == 省 else 省 + 市
        return 地区(省, 全称)
    return 地区(国家, f"{国家} {省}".strip())


def 打开(路径: Path = 默认库) -> Callable[[str], 地区] | None:
    """返回一个 `查(ip) -> 地区` 函数；库文件不在或打不开就返回 ``None``。

    整个库读进内存（约 11 MB）：统计一次要查几百上千个 IP，按文件逐次读太慢。
    """
    try:
        import ip2region.searcher as xdb
        import ip2region.util as util

        路径 = Path(路径)
        if not 路径.is_file():
            return None
        util.verify_from_file(str(路径))
        搜 = xdb.new_with_buffer(util.IPv4, util.load_content_from_file(str(路径)))
    except Exception:  # noqa: BLE001 - 少了地区不该让整份统计看不了
        logger.exception("IP 地区库打不开：%s", 路径)
        return None

    def 查(ip: str) -> 地区:
        try:
            地址 = ipaddress.ip_address((ip or "").strip())
        except ValueError:
            return 地区(未知, 未知)
        if 地址.version == 6:
            return 地区(未查v6, 未查v6)
        try:
            return 解析(搜.search(str(地址)))
        except Exception:  # noqa: BLE001
            return 地区(未知, 未知)

    return 查

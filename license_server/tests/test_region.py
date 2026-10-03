# -*- coding: utf-8 -*-
"""IP → 地区（离线库 ip2region，`ipdb/ip2region_v4.xdb`）。

只在服务端、只在统计时用：IP 是服务器自己看到的，客户端什么都不用发；查询完全在
本机，不调任何第三方接口。

**库文件进版本库、随镜像走**，不在构建时现下载：大陆服务器拉 GitHub 经常失败，
而那会让 `docker compose up --build` 卡在一个与授权毫无关系的地方。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app import region

库路径 = Path(__file__).resolve().parents[1] / "ipdb" / "ip2region_v4.xdb"


@pytest.fixture(scope="module")
def 查():
    return region.打开(库路径)


def test_库文件在仓库里():
    assert 库路径.is_file()
    assert 库路径.stat().st_size > 1_000_000


def _查(查, ip):
    地 = 查(ip)
    return (地.组, 地.全称)


def test_国内按省归组_显示到市(查):
    assert _查(查, "114.114.114.114") == ("江苏省", "江苏省南京市")


def test_运营商不进地区名(查):
    """统计按地区归组，「杭州 阿里」与「杭州 电信」不该拆成两组。"""
    assert _查(查, "223.5.5.5") == ("浙江省", "浙江省杭州市")


def test_直辖市不重复(查):
    assert _查(查, "202.106.0.20") == ("北京市", "北京市")


def test_省名照库里原样_不猜全称(查):
    """库里广西就写「广西」——拼字符串再拆回省份的做法在这里会拆错，所以查询时就分好两段。"""
    assert _查(查, "202.103.224.68") == ("广西", "广西南宁市")


def test_没有市一级(查):
    assert _查(查, "203.198.7.66") == ("香港特别行政区", "香港特别行政区")


def test_国外按国家归组(查):
    assert _查(查, "8.8.8.8") == ("United States", "United States California")


def test_内网与保留地址(查):
    assert _查(查, "127.0.0.1") == ("内网/保留地址", "内网/保留地址")
    assert _查(查, "192.168.1.1") == ("内网/保留地址", "内网/保留地址")


def test_IPv6_说清没查(查):
    """只带了 IPv4 库。IPv6 不是「未知」——是没查，分开说免得以为库坏了。"""
    assert _查(查, "240e:3b7:3272:d8d0:db09:c067:8d59:539e") == ("IPv6（未查地区）",) * 2


def test_乱写的地址不抛(查):
    assert _查(查, "不是IP") == ("未知", "未知")
    assert _查(查, "") == ("未知", "未知")


def test_库文件不存在时返回_None():
    """统计照常出，只是不显示地区——不能因为少一个文件整份报告都看不了。"""
    assert region.打开(Path("没有这个.xdb")) is None

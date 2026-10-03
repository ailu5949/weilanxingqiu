# -*- coding: utf-8 -*-
"""卡密统计（`python -m tools.stats`）。

使用者要的是「后台能看到多少人在试用、多少 IP、转正了多少」，命令行就够。
**试用就是一档卡**（`--tier 试用`，2026-10-03 定的 A 方案），所以统计按档位分组，
「试用」不需要任何特判——除了「转正」那一项：同一台机器先绑过试用卡、后来又绑过
非试用卡，才算转正。按机器算而不是按卡算，因为转正的人换的是一张新卡。
"""
from __future__ import annotations

import datetime as dt

from app import db
from tools import stats

UTC = dt.timezone.utc
现在 = dt.datetime(2026, 10, 10, 12, 0, tzinfo=UTC)


def _前(**kw) -> str:
    return (现在 - dt.timedelta(**kw)).isoformat()


def _后(**kw) -> str:
    return (现在 + dt.timedelta(**kw)).isoformat()


def _发卡(conn, code, tier, days=3, status="unused"):
    conn.execute(
        "INSERT INTO licenses(code,tier,days,batch,status,created_at) VALUES(?,?,?,?,?,?)",
        (code, tier, days, "测", status, _前(days=20)),
    )


def _激活(conn, code, machine, *, 首次, 到期, 最近, ip):
    conn.execute(
        "INSERT OR IGNORE INTO machines(machine_id,first_seen,last_seen) VALUES(?,?,?)",
        (machine, 首次, 最近),
    )
    conn.execute(
        "INSERT INTO activations(code,machine_id,first_activated_at,expires_at,last_seen_at,last_ip)"
        " VALUES(?,?,?,?,?,?)",
        (code, machine, 首次, 到期, 最近, ip),
    )
    conn.execute(
        "INSERT INTO bind_history(code,machine_id,bound_at,ip) VALUES(?,?,?,?)",
        (code, machine, 首次, ip),
    )
    conn.execute("UPDATE licenses SET status='active' WHERE code=?", (code,))


def _库():
    conn = db.connect(":memory:")
    # 三张试用卡：A 在用、B 已到期且后来转了月卡、C 没激活
    _发卡(conn, "T-A", "试用")
    _发卡(conn, "T-B", "试用")
    _发卡(conn, "T-C", "试用")
    _发卡(conn, "M-1", "月卡", days=30)
    _发卡(conn, "M-2", "月卡", days=30)
    _激活(conn, "T-A", "机器甲", 首次=_前(days=1), 到期=_后(days=2), 最近=_前(hours=2), ip="1.1.1.1")
    _激活(conn, "T-B", "机器乙", 首次=_前(days=8), 到期=_前(days=5), 最近=_前(days=5), ip="2.2.2.2")
    _激活(conn, "M-1", "机器乙", 首次=_前(days=4), 到期=_后(days=26), 最近=_前(days=3), ip="2.2.2.2")
    conn.commit()
    return conn


def _档(汇总, 名):
    return next(行 for 行 in 汇总["档位"] if 行["档位"] == 名)


def test_按档位数发出_激活_有效_到期():
    汇总 = stats.汇总(_库(), 现在)

    试用 = _档(汇总, "试用")
    assert (试用["发出"], 试用["已激活"], 试用["未激活"]) == (3, 2, 1)
    assert (试用["有效中"], 试用["已到期"]) == (1, 1)
    月卡 = _档(汇总, "月卡")
    assert (月卡["发出"], 月卡["已激活"], 月卡["有效中"]) == (2, 1, 1)


def test_活跃按最近一次校验算():
    """「在用」看的是心跳，不是到期日：没到期但一周没开过的不算在用。"""
    汇总 = stats.汇总(_库(), 现在)

    assert _档(汇总, "试用")["24小时内活跃"] == 1
    assert _档(汇总, "月卡")["24小时内活跃"] == 0
    assert _档(汇总, "月卡")["7天内活跃"] == 1


def test_不同_IP_数():
    汇总 = stats.汇总(_库(), 现在)

    assert 汇总["不同IP"] == 2
    assert _档(汇总, "试用")["不同IP"] == 2


def test_试用转正按机器算():
    """机器乙先试用、后买月卡 = 转正 1 台；机器甲只试用过。"""
    转正 = stats.汇总(_库(), 现在)["试用转正"]

    assert (转正["试用机器"], 转正["转正机器"]) == (2, 1)


def test_一个_IP_绑了多张卡要列出来():
    """同一个 IP 先后绑过多张卡：可能是一人反复领试用、也可能是网吧。列出来，人来判断。"""
    汇总 = stats.汇总(_库(), 现在)

    assert 汇总["多卡IP"] == [("2.2.2.2", 2, None)]


def test_每天新激活():
    每天 = stats.汇总(_库(), 现在, 天数=10)["每天新激活"]

    assert 每天[(现在 - dt.timedelta(days=1)).date().isoformat()] == {"试用": 1}
    assert 每天[(现在 - dt.timedelta(days=4)).date().isoformat()] == {"月卡": 1}


def test_空库也能出报告():
    汇总 = stats.汇总(db.connect(":memory:"), 现在)

    assert 汇总["档位"] == []
    assert "还没有发过任何卡" in stats.格式化(汇总)


def test_报告里有试用转正与多卡IP():
    文本 = stats.格式化(stats.汇总(_库(), 现在))

    assert "试用" in 文本
    assert "转正" in 文本
    assert "2.2.2.2" in 文本


def test_命令行能跑(tmp_path, capsys):
    库 = tmp_path / "license.db"
    conn = db.connect(str(库))
    _发卡(conn, "T-A", "试用")
    conn.commit()
    conn.close()

    assert stats.main(["--db", str(库)]) == 0
    assert "试用" in capsys.readouterr().out


def test_库文件不存在就报错_不悄悄建空库(tmp_path, capsys):
    """`db.connect` 遇到不存在的路径会建一个空库——那时报告说「还没有发过任何卡」，
    看着像数据全丢了，而真实原因只是 `--db` 写错（容器里是 /data/license.db）。"""
    不存在 = tmp_path / "没有这个.db"

    assert stats.main(["--db", str(不存在)]) != 0
    assert not 不存在.exists()
    assert "/data/license.db" in capsys.readouterr().err



# ---------------------------------------------------------------- 地区

from app.region import 地区  # noqa: E402

_假地区 = {"1.1.1.1": 地区("江苏省", "江苏省南京市"), "2.2.2.2": 地区("广东省", "广东省深圳市")}


def _查(ip):
    return _假地区.get(ip, 地区("未知", "未知"))


def test_按地区归组_数IP与卡():
    """一行一个地区：多少个 IP、多少张卡、其中多少张试用。"""
    汇总 = stats.汇总(_库(), 现在, 查地区=_查)

    assert 汇总["地区"] == [
        {"地区": "广东省", "IP": 1, "卡": 2, "试用卡": 1},
        {"地区": "江苏省", "IP": 1, "卡": 1, "试用卡": 1},
    ]


def test_多卡IP带上地区全称():
    汇总 = stats.汇总(_库(), 现在, 查地区=_查)

    assert 汇总["多卡IP"] == [("2.2.2.2", 2, "广东省深圳市")]


def test_没有地区库时不出地区一节_但说一句():
    汇总 = stats.汇总(_库(), 现在)

    assert 汇总["地区"] is None
    assert "地区库" in stats.格式化(汇总)


def test_报告里印出地区():
    文本 = stats.格式化(stats.汇总(_库(), 现在, 查地区=_查))

    assert "广东省" in 文本
    assert "广东省深圳市" in 文本


def test_命令行默认用镜像里那份库(tmp_path, capsys):
    库 = tmp_path / "license.db"
    conn = db.connect(str(库))
    _发卡(conn, "T-A", "试用")
    _激活(conn, "T-A", "机器甲", 首次=_前(days=1), 到期=_后(days=2), 最近=_前(hours=2), ip="114.114.114.114")
    conn.commit()
    conn.close()

    assert stats.main(["--db", str(库)]) == 0
    assert "江苏省" in capsys.readouterr().out

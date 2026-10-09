# -*- coding: utf-8 -*-
"""列出有效期内的激活码：只含已激活、没到期、没作废的，按到期日从近到远。"""
from __future__ import annotations

import datetime as dt

from app import db
from tools import list_active

UTC = dt.timezone.utc
现在 = dt.datetime(2026, 10, 10, 12, 0, tzinfo=UTC)


def _卡(conn, code, tier="月卡", status="active", 到期=None, ip="1.2.3.4"):
    conn.execute(
        "INSERT INTO licenses(code,tier,days,batch,status,created_at) VALUES(?,?,?,?,?,?)",
        (code, tier, 30, "批", status, 现在.isoformat()),
    )
    if 到期 is not None:
        conn.execute(
            "INSERT INTO activations(code,machine_id,first_activated_at,expires_at,last_seen_at,last_ip)"
            " VALUES(?,?,?,?,?,?)",
            (code, None, 现在.isoformat(), 到期.isoformat(), 现在.isoformat(), ip),
        )
    conn.commit()


def _库():
    conn = db.connect(":memory:")
    _卡(conn, "AAAA", 到期=现在 + dt.timedelta(days=20))
    _卡(conn, "BBBB", tier="周卡", 到期=现在 + dt.timedelta(days=3))
    _卡(conn, "CCCC", 到期=现在 - dt.timedelta(days=1))          # 已到期
    _卡(conn, "DDDD", status="unused")                            # 没激活
    _卡(conn, "EEEE", status="revoked", 到期=现在 + dt.timedelta(days=9))  # 作废
    _卡(conn, "FFFF", status="exchanged", 到期=现在 + dt.timedelta(days=9))  # 换掉
    return conn


def test_只列有效的且按到期日从近到远():
    行 = list_active.查询(_库(), 现在)
    assert [r["卡密"] for r in 行] == ["BBBB", "AAAA"]
    assert [r["剩余天数"] for r in 行] == [3, 20]


def test_按档位与几天内到期筛选():
    conn = _库()
    assert [r["卡密"] for r in list_active.查询(conn, 现在, 档位="月卡")] == ["AAAA"]
    assert [r["卡密"] for r in list_active.查询(conn, 现在, 几天内到期=7)] == ["BBBB"]


def test_输出带到期日_空表有说明():
    文 = list_active.格式化(list_active.查询(_库(), 现在), 现在)
    assert "2026-10-30" in 文 and "2026-10-13" in 文 and "2 张" in 文
    assert "没有在有效期内" in list_active.格式化([], 现在)

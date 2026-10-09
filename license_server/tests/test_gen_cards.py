# -*- coding: utf-8 -*-
"""发卡：CSV 追加不覆盖；季卡按「3 个月后的同一天」算到期日；老库自动补 months 列。"""
from __future__ import annotations

import csv
import datetime as dt
import sqlite3

import pytest

from app import db, licensing
from tools import gen_cards

UTC = dt.timezone.utc


def _发(tmp_path, *args, out="卡.csv"):
    路径 = tmp_path / out
    assert gen_cards.main(["--db", str(tmp_path / "t.db"), "--batch", "批", "--out", str(路径), *args]) == 0
    return 路径


def _行(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.reader(f))


def test_第二次发卡追加到同一个csv_不覆盖_也不重复表头(tmp_path):
    p = _发(tmp_path, "--tier", "月卡", "--days", "30", "--count", "2")
    首批 = [r[0] for r in _行(p)[1:]]
    _发(tmp_path, "--tier", "天卡", "--days", "1", "--count", "3")
    行 = _行(p)
    assert 行[0] == ["卡密", "类型", "天数", "批次"]
    assert len(行) == 1 + 2 + 3
    assert [r[0] for r in 行[1:3]] == 首批            # 上一批原样还在
    assert sum(1 for r in 行 if r[0] == "卡密") == 1  # 只有一份表头
    assert "﻿" not in p.read_text(encoding="utf-8-sig")  # 追加时没有把 BOM 再写进文件中间


def test_季卡不写天数也行_按3个月存(tmp_path):
    p = _发(tmp_path, "--tier", "季卡", "--count", "1")
    库 = sqlite3.connect(tmp_path / "t.db")
    assert 库.execute("SELECT tier, months, days FROM licenses").fetchone() == ("季卡", 3, 90)
    assert _行(p)[1][2] == "3个月"


def test_没写天数也没写月数且不是季卡就报错(tmp_path):
    with pytest.raises(SystemExit):
        _发(tmp_path, "--tier", "月卡", "--count", "1")


@pytest.mark.parametrize("起,月,期望", [
    (dt.datetime(2026, 10, 10, 8, 0, tzinfo=UTC), 3, dt.datetime(2027, 1, 10, 8, 0, tzinfo=UTC)),
    (dt.datetime(2026, 11, 30, 1, 0, tzinfo=UTC), 3, dt.datetime(2027, 2, 28, 1, 0, tzinfo=UTC)),   # 月底夹到月末
    (dt.datetime(2028, 11, 30, 1, 0, tzinfo=UTC), 3, dt.datetime(2029, 2, 28, 1, 0, tzinfo=UTC)),
    (dt.datetime(2027, 11, 30, 1, 0, tzinfo=UTC), 3, dt.datetime(2028, 2, 29, 1, 0, tzinfo=UTC)),   # 闰年
    (dt.datetime(2026, 1, 31, 1, 0, tzinfo=UTC), 3, dt.datetime(2026, 4, 30, 1, 0, tzinfo=UTC)),
    (dt.datetime(2026, 10, 31, 1, 0, tzinfo=UTC), 3, dt.datetime(2027, 1, 31, 1, 0, tzinfo=UTC)),   # 跨年
])
def test_往后三个月的同一天(起, 月, 期望):
    assert licensing.first_activation(90, 起, 月) == 期望


def test_按北京时间的日历算同一天():
    # UTC 10-09 23:00 = 北京 10-10 07:00 → 北京 1-10 07:00 = UTC 1-09 23:00
    assert licensing.first_activation(90, dt.datetime(2026, 10, 9, 23, 0, tzinfo=UTC), 3) == dt.datetime(
        2027, 1, 9, 23, 0, tzinfo=UTC)


def test_按天的卡不受影响():
    now = dt.datetime(2026, 10, 10, tzinfo=UTC)
    assert licensing.first_activation(30, now) == now + dt.timedelta(days=30)


def test_老库自动补months列_老卡按天(tmp_path):
    路径 = tmp_path / "old.db"
    老 = sqlite3.connect(路径)
    老.executescript(
        "CREATE TABLE licenses (code TEXT PRIMARY KEY, tier TEXT NOT NULL, days INTEGER NOT NULL,"
        " batch TEXT, status TEXT NOT NULL DEFAULT 'unused', note TEXT, created_at TEXT NOT NULL);"
        "INSERT INTO licenses VALUES('OLD','月卡',30,'b','unused',NULL,'2026-01-01');"
    )
    老.commit()
    老.close()
    conn = db.connect(str(路径))
    assert conn.execute("SELECT months FROM licenses WHERE code='OLD'").fetchone()[0] == 0
    db.init_schema(conn)  # 可重复执行

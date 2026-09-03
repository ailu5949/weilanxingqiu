# -*- coding: utf-8 -*-
"""建表与外键。

**外键必须显式打开**：SQLite 默认不强制外键，不开的话「给一个不存在的卡写
激活记录」会静静成功，而那种脏数据要到客服查单时才发现。
"""
from __future__ import annotations

from app import db


def test_四张表都建出来了():
    conn = db.connect(":memory:")
    有 = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"licenses", "activations", "machines", "bind_history"} <= 有


def test_外键是开着的():
    conn = db.connect(":memory:")
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_重复建表不报错():
    """容器重启会再跑一次建表。"""
    conn = db.connect(":memory:")
    db.init_schema(conn)
    db.init_schema(conn)

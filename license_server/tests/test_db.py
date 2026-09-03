# -*- coding: utf-8 -*-
"""建表与外键。

**外键必须显式打开**：SQLite 默认不强制外键，不开的话「给一个不存在的卡写
激活记录」会静静成功，而那种脏数据要到客服查单时才发现。
"""
from __future__ import annotations

from app import db


def test_四张表都建出来了():
    """`connect()` 是唯一入口——调用方不该另外手写建表语句，也不该在四张表
    里漏建一张才发现。这条测的是 `connect()` 交出的连接本身就已经齐活。
    """
    conn = db.connect(":memory:")
    有 = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"licenses", "activations", "machines", "bind_history"} <= 有


def test_外键是开着的():
    """SQLite 默认关着外键，`connect()` 必须自己打开——这条只钉这一件事，
    不信任「建了外键约束就等于外键在生效」这句话，因为它未必成立。
    """
    conn = db.connect(":memory:")
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_重复建表不报错():
    """容器重启会再跑一次建表。"""
    conn = db.connect(":memory:")
    db.init_schema(conn)
    db.init_schema(conn)

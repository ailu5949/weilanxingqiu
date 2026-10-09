# -*- coding: utf-8 -*-
"""SQLite 连接与建表。

**不用 ORM**：四张表、十几条查询，ORM 带来的抽象比它省掉的代码还多，而
「3 选 2 匹配」那条查询用 SQL 写出来一眼能看懂，用 ORM 反而绕。

**外键必须显式打开**：SQLite 默认不强制，不开的话「给一个不存在的卡写激活
记录」会静静成功，那种脏数据要到客服查单时才发现。
"""
from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS licenses (
    code               TEXT PRIMARY KEY,
    tier               TEXT NOT NULL,
    days               INTEGER NOT NULL,
    months             INTEGER NOT NULL DEFAULT 0,
    batch              TEXT,
    status             TEXT NOT NULL DEFAULT 'unused',
    note               TEXT,
    created_at         TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS machines (
    machine_id  TEXT PRIMARY KEY,
    fp_board    TEXT,
    fp_disk     TEXT,
    fp_guid     TEXT,
    mac_list    TEXT,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activations (
    code                TEXT PRIMARY KEY REFERENCES licenses(code),
    machine_id          TEXT REFERENCES machines(machine_id),
    first_activated_at  TEXT NOT NULL,
    expires_at          TEXT NOT NULL,
    switch_count        INTEGER NOT NULL DEFAULT 0,
    days_charged        INTEGER NOT NULL DEFAULT 0,
    last_seen_at        TEXT,
    last_ip             TEXT
);
CREATE TABLE IF NOT EXISTS bind_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT NOT NULL REFERENCES licenses(code),
    machine_id    TEXT NOT NULL,
    bound_at      TEXT NOT NULL,
    days_charged  INTEGER NOT NULL DEFAULT 0,
    ip            TEXT,
    mac_list      TEXT,
    app_version   TEXT
);
CREATE TABLE IF NOT EXISTS releases (
    version       TEXT PRIMARY KEY,
    url           TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    size          INTEGER NOT NULL,
    notes         TEXT NOT NULL DEFAULT '',
    published_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_licenses_batch  ON licenses(batch);
CREATE INDEX IF NOT EXISTS idx_licenses_status ON licenses(status);
CREATE INDEX IF NOT EXISTS idx_hist_code       ON bind_history(code);
"""


def init_schema(conn: sqlite3.Connection) -> None:
    """建表。**可重复执行**——容器每次重启都会跑一次。"""
    conn.executescript(SCHEMA)
    # 老库没有 months 列（季卡之前建的）：补上，默认 0 = 按天，老卡的行为一个字不变。
    if "months" not in {r[1] for r in conn.execute("PRAGMA table_info(licenses)")}:
        conn.execute("ALTER TABLE licenses ADD COLUMN months INTEGER NOT NULL DEFAULT 0")
    conn.commit()


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    init_schema(conn)
    return conn

# -*- coding: utf-8 -*-
"""列出现在还在有效期内的激活码，以及各自的到期日。

    docker compose exec app python -m tools.list_active --db /data/license.db
    docker compose exec app python -m tools.list_active --db /data/license.db --tier 月卡
    docker compose exec app python -m tools.list_active --db /data/license.db --soon 7

**必须 `python -m tools.list_active`**，理由与 `gen_cards`、`stats` 相同。

「在有效期内」= 已经激活、到期时刻晚于现在、且卡没有被作废（`revoked`）或换掉
（`exchanged`）。没激活的卡没有到期日（到期日是激活那天才开始算的），不在这里；
要看它们去 `tools.stats`。只读，`--db` 写错会直接报错而不是建一个空库。
"""
from __future__ import annotations

import argparse
import datetime as dt
import sqlite3
import sys
from pathlib import Path

UTC = dt.timezone.utc
_不算有效 = ("revoked", "exchanged")


def _时刻(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    t = dt.datetime.fromisoformat(text)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def 查询(conn: sqlite3.Connection, now: dt.datetime, *, 档位: str | None = None,
         几天内到期: int | None = None) -> list[dict]:
    """有效中的卡，按到期日从近到远排（最快到期的在最前，续费提醒一眼看到）。"""
    行们 = []
    for code, tier, days, batch, note, status, expires, first, seen, ip in conn.execute(
        "SELECT l.code, l.tier, l.days, l.batch, l.note, l.status,"
        " a.expires_at, a.first_activated_at, a.last_seen_at, a.last_ip"
        " FROM licenses l JOIN activations a ON a.code = l.code"
    ):
        到期 = _时刻(expires)
        if status in _不算有效 or 到期 is None or 到期 <= now:
            continue
        if 档位 and tier != 档位:
            continue
        剩余 = (到期 - now).total_seconds() / 86400
        if 几天内到期 is not None and 剩余 > 几天内到期:
            continue
        行们.append({
            "卡密": code, "档位": tier, "天数": days, "批次": batch or "", "备注": note or "",
            "到期": 到期, "剩余天数": int(剩余) if 剩余 >= 1 else 0,
            "首次激活": _时刻(first), "最近校验": _时刻(seen), "IP": ip or "",
        })
    return sorted(行们, key=lambda r: (r["到期"], r["卡密"]))


def 格式化(行们: list[dict], now: dt.datetime) -> str:
    if not 行们:
        return "现在没有在有效期内的激活码。"
    表 = [f"有效期内的激活码：{len(行们)} 张（{now:%Y-%m-%d %H:%M} UTC）", ""]
    表.append("卡密  档位  到期日  剩余天数  最近校验  IP  批次  备注")
    for r in 行们:
        校验 = f"{r['最近校验']:%m-%d %H:%M}" if r["最近校验"] else "-"
        表.append(
            f"{r['卡密']}  {r['档位']}  {r['到期']:%Y-%m-%d}  {r['剩余天数']}  "
            f"{校验}  {r['IP'] or '-'}  {r['批次'] or '-'}  {r['备注'] or '-'}"
        )
    return "\n".join(表)


def _切utf8() -> None:
    for 流 in (sys.stdout, sys.stderr):
        try:
            流.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main(argv=None) -> int:
    _切utf8()
    p = argparse.ArgumentParser(description="列出有效期内的激活码与到期日")
    p.add_argument("--db", required=True)
    p.add_argument("--tier", help="只看某一档，如「月卡」")
    p.add_argument("--soon", type=int, help="只看 N 天内到期的（续费提醒用）")
    a = p.parse_args(argv)

    if not Path(a.db).exists():
        p.error(f"数据库不存在：{a.db}")
    from app import db

    conn = db.connect(a.db)
    now = dt.datetime.now(UTC)
    print(格式化(查询(conn, now, 档位=a.tier, 几天内到期=a.soon), now))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

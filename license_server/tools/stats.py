# -*- coding: utf-8 -*-
"""卡密统计：多少人在用、多少人在试用、多少 IP、转正了多少。

    docker compose exec app python -m tools.stats --db /data/license.db
    docker compose exec app python -m tools.stats --db /data/license.db --days 7

**必须 `python -m tools.stats`**，理由与 `gen_cards` 相同：`python tools/stats.py`
找不到 `app` 包。

## 几个口径

- **试用就是一档卡**（档位名「试用」，2026-10-03 定的方案），所以大部分数字按档位
  分组、对「试用」不做特判。唯一的例外是「转正」。
- **活跃看心跳，不看到期日。** 客户端开着时每小时校验一次（`last_seen_at`），
  没到期但一周没打开过的卡不算在用。
- **转正按机器算**：同一台机器先绑过试用卡、后来又绑过非试用卡。转正的人用的是
  一张新卡，按卡算永远是 0。
- **IP 来自绑定流水与最近一次校验两处。** 服务前面有 Caddy，真实 IP 靠
  `X-Forwarded-For`（见 Dockerfile 的 `--proxy-headers`）；改那一行之前的记录
  全是 Caddy 容器的内网地址。

只读：不写库、不加表。
"""
from __future__ import annotations

import argparse
import datetime as dt
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

from app import db, region

UTC = dt.timezone.utc
试用档 = "试用"


def _时刻(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    t = dt.datetime.fromisoformat(text)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def 汇总(conn: sqlite3.Connection, now: dt.datetime, *, 天数: int = 14, 查地区=None) -> dict:
    """把库里的数算成一张表。纯计算，`格式化` 负责印。

    `查地区`：`app.region.打开()` 给的 `查(ip) -> 地区`；``None`` = 没有地区库，
    报告里不出「按地区」一节（但说一句为什么）。
    """
    卡 = conn.execute("SELECT code, tier FROM licenses").fetchall()
    激活 = {
        code: (mid, _时刻(首次), _时刻(到期), _时刻(最近), ip)
        for code, mid, 首次, 到期, 最近, ip in conn.execute(
            "SELECT code, machine_id, first_activated_at, expires_at, last_seen_at, last_ip"
            " FROM activations"
        )
    }
    流水 = conn.execute("SELECT code, machine_id, ip FROM bind_history").fetchall()
    档位of = dict(卡)

    # 每张卡见过的全部 IP：绑定流水 + 最近一次校验
    卡的ip: dict[str, set[str]] = defaultdict(set)
    for code, _mid, ip in 流水:
        if ip:
            卡的ip[code].add(ip)
    for code, (_mid, _f, _e, _l, ip) in 激活.items():
        if ip:
            卡的ip[code].add(ip)

    分组: dict[str, dict] = {}
    for code, tier in 卡:
        行 = 分组.setdefault(tier, {
            "档位": tier, "发出": 0, "已激活": 0, "未激活": 0, "有效中": 0, "已到期": 0,
            "24小时内活跃": 0, "7天内活跃": 0, "_ip": set(),
        })
        行["发出"] += 1
        if code not in 激活:
            行["未激活"] += 1
            continue
        _mid, _首次, 到期, 最近, _ip = 激活[code]
        行["已激活"] += 1
        if 到期 and 到期 > now:
            行["有效中"] += 1
        else:
            行["已到期"] += 1
        if 最近 and now - 最近 <= dt.timedelta(hours=24):
            行["24小时内活跃"] += 1
        if 最近 and now - 最近 <= dt.timedelta(days=7):
            行["7天内活跃"] += 1
        行["_ip"] |= 卡的ip[code]
    档位 = []
    for 行 in sorted(分组.values(), key=lambda r: (r["档位"] != 试用档, r["档位"])):
        行["不同IP"] = len(行.pop("_ip"))
        档位.append(行)

    # 转正：先后绑过试用卡与非试用卡的机器
    机器的档: dict[str, set[str]] = defaultdict(set)
    for code, mid, _ip in 流水:
        机器的档[mid].add(档位of.get(code, "?"))
    试用机器 = {m for m, 档 in 机器的档.items() if 试用档 in 档}
    转正机器 = {m for m in 试用机器 if 机器的档[m] - {试用档}}

    # 一个 IP 先后绑过几张卡
    ip的卡: dict[str, set[str]] = defaultdict(set)
    for code, ips in 卡的ip.items():
        for ip in ips:
            ip的卡[ip].add(code)
    多卡ip = sorted(
        (
            (ip, len(cs), 查地区(ip).全称 if 查地区 else None)
            for ip, cs in ip的卡.items() if len(cs) > 1
        ),
        key=lambda x: (-x[1], x[0]),
    )

    # 按地区：一张卡在几个地区出现过就各算一次（换过网络、出差都会这样）
    地区表 = None
    if 查地区 is not None:
        组的ip: dict[str, set[str]] = defaultdict(set)
        组的卡: dict[str, set[str]] = defaultdict(set)
        for ip, cs in ip的卡.items():
            组 = 查地区(ip).组
            组的ip[组].add(ip)
            组的卡[组] |= cs
        地区表 = sorted(
            (
                {
                    "地区": 组,
                    "IP": len(组的ip[组]),
                    "卡": len(组的卡[组]),
                    "试用卡": sum(1 for c in 组的卡[组] if 档位of.get(c) == 试用档),
                }
                for 组 in 组的ip
            ),
            key=lambda r: (-r["卡"], -r["IP"], r["地区"]),
        )

    # 最近 N 天每天新激活，按档位
    起点 = (now - dt.timedelta(days=天数)).date()
    每天: dict[str, dict[str, int]] = {}
    for code, (_mid, 首次, _e, _l, _ip) in 激活.items():
        if 首次 and 首次.date() >= 起点:
            日 = 首次.date().isoformat()
            每天.setdefault(日, {})
            每天[日][档位of.get(code, "?")] = 每天[日].get(档位of.get(code, "?"), 0) + 1

    return {
        "现在": now,
        "天数": 天数,
        "档位": 档位,
        "不同IP": len(ip的卡),
        "试用转正": {"试用机器": len(试用机器), "转正机器": len(转正机器)},
        "多卡IP": 多卡ip,
        "地区": 地区表,
        "每天新激活": dict(sorted(每天.items())),
    }


def 格式化(汇总: dict) -> str:
    if not 汇总["档位"]:
        return "还没有发过任何卡。"
    行们 = [f"卡密统计（{汇总['现在']:%Y-%m-%d %H:%M} UTC）", ""]
    列 = ["档位", "发出", "已激活", "未激活", "有效中", "已到期", "24小时内活跃", "7天内活跃", "不同IP"]
    行们.append("  ".join(列))
    for 行 in 汇总["档位"]:
        行们.append("  ".join(str(行[c]) for c in 列))
    行们 += ["", f"见过的不同 IP：{汇总['不同IP']} 个"]

    转正 = 汇总["试用转正"]
    if 转正["试用机器"]:
        比例 = 转正["转正机器"] / 转正["试用机器"]
        行们.append(
            f"试用转正：试用过的机器 {转正['试用机器']} 台，其中转正 {转正['转正机器']} 台（{比例:.0%}）"
        )
    else:
        行们.append("试用转正：还没有机器激活过试用卡")

    if 汇总["地区"] is None:
        行们 += ["", "按地区：没有找到 IP 地区库（ipdb/ip2region_v4.xdb），这一节不显示"]
    elif 汇总["地区"]:
        行们 += ["", "按地区（国内按省、国外按国家；一张卡在几个地区出现过就各算一次）："]
        行们 += [
            f"  {r['地区']}  IP {r['IP']} 个  卡 {r['卡']} 张（其中试用 {r['试用卡']}）"
            for r in 汇总["地区"]
        ]

    if 汇总["多卡IP"]:
        行们 += ["", "同一个 IP 绑过多张卡（可能是一人反复领试用，也可能是网吧/公司出口，人来判断）："]
        行们 += [
            f"  {ip}  {n} 张" + (f"  {全称}" if 全称 else "")
            for ip, n, 全称 in 汇总["多卡IP"][:20]
        ]

    行们 += ["", f"最近 {汇总['天数']} 天每天新激活："]
    if 汇总["每天新激活"]:
        for 日, 分 in 汇总["每天新激活"].items():
            行们.append(f"  {日}  " + "  ".join(f"{k} {v}" for k, v in sorted(分.items())))
    else:
        行们.append("  （无）")
    return "\n".join(行们)


def main(argv: list[str] | None = None) -> int:
    for 流 in (sys.stdout, sys.stderr):
        try:
            流.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="卡密统计（只读）")
    p.add_argument("--db", default="license.db", help="容器里是 /data/license.db")
    p.add_argument("--days", type=int, default=14, help="「每天新激活」往回看几天")
    p.add_argument("--ipdb", default=str(region.默认库), help="IP 地区库，默认用镜像里那份")
    args = p.parse_args(argv)
    # `db.connect` 会给不存在的路径建一个空库，于是 `--db` 写错时报告说「还没有发过
    # 任何卡」——看着像数据全丢了。只读工具不该建库。
    if not Path(args.db).is_file():
        print(f"找不到库文件：{args.db}（容器里是 /data/license.db）", file=sys.stderr)
        return 2
    conn = db.connect(args.db)
    try:
        查 = region.打开(Path(args.ipdb))
        print(格式化(汇总(conn, dt.datetime.now(UTC), 天数=args.days, 查地区=查)))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

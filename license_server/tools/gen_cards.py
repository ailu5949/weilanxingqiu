# -*- coding: utf-8 -*-
"""批量生成卡密并导出 CSV。

**CSV 是给淘宝自动发货用的**，所以第一列就是卡密本身、不带表头之外的任何装饰。
生成与导出在同一条命令里完成：分两步的话，「生成了但没导出」和「导出了但没入库」
这两种半截状态都会出现，而它们要到客户激活失败时才发现。
"""
from __future__ import annotations

import argparse
import csv
import os
import datetime as dt
import random
import sqlite3
import sys

from app import codes, db


#: 按月计的卡档位：写了这个档位名又没给 --days/--months 时自动按这个月数发。
按月预设 = {"季卡": 3}


def _切utf8() -> None:
    """把控制台切成 UTF-8。**这是这个脚本说话之前的第一件事。**

    简中 Windows 控制台默认 GBK，而这个工具从提示到报错全是中文。同一个坑
    `--check` 踩过一次（报告里那个 `⚠` 让 `print` 抛 `UnicodeEncodeError`，
    表现是「检查完了但又报错」）。这里的症状不同但同源：调用方按 UTF-8 读它的
    输出会读到一串乱码，而卡密生成的输出正是要被复制去对账的。

    绝不抛：切不动（流被重定向成不支持 reconfigure 的对象、windowed 模式下
    是 None）就照旧，输出难看总比工具跑不起来强。
    """
    for 流 in (sys.stdout, sys.stderr):
        try:
            流.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main(argv=None) -> int:
    _切utf8()
    p = argparse.ArgumentParser(description="批量生成卡密")
    p.add_argument("--db", default="license.db")
    p.add_argument("--tier", required=True, help="显示用的分类标识，如「月卡」")
    p.add_argument("--days", type=int, help="按天数的卡必填；季卡等按月的卡不用写")
    p.add_argument("--months", type=int, default=0, help="按月的卡：到期日 = 激活日往后 N 个月的同一天")
    p.add_argument("--count", type=int, required=True)
    p.add_argument("--batch", required=True, help="批次名，用来对账")
    p.add_argument("--out", required=True, help="导出的 CSV 路径")
    args = p.parse_args(argv)
    if args.tier in 按月预设 and not args.months and args.days is None:
        args.months = 按月预设[args.tier]

    # 卖出去的卡片天数是从这里写进库的，而服务端 `licensing` 那边把非正天数当
    # 硬错误（一张 0 天的卡是数据错误，不是一种业务状态）。挡在这里的理由是
    # **挡在这里才来得及**：一个 `--days 0` 的手滑会造出一整批看着正常、
    # 卖出去之后客户一激活就报服务器错误的卡，而那时卡已经在别人手里了。
    if args.months < 0:
        p.error(f"--months 不能是负数，收到 {args.months}")
    if args.months and args.days is None:
        args.days = args.months * 30  # 只是显示用的约数，到期日以月数为准
    if args.days is None:
        p.error("要写 --days（天数），或 --months（按月的卡，季卡是 3）")
    if args.days <= 0:
        p.error(f"--days 必须是正整数，收到 {args.days}")
    if args.count <= 0:
        p.error(f"--count 必须是正整数，收到 {args.count}")

    conn = db.connect(args.db)
    rng = random.SystemRandom()
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    说明 = f"{args.months} 个月后的同一天" if args.months else f"{args.days} 天"
    说明天数 = f"{args.months}个月" if args.months else args.days

    生成: list[str] = []
    while len(生成) < args.count:
        code = codes.make_code(rng)
        try:
            conn.execute(
                "INSERT INTO licenses(code,tier,days,months,batch,status,created_at)"
                " VALUES(?,?,?,?,?,'unused',?)",
                (code, args.tier, args.days, args.months, args.batch, now),
            )
        except sqlite3.IntegrityError:
            # 只吞「撞了主键」这一种——换一个码重试就好。别的数据库错误
            # （表不存在、磁盘满……）一旦也被吞掉，表现就是命令安静地
            # 无限循环：len(生成) 永远追不上 args.count，也不报任何错。
            continue
        生成.append(code)
    conn.commit()

    # **追加，不覆盖**（使用者 2026-10-10）：同一个 CSV 往往要累积多批，覆盖会把上一批
    # 还没发完的卡密弄丢。文件不存在或是空的才写表头与 BOM；追加时不能再写 BOM
    # （utf-8-sig 每次打开都会写一个，夹在文件中间就成了第一列的乱码）。
    已有 = os.path.exists(args.out) and os.path.getsize(args.out) > 0
    with open(args.out, "a", newline="", encoding="utf-8" if 已有 else "utf-8-sig") as f:
        w = csv.writer(f)
        if not 已有:
            w.writerow(["卡密", "类型", "天数", "批次"])
        for code in 生成:
            w.writerow([code, args.tier, 说明天数, args.batch])

    动作 = "追加到" if 已有 else "导出到"
    print(f"已生成 {len(生成)} 张「{args.tier}」（{说明}），{动作} {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# -*- coding: utf-8 -*-
"""3 选 2 机器匹配：这台机器以前见过吗。

## 两个方向都危险，而且都不会报错

- **判松了**——两台机器撞成一台，客户 A 的卡被客户 B 的机器当成自己的。
  那是「一码多机」的反面，比认不出严重得多。
- **判紧了**——重装系统就算换机，而换机策略是「每次切换扣 1 天」，
  于是真扣客户的钱。

所以测试写的是**真实场景**（重装系统、换硬盘、装模拟器、真换电脑），
不是抽象的「两项相同」。

## 为什么是 3 选 2 而不是「三项拼起来做一个哈希」

拼成一个哈希的话，任何一项变化都算换机：重装系统（`fp_guid` 变）、换硬盘
（`fp_disk` 变）都要扣客户一天，而那两件事跟「换了台电脑」毫无关系。
3 选 2 让任一项单独变化都被容忍，只有三项一起变（真换了电脑）才算换机。

## `NULL` 不参与比对——而且不能靠 `AND` 的三值逻辑去实现

一句话：**每一项必须求值成 0 或 1，绝不能求值成 `NULL`。**

初版写的是 `(列 = ? AND ? IS NOT NULL)`，注释还写着「`NULL = ?` 求值为 NULL、
在 `+` 里当 0」。**那句话是错的**（实测 `SELECT NULL + 1 + 1` 返回 `NULL`，
不是 2），而这个错误信念正是 bug 混进来的原因。它坏在一个不对称的方向上：

| 库里 | 本次 | `列 = ?` | `? IS NOT NULL` | `AND` 的结果 |
|---|---|---|---|---|
| `'D1'` | `NULL` | NULL | FALSE | **FALSE**（安全） |
| `NULL` | `'D1'` | NULL | TRUE | **NULL**（污染整个求和） |

于是「首次激活时某一项读取失败（存成 NULL）、下次读到了真值」这种情况下，
`NULL` 把 `+` 求和污染成 `NULL`，`WHERE NULL >= 2` 为假，**哪怕另外两项真的
相同，整行也被排除**——同一台机器被判成新机器，按「每次切换扣 1 天」的规则
真扣客户一天，而客户什么硬件都没换。而 `fingerprint.py` 明确预期读取失败
（PowerShell 起不来、WMI 抽风），所以这条路是走得到的。

反方向安全，正是这个不对称让初版那组「NULL 不参与比对」的测试没发现它——
它只覆盖了「两边都 NULL」和安全的那个方向。（2026-09-04 评审发现）

现在用 `CASE WHEN ... THEN 1 ELSE 0 END`：它对四种组合都只产出 0 或 1，
`NULL` 传染不进来。

## 命中之后要把变了的那一项写回去

不写回的话，**第二次**重装系统就会被误判成换机：第一次重装靠 board+disk
认了出来，但库里仍存着旧 guid；第二次重装 guid 又变一次，与库里那个旧值
仍然对不上——凑不够两项，当场判成新机器、扣客户 1 天，而客户什么都没做错。

反过来，**本次读不到的那一项不许把库里的抹成空**（用 `COALESCE`）：某一项
偶发读取失败不代表它没了，抹掉会让这台机器的可用分量永久少一个。
"""
from __future__ import annotations

import json
import logging
import sqlite3
import uuid

#: 三个分量的列名，与 `db.SCHEMA` 里的 `machines` 表一一对应。
#: 写成常量是为了让下面那条 SQL 与 `COALESCE` 更新语句共用同一份名字——
#: 两处各写各的话，改名时漏掉一处会让匹配悄悄退化。
分量列 = ("fp_board", "fp_disk", "fp_guid")

#: 请求里那三个键（客户端 `Fingerprint.as_payload()` 的输出）。
分量键 = ("board", "disk", "guid")

#: 至少要有这么多项才敢判定。
最少分量 = 2

#: 给人看的部件名。错误消息与后台页面都用它——客服读到「disk」认不出那是
#: 哪个零件，而这条消息出现的场合恰恰是「客户激活不了、来找客服」。
部件中文名 = {"board": "主板", "disk": "系统盘", "guid": "系统安装标识"}

logger = logging.getLogger(__name__)


class FingerprintTooWeak(Exception):
    """能用的分量少于两项——无法可靠区分机器，拒绝绑定。

    **不退化成「有一项就算」**：一项相同就认的话，所有取不到 board/disk 的
    机器会因为共用某个默认值而全部撞成一台，那时一张卡能被无数台机器共用，
    而日志上看不出任何异常。宁可拒绝激活、让客服手工处理。
    """


def resolve(
    conn: sqlite3.Connection, fp: dict, mac_list, now: str
) -> tuple[str, bool]:
    """认出这台机器；认不出就新建。返回 `(machine_id, 是不是新建的)`。

    `fp` 是 `{"board", "disk", "guid"}`，值为哈希或 `None`（客户端取不到时
    如实报 `None`，绝不编值——见 `wechat_helper/license/fingerprint.py`）。
    """
    分量 = {键: fp.get(键) for 键 in 分量键}
    可用 = [键 for 键, 值 in 分量.items() if 值]
    if len(可用) < 最少分量:
        # 用中文部件名报：客服看日志时「disk」认不出是哪个零件，而这条消息
        # 出现的场合恰恰是「客户激活不了、来找客服」。
        raise FingerprintTooWeak(
            f"只取到 {len(可用)} 项硬件标识"
            f"（{'、'.join(部件中文名[键] for 键 in 可用) or '一项都没有'}），"
            f"至少要 {最少分量} 项才敢判定是不是同一台机器"
        )

    命中 = _查同一台(conn, 分量)
    macs = json.dumps(list(mac_list), ensure_ascii=False)

    if 命中 is not None:
        conn.execute(
            f"""UPDATE machines
                   SET {分量列[0]} = COALESCE(?, {分量列[0]}),
                       {分量列[1]} = COALESCE(?, {分量列[1]}),
                       {分量列[2]} = COALESCE(?, {分量列[2]}),
                       mac_list = ?, last_seen = ?
                 WHERE machine_id = ?""",
            (*(分量[键] for 键 in 分量键), macs, now, 命中),
        )
        conn.commit()
        return 命中, False

    mid = str(uuid.uuid4())
    conn.execute(
        f"""INSERT INTO machines
                (machine_id, {', '.join(分量列)}, mac_list, first_seen, last_seen)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (mid, *(分量[键] for 键 in 分量键), macs, now, now),
    )
    conn.commit()
    return mid, True


def _查同一台(conn: sqlite3.Connection, 分量: dict) -> str | None:
    """相同分量数 ≥ `最少分量` 的那台机器；没有就 ``None``。

    **每一项都用 `CASE WHEN ? IS NOT NULL AND 列 = ? THEN 1 ELSE 0 END`。**
    两半都是必须的：`? IS NOT NULL` 让本次读不到的那一项不计入相同数（而不是
    拿 NULL 去凑），`CASE` 让每一项**永远只产出 0 或 1**——不能靠 `AND` 的三值
    逻辑，它在「库里 NULL、参数有值」时会产出 NULL 并污染整个求和。详见模块
    说明里那张真值表，那是 2026-09-04 一个真 bug 的成因。

    `ORDER BY first_seen`：理论上不该有两台同时命中（那意味着数据已经脏了），
    但真出现时**必须给出确定的那一条**——没有 `ORDER BY` 时 SQLite 返回哪一行
    是不保证的，于是同一台机器可能这次认到 A、下次认到 B，来回横跳、每次都
    扣一天。挑最早出现的那台是任意但**稳定**的选择，而稳定才是这里要的。

    多台命中时记一条告警：docstring 里说「那意味着数据已经脏了」，可要是不说
    出来，这种脏数据就永远没人发现——而「这台机器以前见过吗」直接决定要不要
    扣客户的钱。不报错是有意的（报错会让客户激活不了），但不能连声都不吭。
    """
    条件 = " + ".join(
        # **必须求值成 0 或 1，不能是 NULL。** `(列 = ? AND ? IS NOT NULL)` 在
        # 「库里 NULL、参数有值」时求值为 NULL（`NULL AND TRUE = NULL`），而
        # NULL 会把整个 `+` 求和污染掉、让整行被排除——见模块说明那张表。
        f"(CASE WHEN ? IS NOT NULL AND {列} = ? THEN 1 ELSE 0 END)"
        for 列 in 分量列
    )
    参数: list = []
    for 键 in 分量键:
        参数 += [分量[键], 分量[键]]
    行组 = conn.execute(
        f"SELECT machine_id FROM machines WHERE {条件} >= ? ORDER BY first_seen",
        (*参数, 最少分量),
    ).fetchall()
    if not 行组:
        return None
    if len(行组) > 1:
        logger.warning(
            "同一份指纹同时命中 %s 台机器（%s），说明库里已有脏数据。"
            "按 first_seen 取最早的那台继续，请人工核对——"
            "这一判定直接决定要不要按换机扣客户一天",
            len(行组),
            "、".join(r["machine_id"] for r in 行组),
        )
    return 行组[0]["machine_id"]

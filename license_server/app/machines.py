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

## `NULL` 不参与比对

SQL 里 `NULL = NULL` 本来就是 NULL（假），但这里显式写出来——这条错了的
后果最大：所有「取不到 disk」的机器会因为「都是 NULL」而两两相似度 +1，
凑够两项就撞成一台，而日志上看不出任何异常。

## 命中之后要把变了的那一项写回去

不写回的话，**第二次**重装系统就会被误判成换机：第一次重装靠 board+disk
认了出来，但库里仍存着旧 guid；第二次重装 guid 又变一次，与库里那个旧值
仍然对不上——凑不够两项，当场判成新机器、扣客户 1 天，而客户什么都没做错。

反过来，**本次读不到的那一项不许把库里的抹成空**（用 `COALESCE`）：某一项
偶发读取失败不代表它没了，抹掉会让这台机器的可用分量永久少一个。
"""
from __future__ import annotations

import json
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
        raise FingerprintTooWeak(
            f"只取到 {len(可用)} 项指纹（{'、'.join(可用) or '一项都没有'}），"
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

    **每一项都写成 `(列 = ? AND ? IS NOT NULL)`**，后半句是必须的：本次读不到
    的那一项要**不计入**相同数，而不是拿 NULL 去凑。SQLite 里 `NULL = ?` 求值
    为 NULL、在 `+` 里当 0，看着也对——但那是靠三值逻辑的巧合，一旦有人把
    `=` 改成 `IS`，两台都缺同一项的机器就会撞在一起。写出来是为了让这个意图
    显式，而不是留给下一个人去推。

    `LIMIT 1`：理论上不该有两台同时命中（那意味着数据已经脏了）。真出现时
    取第一条，不比「随机挑一条」更糟，而报错会让客户激活不了——这里的取舍
    与别处一致：宁可让客户能用，把脏数据留给客服查。
    """
    条件 = " + ".join(f"({列} = ? AND ? IS NOT NULL)" for 列 in 分量列)
    参数: list = []
    for 键 in 分量键:
        参数 += [分量[键], 分量[键]]
    行 = conn.execute(
        f"SELECT machine_id FROM machines WHERE {条件} >= ? LIMIT 1",
        (*参数, 最少分量),
    ).fetchone()
    return 行["machine_id"] if 行 is not None else None

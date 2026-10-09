# -*- coding: utf-8 -*-
"""两个客户端接口。

**业务规则一律不写在这里**——到期日算式在 `licensing`，机器匹配在 `machines`。
这一层只做「解请求 → 查库 → 调纯函数 → 签名 → 组响应」，于是那些会算错钱的
地方全部留在能穷举测试的纯函数里。

**错误一律 200 + `{ok:false, error}`，不用 HTTP 状态码表达业务错误。**
客户端要按 `error` 分支显示不同的话，而 4xx/5xx 会跟真正的网络故障混在一起
——那两类的处置完全不同（一个要提示客户，一个要走断网宽限）。

## 判定顺序：先过期，再换机

一张已经过期的卡被另一台机器「激活」时，必须**什么都不改**就回 expired。
反过来（先换机再判过期）会一次做错三件事：合法持卡的那台机器莫名其妙被踢
（它的心跳从此报 kicked）、过期的卡还要再扣一天、失败的请求留下不可逆的副作用。
`test_过期的卡不许被抢走_也不许扣天` 钉着这个顺序——注意 `test_过期的卡报_expired`
用的是同一台机器，两种顺序都能过，**它验不到这件事**。

**「什么都不改」连 `machines` 那一笔也算在内**，所以过期判定要排在
`machines.resolve()` **前面**：那个函数自己会 `commit()`，排在它后面的话，一次
注定失败的激活仍然会插一条从未绑定成功的孤儿机器记录；更糟的是，这份指纹要是
恰好命中了**别的卡**绑着的那台机器，还会顺手改掉那台的 `last_seen`／`mac_list`。
（2026-09-04 评审发现——当时这段文字已经这么写着，而代码不是这么做的。）

代价是「过期」现在压过「指纹太弱」。这个方向是对的：「授权已到期，续费后可
继续使用」是使用者当场能做的事，而「读不出硬件标识」会把人引去找卖家。

## 写入包在 `with conn:` 里

`app.state.conn` 是**长驻的单个连接**。这段里目前没有会抛的语句，但真抛了的话
半截写入会停在未提交的事务里，**被下一个毫不相干的请求的 `commit()` 顺带提交**
——那种错账查起来毫无头绪。`with conn:` 成功自动提交、异常自动回滚。
"""
from __future__ import annotations

import datetime as dt
import json
import secrets

from fastapi import APIRouter, Request

from license_protocol import PROTOCOL_VERSION, errors
from app import codes, licensing, machines, releases, signing

router = APIRouter()
UTC = dt.timezone.utc


def _fail(code: str) -> dict:
    return {"ok": False, "error": code, "message": errors.describe(code)}


def _ok(request: Request, payload: dict) -> dict:
    return {"ok": True, "payload": payload, "sig": signing.sign(payload, request.app.state.key)}


def _来源ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _授权载荷(request: Request, code: str, lic, act) -> dict:
    return {
        "protocol": PROTOCOL_VERSION,
        "code": code,
        "machine_id": act["machine_id"],
        "tier": lic["tier"],
        "days": lic["days"],
        "expires_at": act["expires_at"],
        "issued_at": dt.datetime.now(UTC).isoformat(),
        # 随机而不是从时间戳推出来的：nonce 进签名载荷，可预测的 nonce 等于
        # 让人算得出下一份载荷长什么样。它不贵，没有理由省。
        "nonce": secrets.token_hex(8),
        "policy": {
            "heartbeat_min": request.app.state.heartbeat_min,
            "grace_hours": request.app.state.grace_hours,
        },
    }


@router.post("/api/activate")
async def activate(request: Request) -> dict:
    body = await request.json()
    conn = request.app.state.conn
    now = dt.datetime.now(UTC)

    if not codes.check_digit_ok(body.get("code")):
        return _fail(errors.INVALID_CODE)
    code = str(body["code"]).strip().upper()

    lic = conn.execute("SELECT * FROM licenses WHERE code=?", (code,)).fetchone()
    if lic is None:
        return _fail(errors.CODE_NOT_FOUND)
    if lic["status"] == "revoked":
        return _fail(errors.CODE_REVOKED)
    if lic["status"] == "exchanged":
        return _fail(errors.CODE_EXCHANGED)

    act = conn.execute("SELECT * FROM activations WHERE code=?", (code,)).fetchone()
    到期 = dt.datetime.fromisoformat(act["expires_at"]) if act else None

    # 先判过期，再谈机器——`machines.resolve()` 自己会 commit（见模块说明）。
    if 到期 is not None and licensing.is_expired(到期, now):
        return _fail(errors.EXPIRED)

    try:
        mid, _新 = machines.resolve(conn, body.get("fp") or {}, body.get("mac_list") or (), now.isoformat())
    except machines.FingerprintTooWeak:
        return _fail(errors.FINGERPRINT_TOO_WEAK)

    扣 = 0
    with conn:
        if act is None:
            到期 = licensing.first_activation(lic["days"], now, lic["months"])
            conn.execute(
                "INSERT INTO activations(code,machine_id,first_activated_at,expires_at)"
                " VALUES(?,?,?,?)",
                (code, mid, now.isoformat(), 到期.isoformat()),
            )
            conn.execute("UPDATE licenses SET status='active' WHERE code=?", (code,))
        elif act["machine_id"] != mid:
            # spec 2.1：不分新旧机器，只要绑定目标变了就扣 1 天。
            扣 = 1
            到期 = licensing.on_switch(到期)
            conn.execute(
                """UPDATE activations SET machine_id=?, expires_at=?,
                       switch_count=switch_count+1, days_charged=days_charged+1
                   WHERE code=?""",
                (mid, 到期.isoformat(), code),
            )

        conn.execute(
            "INSERT INTO bind_history(code,machine_id,bound_at,days_charged,ip,mac_list,app_version)"
            " VALUES(?,?,?,?,?,?,?)",
            (code, mid, now.isoformat(), 扣, _来源ip(request),
             json.dumps(body.get("mac_list") or [], ensure_ascii=False), body.get("app_version")),
        )
        conn.execute(
            "UPDATE activations SET last_seen_at=?, last_ip=? WHERE code=?",
            (now.isoformat(), _来源ip(request), code),
        )

    act = conn.execute("SELECT * FROM activations WHERE code=?", (code,)).fetchone()
    return _ok(request, _授权载荷(request, code, lic, act))


@router.post("/api/check")
async def check(request: Request) -> dict:
    """打开软件、按 F8、心跳三处共用。**不改变绑定。**"""
    body = await request.json()
    conn = request.app.state.conn
    now = dt.datetime.now(UTC)
    code = str(body.get("code") or "").strip().upper()

    lic = conn.execute("SELECT * FROM licenses WHERE code=?", (code,)).fetchone()
    act = conn.execute("SELECT * FROM activations WHERE code=?", (code,)).fetchone()
    if lic is None or act is None:
        return _fail(errors.CODE_NOT_FOUND)
    if lic["status"] == "revoked":
        return _fail(errors.CODE_REVOKED)
    if act["machine_id"] != body.get("machine_id"):
        return _fail(errors.KICKED)
    if licensing.is_expired(dt.datetime.fromisoformat(act["expires_at"]), now):
        return _fail(errors.EXPIRED)

    with conn:
        conn.execute(
            "UPDATE activations SET last_seen_at=?, last_ip=? WHERE code=?",
            (now.isoformat(), _来源ip(request), code),
        )
    return _ok(request, _授权载荷(request, code, lic, act))


@router.get("/api/latest")
async def latest(request: Request) -> dict:
    """最新发布的版本（版本号、下载链接、sha256、大小、更新说明），整份带签名。

    签名是为了**客户端敢照着下载**：链接与 sha256 都在被签的载荷里，中间人或被换掉的
    文件服务器都改不了它们。不需要卡密——版本号不是秘密，没激活的人也该知道有新版。
    """
    row = releases.latest(request.app.state.conn)
    if row is None:
        return _fail(errors.NO_RELEASE)
    return _ok(request, {
        "protocol": PROTOCOL_VERSION,
        "version": row["version"],
        "url": row["url"],
        "sha256": row["sha256"],
        "size": row["size"],
        "notes": row["notes"],
        "published_at": row["published_at"],
        "issued_at": dt.datetime.now(UTC).isoformat(),
        "nonce": secrets.token_hex(8),
    })

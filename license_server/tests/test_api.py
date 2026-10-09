# -*- coding: utf-8 -*-
"""两个接口的端到端行为，以及「客户端验得过服务端签的名」。

**最后那条是这一期最要紧的一条测试**：协议规范化两边只要差一个字节，签名就
永远验不过，而两边打印出来的数据肉眼一模一样。所以这里直接 import 客户端的
`verify` 去验服务端签出来的东西——两边共用 `license_protocol` 这件事，靠它钉住。
"""
from __future__ import annotations

import base64
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from app import api, codes, db, main

私钥 = base64.b64encode(b"\x01" * 32).decode()
指纹 = {"board": "B1", "disk": "D1", "guid": "G1"}
另一台 = {"board": "X", "disk": "Y", "guid": "Z"}
UTC = dt.timezone.utc


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LICENSE_PRIVATE_KEY", 私钥)
    monkeypatch.setenv("LICENSE_DB", str(tmp_path / "t.db"))
    app = main.create_app()
    return TestClient(app)


def _库(client):
    return db.connect(client.app.state.db_path)


def _发卡(client, days=30, tier="月卡") -> str:
    conn = _库(client)
    code = codes.make_code()
    conn.execute(
        "INSERT INTO licenses(code,tier,days,batch,status,created_at)"
        " VALUES(?,?,?,'t','unused',?)",
        (code, tier, days, dt.datetime.now(UTC).isoformat()),
    )
    conn.commit()
    return code


def _激活(client, code, fp=None):
    return client.post("/api/activate", json={
        "protocol": 1, "code": code, "fp": fp or 指纹,
        "mac_list": ["AA"], "app_version": "1.4.0",
    })


def _改到期(client, code, 到期: dt.datetime) -> str:
    conn = _库(client)
    conn.execute("UPDATE activations SET expires_at=? WHERE code=?", (到期.isoformat(), code))
    conn.commit()
    return 到期.isoformat()


def test_首次激活成功并返回到期日(client):
    r = _激活(client, _发卡(client))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["payload"]["tier"] == "月卡"
    assert body["payload"]["machine_id"]


def test_校验位不对当场拒绝_不查库(client):
    """**别用全 A**：`XLZS-AAAA-AAAA-AAAA` 的校验位算出来正好是 `A`，它是合法的，
    那条测试会走到「查库没找到」而不是「校验位不对」——名字说的和测的不是一回事。
    末位改成 `B` 才真的非法。
    """
    r = _激活(client, "XLZS-AAAA-AAAA-AAAB")
    assert r.json()["error"] == "invalid_code"


def test_不存在的卡报_code_not_found(client):
    r = _激活(client, codes.make_code())
    assert r.json()["error"] == "code_not_found"


def test_同一台机器重复激活不扣天(client):
    code = _发卡(client)
    一 = _激活(client, code).json()["payload"]["expires_at"]
    二 = _激活(client, code).json()["payload"]["expires_at"]
    assert 一 == 二


def test_换到另一台机器扣一天(client):
    code = _发卡(client)
    一 = dt.datetime.fromisoformat(_激活(client, code).json()["payload"]["expires_at"])
    二 = dt.datetime.fromisoformat(
        _激活(client, code, 另一台).json()["payload"]["expires_at"]
    )
    assert (一 - 二) == dt.timedelta(days=1)


def test_指纹不够两项拒绝激活(client):
    r = _激活(client, _发卡(client), {"board": "B", "disk": None, "guid": None})
    assert r.json()["error"] == "fingerprint_too_weak"


def test_check_不改变绑定(client):
    code = _发卡(client)
    mid = _激活(client, code).json()["payload"]["machine_id"]
    一 = _激活(client, code).json()["payload"]["expires_at"]

    r = client.post("/api/check", json={
        "protocol": 1, "code": code, "machine_id": mid, "fp": 指纹,
        "mac_list": [], "app_version": "1.4.0", "purpose": "heartbeat",
    })
    assert r.json()["ok"] is True
    assert r.json()["payload"]["expires_at"] == 一


def test_被抢走之后原机器_check_报_kicked(client):
    """这就是「同时只能开一个」的落地方式——旧机器靠心跳得知自己被踢。"""
    code = _发卡(client)
    旧 = _激活(client, code).json()["payload"]["machine_id"]
    _激活(client, code, 另一台)

    r = client.post("/api/check", json={
        "protocol": 1, "code": code, "machine_id": 旧, "fp": 指纹,
        "mac_list": [], "app_version": "1.4.0", "purpose": "heartbeat",
    })
    assert r.json()["error"] == "kicked"


def test_过期的卡报_expired(client):
    """计划里这条写的是 `_发卡(client, days=0)`——Task 5 之后 0 天当场被拒
    （它不是合法卡片），而这条测试真正要造的过期状态靠下面那句改到期日就够了，
    发卡那一步用几天根本不影响它。
    """
    code = _发卡(client)
    _激活(client, code)
    _改到期(client, code, dt.datetime.now(UTC) - dt.timedelta(days=1))

    assert _激活(client, code).json()["error"] == "expired"


def test_过期的卡不许被抢走_也不许扣天(client):
    """**先判过期，再谈换机。** 反过来写的话，一张已经过期的卡被另一台机器
    「激活」时会先把绑定抢过去、扣掉一天、再报 expired——三件事都错：

    - 合法持卡的那台机器**莫名其妙被踢**（它的心跳从此报 kicked），而这次
      激活其实什么都没成功；
    - 一张已经过期的卡还要再扣一天，账面上说不通；
    - 失败的请求留下了不可逆的副作用。

    上面那条 `test_过期的卡报_expired` 用的是同一台机器，两种顺序都能过——
    **它验不到这件事**，所以要有这一条。
    """
    code = _发卡(client)
    旧 = _激活(client, code).json()["payload"]["machine_id"]
    过去 = _改到期(client, code, dt.datetime.now(UTC) - dt.timedelta(days=1))

    assert _激活(client, code, 另一台).json()["error"] == "expired"

    行 = _库(client).execute("SELECT * FROM activations WHERE code=?", (code,)).fetchone()
    assert 行["machine_id"] == 旧, "过期的卡被另一台抢走了"
    assert 行["expires_at"] == 过去, "过期的卡还被扣了天"
    assert 行["days_charged"] == 0
    assert 行["switch_count"] == 0


def test_过期的卡连机器都不该被记一笔(client):
    """**「什么都不改」得是真的**——`machines.resolve()` 会自己 commit。

    它排在过期判定前面的话，一次注定失败的激活仍然会往 `machines` 里插一条
    从未绑定成功的孤儿记录；更糟的是，这份指纹要是恰好命中了**别的卡**已经
    绑着的那台机器，还会顺手改掉那台的 `last_seen`／`mac_list`。

    业务上不扣钱，但模块 docstring 白纸黑字写着「什么都不改」——而本项目已经
    因为一句写错的 docstring 出过一个 Critical。（2026-09-04 评审发现）
    """
    code = _发卡(client)
    _激活(client, code)
    _改到期(client, code, dt.datetime.now(UTC) - dt.timedelta(days=1))
    台数 = _库(client).execute("SELECT COUNT(*) c FROM machines").fetchone()["c"]

    assert _激活(client, code, 另一台).json()["error"] == "expired"

    assert _库(client).execute("SELECT COUNT(*) c FROM machines").fetchone()["c"] == 台数


def test_写到一半抛异常_下一个请求不会把它顺带提交(client, monkeypatch):
    """`app.state.conn` 是**长驻的单个连接**，所以「没提交」不等于「没发生」。

    半截写入会停在那个连接**未提交的事务**里，然后被**下一个毫不相干的请求**的
    提交顺带带走——那一笔既没人知道它存在，也查不出它是谁写的。
    `with conn:` 异常时自动回滚。

    **第二个请求是这条测试的关键。** 只做「抛异常之后查一下库里有没有」是验不到
    的：那时半截写入本来就还没提交，另一个连接怎么查都看不见，于是有没有回滚
    这件事完全没被区分开——实测把 `with conn:` 换成裸 `commit()`，那种写法照样
    全绿。

    引爆点选 `_来源ip`：它在 activations 那句 INSERT **之后**、bind_history 那句
    之前被调用，正好落在写入块中间。
    """
    坏卡 = _发卡(client)
    好卡 = _发卡(client)
    monkeypatch.setattr(api, "_来源ip", lambda request: 1 / 0)

    with pytest.raises(ZeroDivisionError):
        _激活(client, 坏卡)

    monkeypatch.undo()                       # 让下一个请求能正常走完并提交
    assert _激活(client, 好卡).json()["ok"] is True

    剩 = _库(client).execute(
        "SELECT COUNT(*) c FROM activations WHERE code=?", (坏卡,)
    ).fetchone()["c"]
    assert 剩 == 0, "上一笔半截写入被这次提交顺带带走了"


def test_已经换成新卡的旧卡报_code_exchanged(client):
    """与「作废」分开说：一个要去联系卖家，一个要去用新那张。"""
    code = _发卡(client)
    conn = _库(client)
    conn.execute("UPDATE licenses SET status='exchanged' WHERE code=?", (code,))
    conn.commit()

    assert _激活(client, code).json()["error"] == "code_exchanged"


def test_check_不存在的卡报_code_not_found(client):
    """`check` 那条路上四个 `_fail` 分支原先只有 `kicked` 有测试守着。

    分支本身当时就是对的（人工验过），但**判断顺序或者提前 return 一旦被改动，
    没有任何测试会红**——而心跳每小时走一次这条路。
    """
    r = client.post("/api/check", json={
        "protocol": 1, "code": codes.make_code(), "machine_id": "M",
        "fp": 指纹, "mac_list": [], "app_version": "1.4.0", "purpose": "heartbeat",
    })
    assert r.json()["error"] == "code_not_found"


def test_check_还没激活过的卡也报_code_not_found(client):
    """卡存在但没有 activations 行——查得到卡、查不到绑定。"""
    code = _发卡(client)

    r = client.post("/api/check", json={
        "protocol": 1, "code": code, "machine_id": "M",
        "fp": 指纹, "mac_list": [], "app_version": "1.4.0", "purpose": "heartbeat",
    })
    assert r.json()["error"] == "code_not_found"


def test_check_作废的卡报_code_revoked(client):
    """作废要能**当场把正在跑的那台停下来**，靠的就是这条心跳分支。"""
    code = _发卡(client)
    mid = _激活(client, code).json()["payload"]["machine_id"]
    conn = _库(client)
    conn.execute("UPDATE licenses SET status='revoked' WHERE code=?", (code,))
    conn.commit()

    r = client.post("/api/check", json={
        "protocol": 1, "code": code, "machine_id": mid,
        "fp": 指纹, "mac_list": [], "app_version": "1.4.0", "purpose": "heartbeat",
    })
    assert r.json()["error"] == "code_revoked"


def test_check_到期之后报_expired(client):
    code = _发卡(client)
    mid = _激活(client, code).json()["payload"]["machine_id"]
    _改到期(client, code, dt.datetime.now(UTC) - dt.timedelta(seconds=1))

    r = client.post("/api/check", json={
        "protocol": 1, "code": code, "machine_id": mid,
        "fp": 指纹, "mac_list": [], "app_version": "1.4.0", "purpose": "heartbeat",
    })
    assert r.json()["error"] == "expired"


def test_作废的卡报_code_revoked(client):
    code = _发卡(client)
    conn = _库(client)
    conn.execute("UPDATE licenses SET status='revoked' WHERE code=?", (code,))
    conn.commit()

    assert _激活(client, code).json()["error"] == "code_revoked"


def test_每次激活都写一条换机记录(client):
    code = _发卡(client)
    _激活(client, code)
    _激活(client, code, 另一台)
    行 = _库(client).execute("SELECT * FROM bind_history WHERE code=?", (code,)).fetchall()
    assert len(行) == 2
    assert 行[1]["days_charged"] == 1


def test_客户端验得过服务端签的名(client):
    """**这一期最要紧的一条。** 规范化差一个字节，签名就永远验不过，而两边
    打印出来的数据肉眼一模一样。用客户端那个 `verify` 直接验，靠它钉住
    「两边 import 的是同一份 `license_protocol`」。
    """
    import base64 as b64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from wechat_helper.license import verify

    body = _激活(client, _发卡(client)).json()
    priv = Ed25519PrivateKey.from_private_bytes(b64.b64decode(私钥))

    assert verify.verify_payload(body["payload"], body["sig"], public_key=priv.public_key())


def test_签名保护到期日_改了就验不过(client):
    import base64 as b64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from wechat_helper.license import verify

    body = _激活(client, _发卡(client)).json()
    priv = Ed25519PrivateKey.from_private_bytes(b64.b64decode(私钥))
    改过 = dict(body["payload"], expires_at="2099-01-01T00:00:00+00:00")

    assert not verify.verify_payload(改过, body["sig"], public_key=priv.public_key())


def test_下发的策略来自环境变量_不是编译进去的(client, monkeypatch):
    """spec 2.3：心跳间隔与断网宽限**服务端下发**。编译进 exe 的话，上线后想调
    就得重新打包发新版，而这两个数正是最可能要调的。
    """
    monkeypatch.setenv("LICENSE_HEARTBEAT_MIN", "17")
    monkeypatch.setenv("LICENSE_GRACE_HOURS", "5")
    另起 = TestClient(main.create_app())

    策略 = _激活(另起, _发卡(另起)).json()["payload"]["policy"]
    assert 策略 == {"heartbeat_min": 17, "grace_hours": 5}


def test_没有私钥就起不来(monkeypatch, tmp_path):
    """**宁可起不来，也不要起来了却签不出有效签名。**

    默默降级（比如临时造一把钥匙）的后果是：服务照常回 200、客户端一律验不过，
    表现是「所有人都激活不了」，而服务端日志一切正常。
    """
    monkeypatch.delenv("LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("LICENSE_DB", str(tmp_path / "t.db"))
    with pytest.raises(RuntimeError, match="LICENSE_PRIVATE_KEY"):
        main.create_app()


def test_每次响应的_nonce_都不同(client):
    """nonce 进签名载荷，两次相同就意味着同一份签名能被原样重放。

    这条只证明「不是常量」，证明不了不可预测——所以实现里用 `secrets`，
    而不是拿时间戳去凑一个看着像随机数的东西。
    """
    code = _发卡(client)
    一 = _激活(client, code).json()["payload"]["nonce"]
    二 = _激活(client, code).json()["payload"]["nonce"]
    assert 一 != 二
    assert 一


def test_模块层没有现成的_app_对象():
    """Ruling R1：用 `uvicorn --factory app.main:create_app` 起服务。

    模块层写 `app = create_app()` 的话，**import 这个模块就会连库、读私钥**——
    测试收集阶段、`--help`、任何工具链的一次 import 都会触发，而在没有环境变量
    的机器上那是直接崩在 import 上，报错点与真正的原因隔着十万八千里。
    """
    assert not hasattr(main, "app"), "模块层不许有现成的 app（见 R1）"


# ---------------------------------------------------------------- 最新版本

def _登记(client, version="2.10.8", url="https://f.example/x.zip"):
    from app import releases

    releases.publish(_库(client), version=version, url=url, sha256="a" * 64, size=123, notes="说明")


def test_没登记过版本报_no_release(client):
    r = client.get("/api/latest").json()
    assert r["ok"] is False and r["error"] == "no_release"


def test_最新版本按数字比且客户端验得过签名(client):
    from wechat_helper.license import verify

    _登记(client, "2.9.9")
    _登记(client, "2.10.8")
    r = client.get("/api/latest").json()
    assert r["ok"] and r["payload"]["version"] == "2.10.8"
    key = client.app.state.key.public_key()
    assert verify.verify_payload(r["payload"], r["sig"], public_key=key)


def test_登记校验输入():
    import pytest

    from app import db, releases

    conn = db.connect(":memory:")
    ok = dict(version="1.2.3", url="https://x/y.zip", sha256="b" * 64, size=1)
    for bad in (dict(version="1.2"), dict(url="http://x/y.zip"), dict(sha256="zz"), dict(size=0)):
        with pytest.raises(ValueError):
            releases.publish(conn, **{**ok, **bad})
    releases.publish(conn, **ok)
    releases.publish(conn, **{**ok, "size": 2})
    assert releases.latest(conn)["size"] == 2



def test_季卡激活后到期日是三个月后的同一天(client):
    conn = _库(client)
    code = codes.make_code()
    conn.execute(
        "INSERT INTO licenses(code,tier,days,months,batch,status,created_at) VALUES(?,?,?,?,?,?,?)",
        (code, "季卡", 90, 3, "t", "unused", dt.datetime.now(UTC).isoformat()),
    )
    conn.commit()
    r = _激活(client, code).json()
    assert r["ok"]
    到期 = dt.datetime.fromisoformat(r["payload"]["expires_at"])
    现在 = dt.datetime.now(UTC)
    assert 到期.astimezone(dt.timezone(dt.timedelta(hours=8))).day in (现在.astimezone(dt.timezone(dt.timedelta(hours=8))).day, 28, 29, 30)
    assert 89 <= (到期 - 现在).days <= 93

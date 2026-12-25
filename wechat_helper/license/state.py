# -*- coding: utf-8 -*-
"""授权状态机。**纯逻辑**：不联网、不读盘、不看系统时间。

全部输入由参数给（缓存、服务器答复、现在几点、验签函数），所以它能被穷举地测
——而四个状态 × 三种输入来源交叉，正是最容易出错的地方。

## 一条贯穿的取舍：联不上 ≠ 没授权

网络故障与「服务器说你不行」处置完全相反：前者继续跑（挂机的前提是人不在
电脑前），后者停手。混成一句话会把排查引向完全错误的方向——与项目里
「气泡没认出来 / 点了入口没进去不能共用一句话」是同一条。

## 这里的每一条都得**不抛**

输入有三个来源：服务器的响应、本地缓存文件、**有人手改过的**本地缓存文件。
最后一种不是罕见情况。抛异常的后果是界面连打不开——而那时使用者连「重新
激活」这条唯一的出路都走不了。所以时刻一律走 `parse_aware`（裸时刻返回
`None`，见那个模块），`policy` 取值一律容忍它根本不是字典。
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import Enum

from license_protocol import errors
from license_protocol.timeutil import parse_aware
from wechat_helper.license.verify import verify_payload

#: 服务端下发的宽限时长会被钳进这个区间。配错一个大数会让所有客户端永久
#: 离线可用，配错一个小数会让所有人一断网就停——而断网是常态。
宽限上下限 = (1, 168)

#: 服务端没给（或者给了个读不出来的值）时按这个算。
默认宽限小时 = 24


class LicenseStatus(Enum):
    未激活 = "未激活"
    有效 = "有效"
    宽限中 = "宽限中"
    失效 = "失效"


@dataclass(frozen=True)
class Decision:
    status: LicenseStatus
    reason: str
    payload: dict | None = None
    error_code: str | None = None

    @property
    def can_run(self) -> bool:
        """能不能按 F8 开跑。

        **宽限中也能跑**——断网正是这套宽限机制存在的全部理由，漏掉它的表现
        是「一断网就按不动 F8」。
        """
        return self.status in (LicenseStatus.有效, LicenseStatus.宽限中)


def _宽限小时(payload: dict) -> int:
    policy = payload.get("policy")
    raw = policy.get("grace_hours", 默认宽限小时) if isinstance(policy, dict) else 默认宽限小时
    try:
        小时 = int(raw)
    except (TypeError, ValueError):
        小时 = 默认宽限小时
    return max(宽限上下限[0], min(宽限上下限[1], 小时))


def decide(cached, reply, now: dt.datetime, *, verifier=None) -> Decision:
    """算出当前授权状态。`verifier` 只给测试注入用。"""
    verify = verifier or verify_payload

    # 1. 服务器给了明确答复——它是权威，缓存让路。
    if reply is not None:
        if reply.get("ok"):
            payload = reply.get("payload") or {}
            if not verify(payload, reply.get("sig") or ""):
                return Decision(
                    LicenseStatus.失效,
                    "服务器返回的授权签名不对——可能是网络被劫持，请检查网络环境",
                )
            # **服务器说 ok 也要自己核一遍到期**：签名只证明这份载荷是真的，不证明
            # 它没过期——被录下来重放的旧答复（改 hosts 指向假服务器）签名照样对。
            到期 = parse_aware(payload.get("expires_at"))
            if 到期 is not None and now > 到期:
                return Decision(
                    LicenseStatus.失效,
                    errors.describe(errors.EXPIRED),
                    error_code=errors.EXPIRED,
                )
            return Decision(LicenseStatus.有效, "授权有效", payload)
        码 = reply.get("error") or ""
        return Decision(LicenseStatus.失效, errors.describe(码), error_code=码)

    # 2. 联不上服务器。没缓存就是没激活过。
    if not cached:
        return Decision(LicenseStatus.未激活, "请输入激活码激活后使用")

    payload = cached.get("payload") or {}
    if not verify(payload, cached.get("sig") or ""):
        return Decision(LicenseStatus.失效, "本地授权已损坏，请重新激活")

    到期 = parse_aware(payload.get("expires_at"))
    签发 = parse_aware(payload.get("issued_at"))
    if 到期 is None or 签发 is None:
        return Decision(LicenseStatus.失效, "本地授权读不出来，请重新激活")

    # **到期优先于断网**：两个原因同时成立时报「到期」——那才是使用者要去做的事。
    if now > 到期:
        return Decision(
            LicenseStatus.失效, errors.describe(errors.EXPIRED), error_code=errors.EXPIRED
        )

    if now < 签发:
        # 时钟被调回去了。断网宽限本来就是靠时间算的，这时不能放行。
        return Decision(
            LicenseStatus.失效,
            "本机时间早于授权签发时间，请把系统时间调回正确值后重试",
        )

    宽限 = dt.timedelta(hours=_宽限小时(payload))
    已过 = now - 签发
    if 已过 > 宽限:
        return Decision(
            LicenseStatus.失效,
            f"已经 {int(已过.total_seconds() // 3600)} 小时联不上授权服务器，"
            "请检查网络后重新打开软件",
        )

    剩 = int((宽限 - 已过).total_seconds() // 3600)
    return Decision(
        LicenseStatus.宽限中,
        f"暂时联不上授权服务器，还能继续使用约 {剩} 小时",
        payload,
    )

# -*- coding: utf-8 -*-
"""把状态机、缓存、网络三样接起来的薄壳。界面只跟它打交道。

**授权只在打包版生效**（`enabled()`）。理由与 `expiry.py` 一字不差：漏掉这半
的后果是某天全套单测因为没网而集体变红，而那一天没有任何代码改动。

## 缓存什么时候清

分界线是「这份缓存是不是永久作废了」，不是「这次请求成不成功」：

- **被踢／被作废／被换卡**——服务端的明确且不可逆的动作。不清的话，下次断网
  启动会拿作废前那份缓存再跑满一整个宽限期，而那正是这三种状态各自要防的事。
- **到期不清**——它是正常状态，界面还要靠它说清「哪张卡、什么时候到的期」。
- **`code_not_found` 也不清**，而且理由与上面三条**相反**：那多半是服务端出了
  状况（还原了旧库、连错了库），不是使用者做错了什么。那种时候把人家本地唯一
  的凭据删掉，等于让一次服务端事故变成一堆「要重新激活」的售后。
"""
from __future__ import annotations

import datetime as dt
import logging

from license_protocol import errors
from wechat_helper.license import state, trial_auto
from wechat_helper.paths import is_frozen

logger = logging.getLogger(__name__)

#: 收到这几个错误码就把本地缓存清掉——它们都表示「这份绑定永久作废了」。
#: 与 `EXPIRED`／`CODE_NOT_FOUND` 刻意分开，见模块说明。
作废类错误 = frozenset({errors.KICKED, errors.CODE_REVOKED, errors.CODE_EXCHANGED})


def enabled() -> bool:
    """要不要查授权。源码模式一律不查——见模块说明。"""
    return is_frozen()


class LicenseGate:
    def __init__(self, *, client, store, fingerprint, app_version, clock=None, verifier=None):
        self._client = client
        self._store = store
        self._fp = fingerprint
        self._version = app_version
        self._clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
        self._verifier = verifier

    def _判(self, reply) -> state.Decision:
        return state.decide(
            self._store.load(), reply, self._clock(), verifier=self._verifier
        )

    def _记下(self, reply) -> None:
        """把这次成功的答复写进缓存。

        **每次成功都要写**，不只是激活那一次：`issued_at` 是断网宽限的起算点，
        只在激活时写的话，挂机跑上一个月之后一断网就立刻失效。
        """
        self._store.save(reply["payload"], reply["sig"], self._clock())

    def activate(self, code: str) -> state.Decision:
        """输入卡密激活。指纹不够两项时**本地就拒**，不白跑一趟网络。"""
        if self._fp.usable_count() < 2:
            return state.Decision(
                state.LicenseStatus.失效,
                errors.describe(errors.FINGERPRINT_TOO_WEAK),
                error_code=errors.FINGERPRINT_TOO_WEAK,
            )
        reply = self._client.activate(
            code, self._fp.as_payload(), self._fp.mac_list, self._version
        )
        d = self._判(reply)
        if d.status is state.LicenseStatus.有效 and reply:
            self._记下(reply)
        return d

    def refresh(self, purpose: str) -> state.Decision:
        """打开软件（`open`）、按 F8（`start`）、心跳（`heartbeat`）三处共用。"""
        cached = self._store.load()
        # 免卡试用包：**从没激活过**（本地没有授权缓存）才走试用；激活过的授权
        # 到期了就是到期，不会退回试用。正式包里 `trial_auto.DAYS is None`，此处不触发。
        if cached is None and trial_auto.enabled():
            return trial_auto.evaluate(self._clock())
        payload = (cached or {}).get("payload") or {}
        code, mid = payload.get("code"), payload.get("machine_id")

        # 没有 code／machine_id 就没什么可查的，发出去也只会被判成 code_not_found。
        reply = None
        if code and mid:
            reply = self._client.check(
                code, mid, self._fp.as_payload(), self._fp.mac_list, self._version, purpose
            )

        d = self._判(reply)
        if reply is None and d.status is state.LicenseStatus.宽限中 \
                and self._store.clock_rolled_back(self._clock()):
            # 联不上服务器、本机时钟又比见过的最晚时刻还早：调回系统时间可以让
            # 断网宽限永远不过期，这里不放行。
            return state.Decision(
                state.LicenseStatus.失效,
                "本机时间早于上次联网时间，请把系统时间调回正确值并联网后重试",
            )
        if d.status is state.LicenseStatus.有效 and reply:
            self._记下(reply)
        elif d.error_code in 作废类错误:
            self._store.clear()
        return d


#: 授权服务地址。使用者 2026-10-04 定的：**后续所有客户端包都连这一台**，有测试钉着。
#:
#: **端口不能漏**：那台服务器的 443 被 xray 占着、8443 被 x-ui 占着，授权服务开在
#: 9443（服务端 `.env` 的 LICENSE_HTTPS_PORT）。漏了端口客户端会去连 443、撞上代理，
#: 表现是「所有人都激活不了，而且报的是网络错误」，那句提示会把排查引向使用者的网络。
SERVER_URL = "https://license.schome.vip:9443"


def build_default(app_version: str):
    """按默认配置装一台门；源码模式返回 ``None``。

    **返回 `None` 而不是一台「不查」的门**：一台假门会让调用方以为授权系统在跑，
    而它其实什么都不做——那种「看着有、其实没有」正是本项目反复吃亏的形态。
    调用方拿到 `None` 时走的是明确的源码模式分支。
    """
    if not enabled():
        return None

    from wechat_helper.license.client import LicenseClient
    from wechat_helper.license.fingerprint import collect
    from wechat_helper.license.store import LicenseStore
    from wechat_helper.paths import runtime_root

    return LicenseGate(
        client=LicenseClient(SERVER_URL),
        # 缓存跟着配置走（exe 外面），不进解包目录——否则每次启动都会被重建，
        # 表现是「激活过了，重启又要重新激活」。
        store=LicenseStore(runtime_root() / "config" / "授权.json"),
        fingerprint=collect(),
        app_version=app_version,
    )

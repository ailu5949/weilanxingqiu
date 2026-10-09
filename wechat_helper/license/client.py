# -*- coding: utf-8 -*-
"""授权服务的 HTTP 客户端。**绝不抛异常，联不上就返回 `None`。**

`CaptureLoopStep.run_once` 那条教训：漏出来的异常会让工作线程静默消失，表现是
「界面还显示运行中，但什么都不再发生」——比崩掉更难查。心跳线程同理。

**「联不上」与「服务器说你不行」必须分得开**：前者返回 `None`（状态机走断网
宽限），后者返回 `{"ok": false, "error": ...}`（状态机报明确原因）。混在一起
会让断网被当成授权失效，挂机整晚白挂。

**用标准库 `urllib`，不引 `requests`**：请求就是 POST 一个 JSON，多一个依赖
只是多一个打包坑、多一个杀软因素。

**`timeout` 一定要传下去**：`urlopen` 不给超时就是无限等，而心跳线程卡在那儿
的表现与上面那条教训一模一样——什么都不再发生，而且看不出来。
"""
from __future__ import annotations

import json
import logging
import urllib.request

from license_protocol import PROTOCOL_VERSION

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 8.0

ACTIVATE_PATH = "/api/activate"
CHECK_PATH = "/api/check"
LATEST_PATH = "/api/latest"


class LicenseClient:
    def __init__(self, base_url: str, *, timeout: float = DEFAULT_TIMEOUT, opener=None) -> None:
        # 末尾那条斜杠要去掉：配置里手写地址时最容易多打一个，而 `//api/activate`
        # 是 404，表现与「服务器挂了」一模一样（都返回 None、都走断网宽限）。
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._opener = opener or urllib.request.urlopen

    def _post(self, path: str, body: dict) -> dict | None:
        payload = dict(body, protocol=PROTOCOL_VERSION)
        req = urllib.request.Request(
            f"{self._base}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with self._opener(req, timeout=self._timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - 见模块说明，这里绝不抛
            logger.debug("授权服务联不上：%s", path, exc_info=True)
            return None
        return data if isinstance(data, dict) else None

    def latest(self) -> dict | None:
        """最新发布的版本记录（整份带服务器签名，验签在 `updater`）。联不上返回 None。"""
        req = urllib.request.Request(f"{self._base}{LATEST_PATH}", method="GET")
        try:
            with self._opener(req, timeout=self._timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - 与 `_post` 同一条：绝不抛
            logger.debug("版本信息联不上", exc_info=True)
            return None
        return data if isinstance(data, dict) else None

    def activate(self, code, fp, mac_list, app_version) -> dict | None:
        return self._post(ACTIVATE_PATH, {
            "code": code, "fp": fp, "mac_list": list(mac_list), "app_version": app_version,
        })

    def check(self, code, machine_id, fp, mac_list, app_version, purpose) -> dict | None:
        """打开软件、按 F8、心跳三处共用；`purpose` 只是给服务端日志用。

        **`machine_id` 必须带**：不带的话服务端一律判 kicked，而那句
        「这张卡已经在别的电脑上激活了」会把使用者直接引去找卖家。
        """
        return self._post(CHECK_PATH, {
            "code": code, "machine_id": machine_id, "fp": fp,
            "mac_list": list(mac_list), "app_version": app_version, "purpose": purpose,
        })

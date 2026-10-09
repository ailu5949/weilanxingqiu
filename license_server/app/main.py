# -*- coding: utf-8 -*-
"""FastAPI 装配。

心跳间隔与断网宽限**从环境变量读并下发给客户端**（spec 2.3）：编译进 exe 的话，
上线后想调就得重新打包发新版，而这两个数正是最可能要调的。

## 只有工厂，没有模块层的 `app`（Ruling R1）

起服务用 `uvicorn --factory app.main:create_app`。模块层写 `app = create_app()`
的话，**光是 import 这个模块就会连库、读私钥**——测试收集、`--help`、任何工具链
的一次 import 都会触发；在没有配好环境变量的机器上那是直接崩在 import 上，
报错点与真正的原因隔着十万八千里。有一条测试钉着这里不许出现 `app`。
"""
from __future__ import annotations

import os

from fastapi import FastAPI

from app import api, db, signing


def create_app() -> FastAPI:
    app = FastAPI(title="猫头鹰-蔚蓝助手授权服务")
    app.state.db_path = os.environ.get("LICENSE_DB", "license.db")
    app.state.conn = db.connect(app.state.db_path)
    app.state.key = signing.load_private_key()
    app.state.heartbeat_min = int(os.environ.get("LICENSE_HEARTBEAT_MIN", "60"))
    app.state.grace_hours = int(os.environ.get("LICENSE_GRACE_HOURS", "24"))
    app.include_router(api.router)
    return app

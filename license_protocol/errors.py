# -*- coding: utf-8 -*-
"""错误码 → 中文说明。

与 `wechat_helper.pause_reasons` 同一条纪律：**给使用者看的一律是中文说明**。
看到「这张卡已经在别的电脑上激活了」的人知道该去查是谁在用，看到 `KICKED`
的人得先去读代码。

码本身仍然存在，因为客户端要按码分支（到期 → 提示续费；被踢 → 提示查设备），
而按中文字符串分支迟早会因为改一个字而失效。
"""
from __future__ import annotations

INVALID_CODE = "invalid_code"
CODE_NOT_FOUND = "code_not_found"
CODE_REVOKED = "code_revoked"
CODE_EXCHANGED = "code_exchanged"
CODE_IN_USE = "code_in_use"
EXPIRED = "expired"
KICKED = "kicked"
FINGERPRINT_TOO_WEAK = "fingerprint_too_weak"
NO_RELEASE = "no_release"

_说明 = {
    INVALID_CODE: "激活码格式不对，请检查有没有输错（区分不了的字符已经从卡密里去掉了）",
    CODE_NOT_FOUND: "没有这个激活码，请核对拿到卡密时收到的那一串",
    CODE_REVOKED: "这个激活码已被作废，请联系提供激活码的人",
    CODE_EXCHANGED: "这个激活码已经换成新卡了，请用新的那一张",
    CODE_IN_USE: "这张卡已被使用，换卡只能换入一张全新未激活的卡",
    EXPIRED: "授权已到期，续费后可继续使用",
    KICKED: "这张卡已经在别的电脑上激活了，本机的绑定已解除",
    FINGERPRINT_TOO_WEAK: "读不出这台电脑的硬件标识，无法绑定，请联系提供激活码的人手工处理",
    NO_RELEASE: "服务器上还没有登记过发布的版本",
}


def describe(code: str) -> str:
    """错误码的中文说明；不认识的码如实说出来，绝不返回空串。"""
    return _说明.get(code) or f"未知的错误码：{code}"

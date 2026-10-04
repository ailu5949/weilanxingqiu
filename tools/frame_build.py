# -*- coding: utf-8 -*-
"""打「9:16 版」包：画面规格从哪来、文件夹叫什么、出厂配置怎么改。

    set FRAME_PROFILE=916 && python -m PyInstaller 打包/助手.spec --noconfirm --clean --distpath dist/授权版

两个包**代码完全一样**，差别只在出厂配置里「画面规格」的默认值与文件夹名（`-9比16`）——
用户拿错了包，在界面「基本」页切一下就行。可以和 `TRIAL_DAYS` 叠在一起。

为什么改出厂配置而不是像试用期那样挂运行时钩子：「画面规格」是一项**用户设置**，界面上
看得见、改得了；钩子改的是常量，界面上那一项就会与实际行为对不上。

与 `trial_build` 同一个理由抽成纯函数：spec 跑一遍要好几分钟、测不动。另有接线测试扫
spec，防止「函数写好了而 spec 没调」——那种漏法打出来的「9:16 版」就是个标准版。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Mapping

from wechat_helper.frame_profile import PROFILE_916

ENV_NAME = "FRAME_PROFILE"
_取值 = {"916": PROFILE_916}
_后缀 = {PROFILE_916: "9比16"}


def profile_from_env(env: Mapping[str, str]) -> str | None:
    """没设或空串 = 标准版（``None``）。**写错当场报错**，不许静默打成标准版。"""
    raw = (env.get(ENV_NAME) or "").strip()
    if not raw:
        return None
    if raw not in _取值:
        raise ValueError(
            f"环境变量 {ENV_NAME} 只能是 {'、'.join(_取值)}（9:16 应用窗口），现在是 {raw!r}。"
            f"例如：set {ENV_NAME}=916"
        )
    return _取值[raw]


def dist_suffix(base: str, profile: str | None) -> str:
    """在 `dist_name` 的结果后面加规格后缀；标准版原样。"""
    return base if profile is None else f"{base}-{_后缀[profile]}"


def patch_user_settings(text: str, profile: str) -> str:
    """把「画面规格」写进用户设置的 JSON 文本；其余键（含「说明」数组）原样保留。"""
    data = json.loads(text)
    data["画面规格"] = profile
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def build_factory_config(source: Path, target: Path, profile: str) -> Path:
    """把 `config/` 整份复制到 `target`，再改其中的 `用户设置.json`。返回 `target`。

    **只改副本**：仓库里那份是开发者自己的配置，打一次包把它改了等于把开发机也切成
    9:16。
    """
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    path = target / "用户设置.json"
    path.write_text(patch_user_settings(path.read_text(encoding="utf-8"), profile), encoding="utf-8")
    return target

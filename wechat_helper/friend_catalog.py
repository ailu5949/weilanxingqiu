# -*- coding: utf-8 -*-
"""好友名字素材的公共库：`好友/` 下有哪些名字图。

**权威是素材本身，不另建清单文件**——与「英雄名来自 `英雄/` 下的模板图、技能名
来自 `技能/提取卡片/` 下的卡片图」同一条：拿素材当权威，等于让「能识别的」和
「能配置的」自动一致，不会出现「程序认得出、界面列不出」这种对不上的状态。

## 为什么指定好友需要一张截图

程序**没有中文 OCR**（数字靠字模模板），认不出任意中文好友名。所以「指定好友
招募」这一项要由使用者从好友列表里裁一张名字图放进来，程序拿它做模板匹配。

裁的时候必须在**参考尺度 598×1116** 上裁——运行时每一帧都会先缩放到那个尺度
再识别，在原生 561×1040 上裁出来的模板会差 6.6%，难度层字模与星级模板都因此
翻过车。

## 配了名字却没有图会怎样

那一项**永远轮不到，而且不报错**——与「配了没有卡片模板的技能」「配了没有字模
的难度层」是同一类静默失效。所以 `--check`、运行日志、配置界面三处都要点名。
本模块只回答「有没有这张图」，「该不该报警」由调用方决定。
"""
from __future__ import annotations

from pathlib import Path

#: 好友名字图的默认目录（仓库根下的 `好友/`）。
DEFAULT_FRIEND_ROOT = Path(__file__).resolve().parents[1] / "好友"


def available_friends(root: Path | None = None) -> tuple[str, ...]:
    """`好友/` 下有名字图的那些人，按名字排序。

    **目录不存在时返回空清单而不是报错**：没建这个目录等于没配指定好友，
    程序照跑。这与「难度层清单读不到时界面退化为手工输入而不是报错」同一条。
    """
    target = Path(root) if root is not None else DEFAULT_FRIEND_ROOT
    if not target.is_dir():
        return ()
    return tuple(sorted(path.stem for path in target.glob("*.png")))


def friend_template_path(name: str, root: Path | None = None) -> Path:
    """这个名字对应的图在哪。文件不一定存在。"""
    target = Path(root) if root is not None else DEFAULT_FRIEND_ROOT
    return target / f"{name}.png"


def has_template(name: str, root: Path | None = None) -> bool:
    """有没有这个人的名字图。空名字一律为假——别去拼一个 `好友/.png` 出来。"""
    return bool(name) and friend_template_path(name, root).is_file()

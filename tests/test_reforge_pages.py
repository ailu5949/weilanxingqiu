# -*- coding: utf-8 -*-
"""洗炼那四页的页面签名。

**`EQUIP_ENHANCE` 与 `EQUIP_REFORGE` 共用底部两个页签**，唯一的区分度在中间那块
内容上。所以两者都要求三个锚点全中——少一个的话共用的那两个就能凑出 2/3，
两页互相罩住，那时程序会在强化页上去点洗炼页的按钮。理由与队长招募两个页签
那次一字不差。

**`REFORGE_HIT_DIALOG` 的区分度只在那行字上**：「提示」标题栏加取消／确认这一对
是游戏通用确认框的长相，光靠它们会把别的确认框也罩进来，而这一页产生的动作是
**点取消**——认错了就是替人取消了一件不知道是什么的事。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)

_截图 = Path("用户游戏截图/装备洗炼")
_截图根 = Path("用户游戏截图")

#: `{截图文件名: 应该判成哪个状态}`。**每一页都要有正例**。
_期望 = {
    "02国王试图右上角的强化按钮点击进入强化页.png": "KING_VIEW",
    "03强化页.png": "EQUIP_ENHANCE",
    "04洗炼页面.png": "EQUIP_REFORGE",
    "05对应位置装备洗炼前先勾选自动洗炼.png": "EQUIP_REFORGE",
    "银币装示例.png": "EQUIP_REFORGE",
    "ScreenShot_2026-08-11_151818_460.png": "EQUIP_REFORGE",
    "ScreenShot_2026-08-11_151842_877.png": "EQUIP_REFORGE",
    "06勾选自动洗脸后点击洗炼会自动执行直到洗炼出特殊属性.png": "REFORGE_HIT_DIALOG",
    # 留出样本：特效内容是「全职战队」，与取材帧 06（特效不同）刻意不一样——
    # 钉住的是「特效文字行」认的是这一类框本身，不是某一次具体列出的特效内容。
    # 取材图上的分数全是自比，自比 1.000 什么也证明不了；这张才是这条泛化
    # 能力成立的证据。
    "ScreenShot_2026-08-11_151936_230.png": "REFORGE_HIT_DIALOG",
}


def _分类器() -> AnchorPageClassifier:
    signatures = load_page_signatures()
    matcher = build_anchor_matcher(signatures, screenshot_root=_截图根)
    return AnchorPageClassifier(signatures, matcher)


def _分类(名字: str):
    with Image.open(_截图 / 名字) as image:
        frame = image.convert("RGB")
    return _分类器().classify(frame)


class 正例Tests(unittest.TestCase):
    def test_每一页都认得出(self):
        for 名字, 状态 in _期望.items():
            with self.subTest(名字=名字):
                self.assertEqual(_分类(名字).state, 状态)


class 互不罩住Tests(unittest.TestCase):
    def test_强化页与洗炼页不互相罩住(self):
        self.assertEqual(_分类("03强化页.png").state, "EQUIP_ENHANCE")
        self.assertEqual(_分类("04洗炼页面.png").state, "EQUIP_REFORGE")

    def test_弹框盖住洗炼页时判成弹框(self):
        # 模板匹配对亮度线性变化免疫，压暗骗不过洗炼页那几个锚点——所以这一条
        # 不是白测的：弹框只盖住中间一块，两条标题栏很可能仍然打得很高。
        self.assertEqual(
            _分类("06勾选自动洗脸后点击洗炼会自动执行直到洗炼出特殊属性.png").state,
            "REFORGE_HIT_DIALOG",
        )


class 别处不误判Tests(unittest.TestCase):
    def test_首页与主城不会被判成洗炼那几页(self):
        新增 = {"KING_VIEW", "EQUIP_ENHANCE", "EQUIP_REFORGE", "REFORGE_HIT_DIALOG"}
        for 目录, 名字 in (
            ("用户游戏截图", "Windows图1_主城合作模式入口.png"),
            ("用户游戏截图/装备洗炼", "01首页底部中间的国王图标点击进入国王视角.png"),
        ):
            with self.subTest(名字=名字):
                with Image.open(Path(目录) / 名字) as image:
                    frame = image.convert("RGB")
                self.assertNotIn(_分类器().classify(frame).state, 新增)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""「已获得奖励」页的锚点：**取材图上的分数全是自比，自比 1.000 什么也证明不了。**

## 实机 2026-08-13 02:22（以及 00:34，同一个 bug 昨晚就发作过一次）

领完双倍跳到「已获得奖励」那一屏，程序判成 `UNKNOWN`，20 秒宽限过后
`pause_unknown_state`——一局打完、奖励也领了，卡在最后一颗「返回」上。

三个锚点里挂掉的是底部那两个，当时叫「左下装饰」「右下装饰」（实测 0.262 /
0.807，门槛 0.85）。**它们根本不是装饰，是坐在两把椅子上的队友角色**——每局
队友不同、皮肤不同，那两块每局都在变。这与「奖励格子里的东西一格都不能取」
是同一条规矩，只是当时没认出那两个小人也属于「每局会变的东西」。

**唯一的成因是那一页只有一张取材截图**（`双倍2.png`），签名里的说明当时就写着
「没有留出集——这一页的锚点尚未被独立验证过」。留出集一到手，两个锚点当场全错。

## 实机 2026-08-14 17:23 / 18:54 / 19:25（同一个 bug 的第二次发作）

上面那次的修法**没修对**：换上去的「奖励面板左下角 / 右下角」取在 y 0.765~0.835，
而**奖励是几行取决于这一局掉了什么**——手上那三张取材图（双倍2/3/4）碰巧全是
**六行**，第六行正好落在那个 y 上，于是两块模板里各含一小片图标（实测那一块的
最亮像素 201），相关性全靠这一片撑着。这一局只掉了**五行**，同一块地方是整片
空面板（最亮 65、标准差 4.4），两个锚点当场掉到 0.462 / 0.147，又是 UNKNOWN →
`pause_unknown_state`。

**「面板内边距永远空着」这句话本身是对的，错在那两块并不只是内边距**：它们贴着
奖励格的下沿，而奖励格的**下沿会随行数上下移动**。留出集验不出来——三张全是六行。

## 实机 2026-08-17 11:43 / 12:21（第三次发作）

这一局掉到了新装备，于是**「已获得奖励」那行字被一个展示道具顶掉了**，整页还
跟着上移约 40 像素、奖励格变成可滚动的。三个锚点里「已获得奖励文字」当场 0.430
（那行字根本不在），左边框 0.843（差 0.007 过不了 0.85）。

## 为什么这一页会连着炸三次：它几乎没有「外壳」

三次的直接原因各不相同（队友小人 / 贴着奖励格下沿 / 那行字被顶掉），但根子是
同一个——**这一页上会变的东西比不变的多**：掉落、展示道具、行数、面板高度、
整页纵向位置、队友角色，全是内容；而真正不变的（金色横幅、皇冠、返回按钮、
深色背景）**又都和结算页共用**。于是「既不随局变、又与结算页分得开」的地方
非常少，每次挑锚点都是在很窄的余地里选，选中的那块下一个版式就可能没了。

所以这一页的锚点**不能靠「手上这几张都过了」来验**。现在的做法是两条一起上：
1. 正例语料 = **全部已知实例**（用户游戏截图 5 张 + cache/未识别页面 里的实机
   卡死留档），一次性一起搜锚点，而不是拿新的那张去补旧的那套；
2. 下面那条**涂抹测试**——把中间那一整条会变的内容涂掉，签名必须照样成立。
   它不需要等新版式出现就能发现「这个锚点压在内容上」。

## 现在的三个锚点：全在中间那一条之外

| 锚点 | 正例最低 | 全部负例最高 | 领先 |
| --- | --- | --- | --- |
| 横幅左端外侧 [0.04,0.24,0.10,0.12] | 0.926 | 0.401 | +0.525 |
| 奖励面板右上 [0.88,0.32,0.10,0.12] | 0.912 | 0.465 | +0.447 |
| 奖励面板右下 [0.88,0.68,0.10,0.12] | 0.926 | 0.767 | +0.159 |

正例是 10 个已知实例全过，负例是其余 242 张整幅截图（小裁图排除在外，它们比
不出有意义的分数）。**误认 0 张。**

**顶上那条金色横幅与皇冠本身仍然不能整块拿来用**：实测在别的页面上 0.993 /
0.996。上面第一个锚点取的是横幅**左端外侧**那一小块（横幅尖端 + 旁边的深色），
与结算页在同一位置的内容不同，这才有 +0.525 的领先。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from wechat_helper.page_signatures import (
    AnchorPageClassifier,
    build_anchor_matcher,
    load_page_signatures,
)

_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图"

#: 留出集：**都不是**建模板的那一张（`双倍2.png`），而且三局的奖励掉落、
#: 队友角色各不相同。`双倍4` 那张底部还多一条「触发灵魂契印」横幅。
_留出 = (
    "双倍3_已获得奖励_另一局.png",
    "双倍4_已获得奖励_带触发灵魂契印.png",
    # 前三张全是**六行**奖励，这一张只有五行——2026-08-14 连着卡死三次的那一局。
    "双倍5_已获得奖励_五行奖励.png",
    # 2026-08-17：掉到新装备时，「已获得奖励」那行字**换成了一个展示道具**，
    # 整页还跟着上移约 40px、奖励格变成可滚动的。第三次发作。
    "双倍6_已获得奖励_有新装备展示.png",
)

#: **这一页中间那一整条都是「每局会变的东西」**，四个数是左上右下。
#:
#: 范围从 0.32 放宽到 0.22，是因为 2026-08-17 那次发现连「已获得奖励」那行字
#: 都会被一个展示道具顶掉——也就是说标题带同样是内容，不是外壳。横向仍是
#: 奖励格的 0.145~0.87（格子往外溢出一点）。
#:
#: **一个锚点都不许压在这块上**，涂掉之后签名必须照样成立。
_每局会变的那一条 = (0.145, 0.22, 0.87, 0.86)


def _frame(name: str) -> Image.Image:
    with Image.open(_ROOT / name) as image:
        return image.convert("RGB")


class 留出集Tests(unittest.TestCase):
    def setUp(self) -> None:
        signatures = load_page_signatures()
        self.classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))

    def test_另外两局的已获得奖励页都认得出来(self):
        for name in _留出:
            with self.subTest(截图=name):
                result = self.classifier.classify(_frame(name))
                self.assertEqual("DOUBLE_REWARD_CLAIMED", result.state)

    def test_取材那张当然也还认得出来(self):
        """别把留出集修过头，把取材图弄丢了。"""
        self.assertEqual(
            "DOUBLE_REWARD_CLAIMED", self.classifier.classify(_frame("双倍2.png")).state
        )

    def test_胜利结算页不会被误判成已获得奖励(self):
        """两页共用顶上那条金色横幅与皇冠，正是当初不拿它们当锚点的理由。"""
        for name in ("Windows图9_胜利结算.png", "战斗失败.png"):
            with self.subTest(截图=name):
                self.assertNotEqual(
                    "DOUBLE_REWARD_CLAIMED", self.classifier.classify(_frame(name)).state
                )


class 锚点不许压在每局会变的内容上Tests(unittest.TestCase):
    """**这一条才是 2026-08-14 那次真正缺的验证。**

    留出集验不出「奖励是几行」这件事——手上三张恰好都是六行。所以直接把整块
    奖励格涂掉：涂完还认得出，锚点就确实一个都没压在上面；涂完认不出，说明
    某个锚点靠的是这一局的掉落，而下一局它就会变。

    这与「星级模板必须留一格没参与取材的去验」是同一条，只是这里没有第二局
    可留，就自己造一个「掉落全没了」的极端局面。
    """

    def setUp(self) -> None:
        signatures = load_page_signatures()
        self.classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))

    def test_把中间那一条整块涂掉之后仍然认得出来(self) -> None:
        for name in ("双倍2.png",) + _留出:
            with self.subTest(截图=name):
                frame = _frame(name)
                width, height = frame.size
                左, 上, 右, 下 = _每局会变的那一条
                box = (int(左 * width), int(上 * height), int(右 * width), int(下 * height))
                # 用面板自己的底色填，而不是黑色：黑色会造出一条现实中不存在的
                # 强边，反而可能把某个锚点「喂」高。
                底色 = frame.getpixel((int(0.10 * width), int(0.50 * height)))
                ImageDraw.Draw(frame).rectangle(box, fill=底色)
                self.assertEqual("DOUBLE_REWARD_CLAIMED", self.classifier.classify(frame).state)


class 锚点不许取每局会变的东西Tests(unittest.TestCase):
    """底部那两个小人是**队友的角色**，不是页面装饰——这条得写在名字里。

    改名不是洁癖：叫「装饰」的东西没人会怀疑它每局都变，而这次的排查正是卡在
    「装饰怎么会认不出来」上。与红点／提示徽标不许当锚点是同一类禁令。
    """

    def test_没有任何锚点还叫装饰(self):
        for state, signature in load_page_signatures().items():
            for anchor in signature.anchors:
                with self.subTest(state=state, anchor=anchor.name):
                    self.assertNotIn("装饰", anchor.name)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

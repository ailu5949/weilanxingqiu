# -*- coding: utf-8 -*-
"""双倍奖励确认框：**同一个弹框，两种窗口尺寸下画出来的字不是同一套栅格。**

## 实机 2026-09-07

使用者的窗口是 598×1116 时，这一页整个认不出来 → UNKNOWN → 5 秒宽限 → 暂停。
逐锚点量出来：

    提示标题   0.9425  ✓
    双倍券文字 0.7502  ✗   ← 门槛 0.85
    确认按钮   0.9663  ✓

而这一页要求**三个全中**（理由见 `page_signatures.json` 里那段说明：标题与
取消／确认是游戏通用确认框的长相，只有文字那条有区分度，而这一页产生的动作是
「点确认」——认错了就是替人确认了一件不知道是什么的事）。2/3 就是 UNKNOWN。

## 排掉的两个解释

**不是位置偏了。** 搜索余量从 0.02 一路放到 0.35，分数纹丝不动地停在 0.7502；
拿模板在整张图上滑一遍，最佳位置也只有 0.7024。

**不是缩放的锅。** 把源截图（561×1040）整张放大到 598×1116 再比，文字锚点仍有
0.9750。而 `runner.tick` 本来就每帧都缩到参考尺度再识别，缩放这一步两边都走过。

## 真正的原因

**游戏按窗口原生尺寸画字。** 把实机那张缩到 482／520／561／575／598／620／660
各种宽度、再走一遍完整管线（缩回 598 识别），598 取材的模板恒定 **0.961**、
561 取材的恒定 **0.70**——与客户区尺寸完全无关。两张截图的笔画栅格本来就不同，
不是同一份内容的两个尺度。

## 修法：两条文字锚点并存，`min_anchor_hits` 仍是 3

561 那一族客户区命中「标题＋按钮＋文字561」，598 这一族命中「标题＋按钮＋文字598」，
都是 3 个。**区分度没有被削弱**：标题与按钮加起来只有 2 个，仍然不够，必须有一条
文字锚点中。

负例扫过 355 张截图：新锚点在自己那张 1.0000、在 561 那张 0.7448（够不着门槛，
但那一页本来就走旧锚点），**其余 353 张最高 0.4664**——离门槛 0.85 还差 0.38。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.page_signatures import _anchor_key
from wechat_helper.workflow import build_page_recognizer

根 = Path(__file__).resolve().parents[1]
状态 = "DOUBLE_REWARD_CONFIRM"
两张 = {
    "598×1116（2026-09-07 实机）": 根 / "用户游戏截图" / "双倍2_598x1116.png",
    "561×1040（原始取材）": 根 / "用户游戏截图" / "双倍1.png",
}


class 窗口比例歪了也认得出Tests(unittest.TestCase):
    """2026-12-16 02:38：窗口被拖成 650x1190（0.5462），拉伸后「双倍券文字」只有 0.848 差 0.002，
    确认框认不出而暂停。给该锚点补了一份拉伸后的取材。两张都是实机帧，没有留出集。"""

    def test_两张实机帧都认得出(self):
        from wechat_helper.page_signatures import AnchorPageClassifier, build_anchor_matcher, load_page_signatures

        sigs = load_page_signatures()
        c = AnchorPageClassifier(sigs, build_anchor_matcher(sigs, screenshot_root=根 / "用户游戏截图"))
        for name in ("双倍3_650x1190拉伸成598x1116.png", "双倍4_649x1190实机确认框.png"):
            f = Image.open(根 / "用户游戏截图" / name).convert("RGB").resize((598, 1116), Image.LANCZOS)
            self.assertEqual(c.classify(f).state, 状态, name)


class 两种窗口尺寸都要认得出Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.分类器, cls.签名 = build_page_recognizer()

    def test_两张都判成确认框(self):
        for 名, 路 in 两张.items():
            with self.subTest(名=名):
                r = self.分类器.classify(Image.open(路))

                self.assertEqual(r.state, 状态, f"{名} 认不出来了（命中 {list(r.anchor_hits)}）")

    def test_两张都是靠三个锚点命中的(self):
        """少一个就是 UNKNOWN——这一页不接受 2/3，所以「过了」得是真的过了。"""
        for 名, 路 in 两张.items():
            with self.subTest(名=名):
                r = self.分类器.classify(Image.open(路))

                self.assertGreaterEqual(len(r.anchor_hits), 3, f"{名} 只命中 {list(r.anchor_hits)}")

    def test_两张各自命中的是不同那条文字锚点(self):
        """**这条测的是「为什么要两条」。**

        两张都靠同一条命中的话，说明另一条是多余的；而它们要是能互相顶替，
        当初就不会出这个故障。
        """
        命中 = {
            名: {n for n in self.分类器.classify(Image.open(路)).anchor_hits if "文字" in n}
            for 名, 路 in 两张.items()
        }

        self.assertEqual(len(命中), 2)
        甲, 乙 = 命中.values()
        self.assertTrue(甲 and 乙, f"有一张一条文字锚点都没中：{命中}")
        self.assertNotEqual(甲, 乙, f"两张命中的是同一条，那就不需要两条：{命中}")


class 三个全中这条要求本身也要钉住Tests(unittest.TestCase):
    """**加了第四条锚点之后，最省事的「修法」是把要求降到 2——那恰恰是最危险的。**

    标题栏与取消／确认是游戏通用确认框的长相，两个凑够 2 个就成立的话，别的
    确认框也会被判成这一页，而这一页产生的动作是「点确认」。

    上面那条 `test_两张都是靠三个锚点命中的` 挡不住这件事：把要求降到 2，
    两张截图**照样命中 3 个**，它照样绿（实测过）。要求和实际命中数是两回事。
    """

    def test_要求仍然是三个(self):
        d = json.loads((根 / "config" / "page_signatures.json").read_text(encoding="utf-8"))

        self.assertEqual((d.get("states") or d)[状态]["min_anchor_hits"], 3)

    def test_光靠标题和按钮凑不够(self):
        """把两条文字锚点都拿掉之后，剩下的必须少于要求——否则区分度是假的。"""
        d = json.loads((根 / "config" / "page_signatures.json").read_text(encoding="utf-8"))
        s = (d.get("states") or d)[状态]
        没文字 = [a for a in s["anchors"] if "文字" not in a["name"]]

        self.assertLess(
            len(没文字), s["min_anchor_hits"],
            "不含文字的锚点已经够数了，等于任何一个通用确认框都能命中这一页",
        )


class 新锚点没有把别的页面罩进来Tests(unittest.TestCase):
    """**加锚点最危险的失败方式是它变得太宽松**，而那不会有任何报错。

    这一页产生的动作是「点确认」——罩住别的确认框，就是替人确认一件不知道是
    什么的事。
    """

    @classmethod
    def setUpClass(cls):
        cls.分类器, cls.签名 = build_page_recognizer()
        cls.锚 = next(
            a for a in cls.签名[状态].anchors if a.name == "双倍券文字_598"
        )

    def _扫(self):
        for p in sorted((根 / "用户游戏截图").rglob("*.png")):
            # 使用者 2026-12-16 的实机帧：649×1190 拉伸的真·确认框（正例，见 test_card_1216）。
            if p.name.startswith("双倍") or p.name == "ScreenShot_2026-12-16_085005_317.png":
                continue
            yield p

    def test_没有别的截图被判成确认框(self):
        误 = [
            p.name for p in self._扫()
            if self.分类器.classify(Image.open(p).convert("RGB")).state == 状态
        ]

        self.assertEqual(误, [], f"这些被误判成确认框了：{误}")

    def test_新锚点在别的截图上离门槛还很远(self):
        """只断言「没被误判」是不够的：那条能因为**别的**锚点没中而侥幸成立。

        门槛是 0.85，实测其余截图最高 0.4664——这里留到 0.70，给日后新增截图
        一点余地，但仍然远低于门槛。
        """
        最高, 谁 = 0.0, None
        for p in self._扫():
            d = self.分类器._matcher.match_tolerant(  # noqa: SLF001
                Image.open(p).convert("RGB"),
                _anchor_key(状态, self.锚.name),
                self.锚.region,
                threshold=0.0,
                padding=0.02,
            )
            if d and d.score > 最高:
                最高, 谁 = d.score, p.name

        self.assertLess(最高, 0.70, f"{谁} 拿到了 {最高:.4f}，离 0.85 太近了")


class 取材截图必须跟着进版本库Tests(unittest.TestCase):
    """签名里写了 `source_image`，文件却不在，程序启动就崩——而它只在打包版上
    表现出来（打包时按清单拷素材）。这一条守的是「加了锚点忘了提交那张图」。
    """

    def test_确认框的每张取材图都在(self):
        d = json.loads((根 / "config" / "page_signatures.json").read_text(encoding="utf-8"))
        s = (d.get("states") or d)[状态]

        for a in s["anchors"]:
            with self.subTest(锚点=a["name"]):
                self.assertTrue((根 / "用户游戏截图" / a["source_image"]).is_file())


if __name__ == "__main__":
    unittest.main()

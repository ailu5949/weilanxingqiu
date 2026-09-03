# -*- coding: utf-8 -*-
"""强化选卡：破例门槛与新补的卡片模板，依据全部来自实机留档。

## 由来（2026-08-28 翻 08-26~28 三天留档）

`cache/待处理/技能卡认不出/` 三天攒了 **162 个「认不出」的格子**。逐个复算之后
分成两半，两半的修法完全不同：

- **65 个（40%）库里明明有模板、也认对了**，只因名字相近的技能把「领先幅度」压住
  而被拦。最刺眼的是 `剑气强化_剑仙` **0.978**，次高 `圣泉强化_美人鱼` 0.889
  （共用「强化」二字），而本该救它的「接近满分就破例」门槛是 **0.98——差 0.002**。
  与「双倍奖励按钮 0.7997 过不了 0.80」一字不差：**门槛贴着已知正例的最低分定，
  而那个最低分本来就会随新样本往下走**。→ 破例门槛降到 **0.92**。
- **其余 97 个是库里真没有的技能**（史前巨物、以一当十、舍身冲锋……12 个），
  英雄归属由使用者标注，模板**直接从留档整帧里裁**——留档存整帧的理由正在于此。

两件事都做完之后：162/162 全部认得出，而留档里原先**认对**的 249 条一条没丢。

## 这里的正例全是留出帧

每个技能都用一帧建模板、另外的帧做验证，**建模板那一帧一律不进测试**——自比
1.000 什么也证明不了，星级模板与好友名字截图两次都栽在这上面。

## 负例改成了守常量

原先这里有一条「冰箭穿透必须仍然认不出」（它当时是假匹配的最高分 0.899）。
补了模板之后它变成正例，负例样本就没有了——所以改为**直接钉住常量不许低于实测的
假匹配上限**，把那个数和它的来历写在断言里。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.upgrade_detector import DEFAULT_HIGH_CONFIDENCE, UpgradeCardDetector

_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图" / "强化卡片"
_左, _中, _右 = 0, 1, 2

#: 三天留档里**假匹配**（库里没有这个技能、却和某个名字相近的技能像）的最高分。
#: 破例门槛必须留在它上面，否则「冰箭穿透」会被当成「冰箭增加」选下去——那是
#: **认错**，比认不出危险得多（认不出只是少选一张卡）。
_假匹配上限 = 0.899


def _识别(name: str, index: int):
    detector = UpgradeCardDetector.build()
    with Image.open(_ROOT / name) as frame:
        cards = detector.detect(frame.convert("RGB"))
    return [c for c in cards if c.card_index == index]


class 破例门槛Tests(unittest.TestCase):
    def test_近亲压住领先幅度时也要认出来(self) -> None:
        """实机 2026-08-27 09:08：0.978 分，被 0.98 的破例门槛差 0.002 拦下。"""
        命中 = _识别("剑气强化_右_被领先门槛误杀.png", _右)

        self.assertTrue(命中, "右侧那张该认出来")
        self.assertEqual(("剑气强化", "剑仙"), (命中[0].skill_name, 命中[0].hero_name))

    def test_门槛不许低于实测的假匹配上限(self) -> None:
        """**这条守的是往下调的那一侧。**

        补模板之前，「冰箭穿透」（库里没有）与「冰箭增加_雪姬」有 0.899 分，是三天
        样本里假匹配的最高分。门槛一旦松到那附近，认错就会发生——而认错比认不出
        危险得多。想再往下调，先拿新的实机负例把这个数重新量一遍。
        """
        self.assertGreater(DEFAULT_HIGH_CONFIDENCE, _假匹配上限)


class 新补的卡片模板Tests(unittest.TestCase):
    """**全部用留出帧**：这几帧没有参与建模板。"""

    def test_史前巨物是橙色大招卡(self) -> None:
        """卡面底色与别的卡都不同（橙底「大招！」），是这批里唯一的另类版式。"""
        命中 = _识别("史前巨物_右_海王大招卡.png", _右)

        self.assertTrue(命中, "认不出来")
        self.assertEqual(("史前巨物", "海王"), (命中[0].skill_name, 命中[0].hero_name))

    def test_以一当十(self) -> None:
        命中 = _识别("以一当十_左_海王.png", _左)

        self.assertTrue(命中, "认不出来")
        self.assertEqual(("以一当十", "海王"), (命中[0].skill_name, 命中[0].hero_name))

    def test_分裂河豚重取模板之后认得出(self) -> None:
        """**它是「模板偏弱」这一类的样本，不是缺模板。**

        库里本来就有 `分裂河豚_河掌柜`，但那张只打得出 **0.918**——比新门槛 0.92
        还差 0.002（同一个坑当天第三次）。修法是**重新取材**，不是继续放宽门槛：
        底部两簇是重叠的（真匹配最低 0.891 < 假匹配最高 0.899），再松就要认错。
        """
        命中 = _识别("分裂河豚_右_模板重取后.png", _右)

        self.assertTrue(命中, "认不出来")
        self.assertEqual(("分裂河豚", "河掌柜"), (命中[0].skill_name, 命中[0].hero_name))

    def test_冰箭穿透(self) -> None:
        命中 = _识别("冰箭穿透_右_雪姬.png", _右)

        self.assertTrue(命中, "认不出来")
        self.assertEqual(("冰箭穿透", "雪姬"), (命中[0].skill_name, 命中[0].hero_name))


if __name__ == "__main__":
    unittest.main()

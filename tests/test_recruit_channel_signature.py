# -*- coding: utf-8 -*-
"""招募频道的页面签名：**锚点不许落在侧栏那格页签上，也不许落在队伍列表里**。

## 由来（2026-08-31 实机）

这一页原先第三个锚点是侧栏那格**金色、选中态的「招募」**页签。实机留档里
从 8-19 起那格变成了**灰色的「队伍」，而且没有任何页签是选中态**——8-18 07:01
那帧还是「招募」，8-19 19:52 已经变了。分数从 0.9+ 掉到 **0.129 / 0.144**，
而这一页要求 3 个锚点全中，于是：

    招募频道 → 三缺一 → UNKNOWN → 20 秒宽限 → pause_unknown_state

**队员路线从那天起就再也进不了招募频道**，每次都停在这儿。使用者是切回队员
之后才撞上的（那段时间只开着图腾洗炼）。

**为什么变、变成什么，其实不重要**：使用者说他现在看到的仍是「招募」，那说明
这块地方**会随状态变**——而会变的东西本来就不能当锚点，与「红点／提示徽标不许
当锚点」「奖励页不许贴着掉落取锚点」是同一条。

## 新锚点为什么是「面板右上雪沿」

候选按「留出帧分数 − 120 张负例最高分」挑（不是按分数挑）：它 0.961 对 0.304，
领先 +0.657。而且它在**队伍列表上方**——列表每几秒刷新一轮，是这一页最不该碰
的地方。

## 涂抹测试

`test_涂掉队伍列表照样认得出` 把每局都变的那块整个涂掉，签名必须照样成立。
它不需要等下一个版式出现就能发现「锚点压在内容上」，而攒截图永远是事后的。

**涂抹框要离锚点留一点余量**：贴着 `标题下花纹` 的下沿（y 0.198）画的话，纯黑
填充会从 5 像素外把它的匹配拉到 0.596——那是邻接假象，不是锚点压在内容上。
所以这里从 y 0.205 起涂。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from wechat_helper import page_signatures as ps

_ROOT = Path(__file__).resolve().parents[1]
_参考 = (598, 1116)
#: 两张实机留档：8-19 与 8-31，侧栏都已经是「队伍」。**它们是这条修复的全部依据**
#: ——日志只说得出「认不出」，说不出当时看见的是什么。
_实机 = (
    _ROOT / "cache" / "未识别页面" / "20260819_195232_UNKNOWN.png",
    _ROOT / "cache" / "未识别页面" / "20260831_025623_UNKNOWN.png",
)
#: 旧版侧栏（还是金色「招募」）那张出厂截图。**换锚点不许把它弄坏**。
_旧版 = _ROOT / "用户游戏截图" / "组队当队员" / "聊天窗_招募频道.png"
#: 每局都在变的那块：队伍列表。锚点一个都不许落进来。
_列表 = (0.13, 0.205, 0.92, 0.86)


def _载入(p: Path) -> Image.Image:
    # cache/ 不进版本库，使用者清缓存后这两张实机留档就没了：缺了按跳过算，
    # 不当成识别回归（出厂那张 `_旧版` 在 用户游戏截图/ 里，永远在）。
    if not p.exists() and "cache" in p.parts:
        raise unittest.SkipTest(f"实机留档不在：{p.name}")
    return Image.open(p).convert("RGB").resize(_参考, Image.LANCZOS)


class 招募频道签名Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sigs = ps.load_page_signatures()
        cls.cls = ps.AnchorPageClassifier(cls.sigs, ps.build_anchor_matcher(cls.sigs))

    def test_两张实机帧都认得出来(self):
        for p in _实机:
            with self.subTest(留档=p.name):
                self.assertEqual("RECRUIT_CHANNEL", self.cls.classify(_载入(p)).state)

    def test_旧版侧栏那张也照样认得出来(self):
        """换锚点是为了不再依赖那格页签，不是改成只认新版。"""
        self.assertEqual("RECRUIT_CHANNEL", self.cls.classify(_载入(_旧版)).state)

    def test_涂掉队伍列表照样认得出(self):
        """列表每几秒刷新一轮——锚点压在上面的话，换一屏队伍就认不出了。"""
        for p in (*_实机, _旧版):
            for 标, 底 in (("面板底色", (243, 240, 228)), ("纯黑", (0, 0, 0)), ("纯白", (255, 255, 255))):
                with self.subTest(截图=p.name, 涂法=标):
                    im = _载入(p)
                    x0, y0, x1, y1 = _列表
                    ImageDraw.Draw(im).rectangle(
                        (int(x0 * 598), int(y0 * 1116), int(x1 * 598), int(y1 * 1116)),
                        fill=底,
                    )
                    self.assertEqual("RECRUIT_CHANNEL", self.cls.classify(im).state)

    def test_没有锚点落在队伍列表里(self):
        """上面那条是行为，这条是结构——涂抹测试碰巧过了也不能算数。"""
        x0, y0, x1, y1 = _列表
        for 状态 in ("RECRUIT_CHANNEL", "RECRUIT_DIFFICULTY_PICKER"):
            for a in self.sigs[状态].anchors:
                if a.name.startswith("难度弹框"):
                    continue  # 弹框自己就盖在列表上，它不是「每局都变」的东西
                with self.subTest(状态=状态, 锚点=a.name):
                    r = a.region
                    压住 = not (
                        r.x + r.width <= x0 or r.x >= x1
                        or r.y + r.height <= y0 or r.y >= y1
                    )
                    self.assertFalse(压住, f"锚点「{a.name}」压在队伍列表上")

    def test_那格会变的页签不再是任何一页的锚点(self):
        """它 2026-08-31 已经证明会变。留着当锚点等于把这次故障再埋一遍。"""
        for 状态, sig in self.sigs.items():
            for a in sig.anchors:
                with self.subTest(状态=状态, 锚点=a.name):
                    self.assertNotIn("侧栏招募页签", a.name)


if __name__ == "__main__":
    unittest.main()

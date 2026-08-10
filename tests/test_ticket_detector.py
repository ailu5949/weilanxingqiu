# -*- coding: utf-8 -*-
"""顶栏那个「29/30」左边的数：还剩几张合作券。

与 `test_stamina_detector` 是同一套定位，连「别处不许读出数来」那条断言都一样
——理由也一字不差：区域按像素定，别的页面同一位置画着别的东西，那儿要是恰好
切出几个数字，程序就会拿一个凭空的票数去决定「还当不当队长」。**读出一个确定
的错数，比读不出来危险得多。**

实测：合作那四页 13/13 都读得出，其余 22 类页面 0 误读。

## 为什么不扩 `lobby_detector`

那个识别器只服务 `TEAM_READY`（点「挑战」之前最后一道保险），而这道新闸要在
**点「开始挑战」之前**就判——那时人还在 `COOP_IDLE`。两个消费者、两套页面，
共用一个识别器只会让「它到底在哪几页有效」说不清楚。区域配置仍是同一个
（`挑战票券`），那才是真正该共用的东西。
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
from wechat_helper.ticket_detector import TICKET_STATES, TicketDetector
from wechat_helper.vision import REFERENCE_CLIENT_SIZE

_ROOT = Path("用户游戏截图")


def _frame(path: Path) -> Image.Image:
    with Image.open(path) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


class 读得出的页面Tests(unittest.TestCase):
    def test_四个页面状态登记齐全(self):
        """与体力那四页相同——顶栏本来就是同一条，两个数并排画着。"""
        self.assertEqual(
            TICKET_STATES,
            frozenset(
                {"COOP_IDLE", "TEAM_LOBBY_EMPTY", "TEAM_READY", "MEMBER_WAITING"}
            ),
        )

    def test_合作待机页读得出(self):
        got = TicketDetector.build().read(_frame(_ROOT / "Windows图2_合作模式待机.png"))

        self.assertEqual(got, 29)

    def test_组队大厅读得出(self):
        got = TicketDetector.build().read(_frame(_ROOT / "Windows图3_组队大厅.png"))

        self.assertEqual(got, 29)

    def test_一张都不剩时读出零(self):
        """**这一张是整个功能的由来**：票用光了还去当队长，只会白等一场。

        注意 0 与「读不出」必须分得开——前者是确定的事实，后者什么都说明不了。
        """
        got = TicketDetector.build().read(
            _frame(_ROOT / "组队当队员" / "待开始挑战页面.png")
        )

        self.assertEqual(got, 0)


class 别处不许读出数来Tests(unittest.TestCase):
    """读出一个确定的错数，比读不出来危险得多。"""

    def test_扫一遍全部截图(self):
        signatures = load_page_signatures()
        classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))
        detector = TicketDetector.build()
        意外 = []

        for path in sorted(_ROOT.rglob("*.png")):
            try:
                frame = _frame(path)
            except OSError:
                continue
            state = classifier.classify(frame).state
            if state == "UNKNOWN":
                continue
            got = detector.read(frame)
            if got is not None and state not in TICKET_STATES:
                意外.append(f"{state} 的 {path.name} 读出了 {got}")

        self.assertEqual(意外, [], f"这些页面不该读出票数：{意外}")


if __name__ == "__main__":
    unittest.main()

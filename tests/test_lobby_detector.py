# -*- coding: utf-8 -*-
"""``wechat_helper.lobby_detector`` 的单元测试。

这是**第一个直接吃真实游戏截图**的视觉层测试：用 `用户游戏截图/` 下的
两张真实窗口截图作为输入，验证检测器能把画面变成
:class:`~wechat_helper.policy.team_policy.TeamLobbySnapshot`——

- `Windows图3_组队大厅.png`：空大厅，右侧是「＋邀请」占位，队友未加入；
- `Windows图5_匹配成功.png`：队友已加入，右侧是玩家卡片且出现「请离」按钮。

检测器只负责「画面 → 结构化数据」，是否能挑战仍由
`policy.team_policy.decide_challenge` 判断，两者的分工不在本测试中混淆。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.config import DEFAULT_REGIONS_CONFIG_PATH, load_regions_config
from wechat_helper.lobby_detector import DEFAULT_SCREENSHOT_ROOT, TeamLobbyDetector
from wechat_helper.policy.team_policy import (
    ChallengeDecision,
    decide_challenge,
    is_teammate_joined,
)

EMPTY_LOBBY = DEFAULT_SCREENSHOT_ROOT / "Windows图3_组队大厅.png"
JOINED_LOBBY = DEFAULT_SCREENSHOT_ROOT / "Windows图5_匹配成功.png"


def _detector() -> TeamLobbyDetector:
    return TeamLobbyDetector.build(
        regions=load_regions_config(DEFAULT_REGIONS_CONFIG_PATH),
        screenshot_root=DEFAULT_SCREENSHOT_ROOT,
    )


class JoinedLobbyTests(unittest.TestCase):
    def test_detects_teammate_joined_on_real_screenshot(self):
        snapshot = _detector().detect(Image.open(JOINED_LOBBY))

        self.assertFalse(snapshot.invite_placeholder_visible)
        self.assertTrue(snapshot.teammate_card_visible)
        self.assertTrue(snapshot.kick_button_visible)
        self.assertTrue(is_teammate_joined(snapshot))


class EmptyLobbyTests(unittest.TestCase):
    def test_detects_empty_lobby_as_not_joined_on_real_screenshot(self):
        snapshot = _detector().detect(Image.open(EMPTY_LOBBY))

        self.assertTrue(snapshot.invite_placeholder_visible)
        self.assertFalse(snapshot.teammate_card_visible)
        self.assertFalse(snapshot.kick_button_visible)
        self.assertFalse(is_teammate_joined(snapshot))


class TicketDrivenChallengeTests(unittest.TestCase):
    """票券读得出来之后，队友已加入的大厅应当放行挑战。

    这两条原先断言的是相反的行为——「票券未接入所以必然暂停」。那在数字识别
    没接进来时是如实描述，但实机一跑就暴露成死锁：队友明明进来了，却因为
    票数永远读不出而停在 `pause_ticket_unknown`，每局都要人工干预。

    票券保护的本意是「确认不了余额就不消耗」，不是「永远确认不了」。
    """

    def test_ticket_count_is_read_from_the_lobby(self):
        snapshot = _detector().detect(Image.open(JOINED_LOBBY))

        self.assertEqual(snapshot.challenge_tickets, 29)

    def test_joined_lobby_with_tickets_is_allowed_to_challenge(self):
        snapshot = _detector().detect(Image.open(JOINED_LOBBY))

        self.assertEqual(decide_challenge(snapshot), ChallengeDecision.CHALLENGE)


class NicknameIndependenceTests(unittest.TestCase):
    """队友卡片检测不得依赖昵称与战力数字——换个队友必须照样认出来。

    因此模板取卡片左边缘的纯色窄条，而不是含文字的整块区域。这里用
    「把卡片中部的文字区域涂掉」来模拟换了一个昵称完全不同的队友。
    """

    def test_still_detects_card_when_nickname_area_is_overwritten(self):
        frame = Image.open(JOINED_LOBBY).convert("RGB")
        regions = load_regions_config(DEFAULT_REGIONS_CONFIG_PATH)
        card = regions["队友区域"]
        width, height = frame.size
        left, top, right, bottom = card.to_pixels(width, height)
        # 只涂掉中间 70%，保留左右边缘——模拟昵称/战力变化。
        inner_left = left + int((right - left) * 0.15)
        inner_right = right - int((right - left) * 0.15)
        frame.paste((120, 120, 120), (inner_left, top, inner_right, bottom))

        snapshot = _detector().detect(frame)

        self.assertTrue(snapshot.teammate_card_visible)


if __name__ == "__main__":
    unittest.main()


class ChallengeTicketTests(unittest.TestCase):
    """票券数量必须真的读出来，不能永远返回「未识别」。

    这是实机跑通组队流程后撞上的第一堵墙：队友已经进来、页面已是
    `TEAM_READY`，却因为 `challenge_tickets` 恒为 ``None`` 而暂停在
    `pause_ticket_unknown`。票券保护本身是对的——读不出就绝不消耗——但
    「读不出」当时是写死的，保护变成了死锁。

    票数显示在左上角的「29/30」，**斜杠左边才是拥有量**；「挑战」按钮上那个
    「1」是每次的消耗量，不是余额，读错了会把 30 张票当成 1 张。
    """

    def test_reads_the_owned_ticket_count(self):
        detector = _detector()
        with Image.open("用户游戏截图/Windows图5_匹配成功.png") as source:
            frame = source.convert("RGB")

        snapshot = detector.detect(frame)

        self.assertEqual(snapshot.challenge_tickets, 29)

    def test_reads_the_count_from_a_real_capture_after_rescaling(self):
        """实机画面尺寸不同，走 runner 的等比缩放后同样要读得出。"""
        from wechat_helper.runner import REFERENCE_CLIENT_SIZE

        detector = _detector()
        with Image.open("用户游戏截图/等待邀请界面.png") as source:
            frame = source.convert("RGB").resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)

        self.assertEqual(detector.detect(frame).challenge_tickets, 26)

    def test_unreadable_ticket_area_yields_none_rather_than_a_guess(self):
        """读不出就如实返回 None——票券保护靠的正是这个诚实。"""
        detector = _detector()
        blank = Image.new("RGB", (598, 1116), (12, 12, 14))

        self.assertIsNone(detector.detect(blank).challenge_tickets)


class 彩虹层的挑战按钮Tests(unittest.TestCase):
    """当队长打彩虹层，队员要先点「准备」，在那之前挑战按钮是灰的。

    补这张模板之前，`08`（队友已准备）也判 `False`——**当队长打彩虹层永远开不了
    局**，会一直等一个认不出的按钮，而日志上只有「等待队友」。

    验收点是**两条，缺一不可**：`08` 判 True，且 `07` 仍判 False。只放行前一条的
    话会把「未准备」也放行——那时点挑战没有反应，而没有点击预算的动作会一直点
    下去（招募频道那个「加入」连点 11 下的翻版）。
    """

    _SHOTS = DEFAULT_SCREENSHOT_ROOT / "组队当队长邀请公会或者指定好友"

    @staticmethod
    def _frame(path):
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE

        with Image.open(path) as source:
            frame = source.convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        return frame

    def test_彩虹层已准备时挑战可用(self):
        snapshot = _detector().detect(
            self._frame(self._SHOTS / "08彩虹关-已经匹配到队友，队友已准备.png")
        )

        self.assertTrue(snapshot.challenge_button_enabled)

    def test_彩虹层未准备时挑战不可用(self):
        snapshot = _detector().detect(
            self._frame(self._SHOTS / "07彩虹关-已经匹配到队友，队友还未准备.png")
        )

        self.assertFalse(snapshot.challenge_button_enabled)

    def test_非彩虹层不受影响(self):
        snapshot = _detector().detect(
            self._frame(self._SHOTS / "06非彩虹关-已经匹配到队友.png")
        )

        self.assertTrue(snapshot.challenge_button_enabled)

    def test_还没队友时挑战不可用(self):
        snapshot = _detector().detect(self._frame(self._SHOTS / "01队长等待窗口.png"))

        self.assertFalse(snapshot.challenge_button_enabled)


class 请离按钮的落点Tests(unittest.TestCase):
    """「请离」是队友不准备时唯一的出路，落点必须真的在那颗按钮上。

    与 `MineEntryPointTests` 同一路数：区域当**锚点**够用不等于当**落点**也对
    ——矿鼠之家入口那次就是框住了旁边的文字牌，点击发得出去、日志写着 executed，
    只是游戏那边什么都没发生。

    判据是「落点在红按钮的外接框里」，不是「落点那个像素是红的」：按钮正中是
    「请离」两个**白字**，直接采样像素会得出「不在按钮上」的错误结论。
    """

    _SHOTS = DEFAULT_SCREENSHOT_ROOT / "组队当队长邀请公会或者指定好友"

    @staticmethod
    def _red_box(frame):
        """红按钮的外接框（在挑战按钮上方那一带找）。"""
        import numpy as np

        width, height = frame.size
        pixels = np.asarray(frame, dtype=int)
        red, green, blue = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
        mask = (red > 150) & (red > green + 60) & (red > blue + 60)
        band = mask[int(height * 0.74) : int(height * 0.82)]
        columns = np.where(band.mean(axis=0) > 0.15)[0]
        if columns.size == 0:
            return None
        # **行密度只在找到的那几列里算**：按整幅宽度算的话，85 像素宽的按钮
        # 摊到 598 像素上只有 0.14，会被门槛滤掉。
        rows = np.where(band[:, columns.min() : columns.max() + 1].mean(axis=1) > 0.3)[0]
        if rows.size == 0:
            return None
        return (
            columns.min(),
            int(height * 0.74) + rows.min(),
            columns.max(),
            int(height * 0.74) + rows.max(),
        )

    @staticmethod
    def _frame(path):
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE

        with Image.open(path) as source:
            frame = source.convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        return frame

    def test_落点在三种已匹配画面的请离按钮上(self):
        from wechat_helper.config import load_regions_config

        region = load_regions_config()["请离按钮"]
        shots = (
            ("彩虹·未准备", self._SHOTS / "07彩虹关-已经匹配到队友，队友还未准备.png"),
            ("彩虹·已准备", self._SHOTS / "08彩虹关-已经匹配到队友，队友已准备.png"),
            ("非彩虹·已匹配", self._SHOTS / "06非彩虹关-已经匹配到队友.png"),
        )

        for label, path in shots:
            with self.subTest(画面=label):
                frame = self._frame(path)
                box = self._red_box(frame)
                self.assertIsNotNone(box, msg="这张图里没找到红色的请离按钮")
                left, top, right, bottom = box
                x = (region.x + region.width / 2) * frame.width
                y = (region.y + region.height / 2) * frame.height

                self.assertTrue(
                    left <= x <= right and top <= y <= bottom,
                    msg=f"落点 ({x:.0f},{y:.0f}) 不在请离按钮 {box} 里",
                )

"""召唤与强化的分段节奏。"""
import unittest

from wechat_helper.policy.spend_policy import (
    MAX_SAVE_SECONDS, SUMMON, UPGRADE, WAIT, SpendPacer, SpendSettings, carry_star,
)


def _走(p, n=1, **kw):
    kw = {"can_summon": True, "can_upgrade": True, "has_empty": True, "below_min": False, **kw}
    出 = []
    for _ in range(n):
        a = p.decide(**kw)
        p.note(a)
        出.append(a)
    return 出


class 分段Tests(unittest.TestCase):
    def test_开局只招募不强化(self):
        self.assertEqual([SUMMON] * 8, _走(SpendPacer(), 8))

    def test_招满过一次后每召唤四次强化一次(self):
        p = SpendPacer()
        p.observe(board_full=True, star=1)
        self.assertEqual([SUMMON] * 4 + [UPGRADE] + [SUMMON] * 4 + [UPGRADE], _走(p, 10))

    def test_主C成型后每强化三次召唤一次_且不回退(self):
        p = SpendPacer()
        p.observe(board_full=False, star=3)
        p.observe(board_full=False, star=0)
        self.assertEqual(([UPGRADE] * 3 + [SUMMON]) * 2, _走(p, 8))

    def test_轮到强化钱不够就攒着_攒太久放一次召唤(self):
        t = [0.0]
        p = SpendPacer(clock=lambda: t[0])
        p.observe(board_full=True, star=3)
        self.assertEqual([WAIT], _走(p, can_upgrade=False))
        t[0] = MAX_SAVE_SECONDS
        self.assertEqual([SUMMON], _走(p, can_upgrade=False))

    def test_少于下限先招_没空格只强化(self):
        p = SpendPacer()
        p.observe(board_full=True, star=3)
        self.assertEqual([SUMMON], _走(p, below_min=True))
        self.assertEqual([UPGRADE] * 5, _走(p, 5, has_empty=False, can_summon=False))

    def test_次数设零(self):
        p = SpendPacer(SpendSettings(upgrades_per_summon=0))
        p.observe(board_full=True, star=3)
        self.assertEqual([UPGRADE] * 6, _走(p, 6))

    def test_新的一局从头来(self):
        p = SpendPacer()
        p.observe(board_full=True, star=3)
        p.reset()
        self.assertEqual("铺场", p.phase)

    def test_主线_开局固定招五次_有主C买得起也不强化(self):
        """使用者 2026-12-27：开局招 5 个之后才能强化。数的是召唤次数，不是场上人数。"""
        p = SpendPacer(SpendSettings(opening_summons=5))
        self.assertEqual([SUMMON] * 5 + [UPGRADE] * 3, _走(p, 8, carry_present=True))

    def test_主线_没有主C只召唤不强化_主C出来才强化(self):
        p = SpendPacer(SpendSettings(opening_summons=5))
        self.assertEqual([SUMMON] * 12, _走(p, 12))
        self.assertEqual([UPGRADE], _走(p, carry_present=True))

    def test_主线_有主C但强化买不起就召唤(self):
        p = SpendPacer(SpendSettings(opening_summons=5))
        _走(p, 5)
        self.assertEqual([SUMMON], _走(p, can_upgrade=False, carry_present=True))

    def test_主线_招不了也没主C_有空格就等_坐满了才强化(self):
        p = SpendPacer(SpendSettings(opening_summons=5))
        _走(p, 5)
        self.assertEqual([WAIT], _走(p, can_summon=False))
        self.assertEqual([UPGRADE], _走(p, can_summon=False, has_empty=False))

    def test_主线_新的一局重新数开局(self):
        p = SpendPacer(SpendSettings(opening_summons=5))
        _走(p, 6, carry_present=True)
        p.reset()
        self.assertEqual([SUMMON], _走(p, carry_present=True))

    def test_主线_连点三次强化没弹选卡就先招一次(self):
        """实机 2026-12-27 10:30：强化没点中，每 0.7 秒点一下，连点几十下。"""
        p = SpendPacer(SpendSettings(opening_summons=5))
        _走(p, 5)
        self.assertEqual([UPGRADE] * 3 + [SUMMON, UPGRADE], _走(p, 5, carry_present=True))
        p.card_shown()
        self.assertEqual([UPGRADE] * 3, _走(p, 3, carry_present=True))

    def test_合作不受主C在场影响(self):
        self.assertEqual([SUMMON], _走(SpendPacer(), carry_present=True))

    def test_主C星级(self):
        盘 = [("白蛇", 2), None, ("白蛇", None), ("天使", 4)]
        self.assertEqual(2, carry_star(盘, "白蛇"))
        self.assertEqual(0, carry_star(盘, None))


if __name__ == "__main__":
    unittest.main()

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

    def test_主C星级(self):
        盘 = [("白蛇", 2), None, ("白蛇", None), ("天使", 4)]
        self.assertEqual(2, carry_star(盘, "白蛇"))
        self.assertEqual(0, carry_star(盘, None))


if __name__ == "__main__":
    unittest.main()

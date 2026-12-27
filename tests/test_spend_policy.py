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

    def test_主线_招到六个就强化一次_之后间隔越来越长(self):
        """强化费用 100、200、400…涨得比召唤快，所以两次强化之间招的次数跟着加。"""
        p = SpendPacer(SpendSettings(opening_heroes=6))
        开局 = [_走(p, heroes=n)[0] for n in range(6)]
        self.assertEqual([SUMMON] * 6, 开局)
        self.assertEqual(
            [UPGRADE, SUMMON, UPGRADE, SUMMON, SUMMON, UPGRADE, SUMMON, SUMMON, SUMMON, UPGRADE],
            _走(p, 10, heroes=6))

    def test_主线_间隔最多六次_主C成型后减半(self):
        p = SpendPacer(SpendSettings(opening_heroes=6))
        _走(p, 9, has_empty=False, can_summon=False, heroes=14)
        self.assertEqual([SUMMON] * 6 + [UPGRADE], _走(p, 7, heroes=9))
        p.observe(board_full=False, star=3)
        self.assertEqual([SUMMON] * 3 + [UPGRADE], _走(p, 4, heroes=9))

    def test_主线_合成后人太少先补_没满过也会强化(self):
        p = SpendPacer(SpendSettings(opening_heroes=6))
        _走(p, heroes=6)
        self.assertEqual([SUMMON], _走(p, heroes=3))

    def test_主线_该召唤但招不起_够强化就强化(self):
        p = SpendPacer(SpendSettings(opening_heroes=6))
        _走(p, 2, heroes=6)
        self.assertEqual([UPGRADE], _走(p, can_summon=False, heroes=6))

    def test_主线_主C在场且买得起就强化(self):
        """使用者 2026-12-27：召唤价早超过强化了还在招。主C在场时，钱够就一定先强化。"""
        p = SpendPacer(SpendSettings(opening_heroes=6))
        self.assertEqual([UPGRADE] * 5, _走(p, 5, heroes=3, carry_present=True))

    def test_主线_主C在场但强化买不起_照原节奏(self):
        p = SpendPacer(SpendSettings(opening_heroes=6))
        self.assertEqual([SUMMON], _走(p, heroes=3, can_upgrade=False, carry_present=True))

    def test_合作不受主C在场影响(self):
        self.assertEqual([SUMMON], _走(SpendPacer(), carry_present=True))

    def test_主C星级(self):
        盘 = [("白蛇", 2), None, ("白蛇", None), ("天使", 4)]
        self.assertEqual(2, carry_star(盘, "白蛇"))
        self.assertEqual(0, carry_star(盘, None))


if __name__ == "__main__":
    unittest.main()

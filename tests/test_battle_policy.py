import unittest

from wechat_helper.policy.battle_policy import BattleSnapshot, choose_battle_action


def _snapshot(**overrides) -> BattleSnapshot:
    """构造一个「什么都买得起、盘上还有空位」的基准快照，测试只改关心的字段。"""
    defaults = dict(
        hero_count=3,
        unlocked_slots=7,
        occupied_slots=3,
        merge_available=False,
        can_afford_summon=True,
        can_afford_upgrade=True,
        summon_cost=90,
        upgrade_cost=100,
    )
    defaults.update(overrides)
    return BattleSnapshot(**defaults)


class BattlePolicyTests(unittest.TestCase):
    def test_waits_when_neither_action_is_affordable(self):
        snapshot = _snapshot(can_afford_summon=False, can_afford_upgrade=False)

        self.assertEqual(choose_battle_action(snapshot), "wait")

    def test_upgrades_when_summon_cost_is_higher_and_upgrade_is_affordable(self):
        snapshot = _snapshot(summon_cost=110, upgrade_cost=100)

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_summons_until_five_heroes_when_an_empty_unlocked_slot_exists(self):
        snapshot = _snapshot(
            hero_count=4, occupied_slots=4, summon_cost=30, upgrade_cost=100
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_does_not_summon_when_all_unlocked_slots_are_occupied(self):
        snapshot = _snapshot(
            hero_count=7, occupied_slots=7, summon_cost=30, upgrade_cost=100
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_summons_when_upgrade_is_unaffordable_and_heroes_already_reached_five(self):
        """英雄够 5 个后强化优先，但强化买不起时应改为召唤，而不是干等。"""
        snapshot = _snapshot(
            hero_count=6, occupied_slots=6, unlocked_slots=9, can_afford_upgrade=False
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_merges_before_other_battle_actions(self):
        snapshot = _snapshot(hero_count=7, occupied_slots=7, merge_available=True)

        self.assertEqual(choose_battle_action(snapshot), "merge")

    def test_affordability_comes_from_flags_not_from_coin_arithmetic(self):
        """费用破千会显示成 1.0K，读不出数值；可支付性只认视觉层给的标志。"""
        snapshot = _snapshot(
            can_afford_summon=False,
            can_afford_upgrade=True,
            summon_cost=None,
            upgrade_cost=None,
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_skips_cost_comparison_rule_when_costs_are_unreadable(self):
        """费用未识别时不能假设谁贵，「召唤更贵则先强化」这条规则只能跳过。"""
        snapshot = _snapshot(hero_count=4, occupied_slots=4, summon_cost=None, upgrade_cost=None)

        self.assertEqual(choose_battle_action(snapshot), "summon")


class WaitInvariantTests(unittest.TestCase):
    """`wait` 只允许出现在「强化不了**且**召唤不了」的情况下。

    这是个穷举不变量测试，不是某一条规则的用例：只要将来有人往决策链里插了
    一条提前返回 `wait` 的分支，或者把兜底的召唤/强化分支删掉，这里立刻失败。
    """

    def test_wait_is_returned_only_when_neither_action_is_possible(self):
        from itertools import product

        for afford_summon, afford_upgrade, has_empty_slot, heroes in product(
            (True, False), (True, False), (True, False), (2, 5, 8)
        ):
            unlocked = 9
            occupied = unlocked - 1 if has_empty_slot else unlocked
            snapshot = _snapshot(
                hero_count=heroes,
                unlocked_slots=unlocked,
                occupied_slots=occupied,
                can_afford_summon=afford_summon,
                can_afford_upgrade=afford_upgrade,
            )

            action = choose_battle_action(snapshot)
            # 「召唤不了」既包括买不起，也包括棋盘没空位。
            can_summon = afford_summon and has_empty_slot
            with self.subTest(
                afford_summon=afford_summon,
                afford_upgrade=afford_upgrade,
                has_empty_slot=has_empty_slot,
                heroes=heroes,
            ):
                if can_summon or afford_upgrade:
                    self.assertNotEqual(action, "wait", msg="还有得做就不该等着")
                else:
                    self.assertEqual(action, "wait")

    def test_a_full_board_counts_as_being_unable_to_summon(self):
        """棋盘占满时就算买得起召唤也召唤不了，强化又买不起才是真的没事可做。"""
        snapshot = _snapshot(
            hero_count=9,
            unlocked_slots=9,
            occupied_slots=9,
            can_afford_summon=True,
            can_afford_upgrade=False,
        )

        self.assertEqual(choose_battle_action(snapshot), "wait")


if __name__ == "__main__":
    unittest.main()

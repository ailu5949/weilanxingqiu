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


if __name__ == "__main__":
    unittest.main()

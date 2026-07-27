import unittest

from wechat_helper.policy.battle_policy import BattleSnapshot, choose_battle_action


class BattlePolicyTests(unittest.TestCase):
    def test_waits_when_neither_action_is_affordable(self):
        snapshot = BattleSnapshot(
            coins=20,
            summon_cost=30,
            upgrade_cost=100,
            hero_count=3,
            unlocked_slots=7,
            occupied_slots=3,
            merge_available=False,
        )

        self.assertEqual(choose_battle_action(snapshot), "wait")

    def test_upgrades_when_summon_cost_is_higher_and_upgrade_is_affordable(self):
        snapshot = BattleSnapshot(
            coins=100,
            summon_cost=110,
            upgrade_cost=100,
            hero_count=2,
            unlocked_slots=7,
            occupied_slots=2,
            merge_available=False,
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_summons_until_five_heroes_when_an_empty_unlocked_slot_exists(self):
        snapshot = BattleSnapshot(
            coins=100,
            summon_cost=30,
            upgrade_cost=100,
            hero_count=4,
            unlocked_slots=7,
            occupied_slots=4,
            merge_available=False,
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_does_not_summon_when_all_unlocked_slots_are_occupied(self):
        snapshot = BattleSnapshot(
            coins=200,
            summon_cost=30,
            upgrade_cost=100,
            hero_count=7,
            unlocked_slots=7,
            occupied_slots=7,
            merge_available=False,
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_merges_before_other_battle_actions(self):
        snapshot = BattleSnapshot(
            coins=200,
            summon_cost=30,
            upgrade_cost=100,
            hero_count=7,
            unlocked_slots=7,
            occupied_slots=7,
            merge_available=True,
        )

        self.assertEqual(choose_battle_action(snapshot), "merge")


if __name__ == "__main__":
    unittest.main()

import unittest

from wechat_helper.policy.battle_policy import (
    BattleSnapshot,
    choose_battle_action,
    find_merge_pair,
)


class MergePairTests(unittest.TestCase):
    """从「每格是哪个英雄、几星」里找出一对可合成的格子。

    规则（CLAUDE.md 战斗规则）：同英雄同星级才能合成，1/2/3 星可合成，
    **4 星不可**。星级认不出的格子（``None``）一律不参与——宁可漏掉一次合成，
    也不能把两个不确定的格子拖到一起。
    """

    def test_finds_two_slots_with_the_same_hero_and_star(self):
        slots = [("暴风", 1), None, ("雪姬", 2), ("暴风", 1)]

        self.assertEqual(find_merge_pair(slots), (0, 3))

    def test_ignores_slots_whose_star_is_unknown(self):
        slots = [("暴风", 1), None, None, ("安妮", 3)]

        self.assertIsNone(find_merge_pair(slots))

    def test_four_star_heroes_cannot_be_merged(self):
        slots = [("暴风", 4), ("暴风", 4), ("雪姬", 1)]

        self.assertIsNone(find_merge_pair(slots))

    def test_same_hero_with_different_stars_is_not_a_pair(self):
        slots = [("暴风", 1), ("暴风", 2), ("暴风", 3)]

        self.assertIsNone(find_merge_pair(slots))

    def test_same_star_with_different_heroes_is_not_a_pair(self):
        slots = [("暴风", 2), ("雪姬", 2), ("安妮", 2)]

        self.assertIsNone(find_merge_pair(slots))

    def test_prefers_the_lowest_star_pair_when_several_are_available(self):
        """先合低星：低星合成便宜且能滚雪球，高星留着等更多同伴。"""
        slots = [("暴风", 3), ("暴风", 3), ("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(find_merge_pair(slots), (2, 3))


class HeroStarCapTests(unittest.TestCase):
    """按英雄单独设定「最高合到几星」。

    战斗中的合成结果是随机的：两个 3 星安妮不一定合出 4 星安妮，也可能合出
    4 星的别的英雄。对于不想要 4 星的英雄，与其赌一把，不如让它停在 3 星，
    把资源留给真正想堆的英雄。

    未设置的英雄沿用默认上限 4 星（即 1/2/3 星可合、4 星是终态），与原先
    `MAX_MERGEABLE_STAR = 3` 的行为完全一致。
    """

    def test_hero_capped_at_three_does_not_merge_two_three_stars(self):
        slots = [("安妮", 3), ("安妮", 3)]

        self.assertIsNone(find_merge_pair(slots, max_star_by_hero={"安妮": 3}))

    def test_capped_hero_still_merges_below_the_cap(self):
        """上限 3 星只挡「合成 4 星」这一步，2 星合 3 星照常。"""
        slots = [("安妮", 2), ("安妮", 2)]

        self.assertEqual(find_merge_pair(slots, max_star_by_hero={"安妮": 3}), (0, 1))

    def test_other_heroes_keep_the_default_cap(self):
        """给安妮设上限不影响别的英雄。"""
        slots = [("安妮", 3), ("安妮", 3), ("暴风", 3), ("暴风", 3)]

        self.assertEqual(find_merge_pair(slots, max_star_by_hero={"安妮": 3}), (2, 3))

    def test_no_cap_config_behaves_exactly_as_before(self):
        slots = [("安妮", 3), ("安妮", 3)]

        self.assertEqual(find_merge_pair(slots), (0, 1))
        self.assertEqual(find_merge_pair(slots, max_star_by_hero={}), (0, 1))

    def test_cap_of_one_stops_merging_entirely_for_that_hero(self):
        """上限 1 星等于「这个英雄完全不参与合成」。"""
        slots = [("安妮", 1), ("安妮", 1)]

        self.assertIsNone(find_merge_pair(slots, max_star_by_hero={"安妮": 1}))


def _snapshot(**overrides) -> BattleSnapshot:
    """构造一个「什么都买得起、盘上还有空位」的基准快照，测试只改关心的字段。"""
    defaults = dict(
        hero_count=3,
        unlocked_slots=7,
        occupied_slots=3,
        merge_pair=None,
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
        snapshot = _snapshot(hero_count=7, occupied_slots=7, merge_pair=(0, 1))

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

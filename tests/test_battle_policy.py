import unittest

from wechat_helper.policy.battle_policy import (
    BOARD_SLOT_COUNT,
    BattleSnapshot,
    choose_battle_action,
    find_merge_pair,
)


class MergePairTests(unittest.TestCase):
    """从「每格是哪个英雄、几星」里找出一对可合成的格子。

    规则（CLAUDE.md 战斗规则）：同英雄同星级才能合成，1/2/3 星可合成，
    **4 星不可**。星级认不出的格子一律不参与配对——宁可漏掉一次合成，
    也不能把两个不确定的格子拖到一起。

    本组用例统一传 ``default_min_keep=0``，把「最少保留几个」这条规则关掉，
    以便隔离验证配对规则本身；保留规则由 :class:`HeroMinKeepTests` 单独覆盖。
    """

    @staticmethod
    def _pair(slots):
        return find_merge_pair(slots, default_min_keep=0)

    def test_finds_two_slots_with_the_same_hero_and_star(self):
        slots = [("暴风", 1), None, ("雪姬", 2), ("暴风", 1)]

        self.assertEqual(self._pair(slots), (0, 3))

    def test_ignores_slots_whose_star_is_unknown(self):
        slots = [("暴风", 1), None, None, ("安妮", 3)]

        self.assertIsNone(self._pair(slots))

    def test_four_star_heroes_cannot_be_merged(self):
        slots = [("暴风", 4), ("暴风", 4), ("雪姬", 1)]

        self.assertIsNone(self._pair(slots))

    def test_same_hero_with_different_stars_is_not_a_pair(self):
        slots = [("暴风", 1), ("暴风", 2), ("暴风", 3)]

        self.assertIsNone(self._pair(slots))

    def test_same_star_with_different_heroes_is_not_a_pair(self):
        slots = [("暴风", 2), ("雪姬", 2), ("安妮", 2)]

        self.assertIsNone(self._pair(slots))

    def test_prefers_the_lowest_star_pair_when_several_are_available(self):
        """先合低星：低星合成便宜且能滚雪球，高星留着等更多同伴。"""
        slots = [("暴风", 3), ("暴风", 3), ("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(self._pair(slots), (2, 3))

    def test_hero_with_unknown_star_does_not_pair_up(self):
        """星级未知的格子能表达出来（`(英雄, None)`），但不参与配对。"""
        slots = [("暴风", None), ("暴风", None)]

        self.assertIsNone(self._pair(slots))

    def test_hero_with_unknown_star_does_not_block_others(self):
        slots = [("暴风", None), ("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(self._pair(slots), (1, 2))


class HeroMinKeepTests(unittest.TestCase):
    """在场最少保留几个——合成会把某个英雄从场上抹掉。

    合成消耗 **2 个**、产出 **1 个**，而产出的**可能是别的英雄**。因此要保证
    事后场上还剩得下 N 个，必须按最坏情况算：``该英雄总数 - 2 >= N``。

    用户的原话：「我要求在场最少要有一个雪姬，那么当雪姬只有 2 个的时候不再
    合成，如果有 3 个的时候，其中两个星级一样，可以合成」——正是这个判据。

    **默认每个英雄保留 1 个**（未列出的英雄同样适用），因此默认情况下同种英雄
    要有 3 个才谈得上合成。设成 0 表示这个英雄不必保留。
    """

    def test_two_of_a_kind_do_not_merge_when_one_must_remain(self):
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertIsNone(find_merge_pair(slots, min_keep_by_hero={"雪姬": 1}))

    def test_three_of_a_kind_may_merge_the_matching_pair(self):
        """三个雪姬、其中两个同星级：合掉那两个，仍保得住一个。"""
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]

        self.assertEqual(find_merge_pair(slots, min_keep_by_hero={"雪姬": 1}), (0, 1))

    def test_zero_means_no_reservation(self):
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(find_merge_pair(slots, min_keep_by_hero={"雪姬": 0}), (0, 1))

    def test_default_keeps_one_of_every_hero(self):
        """没写进配置的英雄同样保留 1 个——默认值不是「不限制」。"""
        slots = [("暴风", 2), ("暴风", 2)]

        self.assertIsNone(find_merge_pair(slots))
        self.assertEqual(find_merge_pair(slots, default_min_keep=0), (0, 1))

    def test_reservation_is_per_hero(self):
        """给雪姬设保留不影响别的英雄。"""
        slots = [("雪姬", 1), ("雪姬", 1), ("暴风", 1), ("暴风", 1), ("暴风", 1)]

        pair = find_merge_pair(slots, min_keep_by_hero={"雪姬": 1, "暴风": 0})

        self.assertEqual(pair, (2, 3), msg="雪姬只有 2 个不能动，应改合暴风")

    def test_unknown_star_slots_still_count_towards_the_total(self):
        """星级认不出的格子照样算进「在场几个」——否则会把数量数少、白白拒掉合成。

        星级未知率实测约 12.5%，三个雪姬里有一个认不出的概率约三分之一。
        若不计入，明明有 3 个却被当成 2 个，合成会被无谓地挡下来。
        """
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", None)]

        self.assertEqual(find_merge_pair(slots, min_keep_by_hero={"雪姬": 1}), (0, 1))

    def test_keeping_two_needs_four_on_board(self):
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]

        self.assertIsNone(find_merge_pair(slots, min_keep_by_hero={"雪姬": 2}))

        with_four = slots + [("雪姬", 4)]
        self.assertEqual(find_merge_pair(with_four, min_keep_by_hero={"雪姬": 2}), (0, 1))


class MinHeroesOnBoardTests(unittest.TestCase):
    """场上英雄总数不够时不合成——先把场面铺开，再考虑合。

    与 `min_keep_by_hero` 是两条不同的规则：那条管「某个英雄别被合没了」，
    这条管「整体场面太薄的时候别急着合」。合成会让场上少一个英雄，开局人少
    时合掉一对，输出反而更弱。

    默认 0（不限制），与本条规则加入之前的行为一致。
    """

    def test_does_not_merge_when_the_board_is_too_thin(self):
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]

        self.assertIsNone(
            find_merge_pair(slots, default_min_keep=0, min_heroes_on_board=6)
        )

    def test_merges_once_the_board_is_full_enough(self):
        slots = [("雪姬", 1), ("雪姬", 1)] + [("暴风", 1)] * 4

        self.assertEqual(
            find_merge_pair(slots, default_min_keep=0, min_heroes_on_board=6), (0, 1)
        )

    def test_zero_means_no_restriction(self):
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(
            find_merge_pair(slots, default_min_keep=0, min_heroes_on_board=0), (0, 1)
        )

    def test_default_is_no_restriction(self):
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(find_merge_pair(slots, default_min_keep=0), (0, 1))

    def test_uses_the_authoritative_count_when_given(self):
        """格子状态判定比英雄身份识别可靠，给了权威数量就以它为准。

        识别层可能认不出某些格子里的英雄（在 `slots` 里记为 `None`），但棋盘
        格子状态知道那里站着人。拿身份识别的结果去数会数少，白白挡下合成。
        """
        slots = [("雪姬", 1), ("雪姬", 1), None, None, None, None]

        self.assertEqual(
            find_merge_pair(
                slots, default_min_keep=0, min_heroes_on_board=6, heroes_on_board=6
            ),
            (0, 1),
        )

    def test_falls_back_to_counting_slots_without_an_authoritative_count(self):
        slots = [("雪姬", 1), ("雪姬", 1), None, None, None, None]

        self.assertIsNone(
            find_merge_pair(slots, default_min_keep=0, min_heroes_on_board=6)
        )


class BoardSlotCountTests(unittest.TestCase):
    def test_matches_the_real_board_layout(self):
        """纯逻辑层的格数常量必须与识别层的候选格位一一对应。

        这里刻意复制了一个数字（而不是 import），因为 `board_detector` 会拉
        OpenCV 与 numpy，而 `config` 校验不该为一个数字把整套视觉库拖进来。
        代价是两处可能走散，用这条测试锁住。
        """
        from wechat_helper.board_detector import CANDIDATE_SLOTS

        self.assertEqual(BOARD_SLOT_COUNT, len(CANDIDATE_SLOTS))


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

        self.assertIsNone(find_merge_pair(slots, max_star_by_hero={"安妮": 3}, default_min_keep=0))

    def test_capped_hero_still_merges_below_the_cap(self):
        """上限 3 星只挡「合成 4 星」这一步，2 星合 3 星照常。"""
        slots = [("安妮", 2), ("安妮", 2)]

        self.assertEqual(find_merge_pair(slots, max_star_by_hero={"安妮": 3}, default_min_keep=0), (0, 1))

    def test_other_heroes_keep_the_default_cap(self):
        """给安妮设上限不影响别的英雄。"""
        slots = [("安妮", 3), ("安妮", 3), ("暴风", 3), ("暴风", 3)]

        self.assertEqual(find_merge_pair(slots, max_star_by_hero={"安妮": 3}, default_min_keep=0), (2, 3))

    def test_no_cap_config_behaves_exactly_as_before(self):
        slots = [("安妮", 3), ("安妮", 3)]

        self.assertEqual(find_merge_pair(slots, default_min_keep=0), (0, 1))
        self.assertEqual(
            find_merge_pair(slots, max_star_by_hero={}, default_min_keep=0), (0, 1)
        )

    def test_cap_of_one_stops_merging_entirely_for_that_hero(self):
        """上限 1 星等于「这个英雄完全不参与合成」。"""
        slots = [("安妮", 1), ("安妮", 1)]

        self.assertIsNone(find_merge_pair(slots, max_star_by_hero={"安妮": 1}, default_min_keep=0))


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

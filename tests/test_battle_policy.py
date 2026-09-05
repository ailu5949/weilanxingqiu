import unittest

from wechat_helper.policy.battle_policy import (
    BOARD_SLOT_COUNT,
    BattleSnapshot,
    BoardUnlockFloor,
    ForcedMergeConfirmer,
    HeroMergeRule,
    MergeDecision,
    MergeRules,
    _board_is_stuck,
    choose_battle_action,
    decide_merge,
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
        return find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0)))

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

    def test_prefers_the_lowest_star_pair_when_no_priority_is_configured(self):
        """没配优先级时先合低星：低星合成便宜且能滚雪球，高星留着等更多同伴。

        **配了优先级就以优先级为准**，见 `合成优先级Tests`——使用者拍板
        （2026-08-09）：「非僵局要看优先级」。
        """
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

        self.assertIsNone(find_merge_pair(slots, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=1)})))

    def test_three_of_a_kind_may_merge_the_matching_pair(self):
        """三个雪姬、其中两个同星级：合掉那两个，仍保得住一个。"""
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]

        self.assertEqual(find_merge_pair(slots, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=1)})), (0, 1))

    def test_zero_means_no_reservation(self):
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(find_merge_pair(slots, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=0)})), (0, 1))

    def test_default_keeps_one_of_every_hero(self):
        """没写进配置的英雄同样保留 1 个——默认值不是「不限制」。"""
        slots = [("暴风", 2), ("暴风", 2)]

        self.assertIsNone(find_merge_pair(slots))
        self.assertEqual(find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0))), (0, 1))

    def test_reservation_is_per_hero(self):
        """给雪姬设保留不影响别的英雄。"""
        slots = [("雪姬", 1), ("雪姬", 1), ("暴风", 1), ("暴风", 1), ("暴风", 1)]

        pair = find_merge_pair(slots, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=1), "暴风": HeroMergeRule(min_keep=0)}))

        self.assertEqual(pair, (2, 3), msg="雪姬只有 2 个不能动，应改合暴风")

    def test_unknown_star_slots_still_count_towards_the_total(self):
        """星级认不出的格子照样算进「在场几个」——否则会把数量数少、白白拒掉合成。

        星级未知率实测约 12.5%，三个雪姬里有一个认不出的概率约三分之一。
        若不计入，明明有 3 个却被当成 2 个，合成会被无谓地挡下来。
        """
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", None)]

        self.assertEqual(find_merge_pair(slots, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=1)})), (0, 1))

    def test_keeping_two_needs_four_on_board(self):
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]

        self.assertIsNone(find_merge_pair(slots, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=2)})))

        with_four = slots + [("雪姬", 4)]
        self.assertEqual(find_merge_pair(with_four, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=2)})), (0, 1))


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
            find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0), min_heroes_on_board=6))
        )

    def test_merges_once_the_board_is_full_enough(self):
        slots = [("雪姬", 1), ("雪姬", 1)] + [("暴风", 1)] * 4

        self.assertEqual(
            find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0), min_heroes_on_board=6)), (0, 1)
        )

    def test_zero_means_no_restriction(self):
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(
            find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0), min_heroes_on_board=0)), (0, 1)
        )

    def test_default_is_no_restriction(self):
        slots = [("雪姬", 1), ("雪姬", 1)]

        self.assertEqual(find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0))), (0, 1))

    def test_uses_the_authoritative_count_when_given(self):
        """格子状态判定比英雄身份识别可靠，给了权威数量就以它为准。

        识别层可能认不出某些格子里的英雄（在 `slots` 里记为 `None`），但棋盘
        格子状态知道那里站着人。拿身份识别的结果去数会数少，白白挡下合成。
        """
        slots = [("雪姬", 1), ("雪姬", 1), None, None, None, None]

        self.assertEqual(
            find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0), min_heroes_on_board=6), heroes_on_board=6),
            (0, 1),
        )

    def test_falls_back_to_counting_slots_without_an_authoritative_count(self):
        slots = [("雪姬", 1), ("雪姬", 1), None, None, None, None]

        self.assertIsNone(
            find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0), min_heroes_on_board=6))
        )


class HeroTotalStarBudgetTests(unittest.TestCase):
    """英雄总星级上限：某英雄在场的星级之和到顶了就不再合它。

    总星级 = 该英雄每个个体星级之和。场上 3 个 3 星暴风 + 1 个 1 星暴风，
    总星级就是 3+3+3+1 = 10。配置暴风 10 星时，只要当前总星级 ≥ 10 就不再
    合成暴风——包括别的英雄合出来的暴风，一并保留。

    与 `max_star_by_hero` 管的是两件事：那条限制**单个**能到几星，这条限制
    **整体投入**。可以允许 4 星暴风，同时限制暴风总共只占 10 星的份额。

    0 表示不限制（与其他规则里「0 = 这条不生效」保持一致）。
    """

    @staticmethod
    def _rules(**budgets):
        """总星级上限之外统一关掉保留规则，隔离验证这一条。"""
        return MergeRules(
            heroes={
                hero: HeroMergeRule(min_keep=0, max_total_star=total)
                for hero, total in budgets.items()
            },
            default_hero=HeroMergeRule(min_keep=0),
        )

    def test_does_not_merge_once_the_budget_is_reached(self):
        """3+3+3+1 = 10，已达上限 10，不再合暴风。"""
        slots = [("暴风", 3), ("暴风", 3), ("暴风", 3), ("暴风", 1)]

        pair = find_merge_pair(slots, self._rules(暴风=10))

        self.assertIsNone(pair)

    def test_merges_while_still_under_the_budget(self):
        """3+3+1 = 7 < 10，可以继续合。"""
        slots = [("暴风", 3), ("暴风", 3), ("暴风", 1)]

        pair = find_merge_pair(slots, self._rules(暴风=10))

        self.assertEqual(pair, (0, 1))

    def test_budget_is_per_hero(self):
        """暴风到顶了就换别的英雄合，而不是整体停摆。"""
        slots = [("暴风", 3), ("暴风", 3), ("暴风", 3), ("暴风", 1), ("雪姬", 1), ("雪姬", 1)]

        pair = find_merge_pair(slots, self._rules(暴风=10))

        self.assertEqual(pair, (4, 5))

    def test_zero_means_no_budget(self):
        slots = [("暴风", 3), ("暴风", 3), ("暴风", 3), ("暴风", 1)]

        pair = find_merge_pair(slots, self._rules(暴风=0))

        self.assertEqual(pair, (0, 1))

    def test_unlisted_heroes_have_no_budget(self):
        slots = [("暴风", 3), ("暴风", 3), ("暴风", 3), ("暴风", 1)]

        self.assertEqual(find_merge_pair(slots, self._rules()), (0, 1))

    def test_unknown_star_contributes_nothing_to_the_total(self):
        """星级认不出的个体没法计入星数，只能当 0 算——方向偏保守地允许合成。"""
        slots = [("暴风", 3), ("暴风", 3), ("暴风", None)]

        pair = find_merge_pair(slots, self._rules(暴风=7))

        self.assertEqual(pair, (0, 1), msg="已知星数只有 6 < 7，应放行")


class MergeOnlyWhenBoardIsFullTests(unittest.TestCase):
    """按英雄的开关：棋盘还有空位时这个英雄不合成。

    用户的例子：8 格开着只站了 3 个 1 星暴风，棋盘没坐满。暴风设了「棋盘未满
    不合成」就按兵不动；同时场上 2 个 1 星安妮设的是「未满也合成」，那就合安妮。
    等 8 格站满、一个空位都没有了，才轮到僵局强制合成那条规则。

    与 `min_heroes_on_board` 的区别：那条是**整体**门槛（场上不够 N 个就谁都
    别合），这条是**按英雄**的（棋盘没坐满时只有这个英雄不合，别人照常）。

    默认关闭（未满也照常合成），与本开关加入之前的行为一致。
    """

    @staticmethod
    def _rules(**flags):
        return MergeRules(
            heroes={
                hero: HeroMergeRule(min_keep=0, merge_only_when_full=flag)
                for hero, flag in flags.items()
            },
            default_hero=HeroMergeRule(min_keep=0),
        )

    def test_hero_waits_while_the_board_still_has_room(self):
        """8 格开着只站了 3 个暴风，暴风设了「未满不合成」——不动。"""
        slots = [("暴风", 1), ("暴风", 1), ("暴风", 1)]

        pair = find_merge_pair(
            slots, self._rules(暴风=True), heroes_on_board=3, unlocked_slots=8
        )

        self.assertIsNone(pair)

    def test_other_heroes_are_unaffected(self):
        """同一局面下，没设这个开关的安妮照常合成。"""
        slots = [("暴风", 1), ("暴风", 1), ("暴风", 1), ("安妮", 1), ("安妮", 1)]

        pair = find_merge_pair(
            slots, self._rules(暴风=True, 安妮=False), heroes_on_board=5, unlocked_slots=8
        )

        self.assertEqual(pair, (3, 4), msg="暴风按兵不动，安妮照合")

    def test_hero_merges_once_the_board_is_full(self):
        """8 格坐满 8 个，暴风的开关条件满足，可以合了。"""
        slots = [("暴风", 1), ("暴风", 1)] + [("河掌柜", 4)] * 6

        pair = find_merge_pair(
            slots, self._rules(暴风=True), heroes_on_board=8, unlocked_slots=8
        )

        self.assertEqual(pair, (0, 1))

    def test_switch_off_means_merge_regardless(self):
        slots = [("暴风", 1), ("暴风", 1), ("暴风", 1)]

        pair = find_merge_pair(
            slots, self._rules(暴风=False), heroes_on_board=3, unlocked_slots=8
        )

        self.assertEqual(pair, (0, 1))

    def test_default_is_off(self):
        slots = [("暴风", 1), ("暴风", 1), ("暴风", 1)]

        pair = find_merge_pair(
            slots,
            MergeRules(default_hero=HeroMergeRule(min_keep=0)),
            heroes_on_board=3,
            unlocked_slots=8,
        )

        self.assertEqual(pair, (0, 1))

    def test_unknown_board_state_is_treated_as_not_full(self):
        """拿不到棋盘数量时按「没坐满」处理——开关的本意是保守等待。"""
        slots = [("暴风", 1), ("暴风", 1), ("暴风", 1)]

        self.assertIsNone(find_merge_pair(slots, self._rules(暴风=True)))


class 合成优先级Tests(unittest.TestCase):
    """**常规局面也按「合成优先级」挑英雄**（使用者拍板 2026-08-09）。

    起因是实机 21:05 那一局：两个 1 星美人鱼与两个 1 星剑仙同时在场，程序先合了
    剑仙——而优先级里美人鱼排第 2、剑仙排最后。查下来那一帧确实是僵局（坐满
    10/10 未开满 12），美人鱼又有一个星级读不出，所以当时的行为符合规则；但顺带
    暴露了一条：**常规局面原先根本不看这个顺序**，只「先合低星」，同星级时按格位
    先后。使用者要的是「僵局才不看，非僵局要看优先级」。

    与僵局那条**共用同一套排序**（`_pick_pair`）：优先级第一、同英雄内先合低星、
    没列进顺序的英雄排最后。两套排序规则各写一份，迟早会漂。
    """

    def test_同星级时按优先级挑英雄(self):
        """使用者那一帧的原型：两对都是 1 星，美人鱼排在剑仙前面。"""
        slots = [("剑仙", 1), ("剑仙", 1), ("美人鱼", 1), ("美人鱼", 1)]

        decision = decide_merge(
            slots,
            MergeRules(
                merge_priority=("美人鱼", "剑仙"),
                heroes={
                    "美人鱼": HeroMergeRule(min_keep=0),
                    "剑仙": HeroMergeRule(min_keep=0),
                },
            ),
        )

        self.assertEqual(decision.pair, (2, 3))
        self.assertIn("美人鱼", decision.reason)

    def test_优先级压过先合低星(self):
        """**这是这次改动真正的代价，写死它。** 高星的高优先英雄会插到低星前面。"""
        slots = [("美人鱼", 3), ("美人鱼", 3), ("雪姬", 1), ("雪姬", 1)]

        decision = decide_merge(
            slots,
            MergeRules(
                merge_priority=("美人鱼", "雪姬"),
                heroes={
                    "美人鱼": HeroMergeRule(min_keep=0),
                    "雪姬": HeroMergeRule(min_keep=0),
                },
            ),
        )

        self.assertEqual(decision.pair, (0, 1), msg="美人鱼排在前面，先把它拉高")

    def test_同英雄内仍然先合低星(self):
        slots = [("美人鱼", 2), ("美人鱼", 2), ("美人鱼", 1), ("美人鱼", 1)]

        decision = decide_merge(
            slots,
            MergeRules(
                merge_priority=("美人鱼",),
                heroes={"美人鱼": HeroMergeRule(min_keep=0)},
            ),
        )

        self.assertEqual(decision.pair, (2, 3))

    def test_没列进顺序的英雄排最后(self):
        """否则配了顺序之后，没列出来的英雄就再也合不了了。"""
        slots = [("安妮", 1), ("安妮", 1), ("美人鱼", 3), ("美人鱼", 3)]

        decision = decide_merge(
            slots,
            MergeRules(
                merge_priority=("美人鱼",),
                heroes={
                    "美人鱼": HeroMergeRule(min_keep=0),
                    "安妮": HeroMergeRule(min_keep=0),
                },
            ),
        )

        self.assertEqual(decision.pair, (2, 3))

    def test_没配优先级时退回先合低星(self):
        """出厂方案都配了顺序，但直接构造 `MergeRules` 的调用方未必——
        那时不该变成「按格位先后」这种没人预期的行为。"""
        slots = [("美人鱼", 3), ("美人鱼", 3), ("雪姬", 1), ("雪姬", 1)]

        decision = decide_merge(
            slots,
            MergeRules(
                heroes={
                    "美人鱼": HeroMergeRule(min_keep=0),
                    "雪姬": HeroMergeRule(min_keep=0),
                }
            ),
        )

        self.assertEqual(decision.pair, (2, 3))

    def test_优先级不能绕过逐英雄的限制(self):
        """它只管**在合法候选里**挑谁，不是又一条破例通道。"""
        slots = [("美人鱼", 3), ("美人鱼", 3), ("雪姬", 1), ("雪姬", 1)]

        decision = decide_merge(
            slots,
            MergeRules(
                merge_priority=("美人鱼", "雪姬"),
                heroes={
                    "美人鱼": HeroMergeRule(max_star=3, min_keep=0),
                    "雪姬": HeroMergeRule(min_keep=0),
                },
            ),
        )

        self.assertEqual(decision.pair, (2, 3), msg="美人鱼被最高星级挡下，轮到雪姬")


class ForcedMergeWhenBoardIsStuckTests(unittest.TestCase):
    """棋盘坐满、格子又没开满 12 时**强制合成**。

    为什么要有这条：格子要靠召唤解锁（每召唤 5 次随机开 1 格），而召唤需要空格。
    棋盘一旦坐满，不合成就再也召唤不了，格子永远停在当前数量。

    ## 2026-09-06 翻转：它不再凌驾于逐英雄的保护设置之上

    **原先这条规则无视全部配置**，理由写在上面那段里：使用者设那些限制时不会
    想到它们合起来会锁死棋盘。那个理由本身没错，但代价估错了——

    实机 2026-09-06 01:07:04，使用者给暴风配了「最少保留=3」而场上只有 3 个，
    于是同一行日志里出现了自相矛盾的两半：

        没有合法候选，破例合 暴风1星以免棋盘锁死｜被挡下：暴风1星被挡（最少保留=3）

    而那一局的棋盘其实**没有真的坐满**——是识别把布景塔和一个空格都算成了占用。
    也就是说：一个不可逆的错误合成，起因是一次可恢复的读数错误。

    **使用者拍板：宁可这一局卡住等人回来，也不该不可逆地合掉他要留的英雄。**
    合成不可逆，而「卡住」是可逆的——他回来按一下就继续。

    **唯一仍然让路的是「棋盘未满不合成」**：僵局的前提就是坐满，那条规则的条件
    本来就满足了，继续拿它挡是自相矛盾（2026-09-02 那次实机正是这么卡死的）。

    残留代价照实记：三条保护恰好把所有候选堵死时，这一局确实会停在那儿——
    日志会点名是谁的哪一条挡着，那句话是使用者唯一能拿来行动的东西。
    """

    @staticmethod
    def _full(*slots):
        """构造一个「坐满且格子没开满」的局面：7 格全占，未开满 12。"""
        return list(slots)

    def test_最高星级不再让路(self):
        """原名 `test_forced_merge_overrides_the_star_cap`，断言已翻转。"""
        slots = self._full(*([("安妮", 3)] * 2 + [("雪姬", 4)] * 5))

        pair = find_merge_pair(
            slots,
            MergeRules(heroes={"安妮": HeroMergeRule(max_star=3)}),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertIsNone(pair, msg="合出了使用者明确不要的 4 星，而且不可逆")

    def test_最少保留不再让路(self):
        slots = self._full(*([("雪姬", 1)] * 2 + [("暴风", 4)] * 5))

        pair = find_merge_pair(
            slots,
            MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=5)}),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertIsNone(pair)

    def test_总星级上限不再让路(self):
        slots = self._full(*([("暴风", 3)] * 2 + [("雪姬", 4)] * 5))

        pair = find_merge_pair(
            slots,
            MergeRules(heroes={"暴风": HeroMergeRule(max_total_star=1)}),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertIsNone(pair)

    def test_four_star_is_still_not_mergeable(self):
        """4 星不可合成是游戏硬规则，不是配置，强制合成也绕不过去。"""
        slots = self._full(*([("雪姬", 4)] * 7))

        pair = find_merge_pair(slots, MergeRules(), heroes_on_board=7, unlocked_slots=7)

        self.assertIsNone(pair)

    def test_picks_the_highest_priority_hero(self):
        slots = self._full(
            ("安妮", 1), ("安妮", 1), ("雪姬", 2), ("雪姬", 2), ("暴风", 4), ("暴风", 4), ("河掌柜", 4)
        )

        pair = find_merge_pair(
            slots,
            MergeRules(merge_priority=("雪姬", "安妮")),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertEqual(pair, (2, 3), msg="雪姬排在安妮之前，即便安妮星级更低")

    def test_falls_through_to_the_next_priority_hero(self):
        """最高优先级英雄凑不出同星级对时，换第二优先级。"""
        slots = self._full(
            ("雪姬", 1), ("雪姬", 3), ("安妮", 2), ("安妮", 2), ("暴风", 4), ("暴风", 4), ("河掌柜", 4)
        )

        pair = find_merge_pair(
            slots,
            MergeRules(merge_priority=("雪姬", "安妮")),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertEqual(pair, (2, 3))

    def test_prefers_the_lowest_star_within_the_chosen_hero(self):
        slots = self._full(
            ("雪姬", 3), ("雪姬", 3), ("雪姬", 1), ("雪姬", 1), ("暴风", 4), ("暴风", 4), ("河掌柜", 4)
        )

        pair = find_merge_pair(
            slots,
            MergeRules(merge_priority=("雪姬",)),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertEqual(pair, (2, 3), msg="同一英雄内部先合低星")

    def test_falls_back_to_unlisted_heroes(self):
        """优先级列表里的英雄都没得合时，仍要合别人——否则这条规则自己会僵住。"""
        slots = self._full(
            ("河掌柜", 1), ("河掌柜", 1), ("暴风", 4), ("暴风", 4), ("雪姬", 4), ("雪姬", 4), ("安妮", 4)
        )

        pair = find_merge_pair(
            slots,
            MergeRules(merge_priority=("雪姬", "安妮")),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertEqual(pair, (0, 1))

    def test_does_not_force_when_the_board_still_has_room(self):
        """还有空格就不算僵局，照常走各项限制。"""
        slots = [("安妮", 3), ("安妮", 3)]

        pair = find_merge_pair(
            slots,
            MergeRules(heroes={"安妮": HeroMergeRule(max_star=3)}),
            heroes_on_board=2,
            unlocked_slots=7,
        )

        self.assertIsNone(pair)

    def test_does_not_force_when_all_twelve_slots_are_unlocked(self):
        """12 格全开之后坐满不再是僵局——没有更多格子可解锁了。"""
        slots = [("安妮", 3)] * 12

        pair = find_merge_pair(
            slots,
            MergeRules(heroes={"安妮": HeroMergeRule(max_star=3)}),
            heroes_on_board=12,
            unlocked_slots=12,
        )

        self.assertIsNone(pair)

    def test_needs_the_board_state_to_detect_the_deadlock(self):
        """没拿到格子数量时不会瞎猜僵局，按常规规则走。"""
        slots = [("安妮", 3)] * 7

        pair = find_merge_pair(slots, MergeRules(heroes={"安妮": HeroMergeRule(max_star=3)}))

        self.assertIsNone(pair)


class 僵局时星级读不出也要有出路Tests(unittest.TestCase):
    """僵局 + 星级全部读不出 = 现状是**永久停摆**，必须给一条出路。

    实机 09:30:11：`场上 9/9 格：雪姬?星、剑仙?星、美人鱼1星、安妮?星、雪姬?星、
    安妮?星、剑仙?星`，结论是「凑不出任何可合的一对」。破例通道也只在
    `mergeable` 里挑，而它按设计跳过星级未知的格子——于是坐满了不能召唤、
    不合成格子又开不到 12，棋盘就此停死，日志每帧重复同一句。

    根因已在 `runner._board_slots` 修掉（英雄认得出时沿用记忆里的星级）。
    这里是**第二道**：记忆里也没有东西可沿用时兜底。触发条件是「**凑不出一对
    星级都读得出的**」，不是「一格都读不出」——场上可以有若干格读得出，只要
    它们各自找不到同星级的搭档，僵局照样无解。

    盲拖是安全的：使用者确认，两个 4 星拖到一起**什么都不发生、原地弹回**。
    所以最坏情况只是白拖一次，而不动的代价是这一局彻底报废。**只在僵局的
    最后一档做**——常规局面下「读不出就不合」仍然成立，那时等下一帧毫无损失。
    """

    def test_falls_back_to_two_unknown_stars_of_the_same_hero(self):
        slots = [("雪姬", None), ("剑仙", None), ("雪姬", None)] + [("暴风", 4)] * 4

        decision = decide_merge(
            slots, MergeRules(), heroes_on_board=7, unlocked_slots=7
        )

        self.assertEqual(decision.pair, (0, 2))
        self.assertTrue(decision.forced)
        self.assertIn("星级", decision.reason)

    def test_a_known_pair_always_wins_over_a_blind_one(self):
        """盲拖是最后一档：星级读得出来的对存在时，轮不到它。"""
        slots = [("雪姬", None), ("雪姬", None), ("安妮", 1), ("安妮", 1)] + [
            ("暴风", 4)
        ] * 3

        decision = decide_merge(
            slots, MergeRules(), heroes_on_board=7, unlocked_slots=7
        )

        self.assertEqual(decision.pair, (2, 3))

    def test_does_not_blind_merge_two_different_heroes(self):
        """不同英雄本来就合不了，拖它们纯属白点。"""
        slots = [("雪姬", None), ("安妮", None)] + [("暴风", 4)] * 5

        decision = decide_merge(
            slots, MergeRules(), heroes_on_board=7, unlocked_slots=7
        )

        self.assertIsNone(decision.pair)

    def test_does_not_blind_merge_outside_a_deadlock(self):
        """没坐满时读不出就等下一帧——等是免费的，盲拖不是。"""
        slots = [("雪姬", None), ("雪姬", None)]

        decision = decide_merge(
            slots, MergeRules(), heroes_on_board=2, unlocked_slots=7
        )

        self.assertIsNone(decision.pair)

    def test_blind_merge_follows_the_deadlock_priority(self):
        slots = [("安妮", None), ("安妮", None), ("河掌柜", None), ("河掌柜", None)] + [
            ("暴风", 4)
        ] * 3

        decision = decide_merge(
            slots,
            MergeRules(merge_priority=("河掌柜", "安妮")),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertEqual(decision.pair, (2, 3))


class ForcedMergeStillPrefersLegalPairsTests(unittest.TestCase):
    """僵局强制合成要**先试不违反设置的对**，实在没有才破例。

    实机反馈：明明把暴风的最高星级设成 3，却出现了两个 3 星暴风合成。查下来
    是僵局规则触发了——按「全部让路」的字面实现，它直接挑了优先级最高的英雄，
    哪怕那一对违反了使用者的设置，而当时场上另有完全合法的一对可以合。

    「让路」的本意是**别让棋盘锁死**，不是「破例越多越好」。因此分两轮：
    先在满足全部设置的候选里按优先级挑，一个都没有时才放宽。

    **2026-09-06：第二轮放宽的幅度收窄了。** 它原先无视全部逐英雄限制，现在只
    豁免「棋盘未满不合成」（僵局的前提就是坐满，那条的条件本来就满足了），而
    「最高星级／最少保留／总星级上限」对**明确列在配置里的英雄**继续生效——
    那三条挡的都是不可逆的后果。于是「只要存在可合的对就一定能合」这句不再成立：
    全被保护时这一局会停在那儿，日志点名是谁的哪一条挡着。使用者拍板的取舍是
    「卡住可逆，合掉不可逆」。**走默认值的英雄不算保护**，否则出厂的
    `最少保留=1` 会把这条通道整个关掉。
    """

    @staticmethod
    def _rules():
        return MergeRules(
            heroes={
                "暴风": HeroMergeRule(max_star=3, min_keep=0),
                "河掌柜": HeroMergeRule(max_star=4, min_keep=0),
            },
            default_hero=HeroMergeRule(min_keep=0),
            # 暴风排在河掌柜前面：不分轮次的话会先挑违规的暴风。
            merge_priority=("暴风", "河掌柜"),
        )

    def test_prefers_a_legal_pair_over_a_higher_priority_illegal_one(self):
        slots = [("暴风", 3), ("暴风", 3), ("河掌柜", 1), ("河掌柜", 1)] + [("雪姬", 4)] * 3

        pair = find_merge_pair(slots, self._rules(), heroes_on_board=7, unlocked_slots=7)

        self.assertEqual(
            pair, (2, 3), msg="河掌柜那对完全合法，不该为了优先级去破暴风的星级上限"
        )

    def test_明确配了最高星级时_宁可停下也不破例(self):
        """原名 `test_still_breaks_the_rules_when_nothing_legal_is_left`，断言已翻转。

        场上只剩两个 3 星暴风，而使用者把暴风的最高星级配成了 3——合掉就得到
        一个他明确说不要的 4 星，而且不可逆。这一局停在这儿，等他回来处理。
        """
        slots = [("暴风", 3), ("暴风", 3)] + [("雪姬", 4)] * 5

        pair = find_merge_pair(slots, self._rules(), heroes_on_board=7, unlocked_slots=7)

        self.assertIsNone(pair)

    def test_没明确配的英雄照旧破例(self):
        """收窄的只是「明确列在配置里的英雄」那一部分，通道本身还在。

        不留这一条的话，上面那次翻转看着就像把僵局通道整个关掉了。
        """
        slots = [("哪吒", 3), ("哪吒", 3)] + [("雪姬", 4)] * 5

        pair = find_merge_pair(slots, self._rules(), heroes_on_board=7, unlocked_slots=7)

        self.assertEqual(pair, (0, 1), "哪吒没列在配置里，走默认值，照旧让路")


class MergeDecisionExplanationTests(unittest.TestCase):
    """合成决策要能说清楚「为什么合这一对」「为什么不合」。

    实机上使用者看到两个 3 星暴风被合掉，无从判断是配置没生效还是规则如此
    ——日志里只有「合成拖动 executed」。决策本身必须自带理由。
    """

    def test_explains_a_normal_pick(self):
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]

        decision = decide_merge(slots, MergeRules())

        self.assertEqual(decision.pair, (0, 1))
        self.assertFalse(decision.forced)
        self.assertIn("雪姬", decision.reason)
        self.assertIn("1星", decision.reason)

    def test_explains_a_forced_pick(self):
        slots = [("安妮", 3), ("安妮", 3)] + [("雪姬", 4)] * 5

        decision = decide_merge(
            slots,
            MergeRules(heroes={"安妮": HeroMergeRule(max_star=3)}),
            heroes_on_board=7,
            unlocked_slots=7,
        )

        self.assertTrue(decision.forced)
        self.assertIn("僵局", decision.reason)

    def test_explains_why_nothing_was_merged(self):
        slots = [("雪姬", 1), ("雪姬", 1)]

        decision = decide_merge(slots, MergeRules())

        self.assertIsNone(decision.pair)
        # 结论一句话，明细在 `rejected` 里逐条列——两处都写会让日志同一句说两遍。
        self.assertIn("没有可合的一对", decision.reason)
        self.assertIn("最少保留", "；".join(decision.rejected))

    def test_lists_the_rejected_candidates_with_reasons(self):
        """被挡下的候选要逐条列出原因——这正是「判断是否合理」需要的信息。"""
        slots = [("安妮", 3), ("安妮", 3), ("安妮", 1), ("暴风", 2), ("暴风", 2)]

        decision = decide_merge(
            slots,
            MergeRules(
                heroes={
                    "安妮": HeroMergeRule(max_star=3, min_keep=0),
                    "暴风": HeroMergeRule(max_star=4, min_keep=0, max_total_star=4),
                }
            ),
        )

        text = "；".join(decision.rejected)
        self.assertIn("安妮3星", text)
        self.assertIn("最高星级", text)
        self.assertIn("暴风2星", text)
        self.assertIn("总星级", text)

    def test_says_when_a_hero_cannot_pair_because_its_star_is_unreadable(self):
        """**「星级读不出所以配不成对」也必须写进日志。**

        实机 2026-08-09 21:05：棋盘坐满 10/10、未开满 12（僵局），场面上列着
        `美人鱼1星` 与 `美人鱼?星`，程序却破例去合了排在优先级**最末**的剑仙。
        日志里只有「剑仙被最少保留挡下」，于是「我明明把美人鱼排在前面」这件事
        在日志里**无解**——「?星不参与配对」这条规则只写在代码注释里，看日志的
        人没有理由知道。
        """
        slots = [
            ("美人鱼", 1), ("美人鱼", None),
            ("剑仙", 1), ("剑仙", 1), ("剑仙", 1), ("剑仙", 2),
        ]

        decision = decide_merge(
            slots,
            MergeRules(heroes={"剑仙": HeroMergeRule(max_star=2, min_keep=4)}),
            heroes_on_board=6,
            unlocked_slots=6,
        )

        text = "；".join(decision.rejected)
        self.assertIn("美人鱼", text)
        self.assertIn("星级读不出", text)

    def test_does_not_say_it_when_the_hero_can_pair_anyway(self):
        """读得出的那部分本来就够配对时，这一句是纯噪声。"""
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", None)]

        decision = decide_merge(slots, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=0)}))

        self.assertNotIn("星级读不出", "；".join(decision.rejected))

    def test_does_not_say_it_for_a_lone_hero(self):
        """只有一个的英雄本来就配不成对，与星级读不读得出无关。"""
        slots = [("美人鱼", None), ("雪姬", 1), ("雪姬", 1)]

        decision = decide_merge(slots, MergeRules(heroes={"雪姬": HeroMergeRule(min_keep=0)}))

        self.assertNotIn("美人鱼", "；".join(decision.rejected))

    def test_explains_the_board_is_too_thin(self):
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]

        decision = decide_merge(
            slots, MergeRules(default_hero=HeroMergeRule(min_keep=0), min_heroes_on_board=6)
        )

        self.assertIsNone(decision.pair)
        self.assertIn("场上英雄数下限", decision.reason)

    def test_find_merge_pair_is_the_pair_of_the_decision(self):
        """`find_merge_pair` 只是取决策里的那一对，两者不能各算各的。"""
        slots = [("雪姬", 1), ("雪姬", 1), ("雪姬", 3)]
        rules = MergeRules()

        self.assertEqual(find_merge_pair(slots, rules), decide_merge(slots, rules).pair)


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

        self.assertIsNone(find_merge_pair(slots, MergeRules(heroes={"安妮": HeroMergeRule(max_star=3, min_keep=0)}, default_hero=HeroMergeRule(min_keep=0))))

    def test_capped_hero_still_merges_below_the_cap(self):
        """上限 3 星只挡「合成 4 星」这一步，2 星合 3 星照常。"""
        slots = [("安妮", 2), ("安妮", 2)]

        self.assertEqual(find_merge_pair(slots, MergeRules(heroes={"安妮": HeroMergeRule(max_star=3, min_keep=0)}, default_hero=HeroMergeRule(min_keep=0))), (0, 1))

    def test_other_heroes_keep_the_default_cap(self):
        """给安妮设上限不影响别的英雄。"""
        slots = [("安妮", 3), ("安妮", 3), ("暴风", 3), ("暴风", 3)]

        self.assertEqual(find_merge_pair(slots, MergeRules(heroes={"安妮": HeroMergeRule(max_star=3, min_keep=0)}, default_hero=HeroMergeRule(min_keep=0))), (2, 3))

    def test_no_cap_config_behaves_exactly_as_before(self):
        slots = [("安妮", 3), ("安妮", 3)]

        self.assertEqual(find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0))), (0, 1))
        self.assertEqual(
            find_merge_pair(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0))), (0, 1)
        )

    def test_cap_of_one_stops_merging_entirely_for_that_hero(self):
        """上限 1 星等于「这个英雄完全不参与合成」。"""
        slots = [("安妮", 1), ("安妮", 1)]

        self.assertIsNone(find_merge_pair(slots, MergeRules(heroes={"安妮": HeroMergeRule(max_star=1, min_keep=0)}, default_hero=HeroMergeRule(min_keep=0))))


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
        """费用倒挂时先强化——**但要先满足场上英雄数下限**，见下面那一组。"""
        snapshot = _snapshot(hero_count=6, occupied_slots=6, summon_cost=110, upgrade_cost=100)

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

    def test_费用读不出来时照常决策(self):
        """费用破千会缩写成 `1.0K`，读不出是常态，不能因此卡住。

        原先这里测的是「费用未识别 → 跳过『召唤更贵则先强化』这条规则」。那条规则
        已经整条去掉了（场上英雄数下限压过它之后，它再也得不出不同的结论），
        所以现在测的是更基本的一条：费用是 None 也照样能决策。
        """
        snapshot = _snapshot(
            hero_count=4, occupied_slots=4, summon_cost=None, upgrade_cost=None
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")


class 棋盘没坐满就先招满Tests(unittest.TestCase):
    """**只要还有空的已解锁格子就优先召唤，除非召唤比强化贵。**

    使用者拍板（2026-08-06）。此前的规则是「够了 `min_heroes_on_board` 之后以
    强化为主」，实机 13:02:11 那一帧 `场上 8/9 格`——明明空着一格，程序却一路
    点强化。多一个英雄意味着多一次配对机会，而格子本来就靠召唤解锁。

    **这条把费用重新拉回决策**。`summon_cost`/`upgrade_cost` 曾经被降级成「只
    进日志、不驱动任何决策」，理由是当时唯一用得上它的分支永远得不出不同结论；
    现在它是这条规则的例外条件，重新有了意义。

    读不出来的费用按「≥1000」处理，因为破千才会被缩写成 `1.0K`——所以
    「读得出的那个一定更小」。两个都读不出就比不出来，此时**不成立例外**，
    按主规则召唤：例外要有正面证据才能推翻主规则。
    """

    def test_有空格且召唤更便宜就召唤(self):
        snapshot = _snapshot(
            hero_count=8, occupied_slots=8, unlocked_slots=9,
            summon_cost=175, upgrade_cost=400,
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_有空格但召唤更贵就强化(self):
        snapshot = _snapshot(
            hero_count=8, occupied_slots=8, unlocked_slots=9,
            summon_cost=400, upgrade_cost=175,
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_坐满了就照旧强化(self):
        snapshot = _snapshot(
            hero_count=9, occupied_slots=9, unlocked_slots=9,
            summon_cost=100, upgrade_cost=400,
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_铺场阶段连费用都不看(self):
        """场上英雄数不足下限时，召唤再贵也召唤——这一条仍然压过费用。"""
        snapshot = _snapshot(
            hero_count=3, occupied_slots=3, unlocked_slots=9,
            summon_cost=900, upgrade_cost=100,
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_召唤费读不出来当作破千(self):
        """读不出 = 被缩写成 `1.0K` = 至少 1000，比任何读得出的都贵。"""
        snapshot = _snapshot(
            hero_count=8, occupied_slots=8, unlocked_slots=9,
            summon_cost=None, upgrade_cost=200,
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_强化费读不出来当作破千(self):
        snapshot = _snapshot(
            hero_count=8, occupied_slots=8, unlocked_slots=9,
            summon_cost=200, upgrade_cost=None,
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_两个都读不出来时按主规则召唤(self):
        """比不出贵贱就没有例外可言——例外要有正面证据。"""
        snapshot = _snapshot(
            hero_count=8, occupied_slots=8, unlocked_slots=9,
            summon_cost=None, upgrade_cost=None,
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_召唤更贵但强化买不起时照样召唤(self):
        """例外的前提是强化真的做得成，否则就成了干等。"""
        snapshot = _snapshot(
            hero_count=8, occupied_slots=8, unlocked_slots=9,
            summon_cost=400, upgrade_cost=175, can_afford_upgrade=False,
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_合成仍然排在最前面(self):
        snapshot = _snapshot(
            hero_count=8, occupied_slots=8, unlocked_slots=9,
            merge_pair=(0, 1), summon_cost=100, upgrade_cost=400,
        )

        self.assertEqual(choose_battle_action(snapshot), "merge")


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


class BoardUnlockFloorTests(unittest.TestCase):
    """已解锁格数只增不减——这是游戏硬规则，可以直接当单调下界用。

    起因是 2026-07-29 的一次实机运行：单局 737 个合成决策帧里，已解锁读数**下降了
    110 次**，而格子在一局之内只会解锁、绝不会重新锁上。僵局判据恰恰是
    「已解锁 < 12 且 占用 >= 已解锁」——读少一格就会凭空判出僵局，而僵局是
    唯一一条会绕过使用者全部配置的规则。13 次僵局判定里有 10 次的读数低于
    本局此前出现过的最大值，两个不该出现的 4 星安妮都出自其中。
    """

    def test_a_reading_below_the_history_is_raised_back(self):
        floor = BoardUnlockFloor()

        self.assertEqual(floor.observe(10), 10)
        self.assertEqual(floor.observe(9), 10, "格子不会重新锁上，读少了就是读错了")

    def test_the_misread_from_the_live_log_no_longer_looks_stuck(self):
        """日志 161 行现场：连续 6 帧 9/10，第 7 帧读成 9/9，破例合掉两个 3 星安妮。"""
        floor = BoardUnlockFloor()
        for _ in range(6):
            floor.observe(10)

        unlocked = floor.observe(9)

        self.assertEqual(unlocked, 10)
        self.assertFalse(
            _board_is_stuck(9, unlocked),
            msg="9 个英雄坐在 10 个已解锁格里，还空着一格，不是僵局",
        )

    def test_a_genuine_unlock_is_followed_immediately(self):
        """抬的是下界，不是把读数钉死——真解锁了要立刻跟上。"""
        floor = BoardUnlockFloor()
        floor.observe(7)

        self.assertEqual(floor.observe(8), 8)

    def test_an_unreadable_frame_keeps_the_floor(self):
        """这一帧没读出来，不代表已经解锁的格子消失了。"""
        floor = BoardUnlockFloor()
        floor.observe(11)

        self.assertEqual(floor.observe(None), 11)

    def test_the_floor_starts_empty(self):
        """一局都还没看过时不能编造数量——僵局判据拿到 None 会保守地不当僵局。"""
        self.assertIsNone(BoardUnlockFloor().observe(None))

    def test_reset_forgets_the_previous_battle(self):
        """新的一局从 7 格重新开始；把上一局的 12 带过去，僵局就永远判不出来了。"""
        floor = BoardUnlockFloor()
        floor.observe(12)

        floor.reset()

        self.assertEqual(floor.observe(7), 7)


class BoardFullIsSeparateFromTheUnlockFloorTests(unittest.TestCase):
    """「棋盘未满不合成」必须看**本帧**有没有空位，不能拿单调下界去比。

    这是 `BoardUnlockFloor` 上线当天就发作的回归。下界为了防僵局误判**抬高**
    已解锁格数，而 `board_full` 原本是 `占用 >= 已解锁`——两者本是同一份快照里
    的两个数（已解锁 = 空 + 占用），相减等价于「没有空格」。下界一介入，比较
    的就变成「本帧占用」对「历史最高已解锁」，于是：

        实机 10:54，棋盘反复读到 10/12、11/12，占用永远够不着被抬高的 12，
        `board_full` 恒为假 → 设了「棋盘未满不合成」的安妮**永久**不合成，
        而此时已解锁已达 12，僵局逃生通道又按设计关闭了。

    方向也正好相反：抬高已解锁对僵局判定是保守的（少破例），对这条规则却是
    有害的（多挡下）。同一个数字喂给两个方向相反的消费者，就该分开传。
    """

    @staticmethod
    def _rules():
        return MergeRules(
            heroes={"安妮": HeroMergeRule(max_star=3, min_keep=0, merge_only_when_full=True)},
            default_hero=HeroMergeRule(min_keep=0),
        )

    def test_a_full_board_merges_even_when_the_floor_reads_higher(self):
        """本帧 11 个英雄坐满 11 个已解锁格；下界记着 12，不该因此挡下。"""
        slots = [("安妮", 1), ("安妮", 1)] + [("雪姬", 4)] * 9

        decision = decide_merge(
            slots,
            self._rules(),
            heroes_on_board=11,
            unlocked_slots=12,  # 下界抬上来的
            board_full=True,  # 本帧的事实：没有空格
        )

        self.assertEqual(decision.pair, (0, 1))
        self.assertEqual(decision.rejected, ())

    def test_a_board_with_room_left_still_holds_the_hero_back(self):
        """规则本身没被削弱：真有空位时照旧不合。"""
        slots = [("安妮", 1), ("安妮", 1)] + [("雪姬", 4)] * 8

        decision = decide_merge(
            slots, self._rules(), heroes_on_board=10, unlocked_slots=12, board_full=False
        )

        self.assertIsNone(decision.pair)
        self.assertIn("棋盘未满不合成", "".join(decision.rejected))

    def test_falls_back_to_deriving_it_when_not_told(self):
        """纯逻辑调用方不传时仍按 `占用 >= 已解锁` 推导，行为不变。"""
        slots = [("安妮", 1), ("安妮", 1)] + [("雪姬", 4)] * 9

        decision = decide_merge(
            slots, self._rules(), heroes_on_board=11, unlocked_slots=11
        )

        self.assertEqual(decision.pair, (0, 1))


class ForcedMergeConfirmerTests(unittest.TestCase):
    """破例合成前要求连续多帧都判定为僵局。

    单调下界治的是「读少了」，但读数也可能连着几帧一起偏，或者占用数被读多。
    僵局是唯一会绕过配置的通道，且合成不可逆——代价完全不对称：漏判最多几百
    毫秒后再合（下一帧还会重新判），误判则直接破掉使用者的全部设置。

    页面识别早就因为单帧抖动加了连续帧确认（`ContinuousStateConfirmer`），
    这里用的是同一个思路。
    """

    @staticmethod
    def _forced(pair=(0, 1)):
        return MergeDecision(pair=pair, reason="棋盘僵局：破例合 安妮3星", forced=True)

    @staticmethod
    def _normal(pair=(2, 3)):
        return MergeDecision(pair=pair, reason="同星级里最低，先合低星")

    def test_a_single_stuck_frame_does_not_merge(self):
        confirmer = ForcedMergeConfirmer(frames=3)

        decided = confirmer.confirm(self._forced())

        self.assertIsNone(decided.pair, msg="只凭一帧就破例，正是实机上出事的方式")

    def test_merges_once_enough_consecutive_frames_agree(self):
        confirmer = ForcedMergeConfirmer(frames=3)

        first = confirmer.confirm(self._forced())
        second = confirmer.confirm(self._forced())
        third = confirmer.confirm(self._forced())

        self.assertIsNone(first.pair)
        self.assertIsNone(second.pair)
        self.assertEqual(third.pair, (0, 1), msg="确实卡住了就得放行，否则棋盘真会锁死")

    def test_one_disagreeing_frame_restarts_the_streak(self):
        confirmer = ForcedMergeConfirmer(frames=3)
        confirmer.confirm(self._forced())
        confirmer.confirm(self._forced())

        confirmer.confirm(self._normal())  # 这一帧说没卡住

        self.assertIsNone(confirmer.confirm(self._forced()).pair)
        self.assertIsNone(confirmer.confirm(self._forced()).pair)
        self.assertEqual(confirmer.confirm(self._forced()).pair, (0, 1))

    def test_normal_merges_are_never_delayed(self):
        """确认只针对破例通道。常规合成照常，一帧都不等。"""
        confirmer = ForcedMergeConfirmer(frames=3)

        self.assertEqual(confirmer.confirm(self._normal()).pair, (2, 3))

    def test_a_held_back_decision_says_so_in_its_reason(self):
        """不动作的时候更需要解释自己——否则日志里只会看到「没合」。"""
        confirmer = ForcedMergeConfirmer(frames=3)

        decided = confirmer.confirm(self._forced())

        self.assertIn("待确认", decided.reason)
        self.assertIn("1/3", decided.reason)

    def test_reset_clears_the_streak(self):
        confirmer = ForcedMergeConfirmer(frames=3)
        confirmer.confirm(self._forced())
        confirmer.confirm(self._forced())

        confirmer.reset()

        self.assertIsNone(confirmer.confirm(self._forced()).pair, msg="新的一局重新数")


if __name__ == "__main__":
    unittest.main()


class 英雄数下限压过费用倒挂Tests(unittest.TestCase):
    """`场上英雄数下限` 优先于「召唤比强化贵就先强化」。

    实机日志里的表现：开局场上只有 2 个英雄，程序却去点强化——因为召唤 90、
    强化 100 这类倒挂在开局很常见，而那条规则原先排在英雄数之前。使用者要的是
    **先把场面铺开**：不满下限就一路召唤，哪怕召唤更贵。

    下限取自 `英雄合成规则 → 场上英雄数下限`，**与合成用的是同一个数**。这里
    原先写死 5，而合成那边读配置——两处各写各的，改了配置只有一半生效，而且
    日志上看不出来（合成日志印的是配置值，战斗动作用的是写死的 5）。
    """

    def test_不满下限时召唤_哪怕召唤更贵(self):
        snapshot = _snapshot(
            hero_count=2, occupied_slots=2, summon_cost=110, upgrade_cost=100
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_刚好达到下限就恢复费用倒挂优先(self):
        snapshot = _snapshot(
            hero_count=5, occupied_slots=5, summon_cost=110, upgrade_cost=100
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_下限跟着配置走_不是写死的5(self):
        """把下限调到 7，第 6 个英雄时仍应召唤。"""
        snapshot = _snapshot(
            hero_count=6,
            occupied_slots=6,
            unlocked_slots=9,
            summon_cost=110,
            upgrade_cost=100,
            min_heroes_on_board=7,
        )

        self.assertEqual(choose_battle_action(snapshot), "summon")

    def test_不满下限但没空格时照样强化(self):
        """召唤不了就别干等——空格是硬条件，下限只是偏好。"""
        snapshot = _snapshot(
            hero_count=3,
            occupied_slots=7,
            unlocked_slots=7,
            summon_cost=110,
            upgrade_cost=100,
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")

    def test_不满下限且召唤买不起时照样强化(self):
        snapshot = _snapshot(
            hero_count=2, occupied_slots=2, can_afford_summon=False
        )

        self.assertEqual(choose_battle_action(snapshot), "upgrade")


class 僵局破例也要守住保护设置Tests(unittest.TestCase):
    """**僵局破例曾经无视全部逐英雄限制，那一档太狠了。**

    实机 2026-09-06 01:07:04：使用者给暴风配了「最少保留=3」，场上只有 3 个，
    规则明确挡着；而僵局通道照样把它合掉了，日志写着

        没有合法候选，破例合 暴风1星以免棋盘锁死｜被挡下：暴风1星被挡（最少保留=3）

    ——同一行里，前半句说要合，后半句说不该合。合成不可逆，而使用者设「最少保留」
    正是为了留住这几个。

    **使用者拍板（2026-09-06）：宁可这一局卡住等人回来，也不该不可逆地合掉。**

    唯一的例外是「棋盘未满不合成」：僵局的前提就是坐满，那条规则的条件本来就
    满足了，继续拿它挡是自相矛盾——2026-09-02 那次实机正是这么卡死的
    （`board_full` 按下界算成 False，而僵局按本帧算成 True）。
    """

    #: 坐满 4/4、未开满 12：僵局成立。
    _满 = dict(heroes_on_board=4, unlocked_slots=4)

    def test_最少保留挡得住破例(self):
        slots = [("暴风", 1), ("暴风", 1), ("暴风", 1), ("海王", 2)]

        d = decide_merge(
            slots,
            MergeRules(heroes={"暴风": HeroMergeRule(min_keep=3)}),
            **self._满,
        )

        self.assertIsNone(d.pair, f"破例把受保护的暴风合掉了：{d.reason}")

    def test_最高星级挡得住破例(self):
        slots = [("暴风", 3), ("暴风", 3), ("海王", 2), ("雪姬", 1)]

        d = decide_merge(
            slots,
            MergeRules(heroes={"暴风": HeroMergeRule(max_star=3, min_keep=0)}),
            **self._满,
        )

        self.assertIsNone(d.pair, f"合出了使用者不想要的 4 星：{d.reason}")

    def test_总星级上限挡得住破例(self):
        slots = [("暴风", 2), ("暴风", 2), ("暴风", 2), ("海王", 1)]

        d = decide_merge(
            slots,
            MergeRules(heroes={"暴风": HeroMergeRule(min_keep=0, max_total_star=6)}),
            **self._满,
        )

        self.assertIsNone(d.pair, f"越过了总星级上限：{d.reason}")

    def test_棋盘未满不合成在僵局里不算挡(self):
        """**这一条与上面三条刻意相反。** 僵局的前提就是坐满，这条规则的条件
        本来就满足了；继续拿它挡是自相矛盾，而 2026-09-02 那次实机就是这么
        卡死的（下界比本帧高，`board_full` 算成 False）。
        """
        slots = [("暴风", 1), ("暴风", 1), ("海王", 2), ("雪姬", 1)]

        d = decide_merge(
            slots,
            MergeRules(heroes={"暴风": HeroMergeRule(min_keep=0, merge_only_when_full=True)}),
            heroes_on_board=4,
            unlocked_slots=4,
            board_stuck=True,
            stuck_note="连着 12 帧读到坐满 4/4——下界更高",
        )

        self.assertEqual(d.pair, (0, 1), f"棋盘明明是满的，却还拿这条挡：{d.reason}")

    def test_没配保护时行为一如从前(self):
        """闸只该挡住**明确配过**的英雄。把默认设置的也挡掉，等于把僵局通道关了。"""
        slots = [("暴风", 1), ("暴风", 1), ("海王", 2), ("雪姬", 1)]

        d = decide_merge(slots, MergeRules(default_hero=HeroMergeRule(min_keep=0)), **self._满)

        self.assertEqual(d.pair, (0, 1))
        self.assertTrue(d.forced)

    def test_合法的那一对照样优先(self):
        """受保护的英雄被跳过之后，别人还合得动就该合别人，不该整盘停下。"""
        slots = [("暴风", 1), ("暴风", 1), ("海王", 1), ("海王", 1)]

        d = decide_merge(
            slots,
            MergeRules(
                merge_priority=("暴风", "海王"),
                heroes={"暴风": HeroMergeRule(min_keep=3), "海王": HeroMergeRule(min_keep=0)},
            ),
            **self._满,
        )

        self.assertEqual(d.pair, (2, 3), f"该合海王，结果：{d.reason}")

    def test_盲拖也不碰受保护的英雄(self):
        """**这一格最容易漏，而它恰恰是最该拦的。**

        `受保护` 是从「星级读得出的候选」那一轮攒起来的；一个英雄要是**整片星级
        都读不出**，它压根不会出现在那一轮里，于是那份名单是空的、盲拖照拖不误
        ——而星级不明时更该保守：万一那一对正是使用者要留的，合掉了不可逆，
        而「白拖一次」那套代价论证根本不覆盖这种情况。

        所以「在场几个」这类**与星级无关**的规则必须单独算一遍。
        """
        slots = [("暴风", None), ("暴风", None), ("海王", 4), ("雪姬", 4)]

        d = decide_merge(
            slots,
            MergeRules(heroes={"暴风": HeroMergeRule(min_keep=3)}),
            **self._满,
        )

        self.assertIsNone(d.pair, f"盲拖把受保护的暴风拖到一起了：{d.reason}")

    def test_没被保护时盲拖照旧(self):
        """收窄的只是受保护的那些，僵局最后一档本身还在。"""
        slots = [("哪吒", None), ("哪吒", None), ("海王", 4), ("雪姬", 4)]

        d = decide_merge(
            slots,
            MergeRules(
                heroes={"暴风": HeroMergeRule(min_keep=3)},
                default_hero=HeroMergeRule(min_keep=0),
            ),
            **self._满,
        )

        self.assertEqual(d.pair, (0, 1))

    def test_全被保护时要说清是谁挡的(self):
        """**这一句是使用者唯一能拿来行动的东西。**

        只说「凑不出任何可合的一对」的话，人看到的是「棋盘满了、明明有两个暴风、
        程序说凑不出」——而真正该做的是去把那一项调一下。
        """
        slots = [("暴风", 1), ("暴风", 1), ("暴风", 1), ("海王", 2)]

        d = decide_merge(
            slots,
            MergeRules(heroes={"暴风": HeroMergeRule(min_keep=3)}),
            **self._满,
        )

        self.assertIn("暴风", d.reason)
        self.assertIn("最少保留", d.reason)

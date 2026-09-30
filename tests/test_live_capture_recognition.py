# -*- coding: utf-8 -*-
"""用**真实采集**的截图验证页面识别，而不是拿取材图比自己裁出的模板。

这条测试的存在本身就是一次教训。原先的阈值 0.88 是在「取材截图 vs 从它自己
裁出的锚点模板」这种条件下定的——那种比对必然接近 1.000，看上去余量很大，
实际上根本没验证过任何东西。

实机首跑时页面状态一直是 UNKNOWN、置信度 0.000。拿用户另一次独立采集的主城
截图离线复现，真相是：

===================  ========
状态                  第 2 高锚点分
===================  ========
MAIN_CITY（正确）        0.756
TEAM_LOBBY_EMPTY       0.029
HOME                   0.000
COOP_IDLE              0.000
===================  ========

**区分度有 26 倍，但正确答案卡在 0.88 之下。** 因此把阈值降到能容纳真实采集
的水平。安全性不靠这一个阈值撑着——还有两道闸：每个状态必须命中 **至少 2 个
独立锚点**，以及**连续帧确认**。单个巧合的高分触发不了状态判定。

**订正（战斗页排查之后）：当初对 0.75 的归因是错的。** 那时写的是"0.75 是
固有上限，因为真实采集画面更小、细节比参考图少"，并以"换四种缩放方式得分都
在 0.755~0.763"作为佐证。真正的原因是**锚点比对没有平移容差**：画面等比缩放
到参考尺度后与参考图差一两个像素，而定长比对把区域拉伸到统一尺寸再求相关，
位移会被同比例放大。换用带搜索余量的匹配后，同一张主城截图的第 2 高锚点分从
**0.756 升到 0.968**，次高状态 0.111 → 0.240，余量反而更大了。

换四种缩放方式分数都不动，恰恰说明"缩放"这个方向排查错了——分数不随缩放变化，
是因为瓶颈根本不在缩放。当时把"改了没用"读成了"已经到顶"，这两件事完全不同。

阈值仍保持在 0.60 而没有调回 0.88：真实采集里"判定所需的第 2 高锚点分"最低的
一张是 0.887（组队大厅），距 0.88 只有 0.007 的余量，不足以支撑。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.runner import REFERENCE_CLIENT_SIZE
from wechat_helper.workflow import WorkflowStateTracker

#: 用户在 100% 显示缩放下、用截图软件独立采集的主城画面。
LIVE_MAIN_CITY = "用户游戏截图/关掉缩放后的截屏.png"

#: 真实战斗画面。第一张是程序自己在实机跑到战斗页、认不出时存下的现场；
#: 第二张是用户另一次独立采集；第三张是与取材图 图6 不同局的参考截图。
#: 三张都不是"取材图比自己"，所以能真正验证锚点。
LIVE_BATTLE_FRAMES = (
    "用户游戏截图/测试/实机战斗页_未识别现场.png",
    "用户游戏截图/进入到战斗后无反应.png",
    "用户游戏截图/windows图11_战斗页面_银币495.png",
)

#: 画在战斗页**之上**的浮层页面——底栏顶栏都还露着，最容易被误判成 BATTLE。
BATTLE_OVERLAY_FRAMES = {
    "UPGRADE_SELECTION": "用户游戏截图/Windows图7_强化选择.png",
    "BOSS_CHEST": "用户游戏截图/Windows图8_宝箱奖励.png",
}

#: 英雄升到满星时弹出的**另一种**强化面板：标题是「恭喜获得满星XX！请选择1个
#: 额外技能」，**没有刷新按钮**，也没有「当局剩余观看次数」。三张卡的位置与
#: 常规面板一致。实机跑战斗时它每隔几波就出现一次。
BONUS_UPGRADE_FRAMES = (
    "用户游戏截图/测试/满星额外技能_安妮.png",  # 满星安妮
    "用户游戏截图/测试/满星额外技能_雪姬.png",  # 满星雪姬
)

#: 常规强化面板。与上面那组必须被区分开——面板上没有刷新按钮时还去点刷新，
#: 等于点了个空位置，流程会原地卡住。
#:
#: **第三张没有刷新按钮**：本局的刷新用掉之后按钮就消失了（「当局剩余观看
#: 次数」也一起没了）。原先 `UPGRADE_SELECTION` 的三个锚点里有两个都依赖它，
#: 于是刷新一用完，同一个面板就认不出来了——实机日志里点完「强化」直接进
#: UNKNOWN、20 秒后暂停。
PLAIN_UPGRADE_FRAMES = (
    "用户游戏截图/Windows图7_强化选择.png",
    "用户游戏截图/测试/强化面板_呼啸而至.png",
    "用户游戏截图/测试/强化面板_无刷新按钮.png",
)


def _load(path: str) -> Image.Image:
    """按运行时的方式加载画面：不是参考尺度就等比缩放过去。"""
    with Image.open(path) as source:
        frame = source.convert("RGB")
    if frame.size != REFERENCE_CLIENT_SIZE:
        frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
    return frame


def _confirm(tracker: WorkflowStateTracker, frame: Image.Image) -> str:
    """同一帧连喂几次，走完连续帧确认。"""
    state = ""
    for index in range(3):
        state = tracker.observe(frame, 1000.0 + index * 200)
    return state


class LiveCaptureTests(unittest.TestCase):
    def test_recognises_the_main_city_from_a_real_capture(self):
        tracker = WorkflowStateTracker.build()
        with Image.open(LIVE_MAIN_CITY) as source:
            frame = source.convert("RGB")

        # 连续帧确认：同一帧多喂几次让状态坐实。
        for index in range(3):
            state = tracker.observe(frame, 1000.0 + index * 200)

        self.assertEqual(state, "MAIN_CITY")
        self.assertGreater(tracker.last_detection.confidence, 0.6)

    def test_the_correct_state_wins_by_a_wide_margin(self):
        """余量才是安全性的来源，不是阈值本身。"""
        from wechat_helper.page_signatures import _anchor_key

        classifier = WorkflowStateTracker.build()._classifier  # noqa: SLF001
        with Image.open(LIVE_MAIN_CITY) as source:
            frame = source.convert("RGB")

        ranked = {}
        for state, signature in classifier._signatures.items():  # noqa: SLF001
            scores = sorted(
                (
                    detection.score
                    for anchor in signature.anchors
                    if (
                        detection := classifier._matcher.match(  # noqa: SLF001
                            frame, _anchor_key(state, anchor.name), anchor.region,
                            threshold=0.0,
                        )
                    )
                    is not None
                ),
                reverse=True,
            )
            need = max(signature.min_anchor_hits, 2)
            ranked[state] = scores[need - 1] if len(scores) >= need else 0.0

        best = ranked.pop("MAIN_CITY")
        runner_up = max(ranked.values())

        self.assertGreater(best, 0.7)
        self.assertLess(runner_up, 0.3, msg=f"其他状态得分过高：{ranked}")


class BattlePageRecognitionTests(unittest.TestCase):
    """战斗页必须在**真实**战斗画面上认得出来，而不只是认得出取材图自己。

    实机首跑跑到战斗页后一直停在 UNKNOWN。离线量出的原因有两条，互相独立：

    - **锚点比对没有平移容差。**「波次标签」这类小区域（47×29 像素）会被
      拉到 64×64 再整体求相关，1 个像素的位移就把分数从 0.976 打到 0.463。
      真实采集与参考图之间差 1~2 像素是常态，不是异常。
    - **「资源栏」锚点框的是会变的数字。**它盖在银币/钻石数量上，图11 的
      文件名就叫「银币495」。这种锚点滑动搜索也救不回来（0.391），是选材
      本身选错了，得换成画面里不随对局变化的东西。
    """

    def test_recognises_battle_from_real_captures(self):
        for path in LIVE_BATTLE_FRAMES:
            with self.subTest(画面=path):
                tracker = WorkflowStateTracker.build()
                state = _confirm(tracker, _load(path))
                self.assertEqual(state, "BATTLE")

    def test_battle_survives_a_few_pixels_of_shift(self):
        """平移容差要覆盖真实采集的像素级抖动，不能靠画面恰好对齐。

        实测（改动前，拿取材图 图6 自己平移）：位移 1 像素「波次标签」就从
        1.000 掉到 0.485，2 像素掉到 **0.068**，3 像素时整个状态只剩 1 个
        锚点命中、判不出来。而真实采集要从 482 宽等比缩放到 598 宽，差两三
        个像素是常态而非异常，所以这里按 3 像素要求。
        """
        source = _load("用户游戏截图/Windows图6_战斗页面.png")
        for offset in (-3, -1, 1, 3):
            shifted = Image.new("RGB", source.size)
            shifted.paste(source, (offset, offset))
            with self.subTest(位移=offset):
                tracker = WorkflowStateTracker.build()
                self.assertEqual(_confirm(tracker, shifted), "BATTLE")

    def test_overlay_pages_are_not_mistaken_for_battle(self):
        """强化选择、宝箱都画在战斗页之上，顶栏底栏仍露着——不能被判成 BATTLE。"""
        for expected, path in BATTLE_OVERLAY_FRAMES.items():
            with self.subTest(画面=path):
                tracker = WorkflowStateTracker.build()
                self.assertEqual(_confirm(tracker, _load(path)), expected)


class BonusUpgradePageTests(unittest.TestCase):
    """满星额外技能面板必须与常规强化面板区分开。

    实机战斗中每隔几波会弹出「恭喜获得满星XX！请选择1个额外技能」，它与常规
    强化面板长得很像（三张卡位置完全相同），但**没有刷新按钮**。实机日志里
    它被判成 `UNKNOWN`，引擎压根进不了选卡分支，于是"弹出技能列表就没反应"。

    两者必须分成两个状态而不是合并：面板上没有刷新按钮时若还去点刷新，点的是
    一个空位置，什么都不会发生，流程照样原地卡住。
    """

    def test_bonus_panel_is_recognised(self):
        for path in BONUS_UPGRADE_FRAMES:
            with self.subTest(画面=path):
                tracker = WorkflowStateTracker.build()
                self.assertEqual(_confirm(tracker, _load(path)), "UPGRADE_BONUS_SELECTION")

    def test_plain_panel_is_not_mistaken_for_the_bonus_one(self):
        for path in PLAIN_UPGRADE_FRAMES:
            with self.subTest(画面=path):
                tracker = WorkflowStateTracker.build()
                self.assertEqual(_confirm(tracker, _load(path)), "UPGRADE_SELECTION")


class FailureResultTests(unittest.TestCase):
    """战斗失败页**绝不能**被当成胜利结算——那会直接消耗掉下一张挑战票。

    失败页与胜利页的版式几乎一样：同样的皇冠、同样的奖励格、底部同样是
    「双倍奖励」+「返回」两个按钮，只有横幅上的四个字不同。而 `VICTORY_RESULT`
    原本的三个锚点里，**有两个在失败页上一模一样**：

        战斗胜利横幅 0.841（差 0.039 没够着阈值）  双倍奖励按钮 0.985  返回按钮 0.996

    三选二，于是失败页被判成 `VICTORY_RESULT`，置信度 **0.990**。后果是点「返回」
    → `reset_session` → 计入每日局数 → 开下一局，把「失败默认暂停、不自动消耗
    下一张挑战票」这条规则整条绕过去。使用者一直没输过，所以从没发作。

    这与「队友卡片」是同一类问题：**有些锚点对这个区分毫无区分力**，调阈值救
    不回来。修法不是把阈值往上抬，而是让那个真正有区分力的锚点**必须命中**
    （两个状态都要求三个锚点全中），并给失败页单独立一个状态。
    """

    def test_the_failure_page_is_not_taken_for_a_victory(self):
        tracker = WorkflowStateTracker.build()

        self.assertNotEqual(_confirm(tracker, _load(FAILURE_FRAME)), "VICTORY_RESULT")

    def test_the_failure_page_is_recognised(self):
        tracker = WorkflowStateTracker.build()

        self.assertEqual(_confirm(tracker, _load(FAILURE_FRAME)), "FAILURE_RESULT")

    def test_the_victory_page_still_wins(self):
        tracker = WorkflowStateTracker.build()

        self.assertEqual(_confirm(tracker, _load(VICTORY_FRAME)), "VICTORY_RESULT")

    def test_the_victory_page_is_not_taken_for_a_failure(self):
        tracker = WorkflowStateTracker.build()

        self.assertNotEqual(_confirm(tracker, _load(VICTORY_FRAME)), "FAILURE_RESULT")


VICTORY_FRAME = "用户游戏截图/Windows图9_胜利结算.png"
FAILURE_FRAME = "用户游戏截图/战斗失败.png"

#: 宝箱奖励页的两种文案。评价词随开箱结果变化，颜色也跟着变。
BOSS_CHEST_FRAMES = (
    "用户游戏截图/Windows图8_宝箱奖励.png",           # 蓝色「幸运！」
    "用户游戏截图/测试/宝箱奖励_超爽文案.png",         # 金色「超爽！！！」
)


class BossChestVariantTests(unittest.TestCase):
    """宝箱奖励页的**评价文案会变**，锚点不能框在它上面。

    实机 2026-07-29 10:54 停在 UNKNOWN 并暂停 20 秒后退出。程序自己存下的现场
    帧显示那是一张标准的宝箱奖励页（第 7 层、波次 7、「点击空白处关闭」都在），
    只是开箱评价从取材图的蓝色「幸运！」变成了金色「超爽！！！」——而
    `BOSS_CHEST` 的两个锚点里有一个正好框在那几个字上：

        关闭提示 0.946（命中）  幸运文本 0.570（落空）  →  1/2，判不出来

    这与「资源栏」锚点框在会变的银币数量上是**同一类选材错误**，不是阈值问题：
    换的是内容本身，滑动搜索也救不回来。

    换上的「宝箱底栏」是箱体下沿的装饰横栏，不随开箱结果变化。它的有效性由
    **另一次真实采集**给出（模板取自图8，验证在这张实机帧上），这正是「幸运
    文本」当初缺的那一步——只在取材图上自比对必然接近 1.000，什么也证明不了。
    """

    def test_both_wordings_are_recognised(self):
        for path in BOSS_CHEST_FRAMES:
            with self.subTest(画面=path):
                tracker = WorkflowStateTracker.build()
                self.assertEqual(_confirm(tracker, _load(path)), "BOSS_CHEST")

    def test_the_chest_anchor_does_not_sit_on_the_changing_wording(self):
        """把评价文案整块涂掉，仍应认得出——锚点不许依赖它。"""
        frame = _load(BOSS_CHEST_FRAMES[0])
        painted = frame.copy()
        width, height = painted.size
        painted.paste(
            (30, 30, 30),
            (int(0.28 * width), int(0.45 * height), int(0.72 * width), int(0.53 * height)),
        )

        tracker = WorkflowStateTracker.build()
        self.assertEqual(_confirm(tracker, painted), "BOSS_CHEST")


if __name__ == "__main__":
    unittest.main()


class ChestCloseClickTests(unittest.TestCase):
    """关宝箱点的那一下，必须落在**两种开箱画面里都空着**的地方。

    实机 2026-07-29 10:54 那张宝箱画面开出了两样东西（技能 + 银币），顶部因此
    多出两条黄色奖励横幅——而「宝箱关闭空白区」原本就点在 `(0.20, 0.145)`，
    正好被横幅盖住。点在横幅上关不掉宝箱，程序只会按 `chest_retry_seconds`
    一直重试。

    值得记的是**箱体本身一个像素都没动**：拿箱体下沿模板在两张画面里定位，
    top 都是 820 px。所以这不是「画面整体下移」，而是**顶部原本空着的地方被
    新出现的内容占了**——同一类误判换个方向再来一次：把点击点放在「这一版
    截图里恰好是空的」位置上，而不是放在结构上一定空着的地方。

    判据用的是「该区域在两张真实宝箱画面之间像不像」，这条能直接把问题量出来：

        原点位 (0.20, 0.145)   两图相似度 0.374   ← 被奖励横幅盖住
        关闭提示文字带          两图相似度 0.946   ← 稳定

    「点击空白处关闭」那行提示自己就在箱体下方的空白带里，是画面亲口标明的
    可点位置，比任何推断都可靠。
    """

    #: 该区域在两张宝箱画面之间至少要有多像才算「稳定空白」。
    _MIN_STABILITY = 0.85

    @staticmethod
    def _region(name):
        import json

        with open("config/regions.json", encoding="utf-8") as handle:
            return json.load(handle)[name]

    def test_the_click_area_looks_the_same_on_both_chest_captures(self):
        from wechat_helper.cv_matcher import TemplateMatcher
        from wechat_helper.vision import Region

        x, y, w, h = self._region("宝箱关闭空白区")
        one, two = (_load(path) for path in BOSS_CHEST_FRAMES)
        width, height = one.size
        template = one.crop(
            (int(x * width), int(y * height), int((x + w) * width), int((y + h) * height))
        )
        matcher = TemplateMatcher()
        matcher.register("关闭点", template)

        found = matcher.match_tolerant(
            two, "关闭点", Region(x, y, w, h), threshold=0.0, padding=0.02
        )

        self.assertGreaterEqual(
            found.score if found else 0.0,
            self._MIN_STABILITY,
            msg="关宝箱点到了会随开箱结果变化的地方，开出别的东西就关不掉",
        )

    def test_the_click_area_does_not_overlap_the_battle_buttons(self):
        """点到召唤/强化就不只是关不掉宝箱，而是白花银币。"""
        x, y, w, h = self._region("宝箱关闭空白区")

        for button in ("召唤按钮", "强化按钮"):
            bx, by, bw, bh = self._region(button)
            with self.subTest(按钮=button):
                overlaps = x < bx + bw and bx < x + w and y < by + bh and by < y + h
                self.assertFalse(overlaps, msg=f"关宝箱的点击区压在「{button}」上")

    def test_the_click_area_is_outside_the_chest_itself(self):
        """点在箱体上不算「空白处」，关不掉。"""
        x, y, w, h = self._region("宝箱关闭空白区")
        bx, by, bw, bh = self._region("宝箱区域")

        overlaps = x < bx + bw and bx < x + w and y < by + bh and by < y + h
        self.assertFalse(overlaps, msg="关宝箱的点击区压在宝箱本身上")


#: 队员路线的实机截图。同一页面多张不同采集，才谈得上验证。
MEMBER_SHOTS = "用户游戏截图/组队当队员"

RECRUIT_CHANNEL_FRAMES = (
    f"{MEMBER_SHOTS}/聊天窗_招募频道.png",
    f"{MEMBER_SHOTS}/招募频道_过滤后的其他人员发起的组队.png",
    f"{MEMBER_SHOTS}/招募频道_点击加入提示错误【该队伍已经满员】.png",
    f"{MEMBER_SHOTS}/招募频道_点击弹框外空白处，关闭选择难度.png",
    # 另一个账号、另一个客户区尺寸（482×899），且**没有难度筛选控件**。
    f"{MEMBER_SHOTS}/无难度选择的账号招募频道截图.png",
    f"{MEMBER_SHOTS}/无难度选择的账号招募频道截图_2.png",
)

DIFFICULTY_PICKER_FRAMES = (
    f"{MEMBER_SHOTS}/初始进入的难度选择.png",
    f"{MEMBER_SHOTS}/招募频道_选择难度_勾选上已经配置的难度层数.png",
    f"{MEMBER_SHOTS}/招募频道_根据配置的层数，往下拖动到对应层数位置.png",
)


class MemberRouteRecognitionTests(unittest.TestCase):
    """队员路线的页面识别。"""

    def test_the_member_waiting_page_is_not_mistaken_for_a_full_captain_team(self):
        """**这条是回归测试，暴露的是一个早就存在的坑。**

        队员加入别人的队之后，页面右下角同样有「方案」图标，中间偏右同样有一个
        黄框双字按钮（队员是「退队」，队长是「请离」）。拿 TEAM_READY 原本那两个
        锚点去打分，队员的等待页得到 请离=0.854、方案=0.982——**两个全过线**。

        TEAM_READY 只要求命中 2 个，于是队员等队长开局的页面会被判成「队伍已满，
        可以点挑战了」，接着去点挑战按钮的位置、并按一局战斗计入每日局数。

        分开的依据是**挑战按钮本身**：队长页是「挑战」，队员页那个位置是
        「等待队长进入挑战」，得分只有 0.232。
        """
        for path in (f"{MEMBER_SHOTS}/加入队伍后_合作券文字移到按钮下方.png",):
            with self.subTest(截图=path):
                tracker = WorkflowStateTracker.build()

                self.assertNotEqual(_confirm(tracker, _load(path)), "TEAM_READY")

    def test_team_ready_alone_already_rejects_the_member_page(self):
        """把 TEAM_READY 单独拎出来判——不靠 MEMBER_WAITING 命中更多锚点来赢。

        上面那条「不能认成 TEAM_READY」其实证明不了 TEAM_READY 自己收紧了：
        分类器先比命中数，MEMBER_WAITING 有 3 个锚点全中，本来就压得住。可一旦
        某次实机采集里 MEMBER_WAITING 只中了 2 个，两边就打平，而打平的后果是
        去点挑战按钮的位置、并按一局计入每日局数。

        真正的闸门是 TEAM_READY 自己要求三个锚点全中。这条测试把别的状态全部
        移开，直接检验那道闸。
        """
        from wechat_helper.config import load_runtime_config
        from wechat_helper.page_signatures import (
            AnchorPageClassifier,
            build_anchor_matcher,
            load_page_signatures,
        )

        # 必须按**运行时**的门槛加载。`load_page_signatures()` 不传参时用的是
        # 模块默认的 0.88，而实机跑的是 config/runtime.json 里的 0.60——拿 0.88
        # 去测，「请离」0.854 会自己落榜，这条测试就会因为一个跟被测逻辑无关的
        # 原因通过。（写这条时正是这样：把闸门拆掉它照样绿。）
        signatures = load_page_signatures(
            default_min_confidence=load_runtime_config().min_state_confidence
        )
        only_ready = {"TEAM_READY": signatures["TEAM_READY"]}
        classifier = AnchorPageClassifier(only_ready, build_anchor_matcher(only_ready))

        frame = _load(f"{MEMBER_SHOTS}/加入队伍后.png")

        self.assertEqual(classifier.classify(frame).state, "UNKNOWN")

    def test_the_captain_side_still_recognises_a_full_team(self):
        """收紧 TEAM_READY 不能把队长路线一起收死——用**另一次独立采集**验。"""
        tracker = WorkflowStateTracker.build()

        self.assertEqual(_confirm(tracker, _load("用户游戏截图/匹配到队友.png")), "TEAM_READY")

    def test_the_lobby_without_a_teammate_is_still_not_ready(self):
        """人还没来就点挑战，等于一个人开团。"""
        for path in ("用户游戏截图/等待邀请界面.png", "用户游戏截图/Windows图3_组队大厅.png"):
            with self.subTest(截图=path):
                tracker = WorkflowStateTracker.build()

                self.assertNotEqual(_confirm(tracker, _load(path)), "TEAM_READY")

    def test_the_member_waiting_page_has_its_own_state(self):
        tracker = WorkflowStateTracker.build()

        self.assertEqual(
            _confirm(tracker, _load(f"{MEMBER_SHOTS}/加入队伍后_合作券文字移到按钮下方.png")), "MEMBER_WAITING"
        )

    def test_the_recruit_channel_is_recognised_across_accounts(self):
        """六张里有两张来自另一个账号、另一个客户区尺寸，且没有难度筛选控件。"""
        for path in RECRUIT_CHANNEL_FRAMES:
            with self.subTest(截图=path):
                tracker = WorkflowStateTracker.build()

                self.assertEqual(_confirm(tracker, _load(path)), "RECRUIT_CHANNEL")

    def test_another_chat_channel_is_not_the_recruit_channel(self):
        """认错了就会在公会频道里干等着「加入」按钮出现。"""
        tracker = WorkflowStateTracker.build()

        self.assertEqual(
            _confirm(tracker, _load(f"{MEMBER_SHOTS}/聊天窗_公会频道.png")), "CHAT_OTHER_CHANNEL"
        )

    def test_the_open_difficulty_picker_wins_over_the_channel_underneath(self):
        """弹框是画在招募频道**之上**的浮层：标题、侧栏、底部控件全都还露着。

        因此两个状态的锚点会同时命中，靠「命中锚点数更多者优先」分胜负——
        弹框状态要求命中 4 个，而招募频道最多只有 3 个锚点。认不出弹框的后果
        是：以为还没点开，于是反复点「选择难度」，一开一关永远勾不上。
        """
        for path in DIFFICULTY_PICKER_FRAMES:
            with self.subTest(截图=path):
                tracker = WorkflowStateTracker.build()

                self.assertEqual(_confirm(tracker, _load(path)), "RECRUIT_DIFFICULTY_PICKER")

    def test_the_failure_page_is_confirmed_by_a_second_independent_capture(self):
        """失败结算页原先只有一张采集，而 `min_anchor_hits` 收到了 3。

        这一张来自**另一个账号、另一个客户区尺寸（482×899）、队员视角**，
        三个锚点全中、置信度 0.983——待解决问题「一」到此销掉。
        """
        tracker = WorkflowStateTracker.build()

        state = _confirm(tracker, _load(f"{MEMBER_SHOTS}/战斗失败页.png"))

        self.assertEqual(state, "FAILURE_RESULT")
        self.assertGreater(tracker.last_detection.confidence, 0.9)
        self.assertEqual(len(tracker.last_detection.anchor_hits), 3)

    def test_the_member_side_battle_page_is_still_a_battle(self):
        """队员的棋盘在右侧，但页面判定用的锚点与左右无关。"""
        tracker = WorkflowStateTracker.build()

        self.assertEqual(_confirm(tracker, _load(f"{MEMBER_SHOTS}/队员战斗页.png")), "BATTLE")

    def test_the_closed_picker_falls_back_to_the_plain_channel(self):
        """关掉弹框后必须退回招募频道，否则会一直以为弹框还开着。"""
        tracker = WorkflowStateTracker.build()
        path = f"{MEMBER_SHOTS}/招募频道_点击弹框外空白处，关闭选择难度.png"

        self.assertEqual(_confirm(tracker, _load(path)), "RECRUIT_CHANNEL")


if __name__ == "__main__":
    unittest.main()


class DifficultyPickerCloseClickTests(unittest.TestCase):
    """关难度弹框那一下点在哪。

    「点击弹出框的空白部分」听着随便，实际这一页上到处是能点坏事的东西：左边
    是频道页签（点了就切走），中间是别人的队伍卡片和「加入」按钮（点了就进了
    别人的队，而且很可能不是配置要的层），底部是「选择难度」控件本身（点了等于
    又开一次，一开一关永远抢不了队）。
    """

    _MIN_STABILITY = 0.85

    @staticmethod
    def _region(name):
        import json

        with open("config/regions.json", encoding="utf-8") as handle:
            return json.load(handle)[name]

    @staticmethod
    def _overlaps(a, b):
        ax, ay, aw, ah = a
        bx, by, bw, bh = b
        return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah

    def test_the_click_area_is_outside_the_dialog(self):
        """点在弹框里就是在勾层，不是在关它。"""
        self.assertFalse(
            self._overlaps(self._region("难度弹框外空白处"), self._region("难度弹框区域"))
        )

    def test_the_click_area_does_not_reopen_the_picker(self):
        self.assertFalse(
            self._overlaps(self._region("难度弹框外空白处"), self._region("选择难度控件"))
        )

    def test_the_click_area_is_not_on_the_channel_tabs(self):
        """点到左侧页签会切走频道，整条找队流程从头再来。"""
        self.assertFalse(
            self._overlaps(self._region("难度弹框外空白处"), self._region("招募页签"))
        )

    def test_the_click_area_is_blank_on_every_capture(self):
        """「空白处」得真的空白——七张实机采集里这一块必须都是纯色底。

        这里不拿相似度当证据：一块纯色贴到另一块纯色上，归一化互相关本来就
        接近 1，等于什么也没验。直接量**这一块自己在每张图里的标准差**才说明
        问题——为 0 就是纯色，说明既没有队伍卡片也没有按钮飘到这里。
        """
        import numpy as np

        from wechat_helper.vision import Region

        x, y, w, h = self._region("难度弹框外空白处")
        captures = (
            f"{MEMBER_SHOTS}/初始进入的难度选择.png",
            f"{MEMBER_SHOTS}/招募频道_选择难度_勾选上已经配置的难度层数.png",
            f"{MEMBER_SHOTS}/招募频道_根据配置的层数，往下拖动到对应层数位置.png",
            f"{MEMBER_SHOTS}/聊天窗_招募频道.png",
            f"{MEMBER_SHOTS}/招募频道_过滤后的其他人员发起的组队.png",
            f"{MEMBER_SHOTS}/招募频道_点击加入提示错误【该队伍已经满员】.png",
            # 另一个账号、另一个客户区尺寸，且右侧还飘着「合作邀请（1）」浮标。
            f"{MEMBER_SHOTS}/无难度选择的账号招募频道截图_2.png",
        )

        for path in captures:
            with self.subTest(截图=path):
                frame = _load(path)
                left, top, right, bottom = Region(x, y, w, h).to_pixels(
                    frame.width, frame.height
                )
                patch = np.asarray(frame.crop((left, top, right, bottom)).convert("L"), dtype=float)

                self.assertLess(
                    float(patch.std()), 3.0, msg="关难度弹框的点击区里有东西，不是空白处"
                )


if __name__ == "__main__":
    unittest.main()

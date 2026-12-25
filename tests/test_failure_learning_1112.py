# -*- coding: utf-8 -*-
from pathlib import Path
import json
import tempfile
import unittest

from PIL import Image

from wechat_helper.upgrade_detector import UpgradeCardDetector

ROOT = Path("用户游戏截图/失败复盘1112")


class MissingCards1112Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.detector = UpgradeCardDetector.build()

    def test_漏掉的两张卡在取材和留出位置均可读(self):
        cases = [
            ("123404", 0, "雷威震世", "雷神"),
            ("131039", 1, "雷威震世", "雷神"),
            ("152852", 2, "雷威震世", "雷神"),
            ("125317", 0, "幻身入局", "洛基"),
            ("130714", 2, "幻身入局", "洛基"),
            ("142253", 1, "幻身入局", "洛基"),
        ]
        for stamp, index, skill, hero in cases:
            with self.subTest(stamp=stamp, skill=skill):
                with Image.open(next(ROOT.glob(f"20261112_{stamp}*.png"))) as frame:
                    cards = {c.card_index: (c.skill_name, c.hero_name) for c in self.detector.detect(frame)}
                self.assertEqual((skill, hero), cards.get(index))

    def test_雷神方案会选择新入库核心卡(self):
        for role in ("队长", "队员"):
            data = json.loads((Path("config/方案") / role / "雷神.json").read_text(encoding="utf8"))
            skills = data["技能优先级"]
            with self.subTest(role=role):
                self.assertLess(skills.index("雷威震世_雷神"), skills.index("神力初显_雷神"))
                self.assertLess(skills.index("幻身入局_洛基"), skills.index("屏障扩散_洛基"))
                from wechat_helper.policy.skill_policy import parse_skill_priorities, choose_skill
                priorities = parse_skill_priorities(skills)
                for stamp in ("131039", "142253"):
                    with Image.open(next(ROOT.glob(f"20261112_{stamp}*.png"))) as image:
                        cards = self.detector.detect(image)
                    choice = choose_skill(cards, priorities, refresh_used=False, can_refresh=False)
                    self.assertEqual("select", choice.action)
                    self.assertEqual(1, choice.card_index)

    def test_相似标题和同屏既有卡片仍可读(self):
        for stamp, expected in [
            ("152907", {0: ("灵魂剑气", "死亡骑士"), 2: ("雷声再起", "雷神")}),
            ("131039", {0: ("双雷并落", "雷神"), 2: ("神域羁绊", "洛基")}),
            ("142253", {0: ("摄魂之力", "妲己"), 2: ("屏障扩散", "洛基")}),
        ]:
            with Image.open(next(ROOT.glob(f"20261112_{stamp}*.png"))) as image:
                actual = {c.card_index: (c.skill_name, c.hero_name) for c in self.detector.detect(image)}
            for index, value in expected.items():
                self.assertEqual(value, actual.get(index))


class FailureReviewTests(unittest.TestCase):
    def test_失败保存最后战场和有限操作_清空不串局(self):
        from wechat_helper.battle_review import BattleReview
        review = BattleReview()
        image = Image.new("RGB", (30, 40), "red")
        review.observe(image, {"波次": 4, "格位": [["雷神", 2]], "合成说明": "最少保留"})
        image.paste("blue", (0, 0, 30, 40))
        for i in range(50):
            review.action({"动作": f"选卡{i}", "执行结果": "executed"})
        with tempfile.TemporaryDirectory() as tmp:
            result = Path(tmp) / "131840_失败.png"
            review.save(result)
            info = json.loads((Path(tmp) / "失败现场/131840_失败.json").read_text(encoding="utf8"))
            self.assertEqual(4, info["最后战场"]["波次"])
            self.assertEqual(40, len(info["近期操作"]))
            self.assertEqual("选卡10", info["近期操作"][0]["动作"])
            with Image.open(Path(tmp) / "失败现场/131840_失败_战场.png") as saved:
                self.assertEqual((255, 0, 0), saved.getpixel((0, 0)))
        review.reset()
        self.assertIsNone(review.frame)
        self.assertFalse(review.actions)

    def test_没有战场也记明缺口(self):
        from wechat_helper.battle_review import BattleReview
        with tempfile.TemporaryDirectory() as tmp:
            BattleReview().save(Path(tmp) / "失败.png")
            info = json.loads((Path(tmp) / "失败现场/失败.json").read_text(encoding="utf8"))
            self.assertIsNone(info["最后战场"])
            self.assertIsNone(info["战场截图"])

    def test_runner只在失败时追加证据(self):
        from tests.test_runner import BattleResultRecordingTests
        for state, extra in [("VICTORY_RESULT", False), ("FAILURE_RESULT", True)]:
            with tempfile.TemporaryDirectory() as tmp:
                runner = BattleResultRecordingTests()._runner(tmp, state=state)
                runner._battle_review.observe(Image.new("RGB", (30, 40)), {"波次": 4})
                from tests.test_runner import _frame
                runner.tick(_frame(), 1000)
                self.assertEqual(extra, bool(list(Path(tmp).rglob("*.json"))))

    def test_关闭记录不分配战场缓冲(self):
        from tests.test_runner import BattleResultRecordingTests
        with tempfile.TemporaryDirectory() as tmp:
            runner = BattleResultRecordingTests()._runner(tmp, record=False)
            self.assertIsNone(runner._battle_review)

    def test_tick会保留战场并记录真实执行结果(self):
        from tests.test_runner import MergeWiringTests, _frame, _running_controller
        from wechat_helper.battle_review import BattleReview
        from wechat_helper.policy.battle_policy import BattleSnapshot
        from wechat_helper.actions import ActionIntent, ActionKind, ActionOutcome
        runner = MergeWiringTests()._runner(_running_controller(), [])
        runner._battle_review = BattleReview()
        runner._last_slots = [("雷神", 2)] * 12
        runner._detect_battle = lambda frame: BattleSnapshot(
            hero_count=12, unlocked_slots=12, occupied_slots=12,
            can_afford_summon=False, can_afford_upgrade=False,
            merge_pair=(4, 9), wave=4,
        )
        runner.tick(_frame(), 1000)
        self.assertEqual(4, runner._battle_review.snapshot["波次"])
        self.assertEqual(_frame().size, runner._battle_review.snapshot["截图尺寸"])
        self.assertIn("实际客户区尺寸", runner._battle_review.snapshot)
        self.assertEqual("executed", runner._battle_review.actions[-1]["执行结果"])
        runner._review_cards = [{"card_index": 1, "skill_name": "幻身入局", "hero_name": "洛基"}]
        intent = ActionIntent("强化卡片_中", ActionKind.CLICK, "UPGRADE_SELECTION", 1)
        runner._on_action_result(intent, ActionOutcome.REJECTED_COOLDOWN)
        self.assertEqual("rejected_cooldown", runner._battle_review.actions[-1]["执行结果"])
        self.assertEqual("幻身入局", runner._battle_review.actions[-1]["面板识别结果"][0]["skill_name"])
        runner._forget_slot_identities()
        self.assertIsNone(runner._battle_review.frame)

    def test_复盘写入失败仍保存结算图并继续(self):
        from tests.test_runner import BattleResultRecordingTests, _frame
        from unittest.mock import Mock
        from wechat_helper.runtime import RuntimeState
        with tempfile.TemporaryDirectory() as tmp:
            runner = BattleResultRecordingTests()._runner(tmp, state="FAILURE_RESULT")
            runner._battle_review.save = Mock(side_effect=OSError("磁盘满了"))
            runner.tick(_frame(), 1000)
            self.assertEqual(1, len(list(Path(tmp).rglob("*.png"))))
            self.assertIs(RuntimeState.RUNNING, runner._controller.state)


if __name__ == "__main__":
    unittest.main()

"""小窗口扫荡、公会未解锁宝箱说明，以及日常最后领奖。"""
from pathlib import Path
import unittest
from PIL import Image, ImageDraw
from tests.test_guild import _流程, _意图
from wechat_helper import guild_workflow as gu
from wechat_helper.play_hall_detector import PlayHallDetector
from wechat_helper.workflow import build_page_recognizer
from wechat_helper.page_signatures import AnchorPageClassifier

ROOT = Path(__file__).resolve().parents[1]


class 扫荡与公会Tests(unittest.TestCase):
    def test_小窗口里明确写扫荡的按钮应读得出(self):
        detector = PlayHallDetector()
        with Image.open(ROOT / '用户游戏截图/玩法大厅/遗迹夺宝_小窗口可扫荡.png') as frame:
            self.assertIs(True, detector.relic(frame.convert('RGB')).can_sweep)

    def test_旧扫荡和挑战两种按钮不混淆(self):
        detector = PlayHallDetector()
        for name, expected in [('遗迹夺宝_可扫荡.png', True), ('遗迹夺宝_已扫荡.png', False)]:
            with self.subTest(name=name), Image.open(ROOT / '用户游戏截图/玩法大厅' / name) as frame:
                self.assertIs(expected, detector.relic(frame.convert('RGB')).can_sweep)

    def test_未解锁宝箱弹框应识别并点空白关闭(self):
        classifier, _ = build_page_recognizer()
        with Image.open(ROOT / '用户游戏截图/工会任务/宝箱未解锁_任务奖励说明.png') as frame:
            result = classifier.classify(frame.convert('RGB'))
        self.assertEqual('GUILD_TASK_REWARD_TOOLTIP', result.state)
        flow = _流程(捐献=False, 砍价=False)
        self.assertEqual(gu.ACTION_REWARD_BLANK,
                         flow.step(result.state, result.confidence, _意图).action)

    def test_任务奖励排在捐献和砍价后面(self):
        flow = _流程()
        self.assertEqual(gu.ACTION_OPEN_DONATE, flow.step('GUILD_HOME', .95, _意图).action)
        flow._finish_donate('捐献完成')
        self.assertEqual(gu.ACTION_OPEN_BARGAIN, flow.step('GUILD_HOME', .95, _意图).action)
        flow._finish_bargain('砍价完成')
        self.assertEqual(gu.ACTION_OPEN_TASKS, flow.step('GUILD_HOME', .95, _意图).action)

    def test_第二第三个宝箱的说明框移动后仍能关闭(self):
        classifier, signatures = build_page_recognizer()
        classifier = AnchorPageClassifier({'GUILD_TASK_REWARD_TOOLTIP':
                                           signatures['GUILD_TASK_REWARD_TOOLTIP']}, classifier._matcher)
        with Image.open(ROOT / '用户游戏截图/工会任务/宝箱未解锁_任务奖励说明.png') as source:
            original = source.convert('RGB')
        bubble = original.crop((130, 177, 357, 316))
        for shift in (128, 240):
            with self.subTest(shift=shift):
                frame = original.copy()
                ImageDraw.Draw(frame).rectangle((130, 177, 357, 316), fill='black')
                frame.paste(bubble, (130 + shift, 177))
                self.assertEqual('GUILD_TASK_REWARD_TOOLTIP', classifier.classify(frame).state)

    def test_新说明框签名不会误认其他页面(self):
        classifier, signatures = build_page_recognizer()
        classifier = AnchorPageClassifier({'GUILD_TASK_REWARD_TOOLTIP':
                                           signatures['GUILD_TASK_REWARD_TOOLTIP']}, classifier._matcher)
        positives = set()
        for path in sorted((ROOT / '用户游戏截图').rglob('*.png')):
            with Image.open(path) as frame:
                if classifier.classify(frame.convert('RGB')).state == 'GUILD_TASK_REWARD_TOOLTIP':
                    positives.add(path.relative_to(ROOT / '用户游戏截图').as_posix())
        self.assertEqual({'工会任务/宝箱未解锁_任务奖励说明.png'}, positives)


if __name__ == '__main__':
    unittest.main()

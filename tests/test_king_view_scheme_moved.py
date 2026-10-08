"""方案入口移到人物下方的实机国王页，仍须识别并进入强化。"""
from pathlib import Path
import unittest
from PIL import Image, ImageDraw
from wechat_helper.workflow import build_page_recognizer
from wechat_helper.page_signatures import AnchorPageClassifier

ROOT = Path(__file__).resolve().parents[1]
NEW_FRAME = ROOT / '用户游戏截图/装备洗炼/国王视图_方案移到人物下方.png'


class 国王页Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recognizer, cls.signatures = build_page_recognizer()

    def test_新布局实机页面仍识别为国王(self):
        with Image.open(NEW_FRAME) as frame:
            result = self.recognizer.classify(frame.convert('RGB'))
        self.assertEqual('KING_VIEW', result.state)
        self.assertGreaterEqual(len(result.anchor_hits), 3)

    def test_旧布局仍识别为国王(self):
        path = ROOT / '用户游戏截图/装备洗炼/02国王试图右上角的强化按钮点击进入强化页.png'
        with Image.open(path) as frame:
            self.assertEqual('KING_VIEW', self.recognizer.classify(frame.convert('RGB')).state)

    def test_方案名称整块遮住也能识别(self):
        with Image.open(NEW_FRAME) as source:
            frame = source.convert('RGB')
        ImageDraw.Draw(frame).rectangle((80, 512, 368, 557), fill='black')
        self.assertEqual('KING_VIEW', self.recognizer.classify(frame).state)

    def test_新布局识别后继续进入强化(self):
        from tests.test_engine_router import _settings
        from dataclasses import replace
        from wechat_helper.config import CommonSettings
        from wechat_helper.daily_workflow import DailyTaskEngine
        from wechat_helper.gear_daily_workflow import ACTION_OPEN_ENHANCE
        from wechat_helper.runtime import RuntimeController
        controller = RuntimeController()
        controller.start()
        engine = DailyTaskEngine(controller=controller,
                                 settings=replace(_settings(), common=CommonSettings(enhance_once=True)))
        with Image.open(NEW_FRAME) as frame:
            result = self.recognizer.classify(frame.convert('RGB'))
        self.assertEqual(ACTION_OPEN_ENHANCE, engine.step(result.state, result.confidence).action)

    def test_其他页面不会因为新标记误认成国王(self):
        # 只扫被修改的这一条签名；避免对每张图重复扫描所有无关页面。
        classifier = AnchorPageClassifier({'KING_VIEW': self.signatures['KING_VIEW']},
                                         self.recognizer._matcher)
        expected = {
            '强化洗炼/国王页_强化有红点.png',
            '竞技场对战/无关_英雄装备页.png',
            '装备洗炼/02国王试图右上角的强化按钮点击进入强化页.png',
            '装备洗炼/国王视图_方案移到人物下方.png',
        }
        found = set()
        for path in sorted((ROOT / '用户游戏截图').rglob('*.png')):
            with Image.open(path) as frame:
                rgb = frame.convert('RGB')
            if classifier.classify(rgb).state == 'KING_VIEW':
                found.add(path.relative_to(ROOT / '用户游戏截图').as_posix())
        self.assertEqual(expected, found)


if __name__ == '__main__':
    unittest.main()

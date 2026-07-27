# -*- coding: utf-8 -*-
"""``wechat_helper.page_signatures`` 的单元测试。

覆盖三个层次：

1. 配置加载与校验（``load_page_signatures``）：字段完整性、取值范围、
   ``min_anchor_hits`` 不得小于 2、红点等噪声区域不得作为锚点名称；
2. 多锚点识别（``AnchorPageClassifier``）：使用 `用户游戏截图/` 目录下的
   9 张真实截图验证识别结果，并用程序化合成图像验证“未知页面”与
   “仅命中单个锚点不判定”两条硬性规则；
3. 连续帧确认（``ContinuousStateConfirmer``）：单帧命中不切换状态，
   连续 N 帧命中才切换，且相邻命中之间超时会重置计数。
"""
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.config import ConfigError
from wechat_helper.page_signatures import (
    DEFAULT_PAGE_SIGNATURES_CONFIG_PATH,
    AnchorPageClassifier,
    AnchorSpec,
    ContinuousStateConfirmer,
    PageStateSignature,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.vision import Region

SCREENSHOT_ROOT = Path("用户游戏截图")

_EXPECTED_STATE_FILES = (
    ("MAIN_CITY", "Windows图1_主城合作模式入口.png"),
    ("COOP_IDLE", "Windows图2_合作模式待机.png"),
    ("TEAM_LOBBY_EMPTY", "Windows图3_组队大厅.png"),
    ("INVITE_DIALOG", "Windows图4_邀请列表.png"),
    ("TEAM_READY", "Windows图5_匹配成功.png"),
    ("BATTLE", "Windows图6_战斗页面.png"),
    ("UPGRADE_SELECTION", "Windows图7_强化选择.png"),
    ("BOSS_CHEST", "Windows图8_宝箱奖励.png"),
    ("VICTORY_RESULT", "Windows图9_胜利结算.png"),
)


def _noise_image(width: int, height: int, seed: int) -> Image.Image:
    """生成程序化的“未知画面”，与游戏中任何真实页面均不相似。"""
    rng = np.random.default_rng(seed)
    array = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    return Image.fromarray(array, mode="RGB")


class LoadPageSignaturesTests(unittest.TestCase):
    """配置文件加载与校验。"""

    def test_loads_all_nine_states_from_default_config(self):
        signatures = load_page_signatures()

        self.assertEqual(len(signatures), 9)
        for state, _filename in _EXPECTED_STATE_FILES:
            self.assertIn(state, signatures)

    def test_every_state_has_at_least_two_anchors(self):
        signatures = load_page_signatures()

        for state, signature in signatures.items():
            self.assertGreaterEqual(
                len(signature.anchors), 2, msg=f"状态「{state}」的锚点数量不足 2 个"
            )
            self.assertGreaterEqual(signature.min_anchor_hits, 2)

    def test_no_anchor_uses_red_dot_or_notification_badge_as_signal(self):
        """红点/提示徽标是易变的通知状态，绝不能作为锚点。"""
        signatures = load_page_signatures()

        for state, signature in signatures.items():
            for anchor in signature.anchors:
                self.assertNotIn("红点", anchor.name)
                self.assertNotIn("提示徽标", anchor.name)

    def test_anchor_source_images_exist_under_screenshot_root(self):
        signatures = load_page_signatures()

        for state, signature in signatures.items():
            for anchor in signature.anchors:
                image_path = SCREENSHOT_ROOT / anchor.source_image
                self.assertTrue(
                    image_path.exists(), msg=f"状态「{state}」锚点「{anchor.name}」的参考图缺失：{image_path}"
                )

    def test_missing_file_raises_config_error(self):
        with self.assertRaises(ConfigError):
            load_page_signatures(Path("config") / "不存在的文件.json")

    def test_min_anchor_hits_below_two_is_rejected(self):
        import json
        import tempfile

        payload = {
            "states": {
                "MAIN_CITY": {
                    "min_anchor_hits": 1,
                    "confirm_frames": 2,
                    "timeout_ms": 4000,
                    "anchors": [
                        {
                            "name": "锚点甲",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.0, 0.0, 0.1, 0.1],
                        },
                        {
                            "name": "锚点乙",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.2, 0.2, 0.1, 0.1],
                        },
                    ],
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "bad.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_page_signatures(path)

    def test_region_out_of_range_is_rejected(self):
        import json
        import tempfile

        payload = {
            "states": {
                "MAIN_CITY": {
                    "min_anchor_hits": 2,
                    "confirm_frames": 2,
                    "timeout_ms": 4000,
                    "anchors": [
                        {
                            "name": "锚点甲",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.0, 0.0, 0.1, 0.1],
                        },
                        {
                            "name": "锚点乙",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.9, 0.9, 0.5, 0.5],
                        },
                    ],
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "bad.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_page_signatures(path)

    def test_anchors_fewer_than_min_anchor_hits_is_rejected(self):
        import json
        import tempfile

        payload = {
            "states": {
                "MAIN_CITY": {
                    "min_anchor_hits": 2,
                    "confirm_frames": 2,
                    "timeout_ms": 4000,
                    "anchors": [
                        {
                            "name": "唯一锚点",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.0, 0.0, 0.1, 0.1],
                        }
                    ],
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "bad.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_page_signatures(path)


class AnchorPageClassifierRealScreenshotTests(unittest.TestCase):
    """使用真实截图（用户游戏截图/ 目录）验证多锚点识别结果。"""

    @classmethod
    def setUpClass(cls):
        cls.signatures = load_page_signatures()
        cls.matcher = build_anchor_matcher(cls.signatures, screenshot_root=SCREENSHOT_ROOT)
        cls.classifier = AnchorPageClassifier(cls.signatures, cls.matcher)

    def test_every_reference_screenshot_is_recognized_as_its_own_state(self):
        for state, filename in _EXPECTED_STATE_FILES:
            with self.subTest(state=state):
                frame = Image.open(SCREENSHOT_ROOT / filename).convert("RGB")
                result = self.classifier.classify(frame)

                self.assertEqual(result.state, state)
                self.assertGreaterEqual(result.confidence, 0.88)
                self.assertGreaterEqual(len(result.anchor_hits), 2)

    def test_main_city_hits_coop_entry_and_bottom_navigation_anchors(self):
        frame = Image.open(SCREENSHOT_ROOT / "Windows图1_主城合作模式入口.png").convert("RGB")

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "MAIN_CITY")
        self.assertIn("合作模式入口", result.anchor_hits)
        self.assertTrue(
            "底部导航_英雄" in result.anchor_hits or "底部导航_国王" in result.anchor_hits
        )

    def test_team_lobby_hits_invite_or_challenge_anchor(self):
        frame = Image.open(SCREENSHOT_ROOT / "Windows图3_组队大厅.png").convert("RGB")

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "TEAM_LOBBY_EMPTY")
        self.assertTrue("邀请卡片" in result.anchor_hits or "挑战按钮" in result.anchor_hits)

    def test_battle_hits_wave_resource_and_left_grid_anchors(self):
        frame = Image.open(SCREENSHOT_ROOT / "Windows图6_战斗页面.png").convert("RGB")

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "BATTLE")
        self.assertIn("波次标签", result.anchor_hits)
        self.assertIn("资源栏", result.anchor_hits)
        self.assertIn("左侧格子", result.anchor_hits)

    def test_unknown_synthetic_image_returns_unknown(self):
        frame = _noise_image(598, 1116, seed=100)

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "UNKNOWN")
        self.assertEqual(result.confidence, 0.0)
        self.assertEqual(result.anchor_hits, {})

    def test_single_anchor_hit_is_not_enough_to_determine_state(self):
        """只把 MAIN_CITY 的一个锚点贴到噪声背景上，另一个锚点位置仍是噪声，
        应判定为 UNKNOWN（不足两个独立锚点命中）。"""
        reference = Image.open(SCREENSHOT_ROOT / "Windows图1_主城合作模式入口.png").convert("RGB")
        frame = _noise_image(reference.width, reference.height, seed=101)

        coop_entry_region = Region(0.46, 0.195, 0.24, 0.045)
        left, top, right, bottom = coop_entry_region.to_pixels(reference.width, reference.height)
        patch = reference.crop((left, top, right, bottom))
        frame.paste(patch, (left, top))

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "UNKNOWN")


class ContinuousStateConfirmerTests(unittest.TestCase):
    """连续帧确认逻辑：避免单帧误判导致状态抖动。"""

    def _signatures(self, confirm_frames=2, timeout_ms=1000):
        anchors = (
            AnchorSpec(name="a", region=Region(0.0, 0.0, 0.1, 0.1), source_image="x.png"),
            AnchorSpec(name="b", region=Region(0.2, 0.2, 0.1, 0.1), source_image="x.png"),
        )
        return {
            "STATE_A": PageStateSignature(
                state="STATE_A",
                anchors=anchors,
                min_confidence=0.88,
                min_anchor_hits=2,
                confirm_frames=confirm_frames,
                timeout_ms=timeout_ms,
            ),
            "STATE_B": PageStateSignature(
                state="STATE_B",
                anchors=anchors,
                min_confidence=0.88,
                min_anchor_hits=2,
                confirm_frames=confirm_frames,
                timeout_ms=timeout_ms,
            ),
        }

    def test_single_frame_does_not_switch_state(self):
        confirmer = ContinuousStateConfirmer(self._signatures())

        confirmed = confirmer.update("STATE_A", timestamp_ms=0)

        self.assertEqual(confirmed, "UNKNOWN")

    def test_switches_after_required_consecutive_frames(self):
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=2))

        confirmer.update("STATE_A", timestamp_ms=0)
        confirmed = confirmer.update("STATE_A", timestamp_ms=150)

        self.assertEqual(confirmed, "STATE_A")

    def test_differing_frame_resets_pending_streak(self):
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=2))

        confirmer.update("STATE_A", timestamp_ms=0)
        confirmer.update("STATE_B", timestamp_ms=150)
        confirmed = confirmer.update("STATE_A", timestamp_ms=300)

        # STATE_A 只连续命中了 1 次（中间被 STATE_B 打断），不足 2 帧，仍未确认。
        self.assertEqual(confirmed, "UNKNOWN")

    def test_confirmed_state_persists_until_new_state_is_confirmed(self):
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=2))
        confirmer.update("STATE_A", timestamp_ms=0)
        confirmer.update("STATE_A", timestamp_ms=150)
        self.assertEqual(confirmer.confirmed_state, "STATE_A")

        # 单帧误判为 STATE_B，不应立即丢弃已确认的 STATE_A。
        confirmed = confirmer.update("STATE_B", timestamp_ms=300)

        self.assertEqual(confirmed, "STATE_A")

    def test_timeout_resets_pending_streak(self):
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=2, timeout_ms=1000))

        confirmer.update("STATE_A", timestamp_ms=0)
        # 两次命中之间间隔超过 timeout_ms，视为不连续，重新计数。
        confirmed = confirmer.update("STATE_A", timestamp_ms=5000)

        self.assertEqual(confirmed, "UNKNOWN")

    def test_state_specific_confirm_frames_are_respected(self):
        signatures = self._signatures()
        # STATE_B 要求连续 3 帧才能确认。
        signatures["STATE_B"] = PageStateSignature(
            state="STATE_B",
            anchors=signatures["STATE_B"].anchors,
            min_confidence=0.88,
            min_anchor_hits=2,
            confirm_frames=3,
            timeout_ms=1000,
        )
        confirmer = ContinuousStateConfirmer(signatures)

        confirmer.update("STATE_B", timestamp_ms=0)
        confirmed_after_two = confirmer.update("STATE_B", timestamp_ms=100)
        confirmed_after_three = confirmer.update("STATE_B", timestamp_ms=200)

        self.assertEqual(confirmed_after_two, "UNKNOWN")
        self.assertEqual(confirmed_after_three, "STATE_B")


if __name__ == "__main__":
    unittest.main()

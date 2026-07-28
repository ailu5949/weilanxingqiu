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

**区分度有 26 倍，但正确答案卡在 0.88 之下。** 0.75 这个上限是固有的：真实
采集的画面尺寸更小（481×899，用户显示缩放 100% 时游戏就渲染这么大），细节
比 598 宽的参考图少，而且是不同时刻的画面（数字、人物位置都不同）。试过四种
缩放方式（原生不缩放、LANCZOS/BICUBIC 升采样、先放大再缩回），得分全在
0.755~0.763，说明匹配器本就做了尺度归一化，方向不是问题。

因此把阈值降到能容纳真实采集的水平。安全性不靠这一个阈值撑着——还有两道闸：
每个状态必须命中 **至少 2 个独立锚点**，以及**连续帧确认**。单个巧合的高分
触发不了状态判定。
"""
from __future__ import annotations

import unittest

from PIL import Image

from wechat_helper.workflow import WorkflowStateTracker

#: 用户在 100% 显示缩放下、用截图软件独立采集的主城画面。
LIVE_MAIN_CITY = "用户游戏截图/关掉缩放后的截屏.png"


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


if __name__ == "__main__":
    unittest.main()

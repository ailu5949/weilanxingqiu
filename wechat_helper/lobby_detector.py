# -*- coding: utf-8 -*-
"""组队大厅视觉检测：把一帧画面变成 `TeamLobbySnapshot`。

这是「视觉层 → 策略层」之间的适配器，只回答「画面上有什么」，不回答
「该不该挑战」——后者是 `wechat_helper.policy.team_policy.decide_challenge`
的职责（纯逻辑，可无图测试）。两者分开，才能让决策规则在没有截图的情况下
被完整覆盖，也让本模块可以只用真实截图来验证识别本身。

检测的四个信号与取材方式（区分度均在真实截图上实测过）：

- `invite_placeholder_visible`：右侧「＋邀请」占位卡是否还在，模板取自
  空大厅截图；
- `teammate_card_visible`：右侧是否出现队友卡片。模板**只取卡片左边缘的
  窄条**，不含昵称与战力数字——那两处随队友而变，拿整块当模板会导致
  「换个队友就认不出」；
- `kick_button_visible`：「请离」按钮是否出现（静态按钮，整块取模板）；
- `challenge_button_enabled`：挑战按钮是否在位。

**票券数量读左上角的「29/30」**，斜杠左边才是拥有量；「挑战」按钮上的「1」
是每次消耗量，不是余额。早期版本因为数字识别未接入而恒返回 None，导致队友
进来后必然停在 pause_ticket_unknown——保护变成了死锁。
（`TextRecognizer`，见计划 Task 7），在此之前一律返回 ``None`` 表示
「未识别」，绝不猜一个数——`decide_challenge` 会据此暂停
（`PAUSE_TICKET_UNKNOWN`），宁可停也不误消耗挑战票。

所有区域坐标一律取自 `config/regions.json`，本模块不含任何硬编码坐标；
模板则在运行时从 `用户游戏截图/` 的参考截图按区域裁剪得到，与
`wechat_helper.page_signatures` 的做法一致，不在代码里嵌图片。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.team_policy import TeamLobbySnapshot
from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

#: 参考截图目录，与 `wechat_helper.page_signatures` 使用同一份素材。
DEFAULT_SCREENSHOT_ROOT = Path(__file__).resolve().parent.parent / "用户游戏截图"

#: 默认匹配阈值。实测四个信号在「有/无」两种画面上的得分差都在 0.6 以上，
#: 0.75 处于两者之间且留有余量；低于阈值一律判定为「不存在」。
DEFAULT_MATCH_THRESHOLD = 0.55

#: 队友卡片模板只取区域左侧这一比例的宽度——避开中部会变化的昵称与战力。
CARD_EDGE_WIDTH_RATIO = 0.15


@dataclass(frozen=True)
class _Signal:
    """一个检测信号：模板从哪张参考截图的哪个区域裁得。"""

    name: str
    source_image: str
    region_name: str
    #: 是否只取区域左侧窄条（用于避开动态文字）。
    left_edge_only: bool = False


_SIGNALS = (
    _Signal("邀请占位", "Windows图3_组队大厅.png", "组队邀请入口"),
    _Signal("队友卡片", "Windows图5_匹配成功.png", "队友区域", left_edge_only=True),
    _Signal("请离按钮", "Windows图5_匹配成功.png", "请离按钮"),
)


#: 挑战按钮判「可以点」的金色占比。实测可点 0.903~0.917、不可点 0.000。
CHALLENGE_GOLD_RATIO = 0.30


def _left_edge(region: Region) -> Region:
    return Region(
        x=region.x,
        y=region.y,
        width=region.width * CARD_EDGE_WIDTH_RATIO,
        height=region.height,
    )


class TeamLobbyDetector:
    """在组队大厅画面上检测队友是否加入、挑战按钮是否在位。"""

    def __init__(
        self,
        *,
        matcher: TemplateMatcher,
        regions: dict[str, Region],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        recognizer=None,
    ) -> None:
        self._matcher = matcher
        self._regions = dict(regions)
        self._threshold = threshold
        #: 数字识别器，用于读左上角的拥有票数；为 None 时票数一律「未识别」。
        self._recognizer = recognizer

    @classmethod
    def build(
        cls,
        *,
        regions: dict[str, Region],
        screenshot_root: str | Path = DEFAULT_SCREENSHOT_ROOT,
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        recognizer=None,
        signals=_SIGNALS,
    ) -> "TeamLobbyDetector":
        """从参考截图裁剪模板并组装检测器。

        缺少参考截图或缺少对应区域配置时立即抛错，而不是留一个永远检测
        不到的信号——静默失效会让「队友没加入」和「识别坏了」无法区分。
        """
        root = Path(screenshot_root)
        matcher = TemplateMatcher()
        for signal in signals:
            if signal.region_name not in regions:
                raise ValueError(f"区域配置缺少「{signal.region_name}」，无法构建检测信号「{signal.name}」")
            image_path = root / signal.source_image
            if not image_path.exists():
                raise ValueError(f"参考截图不存在：{image_path}")

            region = regions[signal.region_name]
            crop_region = _left_edge(region) if signal.left_edge_only else region
            with Image.open(image_path) as source:
                frame = source.convert("RGB")
            # **裁与比都要在参考尺度上**。取材图有 598×1116 的也有 561×1040 的，
            # 而运行时每一帧都会先缩放到参考尺度再识别；照原生尺度裁出来的模板
            # 会差 6.6%，难度层字模与星级模板都因此翻过车。
            if frame.size != REFERENCE_CLIENT_SIZE:
                frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
            matcher.register(signal.name, frame.crop(crop_region.to_pixels(*frame.size)))
        if recognizer is None:
            from wechat_helper.text_recognizer import TextRecognizer

            recognizer = TextRecognizer.build()
        return cls(
            matcher=matcher, regions=regions, threshold=threshold, recognizer=recognizer
        )

    def detect(self, frame: Image.Image) -> TeamLobbySnapshot:
        """把一帧组队大厅画面转成 `TeamLobbySnapshot`。"""
        return TeamLobbySnapshot(
            invite_placeholder_visible=self._hit("邀请占位", "组队邀请入口", frame),
            teammate_card_visible=self._hit("队友卡片", "队友区域", frame, left_edge_only=True),
            kick_button_visible=self._hit("请离按钮", "请离按钮", frame),
            challenge_button_enabled=self._challenge_enabled(frame),
            challenge_tickets=self._read_tickets(frame),
        )

    def _challenge_enabled(self, frame: Image.Image) -> bool:
        """挑战按钮能不能点。**看颜色，不用模板。**

        可以点时是金色的，不能点时整颗变灰。这件事**模板匹配做不了**：匹配走
        灰度、而 `TM_CCOEFF_NORMED` 对亮度线性变化免疫，金与灰在它眼里几乎
        一样——实测拿彩虹层「已准备」那张当模板，连「未准备」那张灰按钮和
        空大厅都一起命中（与 `MINE_HOME` 那一课同源）。

        彩虹层要队员先点「准备」，在那之前这颗按钮是灰的。原先用模板匹配时
        「已准备」也判成不可用，于是**当队长打彩虹层永远开不了局**——一直等
        一个认不出的按钮，而日志上只有「等待队友」。

        实测四种画面下金/灰完全互斥、没有中间地带：

            可以点：金 0.903~0.917、灰 0.000（06 非彩虹已匹配、08 彩虹已准备）
            不能点：金 0.000、    灰 1.000（01 还没队友、07 彩虹未准备）

        门槛取 0.30，落在这条缝的正中。
        """
        left, top, right, bottom = self._regions["挑战按钮"].to_pixels(
            frame.width, frame.height
        )
        patch = np.asarray(frame.crop((left, top, right, bottom)), dtype=int)
        if patch.size == 0:
            return False
        red, green, blue = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        gold = ((red > 180) & (green > 140) & (blue < 150) & (red > blue + 60)).mean()
        return bool(gold > CHALLENGE_GOLD_RATIO)

    def _read_tickets(self, frame: Image.Image) -> int | None:
        """读左上角的拥有票数。读不出时如实返回 ``None``，绝不臆测。

        **读的是「29/30」里斜杠左边的那个数**——「挑战」按钮上的「1」是每次
        消耗量，不是余额；拿它当票数会把 30 张票当成 1 张，一局就停。

        识别器缺席时同样返回 ``None``：宁可让上层如实暂停，也不能凭空给一个
        数——票券判断的下游动作会真的消耗挑战票。
        """
        if self._recognizer is None or "挑战票券" not in self._regions:
            return None
        return self._recognizer.read_int(frame, self._regions["挑战票券"])

    def _hit(
        self, name: str, region_name: str, frame: Image.Image, *, left_edge_only: bool = False
    ) -> bool:
        region = self._regions[region_name]
        if left_edge_only:
            region = _left_edge(region)
        detection = self._matcher.match(frame, name, region, threshold=self._threshold)
        return detection is not None

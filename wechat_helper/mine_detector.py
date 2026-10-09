# -*- coding: utf-8 -*-
"""矿区按钮与主城气泡的识别。只产出数据，不做任何判定——判定在 `policy/mine_policy`。

## 模板从实机截图现裁，不另存素材文件

与页面签名同一种做法（`page_signatures.build_anchor_matcher`）：模板是「某张截图的
某块区域」，两样东西都已经在库里了，再导出一份 PNG 只会多出一份会漂移的副本。

## 两处判据都带领先阈值

分最高还不够，还要比次高分领先 `_MIN_LEAD`。理由与 `UpgradeCardDetector._match`
完全一样：「一键收矿」与「一键雇佣」共用同一块气泡背景，整颗按钮比下来两者能到
0.83 对 1.00——差距只有 0.17，够近的画面就会抖着选错，而选错的后果是点了本不该
点的那颗。裁掉背景只留图标之后差距拉到 0.31~0.35，再加这道门槛就稳了。

## 主城气泡有四种图标，不是一种

使用者给的四张「样式」截图其实是四种不同的气泡：矿石、白银罗盘、黄金罗盘、
彩虹探测仪。前者表示有采完的矿，后三者都表示有空坑可以雇佣。只登记一张模板的话，
另外三种会被当成「没有气泡」——明明有空坑却永远不进去，而且不会有任何一处报错。
"""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.mine_policy import (
    MineAction,
    MineBadge,
    MineSnapshot,
    ShopSnapshot,
)
from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

logger = logging.getLogger(__name__)

#: 参考截图目录。取材与页面签名同源。
DEFAULT_SHOT_ROOT = Path(__file__).resolve().parents[1] / "用户游戏截图" / "矿鼠之家"

#: 矿区底部那颗按钮的**图标部分**。刻意不含下方文字与气泡边框：
#: 那些两张脸完全一样，带上只会稀释差异（实测领先差从 0.31 掉到 0.11）。
BUTTON_REGION = Region(0.440, 0.823, 0.120, 0.042)

#: 主城「矿鼠之家」标签上方那个气泡。矿石气泡比罗盘气泡偏左下，区域取两者的并集。
BADGE_REGION = Region(0.100, 0.430, 0.200, 0.080)

#: 点击落点用整颗按钮的中心，不是图标的中心——图标只是用来认脸的。
BUTTON_CLICK_REGION = Region(0.425, 0.815, 0.150, 0.080)

#: 认脸的分数线。实测：认得出时 0.92~1.00，认不出时（底栏没有这颗按钮）最高 0.55。
_MIN_SCORE = 0.85
#: 领先次高分至少这么多才算数。实测两张脸的差距是 0.31~0.35，留足余量。
_MIN_LEAD = 0.10

#: 气泡的分数线。实测：认得出时 1.00，没有气泡时那块地方是个**雪人**，
#: 对各模板能打到 0.73——阈值松一点点就会天天误报「有矿可收」，白跑一趟。
_BADGE_MIN_SCORE = 0.85

#: 搜索余量。两种窗口尺寸（561×1040 与 598×1116）宽高比差 0.7%，靠它吸收。
_PADDING = 0.02

#: 气泡图标按参考尺度比对（运行时早已缩放到这个尺度）。
REFERENCE_SIZE = (598, 1116)

#: `{模板名: 取材截图}`。按钮两张脸。
_BUTTON_SOURCES = {
    MineAction.COLLECT: "有没有收的矿，需要一键收矿.png",
    MineAction.HIRE: "有闲置没有开采的矿，需要一键雇佣.png",
}

#: 气泡四种图标。罗盘那三种都归到 `COMPASS`——含义相同，区分它们没有用处。
_BADGE_SOURCES = (
    (MineBadge.ORE, "矿石", "有矿已经采集完了.png"),
    (MineBadge.COMPASS, "白银罗盘", "有矿空着没采（样式1）.png"),
    (MineBadge.COMPASS, "黄金罗盘", "有矿空着没采（样式2）.png"),
    (MineBadge.COMPASS, "黄金罗盘小", "有矿空着没采（样式2-1）.png"),
    (MineBadge.COMPASS, "彩虹探测仪", "有矿空着没采（样式2-2）.png"),
)


def _crop(root: Path, name: str, region: Region) -> Image.Image:
    with Image.open(root / name) as image:
        frame = image.convert("RGB")
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return frame.crop((left, top, right, bottom))


def _centre(region: Region, frame: Image.Image) -> tuple[int, int]:
    left, top, right, bottom = region.to_pixels(frame.width, frame.height)
    return (left + right) // 2, (top + bottom) // 2


class MineDetector:
    """认矿区底部那颗按钮是「一键收矿」「一键雇佣」还是根本没有。"""

    def __init__(
        self,
        *,
        shot_root: Path | None = None,
        min_score: float = _MIN_SCORE,
        min_lead: float = _MIN_LEAD,
    ) -> None:
        self._min_score = min_score
        self._min_lead = min_lead
        self._matcher = TemplateMatcher()
        root = shot_root or DEFAULT_SHOT_ROOT
        for action, filename in _BUTTON_SOURCES.items():
            self._matcher.register(action.value, _crop(root, filename, BUTTON_REGION))

    def detect(self, frame: Image.Image) -> MineSnapshot:
        scores: dict[MineAction, float] = {}
        for action in _BUTTON_SOURCES:
            detection = self._matcher.match_tolerant(
                frame, action.value, BUTTON_REGION, threshold=0.0, padding=_PADDING
            )
            scores[action] = detection.score if detection is not None else 0.0

        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        best, best_score = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0

        if best_score < self._min_score:
            # 没有这颗按钮 = 这一轮没事可做。**不是识别失败**，不记警告：
            # 7 个矿都在挖是最常见的局面，记警告会把日志淹掉。
            return MineSnapshot(button=None, button_point=None)
        if best_score - runner_up < self._min_lead:
            logger.warning(
                "矿区按钮两张脸分数太近（%s %.3f vs %.3f），这一帧不点——"
                "宁可什么都不做，也不点一颗认不准的按钮",
                best.value,
                best_score,
                runner_up,
            )
            return MineSnapshot(button=None, button_point=None)

        left, top, right, bottom = BUTTON_CLICK_REGION.to_pixels(frame.width, frame.height)
        point = ((left + right) // 2, (top + bottom) // 2)
        return MineSnapshot(button=best, button_point=point)


#: 矿石气泡里那颗**水晶图标**（x、y、宽、高，占整帧比例）。整块气泡模板带着「x1000」
#: 这类**会变的数字**，而且气泡会弹跳放大：实机 2026-10-09 的「x310」气泡比取材大 1.45
#: 倍，整块模板只有 0.606，被判成没有气泡，矿里有东西却整轮跳过。图标不带数字，多尺度找。
_ORE_ICON_REGION = Region(0.168, 0.478, 0.032, 0.0224)
#: 图标搜索带（含气泡弹跳时的位移）与尺度。正例 0.873~0.933，596 张全库负例最高 0.655。
_ORE_ICON_SEARCH = (0.06, 0.42, 0.34, 0.54)
_ORE_ICON_SCALES = tuple(round(0.9 + 0.05 * i, 2) for i in range(15))
_ORE_ICON_MIN_SCORE = 0.80


#: 「雇佣矿鼠」弹框里三块罗盘卡的中心横坐标与数量标签所在的横带（占整帧比例）。
#: 数量是白字黑描边、靠右下；**只判「是不是 0」**，不读具体数字（那要多一套字模）：
#: 单个数字且形状与取材里那个「0」重合才算 0，其余一律按「有」——判错 0 的后果只是
#: 多点一下白银（点了没反应）或绕过白银，不会误耗别的东西。
_HIRE_TILE_CENTRES = {"白银": 0.285, "黄金": 0.501, "彩虹": 0.717}
_HIRE_COUNT_BAND = (0.468, 0.512)
_ZERO_SOURCE = ("一键雇佣，有黄金罗盘没有彩虹探测仪.png", "彩虹")
_ZERO_MIN_IOU = 0.70
#: 一个数字字形约 12 像素宽（参考尺度）；超过它就是两位以上，一定不是 0。
_SINGLE_GLYPH_MAX_WIDTH = 15


def _count_mask(frame: Image.Image, name: str):
    import numpy as np

    rgb = np.array(frame.convert("RGB").resize(REFERENCE_SIZE)).astype(int)
    centre = _HIRE_TILE_CENTRES[name]
    x0, x1 = int((centre - 0.01) * 598), int((centre + 0.095) * 598)
    y0, y1 = int(_HIRE_COUNT_BAND[0] * 1116), int(_HIRE_COUNT_BAND[1] * 1116)
    mask = rgb[y0:y1, x0:x1].min(axis=2) > 225
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    return mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


class MineHireDialogReader:
    """「雇佣矿鼠」弹框：白银／黄金罗盘是不是 0 个。"""

    def __init__(self, *, shot_root: Path | None = None) -> None:
        root = shot_root or DEFAULT_SHOT_ROOT
        with Image.open(root / _ZERO_SOURCE[0]) as image:
            self._zero = _count_mask(image, _ZERO_SOURCE[1])

    def _is_zero(self, frame: Image.Image, name: str) -> bool | None:
        import cv2
        import numpy as np

        mask = _count_mask(frame, name)
        if mask is None:
            return None
        if mask.shape[1] > _SINGLE_GLYPH_MAX_WIDTH:
            return False
        h, w = self._zero.shape
        a = cv2.resize(mask.astype("uint8"), (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
        union = np.logical_or(a, self._zero).sum()
        if not (union and np.logical_and(a, self._zero).sum() / union >= _ZERO_MIN_IOU):
            return False
        # 只看形状重合分不开 0 和 9（同一帧上 9 能拿到 0.87）。0 的**正中间是空的**，
        # 6/8/9/3/7 的中间都有一笔：实测 0 恒为 0 个亮点，别的数字至少 7 个。
        height, width = mask.shape
        centre = mask[int(height * 0.35):int(height * 0.65) + 1, int(width * 0.3):int(width * 0.7) + 1]
        return bool(centre.sum() == 0)

    def read(self, frame: Image.Image) -> MineSnapshot:
        return MineSnapshot(
            button=None,
            silver_empty=self._is_zero(frame, "白银"),
            gold_empty=self._is_zero(frame, "黄金"),
        )


class MainCityBadgeDetector:
    """认主城「矿鼠之家」图标上那个气泡：矿石 / 罗盘 / 没有。

    气泡只决定「要不要进去」。认错的代价是白跑一趟或少跑一趟，都不严重——
    因此这里**不带领先阈值**，只要有一张模板过线就算数。矿石与罗盘的图案差得远
    （实测互相只有 0.50~0.60），不存在认混的风险。
    """

    def __init__(
        self, *, shot_root: Path | None = None, min_score: float = _BADGE_MIN_SCORE
    ) -> None:
        self._min_score = min_score
        self._matcher = TemplateMatcher()
        self._badges: list[tuple[MineBadge, str]] = []
        root = shot_root or DEFAULT_SHOT_ROOT
        for badge, name, filename in _BADGE_SOURCES:
            key = f"气泡_{name}"
            self._matcher.register(key, _crop(root, filename, BADGE_REGION))
            self._badges.append((badge, key))
        self._ore_icons = self._build_ore_icons(root)

    def detect(self, frame: Image.Image) -> MineBadge:
        best_badge = MineBadge.NONE
        best_score = self._min_score
        for badge, key in self._badges:
            detection = self._matcher.match_tolerant(
                frame, key, BADGE_REGION, threshold=0.0, padding=_PADDING
            )
            score = detection.score if detection is not None else 0.0
            if score >= best_score:
                best_badge, best_score = badge, score
        if best_badge is MineBadge.NONE and self._ore_icon_score(frame) >= _ORE_ICON_MIN_SCORE:
            return MineBadge.ORE
        return best_badge

    @staticmethod
    def _build_ore_icons(root: Path):
        import cv2
        import numpy as np

        icon = _crop(root, "有矿已经采集完了.png", _ORE_ICON_REGION).convert("L")
        gray = np.array(icon)
        return tuple(
            cv2.resize(
                gray, None, fx=scale, fy=scale,
                interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC,
            )
            for scale in _ORE_ICON_SCALES
        )

    def _ore_icon_score(self, frame: Image.Image) -> float:
        import cv2
        import numpy as np

        gray = np.array(frame.convert("L").resize(REFERENCE_SIZE))
        width, height = REFERENCE_SIZE
        left, top, right, bottom = _ORE_ICON_SEARCH
        band = gray[int(top * height):int(bottom * height), int(left * width):int(right * width)]
        best = 0.0
        for template in self._ore_icons:
            if template.shape[0] > band.shape[0] or template.shape[1] > band.shape[1]:
                continue
            best = max(best, float(cv2.matchTemplate(band, template, cv2.TM_CCOEFF_NORMED).max()))
        return best


#: 兑换商店 / 道具购买两页上的区域。全部量自 561×1040 的实机截图。
#:
#: 顶栏钻石数两页同位置；价格只有购买弹框有。实测 `TextRecognizer` 读得出
#: 1376 / 1045 / 48——**这一点是整条支线成立的前提**：钻石读不出时
#: 「钻石保留下限」那道刹车就失效了，`compass_purchase` 会拒绝买。
DIAMOND_REGION = Region(0.115, 0.120, 0.125, 0.028)
UNIT_PRICE_REGION = Region(0.470, 0.615, 0.120, 0.030)
#: 兑换商店里「黄金罗盘」那张卡。**位置对不代表东西对**——商店将来可能上架别的
#: 道具，所以卡片名同时也是 `MINE_EXCHANGE_SHOP` 的锚点之一，认不出就不会进这一页。
COMPASS_CARD_REGION = Region(0.214, 0.409, 0.258, 0.202)
BUY_BUTTON_REGION = Region(0.357, 0.606, 0.294, 0.058)
SHOP_CLOSE_REGION = Region(0.882, 0.308, 0.089, 0.048)
PURCHASE_CLOSE_REGION = Region(0.873, 0.288, 0.089, 0.043)
#: 「今日可购买 95/99」里那两个数（不含前面的中文与冒号）。
QUOTA_REGION = Region(0.552, 0.505, 0.098, 0.026)

#: 配额那一行的字模取材：(截图, 该处显示的内容)。
#:
#: **只有 9 / 5 / 斜杠三种字形**——一张截图里就这么多。于是「99/99」（一个没买）
#: 与「95/99」（买满 4 个）读得出，中间的 98、97、96 读不出，此时退回本地计数。
#: 补一张剩余是别的数的截图就能把 0~9 配齐。
_QUOTA_SAMPLES = (
    ("商店点击道具购买页，如图95-99则表示已经购买4次当日不再购买.png", "95/99"),
)


class MineShopDetector:
    """读兑换商店与道具购买两页。**只产出数据**，买不买在 `mine_policy`。

    与别的识别器不同的是它一个模板都不注册：这两页要的全是**数字**与**固定落点**，
    而页面本身已由页面签名认过了。再叠一层模板匹配只会多一个会坏的地方。
    """

    def __init__(self, recognizer=None, quota_reader=None) -> None:
        from wechat_helper.text_recognizer import TextRecognizer

        self._recognizer = recognizer or TextRecognizer.build()
        self._quota = quota_reader or MineQuotaReader()

    def read_shop(self, frame: Image.Image) -> ShopSnapshot:
        return ShopSnapshot(
            diamonds=self._recognizer.read_int(frame, DIAMOND_REGION),
            compass_card_point=_centre(COMPASS_CARD_REGION, frame),
            close_point=_centre(SHOP_CLOSE_REGION, frame),
        )

    def read_purchase(self, frame: Image.Image) -> ShopSnapshot:
        return ShopSnapshot(
            diamonds=self._recognizer.read_int(frame, DIAMOND_REGION),
            unit_price=self._recognizer.read_int(frame, UNIT_PRICE_REGION),
            buy_point=_centre(BUY_BUTTON_REGION, frame),
            close_point=_centre(PURCHASE_CLOSE_REGION, frame),
            bought_today=self._quota.bought_today(frame),
        )


def _build_quota_templates(root: Path):
    """从实机截图裁出配额那一行的字模。缺字形不报错——读不出会退回本地计数。"""
    import numpy as np

    from wechat_helper.text_recognizer import _normalize, _segment, dark_digit_mask

    templates: dict[str, list] = {}
    for filename, label in _QUOTA_SAMPLES:
        with Image.open(root / filename) as source:
            frame = source.convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        rgb = np.asarray(frame.crop(QUOTA_REGION.to_pixels(*frame.size)))
        glyphs = _segment(rgb, dark_digit_mask)
        if len(glyphs) != len(label):
            raise ValueError(
                f"配额字模切分与标注不符：{filename} 标注「{label}」"
                f"（{len(label)} 位），实际切出 {len(glyphs)} 个"
            )
        for char, glyph in zip(label, glyphs):
            templates.setdefault(char, []).append(_normalize(glyph.image))
    return templates


class MineQuotaReader:
    """读「今日可购买 N/M」，算出**今天已经买了几个**。

    **这是权威，本地计数只是兜底。** 游戏自己记着这个数，它跨重启、也包含手动买的
    那几次；本地计数文件只知道本程序买过几个。原先的设计说这行「读不出来」，那个
    结论是错的——错在掩码：默认掩码只保留白字与红字，而这行是**浅底深字**，整行
    被滤成空白。换成 `dark_digit_mask` 之后切得干干净净。

    **字形覆盖目前不全**（只有一张取材，拿到 9 / 5 / 斜杠），所以剩余是 98/97/96
    时读不出、返回 ``None``，由调用方退回本地计数。读不出**绝不猜**：猜错的方向
    是多买，而这条支线花的是钻石。
    """

    def __init__(self, *, shot_root: Path | None = None) -> None:
        from wechat_helper.text_recognizer import TextRecognizer, dark_digit_mask

        root = shot_root or (DEFAULT_SHOT_ROOT)
        self._reader = TextRecognizer(
            templates=_build_quota_templates(root), mask=dark_digit_mask
        )

    def read(self, frame: Image.Image) -> tuple[int, int] | None:
        """返回 ``(剩余, 上限)``；任一字形读不出就返回 ``None``。"""
        import numpy as np

        from wechat_helper.text_recognizer import _segment, dark_digit_mask

        rgb = np.asarray(frame.crop(QUOTA_REGION.to_pixels(*frame.size)))
        glyphs = _segment(rgb, dark_digit_mask)
        if not glyphs:
            return None
        chars = []
        for glyph in glyphs:
            char = self._reader._match(glyph.image)  # noqa: SLF001
            if char is None:
                return None
            chars.append(char)
        text = "".join(chars)
        left, _, right = text.partition("/")
        if not right or not left.isdigit() or not right.isdigit():
            return None
        return int(left), int(right)

    def bought_today(self, frame: Image.Image) -> int | None:
        """今天已经买了几个 = 上限 − 剩余。读不出返回 ``None``。"""
        quota = self.read(frame)
        if quota is None:
            return None
        remaining, total = quota
        return max(0, total - remaining)

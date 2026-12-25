# -*- coding: utf-8 -*-
"""基于多锚点组合的正式页面识别模块。

取代 `wechat_helper.workflow` 早期基于 Pillow 全图评分的雏形
（`build_default_signatures` + `PageSignature` 整图比较），改为：

- 每个页面状态由多个**独立锚点**（局部小区域 + 参考模板）组成，锚点模板
  在运行时按 `region`（相对坐标）从对应参考截图裁剪得到，坐标与参考图
  文件名均来自 :mod:`config/page_signatures.json`，不在代码中硬编码；
- 一个页面必须**同时命中至少两个独立锚点**才判定为该状态，仅命中单个
  锚点一律视为不判定（``UNKNOWN``），避免局部相似导致误判；
- 红点、玩家昵称、动态伤害数字、怪物位置等易变/噪声元素不参与锚点匹配
  （体现在 `config/page_signatures.json` 中锚点区域的选取上，本模块对
  "红点" 一类名称做防御性校验，拒绝加载）；
- 每个状态在配置中独立声明最小置信度门槛（继承自
  `wechat_helper.config` 加载的 `min_state_confidence`，也可在配置中按
  状态覆盖）、连续确认帧数与超时时间，交由 :class:`ContinuousStateConfirmer`
  执行“单帧命中不切换状态，连续 N 帧才切换”的规则。

锚点匹配后端复用 :mod:`wechat_helper.cv_matcher` 的
:class:`~wechat_helper.cv_matcher.TemplateMatcher`（OpenCV 归一化模板
匹配），沿用 Task 2 已验证的鲁棒性（对动画、数字变化、特效、轻微压缩
噪声与位置偏差不敏感）。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

from PIL import Image

from wechat_helper.config import ConfigError
from wechat_helper.cv_matcher import Detection, TemplateMatcher, pil_to_gray_ndarray
from wechat_helper.vision import Region

#: 未能判定为任何已知页面状态时返回的状态名。
UNKNOWN_STATE = "UNKNOWN"

#: 判定为任一状态所需的最少独立锚点命中数（硬性下限，即便配置中把
#: `min_anchor_hits` 设得更低，实际生效值也不会低于该下限）。
HARD_MINIMUM_ANCHOR_HITS = 2

#: 锚点匹配时在标称区域四周留出的搜索余量（相对画面宽高的比例）。
#:
#: 页面锚点位置是固定的，本来不需要搜索。但真实采集的画面要先从实际客户区
#: 尺寸等比缩放到参考尺度，取整之后与参考图往往差一两个像素——而小锚点对
#: 位移极其敏感：实测 47×29 像素的"波次"标签平移 1 像素，归一化互相关就从
#: 1.000 掉到 0.485，2 像素掉到 0.068。这正是实机跑到战斗页却一直判 UNKNOWN
#: 的直接原因。
#:
#: 0.02 对应 598 宽画面上约 12 像素，足以吸收缩放误差；再大就等于允许锚点
#: 在画面里到处找相似图案，把平移容错变成误判来源。
ANCHOR_SEARCH_PADDING = 0.02

#: 配置中省略对应字段时使用的默认值。
DEFAULT_MIN_ANCHOR_HITS = 2
DEFAULT_CONFIRM_FRAMES = 2
DEFAULT_TIMEOUT_MS = 4000
DEFAULT_MIN_CONFIDENCE = 0.88

#: 锚点名称中一旦出现这些子串，视为把易变的通知徽标当作了锚点，直接拒绝加载。
_FORBIDDEN_ANCHOR_NAME_SUBSTRINGS = ("红点", "提示徽标", "未读", "小红点")


def _project_root() -> Path:
    """返回项目根目录（`wechat_helper` 包所在目录的上一级）。"""
    return Path(__file__).resolve().parents[1]


DEFAULT_PAGE_SIGNATURES_CONFIG_PATH = _project_root() / "config" / "page_signatures.json"
DEFAULT_SCREENSHOT_ROOT = _project_root() / "用户游戏截图"


@dataclass(frozen=True)
class AnchorSpec:
    """一个页面锚点的定义：名称 + 相对区域 + 模板来源截图。

    `search_padding` 是该锚点单独的搜索余量（相对画面宽高的比例），仅对
    **个别**位置会整体偏移的锚点放宽——固定位置的锚点一律用全局默认值
    :data:`ANCHOR_SEARCH_PADDING`，为 ``None`` 即表示沿用全局值。

    `alt_source_images` 是同一区域的**备用取材**（同一个锚点注册多张模板、取最高分），
    给「同一颗按钮有两种样子」用，例如战斗页开关打开时底色变金。**不另立锚点**：
    另立会让该页命中数上限变大，压过盖在它上面的弹框／面板。
    """

    name: str
    region: Region
    source_image: str
    search_padding: float | None = None
    alt_source_images: tuple[str, ...] = ()


@dataclass(frozen=True)
class PageStateSignature:
    """一个页面状态的完整签名：锚点集合 + 判定阈值 + 帧确认参数。"""

    state: str
    anchors: tuple[AnchorSpec, ...]
    min_confidence: float
    min_anchor_hits: int
    confirm_frames: int
    timeout_ms: int
    #: 这个签名只是另一页的**另一种版式**：命中后按那个状态报出去，下游一个字都不用改。
    #: 与往原签名里加锚点的区别：不抬高原页面的命中数上限、不会压过盖在它上面的弹框。
    resolves_to: str | None = None


@dataclass(frozen=True)
class PageDetectionResult:
    """单帧多锚点识别的结果。"""

    state: str
    confidence: float
    anchor_hits: dict[str, Detection]


@dataclass(frozen=True)
class PageCandidateDiagnostic:
    state: str
    required_hits: int
    threshold: float
    hits: tuple[tuple[str, float], ...]
    missing: tuple[str, ...]


def _anchor_key(state: str, anchor_name: str) -> str:
    """`TemplateMatcher` 中登记锚点模板使用的唯一键，避免不同状态同名锚点互相覆盖。"""
    return f"{state}::{anchor_name}"


def _load_json_utf8(path: Path) -> object:
    """以 UTF-8 编码加载 JSON 文件，失败时抛出中文说明的 ConfigError。"""
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError as exc:
        raise ConfigError(f"页面锚点配置文件不存在：{path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"页面锚点配置文件不是合法的 JSON：{path}，原因：{exc}") from exc


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _parse_region(state: str, anchor_name: str, value: object) -> Region:
    if not isinstance(value, list) or len(value) != 4:
        raise ConfigError(
            f"状态「{state}」锚点「{anchor_name}」的 region 必须是包含 4 个数值的数组 [x, y, width, height]"
        )

    x, y, width, height = value
    for field_name, field_value in (("x", x), ("y", y), ("width", width), ("height", height)):
        if not _is_number(field_value):
            raise ConfigError(f"状态「{state}」锚点「{anchor_name}」的 {field_name} 必须是数字")
        if not (0.0 <= float(field_value) <= 1.0):
            raise ConfigError(
                f"状态「{state}」锚点「{anchor_name}」的 {field_name}={field_value} 超出 0.0～1.0 范围"
            )

    if x + width > 1.0 + 1e-6:
        raise ConfigError(f"状态「{state}」锚点「{anchor_name}」的 x + width 超出画面右边界")
    if y + height > 1.0 + 1e-6:
        raise ConfigError(f"状态「{state}」锚点「{anchor_name}」的 y + height 超出画面下边界")

    return Region(float(x), float(y), float(width), float(height))


def _parse_anchor(state: str, value: object) -> AnchorSpec:
    if not isinstance(value, dict):
        raise ConfigError(f"状态「{state}」的锚点必须是 JSON 对象")

    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"状态「{state}」存在缺少 name 字段的锚点")

    for forbidden in _FORBIDDEN_ANCHOR_NAME_SUBSTRINGS:
        if forbidden in name:
            raise ConfigError(
                f"状态「{state}」锚点「{name}」名称包含「{forbidden}」，红点等通知徽标不得作为锚点"
            )

    source_image = value.get("source_image")
    if not isinstance(source_image, str) or not source_image.strip():
        raise ConfigError(f"状态「{state}」锚点「{name}」缺少 source_image 字段")

    region = _parse_region(state, name, value.get("region"))

    search_padding = value.get("search_padding")
    if search_padding is not None:
        if not _is_number(search_padding) or not (0.0 <= float(search_padding) <= 1.0):
            raise ConfigError(
                f"状态「{state}」锚点「{name}」的 search_padding 必须是 0.0～1.0 之间的数字"
            )

    alt_source_images = value.get("alt_source_images", [])
    if not isinstance(alt_source_images, list) or not all(
        isinstance(item, str) and item.strip() for item in alt_source_images
    ):
        raise ConfigError(f"状态「{state}」锚点「{name}」的 alt_source_images 必须是截图文件名数组")

    return AnchorSpec(
        name=name,
        region=region,
        source_image=source_image,
        search_padding=None if search_padding is None else float(search_padding),
        alt_source_images=tuple(alt_source_images),
    )


def _parse_state(state: str, value: object, *, default_min_confidence: float) -> PageStateSignature:
    if not isinstance(value, dict):
        raise ConfigError(f"状态「{state}」的配置必须是 JSON 对象")

    raw_anchors = value.get("anchors")
    if not isinstance(raw_anchors, list) or not raw_anchors:
        raise ConfigError(f"状态「{state}」必须配置至少一个锚点")

    anchors = tuple(_parse_anchor(state, item) for item in raw_anchors)

    anchor_names = [anchor.name for anchor in anchors]
    if len(anchor_names) != len(set(anchor_names)):
        raise ConfigError(f"状态「{state}」存在重复的锚点名称")

    min_anchor_hits = value.get("min_anchor_hits", DEFAULT_MIN_ANCHOR_HITS)
    if not _is_positive_int(min_anchor_hits) or min_anchor_hits < HARD_MINIMUM_ANCHOR_HITS:
        raise ConfigError(
            f"状态「{state}」的 min_anchor_hits 必须是不小于 {HARD_MINIMUM_ANCHOR_HITS} 的正整数"
            "（页面必须至少命中两个独立锚点才可判定，单锚点命中不得判定为已知状态）"
        )

    if len(anchors) < min_anchor_hits:
        raise ConfigError(
            f"状态「{state}」的锚点总数（{len(anchors)}）少于 min_anchor_hits（{min_anchor_hits}），永远无法判定为该状态"
        )

    confirm_frames = value.get("confirm_frames", DEFAULT_CONFIRM_FRAMES)
    if not _is_positive_int(confirm_frames):
        raise ConfigError(f"状态「{state}」的 confirm_frames 必须是正整数")

    timeout_ms = value.get("timeout_ms", DEFAULT_TIMEOUT_MS)
    if not _is_positive_int(timeout_ms):
        raise ConfigError(f"状态「{state}」的 timeout_ms 必须是正整数（毫秒）")

    min_confidence = value.get("min_confidence", default_min_confidence)
    if not _is_number(min_confidence) or not (0.0 <= float(min_confidence) <= 1.0):
        raise ConfigError(f"状态「{state}」的 min_confidence 必须在 0.0～1.0 之间")

    resolves_to = value.get("resolves_to")
    if resolves_to is not None and (not isinstance(resolves_to, str) or not resolves_to.strip()):
        raise ConfigError(f"状态「{state}」的 resolves_to 必须是另一个状态名")

    return PageStateSignature(
        resolves_to=resolves_to,
        state=state,
        anchors=anchors,
        min_confidence=float(min_confidence),
        min_anchor_hits=int(min_anchor_hits),
        confirm_frames=int(confirm_frames),
        timeout_ms=int(timeout_ms),
    )


def load_page_signatures(
    path: str | Path = DEFAULT_PAGE_SIGNATURES_CONFIG_PATH,
    *,
    default_min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> dict[str, PageStateSignature]:
    """加载并校验 `config/page_signatures.json`，返回 ``{状态名: PageStateSignature}``。

    `default_min_confidence` 通常应传入
    `wechat_helper.config.load_runtime_config().min_state_confidence`
    （默认 0.88），供未在 JSON 中显式覆盖 `min_confidence` 的状态使用。

    校验规则（任一不满足即抛出 :class:`~wechat_helper.config.ConfigError`）：

    - 根节点必须包含非空的 `states` 对象；
    - 每个状态至少配置 1 个锚点，且锚点总数不少于该状态的 `min_anchor_hits`；
    - `min_anchor_hits` 不得小于 2（页面必须至少命中两个独立锚点才判定）；
    - 锚点名称不得包含"红点"等易变通知徽标的字样；
    - 每个锚点的 `region` 必须是合法的相对坐标 `[x, y, width, height]`。
    """
    config_path = Path(path)
    data = _load_json_utf8(config_path)

    if not isinstance(data, dict):
        raise ConfigError(f"页面锚点配置文件根节点必须是 JSON 对象：{config_path}")

    states = data.get("states")
    if not isinstance(states, dict) or not states:
        raise ConfigError(f"页面锚点配置文件必须包含非空的 states 对象：{config_path}")

    signatures: dict[str, PageStateSignature] = {}
    for state, value in states.items():
        if not isinstance(state, str) or not state.strip():
            raise ConfigError("页面锚点配置中存在非法的状态名")
        if state == UNKNOWN_STATE:
            raise ConfigError(f"状态名不得为保留字「{UNKNOWN_STATE}」")
        signatures[state] = _parse_state(state, value, default_min_confidence=default_min_confidence)

    for state, signature in signatures.items():
        target = signature.resolves_to
        if target is not None and (target not in signatures or signatures[target].resolves_to):
            raise ConfigError(f"状态「{state}」的 resolves_to「{target}」不是一个现有的页面状态")

    return signatures


def build_anchor_matcher(
    signatures: dict[str, PageStateSignature],
    *,
    screenshot_root: str | Path = DEFAULT_SCREENSHOT_ROOT,
    matcher: TemplateMatcher | None = None,
) -> TemplateMatcher:
    """按 `signatures` 中每个锚点的 `region`，从对应参考截图裁剪模板并注册。

    参考截图从 `screenshot_root`（默认 `用户游戏截图/`）按 `source_image`
    文件名加载；同一状态、同一锚点名称在同一个 `TemplateMatcher` 中只会
    注册一次（登记键为 `f"{state}::{anchor.name}"`），不同状态的同名锚点
    互不影响。
    """
    root = Path(screenshot_root)
    matcher = matcher if matcher is not None else TemplateMatcher()

    # 同一张参考图可能被多个锚点复用，缓存已加载的图像避免重复读盘/解码。
    loaded_images: dict[str, Image.Image] = {}

    for state, signature in signatures.items():
        for anchor in signature.anchors:
            for source_image in (anchor.source_image, *anchor.alt_source_images):
                reference = loaded_images.get(source_image)
                if reference is None:
                    image_path = root / source_image
                    if not image_path.exists():
                        raise ConfigError(
                            f"状态「{state}」锚点「{anchor.name}」的参考截图不存在：{image_path}"
                        )
                    reference = Image.open(image_path).convert("RGB")
                    loaded_images[source_image] = reference

                left, top, right, bottom = anchor.region.to_pixels(reference.width, reference.height)
                if right <= left or bottom <= top:
                    raise ConfigError(
                        f"状态「{state}」锚点「{anchor.name}」的 region 换算到参考图 "
                        f"{source_image}（{reference.width}x{reference.height}）后退化为空区域"
                    )

                template = reference.crop((left, top, right, bottom))
                matcher.register(_anchor_key(state, anchor.name), template)

    return matcher


class AnchorPageClassifier:
    """基于多锚点组合判定当前页面状态的分类器。

    对每个候选状态，逐一用其锚点在 `frame` 对应位置做模板匹配；只有命中
    锚点数达到该状态的 `min_anchor_hits`（且不低于硬性下限 2）才视为候选
    结果。若存在多个候选状态，优先选择命中锚点数更多者，命中数相同时选
    择平均置信度更高者；若没有任何状态达标，返回 `UNKNOWN`。

    锚点匹配走 :meth:`~wechat_helper.cv_matcher.TemplateMatcher.match_tolerant`
    而非 `match`：锚点位置虽然固定，但真实采集经过等比缩放后与参考图会差
    一两个像素，而定长比对对小锚点的位移毫无容忍度（见
    :data:`ANCHOR_SEARCH_PADDING` 的说明）。
    """

    def __init__(self, signatures: dict[str, PageStateSignature], matcher: TemplateMatcher):
        self._signatures = signatures
        self._matcher = matcher
        self._last_diagnostics: tuple[PageCandidateDiagnostic, ...] = ()

    def diagnostic_lines(self) -> list[str]:
        """复用本帧匹配结果，不重新扫描，也不改变任何识别门槛。"""
        return [
            f"{item.state} 锚点{len(item.hits)}/{item.required_hits} 门槛{item.threshold:.3f}；"
            f"命中={','.join(f'{name}:{score:.3f}' for name, score in item.hits) or '无'}；"
            f"未命中={','.join(item.missing[:6]) or '无'}"
            for item in self._last_diagnostics
        ]

    def classify(self, frame: Image.Image) -> PageDetectionResult:
        best: PageDetectionResult | None = None
        diagnostics = []
        # **整帧只转一次灰度。** 原先每个锚点各转一次（254 次），认一页要 470ms 左右，
        # 其中八成花在重复转换上——开局召唤一下等一下，慢就慢在这里。
        frame_gray = pil_to_gray_ndarray(frame)

        for state, signature in self._signatures.items():
            hits: dict[str, Detection] = {}
            for anchor in signature.anchors:
                detection = self._matcher.match_tolerant(
                    frame,
                    _anchor_key(state, anchor.name),
                    anchor.region,
                    threshold=signature.min_confidence,
                    padding=(
                        anchor.search_padding
                        if anchor.search_padding is not None
                        else ANCHOR_SEARCH_PADDING
                    ),
                    frame_gray=frame_gray,
                )
                if detection is not None:
                    hits[anchor.name] = detection

            required_hits = max(signature.min_anchor_hits, HARD_MINIMUM_ANCHOR_HITS)
            diagnostics.append(PageCandidateDiagnostic(
                state=state, required_hits=required_hits, threshold=signature.min_confidence,
                hits=tuple((name, hit.score) for name, hit in hits.items()),
                missing=tuple(anchor.name for anchor in signature.anchors if anchor.name not in hits),
            ))
            if len(hits) < required_hits:
                continue  # 命中锚点数不足，不得判定为该状态（哪怕只差一个）

            confidence = sum(detection.score for detection in hits.values()) / len(hits)
            candidate = PageDetectionResult(
                state=signature.resolves_to or state, confidence=confidence, anchor_hits=hits
            )

            if best is None:
                best = candidate
                continue
            if len(hits) > len(best.anchor_hits):
                best = candidate
            elif len(hits) == len(best.anchor_hits) and confidence > best.confidence:
                best = candidate

        self._last_diagnostics = tuple(sorted(diagnostics, key=lambda item: (
            -len(item.hits), -sum(score for _, score in item.hits) / max(1, len(item.hits)),
        ))[:3])
        if best is None:
            return PageDetectionResult(state=UNKNOWN_STATE, confidence=0.0, anchor_hits={})
        return best


@dataclass
class _PendingState:
    """尚未达到确认帧数的候选状态及其累计信息。

    `last_seen_ms` 记录的是**最近一次**命中该候选状态的时间戳（而非该候选
    状态第一次出现的时间戳）——超时判定必须比较“相邻两次命中之间的间隔”，
    而不是“距离连续序列起点的总时长”，否则 `confirm_frames` 较大（如
    VICTORY_RESULT 的 3）时，即便每一帧都紧邻上一帧、连续性从未真正中断，
    也会仅仅因为“序列总时长”超过 `timeout_ms` 而被错误重置。
    """

    state: str
    count: int
    last_seen_ms: float


class ContinuousStateConfirmer:
    """连续帧确认器：把单帧识别结果转换为“已确认”的当前状态。

    规则：

    - 单帧命中不会立即切换已确认状态；
    - 同一状态连续命中达到该状态配置的 `confirm_frames` 次数后才切换；
    - 若**相邻两次命中之间**的时间间隔超过该状态配置的 `timeout_ms`（即
      本次命中时间戳减去上一次命中时间戳，而非减去连续序列第一次命中的
      时间戳），视为连续性中断，累计计数重新从 1 开始；`confirm_frames`
      较大的状态（如 VICTORY_RESULT 的 3）也不会因为“序列总时长”较长而
      被误判为超时——只要每相邻两帧间隔都未超过 `timeout_ms` 即可；
    - 切换为 `UNKNOWN` 同样遵循以上规则（默认沿用 `unknown_confirm_frames`/
      `unknown_timeout_ms`，避免瞬时误判把已确认的真实状态错误地清空）。
    """

    def __init__(
        self,
        signatures: dict[str, PageStateSignature],
        *,
        unknown_confirm_frames: int = DEFAULT_CONFIRM_FRAMES,
        unknown_timeout_ms: int = DEFAULT_TIMEOUT_MS,
    ):
        self._signatures = signatures
        self._unknown_confirm_frames = max(1, unknown_confirm_frames)
        self._unknown_timeout_ms = max(1, unknown_timeout_ms)
        self._confirmed_state = UNKNOWN_STATE
        self._pending: _PendingState | None = None

    @property
    def confirmed_state(self) -> str:
        """当前已确认（经过连续帧验证）的状态。"""
        return self._confirmed_state

    def _required_frames(self, state: str) -> int:
        if state == UNKNOWN_STATE:
            return self._unknown_confirm_frames
        signature = self._signatures.get(state)
        return signature.confirm_frames if signature is not None else DEFAULT_CONFIRM_FRAMES

    def _timeout_ms(self, state: str) -> float:
        if state == UNKNOWN_STATE:
            return self._unknown_timeout_ms
        signature = self._signatures.get(state)
        return signature.timeout_ms if signature is not None else DEFAULT_TIMEOUT_MS

    def update(self, detected_state: str, timestamp_ms: float) -> str:
        """输入一帧的单帧识别结果，返回连续帧确认后的当前状态。"""
        if detected_state == self._confirmed_state:
            self._pending = None  # 已经是当前确认状态，无需累计候选计数
            return self._confirmed_state

        if self._pending is None or self._pending.state != detected_state:
            self._pending = _PendingState(state=detected_state, count=1, last_seen_ms=timestamp_ms)
        else:
            # 用“本次命中”与“上一次命中”的间隔判定超时，而不是与本连续
            # 序列第一次命中的间隔——避免 confirm_frames 较大的状态仅因
            # 序列总时长较长（但相邻帧间隔始终正常）而被误判为超时中断。
            elapsed = timestamp_ms - self._pending.last_seen_ms
            if elapsed > self._timeout_ms(detected_state):
                # 相邻命中间隔过长，不算“连续”，重新计数。
                self._pending = _PendingState(state=detected_state, count=1, last_seen_ms=timestamp_ms)
            else:
                self._pending.count += 1
                self._pending.last_seen_ms = timestamp_ms  # 更新为最近一次命中时间戳

        if self._pending.count >= self._required_frames(detected_state):
            self._confirmed_state = detected_state
            self._pending = None

        return self._confirmed_state

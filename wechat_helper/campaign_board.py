# -*- coding: utf-8 -*-
"""主线历史关卡的画面读数：棋盘、费用红白、宝箱红点、关卡指纹。

棋盘与合作模式不同（使用者 2026-12-24 的两局录像量出来的）：底排 7 格，坐满后每召唤
5 次在上一排加开一格（同样 7 个横向位置，哪一格不固定）；没有队友那半边。英雄精灵图
是合作棋盘的 1.2 倍，所以合作那套模板不能直接比，另备一份取材
（`用户游戏截图/历史关卡/英雄模板/{英雄}_{星级}星_{序号}.png`，48x50，从录像里裁的）。

**彩色匹配**：天使与幻天使是同一副精灵图换了发色，灰度分不开，所以另加一道发色判据。
跨录像验证（一局做模板、另一局验证）门槛 0.55、领先 0.03 时一个没认错；认不出的是被
技能特效盖住的格子，读成 None——合错的代价比漏一次大。

阵容外的英雄（没有取材的）退回合作那套识别器：画面缩小 1.2 倍再比，门槛另外抬高。
**只在 `CAMPAIGN_BATTLE` / `CAMPAIGN_LIST` / `CAMPAIGN_INFO` 上调用**，别的页面给出的是错答。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import re

import cv2
import numpy as np
from PIL import Image

from wechat_helper.arena_detector import _red_vs_white
from wechat_helper.mechanism import MechanismDetector
from wechat_helper.mount_detector import WAVE_REGION, MountSkillDetector
from wechat_helper.text_recognizer import TextRecognizer
from wechat_helper.vision import Region

W, H = 598, 1116
_SAMPLES = Path(__file__).resolve().parents[1] / "用户游戏截图" / "历史关卡"
TEMPLATE_DIR = _SAMPLES / "英雄模板"
_TEMPLATE_NAME = re.compile(r"^(?P<hero>.+)_(?P<star>[1-4])星_\d+$")

#: 格子中心（参考尺度）：0~6 底排，7~13 上排。
_XS = tuple(0.21 + 0.0979 * i for i in range(7))
SLOT_CENTERS = tuple(
    (round(x * W), round(y * H)) for y in (0.790, 0.736) for x in _XS
)

#: 模板相对格心的范围与滑动余量。往上多取一截：3 星是品字形，靠上面那一个与 2 星分开。
_LEFT, _RIGHT, _UP, _DOWN = 24, 24, 32, 18
_PAD = 7
MATCH_MIN = 0.55
MATCH_LEAD = 0.04
#: 半尺寸粗筛后留几张做全尺寸比对。
_COARSE_KEEP = 12

#: 空台座的匹配门槛（取材是开局那一帧）。底排一直开着，中间几格光照不同，真空格能低到 0.57~0.67。
EMPTY_MIN = 0.60
#: 上排没开出来的地板被特效扫过能到 0.45~0.65，真空台座实拍 ≥0.76。门槛与底排一样时，
#: 格子满了仍读出「有空格」，程序就一直点召唤。
UPPER_EMPTY_MIN = 0.72

#: 退回合作识别器时的缩放与身份门槛。空格子曾被误认成阵容外英雄（0.47~0.54）。
_ZOOM = 1.2
FALLBACK_MIN = 0.60

#: 强化、召唤的费用（红 = 买不起）。
_UPGRADE_COST_BOX = (160, 1078, 212, 1102)
_SUMMON_COST_BOX = (418, 1078, 482, 1102)

#: 三个宝箱的中心：列表第一行、关卡详情。右上角有红点 = 能领。
LIST_CHESTS = ((251, 360), (368, 360), (487, 360))
INFO_CHESTS = ((145, 701), (301, 701), (455, 701))
_RED_DOT_MIN = 35
#: 详情页宝箱的最右落点。浮着的「合作邀请」挂件左沿在 x≈456，正好压住最右那个宝箱的
#: 中心（455），照中心点会点进邀请弹框；宝箱左半边照样能领。
_INFO_CHEST_MAX_X = 436

#: 列表页底部「上一个未完美通关关卡：第 N 关」，那几个黄字一直都在，拿来认「还是不是同一关」。
_LEVEL_BOX = (310, 935, 412, 972)

#: 首页关卡名左边那三条横线：取材框与搜索带。
_ENTRY_ICON = (162, 288, 194, 320)
_ENTRY_SEARCH = (60, 265, 300, 345)
ENTRY_MIN = 0.70

Slot = tuple[str, "int | None"] | None

#: 主线战斗页上的两颗机关图标（定格时钟、爆燃改装）与宠物（坐骑技能）图标。
_CLOCK_CENTER = (49, 693)
_FIRE_CENTER = (49, 781)
_PET_REGION = Region(503 / W, 730 / H, 91 / W, 100 / H)

#: 怪物离城墙多远：从英雄站位上沿往上按地面格子切块，只看中间 5 列（两边是布景石头），
#: 一块里深色描边像素过多就算有怪。自己技能的光效是亮的，不会算进去。
_CELL = 59
_WALL_Y = 790
_CELL_XS = range(152, 447 - _CELL + 1, _CELL)
_DARK_OF_FLOOR = 0.55
_CELL_DARK_MIN = 0.07


@dataclass(frozen=True)
class CampaignBattle:
    slots: tuple[Slot, ...]
    #: 每格 "occupied" / "empty" / "unknown"。上排没开出来的格子算 "unknown"。
    states: tuple[str, ...]
    slot_points: tuple[tuple[int, int], ...]
    can_afford_summon: bool
    can_afford_upgrade: bool
    #: 当前第几波；读不出为 None。
    wave: int | None = None
    #: 离城墙 4 格／8 格以内有怪的地块数。
    monsters4: int = 0
    monsters8: int = 0
    #: 能点的机关技能与宠物；没有（或在冷却）为 None。
    clock_point: tuple[int, int] | None = None
    fire_point: tuple[int, int] | None = None
    pet_name: str | None = None
    pet_point: tuple[int, int] | None = None
    #: 点了英雄之后头顶那颗「变身术」；面板盖着时页面仍可能认成战斗页，所以这里也找。
    transform_point: tuple[int, int] | None = None
    #: 同一帧的详情面板读数（按钮与立绘），核对变身对象用。
    transform_panel: "HeroDetailSnapshot | None" = None

    @property
    def hero_count(self) -> int:
        return sum(s == "occupied" for s in self.states)

    @property
    def has_empty(self) -> bool:
        return "empty" in self.states


@dataclass(frozen=True)
class CampaignPage:
    """选关列表／关卡详情的读数。"""

    chest_points: tuple[tuple[int, int], ...] = ()
    #: 列表页那一行「第 N 关」的二值图；别的页面为 None。
    level_mark: bytes | None = None
    #: 首页那三条横线的中心；没找到为 None（退回登记坐标）。
    entry_point: tuple[int, int] | None = None
    #: 首页顶栏的体力（「750/80」左边那个数）；读不出为 None。
    stamina: int | None = None
    #: 主线结算页上两颗按钮的中心；找不到为 None（双倍次数用完时那颗会消失）。
    back_point: tuple[int, int] | None = None
    #: 关卡详情上「挑战」的中心；找不到为 None（退回登记坐标）。
    challenge_point: tuple[int, int] | None = None
    double_point: tuple[int, int] | None = None


def _ref_rgb(frame: Image.Image) -> np.ndarray:
    frame = frame.convert("RGB")
    if frame.size != (W, H):
        frame = frame.resize((W, H), Image.LANCZOS)
    return np.asarray(frame)


def _half(image: np.ndarray) -> np.ndarray:
    return cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


def monster_cells(rgb: np.ndarray) -> tuple[int, int]:
    """(4 格内, 8 格内) 有怪的地块数。"""
    value = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)[..., 2]
    dark = value < _DARK_OF_FLOOR * np.median(value[260:780, 120:480])
    rows = [
        sum(dark[_WALL_Y - _CELL * (k + 1):_WALL_Y - _CELL * k, x:x + _CELL].mean() > _CELL_DARK_MIN
            for x in _CELL_XS)
        for k in range(8)
    ]
    return int(sum(rows[:4])), int(sum(rows))


def _is_gold_hair(rgb: np.ndarray) -> bool:
    """金发（天使）还是粉发（幻天使）。"""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    gold = ((h >= 16) & (h <= 30) & (s > 70) & (v > 150)).mean()
    pink = (((h >= 165) | (h <= 8)) & (s > 40) & (s < 150) & (v > 150)).mean()
    return bool(gold >= pink)


def _pedestal(rgb: np.ndarray, cx: int, cy: int, pad: int = 0) -> np.ndarray:
    patch = rgb[cy - 20 - pad:cy + 22 + pad, cx - 28 - pad:cx + 28 + pad]
    return cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)


def _red_dot(rgb: np.ndarray, cx: int, cy: int) -> bool:
    # 只看箱子右上角：红点在中心右 14~27、上 9~21；往下框会把红色箱体本身算进来。
    a = rgb[cy - 28:cy - 4, cx + 4:cx + 36].astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return int(((r > 195) & (g < 75) & (b < 85) & (abs(g - b) < 25)).sum()) >= _RED_DOT_MIN


#: 首页顶栏鸡腿右边那一段（参考尺度 598×1116）。合作那几页的体力在别处。
_HOME_STAMINA = Region(505 / W, 141 / H, 87 / W, 24 / H)


#: 主线结算页底部按钮上的字（取自 `主线失败_472.png`）与搜索带。按钮位置随版式挪，所以现找。
_BACK_TEXT = (396, 1012, 456, 1044)
_DOUBLE_TEXT = (136, 1010, 250, 1042)
_BUTTON_BAND = (20, 960, 578, 1085)
_BUTTON_MIN = 0.75

#: 关卡详情上「挑战」两个字（取自 `关卡详情_355.png`）。带关卡词缀的弹窗高一截，
#: 「挑战」和三个宝箱一起下移（实测 70 像素），所以现找。
_CHALLENGE_TEXT = (266, 799, 332, 833)
_CHALLENGE_BAND = (200, 770, 400, 960)


class CampaignDetector:
    def __init__(self, templates, *, empty, entry=None, hero_detector=None, star_detector=None,
                 digits=None, buttons=None, mechanism=None, pets=None, challenge=None) -> None:
        self._challenge = challenge
        self._mechanism = mechanism
        self._pets = pets
        self._digits = digits
        #: (「返回」字样, 「双倍奖励」字样) 灰度模板。
        self._buttons = buttons
        #: [(英雄, 星级, 彩色模板, 半尺寸模板)]，左右镜像各一份。
        self._templates = []
        for hero, star, image in templates:
            for variant in (image, image[:, ::-1].copy()):
                self._templates.append((hero, star, variant, _half(variant)))
        self._known = frozenset(t[0] for t in self._templates)
        #: 空台座几张取材（中间与两头的光照不同）。
        self._empty = tuple(empty)
        self._entry = entry
        self._heroes = hero_detector
        self._stars = star_detector

    @classmethod
    def build(cls, *, hero_detector=None, star_detector=None,
              template_dir: Path = TEMPLATE_DIR) -> "CampaignDetector":
        templates = []
        for path in sorted(template_dir.glob("*.png")):
            match = _TEMPLATE_NAME.match(path.stem)
            if match is None:
                raise ValueError(f"历史关卡英雄模板的文件名不对：{path.name}")
            with Image.open(path) as image:
                rgb = np.asarray(image.convert("RGB"))
            if rgb.shape != (_UP + _DOWN, _LEFT + _RIGHT, 3):
                raise ValueError(f"历史关卡英雄模板的尺寸不对：{path.name} {rgb.shape}")
            templates.append((match["hero"], int(match["star"]), rgb))
        if not templates:
            raise FileNotFoundError(f"没有历史关卡英雄模板：{template_dir}")
        with Image.open(_SAMPLES / "战斗_355_开局.png") as image:
            opening = _ref_rgb(image)
        with Image.open(_SAMPLES / "首页_三条横线入口.png") as image:
            x0, y0, x1, y1 = _ENTRY_ICON
            entry = cv2.cvtColor(_ref_rgb(image)[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
        with Image.open(_SAMPLES / "主线失败_472.png") as image:
            result = cv2.cvtColor(_ref_rgb(image), cv2.COLOR_RGB2GRAY)
        buttons = tuple(result[y0:y1, x0:x1].copy() for x0, y0, x1, y1 in (_BACK_TEXT, _DOUBLE_TEXT))
        empty = tuple(_pedestal(opening, *SLOT_CENTERS[i]) for i in (0, 1, 6))
        digits = TextRecognizer.build()
        with Image.open(_SAMPLES / "主线战斗_472_第6波压城.png") as image:
            digits.learn_wave_digit(image.convert("RGB"), WAVE_REGION, "6")
        with Image.open(_SAMPLES / "关卡详情_355.png") as image:
            x0, y0, x1, y1 = _CHALLENGE_TEXT
            challenge = cv2.cvtColor(_ref_rgb(image)[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
        return cls(templates, challenge=challenge, empty=empty, entry=entry, hero_detector=hero_detector,
                   star_detector=star_detector, digits=digits,
                   buttons=buttons,
                   mechanism=MechanismDetector(clock_center=_CLOCK_CENTER, fire_center=_FIRE_CENTER),
                   pets=MountSkillDetector.build(region=_PET_REGION))

    def coverage(self) -> dict[str, tuple[int, ...]]:
        """每个英雄有哪几个星级的取材，供 `--check` 列出来。"""
        stars = defaultdict(set)
        for hero, star, *_ in self._templates:
            stars[hero].add(star)
        return {hero: tuple(sorted(v)) for hero, v in stars.items()}

    # ------------------------------------------------------------ 战斗页

    def battle(self, frame: Image.Image) -> CampaignBattle:
        rgb = _ref_rgb(frame)
        shrunk = None
        slots: list[Slot] = []
        states: list[str] = []
        for index, (cx, cy) in enumerate(SLOT_CENTERS):
            if self._is_empty(rgb, cx, cy, EMPTY_MIN if index < 7 else UPPER_EMPTY_MIN):
                slots.append(None)
                states.append("empty")
                continue
            found = self._match(rgb, cx, cy)
            if found is None and self._heroes is not None:
                if shrunk is None:
                    shrunk = self._shrink(rgb)
                found = self._fallback(shrunk, cx, cy)
            slots.append(found)
            states.append("occupied" if found is not None else "unknown")
        image = Image.fromarray(rgb)
        return CampaignBattle(
            slots=tuple(slots),
            states=tuple(states),
            slot_points=SLOT_CENTERS,
            can_afford_summon=_red_vs_white(np.asarray(image.crop(_SUMMON_COST_BOX))) is True,
            can_afford_upgrade=_red_vs_white(np.asarray(image.crop(_UPGRADE_COST_BOX))) is True,
            **self._skill_fields(rgb, image),
        )

    def _skill_fields(self, rgb: np.ndarray, image: Image.Image) -> dict:
        near4, near8 = monster_cells(rgb)
        fields: dict = {"monsters4": near4, "monsters8": near8}
        if self._digits is not None:
            fields["wave"] = self._digits.read_wave(image, WAVE_REGION)
        if self._mechanism is not None:
            reading = self._mechanism.read(image)
            fields["clock_point"] = reading.clock_point
            fields["fire_point"] = reading.fire_point if reading.fire_ready else None
        pet = self._pets.detect(image) if self._pets is not None else None
        if pet is not None:
            fields["pet_name"], fields["pet_point"] = pet.skill, pet.point
        return fields

    def _is_empty(self, rgb: np.ndarray, cx: int, cy: int, threshold: float) -> bool:
        """露着台座就是空格。没开出来的上排格子是地板，没有台座，不算空。"""
        window = _pedestal(rgb, cx, cy, 5)
        return any(
            float(cv2.matchTemplate(window, t, cv2.TM_CCOEFF_NORMED).max()) >= threshold
            for t in self._empty
        )

    def _match(self, rgb: np.ndarray, cx: int, cy: int) -> Slot:
        window = rgb[cy - _UP - _PAD:cy + _DOWN + _PAD, cx - _LEFT - _PAD:cx + _RIGHT + _PAD]
        gold = _is_gold_hair(rgb[cy - 20:cy + _DOWN, cx - _LEFT:cx + _RIGHT])
        excluded = "幻天使" if gold else "天使"
        small = _half(window)
        coarse = sorted(
            (
                (float(cv2.matchTemplate(small, t[3], cv2.TM_CCOEFF_NORMED).max()), i)
                for i, t in enumerate(self._templates)
                if t[0] != excluded
            ),
            reverse=True,
        )
        best: dict[tuple[str, int], float] = {}
        for _, i in coarse[:_COARSE_KEEP]:
            hero, star, template, _small = self._templates[i]
            score = float(cv2.matchTemplate(window, template, cv2.TM_CCOEFF_NORMED).max())
            best[(hero, star)] = max(best.get((hero, star), -1.0), score)
        ranked = sorted(best.items(), key=lambda kv: -kv[1])
        (hero, star), top = ranked[0]
        if top < MATCH_MIN:
            return None
        if len(ranked) > 1 and top - ranked[1][1] < MATCH_LEAD:
            # 两名打平：同一个英雄只是分不清几星，英雄本身还是认得的。
            return (hero, None) if ranked[1][0][0] == hero else None
        return hero, star

    @staticmethod
    def _shrink(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """缩到合作棋盘的精灵图大小，贴回参考画布左上角，供合作那套识别器用。"""
        small = Image.fromarray(rgb).resize((round(W / _ZOOM), round(H / _ZOOM)), Image.LANCZOS)
        canvas = Image.new("RGB", (W, H))
        canvas.paste(small, (0, 0))
        return np.asarray(canvas.convert("L")), np.asarray(canvas)

    def _fallback(self, shrunk, cx: int, cy: int) -> Slot:
        gray, rgb = shrunk
        region = Region(cx / W / _ZOOM - 0.039, cy / H / _ZOOM - 0.021, 0.078, 0.042)
        found = self._heroes._identify_gray(gray, region, rgb)
        if found is None or found.score < FALLBACK_MIN or found.hero in self._known:
            return None
        star = None
        if self._stars is not None:
            hits = [
                hit for dy in range(-6, 7, 3)
                if (hit := self._stars._detect_gray(gray, region, found.hero, (0, dy))) is not None
            ]
            if hits:
                star = max(hits, key=lambda h: h.score).star
        return found.hero, star

    # ------------------------------------------------------- 列表与详情

    def page(self, frame: Image.Image, state: str) -> CampaignPage:
        rgb = _ref_rgb(frame)
        chests = {"CAMPAIGN_LIST": LIST_CHESTS, "CAMPAIGN_INFO": INFO_CHESTS}.get(state, ())
        challenge = self._find_challenge(rgb) if state == "CAMPAIGN_INFO" else None
        if challenge is not None:
            shift = challenge[1] - (_CHALLENGE_TEXT[1] + _CHALLENGE_TEXT[3]) // 2
            chests = tuple((x, y + shift) for x, y in chests)
        points = tuple(p for p in chests if _red_dot(rgb, *p))
        if state == "CAMPAIGN_INFO":
            points = tuple((min(x, _INFO_CHEST_MAX_X), y) for x, y in points)
        if state in ("MAIN_VICTORY", "MAIN_DEFEAT"):
            back, double = self._find_buttons(rgb)
            return CampaignPage(back_point=back, double_point=double)
        mark = None
        if state == "CAMPAIGN_LIST":
            x0, y0, x1, y1 = _LEVEL_BOX
            gray = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
            mark = gray.tobytes()
        return CampaignPage(
            chest_points=points, level_mark=mark, challenge_point=challenge,
            entry_point=self._find_entry(rgb) if state == "HOME" else None,
            stamina=self._home_stamina(rgb) if state == "HOME" else None,
        )

    def _find_challenge(self, rgb: np.ndarray) -> tuple[int, int] | None:
        if self._challenge is None:
            return None
        x0, y0, x1, y1 = _CHALLENGE_BAND
        band = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
        _, score, _, (x, y) = cv2.minMaxLoc(
            cv2.matchTemplate(band, self._challenge, cv2.TM_CCOEFF_NORMED))
        if score < _BUTTON_MIN:
            return None
        h, w = self._challenge.shape
        return (x0 + x + w // 2, y0 + y + h // 2)

    def _find_buttons(self, rgb: np.ndarray) -> list:
        if self._buttons is None:
            return [None, None]
        x0, y0, x1, y1 = _BUTTON_BAND
        band = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
        points = []
        for template in self._buttons:
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(band, template, cv2.TM_CCOEFF_NORMED))
            h, w = template.shape
            points.append((x0 + x + w // 2, y0 + y + h // 2) if score >= _BUTTON_MIN else None)
        return points

    def _home_stamina(self, rgb: np.ndarray) -> int | None:
        if self._digits is None:
            return None
        return self._digits.read_before_slash(Image.fromarray(rgb), _HOME_STAMINA)

    def _find_entry(self, rgb: np.ndarray) -> tuple[int, int] | None:
        """首页那三条横线。它贴在关卡名左边，名字长短一变就跟着左右移，所以现找。"""
        if self._entry is None:
            return None
        x0, y0, x1, y1 = _ENTRY_SEARCH
        gray = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY)
        _, score, _, (x, y) = cv2.minMaxLoc(
            cv2.matchTemplate(gray, self._entry, cv2.TM_CCOEFF_NORMED))
        if score < ENTRY_MIN:
            return None
        h, w = self._entry.shape
        return (x0 + x + w // 2, y0 + y + h // 2)


#: 二值差异超过这么多像素就是另一关。实测同一关 0、不同关 ≥66。
SAME_LEVEL_MAX_DIFF = 15


def same_level(a: bytes | None, b: bytes | None) -> bool:
    """两张「第 N 关」是不是同一关。读不到就当同一关——宁可早停，不多烧体力。"""
    if a is None or b is None:
        return True
    x0, y0, x1, y1 = _LEVEL_BOX
    x = np.frombuffer(a, np.uint8).reshape(y1 - y0, x1 - x0).astype(np.int16)
    y = np.frombuffer(b, np.uint8).reshape(y1 - y0, x1 - x0).astype(np.int16)
    return int((abs(x - y) > 60).sum()) < SAME_LEVEL_MAX_DIFF

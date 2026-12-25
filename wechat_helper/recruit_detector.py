# -*- coding: utf-8 -*-
"""招募频道视觉检测：把一帧画面变成 `RecruitSnapshot`。

「视觉层 → 策略层」之间的适配器，只回答「画面上有什么」，不回答「该点哪个」
——后者在 `wechat_helper.policy.member_policy` 与 `team_workflow` 里，纯逻辑、
可无图测试。

三件事：

- **有没有「选择难度」控件**。关卡打得少的账号页面上根本没有它，这不是识别
  失败，因此单独成一项而不是「难度区域认没认出来」的副产品；
- **最底部那个「加入」按钮在哪**。x 是固定的（六张采集全在 0.611），y 不是：
  列表可以停在任意滚动位置，实测 0.584~0.793。因此在一段**比一个卡片间距更高**
  的区间里搜——高度大于间距，就保证区间里一定有一个完整按钮——再取最靠下的；
- **难度弹框里当前可见的 5 行**：层名与勾选状态。

难度层的识别方式值得说明，因为直觉的做法是错的。**整条标签当模板行不通**：
「合作模式-彩虹1层」与「合作模式-彩虹3层」九个字有八个一样，归一化互相关被共通
部分主导，实测 1.000 vs 0.997——区分度 0.003，等于抛硬币。收窄到「合作模式-」
之后那一截也只到 0.05。管用的是把**变化的部分单独拆出来**分两步：

1. 先判形态：这一行是「彩虹N层」还是「第N层」。两组字形完全不同，余量 0.41 以上；
2. 再按形态去对应位置读数字——两种形态数字的 x 位置不同（「彩虹」比「第」宽）。
   彩虹数字余量 0.33 以上，第N层数字 0.24 以上。

勾选状态**看颜色不看模板**：勾上时复选框是绿底白勾，未勾是暗色空框。实测绿色
像素占比 0.181~0.187（已勾）对 **0.000**（未勾），完全分离，比任何模板都干净。

所有屏幕区域取自 `config/regions.json`；行内各个小框是**相对于行本身**的偏移
（不是屏幕坐标），因此作为模块常量给出，并在注释里写明量取来源。字模一律在
运行时从 `用户游戏截图/` 裁剪，不在代码里嵌图片——与页面锚点同一套做法。
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.member_policy import DifficultyRow, JoinCandidate, RecruitSnapshot
from wechat_helper.team_blacklist import name_crop
from wechat_helper.config import load_regions_config
from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCREENSHOT_ROOT = _PROJECT_ROOT / "用户游戏截图"

#: 难度弹框一屏显示几行。
VISIBLE_ROW_COUNT = 5

#: 「加入」按钮的匹配阈值。实测真实按钮 0.92~0.98，非招募页面一个都匹配不上。
JOIN_MATCH_THRESHOLD = 0.70
#: 一屏最多找几个「加入」——搜索区间只有一个多卡片间距高，正常 1~2 个。
#: 封顶是防止阈值配歪时返回上万个框（这是个常驻程序）。
JOIN_MATCH_LIMIT = 6
#: 招募列表最上沿（占帧高比例），队伍黑名单找候选时用。
JOIN_LIST_TOP = 0.20

#: 「选择难度」控件在不在的阈值。实测有控件 0.948~1.000，无控件账号 0.209。
PICKER_MATCH_THRESHOLD = 0.60

#: 「合作模式 / 保卫宠物」切换条：亮着的那一半是金黄底（RGB 约 221,196,106），
#: 另一半是灰底。判「亮」看黄色像素占比。
#:
#: 新版截图上亮的一半 0.883、灰的一半 0.000；旧版界面那块地方原先是米色的
#: 「选择难度」控件，两半都 ≤ 0.027（饱和度不够，进不了掩码）。门槛取在空隙
#: 中间偏低一侧——一半过线、另一半没过线才下结论，两半都过或都不过一律报
#: 「没有这条切换」。
COOP_TAB_YELLOW_RATIO = 0.40
_YELLOW_HUE = (15, 30)  # OpenCV 的 H 是 0~179
_YELLOW_MIN_SAT = 90
_YELLOW_MIN_VALUE = 150
#: 行形态（彩虹/第）的阈值。实测正例 0.849~1.000，另一形态 0.360~0.437。
FORM_MATCH_THRESHOLD = 0.60
#: 数字字模的阈值。实测正例恒为 1.000（含跨采集），次高 0.762。
#: 取 0.80 卡在两者之间——认不出宁可留空，绝不凑一个最接近的：凑出来的后果是
#: 勾上一个没配置过的难度，而日志里看起来一切正常。
DIGIT_MATCH_THRESHOLD = 0.80
#: **两位数的层名要更高的分才算数**（2026-10-09）。两位数的行只靠宽框一次比对、没有
#: 领先幅度那道闸，而相邻层名的第二位数字长得像（6↔0、7↔2、8↔3）：手机截图里还没有
#: 字模的彩虹16层被读成彩虹10层 **0.830**、彩虹17层被读成彩虹12层 **0.808**，都越过了
#: 0.80——也就是**游戏再加层、清单补了而字模没补时，那一层会被读成别的层**，而读出一个确定
#: 的错层名比读不出危险得多。真正的两位数正例（含手机截图缩放后的跨来源比对）是
#: 0.967~1.000，取 0.90 卡在 0.83 与 0.967 之间。
TWO_DIGIT_MATCH_THRESHOLD = 0.90
#: 一位数细分时，最高分要领先次高分多少才算数。
#:
#: 宽框下一位数之间的领先只有 0.002~0.03（「层」字共通内容主导），行位一偏就
#: 翻——而翻掉的表现是**读出一个确定的错层名**，比读不出来危险得多：实机上
#: 第9层被读成第3层，于是目标同时出现在视野两侧，滚动方向算不出来，这一页
#: 再也出不去。窄框下实测领先 0.23~0.30，取 0.10 卡在中间。
DIGIT_MATCH_MIN_MARGIN = 0.10
#: 复选框判定为「已勾选」的绿色像素占比。实测已勾 0.181~0.187、未勾 0.000。
TICKED_GREEN_RATIO = 0.05

#: 行内各小框的位置，表示为**相对于行框自身**的比例 `(x, y, 宽, 高)`。
#:
#: 量取来源（参考截图 561×1040，行框 x 200~460、y 605~660，行高 55 像素）：
#: 「合作模式-」占 x 219~297；彩虹形的「彩虹」在 301~339、数字 341~351、「层」
#: 354~371；第形的「第」在 301~319、数字 322~344、「层」346~364；复选框 407~433。
_FORM_BOX = (0.381, 0.164, 0.085, 0.473)
#: 彩虹层的数字框。**宽到装得下两位数**——游戏里有彩虹1~13层，而原先这个框只有
#: 一位数宽，彩虹10~13 层全被裁成「1」：四层互相分不开，还与彩虹1层撞车。认错难度
#: 层的后果是勾上一个没配置过的层，而日志里一切正常。
#: 加宽之后单位数裁到「1层」、两位数裁到「10」，两类内容天然不同，照样分得开。
_RAINBOW_DIGIT_BOX = (0.535, 0.164, 0.108, 0.473)
_PLAIN_DIGIT_BOX = (0.462, 0.164, 0.100, 0.473)
_CHECKBOX_BOX = (0.796, 0.182, 0.100, 0.509)

#: 一位数专用的**窄**数字框：宽度只取上面那个框的一半，恰好裁到数字本身。
#:
#: 上面那个框宽到装得下两位数，于是一位数的行里它**同时裁进了「层」字的左半**
#: ——而每一行的「层」完全一样，归一化互相关被这块共通内容主导：实测第7层被判成
#: 第1层 0.811，五个候选全挤在 0.73~0.84、彼此差 0.002~0.03。两位数的行没这个
#: 问题（框里是两个数字），所以第10/11层一直好好的，掩盖了这件事。
#:
#: 收窄到只裁数字之后，同一帧上这三行是 0.967~0.984、领先次高 0.23~0.30。
#: 0.50~0.60 三档实测结果完全相同，取中间的 0.55 留出余量。
#:
#: **不能拿窄框去统一比所有层**：两位数的行里窄框只裁到第一位，「10」会裁出
#: 一个「1」，第1层的字模就会高分命中。所以先用宽框判「一位数还是两位数」
#: （这一步它做得很好：第10层 0.977 对一位数候选的 0.637），再在一位数组内
#: 用窄框细分。
_NARROW_DIGIT_FRACTION = 0.55


def _narrow(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """把数字框收窄到只裁得下一位数（左对齐，数字本来就是从左边排起的）。"""
    x, y, width, height = box
    return (x, y, width * _NARROW_DIGIT_FRACTION, height)


def _is_single_digit(layer: str | None) -> bool:
    """层名里的数字是不是一位数（`第7层` 是、`第10层` 不是）。"""
    if layer is None:
        return False
    digits = "".join(char for char in layer if char.isdigit())
    return len(digits) == 1

#: 行内匹配的搜索余量（相对整幅画面）。
#:
#: 原先是 0.008（约 8 像素）。实测一张滚到底的截图里整个弹框比登记位置**低了
#: 10 像素**——多半是滚动到底时的回弹，截图正好拍在动画中间。8 像素差一点点，
#: 表现是那一屏五行全部读不出来（`_row_form` 认不出就整屏返回空）。
#:
#: 放宽到 0.018（约 19 像素）仍远小于半个行距（行距约 55 像素，半行 27），
#: 不会咬到相邻行的字——**上限来自行距而不是拍脑袋**。
ROW_SEARCH_PADDING = 0.018

#: 行形态（量偏移用）的搜索余量：**取半个行距**（行距 0.053，半行 0.026）。列表停在半行
#: 位置时偏移可达 22~29 像素（实机 2026-12-20 18:04：偏 −22~−24，0.018 够不着，整屏一行都
#: 读不出，拖了几十下）；半个行距以内每个偏移都有且只有一行能落进窗口，不会咬到邻行。
#: 对齐之后层名、勾选再按原来的 0.018 读。
FORM_SEARCH_PADDING = 0.026

#: 字模取材：(参考截图相对 `用户游戏截图/` 的路径, 行号, 该行显示的层名)。
#:
#: **游戏里一共 25 层**：第1~12层 + 彩虹1~13层。此前只取了 8 层，其余 17 层的表现
#: 是「配了也永远勾不上，而且不报错」——正是本项目一直在防的那类静默失效。
#:
#: 六张 `难度关卡选择/` 截图是把弹框滚一遍拍下来的，相邻两张**刻意重叠一行**：
#: 重叠行成了跨截图的独立验证集（字模取自 A 图，却要在 B 图上也认得出），
#: `tests/test_recruit_detector.py` 逐屏断言五行全对。
_LAYER_SAMPLES = (
    # 第1~9层：来自滚动到顶端与中段的两屏。
    ("难度关卡选择/ScreenShot_2026-08-04_181705_464.png", 0, "第1层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181705_464.png", 1, "第2层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181705_464.png", 2, "第3层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181705_464.png", 3, "第4层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181705_464.png", 4, "第5层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181725_863.png", 1, "第6层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181725_863.png", 2, "第7层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181725_863.png", 3, "第8层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181725_863.png", 4, "第9层"),
    # 第10~12层与彩虹1~5层沿用最早那两张取材：它们已经被实机验证过很久，
    # 换掉没有好处，而留着又多了一组「老字模认新截图」的交叉验证。
    ("组队当队员/招募频道_选择难度_勾选上已经配置的难度层数.png", 0, "第10层"),
    ("组队当队员/招募频道_选择难度_勾选上已经配置的难度层数.png", 1, "第11层"),
    ("组队当队员/招募频道_选择难度_勾选上已经配置的难度层数.png", 2, "第12层"),
    ("组队当队员/初始进入的难度选择.png", 0, "彩虹1层"),
    ("组队当队员/初始进入的难度选择.png", 1, "彩虹2层"),
    ("组队当队员/初始进入的难度选择.png", 2, "彩虹3层"),
    ("组队当队员/初始进入的难度选择.png", 3, "彩虹4层"),
    ("组队当队员/初始进入的难度选择.png", 4, "彩虹5层"),
    # 彩虹6~13层：弹框最下面那两屏。10 层往后是两位数，见 _RAINBOW_DIGIT_BOX。
    ("难度关卡选择/ScreenShot_2026-08-04_181805_899.png", 1, "彩虹6层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181805_899.png", 2, "彩虹7层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181805_899.png", 3, "彩虹8层"),
    # 彩虹9层**刻意不取 181805 那一屏**：实测那张整个弹框比登记位置低了 10 像素
    # （滚到底的回弹，截图拍在动画中间），照它裁出的字模是歪的，会把别处的彩虹9
    # 认成彩虹8。改从对齐的 181818 第 0 行取，181805 那一行留作交叉验证。
    ("难度关卡选择/ScreenShot_2026-08-04_181818_826.png", 0, "彩虹9层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181818_826.png", 1, "彩虹10层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181818_826.png", 2, "彩虹11层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181818_826.png", 3, "彩虹12层"),
    ("难度关卡选择/ScreenShot_2026-08-04_181818_826.png", 4, "彩虹13层"),
    # 彩虹14~17层（2026-10-09）：取自一张**手机截图**（1080×2376，宽高比 0.455，不是客户端
    # 的 0.536，整帧拉伸会把字压扁）。做法与「闪电巨剑」那次一样：按弹框自己的几何
    # 等比缩（行距 104.5→59.04 像素，系数 0.5647），把弹框摆到参考尺度里首行的登记位置，
    # 存成 `手机截图_彩虹13~17层_已按弹框缩放.png`。**交叉验证**：那一屏的第 0 行
    # 彩虹13层用的是客户端截图里的老字模，照样读得出（`tests/test_recruit_detector`）。
    # 彩虹14~17 只有这一张，没有留出集。
    ("难度关卡选择/手机截图_彩虹13~17层_已按弹框缩放.png", 1, "彩虹14层"),
    ("难度关卡选择/手机截图_彩虹13~17层_已按弹框缩放.png", 2, "彩虹15层"),
    ("难度关卡选择/手机截图_彩虹13~17层_已按弹框缩放.png", 3, "彩虹16层"),
    ("难度关卡选择/手机截图_彩虹13~17层_已按弹框缩放.png", 4, "彩虹17层"),
    # 彩虹18、19层（2026-10-09）：取自一张**真正的 9:16 应用窗口截图**（裁壳补边后的
    # 598×1116，几何与实机一致，不需要任何缩放）。同一屏的 15、16、17 行没参与取材——它们的
    # 字模来自上面那张手机截图，在这里读得对，是手机缩放取材的**跨来源留出验证**。
    # 彩虹18、19 只有这一张，没有留出集。
    ("难度关卡选择/应用窗口_彩虹15~19层.png", 3, "彩虹18层"),
    ("难度关卡选择/应用窗口_彩虹15~19层.png", 4, "彩虹19层"),
    # 彩虹20~22层（2026-12-12）：取自一张小程序窗口截图（611×1143，缩到参考尺度）。
    # 同一屏第 0、1 行彩虹18、19 用的是 9:16 截图的字模，读得对，是**跨来源留出验证**；
    # 20~22 只有这一张，没有留出集。
    ("难度关卡选择/小程序_彩虹18~22层.png", 2, "彩虹20层"),
    ("难度关卡选择/小程序_彩虹18~22层.png", 3, "彩虹21层"),
    ("难度关卡选择/小程序_彩虹18~22层.png", 4, "彩虹22层"),
)

#: 同一层的**第二份取材**（不同窗口来源）：只参与比分、不增加可认的层名。
#: 彩虹18、19（2026-12-20）：9:16 截图上的字模在小程序窗口（650x1216）里只有 0.879／0.883，
#: 够不上两位数 0.90 的门槛，实机 18、19 层读不出（勾满了也判「还差」）。补这张小程序实机
#: 帧后同屏 15、16、17 行（别的取材）是留出验证（0.907~0.96）；新取材自己的行当然是自比。
_EXTRA_LAYER_SAMPLES = (
    ("难度关卡选择/小程序_彩虹15~19层_1220.png", 3, "彩虹18层"),
    ("难度关卡选择/小程序_彩虹15~19层_1220.png", 4, "彩虹19层"),
)


def _extra_name(layer: str, k: int) -> str:
    return f"{layer}~额外{k}"


#: 有字模、因而**真的能认出来**的层名。由 `_LAYER_SAMPLES` 派生，不另抄一份。
#:
#: 配置界面用它把没有字模的层置灰、`--check` 用它报警告。之所以从取材表派生而
#: 不是在别处写一份：抄一份就会有它与取材不一致的那天，而不一致的表现恰好是
#: 「界面说能勾、实机永远勾不上」——正是本常量要防的那个症状。取材增删时它自动
#: 跟着变，`tests/test_difficulty_catalog.py` 另有一条固定清单盯着这个变化。
RECOGNIZABLE_LAYERS: tuple[str, ...] = tuple(
    layer for _filename, _index, layer in _LAYER_SAMPLES
)

#: 「加入」按钮与「选择难度」控件的字模取材。
_JOIN_SAMPLE = ("组队当队员/聊天窗_招募频道.png", (0.517, 0.358, 0.19, 0.037))
_PICKER_SAMPLE = ("组队当队员/聊天窗_招募频道.png", "选择难度控件")

_MEMBER_SHOTS = "组队当队员/"


def _sub_box(row: Region, box: tuple[float, float, float, float]) -> Region:
    """把「相对于行框」的比例框换算成屏幕相对坐标。"""
    x, y, width, height = box
    return Region(
        row.x + row.width * x,
        row.y + row.height * y,
        row.width * width,
        row.height * height,
    )


class RecruitDetector:
    """招募频道的视觉检测器。"""

    def __init__(
        self,
        *,
        matcher: TemplateMatcher,
        regions: dict[str, Region],
        row_pitch: float,
        join_reference_width: int,
    ) -> None:
        self._matcher = matcher
        self._regions = regions
        self._row_pitch = row_pitch
        #: 「加入」字模取材图的宽度。`locate_all` 的模板不随画面缩放，要按
        #: 「本帧宽度 / 取材图宽度」把模板缩到本帧的尺度。
        self._join_reference_width = join_reference_width

    @classmethod
    def build(
        cls,
        *,
        regions: dict[str, Region] | None = None,
        screenshot_root: str | Path = DEFAULT_SCREENSHOT_ROOT,
    ) -> "RecruitDetector":
        """从参考截图裁出全部字模。取材失败一律直接报错，不静默降级。"""
        regions = regions if regions is not None else load_regions_config()
        root = Path(screenshot_root)
        matcher = TemplateMatcher()
        cache: dict[str, Image.Image] = {}

        def reference(name: str) -> Image.Image:
            """取材截图，**归一化到参考尺度之后**再交出去。

            没有这一步的话，字模是在取材截图的原生尺度上裁的（全部是
            561x1040），而 `AutomationRunner.tick` 每帧都会先把画面缩放到
            `REFERENCE_CLIENT_SIZE`（598x1116）再识别——6.6% 的尺度差。

            对整块文字的页面锚点这点差距无所谓（实测仍有 0.99），对一位数的
            字模却是致命的：实测「彩虹5层」在**它自己的取材截图**上被判成
            「彩虹7层」（0.880 vs 0.856）。实机表现是难度层认不出、列表一直
            往回拖也匹配不上，最后放弃筛选去抢任意层的队伍；而单测全绿，
            因为测试喂的是原生尺寸——测的是一条运行时从不走的路径。
            """
            if name not in cache:
                path = root / name
                if not path.exists():
                    raise FileNotFoundError(f"招募频道字模取材截图不存在：{path}")
                image = Image.open(path).convert("RGB")
                if image.size != REFERENCE_CLIENT_SIZE:
                    image = image.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
                cache[name] = image
            return cache[name]

        def register(key: str, image: Image.Image, region: Region) -> None:
            left, top, right, bottom = region.to_pixels(image.width, image.height)
            matcher.register(key, image.crop((left, top, right, bottom)))

        first_row = regions["难度弹框首行"]
        row_pitch = first_row.height

        join_image, join_box = _JOIN_SAMPLE
        register("加入按钮", reference(join_image), Region(*join_box))
        join_reference_width = reference(join_image).width
        picker_image, picker_region = _PICKER_SAMPLE
        register("选择难度控件", reference(picker_image), regions[picker_region])

        def nominal_row(index: int) -> Region:
            return Region(
                first_row.x, first_row.y + row_pitch * index, first_row.width, first_row.height
            )

        # **两趟**：先把两种形态的字模备齐，第二趟才裁数字——因为数字要裁在
        # **对齐后**的行上，而对齐靠的正是形态字模。取材截图自己的行位也不是
        # 正好在登记位置（实测 −3~−6 像素），照登记位置裁出来的字模天生带一点
        # 偏移，再拿去比一帧偏移方向相反的画面，误差就翻倍了。
        forms_done: set[str] = set()
        for filename, index, layer in _LAYER_SAMPLES:
            form = "彩虹" if layer.startswith("彩虹") else "第"
            if form in forms_done:
                continue
            register(f"行形态_{form}", reference(filename), _sub_box(nominal_row(index), _FORM_BOX))
            forms_done.add(form)

        probe = cls(
            matcher=matcher,
            regions=regions,
            row_pitch=row_pitch,
            join_reference_width=join_reference_width,
        )
        for filename, index, layer in _LAYER_SAMPLES:
            image = reference(filename)
            form = "彩虹" if layer.startswith("彩虹") else "第"
            row = probe._align_row(image, nominal_row(index), form)
            wide_box = _RAINBOW_DIGIT_BOX if form == "彩虹" else _PLAIN_DIGIT_BOX
            register(f"层名_{layer}", image, _sub_box(row, wide_box))
            if _is_single_digit(layer):
                register(f"层名窄_{layer}", image, _sub_box(row, _narrow(wide_box)))
        for k, (filename, index, layer) in enumerate(_EXTRA_LAYER_SAMPLES):
            image = reference(filename)
            row = probe._align_row(image, nominal_row(index), "彩虹")
            register(f"层名_{_extra_name(layer, k)}", image, _sub_box(row, _RAINBOW_DIGIT_BOX))

        return probe

    def detect(self, frame: Image.Image) -> RecruitSnapshot:
        """读出这一帧招募频道上的可操作内容。"""
        rows = self._read_rows(frame)
        # **手势不跟着行走。** 起止点是纯几何算出来的，从来不依赖读到了什么行；
        # 原先拿「行读得出」当「弹框开着」的信号，而那个信号恰恰在列表停在半行
        # 位置时失效（行距 55 像素、行内搜索余量 19，实测偏移 22 像素起五行全部
        # 读不出）——于是最需要拖的那一帧反而不给坐标，不拖列表就永远停在那儿。
        # 「弹框开着没有」改由页面状态回答：只有 `RECRUIT_DIFFICULTY_PICKER`
        # 那一支会去拖。
        scroll_from, scroll_to = self._scroll_gesture(frame)
        picker_point = self._picker_point(frame)
        join_point = self._join_point(frame)
        # 老搜索带里没有「加入」就等于没有——放宽只用来在黑名单里换一支，不改变这一点。
        join_candidates = self._join_candidates(frame) if join_point is not None else ()
        coop_tab, pet_tab = self._tab_states(frame)
        return RecruitSnapshot(
            picker_present=picker_point is not None,
            picker_point=picker_point,
            join_point=join_point,
            join_candidates=join_candidates,
            visible_layers=rows,
            scroll_from=scroll_from,
            scroll_to=scroll_to,
            coop_tab_selected=coop_tab,
            pet_tab_selected=pet_tab,
        )

    def _yellow_ratio(self, frame: Image.Image, region_name: str) -> float:
        rgb = np.asarray(frame.convert("RGB"))
        left, top, right, bottom = self._regions[region_name].to_pixels(
            rgb.shape[1], rgb.shape[0]
        )
        block = rgb[top:bottom, left:right]
        if block.size == 0:
            return 0.0
        hsv = cv2.cvtColor(np.ascontiguousarray(block), cv2.COLOR_RGB2HSV)
        hue, sat, value = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        mask = (
            (hue >= _YELLOW_HUE[0])
            & (hue <= _YELLOW_HUE[1])
            & (sat >= _YELLOW_MIN_SAT)
            & (value >= _YELLOW_MIN_VALUE)
        )
        return float(mask.mean())

    def _tab_states(self, frame: Image.Image) -> tuple[bool | None, bool | None]:
        """底部切换条：``(合作模式亮着吗, 保卫宠物亮着吗)``；认不出是 ``(None, None)``。

        游戏 2026-11 又加了第三个页签「共战蛇妖」，页签整体左移：旧的「保卫宠物」
        登记区域横跨在新的两个页签中间，**单靠两半判会把「宠物亮着」判成旧版界面**，
        合作队员就此抢进宠物队。所以只要合作以外的任何一处亮着，就不是合作模式。
        """
        def lit(name: str) -> bool:
            return self._yellow_ratio(frame, name) >= COOP_TAB_YELLOW_RATIO

        coop = lit("招募频道合作模式页签")
        pet = lit("招募频道三页签_保卫宠物")
        snake = lit("招募频道三页签_共战蛇妖")
        other = pet or snake or lit("招募频道保卫宠物页签")
        if coop == other:
            return None, None
        return coop, pet and not snake

    def _picker_point(self, frame: Image.Image) -> tuple[int, int] | None:
        """「选择难度」控件的中心；这一帧上没有就是 ``None``。

        **新旧两个位置都找，新版在前。** 游戏 2026-09 更新把它往上挪了整 60 像素
        （参考尺度），原位置现在是「合作模式 / 保卫宠物」切换条——模板在那里只有
        0.22，于是原先那一句 `picker_present` 判成 False，程序走了「账号没有难度
        控件 → 不限难度」，配了彩虹1~4层却直接连点「加入」（实机 2026-09-12 01:39）。
        同一个模板在新位置上是 0.893。

        交出的是**实测中心**而不是区域中心：引擎照它点，而不是照登记坐标点——
        登记坐标在新版上正好落在切换条的中缝，点下去可能切到保卫宠物。
        """
        for region_name in ("选择难度控件_新版", "选择难度控件"):
            detection = self._matcher.match_tolerant(
                frame,
                "选择难度控件",
                self._regions[region_name],
                threshold=PICKER_MATCH_THRESHOLD,
                padding=0.02,
            )
            if detection is not None:
                left, top, right, bottom = detection.box
                return ((left + right) // 2, (top + bottom) // 2)
        return None

    def _join_candidates(self, frame: Image.Image) -> tuple[JoinCandidate, ...]:
        """所有**完整**「加入」按钮，从下往上，各带名字指纹（队伍黑名单用）。

        搜索带向上放宽到整个列表：最底下那支被拉黑时要能点上面的。最底下那个
        （`join_point`）不受影响——放宽只多出上方的候选。
        """
        base = self._regions["加入按钮搜索带"]
        top = min(base.y, JOIN_LIST_TOP)
        band = Region(base.x, top, base.width, base.y + base.height - top)
        scale = frame.width / self._join_reference_width
        found = self._matcher.locate_all(
            frame,
            "加入按钮",
            band,
            threshold=JOIN_MATCH_THRESHOLD,
            limit=JOIN_MATCH_LIMIT,
            scale=scale,
        )
        result = []
        for detection in sorted(found, key=lambda d: d.box[3], reverse=True):
            left, top, right, bottom = detection.box
            center = ((left + right) // 2, (top + bottom) // 2)
            result.append(JoinCandidate(center, name_crop(frame, center)))
        return tuple(result)

    def _join_point(self, frame: Image.Image) -> tuple[int, int] | None:
        """最底部那个**完整**「加入」按钮的中心。

        `locate_all` 的模板不随画面缩放，因此按「本帧宽度 / 参考图宽度」传入
        `scale`。被列表下沿裁掉一半的按钮自然匹配不上——那正是想要的：点一个
        只露出半截的按钮，点击点可能已经落在列表外面。
        """
        band = self._regions["加入按钮搜索带"]
        scale = frame.width / self._join_reference_width
        found = self._matcher.locate_all(
            frame,
            "加入按钮",
            band,
            threshold=JOIN_MATCH_THRESHOLD,
            limit=JOIN_MATCH_LIMIT,
            scale=scale,
        )
        if not found:
            return None
        lowest = max(found, key=lambda detection: detection.box[3])
        left, top, right, bottom = lowest.box
        return ((left + right) // 2, (top + bottom) // 2)

    def _row_region(self, index: int) -> Region:
        first = self._regions["难度弹框首行"]
        return Region(
            first.x, first.y + self._row_pitch * index, first.width, first.height
        )

    def _read_rows(self, frame: Image.Image) -> tuple[DifficultyRow, ...]:
        rows: list[DifficultyRow] = []
        for index in range(VISIBLE_ROW_COUNT):
            row = self._row_region(index)
            form = self._row_form(frame, row)
            if form is None:
                # 这一行读不出形态：弹框没开时那块地方是别人的队伍卡片；列表停在
                # 半行位置时，头或尾那一行被弹框边缘裁掉一半也是这样——
                # **一行读不出不能让整屏作废**（实机 2026-12-20 18:04 整屏一行都读不出，
                # 拖了几十下）。先跳过，最后看读到了几行。
                continue
            # **先对齐再读。** 列表常停在半行位置（实测整屏偏移 16~20 像素），
            # 而只有形态那一步会跟着偏移走（靠 `match_tolerant` 的搜索余量滑
            # 过去）。层名、勾选、点击点原先都还按登记位置算，后果各不相同：
            # 勾选全判成未勾（绿色占比 0.009~0.019，门槛 0.05；对齐后 0.16+）、
            # 点击点偏出十几像素、层名则在余量本就只有 0.02 的一位数上翻掉。
            # 形态字模的余量很大（正例 0.85~1.00，另一形态 0.36~0.44），拿它
            # 量偏移是这一行里最可靠的判据。
            aligned = self._align_row(frame, row, form)
            rows.append(
                DifficultyRow(
                    name=self._row_layer(frame, aligned, form),
                    ticked=self._row_ticked(frame, aligned),
                    point=self._checkbox_point(frame, aligned),
                )
            )
        # 弹框没开时偶尔有一两处碰巧像形态字模，至少读到两行才算弹框开着。
        if len(rows) < 2:
            return ()
        return tuple(rows)

    def _align_row(self, frame: Image.Image, row: Region, form: str) -> Region:
        """把行框挪到这一帧上它**实际所在**的位置。

        偏移量由形态字模的命中位置量出来；量不出来就原样返回——那种情况下
        `_row_form` 本来也已经返回 `None`，走不到这里。
        """
        box = _sub_box(row, _FORM_BOX)
        detection = self._matcher.match_tolerant(
            frame, f"行形态_{form}", box, threshold=0.0, padding=FORM_SEARCH_PADDING
        )
        if detection is None:
            return row
        expected_top = box.to_pixels(frame.width, frame.height)[1]
        return Region(
            row.x,
            row.y + (detection.box[1] - expected_top) / frame.height,
            row.width,
            row.height,
        )

    def _row_form(self, frame: Image.Image, row: Region) -> str | None:
        box = _sub_box(row, _FORM_BOX)
        best_form, best_score = None, 0.0
        for form in ("彩虹", "第"):
            detection = self._matcher.match_tolerant(
                frame, f"行形态_{form}", box, threshold=0.0, padding=FORM_SEARCH_PADDING
            )
            score = detection.score if detection is not None else 0.0
            if score > best_score:
                best_form, best_score = form, score
        if best_score < FORM_MATCH_THRESHOLD:
            return None
        return best_form

    def _row_layer(self, frame: Image.Image, row: Region, form: str) -> str | None:
        """读这一行是第几层。`row` 必须是**已对齐**的行框。

        两段：宽框先判「一位数还是两位数」，一位数再用窄框细分。理由见
        `_NARROW_DIGIT_FRACTION`——宽框在一位数上把「层」字裁了进来，而每行的
        「层」一模一样，五个候选会挤在 0.02 之内。
        """
        wide_box_shape = _RAINBOW_DIGIT_BOX if form == "彩虹" else _PLAIN_DIGIT_BOX
        best_layer, best_score = self._best_layer(
            frame, _sub_box(row, wide_box_shape), form, "层名_", lambda _layer: True
        )
        if best_score < DIGIT_MATCH_THRESHOLD:
            # 没有字模的层留空，绝不凑一个最接近的——凑出来会勾上一个没配置过的
            # 难度，而日志里看起来一切正常。
            return None
        if not _is_single_digit(best_layer):
            # 两位数没有窄框细分那一步，所以门槛要更高，见 `TWO_DIGIT_MATCH_THRESHOLD`。
            return best_layer if best_score >= TWO_DIGIT_MATCH_THRESHOLD else None

        narrow_box = _sub_box(row, _narrow(wide_box_shape))
        layer, score, runner_up = self._best_layer(
            frame, narrow_box, form, "层名窄_", _is_single_digit, want_runner_up=True
        )
        if score < DIGIT_MATCH_THRESHOLD or score - runner_up < DIGIT_MATCH_MIN_MARGIN:
            # **领先不够就说不知道。** 读出一个确定的错层名比读不出来危险得多：
            # 实机上第9层被读成第3层，于是「还差的层在视野哪一边」两边都成立，
            # 滚动方向算不出来，而拖动是这一页唯一的出路。
            return None
        return layer

    def _best_layer(
        self,
        frame: Image.Image,
        box: Region,
        form: str,
        prefix: str,
        eligible,
        *,
        want_runner_up: bool = False,
    ):
        """在候选层里挑分最高的一个，可选地一并给出次高分。"""
        scores: list[tuple[float, str]] = []
        for _filename, _index, layer in _LAYER_SAMPLES:
            if not layer.startswith(form) or not eligible(layer):
                continue
            detection = self._matcher.match_tolerant(
                frame, f"{prefix}{layer}", box, threshold=0.0, padding=ROW_SEARCH_PADDING
            )
            scores.append((detection.score if detection is not None else 0.0, layer))
        if prefix == "层名_":
            for k, (_filename, _index, layer) in enumerate(_EXTRA_LAYER_SAMPLES):
                if not layer.startswith(form) or not eligible(layer):
                    continue
                detection = self._matcher.match_tolerant(
                    frame,
                    f"{prefix}{_extra_name(layer, k)}",
                    box,
                    threshold=0.0,
                    padding=ROW_SEARCH_PADDING,
                )
                if detection is not None:
                    scores.append((detection.score, layer))
        if not scores:
            return (None, 0.0, 0.0) if want_runner_up else (None, 0.0)
        scores.sort(reverse=True)
        best_score, best_layer = scores[0]
        if not want_runner_up:
            return best_layer, best_score
        return best_layer, best_score, scores[1][0] if len(scores) > 1 else 0.0

    def _row_ticked(self, frame: Image.Image, row: Region) -> bool:
        left, top, right, bottom = _sub_box(row, _CHECKBOX_BOX).to_pixels(
            frame.width, frame.height
        )
        patch = np.asarray(frame.crop((left, top, right, bottom)), dtype=float)
        if patch.size == 0:
            return False
        red, green, blue = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        greenish = ((green > red + 25) & (green > blue + 25)).mean()
        return bool(greenish >= TICKED_GREEN_RATIO)

    def _checkbox_point(self, frame: Image.Image, row: Region) -> tuple[int, int]:
        left, top, right, bottom = _sub_box(row, _CHECKBOX_BOX).to_pixels(
            frame.width, frame.height
        )
        return ((left + right) // 2, (top + bottom) // 2)

    def _scroll_gesture(
        self, frame: Image.Image
    ) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
        """拖动列表的起止点：沿标签一侧竖直拖过**一行**的距离。

        方向是**往下**拖（终点 y 大于起点 y），因为普通层在彩虹段上方，要让
        内容往下走才看得见。x 取在标签一侧、离复选框列有距离——万一这一下被
        当成点击而不是拖动，落在复选框上就会误勾或误撤一层。

        **一次一行，不是一次一屏。** 原先拖的是四行（整个可见区），而这个列表自带
        惯性滚动：松手之后还会继续飞一段，实测一下就从彩虹2~7层跨到第2~6层，把要找
        的第8~12层整段越过去；下一帧发现过头了往回拖，又越回来，如此来回直到拖动
        次数耗尽。日志上看是「一直在拖，就是勾不上」，使用者的原话是「根本找不到我
        设定的层级」。

        一次一行之后，即使惯性带过一点，越过目标也就一行，下一帧就纠正得回来。代价
        是到达远处的层要多拖几次——但**拖过头是不可恢复的浪费**（回头再拖一次，且
        同样可能过头），而多拖一次只是慢一点。
        """
        start_row = self._row_region(0)
        end_row = self._row_region(1)
        column = start_row.x + start_row.width * 0.30
        width, height = frame.width, frame.height
        start = (
            round(column * width),
            round((start_row.y + start_row.height / 2) * height),
        )
        end = (
            round(column * width),
            round((end_row.y + end_row.height / 2) * height),
        )
        return start, end

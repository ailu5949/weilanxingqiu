# -*- coding: utf-8 -*-
"""洗炼页的识别。只产出 `ReforgeSnapshot`，判定全在 `policy/reforge_policy`。

## 选中部位靠黄色角框，不靠装备名

装备名是中文艺术字（「彩虹皇冠」「彩虹戒指」），程序没有中文 OCR。六个图标位置固定、
等宽等距，选中的那个四角上多一副黄色括号——判颜色即可，不用模板匹配（模板匹配对
亮度线性变化免疫，能不能点/选没选中这类判断历来要看颜色，见 `MINE_HOME` 与
`challenge_button_enabled` 两次教训）。

## 勾选框只取方块

「自动洗炼」四个字对两种状态完全一样，带上只会稀释差异——与矿区按钮
「刻意不含下方文字与气泡边框」同一条（那次实测领先差从 0.31 掉到 0.11）。

## 裁与比都在参考尺度上

`detect` 第一件事就是缩到 598×1116。星级模板那次正是栽在「此前每张取材图都是
598~600 宽，漏洞看不出来」上——第一张 561×1040 进来时可信格从 8/12 掉到 5/12。
本模块的六个区域全部量自 561×1040 的实机截图（`用户游戏截图/装备洗炼/`），
用的是分数坐标，缩放由 `detect` 内部统一处理，不劳调用方。

## 特效行：条数靠粉色徽章，名字靠模板，两件事分开

版式固定：每个面板（洗炼前/洗炼后）先 3 行数值属性，后面跟 0~3 行特效。特效行
前面是一个粉色 `[特效]` 徽章，后面是特效名字（「洗炼前」的名字右边还有一个锁图标，
「洗炼后」没有）。

**`count` 只数徽章，不看名字认不认得出**：`_BADGE_INSET` 卡的是行框里徽章那一小块
的粉色占比，与名字模板库里有什么完全无关——将来给 `装备特效/` 补一张新模板，
不会改变任何一次「这一行有没有特效」的判定。这是刻意的解耦（见
`policy.reforge_policy.EffectPanel.names` 的说明）：条数用来判断目标达没达成
（「两条属性」「三条属性」），认不出名字的行必须照样计进去，否则库里缺一张模板
就会让「三条属性」永远判不成两条都不到。

**`_NAME_INSET` 不含徽章、不含右侧锁图标**：锁只在「洗炼前」有，带上的话同一份
`_NAME_INSET` 就没法同时套在两个面板上（`EFFECT_ROW_REGIONS_AFTER` 复用同一个
inset）。

**行框、徽章、名字三处的量法**：561×1040 原生截图上，用粉色（HSV hue 205~235，
PIL 的 0~255 刻度，不是角度制——徽章实测像素 (200,70,171) 换算出来的色相约
220~223）逐列扫描，找出三行的 y 坐标（行距 28px：558/586/614，行高 27px）；
x 方向从卡片内容左边框（洗炼前 24px，洗炼后 290px，两个面板同宽 248px，
差正好是卡片间距 266px）到右边框。徽章、名字两处 inset 是**相对行框自身**的
比例（不是相对整帧）——这样 `EFFECT_ROW_REGIONS_BEFORE`/`_AFTER` 六个绝对位置
不同的行框，可以共用同一份 `_BADGE_INSET`/`_NAME_INSET`。

**名字模板要用与生产环境完全一致的裁法去裁**，否则自比也拿不到高分。
`装备特效/银币装.png` 最初（Task 3）是从原始截图直接裁的一小块（72×25，紧贴
文字边缘），与本模块 `_NAME_INSET` 裁出来的框（含少量背景留白，短名字如
「银币装」右侧留白更多）版式不同——同一张截图，同样的「银币装」三个字，
自比只有 0.107（比几张完全不含「银币装」的负例 0.166~0.275 还低），原因是
`TemplateMatcher.match` 先把两边各自缩放到 64×64 再比，裁法不同 = 留白比例
不同 = 缩放后文字的相对尺寸位置对不上，逐像素互相关自然崩掉。改成**直接从
`_NAME_INSET` 实际裁出来的那一帧另存为模板**（走的是与生产环境一模一样的
`_to_reference` → 行框裁剪 → 名字 inset 裁剪三步）后，自比变成 1.000（同一份
像素）——这不是「调阈值调出来的」，是让模板与运行时的裁剪方式一致。

## 只能在洗炼页调用

这是纯颜色判据（HSV 占比），不是模板匹配——比模板匹配更容易在无关页面上撞上
金红色调而给出确信的错答，而不是「认不出」。实测非洗炼页截图会被判成某个部位
「选中」：首页被判成「皇冠」、强化页被判成「项链」，两个都清楚越过
`_SELECTED_MIN_YELLOW` 门槛，不是边缘值。与 `mount_detector` 的「只认当前这一个」
同一类前提——**必须由调用方保证只在确认处于洗炼页时才调用**（Task 8 状态机据此
接线）。
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper import effect_catalog
from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.reforge_policy import EffectPanel, ReforgeSnapshot
from wechat_helper.text_recognizer import (
    TextRecognizer,
    _normalize,
    _segment,
    dark_digit_mask,
    green_digit_mask,
)
from wechat_helper.vision import REFERENCE_CLIENT_SIZE, Region

logger = logging.getLogger(__name__)

#: 六个部位图标。**顺序就是游戏里从左到右**，也是执行顺序。
#: 量法：561×1040 原生截图上，取每张卡片中部（无角框干扰的高度）实测的左右边界，
#: 相邻卡片之间的间隙取中点作为槽位分界——这样无论哪一个槽被选中，它自己的黄色
#: 角框（最多比卡片本体多凸出几像素）都完整落在自己的槽位区域里，不会被相邻槽
#: 分走，也不会把相邻卡片的图案（同样是金色系）带进来。
SLOT_REGIONS: dict[str, Region] = {
    "项链": Region(0.0053, 0.7740, 0.1783, 0.0894),
    "戒指": Region(0.1836, 0.7740, 0.1569, 0.0894),
    "皇冠": Region(0.3405, 0.7740, 0.1622, 0.0894),
    "号角": Region(0.5027, 0.7740, 0.1533, 0.0894),
    "靴子": Region(0.6560, 0.7740, 0.1586, 0.0894),
    "铠甲": Region(0.8146, 0.7740, 0.1800, 0.0894),
}

#: 「自动洗炼」那个勾选小方块。**不含右边四个字**，见模块说明。
AUTO_CHECK_REGION = Region(0.7736, 0.6615, 0.0428, 0.0231)
REFORGE_BUTTON_REGION = Region(0.5544, 0.6894, 0.3137, 0.0644)
REPLACE_BUTTON_REGION = Region(0.1337, 0.6894, 0.3155, 0.0644)

#: 材料行「19885/430」——左边拥有量、右边单次花费，中间的斜杠不读（见模块说明
#: 「材料行」一节）。**两个区域分别裁、分别读**，不整行一次读：
#: `TextRecognizer.read_int` 遇到任何认不出的字形（斜杠首当其冲）就整体返回
#: `None`，含在同一个区域里就会把两个数一起读丢。
#:
#: 量法：561×1040 原生截图，逐列扫描两套颜色签名分别定位。**这一行会整体左右
#: 移动**——花费从 3 位变 4 位时，图标+拥有量+斜杠+花费作为一个整体左移约
#: 5~6px（同一份 4 位花费样本里，拥有量固定还是 5 位，可见移动只跟花费位数有关，
#: 与拥有量本身的数值/位数无关）。这意味着「拥有量结尾」与「花费开头」在两种
#: 位数下的绝对像素位置会交叉：3 位花费时拥有量结尾在 x372、斜杠到 x379；4 位
#: 花费时斜杠只到 x374，花费数字提前到 x377 起——**没有一条静态分界线能同时
#: 「刚好包住拥有量末位」又「刚好避开斜杠」**，两种情况物理上重叠。
#: 靠颜色而不是靠边界解决：拥有量是绿色（hue 61~62），斜杠与花费同为深橄榄色
#: （hue 27~28）——`MATERIAL_OWNED_REGION` 就算画得比较宽、越过了斜杠的位置，
#: `green_digit_mask` 也不会把斜杠切进来（色相不对）。但斜杠与花费**同色**，
#: 这条对花费这一侧不成立，所以 `MATERIAL_COST_REGION` 的左边界改成靠位置：
#: 取在两种位数下斜杠的最右延伸（04 型 x379）之后——4 位花费时会因此切掉首位
#: 数字最左 3 像素（377→380），但该数字本体还剩 5/8 宽；由于字模也是用**同一个
#: 区域**裁出来的，切法在取材与识别时完全一致，实测端到端仍然读对（见
#: `_MATERIAL_COST_SAMPLES` 里 `1194` 那一条）。
#:
#: 图标本身会带来另一个陷阱：图标（金色/青色宝石）边缘反锯齿像素偶尔落进
#: `green_digit_mask` 的色相范围，形成一个与数字同高、同长宽比的假「字形」
#: （实测 12×17px，数字本体约 9~10×14px，长宽比 0.2~1.2 区间内，`_segment` 的
#: 现有过滤器挡不住它）。`MATERIAL_OWNED_REGION` 左边界取在两种位数下图标假字形
#: 的最右延伸（x306）之后，留出安全边。
MATERIAL_OWNED_REGION = Region(313 / 561, 690 / 1040, 64 / 561, 22 / 1040)
#: 材料行「花费」那半——浅底深橄榄字。**复用现成的 `dark_digit_mask`**：
#: 实测核心像素 sat 80~88、val 102~155（少数反锯齿边缘到 val≈180），落在它
#: `val<150 & sat<120` 的判据里；混进同一裁剪框的绿色拥有量（sat 174~195）
#: 天然被 `sat<120` 挡在外面，图标（val 241）被 `val<150` 挡在外面——三张取材
#: 截图 + 三张留出截图端到端全部读对，不必像拥有量那半一样新增一套掩码。
MATERIAL_COST_REGION = Region(380 / 561, 690 / 1040, 42 / 561, 22 / 1040)

#: 材料行拥有量字模来源。**特意不用 `材料行Tests` 测试的那三张截图**
#: （`04洗炼页面.png`、`ScreenShot_2026-08-11_151818_460.png`、
#: `银币装示例.png`）——用它们建模板再拿它们去测，分数再高也只是自比，见
#: `_NAME_MIN_SCORE` 那次「正例的留出验证也已经做了」同一条。字形覆盖只到
#: `{1,5,6,8,9}`——15 张取材截图翻遍，材料行从没出现过数字 7（0/2/3/4 只出现在
#: 花费那半），配不到的数字读不出、不猜（同 `invite_layer_reader` 缺 4/6 那次）。
_MATERIAL_OWNED_SAMPLES = (
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151826_713.png", "19885"),
    ("用户游戏截图/装备洗炼/05对应位置装备洗炼前先勾选自动洗炼.png", "15869"),
)
#: 材料行花费字模来源，同样避开三张测试截图。字形覆盖到
#: `{0,1,2,3,4,5,8,9}`，缺 6、7。
_MATERIAL_COST_SAMPLES = (
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151826_713.png", "430"),
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151842_877.png", "438"),
    ("用户游戏截图/装备洗炼/05对应位置装备洗炼前先勾选自动洗炼.png", "502"),
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151833_414.png", "1194"),
)

#: 选中角框的黄色占比门槛。实测（六张已知选中部位的截图 × 六个槽位，共 36 个数，
#: 六个部位——项链/戒指/皇冠/号角/靴子/铠甲——全部覆盖，这是真正的留出验证，
#: 不是自比）：选中槽 0.228~0.246（含项链 0.239、铠甲 0.230），未选中槽
#: 0.100~0.123，空档 0.105（0.123~0.228 之间）。
#: 取在空档里、偏「未选中」的一侧（而不是取中点或贴近选中下限）：门槛贴着已知
#: 选中下限（0.228）容易在配色更淡的部位上把真选中误判成 None，而贴着未选中
#: 上限（0.123）这一侧仍有 0.037 的安全余量——未选中槽的信号样本更多（30 个
#: vs 6 个），也更值得信任。
#: 认不出（None）只是这一帧不动，认错会去点一个没选中的部位——**这个门槛防的是
#: 「明明选中了却因为门槛太贴近上限而报不出来」，不是防「把未选中认成选中」**
#: （两组之间还有 0.105 的空档兜底，不会因为门槛偏低就把 0.12 判成选中）。
_SELECTED_MIN_YELLOW = 0.16

#: 勾选框的绿色占比门槛。实测：已勾 0.128~0.215（`05对应位置装备洗炼前先勾选
#: 自动洗炼.png`、`银币装示例.png`、`ScreenShot_2026-08-11_151903_166.png`），
#: 未勾（包括 `04洗炼页面.png` 与四张 `ScreenShot_*` 未勾截图）稳定为 0.000。
#: 空档达 0.128，远超 0.05 的判据，门槛随意取在空档里即可，取 0.08（偏未勾一侧，
#: 留出安全余量，同时远低于已勾的最小值）。
_CHECKED_MIN_GREEN = 0.08

#: 特效行框。版式固定：3 行数值 + 0~3 行特效，行距一致。
#: 量法：561×1040 原生截图，粉色（hue 205~235）列扫描定出行的 y 坐标——三行
#: 行距 28px（558/586/614 起），行高 27px；x 方向取卡片内容边框（洗炼前左边框
#: 24px 起，洗炼后 290px 起，两个面板同宽 248px——差值 266px 正是两张卡片间距，
#: 用同一批截图的徽章列位置互相验证过）。
EFFECT_ROW_REGIONS_BEFORE = (
    Region(24 / 561, 558 / 1040, 248 / 561, 27 / 1040),
    Region(24 / 561, 586 / 1040, 248 / 561, 27 / 1040),
    Region(24 / 561, 614 / 1040, 248 / 561, 27 / 1040),
)
EFFECT_ROW_REGIONS_AFTER = (
    Region(290 / 561, 558 / 1040, 248 / 561, 27 / 1040),
    Region(290 / 561, 586 / 1040, 248 / 561, 27 / 1040),
    Region(290 / 561, 614 / 1040, 248 / 561, 27 / 1040),
)

#: 行框里粉色 `[特效]` 徽章那一小块（**相对行框自身**，不是相对整帧——见模块
#: 说明「特效行」一节）。**有没有这一行看它**，与名字模板齐不齐无关。
#: 量法：徽章像素实测 x∈[45,89)（行框内 248px 宽的 [21,65) 段），两侧各留几像素
#: 反锯齿余量，得 [0.06, 0.28) → 折成 (x=0.06, width=0.22)。
_BADGE_INSET = Region(0.06, 0.0, 0.22, 1.0)
#: 行框里名字那一块。**不含徽章、不含右侧锁图标**——锁只在「洗炼前」有，
#: 带上的话同一份 inset 就没法同时管两个面板。
#: 量法：名字文字实测 x∈[96,175)（4 字名字的最大范围；`银币装`只有 3 字，
#: 右侧留白更多），折成行内比例 [0.29, 0.61) → (x=0.29, width=0.32)。
#: 锁图标在 x∈[227,244)（比例 0.82~0.89），留了十几像素安全边。
_NAME_INSET = Region(0.29, 0.0, 0.32, 1.0)

#: 粉色徽章的色相范围（PIL HSV 的 0~255 刻度，不是角度制）。
#: 实测徽章像素 (200,70,171) 等换算出的色相约 220~223，取 205~235 留有余量。
_BADGE_HUE = (205, 235)

#: 徽章的粉色占比门槛。实测（本模块四张取材截图 × 六个行位，共 10 个「有」、
#: 14 个「空」，`_read_panel` 走的就是这份数据）：**有**特效的行 0.323~0.357，
#: **空**行稳定为 0.000——空档宽达 0.323，远超「明显空档」的要求，门槛随意
#: 取在空档里即可，取 0.15（偏空一侧留足余量，同时远低于有特效组的最小值）。
_BADGE_MIN_PINK = 0.15

#: 名字模板的分数线与领先门槛。理由与 `UpgradeCardDetector._match` 一致：
#: 光有最高分不够，还要领先次高分——否则会拿名字相近的特效去查目标（这里目前
#: 只有一个模板，谈不上「相近」，但门槛不因模板数量少而放松）。
#: 实测：库里目前只有「银币装」一个模板，`银币装示例.png` 自比（模板本身就是
#: 从这一帧的 `_NAME_INSET` 裁出来的，见模块说明）1.000；三张不含银币装的
#: 截图（`04洗炼页面.png`/`ScreenShot_..._151818_460.png`/
#: `ScreenShot_..._151842_877.png`，共 10 行不同特效名字：狂暴射手/竞技增伤/
#: 全职战队/法师增伤/狂暴法师/主线增伤）最高分 0.5836（「竞技增伤」）、
#: 最低 0.5334（「全职战队」），全部明显低于 0.75。**正例的留出验证也已经做了**
#: ——`用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151833_414.png` 是与
#: `银币装示例.png` 不同的独立文件（md5 不同，Task 3 当初就是拿它做留出验证的
#: 那一张），程序从没见过这张截图的像素：同一位置得分 1.000，仍然明显领先负例
#: 上限 0.5836。`_NAME_MIN_SCORE` 取 0.75，两侧都有真实证据撑着，不是只有负例
#: 那一半。
_NAME_MIN_SCORE = 0.75
_NAME_MIN_LEAD = 0.10

#: 整张裁好的子图自身，供 `TemplateMatcher.match` 用。
_WHOLE_IMAGE = Region(0.0, 0.0, 1.0, 1.0)


def _to_reference(frame: Image.Image) -> Image.Image:
    """缩到参考尺度。见模块说明。"""
    if frame.size == REFERENCE_CLIENT_SIZE:
        return frame
    return frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)


def _ratio(frame: Image.Image, region: Region, *, hue: tuple[int, int],
           min_sat: int, min_val: int) -> float:
    """区域里符合某个色相范围的像素占比。"""
    left, top, right, bottom = region.to_pixels(*frame.size)
    patch = frame.crop((left, top, right, bottom)).convert("HSV")
    hsv = np.asarray(patch).astype(int)
    low, high = hue
    mask = (
        (hsv[:, :, 0] > low)
        & (hsv[:, :, 0] < high)
        & (hsv[:, :, 1] > min_sat)
        & (hsv[:, :, 2] > min_val)
    )
    return float(mask.mean())


def _centre(region: Region, frame: Image.Image) -> tuple[int, int]:
    left, top, right, bottom = region.to_pixels(*frame.size)
    return (left + right) // 2, (top + bottom) // 2


def _match_effect_name(matcher: TemplateMatcher, effect_names: tuple[str, ...],
                        name_image: Image.Image) -> str | None:
    """名字块比对所有已知特效模板，过分数线且领先次高分才返回名字。

    与 `UpgradeCardDetector._match` 同一套逻辑：只有一个模板时 `runner_up`
    保持 0.0，领先幅度门槛退化成「最高分本身要大于 `_NAME_MIN_LEAD`」，
    不会因为库里模板少而放宽标准。
    """
    best_name: str | None = None
    best_score = 0.0
    runner_up = 0.0
    for name in effect_names:
        detection = matcher.match(name_image, name, _WHOLE_IMAGE, threshold=0.0)
        score = detection.score if detection is not None else 0.0
        if score > best_score:
            if best_name is not None:
                runner_up = best_score
            best_name, best_score = name, score
        elif score > runner_up:
            runner_up = score

    if best_name is None or best_score < _NAME_MIN_SCORE:
        return None
    if best_score - runner_up < _NAME_MIN_LEAD:
        # 领先幅度不足：库里两个特效名字都只是「有点像」，宁可认不出。
        return None
    return best_name


#: 项目根：与 `effect_catalog.DEFAULT_EFFECT_ROOT`、`text_recognizer._PROJECT_ROOT`
#: 同一条 `Path(__file__).resolve().parents[1]`——PyInstaller 打包下正好指向解包
#: 根目录，源码模式下就是仓库根，一个字都不用改（见 `wechat_helper/paths.py`）。
_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _build_material_templates(
    samples: tuple[tuple[str, str], ...],
    region: Region,
    mask,
    *,
    project_root: Path,
) -> dict[str, list]:
    """从材料行取材截图裁出字模。**缺字形不报错**——见模块说明「材料行」一节，
    材料行 15 张取材翻遍也没出现过数字 7，读不出就是读不出，不猜（与
    `mine_detector._build_quota_templates` 同一条）。

    与 `TextRecognizer.build()` 不同：那边为战斗页数字要求 0~9 全覆盖、
    缺一个就报错，因为那是唯一一套通用数字模板；这里是专用给材料行的窄字模，
    覆盖不全是已知且被记录的事实，不该让程序连门都进不去。
    """
    templates: dict[str, list] = {}
    for relative_path, label in samples:
        path = project_root / relative_path
        with Image.open(path) as source:
            frame = _to_reference(source.convert("RGB"))
        rgb = np.asarray(frame.crop(region.to_pixels(*frame.size)))
        glyphs = _segment(rgb, mask)
        if len(glyphs) != len(label):
            raise ValueError(
                f"材料行字模切分与标注不符：{relative_path} 标注「{label}」"
                f"（{len(label)} 位），实际切出 {len(glyphs)} 个字形"
            )
        for digit, glyph in zip(label, glyphs):
            templates.setdefault(digit, []).append(_normalize(glyph.image))
    return templates


class ReforgeDetector:
    """洗炼页这一帧看见了什么。"""

    def __init__(
        self, *, effect_root: Path | None = None, shot_root: Path | None = None
    ) -> None:
        self._effect_names = effect_catalog.available_effects(effect_root)
        self._matcher = TemplateMatcher()
        root = effect_root if effect_root is not None else effect_catalog.DEFAULT_EFFECT_ROOT
        for name in self._effect_names:
            path = Path(root) / f"{name}.png"
            with Image.open(path) as image:
                self._matcher.register(name, image.convert("RGB"))

        material_root = shot_root if shot_root is not None else _PROJECT_ROOT
        self._owned_reader = TextRecognizer(
            templates=_build_material_templates(
                _MATERIAL_OWNED_SAMPLES,
                MATERIAL_OWNED_REGION,
                green_digit_mask,
                project_root=material_root,
            ),
            mask=green_digit_mask,
        )
        self._cost_reader = TextRecognizer(
            templates=_build_material_templates(
                _MATERIAL_COST_SAMPLES,
                MATERIAL_COST_REGION,
                dark_digit_mask,
                project_root=material_root,
            ),
            mask=dark_digit_mask,
        )

    def _read_panel(self, reference: Image.Image, rows: tuple[Region, ...]) -> EffectPanel:
        """一个面板（洗炼前/洗炼后）三行特效：条数靠徽章，名字靠模板，两件事分开。"""
        count = 0
        names: set[str] = set()
        for row_region in rows:
            row_image = reference.crop(row_region.to_pixels(*reference.size))
            badge_ratio = _ratio(row_image, _BADGE_INSET, hue=_BADGE_HUE, min_sat=100, min_val=100)
            if badge_ratio < _BADGE_MIN_PINK:
                continue
            # **条数先加，名字后认**：认不出名字的行仍然计进 count，两件事解耦。
            count += 1
            name_image = row_image.crop(_NAME_INSET.to_pixels(*row_image.size))
            name = _match_effect_name(self._matcher, self._effect_names, name_image)
            if name is not None:
                names.add(name)
        return EffectPanel(present=count > 0, count=count, names=frozenset(names))

    def detect(self, frame: Image.Image) -> ReforgeSnapshot:
        reference = _to_reference(frame)
        scale_x = frame.width / reference.width
        scale_y = frame.height / reference.height

        def 落点(region: Region) -> tuple[int, int]:
            x, y = _centre(region, reference)
            return int(x * scale_x), int(y * scale_y)

        黄占比 = {
            name: _ratio(reference, region, hue=(15, 45), min_sat=120, min_val=150)
            for name, region in SLOT_REGIONS.items()
        }
        selected = max(黄占比, key=黄占比.get)
        if 黄占比[selected] < _SELECTED_MIN_YELLOW:
            # **认不出就报 None，不猜。** 认错部位会去洗一个没勾的装备（不可逆
            # 地花材料），而漏认只是这一帧不动。
            logger.debug("洗炼页：认不出选中部位，各格黄占比 %s", 黄占比)
            selected = None

        绿占比 = _ratio(reference, AUTO_CHECK_REGION, hue=(45, 95), min_sat=100, min_val=100)
        auto_checked = 绿占比 >= _CHECKED_MIN_GREEN

        before = self._read_panel(reference, EFFECT_ROW_REGIONS_BEFORE)
        after = self._read_panel(reference, EFFECT_ROW_REGIONS_AFTER)

        material_owned = self._owned_reader.read_int(reference, MATERIAL_OWNED_REGION)
        material_cost = self._cost_reader.read_int(reference, MATERIAL_COST_REGION)

        return ReforgeSnapshot(
            selected_slot=selected,
            auto_checked=auto_checked,
            before=before,
            after=after,
            material_owned=material_owned,
            material_cost=material_cost,
            slot_points={name: 落点(region) for name, region in SLOT_REGIONS.items()},
            auto_point=落点(AUTO_CHECK_REGION),
            reforge_point=落点(REFORGE_BUTTON_REGION),
            replace_point=落点(REPLACE_BUTTON_REGION),
        )

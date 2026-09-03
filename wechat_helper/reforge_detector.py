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

## 材料行：两套独立字模，读不出不猜（复核轮修复，2026-08-12）

材料行 `19885/430` 同时是刹车（拥有量 < 花费就停手）和心跳（点洗炼前记一次、
15 秒后再读一次，掉了＝还在洗）。读错一位数，两件事一起失灵——这段记录的是
第一轮实现被复核挑出的三条 Critical、两条 Important 分别怎么处置的。

**两半是不是同一套字形：实测结论是「不是」，因此不合并模板。** `0/2/3/4` 只在
花费那半（浅底深橄榄字）出现过取材样本，拥有量那半（浅底绿字）从未见过；
乍看像是「同一套字体只是渲染成了两种颜色」，但把两半各自的 `1/5/8/9` 二值化
形状互比后发现：跨半同一数字的形状相关性（0.28~0.92，「1」因为花费首位被
区域边界裁掉 3px 而异常低，撇开这一条是 0.60~0.92）与**同一半内部不同数字**
的相关性（拥有量内部 `6 vs 8`=0.742、`5 vs 6`=0.685）落在同一量级、甚至互相
重叠——如果强行合并模板，会把「同一数字、不同半」的相似度拉到与「同一半、
不同数字」相似度打平的地步，`_match` 分不清这是同一个数字换了个颜色，还是
本来就是两个不同的数字。**合并只会让两半原本各自还算清楚的判据一起变糊**，
所以维持分裂：两半各用各的专属字模，拥有量至今仍缺 `{0,3}`，
花费仍缺 `{7}`（`material_missing_digits()`）。这不是没做完，是做了实测之后
认为合并的风险大于收益，如实记在这里、也记在报告里。

**领先次高分门槛只加在材料行两个读数器上，不碰 `TextRecognizer._match` 的全局
行为。** 复核实测：同一套字模内，不同数字的最高互相关能到 0.742（拥有量
`6 vs 8`）、0.594（花费 `1 vs 2`）——都超过 `DEFAULT_MATCH_THRESHOLD`=0.55，
说明**只卡绝对分不够**，一个没有字模的数字很可能被误判成某个已知数字而不是
干净地返回 `None`（实测：拿掉「9」的模板去读「19885」，纯阈值版本会把 9 认成
8、吐出一个自信的错数 `18885`，而不是 `None`——这正是 Critical 2 描述的
危险）。`_MaterialDigitRecognizer` 因此在 `TextRecognizer` 之上加一层：
最高分还要**领先次高分至少 `_MATERIAL_MIN_LEAD`**（0.15）才采信。这个值来自
两头实测夹出来的区间：上界是**已知正例里最小的真实领先量** 0.189（`银币装
示例.png` 拥有量里的「6」，最高分 0.897 领先次高「8」0.708 才 0.189，留 0.039
安全边不至于把这条正例也判丢）；下界是**跨数字最大误判分** 0.742——0.15
显然远够不到反向拒绝已知的跨数字混淆，但足以在「没有字模、随手撞上某个已知
数字」这类情况里，因为没有一个候选能明显甩开其他候选而回落到 `None`。
加上门槛之后，三张 brief 指定截图 + 6 张额外留出截图的拥有量与花费全部复验
通过（见 `tests.test_reforge_detector.材料行Tests`）；「读不出」这几支单独
在 `材料行读不出Tests` 里。

**但这道门槛防不住「缺字模」，别把它当成解药。** 实机 2026-08-16 的反例：
拥有量当时缺数字 `2`，而 `2` 对着 `1` 的模板拿到 0.631、领先次高 +0.401，
**绝对分与领先量两道闸一起放行**，`268155` 被读成一个自信的 `168155`。领先量
拦的是「两个候选咬得很近」；缺字模时真正的答案压根不在候选里，剩下那个赢得
干干净净，领先量帮不上任何忙。**缺口只能靠补字模来填**，
`material_missing_digits()` 报出来的那几个数字是真的会读错，不是「大概率读不出」。

**花费额外加一道位数校验**（`MATERIAL_COST_VALID_DIGIT_COUNTS`）：见那个常量
上方的说明，它原本处置的成因（区域右边界挤掉最高位）在改成动态切分之后已经
消失，闸继续留着当纵深防御。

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
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from wechat_helper import effect_catalog
from wechat_helper.cv_matcher import TemplateMatcher
from wechat_helper.policy.reforge_policy import EffectPanel, ReforgeSnapshot
from wechat_helper.text_recognizer import (
    DEFAULT_MATCH_THRESHOLD,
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
#: 「材料行」一节）。**整行一条区域读到底，两个数由斜杠动态切分**。
#:
#: 量法：561×1040 原生截图，逐列扫描两套颜色签名定位。**这一行是居中的，会整体
#: 左右移动**，而且两侧的位数都会推它：
#:
#: | 拥有量 / 花费 | 拥有量 | 斜杠 | 花费 |
#: | --- | --- | --- | --- |
#: | 5 位 / 3 位 | x321~372 | x375~379 | x382~412 |
#: | 5 位 / 4 位 | x315~367 | x377~384 | x388~418 |
#: | 6 位 / 3 位 | x315~378 | x381~385 | x388~417 |
#:
#: **所以没有任何一条静态分界线能一直把斜杠挡在花费外面**——三种版式里斜杠的
#: 位置两两交叠。原先两个区域各画一条绝对边界（拥有量 x313~377、花费 x380~422），
#: 只按前两种版式量过；实机 2026-08-16 01:23:52 出现第三种（`268155/502`），
#: 斜杠整个落进花费那条区域，被 `_segment` 当成一个字形（5×16px、长宽比 0.31，
#: 现有过滤器挡不住），花费当场读不出，而材料行**同时是刹车和心跳**，读不出等于
#: 两件事一起失明，那一轮洗炼直接空转收工。拥有量末位也同时被右边界切掉一列。
#:
#: 现在改成**位置关系**：`拥有量/花费` 这个格式本身保证「斜杠是拥有量右边第一个
#: 暗色字形」，它左边的绿色字形是拥有量、右边的是花费。这条与两侧各有几位数
#: 完全无关，不必再为每一种版式量一次边界。
#:
#: 图标那个陷阱还在：图标（金色/青色宝石）边缘反锯齿像素偶尔落进
#: `green_digit_mask` 的色相范围，形成一个与数字同高、同长宽比的假「字形」
#: （实测 12×17px，数字本体约 9~10×14px，`_segment` 的过滤器挡不住）。它离
#: 首位数字有 8~15px 的空档，而数字之间只空 2~3px，所以按**间隔**分组即可甩掉
#: （`_MATERIAL_ICON_GAP`），不再依赖「左边界取在图标右边」这条绝对量法。
MATERIAL_ROW_REGION = Region(308 / 561, 690 / 1040, (424 - 308) / 561, 22 / 1040)

#: 绿色字形按左右间隔分组时的门槛：大于它就当成断开。数字之间实测空 2~3px，
#: 图标与首位数字之间空 8~15px，取 6 落在两者中间。
_MATERIAL_ICON_GAP = 6

#: 花费只接受**当场切出 3 或 4 个字形**的读数，其余一律 `None`。
#:
#: 这道闸原先处置的是「5 位数花费被区域右边界挤掉最高位、却拼出一个看起来完全
#: 正常的 4 位数」——那种截断从返回的 `int` 本身看不出来，正是「读出一个确定的
#: 错数，比读不出来危险得多」的翻版。**改成动态切分之后那个成因没了**（花费不
#: 再有左右边界，只有整行区域的右边界 x424，而实测花费最右只到 x418）；闸继续
#: 留着当纵深防御：真出现 5 位花费时它会读出 5 个字形、被这里挡下来，人至少
#: 收得到「读不出」而不是一个少了一位的数。**出现 5 位花费的实机截图时要把 5
#: 加进来，并顺手复核整行区域的右边界够不够宽。**
MATERIAL_COST_VALID_DIGIT_COUNTS = (3, 4)

#: 材料行拥有量字模来源。**特意不用 `材料行Tests` 测试的那三张截图**
#: （`04洗炼页面.png`、`ScreenShot_2026-08-11_151818_460.png`、
#: `银币装示例.png`）——用它们建模板再拿它们去测，分数再高也只是自比，见
#: `_NAME_MIN_SCORE` 那次「正例的留出验证也已经做了」同一条。
_MATERIAL_OWNED_SAMPLES = (
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151826_713.png", "19885"),
    ("用户游戏截图/装备洗炼/05对应位置装备洗炼前先勾选自动洗炼.png", "15869"),
    # 数字「2」**只在这一张上出现过**（实机 2026-08-16 的 `268155/502`）。
    # 在它进来之前，拥有量里的 2 会被认成 1：实测 `2` 对 `1` 的模板拿到
    # 0.631，领先次高 +0.401——**绝对分与领先量两道闸一起放行**，于是
    # 268155 被读成一个自信的 168155。这条要记住：**领先次高分门槛防不住
    # 缺字模**，它只防「两个候选咬得很近」，而缺字模时真正的答案压根不在
    # 候选里，剩下那个赢得干干净净。缺口只能靠补字模来填。
    ("用户游戏截图/装备洗炼/洗炼268155-502.png", "268155"),
    # `4` 与 `7` **只在这一张上出现过**（实机 2026-08-17 的 `419794/526`）。
    # 在它进来之前，这一屏读出来是 `?19?9?`——一屏撞上三个缺口，整轮洗炼空转。
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-17_021252_180.png", "419794"),
    # `0` **只在这一张上出现过**（实机 2026-08-18 12:57 的 `546290/502`）。
    # 在它进来之前，这一屏读出来是 `54629?`——最后一位没有字模，整个数就是
    # `None`，而材料行读不出一律按「不够」处理，于是每一轮洗炼都在
    # 「进场→洗炼页签→这一轮做完了」之间空转。**花费那半一直读得出 `502`**，
    # 它有 `0` 却帮不上忙：两半是两套独立字模，理由见模块说明。
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-18_125804_770.png", "546290"),
    # `3` 是拥有量那半最后一个缺口（实机 2026-08-18 13:30 的 `507366/526`）。
    # **这一个有留出验证**：同一天 13:29 那一屏是 `545238`，没参与建模板、数值
    # 也不同，`材料行Tests` 里拿它验过——与 `0`/`2`/`4`/`7` 那几个「只有自比」
    # 的不同，这是目前唯一一个被独立证明过的拥有量字模。
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-18_133031_100.png", "507366"),
)
#: 材料行花费字模来源，同样避开三张测试截图。
_MATERIAL_COST_SAMPLES = (
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151826_713.png", "430"),
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151842_877.png", "438"),
    ("用户游戏截图/装备洗炼/05对应位置装备洗炼前先勾选自动洗炼.png", "502"),
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-11_151833_414.png", "1194"),
    # `6` **只在这一张上出现过**（同上那一屏的 `526`）。
    ("用户游戏截图/装备洗炼/ScreenShot_2026-08-17_021252_180.png", "526"),
)

#: **拥有量与花费是两套独立的字模，覆盖范围也各自独立**——复核轮 Critical 1
#: 指出前一版报告把「两套合起来缺什么」当成了「拥有量缺什么」，而两个
#: `TextRecognizer` 从不共享模板，拥有量永远读不到只在花费那半出现过的数字。
#: `material_missing_digits()` 把这两组暴露给 Task 12（`--check`/诊断页/配置
#: 界面），与 `invite_layer_reader.MISSING_DIGITS`/`layers_without_glyphs` 同一
#: 类静默失效。**下方 `_build_material_templates` 会拿这两个常量与实际切出来
#: 的数字互相核对，取材样本改了忘记同步这里就会当场报错**（与
#: `InviteLayerReader.build()` 里 `missing != MISSING_DIGITS` 同一条）。
#:
#: **拥有量那半 0~9 已经补齐**（2026-08-18）。此前长期缺 `{0,3}`，而它们只在
#: 花费那半出现过，两半又是**不同字形**（见模块说明「两半是不是同一套字形」
#: 一节的实测结论），借不过来——只能等实机撞上含它们的数。
#:
#: **`0` 与 `2`、`4`、`7` 一样只来自单独一张截图，没有留出验证**（2026-08-18
#: 那一屏 `546290/502`）。同一张截图上拥有量的 `0` 与花费的 `0` 互相关 0.792、
#: 领先次高 +0.287，三个跨半可比的数字（0/2/5）也都是同一数字胜出——这**不足以**
#: 推翻「两半不合并」那条结论（那条是在二值化形状上量的，而同一半内部不同数字
#: 也能到 0.742），但至少说明这张 `0` 不是个怪东西。
#:
#: **「2」的验证强度弱于其余五个**：它只来自 2026-08-16 那一屏，而手上那两张
#: （`洗炼268155-502.png` 与 `ScreenShot_2026-08-16_012534_572.png`）是同一屏的
#: 两次抓取、数值一模一样，所以留出验证只证明了「换一次抓取仍然读得对」，没有
#: 证明「换一个含 2 的数仍然读得对」。再碰到含 2 的拥有量时值得复验一次。
MATERIAL_OWNED_MISSING_DIGITS: tuple[str, ...] = ()
#: 花费那半只出现过 `{0,1,2,3,4,5,6,8,9}`，从没见过 `{7}`。
MATERIAL_COST_MISSING_DIGITS = ("7",)


def material_missing_digits() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(拥有量缺的数字, 花费缺的数字)，升序排列。

    供 Task 12 消费：这些数字配不到字模，读到时永远返回 `None` 而不是报错——
    与 `skill_catalog.skills_without_templates`、`difficulty_catalog.classify_layer`、
    `invite_layer_reader.layers_without_glyphs` 是同一类静默失效，必须能被问出来。
    """
    return MATERIAL_OWNED_MISSING_DIGITS, MATERIAL_COST_MISSING_DIGITS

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

#: 名字模板的分数线与领先门槛。
#:
#: **比的是「逐个墨块取最低分」，不是整块名字。** 两个名字共用中括号、共用
#: 相同的字（`银币装` 与 `祝福装` 都以「装」收尾），整块相关被这些共通内容
#: 主导：实机 2026-08-18 15:55 洗出来的「祝福装」拿到 **0.8636**，越过 0.75
#: 当场认成「银币装」，程序点了「替换」，把装备上原有的特效**不可逆**地换掉。
#: 与难度层「一位数的数字框里带着『层』字的一部分、被共通内容主导」一字不差。
#:
#: **旧门槛为什么挡不住**：0.75 是拿三张截图上的 10 行特效当负例定的
#: （狂暴射手/竞技增伤/……，上限 0.5836），而那 10 行**全是四字名字**——
#: 「字数」这一维在那批负例里恰好从没变过，与「已获得奖励」页三张取材图
#: 碰巧全是六行是同一类漏网。库里只有一个模板时 `_NAME_MIN_LEAD` 那道闸
#: 完全不介入（次高恒为 0），绝对分是唯一一道闸——这正是 CLAUDE.md 那条
#: 「领先次高分门槛防不防得住，取决于库里还剩什么」的又一次发作。
#:
#: **逐块之后的实测**（两个面板 × 三行 × 全部 24 张洗炼截图，29 个有徽章的行）：
#: 正例 `银币装示例.png` 与留出图 `ScreenShot_2026-08-11_151833_414.png` 都是
#: 1.0000；把原图重采样到 563×1081 / 598×1116 / 480×890 / 700×1298 四种客户区
#: 尺寸后仍有 **0.9967~1.0000**（两张手上的银币装截图都是 561×1040、缩到参考
#: 尺度后像素完全一致，光靠它们证明不了这条判据经不经得起重采样）。最高负例
#: 是「祝福装」的 **0.6434**，其余负例 ≤0.4814。
#:
#: **门槛因此从 0.75 抬到 0.82**：空档是 0.6434~0.9967，按「门槛取在两簇之间
#: 的空隙里、不贴着已知正例的最低分」（双倍奖励那次的教训）取中，两侧各留
#: 约 0.18。留在 0.75 的话负例侧只剩 0.107，而真正危险的是**只差一个字**的
#: 未知特效名——那种名字的分数就是那一个字的分数（「币↔福」这一块 0.6434
#: 已经是三块里最低的那一块），余量越薄越接不住。
#:
#: **中括号也当墨块比**，于是它顺带充当「名字到此为止」的标记：四字名字在
#: 模板的 `]` 那一块上只有 0.12~0.46，`银币装甲` 这类以模板名开头的名字
#: 因此也过不去（否则前三块会全是 1.000）。
_NAME_MIN_SCORE = 0.82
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


#: 切墨块时，宽度小于这个数的碎块丢掉（反锯齿残留）。实测真墨块是
#: 中括号 5~6 像素、汉字 16~17 像素，碎块只有 1 像素，空档极宽。
_NAME_INK_MIN_WIDTH = 2


def _block_key(name: str, index: int) -> str:
    """墨块模板在 `TemplateMatcher` 里的登记名。名字里不会出现制表符。"""
    return f"{name}	{index}"


def _ink_blocks(image: Image.Image) -> tuple[Region, ...]:
    """把名字块按列切成一个个墨块（`[`、每个字、`]`），返回相对该图的区域。

    实测（参考尺度上名字块 85×29）：`[` 在 x1~6，汉字从 x8 起每 18 像素一个、
    各宽 16~17，`]` 紧跟最后一个字。三字名字的 `]` 在 62~66，四字名字的在
    80~84——**列扫描是规整的，不必登记任何固定位置**，与邀请弹框层数那套
    「连通块 + 宽窄」同一路数。
    """
    hsv = np.asarray(image.convert("HSV")).astype(int)
    low, high = _BADGE_HUE
    ink = (
        (hsv[:, :, 0] > low)
        & (hsv[:, :, 0] < high)
        & (hsv[:, :, 1] > 60)
        & (hsv[:, :, 2] > 60)
    ).any(axis=0)

    width = image.width
    blocks: list[Region] = []
    start: int | None = None
    for x in range(width + 1):
        inked = bool(ink[x]) if x < width else False
        if inked and start is None:
            start = x
        elif not inked and start is not None:
            if x - start >= _NAME_INK_MIN_WIDTH:
                blocks.append(Region(start / width, 0.0, (x - start) / width, 1.0))
            start = None
    return tuple(blocks)


def _centre(region: Region, frame: Image.Image) -> tuple[int, int]:
    left, top, right, bottom = region.to_pixels(*frame.size)
    return (left + right) // 2, (top + bottom) // 2


#: 出特效弹框那两颗按钮的搜索带（参考尺度上的相对坐标）。
#:
#: **必须现量，不能照登记坐标点。** 弹框写着「当前：」，下面把这一次洗出来的
#: 特效逐条列出来，**每多一条整块弹框长高约 0.015**（561×1040 上约 16 像素），
#: 两颗按钮跟着往下挪。实机三张：一条 y 0.565、两条 0.579、三条 0.594（都是
#: 按钮上沿）。而 `config/regions.json` 登记的是**一条**那一版的中心，三条时
#: 正好差半颗按钮高，落到上沿之外——点得出去、日志照样 `executed`，游戏那边
#: 什么都没发生，于是每 1.5 秒再点一次，永不停手（实机 2026-08-18 15:55:21~33
#: 连点 9 下）。**每多一条只偏一点点，所以它撑过了一条和两条两种版式才炸**，
#: 与「已获得奖励」页贴着奖励格取锚点、与双倍奖励按钮差 0.0003 是同一类。
#:
#: 带的下沿 0.68 卡在两簇之间：洗炼页自己那对「替换/洗炼」按钮在 y 0.691~0.747
#: （它们同样是左青右金、同样左右对称，**光靠几何分不开**），而弹框最高的一版
#: （三条）下沿是 0.650，中间空着 0.041。**「最多三条」是游戏定死的**——特效
#: 面板本来就只有三行（`EFFECT_ROW_REGIONS_*`），弹框列的正是这一次洗出来的
#: 那几条，长不过三行。
#:
#: 弹框开着时那对页面按钮其实已经被压暗滤掉了（实测这条带外一个色块都不剩），
#: 但**判据是带，不是压暗**：模板匹配对亮度线性变化免疫那一课在这里的反面是
#: ——颜色判据对压暗敏感，好用，可一旦哪天弹框变半透明就没了，而带是几何的。
_HIT_DIALOG_BAND = Region(0.05, 0.50, 0.90, 0.18)

#: 按钮色块最小面积（占整帧的比例）。实测两颗按钮各约 0.0155，而带内最大的
#: 干扰色块（洗炼页右下角那块金色）只有 0.0063。
_HIT_BUTTON_MIN_AREA = 0.008


@dataclass(frozen=True)
class HitDialogSnapshot:
    """出特效弹框这一帧量到的两颗按钮。认不出就是 None，调用方不许盲点。"""

    cancel_point: tuple[int, int] | None = None
    confirm_point: tuple[int, int] | None = None


def _largest_blob(mask: np.ndarray) -> tuple[int, int, int, int, int] | None:
    """最大的一块连通区域，返回 `(x, y, w, h, 面积)`（像素，相对掩码原点）。"""
    count, _labels, stats, _cent = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), 8
    )
    best = None
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        if best is None or area > best[4]:
            best = (int(x), int(y), int(w), int(h), int(area))
    return best


def detect_hit_dialog(frame: Image.Image) -> HitDialogSnapshot:
    """出特效弹框上「取消」「确认」两颗按钮的落点。

    **只该在 `REFORGE_HIT_DIALOG` 页上调用**，与 `ReforgeDetector.detect` 同一条
    纪律。不过这一支自带一道闸：两颗按钮要同时量得到、左青右金、高度一致，
    三条都成立才给坐标——洗炼页上带内只有零星金色、没有青色，因此天然给不出。
    """
    reference = _to_reference(frame)
    scale_x = frame.width / reference.width
    scale_y = frame.height / reference.height

    left, top, right, bottom = _HIT_DIALOG_BAND.to_pixels(*reference.size)
    band = np.asarray(reference.crop((left, top, right, bottom))).astype(int)
    red, green, blue = band[:, :, 0], band[:, :, 1], band[:, :, 2]
    #: 取消是青绿底、确认是金底，两者在 RGB 上分得很开，不必绕到 HSV。
    青 = (green > 150) & (blue > 140) & (red < 170) & (green - red > 25)
    金 = (red > 200) & (green > 150) & (blue < 120) & (red - blue > 90)

    最小面积 = _HIT_BUTTON_MIN_AREA * reference.width * reference.height
    取消 = _largest_blob(青)
    确认 = _largest_blob(金)
    if 取消 is None or 确认 is None:
        return HitDialogSnapshot()
    if 取消[4] < 最小面积 or 确认[4] < 最小面积:
        return HitDialogSnapshot()

    def 中心(blob):
        x, y, w, h, _area = blob
        return left + x + w // 2, top + y + h // 2

    取消点 = 中心(取消)
    确认点 = 中心(确认)
    if 取消点[0] >= 确认点[0]:
        # 左青右金是这个弹框的固定长相；对不上说明量到的不是它。
        return HitDialogSnapshot()
    if abs(取消点[1] - 确认点[1]) > reference.height * 0.01:
        return HitDialogSnapshot()

    def 换算(point):
        return int(point[0] * scale_x), int(point[1] * scale_y)

    return HitDialogSnapshot(cancel_point=换算(取消点), confirm_point=换算(确认点))


def _name_score(matcher: TemplateMatcher, name: str,
                blocks: tuple[Region, ...], name_image: Image.Image) -> float:
    """这一行名字与 `name` 那份模板有多像：**逐个墨块比，取最低分**。

    最低分而不是平均分：共通的墨块（中括号、共用的那个字）本来就会拿满分，
    平均会把它们的分数摊给不同的字。判据要回答的是「有没有哪个字对不上」。
    """
    if not blocks:
        # 纵深防御：模板整个没有墨（不该发生）时不许静默拿满分。
        return 0.0
    worst = 1.0
    for index, block in enumerate(blocks):
        detection = matcher.match(name_image, _block_key(name, index), block, threshold=0.0)
        worst = min(worst, detection.score if detection is not None else 0.0)
    return worst


def _match_effect_name(matcher: TemplateMatcher, effect_names: tuple[str, ...],
                        name_blocks: dict[str, tuple[Region, ...]],
                        name_image: Image.Image) -> str | None:
    """名字块比对所有已知特效模板，过分数线且领先次高分才返回名字。

    与 `UpgradeCardDetector._match` 同一套逻辑，但**分数由 `_name_score` 逐块
    算出来**。领先次高分那道闸照旧留着，只是别指望它——库里只有一个模板时
    次高恒为 0，它完全不介入，真正挡住「祝福装」的是绝对分那道闸（见
    `_NAME_MIN_SCORE` 上面的说明）。
    """
    best_name: str | None = None
    best_score = 0.0
    runner_up = 0.0
    for name in effect_names:
        score = _name_score(matcher, name, name_blocks.get(name, ()), name_image)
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


def _split_material_row(frame: Image.Image) -> tuple[list, list]:
    """把材料行切成 `(拥有量字形, 花费字形)`，切不出来就给两个空表。

    **靠位置关系，不靠绝对边界**（理由见 `MATERIAL_ROW_REGION` 上方那张表）：

    1. 绿色掩码切出来的字形里，末尾那一组是拥有量——图标那个假字形与首位数字
       之间空 8~15px，数字之间只空 2~3px，按 `_MATERIAL_ICON_GAP` 分组就甩掉了；
    2. 暗色掩码切出来的、位于拥有量右边的第一个字形是**斜杠**，丢掉；
    3. 斜杠右边剩下的全是花费。

    第 2 步成立的依据是 `拥有量/花费` 这个格式本身，与两侧各有几位数无关——
    这正是原先那两条绝对边界做不到的事。
    """
    rgb = np.asarray(frame.crop(MATERIAL_ROW_REGION.to_pixels(*frame.size)))
    green = _segment(rgb, green_digit_mask)
    dark = _segment(rgb, dark_digit_mask)
    if not green or not dark:
        return [], []

    owned: list = []
    for glyph in green:
        隔开 = owned and glyph.left - (owned[-1].left + owned[-1].image.shape[1]) > _MATERIAL_ICON_GAP
        if 隔开:
            owned = [glyph]  # 前面那一组是图标（或别的杂物），整组丢掉
        else:
            owned.append(glyph)

    右边界 = owned[-1].left + owned[-1].image.shape[1]
    右侧 = [glyph for glyph in dark if glyph.left >= 右边界]
    if not 右侧:
        # 连斜杠都没有——这一行多半根本不在画面上（强化页共用同一片坐标）。
        return [], []
    return owned, 右侧[1:]


#: `_split_material_row` 的两个取法，给 `_build_material_templates` 指明这批
#: 标注属于哪一半。写成两个具名函数而不是下标，是为了让调用处读得出来。
def 取拥有量(两半: tuple[list, list]) -> list:
    return 两半[0]


def 取花费(两半: tuple[list, list]) -> list:
    return 两半[1]


def _build_material_templates(
    samples: tuple[tuple[str, str], ...],
    取哪半,
    *,
    project_root: Path,
    expected_missing: tuple[str, ...] | None = None,
) -> dict[str, list]:
    """从材料行取材截图裁出字模。**缺字形不报错**——见模块说明「材料行」一节，
    读不出就是读不出，不猜（与 `mine_detector._build_quota_templates` 同一条）。

    与 `TextRecognizer.build()` 不同：那边为战斗页数字要求 0~9 全覆盖、
    缺一个就报错，因为那是唯一一套通用数字模板；这里是专用给材料行的窄字模，
    覆盖不全是已知且被记录的事实，不该让程序连门都进不去。

    `expected_missing` 给出时会核对「实际切出来缺的数字」与登记的常量
    （`MATERIAL_OWNED_MISSING_DIGITS`/`MATERIAL_COST_MISSING_DIGITS`）是否一致，
    不一致就报错——与 `InviteLayerReader.build()` 里 `missing != MISSING_DIGITS`
    同一条：取材样本改了、这两个常量却没跟着改，不该悄悄流到 `--check`/界面
    去报一份过时的缺口清单。
    """
    templates: dict[str, list] = {}
    for relative_path, label in samples:
        path = project_root / relative_path
        with Image.open(path) as source:
            frame = _to_reference(source.convert("RGB"))
        # **取材与识别走同一条切分**：切法一旦分成两份，字模就是按 A 切的、
        # 识别是按 B 切的，分数会莫名其妙地低而看不出原因。
        glyphs = 取哪半(_split_material_row(frame))
        if len(glyphs) != len(label):
            raise ValueError(
                f"材料行字模切分与标注不符：{relative_path} 标注「{label}」"
                f"（{len(label)} 位），实际切出 {len(glyphs)} 个字形"
            )
        for digit, glyph in zip(label, glyphs):
            templates.setdefault(digit, []).append(_normalize(glyph.image))

    if expected_missing is not None:
        missing = tuple(sorted({str(d) for d in range(10)} - templates.keys()))
        if missing != tuple(sorted(expected_missing)):
            raise ValueError(
                f"材料行字模缺口对不上：实际缺 {missing}，登记的是 {expected_missing}"
                "——取材样本改了这两处常量没跟着改"
            )
    return templates


#: 领先次高分门槛，见模块说明「材料行」一节的实测依据。只加在材料行两个读数器
#: 上，不改 `TextRecognizer._match` 的全局行为——那个方法被难度层、邀请层数、
#: 体力、钻石等一堆已验证过的现有读数点共用。
_MATERIAL_MIN_LEAD = 0.15


class _MaterialDigitRecognizer(TextRecognizer):
    """材料行专用：在 `TextRecognizer` 的基础上加两道材料行才需要的闸。

    - **领先次高分**：只卡绝对分（`DEFAULT_MATCH_THRESHOLD`）不够，见模块说明。
      与 `_match_effect_name` 的 `_NAME_MIN_LEAD` 同一条道理，写法却不同——那边
      只有一个模板可比，这里要在 0~9 里挑最大的两个。
    - **字形数量校验**（可选，`valid_digit_counts`）：只给花费那半用，处置
      Important 5——`MATERIAL_COST_VALID_DIGIT_COUNTS` 上方注释有完整说明。
    """

    def __init__(
        self,
        *,
        templates: dict[str, list],
        mask,
        min_lead: float = _MATERIAL_MIN_LEAD,
        threshold: float = DEFAULT_MATCH_THRESHOLD,
        valid_digit_counts: tuple[int, ...] | None = None,
    ) -> None:
        super().__init__(templates=templates, mask=mask, threshold=threshold)
        self._min_lead = min_lead
        self._valid_digit_counts = valid_digit_counts

    def read_glyphs(self, glyphs: list) -> int | None:
        """读一串已经切好的字形。

        **切分不再由读取器自己做**：材料行两个数共用一次切分（`_split_material_row`），
        谁是拥有量、谁是花费由斜杠的位置决定，而不是各自裁一条绝对区域。
        """
        if not glyphs:
            return None
        if (
            self._valid_digit_counts is not None
            and len(glyphs) not in self._valid_digit_counts
        ):
            # 切出来的字形数量本身就不在已验证范围内，见
            # `MATERIAL_COST_VALID_DIGIT_COUNTS` 上方的说明。
            return None

        digits = []
        for glyph in glyphs:
            digit = self._match(glyph.image)
            if digit is None:
                return None
            digits.append(digit)
        return int("".join(digits))

    def _match(self, glyph: np.ndarray) -> str | None:
        """**先按数字取该数字全部模板里的最高分，再拿这些「每个数字一个分」去比
        领先量**——这一步不能反过来。若不先按数字聚合，同一个数字的第二份模板
        （分数比第一份略低）会被误当成「次高的另一个候选」，把 `runner_up` 顶
        到接近 `best_score`，于是同一个数字自己跟自己比出一个假的小领先量，
        真正的数字反而被判定「领先不够」而读不出——这是本轮修复过程中先撞上的
        一个真实 bug，用来提醒往后别把「候选」的粒度搞错。
        """
        normalized = _normalize(glyph)
        best_digit: str | None = None
        best_score = 0.0
        runner_up = 0.0
        for digit, templates in self._templates.items():
            score = max(
                float(cv2.matchTemplate(normalized, template, cv2.TM_CCOEFF_NORMED).max())
                for template in templates
            )
            if score > best_score:
                runner_up = best_score
                best_digit, best_score = digit, score
            elif score > runner_up:
                runner_up = score

        if best_digit is None or best_score < self._threshold:
            return None
        if best_score - runner_up < self._min_lead:
            # 没有一个候选明显甩开其他候选——很可能是没有字模的数字撞上了
            # 某个已知数字，宁可读不出也不猜（见模块说明的 18885 实测教训）。
            return None
        return best_digit


class ReforgeDetector:
    """洗炼页这一帧看见了什么。"""

    def __init__(
        self, *, effect_root: Path | None = None, shot_root: Path | None = None
    ) -> None:
        self._effect_names = effect_catalog.available_effects(effect_root)
        self._matcher = TemplateMatcher()
        root = effect_root if effect_root is not None else effect_catalog.DEFAULT_EFFECT_ROOT
        #: `{特效名: 该模板切出来的墨块区域}`。逐块比对用，见 `_name_score`。
        self._name_blocks: dict[str, tuple[Region, ...]] = {}
        for name in self._effect_names:
            path = Path(root) / f"{name}.png"
            with Image.open(path) as image:
                template = image.convert("RGB")
            self._matcher.register(name, template)
            blocks = _ink_blocks(template)
            self._name_blocks[name] = blocks
            for index, block in enumerate(blocks):
                self._matcher.register(
                    _block_key(name, index),
                    template.crop(block.to_pixels(*template.size)),
                )

        material_root = shot_root if shot_root is not None else _PROJECT_ROOT
        self._owned_reader = _MaterialDigitRecognizer(
            templates=_build_material_templates(
                _MATERIAL_OWNED_SAMPLES,
                取拥有量,
                project_root=material_root,
                expected_missing=MATERIAL_OWNED_MISSING_DIGITS,
            ),
            mask=green_digit_mask,
        )
        self._cost_reader = _MaterialDigitRecognizer(
            templates=_build_material_templates(
                _MATERIAL_COST_SAMPLES,
                取花费,
                project_root=material_root,
                expected_missing=MATERIAL_COST_MISSING_DIGITS,
            ),
            mask=dark_digit_mask,
            valid_digit_counts=MATERIAL_COST_VALID_DIGIT_COUNTS,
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
            name = _match_effect_name(
                self._matcher, self._effect_names, self._name_blocks, name_image
            )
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

        拥有字形, 花费字形 = _split_material_row(reference)
        material_owned = self._owned_reader.read_glyphs(拥有字形)
        material_cost = self._cost_reader.read_glyphs(花费字形)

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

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

import numpy as np
from PIL import Image

from wechat_helper.policy.reforge_policy import ReforgeSnapshot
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


class ReforgeDetector:
    """洗炼页这一帧看见了什么。"""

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

        return ReforgeSnapshot(
            selected_slot=selected,
            auto_checked=auto_checked,
            slot_points={name: 落点(region) for name, region in SLOT_REGIONS.items()},
            auto_point=落点(AUTO_CHECK_REGION),
            reforge_point=落点(REFORGE_BUTTON_REGION),
            replace_point=落点(REPLACE_BUTTON_REGION),
        )

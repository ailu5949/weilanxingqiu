# -*- coding: utf-8 -*-
"""洗炼页的识别。只产出数据，不做任何判定——判定在 `policy/reforge_policy`。

**认选中部位靠黄色角框，不认装备名**：那是中文艺术字（「彩虹皇冠」「彩虹戒指」），
程序没有中文 OCR。

**自动洗炼的勾选框只取方块，不含右边那四个字**：字对两种状态完全一样，带上只会
稀释差异，与矿区按钮「刻意不含下方文字」同一条。

**裁与比都在参考尺度 598×1116 上**，识别器自己缩。星级模板那次正是栽在
「此前每张取材图都是 598~600 宽，漏洞看不出来」上，而这里手上的截图是 561×1040。
"""
from __future__ import annotations

import unittest
from pathlib import Path

from PIL import Image

from wechat_helper.reforge_detector import (
    MATERIAL_COST_MISSING_DIGITS,
    MATERIAL_COST_REGION,
    MATERIAL_COST_VALID_DIGIT_COUNTS,
    MATERIAL_OWNED_MISSING_DIGITS,
    MATERIAL_OWNED_REGION,
    ReforgeDetector,
    _MaterialDigitRecognizer,
    _build_material_templates,
    _MATERIAL_OWNED_SAMPLES,
    _MATERIAL_MIN_LEAD,
    _PROJECT_ROOT,
    material_missing_digits,
)
from wechat_helper.text_recognizer import TextRecognizer, green_digit_mask, dark_digit_mask

_截图 = Path("用户游戏截图/装备洗炼")


def _读(名字: str):
    with Image.open(_截图 / 名字) as image:
        frame = image.convert("RGB")
    return ReforgeDetector().detect(frame)


class 选中部位Tests(unittest.TestCase):
    """六张不同截图，选中的是六个不同部位——这就是留出验证（六个部位全覆盖）。"""

    def test_六张图各认出各自选中的那一个(self):
        for 名字, 部位 in (
            ("04洗炼页面.png", "皇冠"),
            ("银币装示例.png", "号角"),
            ("ScreenShot_2026-08-11_151818_460.png", "戒指"),
            ("ScreenShot_2026-08-11_151842_877.png", "靴子"),
            ("ScreenShot_2026-08-11_151758_636.png", "项链"),
            ("ScreenShot_2026-08-11_151852_174.png", "铠甲"),
        ):
            with self.subTest(名字=名字):
                self.assertEqual(_读(名字).selected_slot, 部位)

    def test_六个部位都给出落点(self):
        快照 = _读("04洗炼页面.png")
        self.assertEqual(
            set(快照.slot_points),
            {"项链", "戒指", "皇冠", "号角", "靴子", "铠甲"},
        )

    def test_落点按从左到右排(self):
        点 = _读("04洗炼页面.png").slot_points
        横坐标 = [点[名][0] for 名 in ("项链", "戒指", "皇冠", "号角", "靴子", "铠甲")]
        self.assertEqual(横坐标, sorted(横坐标))


class 自动洗炼勾选Tests(unittest.TestCase):
    def test_没勾时判False(self):
        self.assertIs(_读("04洗炼页面.png").auto_checked, False)

    def test_勾上时判True(self):
        self.assertIs(_读("银币装示例.png").auto_checked, True)


class 落点Tests(unittest.TestCase):
    def test_三个按钮都有落点(self):
        快照 = _读("04洗炼页面.png")
        self.assertIsNotNone(快照.auto_point)
        self.assertIsNotNone(快照.reforge_point)
        self.assertIsNotNone(快照.replace_point)

    def test_洗炼在右替换在左(self):
        快照 = _读("04洗炼页面.png")
        self.assertLess(快照.replace_point[0], 快照.reforge_point[0])


class 尺度Tests(unittest.TestCase):
    def test_原生尺寸与缩放后结论一致(self):
        # 识别器自己缩到 598×1116，所以喂什么尺寸都该得出同一个部位。
        # 星级模板那次的教训：漏了这一步时，561 宽下判错、598 宽下判对。
        with Image.open(_截图 / "银币装示例.png") as image:
            原图 = image.convert("RGB")
        缩放 = 原图.resize((598, 1116), Image.LANCZOS)
        自动 = ReforgeDetector()
        self.assertEqual(自动.detect(原图).selected_slot, 自动.detect(缩放).selected_slot)


class 特效条数Tests(unittest.TestCase):
    """条数靠数粉色徽章，与名字模板齐不齐无关。"""

    def test_洗炼前三条洗炼后一条(self):
        快照 = _读("ScreenShot_2026-08-11_151818_460.png")
        self.assertEqual(快照.before.count, 3)
        self.assertEqual(快照.after.count, 1)

    def test_洗炼前一条洗炼后是空的(self):
        快照 = _读("银币装示例.png")
        self.assertEqual(快照.before.count, 1)
        self.assertTrue(快照.before.present)
        self.assertFalse(快照.after.present)
        self.assertEqual(快照.after.count, 0)

    def test_洗炼前两条洗炼后是空的(self):
        快照 = _读("ScreenShot_2026-08-11_151842_877.png")
        self.assertEqual(快照.before.count, 2)
        self.assertFalse(快照.after.present)

    def test_两边都是三条(self):
        快照 = _读("04洗炼页面.png")
        self.assertEqual(快照.before.count, 3)


class 材料行Tests(unittest.TestCase):
    """材料行身兼两职：既是刹车，也是「在不在洗」的心跳。

    它读不出等于两件事同时失明——所以这几条不是可选项。
    """

    def test_三张截图的拥有量与花费都读得出(self):
        for 名字, 拥有, 花费 in (
            ("04洗炼页面.png", 19885, 430),
            ("ScreenShot_2026-08-11_151818_460.png", 19885, 438),
            ("银币装示例.png", 15869, 1194),
        ):
            with self.subTest(名字=名字):
                快照 = _读(名字)
                self.assertEqual(快照.material_owned, 拥有)
                self.assertEqual(快照.material_cost, 花费)

    def test_四位数的花费也读得出(self):
        # 内容居中，位数一多整体会移位——与波次胶囊那次同一个坑。
        self.assertEqual(_读("银币装示例.png").material_cost, 1194)

    def test_原生尺寸与缩放后读到同一个数(self):
        with Image.open(_截图 / "04洗炼页面.png") as image:
            原图 = image.convert("RGB")
        缩放 = 原图.resize((598, 1116), Image.LANCZOS)
        自动 = ReforgeDetector()
        self.assertEqual(
            自动.detect(原图).material_owned, 自动.detect(缩放).material_owned
        )

    def test_额外留出截图同样读得出(self):
        # 复核轮加的领先次高分门槛（`_MATERIAL_MIN_LEAD`）必须不影响任何一张
        # 已知截图的正例——这六张不是字模来源（见 `_MATERIAL_OWNED_SAMPLES`/
        # `_MATERIAL_COST_SAMPLES`），是真正的留出验证，数值取自报告里的实测表。
        for 名字, 拥有, 花费 in (
            ("ScreenShot_2026-08-11_151826_713.png", 19885, 430),
            ("05对应位置装备洗炼前先勾选自动洗炼.png", 15869, 502),
            ("ScreenShot_2026-08-11_151852_174.png", 19885, 502),
            ("ScreenShot_2026-08-11_151903_166.png", 19885, 502),
            ("ScreenShot_2026-08-11_151842_877.png", 19885, 438),
            ("ScreenShot_2026-08-11_151833_414.png", 19885, 1194),
        ):
            with self.subTest(名字=名字):
                快照 = _读(名字)
                self.assertEqual(快照.material_owned, 拥有)
                self.assertEqual(快照.material_cost, 花费)


class 材料行读不出Tests(unittest.TestCase):
    """材料行读不出的几支：读不出必须是 `None`，不能是一个「差不多」的数。

    评审 Critical 2/3 指出：先前只有正向路径测试，「读不出」一条都没有；
    Critical 1 指出拥有量字模实际只覆盖 `{1,5,6,8,9}`，缺 `{0,2,3,4,7}`，
    随机五位数命中缺口的概率不是小概率事件。这里补的就是这几支。
    """

    def test_材料行不在画面上时两个数都是None(self):
        # 强化页与洗炼页共用底部区域坐标体系，但强化页压根没有材料行——
        # 那个区域裁出来的要么是空白要么是别的内容，两套颜色掩码都不该
        # 在这种画面上凑出一个自信的数字。
        快照 = _读("03强化页.png")
        self.assertIsNone(快照.material_owned)
        self.assertIsNone(快照.material_cost)

    def test_未覆盖数字返回None不猜(self):
        # 模拟「9 缺字模」的情形（当前拥有量真实缺的是 0/2/3/4/7，这里用移除
        # 已有模板的办法制造一个同性质的缺口，不依赖还没出现过的截图）。
        # `04洗炼页面.png` 的拥有量是 19885，含数字 9。
        完整模板 = _build_material_templates(
            _MATERIAL_OWNED_SAMPLES,
            MATERIAL_OWNED_REGION,
            green_digit_mask,
            project_root=_PROJECT_ROOT,
        )
        缺9模板 = {digit: t for digit, t in 完整模板.items() if digit != "9"}

        with Image.open(_截图 / "04洗炼页面.png") as image:
            frame = image.convert("RGB").resize((598, 1116), Image.LANCZOS)

        # 先证明「问题真实存在」：只卡绝对分（没有领先次高分门槛）的普通
        # `TextRecognizer` 会把缺字模的 9 认成 8，吐出一个自信的错数
        # 18885——这正是 Critical 2 描述的危险，不是假设。
        无门槛读取器 = TextRecognizer(templates=缺9模板, mask=green_digit_mask)
        self.assertEqual(无门槛读取器.read_int(frame, MATERIAL_OWNED_REGION), 18885)

        # 加了领先次高分门槛的材料行专用读取器必须拒绝这个猜测，返回 None。
        带门槛读取器 = _MaterialDigitRecognizer(
            templates=缺9模板, mask=green_digit_mask, min_lead=_MATERIAL_MIN_LEAD
        )
        self.assertIsNone(带门槛读取器.read_int(frame, MATERIAL_OWNED_REGION))

    def test_一个读得出另一个读不出时互不影响(self):
        # 拥有量与花费是两个独立的 TextRecognizer 实例，各自的模板互不干扰。
        # 这里只破坏花费那半（去掉数字 0，它出现在 430 与 502 里），拥有量
        # 的模板保持完整，验证两者互不影响。
        自动 = ReforgeDetector()
        完整花费模板 = 自动._cost_reader._templates
        缺0花费模板 = {digit: t for digit, t in 完整花费模板.items() if digit != "0"}
        自动._cost_reader = _MaterialDigitRecognizer(
            templates=缺0花费模板,
            mask=dark_digit_mask,
            min_lead=_MATERIAL_MIN_LEAD,
            valid_digit_counts=MATERIAL_COST_VALID_DIGIT_COUNTS,
        )

        with Image.open(_截图 / "04洗炼页面.png") as image:
            frame = image.convert("RGB")
        快照 = 自动.detect(frame)
        self.assertEqual(快照.material_owned, 19885)  # 拥有量不受影响
        self.assertIsNone(快照.material_cost)  # 花费（430 含数字 0）读不出


class 材料行缺字形接口Tests(unittest.TestCase):
    """Task 12 要在 `--check`/诊断页/配置界面点名这类静默失效，需要一个能问的
    接口——照 `invite_layer_reader.MISSING_DIGITS`/`layers_without_glyphs` 的路数。
    """

    def test_material_missing_digits返回两组缺口(self):
        拥有缺口, 花费缺口 = material_missing_digits()
        self.assertEqual(拥有缺口, MATERIAL_OWNED_MISSING_DIGITS)
        self.assertEqual(花费缺口, MATERIAL_COST_MISSING_DIGITS)

    def test_声明的缺口与实际切出来的字模一致(self):
        # `ReforgeDetector()` 构造时会拿 `expected_missing` 与实际切出来的数字
        # 互相核对，构造不抛异常就说明两者当前是一致的——这条测试钉住的是
        # 「万一以后有人改了取材样本却忘了同步这两个常量，这里要红」。
        # 直接验证一遍缺口集合，语义更直白。
        自动 = ReforgeDetector()
        拥有缺口 = tuple(sorted({str(d) for d in range(10)} - 自动._owned_reader._templates.keys()))
        花费缺口 = tuple(sorted({str(d) for d in range(10)} - 自动._cost_reader._templates.keys()))
        self.assertEqual(拥有缺口, tuple(sorted(MATERIAL_OWNED_MISSING_DIGITS)))
        self.assertEqual(花费缺口, tuple(sorted(MATERIAL_COST_MISSING_DIGITS)))

    def test_常量对不上时构造函数当场报错(self):
        # 篡改期望缺口，证明 `_build_material_templates` 的自检确实在工作，
        # 不是一段死代码。
        with self.assertRaises(ValueError):
            _build_material_templates(
                _MATERIAL_OWNED_SAMPLES,
                MATERIAL_OWNED_REGION,
                green_digit_mask,
                project_root=_PROJECT_ROOT,
                expected_missing=("0", "1", "2"),  # 明知道是错的
            )


class 特效名字Tests(unittest.TestCase):
    """名字靠模板。目前库里只有「银币装」。"""

    def test_号角那张的洗炼前认出银币装(self):
        self.assertIn("银币装", _读("银币装示例.png").before.names)

    def test_留出图上也认出银币装(self):
        # `装备特效/银币装.png` 模板是从「银币装示例.png」裁出来的，那一张自比
        # 1.000 什么也证明不了。`ScreenShot_2026-08-11_151833_414.png` 是**另一
        # 个文件**（md5 不同，Task 3 当初就是拿它做留出验证的那一张），程序
        # 从没见过这张截图的像素，认出来才是真正的证据——而不是「等下一张截图」。
        快照 = _读("ScreenShot_2026-08-11_151833_414.png")
        self.assertIn("银币装", 快照.before.names)
        self.assertEqual(快照.before.count, 1)

    def test_没有银币装的那几张不会误认(self):
        for 名字 in (
            "04洗炼页面.png",
            "ScreenShot_2026-08-11_151818_460.png",
            "ScreenShot_2026-08-11_151842_877.png",
        ):
            with self.subTest(名字=名字):
                快照 = _读(名字)
                self.assertNotIn("银币装", 快照.before.names)
                self.assertNotIn("银币装", 快照.after.names)

    def test_认不出名字的行仍然计进条数(self):
        # 「狂暴射手」「竞技增伤」「全职战队」都没有模板，但条数必须是 3。
        快照 = _读("04洗炼页面.png")
        self.assertEqual(快照.before.count, 3)
        self.assertEqual(快照.before.names, frozenset())

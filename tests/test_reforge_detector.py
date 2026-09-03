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
    HitDialogSnapshot,
    MATERIAL_COST_MISSING_DIGITS,
    MATERIAL_COST_VALID_DIGIT_COUNTS,
    MATERIAL_OWNED_MISSING_DIGITS,
    ReforgeDetector,
    detect_hit_dialog,
    _MaterialDigitRecognizer,
    _build_material_templates,
    _split_material_row,
    _MATERIAL_OWNED_SAMPLES,
    _MATERIAL_MIN_LEAD,
    _PROJECT_ROOT,
    material_missing_digits,
    取拥有量,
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

    def test_六位数拥有量带零也读得出(self):
        """实机 2026-08-18 12:57 的 `546290/502`——**拥有量那半原先没有 `0` 的字模**。

        表现是整轮洗炼空转：一位读不出，整个数就是 `None`，而材料行同时是刹车
        与心跳，读不出一律按「不够」处理，于是每一轮都在「进场→洗炼页签→这一轮
        做完了」之间打转。花费那半的 `502` 一直读得好好的——**两半是两套独立字模**，
        花费有 `0` 帮不了拥有量。
        """
        快照 = _读("ScreenShot_2026-08-18_125804_770.png")

        self.assertEqual(快照.material_owned, 546290)
        self.assertEqual(快照.material_cost, 502)

    def test_拥有量含三也读得出_而且是留出验证(self):
        """`3` 是拥有量那半最后一个缺口，**建字模用 507366 那张、验证用另一张**。

        取材图上的分数全是自比，自比什么也证明不了——星级模板那次的教训一字不差。
        545238 是同一天另一屏（`ScreenShot_2026-08-18_132908_185.png`），没参与
        建模板，数值也不同，它读对了才说明这张 `3` 真的能用。
        """
        self.assertEqual(_读("ScreenShot_2026-08-18_132908_185.png").material_owned, 545238)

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

    def test_六位数拥有量把整组往右推_两个数仍然各读各的(self):
        """实机 2026-08-16 01:23:52：`268155/502` 整行读不出，洗炼一轮空转。

        两个数原先各占一条**绝对像素边界**（拥有量 x313~377、花费 x380~422），
        而这一行是**居中**的：拥有量从 5 位变 6 位，整组往右推 ——
        - 斜杠从 x375~379 挪到 x381~385，**整个落进了花费那条区域**，被当成
          一个字形（5×16px，长宽比 0.31，`_segment` 的过滤器挡不住），花费
          于是切出 4 个字形却认不出，返回 `None`；
        - 拥有量末位从 x372 挪到 x378，被右边界 377 切掉一列。

        现在改成**一条区域读到底，靠斜杠动态切分**：斜杠就是拥有量右边第一个
        暗色字形，它左边的绿色字形是拥有量、右边的是花费。位置关系由
        `拥有量/花费` 这个格式本身保证，不依赖任何一侧的位数。
        """
        for 名字, 拥有, 花费 in (
            ("洗炼268155-502.png", 268155, 502),
            ("ScreenShot_2026-08-16_012534_572.png", 268155, 502),
        ):
            with self.subTest(名字=名字):
                快照 = _读(名字)
                self.assertEqual(快照.material_owned, 拥有)
                self.assertEqual(快照.material_cost, 花费)

    def test_带4带7带6的那一屏也读得出(self):
        """实机 2026-08-17 02:11:55：`419794/526` 整行读不出，洗炼又空转一轮。

        **切分是对的**（当场切出 6 个 + 3 个字形，与两个数的位数一一对应），
        读出来的是 `?19?9?` 与 `52?`——三个问号是 `4`/`7`/`4`，一个是 `6`，
        **全都是当时没有字模的数字**。这不是位置问题，是覆盖问题：昨天补完
        `2` 之后拥有量仍缺 `{0,3,4,7}`、花费仍缺 `{6,7}`，而这一屏一次撞上三个。

        补完之后拥有量只剩 `{0,3}`、花费只剩 `{7}`。**这两个缺口仍然是真的会
        读不出**，不是「大概率没事」——见 `material_missing_digits()`。
        """
        快照 = _读("ScreenShot_2026-08-17_021252_180.png")
        self.assertEqual(快照.material_owned, 419794)
        self.assertEqual(快照.material_cost, 526)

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
            取拥有量,
            project_root=_PROJECT_ROOT,
        )
        缺9模板 = {digit: t for digit, t in 完整模板.items() if digit != "9"}

        with Image.open(_截图 / "04洗炼页面.png") as image:
            frame = image.convert("RGB").resize((598, 1116), Image.LANCZOS)
        字形 = 取拥有量(_split_material_row(frame))

        # 加了领先次高分门槛的材料行专用读取器必须拒绝这个猜测，返回 None。
        带门槛读取器 = _MaterialDigitRecognizer(
            templates=缺9模板, mask=green_digit_mask, min_lead=_MATERIAL_MIN_LEAD
        )
        self.assertIsNone(带门槛读取器.read_glyphs(字形))

        # **但这道闸挡不挡得住缺字模，取决于「库里还剩什么」——不是它自己的性质。**
        #
        # 实机 2026-08-16：拥有量当时缺 `2`，库里也还没有 `7`，于是 `2` 对着 `1`
        # 拿到 0.631、领先次高 +0.401，两道闸一起放行，268155 被读成 168155。
        # 2026-08-17 补进 `4`/`7` 之后，同一个 `2` 的前两名变成 `1`=0.598、
        # `7`=0.517，领先只剩 +0.081，这才被门槛拦下来。
        #
        # 结论**不是「现在安全了」**：拦住它的是「候选里恰好有个形状也接近的」，
        # 而那取决于库里已经有什么，不是我们控制得了的。**缺口只能靠补字模来填**
        # ——`material_missing_digits()` 报出来的那几个数字仍然会读错或读不出。
        缺2模板 = {digit: t for digit, t in 完整模板.items() if digit != "2"}
        with Image.open(_截图 / "洗炼268155-502.png") as image:
            六位帧 = image.convert("RGB").resize((598, 1116), Image.LANCZOS)
        缺2读取器 = _MaterialDigitRecognizer(
            templates=缺2模板, mask=green_digit_mask, min_lead=_MATERIAL_MIN_LEAD
        )
        self.assertIsNone(缺2读取器.read_glyphs(取拥有量(_split_material_row(六位帧))))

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

    def test_拥有量十个数字全有字模了(self):
        """缺口是**逐个数字**报出来的，补上一个就要跟着划掉一个。

        不跟着改的话 `_build_material_templates` 会当场报错（取材样本与这个常量
        互相核对），这条测试只是把「现在还缺什么」写成一句人看得懂的话。
        """
        self.assertEqual((), MATERIAL_OWNED_MISSING_DIGITS)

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
                取拥有量,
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

    def test_祝福装不会被认成银币装(self):
        """实机 2026-08-18 15:55:16 的正身：洗出来的是「祝福装」，程序点了替换。

        两个名字共用中括号、共用最后那个「装」字，整块比对因此有 0.86 分——
        而门槛 0.75 是拿**四字**特效当负例定的（0.48~0.58），那批负例里
        「字数」这一维恰好没变过，与「已获得奖励」页三张取材图**碰巧全是六行**
        一字不差。库里只有一份模板时领先次高分那道闸完全不介入（次高恒为 0），
        绝对分因此是唯一一道闸——而它当时是错的。

        **代价不对称**：认错会拿一条不想要的特效去点「替换」，把装备上原有的
        那条**不可逆**地换掉；认不出只是继续烧材料。所以宁可认不出。
        """
        快照 = _读("ScreenShot_2026-08-18_155608_164.png")
        self.assertEqual(快照.before.count, 1, "粉色徽章数不受名字模板影响")
        self.assertNotIn("银币装", 快照.before.names)

    def test_换个客户区尺寸银币装照样认得出(self):
        """逐块比对不能把正例一起挡掉。

        手上两张银币装截图都是 561x1040，缩放到参考尺度后像素完全一致
        （自比 1.000），单看它们证明不了这条判据经不经得起重采样。
        """
        with Image.open(_截图 / "银币装示例.png") as image:
            原图 = image.convert("RGB")
        for 尺寸 in ((563, 1081), (598, 1116), (480, 890), (700, 1298)):
            with self.subTest(尺寸=尺寸):
                快照 = ReforgeDetector().detect(原图.resize(尺寸, Image.LANCZOS))
                self.assertIn("银币装", 快照.before.names)

    def test_认不出名字的行仍然计进条数(self):
        # 「狂暴射手」「竞技增伤」「全职战队」都没有模板，但条数必须是 3。
        快照 = _读("04洗炼页面.png")
        self.assertEqual(快照.before.count, 3)
        self.assertEqual(快照.before.names, frozenset())


#: 出特效弹框的三张实机截图，以及框里列了几条特效。**弹框会随条数长高**，
#: 这三张覆盖了 1/2/3 条——手上唯一一组「变的正是我原先假定不变的那一维」
#: 的样本。
_弹框截图 = (
    ("ScreenShot_2026-08-18_152851_309.png", 1),
    ("06勾选自动洗脸后点击洗炼会自动执行直到洗炼出特殊属性.png", 2),
    ("ScreenShot_2026-08-18_155549_898.png", 3),
)


def _像素(frame, point):
    return frame.getpixel(point)


class 出特效弹框按钮Tests(unittest.TestCase):
    """实机 2026-08-18 15:55:21~33 连点 9 下「取消」、弹框纹丝不动的正身。

    弹框高度跟着「当前：」下面列了几条特效走，每多一条整块往下长约 16 像素
    （561×1040 上），按钮跟着往下挪。而 `config/regions.json` 里登记的是
    **一条特效**那一版的位置，三条时点击落在按钮上沿之外——点得出去、日志
    照样 `executed`，游戏那边什么都没发生，于是每 1.5 秒再点一次，永不停手。
    与「加入按钮连点 11 下」「洗炼→取消死循环」是同一类。
    """

    def _读(self, 名字):
        with Image.open(_截图 / 名字) as image:
            frame = image.convert("RGB")
        return frame, detect_hit_dialog(frame)

    def test_三种条数都量得出两颗按钮(self):
        for 名字, 条数 in _弹框截图:
            with self.subTest(条数=条数):
                _, 快照 = self._读(名字)
                self.assertIsNotNone(快照.cancel_point, "取消没量出来")
                self.assertIsNotNone(快照.confirm_point, "确认没量出来")

    def test_落点确实踩在按钮上(self):
        """取消是青色按钮、确认是金色按钮，点到的那个像素得是那个颜色。"""
        for 名字, 条数 in _弹框截图:
            with self.subTest(条数=条数):
                frame, 快照 = self._读(名字)
                r, g, b = _像素(frame, 快照.cancel_point)
                self.assertTrue(
                    g > 150 and b > 140 and r < 170,
                    f"取消落点颜色不像青色按钮：{(r, g, b)}",
                )
                r, g, b = _像素(frame, 快照.confirm_point)
                self.assertTrue(
                    r > 200 and g > 150 and b < 120,
                    f"确认落点颜色不像金色按钮：{(r, g, b)}",
                )

    def test_条数越多按钮越靠下(self):
        """这条才是回归本身：落点必须跟着弹框长高一起走，不是一个固定值。"""
        高度 = []
        for 名字, _条数 in _弹框截图:
            frame, 快照 = self._读(名字)
            高度.append(快照.cancel_point[1] / frame.height)
        self.assertLess(高度[0], 高度[1])
        self.assertLess(高度[1], 高度[2])

    def test_三条特效时登记坐标本来就踩不到按钮(self):
        """记下为什么必须现量：那份登记坐标是照「一条特效」量的。

        它不是写错了——一条特效时它正中按钮，两条时还在按钮内（偏了不到半个
        按钮高），三条时正好差半个按钮高，落到上沿之外。**每多一条只偏一点点，
        所以它撑过了两种版式才炸**，与「双倍奖励按钮差 0.0003」一样是踩着线过。
        """
        import json

        登记 = json.loads(Path("config/regions.json").read_text(encoding="utf-8"))
        x, y, w, h = 登记["出特效弹框取消"]
        frame, 快照 = self._读("ScreenShot_2026-08-18_155549_898.png")
        点 = (int((x + w / 2) * frame.width), int((y + h / 2) * frame.height))
        r, g, b = _像素(frame, 点)
        self.assertFalse(
            g > 150 and b > 140 and r < 170,
            f"登记坐标居然踩在按钮上？{(r, g, b)}——那这条回归的成因就另有其人",
        )
        # 现量出来的那个点比它低了半颗按钮。
        self.assertGreater(快照.cancel_point[1] - 点[1], 20)

    def test_不是弹框的页面上什么都不给(self):
        """认不出就不给坐标。给了的话调用方会拿一个凭空的点去点洗炼页。"""
        for 名字 in ("04洗炼页面.png", "银币装示例.png"):
            with self.subTest(名字=名字):
                _, 快照 = self._读(名字)
                self.assertIsNone(快照.cancel_point)
                self.assertIsNone(快照.confirm_point)

    def test_两颗按钮左右分开而且高度一致(self):
        for 名字, 条数 in _弹框截图:
            with self.subTest(条数=条数):
                frame, 快照 = self._读(名字)
                self.assertLess(快照.cancel_point[0], 快照.confirm_point[0])
                self.assertLess(
                    abs(快照.cancel_point[1] - 快照.confirm_point[1]),
                    frame.height * 0.01,
                )

    def test_原生尺寸与缩放后结论一致(self):
        with Image.open(_截图 / "ScreenShot_2026-08-18_155549_898.png") as image:
            原图 = image.convert("RGB")
        基准 = detect_hit_dialog(原图)
        for 尺寸 in ((598, 1116), (480, 890)):
            with self.subTest(尺寸=尺寸):
                缩 = 原图.resize(尺寸, Image.LANCZOS)
                快照 = detect_hit_dialog(缩)
                self.assertIsNotNone(快照.cancel_point)
                self.assertAlmostEqual(
                    快照.cancel_point[1] / 尺寸[1],
                    基准.cancel_point[1] / 原图.height,
                    delta=0.01,
                )

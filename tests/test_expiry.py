# -*- coding: utf-8 -*-
"""有效期这道闸：**只在打包版生效，源码模式一句都不许改变行为**。

## 为什么值得写测试

这道闸的两种坏法方向相反，而且都很安静：

- **漏拦**——判据写成 `>=` 少一天、或者忘了在某条入口支路上接线，表现是「到期
  之后照样能用」，没人会去查；
- **误拦**——`is_frozen()` 那半漏掉的话，**源码模式与全套单元测试会在 2026-10-02
  那天集体开始报「需要更新」**。那一天没有任何代码改动，症状却是程序整个起不来，
  而排查会从最近的提交开始找——那里什么都没有。

所以下面既钉「到期要拦」，也钉「源码模式永远不拦」。后者是这个文件里最要紧的
一条：它保护的是开发本身。

## 边界为什么是次日才拦

使用者的原话是「有效期至 X」，含当天（拍板于 2026-08-24）。所以当天放行、
次日起拦。这一天的差别写成断言，免得日后有人「顺手」改成 `>=`。

## 有效期与「卡」的到期日是两件事

卡管的是「这个客户买到什么时候」（在软件「授权」页看），`EXPIRES_ON` 管的是
「这一版程序本身还能用到什么时候」——它认的是画面，游戏一更新旧版本就可能认错
东西。两者混为一谈的后果很具体：**有效期比年卡还短的话，买了年卡的客户会在
中途被告知需要更新**，而那正是发行说明里承诺的反面。所以另有一条下限测试。
"""
from __future__ import annotations

import importlib.util
import io
import re
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from wechat_helper import expiry

_ROOT = Path(__file__).resolve().parents[1]
_启动脚本 = _ROOT / "打包" / "启动.py"
_SPEC = _ROOT / "打包" / "助手.spec"


def _载入启动脚本():
    """按文件路径加载 `打包/启动.py`——它不是包内模块，import 不到。

    每次都重新加载：那个模块的 `main()` 会做延后 import，缓存下来的话，
    上一条用例打的补丁可能还粘在里面。
    """
    spec = importlib.util.spec_from_file_location("打包启动", _启动脚本)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class 到期判定Tests(unittest.TestCase):
    def setUp(self) -> None:
        # 判定的另一半是「现在跑的是打包版吗」，源码模式下恒为假——
        # 这几条要测的是日期那一半，所以先把打包版这一半按住。
        补丁 = mock.patch.object(expiry, "is_frozen", return_value=True)
        补丁.start()
        self.addCleanup(补丁.stop)

    def test_到期日就是_2027_10_09(self) -> None:
        """这个数要与发行说明里写给朋友的那一天一致，所以钉死它。

        别的版本号类断言刻意不钉具体值（免得每次发版都来改绿），这一条相反：
        它不是随版本走的实现细节，是对使用者的承诺。

        2026-10-01 那个旧值是**授权方案之前的临时日期**（使用者 2026-09-03 确认
        没有对任何客户承诺过），它比年卡还短。
        """
        self.assertEqual(date(2027, 10, 9), expiry.EXPIRES_ON)

    def test_到期当天仍可用(self) -> None:
        self.assertFalse(expiry.is_expired(expiry.EXPIRES_ON))

    def test_到期前一天可用(self) -> None:
        self.assertFalse(expiry.is_expired(expiry.EXPIRES_ON - timedelta(days=1)))

    def test_次日起拦下(self) -> None:
        self.assertTrue(expiry.is_expired(expiry.EXPIRES_ON + timedelta(days=1)))

    def test_很久以后照样拦(self) -> None:
        self.assertTrue(expiry.is_expired(expiry.EXPIRES_ON + timedelta(days=3650)))

    def test_不传日期时按今天算(self) -> None:
        self.assertEqual(expiry.is_expired(date.today()), expiry.is_expired())


class 有效期要覆盖最长卡期Tests(unittest.TestCase):
    """`EXPIRES_ON` 必须比最长的卡（年卡 365 天）更远。

    否则会出现「客户买了年卡，半年后程序说需要更新」——那正是发行说明里承诺的
    反面，而且**它不会被任何别的测试发现**：到期判定本身是对的，坏的是那个数
    与商品之间的关系。

    规则：每次发版把它设成**发版日 + 400 天**。多出来的 35 天是留给「卡在到期
    前几天买、程序在到期后几天才更新」这段重叠的。

    2026-10-01 那个旧值是授权方案之前的临时日期（使用者 2026-09-03 确认没有对
    任何客户承诺过）。

    **这条会随时间自然变红**——它就是提醒发版的那只闹钟：真到了「离今天不足
    一年」的那天，这一版也确实不该再发出去了。
    """

    def test_至少比今天晚一年(self) -> None:
        self.assertGreater(
            expiry.EXPIRES_ON, date.today() + timedelta(days=365),
            msg="有效期比年卡还短——买了年卡的客户会在中途被要求更新",
        )


class 源码模式Tests(unittest.TestCase):
    """**这一组比「到期要拦」更要紧**，见模块说明。"""

    def test_源码模式永不过期(self) -> None:
        with mock.patch.object(expiry, "is_frozen", return_value=False):
            self.assertFalse(expiry.is_expired(date(2030, 1, 1)))

    def test_判定真的问过是不是打包版(self) -> None:
        """断言「调过没有」而不是只看返回值：返回值靠日期也能凑对，
        而漏掉这一问的后果是全套测试在某一天集体变红。
        """
        with mock.patch.object(expiry, "is_frozen", return_value=False) as 问过吗:
            expiry.is_expired(date(2030, 1, 1))

        问过吗.assert_called()


class 文案Tests(unittest.TestCase):
    def test_抬头说的是正在更新(self) -> None:
        self.assertIn("更新", expiry.EXPIRY_MESSAGE)

    def test_明细带版本号并说清怎么办(self) -> None:
        """朋友报「我这版打不开」时，这一行就是他能直接念给你的东西。"""
        from wechat_helper.version import __version__

        明细 = expiry.update_notice()

        self.assertIn(__version__, 明细)
        self.assertIn("新版本", 明细)
        self.assertIn("覆盖", 明细)

    def test_提示里不许出现有效期那个日期(self) -> None:
        """**使用者拍板（2026-08-24）：不提示有效期到哪一天。**

        那个日期对使用者没有可操作性（知道了也只能来要新版本），而印出来等于
        把这道闸的判据直接告诉人——它本来就只是编译进 exe 的一个常量，别自己
        念出来。这一条钉在这里，免得日后有人「顺手把日期加回去更友好」。
        """
        全文 = expiry.EXPIRY_MESSAGE + expiry.update_notice()

        for 片段 in (
            f"{expiry.EXPIRES_ON:%Y-%m-%d}",
            f"{expiry.EXPIRES_ON:%Y年%m月%d日}",
            str(expiry.EXPIRES_ON.year),
            "有效期",
        ):
            self.assertNotIn(片段, 全文, f"提示里不该出现 {片段!r}")

    def test_印文案之前先切过_utf8(self) -> None:
        """这条支路跑在所有入口的第一行**之前**——它是打包版最早说话的地方。

        `--check` 当年那个 `UnicodeEncodeError` 就是这么来的：报告全部打印完了才
        崩在最后一行，看着像「检查完了但又报错」。这里的字今天在 GBK 里都有，
        但同一个坑不该靠「碰巧都有」躲过去。见 `wechat_helper.console`。
        """
        with mock.patch.object(expiry, "use_utf8_output") as 切编码:
            with redirect_stdout(io.StringIO()):
                expiry.notify_console()

        切编码.assert_called_once()

    def test_命令行支路印文案并给非零退出码(self) -> None:
        """退出码必须非 0：朋友那边可能是从脚本或快捷方式里跑的，
        0 会被当成「跑完了、没事」。
        """
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = expiry.notify_console()

        self.assertNotEqual(0, code)
        self.assertIn(expiry.EXPIRY_MESSAGE, buffer.getvalue())


class 弹框Tests(unittest.TestCase):
    def test_弹框炸了也不许放行(self) -> None:
        """Qt 起不来（缺 DLL、远程会话没有桌面）**不能变成「继续使用」**。

        这是这一段里唯一一处「异常沿着安全的方向倒」的地方：弹框显示失败只是少
        了一句提示，而放行等于有效期形同虚设。同一句话仍然印在控制台上——打包版
        是带控制台的，那是失败时唯一留得下的线索。
        """
        from wechat_helper.ui import expiry_notice

        with mock.patch.object(
            expiry_notice, "_show_box", side_effect=RuntimeError("没有桌面")
        ):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                with self.assertLogs(level="ERROR"):
                    code = expiry_notice.notify_gui()

        self.assertNotEqual(0, code)
        self.assertIn(expiry.EXPIRY_MESSAGE, buffer.getvalue())


class 发行说明Tests(unittest.TestCase):
    def test_发行说明里写着到期日(self) -> None:
        """**朋友必须提前知道这件事。**

        不写的话，到期那天他看到的是「程序突然打不开了」，第一反应是杀软拦了或者
        文件坏了——而那两个方向都查不到东西。这与项目里「静默失效必须说出来」
        是同一条：日期在代码里改了而文档没跟上，症状一模一样。
        """
        文本 = (_ROOT / "打包" / "发行说明.md").read_text(encoding="utf-8")

        self.assertIn(f"{expiry.EXPIRES_ON:%Y-%m-%d}", 文本)


class 打包入口Tests(unittest.TestCase):
    """接线在 `打包/启动.py`——**打包版专属入口，源码模式碰不到它**。

    这个文件此前一条测试都没有，而它恰恰是「仅打包版生效」这件事的实现所在。
    """

    def setUp(self) -> None:
        self.启动 = _载入启动脚本()

    def _跑(self, argv: list[str]) -> int:
        with mock.patch.object(sys, "argv", ["蔚蓝助手.exe", *argv]):
            return self.启动.main()

    def test_到期时命令行支路不跑自检(self) -> None:
        from wechat_helper import app

        with mock.patch.object(expiry, "is_expired", return_value=True):
            with mock.patch.object(app, "main") as 自检:
                buffer = io.StringIO()
                with redirect_stdout(buffer):
                    code = self._跑(["--check"])

        自检.assert_not_called()
        self.assertNotEqual(0, code)
        self.assertIn(expiry.EXPIRY_MESSAGE, buffer.getvalue())

    def test_到期时界面支路不开主窗口(self) -> None:
        """弹框那条支路**绝不能构造 MainWindow**：那会去读配置、注册热键，
        而这一刻的结论已经是「不许继续使用」。
        """
        from wechat_helper.ui import __main__ as 界面入口
        from wechat_helper.ui import expiry_notice

        with mock.patch.object(expiry, "is_expired", return_value=True):
            with mock.patch.object(界面入口, "main") as 开界面:
                with mock.patch.object(
                    expiry_notice, "notify_gui", return_value=3
                ) as 弹框:
                    code = self._跑([])

        开界面.assert_not_called()
        弹框.assert_called_once()
        self.assertEqual(3, code, "弹框的退出码要原样传出去")

    def test_没到期时命令行支路照旧转交(self) -> None:
        from wechat_helper import app

        with mock.patch.object(expiry, "is_expired", return_value=False):
            with mock.patch.object(app, "main", return_value=0) as 自检:
                self.assertEqual(0, self._跑(["--check"]))

        自检.assert_called_once_with(["--check"])

    def test_没到期时界面支路照旧打开(self) -> None:
        from wechat_helper.ui import __main__ as 界面入口

        with mock.patch.object(expiry, "is_expired", return_value=False):
            with mock.patch.object(界面入口, "main", return_value=0) as 开界面:
                self.assertEqual(0, self._跑([]))

        开界面.assert_called_once()


def _spec入口(spec文本: str) -> str:
    """从 spec 里抠出 `Analysis()` 的第一个参数——PyInstaller 的入口脚本。

    正则而不是执行那个文件：spec 里有 `raise SystemExit`（素材清单不存在时），
    还会去读 PROJECT_ROOT 下的一堆路径，跑一遍的代价和副作用都不划算。
    抠不出来就返回空串，让调用方红在「结构变了」这一条上——那同样需要人来看。
    """
    m = re.search(r"Analysis\(\s*\[(?P<入口>[^\]]*)\]", spec文本)
    return m.group("入口").strip() if m else ""


class 打包脚本Tests(unittest.TestCase):
    """**这道闸接在入口脚本上，而入口脚本是 spec 指定的。**

    上面 `打包入口Tests` 那一组全都直接加载 `打包/启动.py`，所以它们只证明
    「那个文件里的闸是好的」，证明不了「打出来的 exe 真的经过那个文件」。
    把 spec 的 `Analysis()` 改指到 `wechat_helper/app.py` 或
    `wechat_helper/ui/__main__.py`，这个文件里其余 20 条用例**一条都不会红**，
    而打出来的包里根本没有有效期——到期那天朋友那边照常能用，这边测试全绿，
    发行说明里写着的那一天就此与实际行为脱节。

    这与「版本号只有一份」是同一条：闸的**判定**只有一份（`expiry.py`），
    闸的**接线**也只能有一处（`打包/启动.py`），而 spec 是唯一指定接线的地方。
    """

    def test_打包入口就是接了闸的那个脚本(self) -> None:
        入口 = _spec入口(_SPEC.read_text(encoding="utf-8"))
        self.assertTrue(入口, f"没在 {_SPEC.name} 里认出 Analysis() 的入口参数")
        self.assertIn(
            "启动.py",
            入口,
            "打包入口必须是 打包/启动.py——有效期那道闸只接在它里面，"
            "换成别的入口等于打出一个永不过期的包，而全套测试照样是绿的",
        )


if __name__ == "__main__":
    unittest.main()

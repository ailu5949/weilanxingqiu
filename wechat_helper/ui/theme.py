# -*- coding: utf-8 -*-
"""浅色/深色两份颜色字典 + 一份 QSS 模板。

配色取自设计规范：朴素、信息密度高、无营销感。不用圆角卡片、不用渐变、不用
emoji、不用图标字体——这是个每天要盯着调参数的工具窗口，不是落地页。

正文用微软雅黑，**数字与路径用 Consolas**：等宽才好上下对齐比较，「800」和
「1600」在比例字体里宽度不同，扫一眼看不出哪个大。

本模块不 import 任何 Qt 符号，纯粹是字典与字符串拼接，可以单独测。
"""
from __future__ import annotations

#: 两套配色。键名与设计规范里的语义名一一对应，改配色只动这里。
PALETTES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#e9e8e5",
        "panel": "#fbfbfa",
        "panel2": "#f2f1ee",
        "head": "#e4e2de",
        "line": "#c9c7c1",
        "line2": "#e0ded9",
        "text": "#22221f",
        "dim": "#6e6c66",
        "accent": "#2f5d8a",
        "accentText": "#ffffff",
        "err": "#a8231d",
        "errBg": "#fbeceb",
        "input": "#ffffff",
        "btn": "#f0efec",
        "btnHover": "#e6e4e0",
        "rowAlt": "#f7f6f4",
        "knob": "#ffffff",
        "offSw": "#d6d4ce",
    },
    "dark": {
        "bg": "#171716",
        "panel": "#232322",
        "panel2": "#1e1e1d",
        "head": "#2a2a28",
        "line": "#3d3d39",
        "line2": "#2e2e2c",
        "text": "#e2e1dd",
        "dim": "#948f88",
        "accent": "#4a7fb5",
        "accentText": "#ffffff",
        "err": "#d9645d",
        "errBg": "#2c1c1b",
        "input": "#1a1a19",
        "btn": "#2c2c2a",
        "btnHover": "#353532",
        "rowAlt": "#282826",
        "knob": "#cfcec9",
        "offSw": "#42423e",
    },
}

#: 默认主题。跟随系统是可选项（`QStyleHints.colorScheme()`），但手动切换必须保留：
#: 挂机时窗口常年开着，深浅取决于当时环境光而不是系统设置。
DEFAULT_THEME = "light"

#: 基础字号 12.5px、表格行 ~27px、列表行 ~22px，都取自设计规范的紧凑行高。
#:
#: `*[invalid="true"]` 这条配合 `widget.setProperty("invalid", True)` +
#: `style().polish(widget)` 用：输入越界时把框标红。之所以走属性选择器而不是逐个
#: 控件改 styleSheet，是因为后者会覆盖掉整份 QSS，标红一次就把别的样式冲掉了。
_QSS_TEMPLATE = """
QWidget {{
    background: {bg};
    color: {text};
    font-family: 'Microsoft YaHei UI','Microsoft YaHei';
    font-size: 12.5px;
}}
QLabel[role="dim"] {{ color: {dim}; }}
QLabel[role="mono"] {{ font-family: Consolas,monospace; color: {dim}; }}
QLabel[role="monoText"] {{ font-family: Consolas,monospace; color: {text}; }}
QLabel[role="error"] {{ color: {err}; }}
QLabel[role="title"] {{ font-weight: 700; }}
/* 底栏那个「演练模式」标签。刻意**不用错误色**：演练模式是安全状态（不会真的点击、
   不消耗票），标红会让人以为出了问题。它是提示，不是告警。 */
QLabel[role="tagInfo"] {{
    color: {accent};
    border: 1px solid {accent};
    padding: 0px 5px;
}}
QLabel[role="group"] {{ color: {dim}; font-weight: 700; }}

QFrame[role="panel"] {{ background: {panel}; border: 1px solid {line}; }}
/* 页面区比窗口底色浅一档，让导航与内容之间有层次。不加边框：它是通栏的，
   边框会和导航那条 border-right 叠成两条线。 */
QWidget[role="page"] {{ background: {panel}; }}
QFrame[role="head"] {{ background: {head}; border-bottom: 1px solid {line}; }}
QFrame[role="foot"] {{ background: {head}; border-top: 1px solid {line}; }}
QFrame[role="nav"] {{ background: {panel2}; border-right: 1px solid {line}; }}
QFrame[role="errBar"] {{ background: {errBg}; border: 1px solid {err}; }}
QFrame[role="sep"] {{ background: {line2}; }}

QPushButton {{
    background: {btn};
    color: {text};
    border: 1px solid {line};
    padding: 3px 10px;
}}
QPushButton:hover {{ background: {btnHover}; }}
QPushButton:disabled {{ color: {dim}; border-color: {line2}; }}
QPushButton[role="primary"] {{
    background: {accent};
    color: {accentText};
    border: 1px solid {accent};
}}
QPushButton[role="primary"]:disabled {{
    background: {btn};
    color: {dim};
    border-color: {line2};
}}
QPushButton[role="nav"] {{
    background: transparent;
    border: 0;
    padding: 6px 10px;
    text-align: left;
}}
QPushButton[role="nav"]:hover {{ background: {btnHover}; }}
QPushButton[role="navOn"] {{
    background: {panel};
    border: 0;
    border-left: 2px solid {accent};
    padding: 6px 10px 6px 8px;
    text-align: left;
    font-weight: 700;
}}
/* 可勾选按钮（难度层标签）的选中态。
   必须显式写：QSS 一旦接管 background，Qt 默认的「按下/选中」外观就没了，于是
   选中与未选中长得一模一样——而那排标签存在的全部意义就是让人一眼看出选了哪几层。 */
QPushButton:checked {{
    background: {accent};
    color: {accentText};
    border: 1px solid {accent};
    font-weight: 700;
}}
/* 选中但整块停用（比如「当队员」关着）：仍要看得出选了哪几层，只是整体压暗。
   **不能用错误色**——停用不是出错。 */
QPushButton:checked:disabled {{
    background: {panel2};
    color: {dim};
    border: 1px solid {line};
    font-weight: 700;
}}
/* 既被配置选中、又缺字模的层：虚线红框。这种组合真会出现——配置里留着一个还没补
   字模的层，而它配了也永远勾不上、且不报错，这里是唯一看得见的地方。

   靠 `noTemplate` 属性而不是 `:disabled` 认它。曾经写的是 `:checked:disabled`，
   于是「角色关掉」把整块置灰时，所有选中的层统统变成虚线红框——一个纯粹的误报，
   而误报会把人引去补根本不缺的字模。停用和缺素材是两件事，不能共用一种外观。
   放在上一条之后：两者特异度相同，后写的赢。 */
QPushButton[noTemplate="true"]:checked {{
    background: {panel2};
    color: {err};
    border: 1px dashed {err};
    font-weight: 400;
}}

QSpinBox, QLineEdit, QComboBox {{
    background: {input};
    color: {text};
    border: 1px solid {line};
    padding: 2px 4px;
    font-family: Consolas,monospace;
}}
QSpinBox:disabled, QLineEdit:disabled, QComboBox:disabled {{ color: {dim}; }}
/* 加减按钮必须显式摆位。Windows 11 样式默认把它们**并排**放（左加右减），且控件
   上下各约 4px 是死区——照「上面那半是加」去点，点到的要么是减、要么是空白，
   症状就是「上箭头点了没反应」。写死 top right / bottom right 才是上加下减。
   Qt 的命中判定跟着这里的矩形走，所以摆对了位置就点得对。
   箭头本身由 `Spin` 自绘，见 `spin.py`：QSS 接管 QSpinBox 之后，Qt 只在
   `::up-arrow` 带 image 时才画箭头，光有按钮会得到两块空白。 */
QSpinBox {{ padding-right: 20px; }}
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border;
    width: 18px;
    background: {btn};
    border-left: 1px solid {line};
}}
QSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {btnHover}; }}
QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{ background: {head}; }}
QSpinBox::up-button:disabled, QSpinBox::down-button:disabled {{
    background: {panel2};
    border-left: 1px solid {line2};
}}
Spin {{ qproperty-arrowColor: {text}; }}
*[invalid="true"] {{ border: 1px solid {err}; }}

QTabBar::tab {{
    background: {panel2};
    color: {dim};
    border: 1px solid {line};
    border-bottom: 0;
    padding: 4px 12px;
}}
QTabBar::tab:selected {{ background: {panel}; color: {text}; font-weight: 700; }}
QTabWidget::pane {{ border: 1px solid {line}; background: {panel}; }}

QTableWidget {{
    background: {panel};
    alternate-background-color: {rowAlt};
    gridline-color: {line2};
    border: 1px solid {line};
}}
QHeaderView::section {{
    background: {head};
    color: {text};
    border: 0;
    border-bottom: 1px solid {line};
    padding: 4px;
}}

QListWidget {{ background: {input}; border: 1px solid {line}; }}
QListWidget::item {{ padding: 2px 4px; }}
QListWidget::item:selected {{ background: {accent}; color: {accentText}; }}

QPlainTextEdit {{
    background: {input};
    color: {text};
    border: 1px solid {line};
    font-family: Consolas,monospace;
}}

/* 逐英雄规则表里「使用默认值」那些灰行的文字色。同样走 qproperty-：这个颜色要
   写进 QTableWidgetItem 的前景色，而 item 的颜色不受 QSS 直接管辖。 */
HeroRulesTable {{ qproperty-dimColor: {dim}; }}

/* 日志面板里 WARNING 及以上那些行的文字色。同样得走 qproperty-：它写进的是
   QTextCharFormat，不受 QSS 直接管辖。 */
LogPage {{ qproperty-errorColor: {err}; }}

/* 技能优先级里「缺卡片模板」那些条目的文字色。同样写进 QListWidgetItem 的前景色，
   不受 QSS 直接管辖，所以走 qproperty-。 */
SkillOrderWidget {{ qproperty-warnColor: {err}; }}

/* 胶囊开关的颜色。走 qproperty- 注入而不是在构造时传调色板：切主题时 Qt 自己
   把新值写回每个实例，不存在「漏掉某个开关没同步」这回事。见 switch.py。 */
Switch {{
    qproperty-trackOn: {accent};
    qproperty-trackOff: {offSw};
    qproperty-knobColor: {knob};
}}

QCheckBox {{ color: {text}; }}
QScrollArea {{ border: 0; }}
QToolTip {{ background: {panel}; color: {text}; border: 1px solid {line}; }}
"""


def build_qss(palette: dict[str, str]) -> str:
    """把颜色字典套进 QSS 模板。

    切换主题的做法是重设 `app.setStyleSheet(build_qss(...))`，然后对需要立刻重画
    的控件调 `style().polish(widget)`。
    """
    return _QSS_TEMPLATE.format(**palette)


def other_theme(theme: str) -> str:
    """当前主题的另一面，供「切换为深色/浅色」那个按钮用。"""
    return "light" if theme == "dark" else "dark"

# -*- coding: utf-8 -*-
"""特殊洛基位于底部额外位置，不占用普通12格，不参与解锁数统计。"""
from wechat_helper.board_detector import BOARD_COLUMNS, BOARD_ROWS, SLOT_WIDTH, SLOT_HEIGHT
from wechat_helper.vision import Region

COPY_SOURCE_INDEX = 12
# 额外底部位含固定金色摆件，通用整格0.80不足以排除共有台座：
# 11/13负样本0.815，11/11未取材真实姿态0.869；单独收紧此位置，
# 不改变普通棋盘阈值。未见动画宁可漏识别，不能拖动摆件。
COPY_SOURCE_MATCH_THRESHOLD = 0.85


def copy_source_region(*, mirrored: bool = False) -> Region:
    x = BOARD_COLUMNS[2]
    return Region(
        x=1.0 - x - SLOT_WIDTH if mirrored else x,
        y=BOARD_ROWS[5], width=SLOT_WIDTH, height=SLOT_HEIGHT,
    )

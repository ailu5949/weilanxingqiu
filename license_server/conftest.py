# -*- coding: utf-8 -*-
"""让服务端测试能 import 仓库根的 `license_protocol` 与 `wechat_helper`。

后面有一条跨端验签测试必须同时 import 两边——那正是「客户端与服务端同一个
仓库」这条设计的意义：序列化差一个字节，签名就永远验不过，而两边打印出来的
数据肉眼一模一样。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

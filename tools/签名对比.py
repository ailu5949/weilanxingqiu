# -*- coding: utf-8 -*-
"""签名改动的全语料对比——快速版。

依据：一个页面的签名改了，**只可能**影响「这个页面在新旧任一版本里命中数够线」的截图
（别的图它根本进不了候选，不可能改变最终判定）。所以：
  1. 找出新旧不一样的页面；
  2. 对每张图只算这些页面的命中数（很便宜）；
  3. 只对「新旧任一版命中够线」的图再做完整分类对比。
用法（在仓库根目录）：
    git show HEAD:config/page_signatures.json > 旧签名.json
    set PYTHONPATH=. && python -X utf8 tools/签名对比.py 旧签名.json

**为什么不是「每张图用新旧两套全部页面各认一遍」**：那样要 15~25 分钟，而判定不会变的图
占绝大多数。上面那条依据是严格成立的，不是经验——一个页面进不了候选（命中数不够线），
就不可能出现在最终判定里。2026-10-06 拿它重放三次已知结果，答案与慢版逐条一致，
50 秒对 20 分钟。

**局限**：只对「签名改动」有效。改的是识别器、阈值、`ANCHOR_SEARCH_PADDING` 这类全局
东西时，所有页面都受影响，得老老实实全量跑。
"""
import glob, shutil, sys, time
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
from PIL import Image
from wechat_helper import frame_profile as fp
from wechat_helper.page_signatures import (
    ANCHOR_SEARCH_PADDING, HARD_MINIMUM_ANCHOR_HITS, AnchorPageClassifier,
    _anchor_key, build_anchor_matcher, load_page_signatures,
)

t0 = time.time()
旧路 = Path("config/_旧签名.json"); shutil.copy(sys.argv[1], 旧路)
try:
    旧签名 = load_page_signatures(旧路)
finally:
    旧路.unlink()
新签名 = load_page_signatures()
匹配 = {"旧": build_anchor_matcher(旧签名), "新": build_anchor_matcher(新签名)}
分类 = {"旧": AnchorPageClassifier(旧签名, 匹配["旧"]), "新": AnchorPageClassifier(新签名, 匹配["新"])}

改了 = sorted(k for k in set(旧签名) | set(新签名) if repr(旧签名.get(k)) != repr(新签名.get(k)))
print("新旧不一样的页面：", 改了 or "（没有）")


def 命中够线(版, 签名表, 态, 帧) -> bool:
    s = 签名表.get(态)
    if s is None:
        return False
    n = 0
    for a in s.anchors:
        d = 匹配[版].match_tolerant(
            帧, _anchor_key(态, a.name), a.region, threshold=s.min_confidence,
            padding=a.search_padding if a.search_padding is not None else ANCHOR_SEARCH_PADDING)
        n += d is not None
    return n >= max(s.min_anchor_hits, HARD_MINIMUM_ANCHOR_HITS)


样本 = [(f, Image.open(f).convert("RGB")) for f in
        glob.glob("用户游戏截图/**/*.png", recursive=True) + glob.glob("cache/未识别页面/*.png")
        if "9比16" not in f]
样本 += [("916:" + Path(f).name, fp.normalize_916(Image.open(f).convert("RGB")).resize((598, 1116)))
         for f in glob.glob("用户游戏截图/9比16/*.png")]
print("载入 %d 张，%.0f 秒" % (len(样本), time.time() - t0))

相关 = 0; 变 = 0
for f, im in 样本:
    帧 = im if im.size == (598, 1116) else im.resize((598, 1116))
    if not any(命中够线("旧", 旧签名, s, 帧) or 命中够线("新", 新签名, s, 帧) for s in 改了):
        continue
    相关 += 1
    a, b = 分类["旧"].classify(帧).state, 分类["新"].classify(帧).state
    if a != b:
        变 += 1
        print("变 %-20s → %-20s %s" % (a, b, f[-52:]))
print("共 %d 张，其中与改动相关 %d 张（只对这些做了完整分类），判定变化 %d 张，用时 %.0f 秒"
      % (len(样本), 相关, 变, time.time() - t0))

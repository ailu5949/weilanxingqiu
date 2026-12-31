# -*- coding: utf-8 -*-
"""``wechat_helper.page_signatures`` 的单元测试。

覆盖三个层次：

1. 配置加载与校验（``load_page_signatures``）：字段完整性、取值范围、
   ``min_anchor_hits`` 不得小于 2、红点等噪声区域不得作为锚点名称；
2. 多锚点识别（``AnchorPageClassifier``）：使用 `用户游戏截图/` 目录下的
   9 张真实截图验证识别结果，并用程序化合成图像验证“未知页面”与
   “仅命中单个锚点不判定”两条硬性规则；
3. 连续帧确认（``ContinuousStateConfirmer``）：单帧命中不切换状态，
   连续 N 帧命中才切换，且相邻命中之间超时会重置计数。
"""
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from wechat_helper.config import ConfigError
from wechat_helper.page_signatures import (
    ANCHOR_SEARCH_PADDING,
    DEFAULT_PAGE_SIGNATURES_CONFIG_PATH,
    AnchorPageClassifier,
    AnchorSpec,
    ContinuousStateConfirmer,
    PageStateSignature,
    build_anchor_matcher,
    load_page_signatures,
)
from wechat_helper.vision import Region

SCREENSHOT_ROOT = Path("用户游戏截图")

_EXPECTED_STATE_FILES = (
    ("MAIN_CITY", "Windows图1_主城合作模式入口.png"),
    ("COOP_IDLE", "Windows图2_合作模式待机.png"),
    ("TEAM_LOBBY_EMPTY", "Windows图3_组队大厅.png"),
    ("PET_LOBBY_EMPTY", "保卫宠物/队长空大厅_宠物币2800.png"),
    ("PET_TEAM_READY", "保卫宠物/待匹配_队友已进来.png"),
    ("PET_MEMBER_WAITING", "保卫宠物/队员待准备_宠物币0.png"),
    ("PET_RESULT", "保卫宠物/战斗结束.png"),
    # 每天第一次进保卫宠物弹的「本周Buff」。只有一个弹框的取材，没有留出集。
    ("PET_WEEKLY_BUFF", "保卫宠物/本周Buff弹框_实机帧.png"),
    ("INVITE_DIALOG", "Windows图4_邀请列表.png"),
    # 邀请窗的「好友」页签：与「推荐」页签共用弹框标题与右边那颗「一键邀请」，
    # 唯一的区分度是左边那颗（发布招募 / 公会招募）。两页要做的事完全不同，
    # 所以拆成两个状态而不是让一个签名罩两种——结算页那次刚在这上面翻过车。
    ("INVITE_DIALOG_FRIENDS", "组队当队长邀请公会或者指定好友/03组队邀请掏出床底部切换至好友页签.png"),
    ("TEAM_READY", "Windows图5_匹配成功.png"),
    # 合作待机页点「可领取」之后弹的「恭喜获得」（顺手领合作券，2026-10-06）。
    # **只有一张取材（9:16 画面、已按程序的归一化裁好），没有留出集**。
    ("COOP_TICKET_REWARD", "合作补充/合作门票领取成功_已归一化598x1116.png"),
    ("BATTLE", "Windows图6_战斗页面.png"),
    ("UPGRADE_SELECTION", "Windows图7_强化选择.png"),
    # 英雄升满星时弹出的另一种强化面板：标题不同、且没有刷新按钮。
    ("UPGRADE_BONUS_SELECTION", "测试/满星额外技能_安妮.png"),
    # 套装徽标集满后弹出的单卡浮窗，点一下才消失。见 `test_single_card_popup`。
    ("SINGLE_CARD_POPUP", "孙悟空/ScreenShot_2026-09-09_142946_782.png"),
    # 点了棋盘上的英雄弹出的详情面板（变身术）。见 `test_transform`。
    ("HERO_DETAIL", "三个新英雄/变身术_点了三星死亡骑士.png"),
    # 竞技场对战（2026-10-05）。用的都是**没参与取材**的那一张，能留出就留出。
    ("ARENA_TICKET_PANEL", "竞技场对战/门票全部领取完毕界面.png"),
    ("ARENA_BUY_PROMPT", "竞技场对战/点击购买第二次60钻门票.png"),
    ("ARENA_QUICK_PROMPT", "竞技场对战/点击蓝色的【快速战斗】图标说明我战力远高于对手，弹出快速战斗提示.png"),
    ("ARENA_PICK_OPPONENT", "竞技场对战/匹配不满意，点击右下角换一批3次后画面.png"),
    ("ARENA_CONFIRM", "竞技场对战/对手战力比自己高.png"),
    ("ARENA_BATTLE", "竞技场对战/战斗画面5.png"),
    ("ARENA_VICTORY", "竞技场对战/战斗胜利画面3.png"),
    ("ARENA_DEFEAT_SPLASH", "竞技场对战/战斗失败页面.png"),
    ("ARENA_DEFEAT", "竞技场对战/战斗失败页面3.png"),
    # 好友喂养（2026-10-05）。列表与好友矿场用的是**没参与取材**的那一张；
    # 友情萝卜那个框只有一张截图，**没有留出集**——日后再碰到一张就该补上。
    ("FRIEND_LIST", "好友喂养/好友列表2_喂过一个之后.png"),
    ("FRIEND_MINE", "好友喂养/好友矿场2_喂养上限横幅.png"),
    ("FRIEND_CARROT_EMPTY", "好友喂养/友情萝卜用光.png"),
    # 玩法大厅两条支线（2026-10-05）。星球矿场那两张与遗迹夺宝「已扫荡」**都没参与取材**
    # （前两张还是另一个窗口尺寸 520x963，地图也滚动过），算留出验证。
    ("PLAY_HALL", "玩法大厅/玩法大厅.png"),
    ("PLANET_MINE", "玩法大厅/星球矿场_剩2次.png"),
    ("PLANET_MINE_SWEEP_PROMPT", "玩法大厅/星球矿场_扫荡弹框.png"),
    ("RELIC_HUNT", "玩法大厅/遗迹夺宝_已扫荡.png"),
    ("RELIC_SWEEP_PROMPT", "玩法大厅/遗迹夺宝_扫荡确认框.png"),
    ("RELIC_REWARD", "玩法大厅/遗迹夺宝_扫荡成功.png"),
    # 每天第一次进遗迹夺宝弹的「今日Buff」（2026-10-06）。**只有一张截图、没有
    # 留出集**——那条 buff 文字每天都变、面板高度跟着行数变，日后再碰到一张
    # 行数不同的就该补上。
    ("RELIC_BUFF", "玩法大厅/遗迹夺宝_今日Buff.png"),
    # 工会任务（2026-10-05）。公会页面与任务弹窗用的都是**没参与取材**的那一张
    # （前者还是另一个窗口尺寸 520x963，后者是「全部领取完」那一版）。
    ("GUILD_HOME", "工会任务/工会任务​-有可领取的工会任务（红点）.png"),
    ("GUILD_TASKS", "工会任务/工会任务​-完成公会任务后，点开工会任务弹窗，全部领取完，上面宝箱待领取（简化操作可以从左到右三个宝箱依次点击一次）.png"),
    ("GUILD_DONATE", "工会任务/工会任务​-每日捐献右侧两次钻石捐献完成.png"),
    ("GUILD_BARGAIN", "工会任务/工会任务​-右下角美人鱼砍价完成后，直接返回，不要点我要购买.png"),
    ("GUILD_REWARD", "工会任务/工会任务​-完成公会任务后，点开工会任务弹窗，宝箱领取成功弹窗，点空白处关闭.png"),
    # 迷宫寻宝（实机 2026-12-18）。
    ("MAZE_HALL", "迷宫寻宝/02_远征大厅.png"),
    ("MAZE_HOME", "迷宫寻宝/14_探索页.png"),
    ("MAZE_TASKS", "迷宫寻宝/06_任务页.png"),
    ("MAZE_GIFT", "迷宫寻宝/16_礼包.png"),
    ("MAZE_REWARD", "迷宫寻宝/07_领取任务奖励后.png"),
    ("MAZE_REWARD_TRACK", "迷宫寻宝/38_奖励页.png"),
    ("MAZE_THORN", "迷宫寻宝/ScreenShot_2026-12-18_124146_857.png"),
    ("GUILD_TASK_REWARD_TOOLTIP", "工会任务/宝箱未解锁_任务奖励说明.png"),
    ("BOSS_CHEST", "Windows图8_宝箱奖励.png"),
    ("VICTORY_RESULT", "Windows图9_胜利结算.png"),
    # 失败结算：与胜利页版式几乎一样（底部同是「双倍奖励」+「返回」），
    # 必须单独成状态，否则会被判成胜利并点「返回」开下一局。
    ("FAILURE_RESULT", "战斗失败.png"),
    # 领双倍奖励要多走的两页。缺了它们，开着双倍奖励就每局停一次：点完
    # 「双倍奖励」弹出确认框 → UNKNOWN → 20 秒宽限过后 pause_unknown_state。
    ("DOUBLE_REWARD_CONFIRM", "双倍1.png"),
    ("DOUBLE_REWARD_CLAIMED", "双倍2.png"),
    ("DOUBLE_REWARD_WEEKLY_CARD", "周卡提示_购买周卡后可使用双倍.png"),
    # 首页：关掉任何子页面都会回到这里，是误操作后的兜底恢复起点。
    ("HOME", "windows图10_游戏主页面.png"),
    # 以下四个是队员路线。MEMBER_WAITING 与 TEAM_READY 版式极像（同位置的
    # 「退队」/「请离」、同一个「方案」图标），分开靠的是挑战按钮那一块。
    # 游戏 2026-09 更新把「合作券由队长提供」从按钮上方挪到了按钮下方，参考图
    # 改用新布局（旧图「加入队伍后.png」仍供「退队二字」「方案图标」两个锚点）。
    ("MEMBER_WAITING", "组队当队员/加入队伍后_合作券文字移到按钮下方.png"),
    ("RECRUIT_CHANNEL", "组队当队员/聊天窗_招募频道.png"),
    ("RECRUIT_DIFFICULTY_PICKER", "组队当队员/初始进入的难度选择.png"),
    ("CHAT_OTHER_CHANNEL", "组队当队员/聊天窗_公会频道.png"),
    # 日常任务·矿鼠之家。MINE_HOME 的三个锚点必须全中，第三个「井道横梁」落在
    # 弹框会盖住的位置——模板匹配对亮度线性变化免疫，压暗骗不过底栏那两个锚点，
    # 只有「被挡住」这件事骗得过它。详见 page_signatures.json 里那一节的说明。
    # 「战斗邀请」弹框。它盖在任意非战斗页面之上，锚点全部取弹框自身。
    ("BATTLE_INVITE_DIALOG", "接受组队邀请/02点击弹出的合作邀请提示，进入被邀请列表.png"),
    # 日常任务顺手领的那两样。竞技场页在领地页左上角；「挂机奖励」是首页那只
    # 黄金猪点开的弹框，两种样子（有可领的、没可领的）共用一个状态。
    ("ARENA", "竞技场/02左下角那一大块区域点击即可获取竞技币.png"),
    # 游戏更新后领地页两个入口都先弹「模式选择」框，点左侧那张卡才进原来的页面。
    # 两个框共用标题，唯一的区分度是卡片名，所以是两个状态，见 `test_mode_select`。
    ("MODE_SELECT_ARENA", "模式选择/点巅峰决斗后弹出，点左侧竞技场.png"),
    ("MODE_SELECT_COOP", "模式选择/点合作模式后弹出，点左侧合作模式.png"),
    (
        "IDLE_REWARD",
        "挂机奖励/02挂机奖励领取页，当前显示有可以领取的奖励.png",
    ),
    ("MINE_HOME", "矿鼠之家/有没有收的矿，需要一键收矿.png"),
    ("MINE_HIRE_DIALOG", "矿鼠之家/ScreenShot_2026-07-29_021217_704.png"),
    ("MINE_DETAIL", "矿鼠之家/挖矿详情.png"),
    ("FRIEND_MINE_DETAIL", "好友喂养/好友矿场_挖矿详情框_被认成宝箱.png"),
    ("KICKED_OFFLINE", "顶号重连/被顶号提示.png"),
    ("NETWORK_RECONNECT_PROMPT", "断线重连/多次重连失败提示.png"),
    ("LOGIN_ANNOUNCEMENT", "顶号重连/登录页公告.png"),
    ("LOGIN_PAGE", "顶号重连/登录页进入游戏.png"),
    # 主线历史关卡（自动推主线）。
    ("CAMPAIGN_LIST", "历史关卡/选关列表_357.png"),
    ("CAMPAIGN_INFO", "历史关卡/关卡详情_356.png"),
    ("CAMPAIGN_REWARD", "历史关卡/留出_恭喜获得_盖在列表.png"),
    ("CAMPAIGN_BATTLE", "历史关卡/留出_234506.png"),
    ("MAIN_DEFEAT", "历史关卡/主线失败_472.png"),
    # 杂项任务·擂鼓招募。
    ("SHOP_RECRUIT", "擂鼓招募/商城页.png"),
    ("DRUM_ANIMATION", "擂鼓招募/招募动画.png"),
    ("DRUM_RESULT", "擂鼓招募/累计获得.png"),
    ("MINE_NO_COMPASS", "矿鼠之家/没有任何罗盘.png"),
    # 兑换黄金罗盘那条支线的两页，都是盖在矿区页之上的弹框。
    (
        "MINE_EXCHANGE_SHOP",
        "矿鼠之家/右上角商店购买黄金罗盘，每天最多只允许购买4次.png",
    ),
    # 买完弹出的「恭喜获得」。它此前整个不在签名表里，于是买完就是 UNKNOWN，
    # 而它停留 2.5~3 秒、与未知页面宽限同一量级——实机上买第 2 个躲过了超时、
    # 第 3 个没躲过，直接暂停。
    (
        "MINE_PURCHASE_REWARD",
        "矿鼠之家/购买成功.png",
    ),
    (
        "MINE_ITEM_PURCHASE",
        "矿鼠之家/商店点击道具购买页，如图95-99则表示已经购买4次当日不再购买.png",
    ),
    # 图腾洗炼四页：国王视图 → 强化页/洗炼页（共用底部页签）→ 出特效确认框。
    ("KING_VIEW", "装备洗炼/02国王试图右上角的强化按钮点击进入强化页.png"),
    ("EQUIP_ENHANCE", "装备洗炼/03强化页.png"),
    ("EQUIP_REFORGE", "装备洗炼/04洗炼页面.png"),
    (
        "REFORGE_HIT_DIALOG",
        "装备洗炼/06勾选自动洗脸后点击洗炼会自动执行直到洗炼出特殊属性.png",
    ),
)


def _noise_image(width: int, height: int, seed: int) -> Image.Image:
    """生成程序化的“未知画面”，与游戏中任何真实页面均不相似。"""
    rng = np.random.default_rng(seed)
    array = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    return Image.fromarray(array, mode="RGB")


def _perturb_region(
    image: Image.Image, region: Region, *, fraction: float = 0.25, seed: int = 0
) -> Image.Image:
    """把 `image` 中 `region`（相对坐标）对应像素区域**靠右 `fraction` 比例
    的连续像素块**替换为纯色，模拟审查扰动实验（"区域 25% 像素替换后分数
    骤降到阈值以下"），用于验证：即便某个锚点因动态内容变化（如数字跳动）
    /局部遮挡而被破坏，其余锚点仍应足以维持状态判定，或该状态应安全退化
    为 UNKNOWN 而不是误判为其他状态。

    这里用**连续色块**而非随机散点噪声：真实场景中的动态数字/遮挡都是
    连续区域的内容替换，对 `cv2.matchTemplate` 归一化互相关分数的破坏力
    与审查者的扰动实验结果一致（连续色块会显著降低分数，等量的随机散点
    噪声则会被归一化匹配部分“平均掉”，达不到审查报告中 0.65～0.69 的
    骤降幅度）。`seed` 参数保留用于兼容旧调用签名，当前实现未使用随机数。

    返回一张新图像（不修改传入的 `image`）。
    """
    del seed  # 连续色块扰动不依赖随机数，仅保留参数以兼容调用方
    perturbed = image.copy()
    width, height = perturbed.size
    left, top, right, bottom = region.to_pixels(width, height)

    array = np.array(perturbed)
    cut_width = max(1, int((right - left) * fraction))
    array[top:bottom, right - cut_width : right] = (128, 128, 128)

    return Image.fromarray(array, mode="RGB")


class LoadPageSignaturesTests(unittest.TestCase):
    """配置文件加载与校验。"""

    def test_loads_every_expected_state_from_default_config(self):
        """断言状态集合而不是数量：新增页面不应仅因计数变化就弄坏测试。"""
        signatures = load_page_signatures()

        # `resolves_to` 的签名是别的页面的另一种版式，由各自的测试覆盖。
        self.assertEqual(
            sorted(name for name, item in signatures.items() if item.resolves_to is None),
            # 主线胜利页还没有实机样本。
            sorted([state for state, _file in _EXPECTED_STATE_FILES] + ["MAIN_VICTORY"]),
        )

    def test_every_state_has_at_least_two_anchors(self):
        signatures = load_page_signatures()

        for state, signature in signatures.items():
            self.assertGreaterEqual(
                len(signature.anchors), 2, msg=f"状态「{state}」的锚点数量不足 2 个"
            )
            self.assertGreaterEqual(signature.min_anchor_hits, 2)

    def test_no_anchor_uses_red_dot_or_notification_badge_as_signal(self):
        """红点/提示徽标是易变的通知状态，绝不能作为锚点。"""
        signatures = load_page_signatures()

        for state, signature in signatures.items():
            for anchor in signature.anchors:
                self.assertNotIn("红点", anchor.name)
                self.assertNotIn("提示徽标", anchor.name)

    def test_anchor_source_images_exist_under_screenshot_root(self):
        signatures = load_page_signatures()

        for state, signature in signatures.items():
            for anchor in signature.anchors:
                image_path = SCREENSHOT_ROOT / anchor.source_image
                self.assertTrue(
                    image_path.exists(), msg=f"状态「{state}」锚点「{anchor.name}」的参考图缺失：{image_path}"
                )

    def test_missing_file_raises_config_error(self):
        with self.assertRaises(ConfigError):
            load_page_signatures(Path("config") / "不存在的文件.json")

    def test_min_anchor_hits_below_two_is_rejected(self):
        import json
        import tempfile

        payload = {
            "states": {
                "MAIN_CITY": {
                    "min_anchor_hits": 1,
                    "confirm_frames": 2,
                    "timeout_ms": 4000,
                    "anchors": [
                        {
                            "name": "锚点甲",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.0, 0.0, 0.1, 0.1],
                        },
                        {
                            "name": "锚点乙",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.2, 0.2, 0.1, 0.1],
                        },
                    ],
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "bad.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_page_signatures(path)

    def test_region_out_of_range_is_rejected(self):
        import json
        import tempfile

        payload = {
            "states": {
                "MAIN_CITY": {
                    "min_anchor_hits": 2,
                    "confirm_frames": 2,
                    "timeout_ms": 4000,
                    "anchors": [
                        {
                            "name": "锚点甲",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.0, 0.0, 0.1, 0.1],
                        },
                        {
                            "name": "锚点乙",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.9, 0.9, 0.5, 0.5],
                        },
                    ],
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "bad.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_page_signatures(path)

    def test_anchors_fewer_than_min_anchor_hits_is_rejected(self):
        import json
        import tempfile

        payload = {
            "states": {
                "MAIN_CITY": {
                    "min_anchor_hits": 2,
                    "confirm_frames": 2,
                    "timeout_ms": 4000,
                    "anchors": [
                        {
                            "name": "唯一锚点",
                            "source_image": "Windows图1_主城合作模式入口.png",
                            "region": [0.0, 0.0, 0.1, 0.1],
                        }
                    ],
                }
            }
        }
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "bad.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_page_signatures(path)


class 邀请窗两个页签Tests(unittest.TestCase):
    """「推荐」与「好友」共用弹框标题和右边那颗「一键邀请」，只有左边那颗不同。

    原先 `INVITE_DIALOG` 是三选二，而好友页命中「标题 + 一键邀请」= 2/3，
    会被判成推荐页——那时程序会去点「发布招募」，而那个位置上是「公会招募」。
    两边都改成三个全中，左边那颗就成了必需的区分项。
    """

    _SHOTS = "组队当队长邀请公会或者指定好友/"

    @classmethod
    def setUpClass(cls):
        cls.signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(
            cls.signatures,
            build_anchor_matcher(cls.signatures, screenshot_root=SCREENSHOT_ROOT),
        )

    def _state(self, name: str) -> str:
        from wechat_helper.vision import REFERENCE_CLIENT_SIZE

        frame = Image.open(SCREENSHOT_ROOT / name).convert("RGB")
        if frame.size != REFERENCE_CLIENT_SIZE:
            frame = frame.resize(REFERENCE_CLIENT_SIZE, Image.LANCZOS)
        return self.classifier.classify(frame).state

    def test_推荐页签(self):
        self.assertEqual(
            self._state(self._SHOTS + "02点击邀请的弹出窗.png"), "INVITE_DIALOG"
        )

    def test_好友页签(self):
        self.assertEqual(
            self._state(self._SHOTS + "03组队邀请掏出床底部切换至好友页签.png"),
            "INVITE_DIALOG_FRIENDS",
        )

    def test_另一份好友名单也是好友页签(self):
        """列表内容换了人、顺序也变了，页签判定不该受影响。"""
        self.assertEqual(
            self._state(self._SHOTS + "新好友名单.png"), "INVITE_DIALOG_FRIENDS"
        )

    def test_两边都要求三个锚点全中(self):
        """少一个就会互相罩住：共用的那两个锚点凑得出 2/3。"""
        for state in ("INVITE_DIALOG", "INVITE_DIALOG_FRIENDS"):
            with self.subTest(状态=state):
                signature = self.signatures[state]

                self.assertEqual(signature.min_anchor_hits, len(signature.anchors))

    def test_竞技场弹框的锚点比底下那一页多(self):
        """模板匹配对压暗免疫：底下那页的锚点隔着弹框照样全中。锚点数一样多时只能比均分，
        实机 2026-10-05 13:38 快速战斗提示框均分输了 0.007，没点确定就去换一批了。"""
        for 弹框, 底页 in (("ARENA_QUICK_PROMPT", "ARENA_PICK_OPPONENT"),
                          ("ARENA_BUY_PROMPT", "ARENA_TICKET_PANEL"),
                          ("ARENA_TICKET_PANEL", "ARENA")):
            with self.subTest(弹框=弹框):
                self.assertGreater(len(self.signatures[弹框].anchors), len(self.signatures[底页].anchors))


class AnchorPageClassifierRealScreenshotTests(unittest.TestCase):
    """使用真实截图（用户游戏截图/ 目录）验证多锚点识别结果。"""

    @classmethod
    def setUpClass(cls):
        cls.signatures = load_page_signatures()
        cls.matcher = build_anchor_matcher(cls.signatures, screenshot_root=SCREENSHOT_ROOT)
        cls.classifier = AnchorPageClassifier(cls.signatures, cls.matcher)

    def test_every_reference_screenshot_is_recognized_as_its_own_state(self):
        for state, filename in _EXPECTED_STATE_FILES:
            with self.subTest(state=state):
                frame = Image.open(SCREENSHOT_ROOT / filename).convert("RGB")
                result = self.classifier.classify(frame)

                self.assertEqual(result.state, state)
                self.assertGreaterEqual(result.confidence, 0.88)
                self.assertGreaterEqual(len(result.anchor_hits), 2)

    def test_实机那张快速战斗提示框不被认成选对手页(self):
        """留出：没参与取材，520x963，均分上选对手页原本高 0.007。"""
        frame = Image.open(SCREENSHOT_ROOT / "竞技场对战/快速战斗提示_实机被认成选对手页.png").convert("RGB")

        self.assertEqual("ARENA_QUICK_PROMPT", self.classifier.classify(frame).state)

    def test_main_city_hits_coop_entry_and_bottom_navigation_anchors(self):
        frame = Image.open(SCREENSHOT_ROOT / "Windows图1_主城合作模式入口.png").convert("RGB")

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "MAIN_CITY")
        self.assertIn("合作模式入口", result.anchor_hits)
        self.assertTrue(
            "底部导航_英雄" in result.anchor_hits or "底部导航_国王" in result.anchor_hits
        )

    def test_team_lobby_hits_invite_or_challenge_anchor(self):
        frame = Image.open(SCREENSHOT_ROOT / "Windows图3_组队大厅.png").convert("RGB")

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "TEAM_LOBBY_EMPTY")
        self.assertTrue("邀请卡片" in result.anchor_hits or "挑战按钮" in result.anchor_hits)

    def test_battle_hits_the_self_contained_icons(self):
        """**2026-10-06 换过一轮锚点**，见签名里那段说明：原先三个（波次标签／
        左侧功能按钮栏／左侧格子）都把会变的东西框了进去，实机彩虹5层整页认不出，
        而那意味着合成、召唤、强化全都不发生。现在四个全是自带底板的小图标。"""
        frame = Image.open(SCREENSHOT_ROOT / "Windows图6_战斗页面.png").convert("RGB")

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "BATTLE")
        for 名 in ("统计图标", "流畅图标", "飘字图标"):
            self.assertIn(名, result.anchor_hits)

    def test_battle_recognised_on_a_busy_real_frame(self):
        """**这条是那个 bug 的回归**：实机彩虹5层、右侧棋盘坐满、满屏特效与伤害数字。
        旧锚点在这一帧上是 0.858 / 0.841 / 0.271，一个都没中。"""
        实机 = Path("cache/排查/死亡骑士不合成.png")
        if not 实机.exists():
            self.skipTest("缺实机留档")

        frame = Image.open(实机).convert("RGB")

        self.assertEqual("BATTLE", self.classifier.classify(frame).state)

    def test_unknown_synthetic_image_returns_unknown(self):
        frame = _noise_image(598, 1116, seed=100)

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "UNKNOWN")
        self.assertEqual(result.confidence, 0.0)
        self.assertEqual(result.anchor_hits, {})

    def test_single_anchor_hit_is_not_enough_to_determine_state(self):
        """只把 MAIN_CITY 的一个锚点贴到噪声背景上，另一个锚点位置仍是噪声，
        应判定为 UNKNOWN（不足两个独立锚点命中）。"""
        reference = Image.open(SCREENSHOT_ROOT / "Windows图1_主城合作模式入口.png").convert("RGB")
        frame = _noise_image(reference.width, reference.height, seed=101)

        coop_entry_region = Region(0.46, 0.195, 0.24, 0.045)
        left, top, right, bottom = coop_entry_region.to_pixels(reference.width, reference.height)
        patch = reference.crop((left, top, right, bottom))
        frame.paste(patch, (left, top))

        result = self.classifier.classify(frame)

        self.assertEqual(result.state, "UNKNOWN")


class AnchorPerturbationRobustnessTests(unittest.TestCase):
    """审查发现 2/4：BATTLE、TEAM_LOBBY_EMPTY 的“挑战按钮”、UPGRADE_SELECTION
    的“请选择标题”此前几乎全由动态数字构成，一旦局部像素发生变化（对应真实
    对局中数字变化）匹配分数会骤降到阈值以下。修复后这些锚点已收紧为纯静态
    区域，本组测试用“25% 像素替换为纯色”模拟局部扰动，验证：

    1. 扰动确实会让被扰动锚点自身的匹配分数跌破 `min_confidence`（证明扰动
       足够剧烈，不是没起作用的“伪扰动”）；
    2. 但由于每个状态都配置了 >= 3 个独立锚点（`min_anchor_hits` 仍为 2），
       其余未被扰动的锚点足以维持该状态的正确判定，不会退化、也不会误判
       为其他状态。

    **这组测试当初漏掉了 BATTLE 的“资源栏”。** 它通过了合成扰动的检验，却
    仍然框在会变的银币数量上——直到拿第二张真实战斗截图（图11，文件名就叫
    “银币495”）去比，才发现它只有 0.39 分。合成扰动能证明“一个锚点坏掉时
    其余锚点顶得住”，证明不了“这个锚点选对了”；后者只能靠**另一次真实采集**
    来验证。该锚点现已换成“左侧功能按钮栏”（统计/流畅/飘字 图标列），它不随
    对局变化，且被强化选择、宝箱等浮层压暗，顺带把 BATTLE 与浮层页面的平局
    也消掉了。
    """

    @classmethod
    def setUpClass(cls):
        cls.signatures = load_page_signatures()
        cls.matcher = build_anchor_matcher(cls.signatures, screenshot_root=SCREENSHOT_ROOT)
        cls.classifier = AnchorPageClassifier(cls.signatures, cls.matcher)

    def _assert_anchor_score_drops_below_threshold(self, state, anchor_name, frame):
        signature = self.signatures[state]
        anchor = next(a for a in signature.anchors if a.name == anchor_name)
        # 必须用分类器实际使用的匹配方式来量分：`match_tolerant` 带搜索余量，
        # 若改用无余量的 `match` 量分，这里测的就不是分类器真正看到的分数了。
        detection = self.matcher.match_tolerant(
            frame,
            f"{state}::{anchor_name}",
            anchor.region,
            threshold=0.0,
            padding=ANCHOR_SEARCH_PADDING,
        )
        self.assertIsNotNone(detection)
        self.assertLess(
            detection.score,
            signature.min_confidence,
            msg=f"扰动后「{state}」锚点「{anchor_name}」的分数仍未跌破阈值，扰动力度不足以验证鲁棒性",
        )

    def test_battle_still_confirmed_when_one_icon_is_perturbed(self):
        """四取三：坏掉一个还认得出。"""
        reference = Image.open(SCREENSHOT_ROOT / "Windows图6_战斗页面.png").convert("RGB")
        anchor = next(a for a in self.signatures["BATTLE"].anchors if a.name == "统计图标")
        perturbed = _perturb_region(reference, anchor.region, seed=1)

        self._assert_anchor_score_drops_below_threshold("BATTLE", "统计图标", perturbed)

        result = self.classifier.classify(perturbed)
        self.assertEqual(result.state, "BATTLE")
        self.assertIn("流畅图标", result.anchor_hits)
        self.assertIn("飘字图标", result.anchor_hits)

    def test_battle_falls_back_to_unknown_when_two_icons_are_perturbed(self):
        """坏掉两个就只剩两个命中，不足 `min_anchor_hits`（3）——**安全退化成
        UNKNOWN，而不是误判成别的状态**。认不出至少会走未知页面宽限、人收得到
        提示；误判会去点别的页面上的按钮。"""
        reference = Image.open(SCREENSHOT_ROOT / "Windows图6_战斗页面.png").convert("RGB")
        for 名, seed in (("统计图标", 3), ("流畅图标", 4)):
            anchor = next(a for a in self.signatures["BATTLE"].anchors if a.name == 名)
            reference = _perturb_region(reference, anchor.region, seed=seed)

        self.assertEqual("UNKNOWN", self.classifier.classify(reference).state)

    def test_upgrade_selection_still_confirmed_when_title_anchor_is_perturbed(self):
        reference = Image.open(SCREENSHOT_ROOT / "Windows图7_强化选择.png").convert("RGB")
        anchor = next(a for a in self.signatures["UPGRADE_SELECTION"].anchors if a.name == "请选择标题")
        perturbed = _perturb_region(reference, anchor.region, seed=5)

        self._assert_anchor_score_drops_below_threshold("UPGRADE_SELECTION", "请选择标题", perturbed)

        result = self.classifier.classify(perturbed)
        self.assertEqual(result.state, "UPGRADE_SELECTION")
        self.assertIn("刷新按钮", result.anchor_hits)
        self.assertIn("当局剩余观看次数", result.anchor_hits)

    def test_team_lobby_still_confirmed_when_challenge_button_anchor_is_perturbed(self):
        """2026-10-04 起组队大厅曾要三个锚点全中：「队长」牌子与「挑战」按钮在**有队友的页面上
        也有**，只中 2 个时彩虹层「队友已进来、还没准备」那一页会被认成空大厅。

        2026-10-27 加了「空位卡片」（右侧空位的灰卡，队友进来后的页面上最高 0.146），由它来
        区分有没有队友，于是四中三：挑战按钮被挡住照样认得出，而有队友的页面仍然不是空大厅。
        """
        reference = Image.open(SCREENSHOT_ROOT / "Windows图3_组队大厅.png").convert("RGB")
        anchor = next(a for a in self.signatures["TEAM_LOBBY_EMPTY"].anchors if a.name == "挑战按钮")
        perturbed = _perturb_region(reference, anchor.region, seed=6)

        self._assert_anchor_score_drops_below_threshold("TEAM_LOBBY_EMPTY", "挑战按钮", perturbed)

        self.assertEqual("TEAM_LOBBY_EMPTY", self.classifier.classify(perturbed).state)

    def test_teammate_joined_pages_are_never_team_lobby_empty(self):
        """有队友的页面（含彩虹层队友未准备）绝不能认成空大厅——那会去点发布招募。"""
        for name in (
            "组队当队长邀请公会或者指定好友/06非彩虹关-已经匹配到队友.png",
            "组队当队长邀请公会或者指定好友/07彩虹关-已经匹配到队友，队友还未准备.png",
            "组队当队长邀请公会或者指定好友/08彩虹关-已经匹配到队友，队友已准备.png",
            "Windows图5_匹配成功.png",
        ):
            with self.subTest(name=name):
                frame = Image.open(SCREENSHOT_ROOT / name).convert("RGB")
                self.assertNotEqual("TEAM_LOBBY_EMPTY", self.classifier.classify(frame).state)


class ContinuousStateConfirmerTests(unittest.TestCase):
    """连续帧确认逻辑：避免单帧误判导致状态抖动。"""

    def _signatures(self, confirm_frames=2, timeout_ms=1000):
        anchors = (
            AnchorSpec(name="a", region=Region(0.0, 0.0, 0.1, 0.1), source_image="x.png"),
            AnchorSpec(name="b", region=Region(0.2, 0.2, 0.1, 0.1), source_image="x.png"),
        )
        return {
            "STATE_A": PageStateSignature(
                state="STATE_A",
                anchors=anchors,
                min_confidence=0.88,
                min_anchor_hits=2,
                confirm_frames=confirm_frames,
                timeout_ms=timeout_ms,
            ),
            "STATE_B": PageStateSignature(
                state="STATE_B",
                anchors=anchors,
                min_confidence=0.88,
                min_anchor_hits=2,
                confirm_frames=confirm_frames,
                timeout_ms=timeout_ms,
            ),
        }

    def test_single_frame_does_not_switch_state(self):
        confirmer = ContinuousStateConfirmer(self._signatures())

        confirmed = confirmer.update("STATE_A", timestamp_ms=0)

        self.assertEqual(confirmed, "UNKNOWN")

    def test_switches_after_required_consecutive_frames(self):
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=2))

        confirmer.update("STATE_A", timestamp_ms=0)
        confirmed = confirmer.update("STATE_A", timestamp_ms=150)

        self.assertEqual(confirmed, "STATE_A")

    def test_differing_frame_resets_pending_streak(self):
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=2))

        confirmer.update("STATE_A", timestamp_ms=0)
        confirmer.update("STATE_B", timestamp_ms=150)
        confirmed = confirmer.update("STATE_A", timestamp_ms=300)

        # STATE_A 只连续命中了 1 次（中间被 STATE_B 打断），不足 2 帧，仍未确认。
        self.assertEqual(confirmed, "UNKNOWN")

    def test_confirmed_state_persists_until_new_state_is_confirmed(self):
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=2))
        confirmer.update("STATE_A", timestamp_ms=0)
        confirmer.update("STATE_A", timestamp_ms=150)
        self.assertEqual(confirmer.confirmed_state, "STATE_A")

        # 单帧误判为 STATE_B，不应立即丢弃已确认的 STATE_A。
        confirmed = confirmer.update("STATE_B", timestamp_ms=300)

        self.assertEqual(confirmed, "STATE_A")

    def test_timeout_resets_pending_streak(self):
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=2, timeout_ms=1000))

        confirmer.update("STATE_A", timestamp_ms=0)
        # 两次命中之间间隔超过 timeout_ms，视为不连续，重新计数。
        confirmed = confirmer.update("STATE_A", timestamp_ms=5000)

        self.assertEqual(confirmed, "UNKNOWN")

    def test_state_specific_confirm_frames_are_respected(self):
        signatures = self._signatures()
        # STATE_B 要求连续 3 帧才能确认。
        signatures["STATE_B"] = PageStateSignature(
            state="STATE_B",
            anchors=signatures["STATE_B"].anchors,
            min_confidence=0.88,
            min_anchor_hits=2,
            confirm_frames=3,
            timeout_ms=1000,
        )
        confirmer = ContinuousStateConfirmer(signatures)

        confirmer.update("STATE_B", timestamp_ms=0)
        confirmed_after_two = confirmer.update("STATE_B", timestamp_ms=100)
        confirmed_after_three = confirmer.update("STATE_B", timestamp_ms=200)

        self.assertEqual(confirmed_after_two, "UNKNOWN")
        self.assertEqual(confirmed_after_three, "STATE_B")

    def test_timeout_uses_gap_between_consecutive_hits_not_gap_from_first_hit(self):
        """审查发现 3（回归测试）：`confirm_frames=3` 时（对应 VICTORY_RESULT 的
        真实配置），超时判定必须比较“相邻两次命中之间”的间隔，而不是“距离
        连续序列第一次命中”的间隔。

        构造：timeout_ms=1000，三次命中分别发生在 t=0 / t=900 / t=1700。
        - 相邻间隔：900-0=900ms，1700-900=800ms，均未超过 1000ms → 应正常
          累计到 3 帧并确认为 STATE_A；
        - 若错误地用“距首次命中的间隔”判断（旧实现的 bug），第三帧的
          1700-0=1700ms > 1000ms 会被误判为超时中断，导致重新计数为 1，
          永远无法在第三帧就确认，退化为 confirm_frames=3 的状态“更早误
          触发重置”（对应 VICTORY_RESULT 的真实故障场景）。
        """
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=3, timeout_ms=1000))

        confirmed_after_one = confirmer.update("STATE_A", timestamp_ms=0)
        confirmed_after_two = confirmer.update("STATE_A", timestamp_ms=900)
        confirmed_after_three = confirmer.update("STATE_A", timestamp_ms=1700)

        self.assertEqual(confirmed_after_one, "UNKNOWN")
        self.assertEqual(confirmed_after_two, "UNKNOWN")
        self.assertEqual(confirmed_after_three, "STATE_A")

    def test_timeout_still_triggers_when_a_single_gap_exceeds_timeout(self):
        """与上一测试对照：只要有任意相邻两帧间隔本身就超过 timeout_ms，
        仍应正确判定为超时中断并重新计数（证明修复没有把超时判定彻底关闭，
        只是改成了“相邻帧间隔”而不是“距首帧间隔”）。"""
        confirmer = ContinuousStateConfirmer(self._signatures(confirm_frames=3, timeout_ms=1000))

        confirmer.update("STATE_A", timestamp_ms=0)
        confirmer.update("STATE_A", timestamp_ms=900)
        # 第二、三次命中之间间隔 1200ms > timeout_ms(1000ms)，中断重新计数为 1。
        confirmed_after_gap = confirmer.update("STATE_A", timestamp_ms=2100)
        self.assertEqual(confirmed_after_gap, "UNKNOWN")

        # 重新计数后再连续命中两次（间隔均在 timeout_ms 内）才能凑够 3 帧确认。
        confirmer.update("STATE_A", timestamp_ms=2200)
        confirmed_after_three_more = confirmer.update("STATE_A", timestamp_ms=2300)
        self.assertEqual(confirmed_after_three_more, "STATE_A")


if __name__ == "__main__":
    unittest.main()


class 首页不能被判成主城Tests(unittest.TestCase):
    """`MAIN_CITY` 的三个锚点必须**全部**命中。

    实机撞出来的误判：首页与主城**共用同一条底栏**（商城/英雄/国王/…），而
    `MAIN_CITY` 三个锚点里只有「合作模式入口」有区分度。`min_anchor_hits` 是 2 时，
    底栏那两个就够了；再按平均分比，MAIN_CITY（0.982）压过 HOME（0.937）。

    一直没被发现是因为参考截图 `windows图10` 自己的三个 HOME 锚点是满分，靠命中数
    3 > 2 险胜——换一张首页就翻车。

    认错的后果很实在：程序在首页上以为自己在主城，会去点「合作模式入口」，
    而现在还会去点「矿鼠之家入口」——两个坐标在首页上都是别的东西。
    """

    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.classifier = AnchorPageClassifier(
            signatures, build_anchor_matcher(signatures)
        )
        cls.signatures = signatures

    def _state(self, path: str) -> str:
        with Image.open(path) as image:
            return self.classifier.classify(image.convert("RGB")).state

    def test_主城要求三个锚点全中(self):
        """两个就够的话，任何带同款底栏的页面都能冒充主城。"""
        signature = self.signatures["MAIN_CITY"]

        self.assertEqual(signature.min_anchor_hits, len(signature.anchors))

    def test_带邀请挂件的首页不是主城(self):
        state = self._state(
            "用户游戏截图/接受组队邀请/01非战斗页面，右侧中部都有可能弹出合作邀请.png"
        )

        self.assertNotEqual(state, "MAIN_CITY")

    def test_战斗邀请弹框盖住时也不是主城(self):
        """弹框压暗底下的页面，而模板匹配对亮度线性变化免疫——底栏照样匹配得上。
        与矿区那处是同一类：只有「被挡住」这件事骗得过它。"""
        state = self._state(
            "用户游戏截图/接受组队邀请/02点击弹出的合作邀请提示，进入被邀请列表.png"
        )

        self.assertNotEqual(state, "MAIN_CITY")

    def test_真正的主城仍然认得出(self):
        for path in (
            "用户游戏截图/Windows图1_主城合作模式入口.png",
            "用户游戏截图/应用宝启动游戏截图.png",
            "用户游戏截图/矿鼠之家/矿未采集完.png",
            "用户游戏截图/矿鼠之家/有矿已经采集完了.png",
        ):
            with self.subTest(截图=path):
                self.assertEqual(self._state(path), "MAIN_CITY")


class 彩虹层的队员等待页也要认得出Tests(unittest.TestCase):
    """`MEMBER_WAITING` 的锚点不能取那颗**会变的大按钮**。

    实机会撞上的静默失效：非彩虹层那颗按钮写「等待队长进入挑战」，而从彩虹1层起
    换成「准备」/「取消准备」。原先三个锚点里的「等待队长文字」取的正是这块地方，
    彩虹层得分 0.000，三缺一 → `UNKNOWN` → 20 秒后暂停。

    **与「接受战斗邀请」无关**：从招募频道抢到任何彩虹层的队伍，今天就会这样。

    把会变的按钮当锚点是同一个教训的第二次——`UPGRADE_SELECTION` 曾把「刷新按钮」
    当锚点，本局刷新一用完，同一个面板就认不出来了。
    """

    #: 队员等待页的两张：都是游戏 2026-09 更新后的新布局，取自实机两次不同的
    #: 暂停留档（玩家列表、计时等动态内容不同，锚点区域逐像素相同）。一张建
    #: 模板、一张留出验证。彩虹层（准备/取消准备）与接受邀请后的新布局参考图
    #: 尚未拿到，旧布局那四张（加入队伍后／彩虹2层未准备／彩虹2层已准备／
    #: 接受邀请后）已随更新失效，不再参与本测试。
    _队员两张 = (
        "用户游戏截图/组队当队员/加入队伍后_合作券文字移到按钮下方.png",
        "用户游戏截图/组队当队员/加入队伍后_合作券文字移到按钮下方_留出.png",
    )

    #: 队长视角的三张。版式极像（同位置的「请离」、同一个「方案」图标），
    #: 认混的后果是队员去点挑战按钮的位置并按一局计入每日局数。
    _队长三张 = (
        "用户游戏截图/Windows图5_匹配成功.png",
        "用户游戏截图/匹配到队友.png",
        "用户游戏截图/Windows图3_组队大厅.png",
    )

    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.signatures = signatures
        cls.classifier = AnchorPageClassifier(
            signatures, build_anchor_matcher(signatures)
        )

    def _state(self, path: str) -> str:
        with Image.open(path) as image:
            return self.classifier.classify(image.convert("RGB")).state

    def test_两张队员等待页都判成MEMBER_WAITING(self):
        for path in self._队员两张:
            with self.subTest(截图=path):
                self.assertEqual(self._state(path), "MEMBER_WAITING")

    def test_队长视角的页面不能被判成队员等待页(self):
        for path in self._队长三张:
            with self.subTest(截图=path):
                self.assertNotEqual(self._state(path), "MEMBER_WAITING")

    #: 底部那颗大按钮占的地方（实测整颗按钮的外框）。它的文字随难度层与准备状态
    #: 而变，取自这块的锚点必然在某一类页面上归零。**不能只按 y 判**——右下角的
    #: 「方案」图标与它同处一条水平带，却是静态的。
    _按钮矩形 = (0.26, 0.860, 0.49, 0.086)

    def test_锚点里不许再出现那颗会变的按钮(self):
        """守住结论本身，而不只是守住当前这几张截图。"""
        bx, by, bw, bh = self._按钮矩形
        for anchor in self.signatures["MEMBER_WAITING"].anchors:
            region = anchor.region
            相交 = (
                region.x < bx + bw
                and bx < region.x + region.width
                and region.y < by + bh
                and by < region.y + region.height
            )
            with self.subTest(锚点=anchor.name):
                self.assertFalse(
                    相交,
                    msg=f"锚点「{anchor.name}」压在底部大按钮上，那颗按钮的文字会变",
                )


class 战斗邀请弹框Tests(unittest.TestCase):
    """别人邀请你打副本时弹出的那个框。

    最容易认混的是**队长自己那个「组队邀请」列表**（`INVITE_DIALOG`）——两个弹框
    版式几乎一样，连右上角那颗红叉都是同一张图（实测 0.989）。所以红叉**只当点击
    目标、不当锚点**：分最高却最没区分度，是「分高 ≠ 有区分度」的样本。
    """

    _弹框两张 = (
        "用户游戏截图/接受组队邀请/02点击弹出的合作邀请提示，进入被邀请列表.png",
        "用户游戏截图/组队当队员/队友邀请组队彩虹2.png",
    )

    @classmethod
    def setUpClass(cls):
        signatures = load_page_signatures()
        cls.signatures = signatures
        cls.classifier = AnchorPageClassifier(
            signatures, build_anchor_matcher(signatures)
        )

    def _state(self, path: str) -> str:
        with Image.open(path) as image:
            return self.classifier.classify(image.convert("RGB")).state

    def test_两张弹框都认得出(self):
        """一张两条邀请（第10层/第3层），一张只有一条（彩虹2层）。

        条数不同不能影响判定——锚点取的是弹框边框与标题，不是列表内容。
        """
        for path in self._弹框两张:
            with self.subTest(截图=path):
                self.assertEqual(self._state(path), "BATTLE_INVITE_DIALOG")

    def test_队长的组队邀请列表不会被认成它(self):
        state = self._state("用户游戏截图/Windows图4_邀请列表.png")

        self.assertEqual(state, "INVITE_DIALOG")

    def test_红叉不许当锚点(self):
        """两个弹框共用同一颗红叉，拿它当锚点等于把区分度让出去。"""
        for anchor in self.signatures["BATTLE_INVITE_DIALOG"].anchors:
            with self.subTest(锚点=anchor.name):
                self.assertNotIn("红叉", anchor.name)

    def test_滚动公告盖住标题仍认得出(self):
        """实机 2026-12-27 06:09：顶部公告滚过标题，原先三缺一，暂停。"""
        self.assertEqual(
            self._state("用户游戏截图/接受组队邀请/弹框_标题被滚动公告盖住.png"),
            "BATTLE_INVITE_DIALOG",
        )

    def test_全局门槛调低时队长列表仍不会被认成它(self):
        """使用者的置信度门槛是 0.6；那一页拿 0.6 量，列表的标题与按钮都过线。"""
        signatures = load_page_signatures(default_min_confidence=0.6)
        classifier = AnchorPageClassifier(signatures, build_anchor_matcher(signatures))
        for path, state in (
            ("用户游戏截图/Windows图4_邀请列表.png", "INVITE_DIALOG"),
            ("用户游戏截图/保卫宠物/邀请弹框_推荐.png", None),
            ("用户游戏截图/保卫宠物/邀请弹框_好友.png", None),
        ):
            with self.subTest(截图=path), Image.open(path) as image:
                got = classifier.classify(image.convert("RGB")).state
                self.assertNotEqual(got, "BATTLE_INVITE_DIALOG")
                if state:
                    self.assertEqual(got, state)

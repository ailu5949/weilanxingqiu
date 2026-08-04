from dataclasses import dataclass


@dataclass(frozen=True)
class Region:
    x: float
    y: float
    width: float
    height: float

    def to_pixels(self, image_width: int, image_height: int) -> tuple[int, int, int, int]:
        left = int(self.x * image_width)
        top = int(self.y * image_height)
        right = int((self.x + self.width) * image_width)
        bottom = int((self.y + self.height) * image_height)
        return left, top, right, bottom


class ActionGate:
    def __init__(self, click_points: dict[str, tuple[int, int]]):
        self.click_points = dict(click_points)

    def can_click(self, state_name: str) -> bool:
        return state_name in self.click_points


#: 模板取材与识别共用的**参考尺度**。识别前一律把画面缩放到这个尺寸。
#:
#: 取 598x1116 是因为页面签名的取材截图里多数是这个尺寸。
#:
#: **为什么要缩放**：实机画面尺寸取决于系统显示缩放与窗口大小，实测同一台机器
#: 125% 缩放下是 601x1124、关掉缩放是 481x899。模板按参考尺寸裁取，一旦画面比
#: 模板小，模板就比搜索区还大，匹配直接失败——只表现为「页面状态 UNKNOWN」。
#:
#: **住在这里而不是 `runner` 里**，是因为它有两个使用者，必须是同一个数：
#: runner 拿它缩放**画面**，各识别器拿它归一化**取材截图**。两边不一致时不会
#: 报任何错，只会让匹配分数悄悄下滑——难度层字模就这么栽过一次：取材截图全是
#: 561x1040，而 runner 把画面缩放到 598x1116，6.6% 的尺度差让「彩虹5层」在它
#: 自己的取材截图上被判成「彩虹7层」，实机难度筛选永远匹配不上，而单测全绿
#: （测试喂的是原生尺寸，走的是一条运行时从不存在的路径）。
REFERENCE_CLIENT_SIZE = (598, 1116)

"""未知页面边缘恢复预算，成功点击才记次数，拒绝不会耗掉预算。"""
from wechat_helper.actions import ActionOutcome


class UnknownEdgeRecovery:
    def __init__(self):
        self.reset()

    def reset(self):
        self.frames = 0
        self.clicks = 0
        self.pending = False

    def observe(self) -> bool:
        if self.pending or self.clicks >= 2:
            return False
        self.frames += 1
        if self.frames < 4:
            return False
        self.frames = 0
        self.pending = True
        return True

    def notify(self, outcome: ActionOutcome):
        self.pending = False
        if outcome in (ActionOutcome.EXECUTED, ActionOutcome.DRY_RUN):
            self.clicks += 1

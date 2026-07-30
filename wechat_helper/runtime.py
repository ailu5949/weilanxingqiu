from enum import Enum
import logging
import threading

# 顶层导入是安全的：`pause_reasons` 不 import 任何东西，构不成环。
from wechat_helper.pause_reasons import describe_pause_reason

logger = logging.getLogger(__name__)

START_HOTKEY = 0x77
STOP_HOTKEY = 0x78


class RuntimeState(Enum):
    STOPPED = "stopped"
    RUNNING = "running"
    PAUSED = "paused"
    UNKNOWN = "unknown"


class RuntimeController:
    def __init__(self):
        self.state = RuntimeState.STOPPED
        self.last_action: str | None = None
        self._lock = threading.RLock()

    def start(self) -> None:
        with self._lock:
            self.state = RuntimeState.RUNNING
            self.last_action = "start"

    def stop(self) -> None:
        with self._lock:
            self.state = RuntimeState.STOPPED
            self.last_action = None

    def pause(self, reason: str) -> None:
        """暂停运行并记录原因。

        日志放在这里而不是各调用点，是为了保证「任何一次暂停都不会静默」——
        无论是状态机、执行器还是主循环触发的暂停，使用者都能从日志看到原因。

        同一原因连续暂停只记一次：未知页面等情况每帧都会调用本方法，逐帧
        打印会把日志刷满，反而淹没真正的状态变化。恢复运行后再次暂停属于
        新事件，即便原因相同也会重新记录。

        日志里**中文在前、原因码在后**：读日志的是人，`pause_no_challenge_ticket`
        得先在脑子里翻一遍才知道是「票不够了」。原因码仍然保留，因为它是拿去
        grep 源码的唯一线索。`last_action` 存的始终是原始码——那是给程序看的。
        """
        with self._lock:
            is_new_event = self.state is not RuntimeState.PAUSED or self.last_action != reason
            self.state = RuntimeState.PAUSED
            self.last_action = reason
        if is_new_event:
            description = describe_pause_reason(reason)
            if description == reason:
                # 认不出的码：只打一次，别拼成「xxx（xxx）」那种重复。
                logger.warning("已暂停：%s", reason)
            else:
                logger.warning("已暂停：%s（%s）", description, reason)

    def toggle(self) -> None:
        if self.state in (RuntimeState.RUNNING, RuntimeState.PAUSED):
            self.stop()
        else:
            self.start()

    def handle_detected_state(self, detected_state: RuntimeState) -> None:
        if detected_state is RuntimeState.UNKNOWN:
            self.pause("pause_unknown_state")

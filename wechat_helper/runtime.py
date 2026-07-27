from enum import Enum
import logging
import threading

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
        """
        with self._lock:
            is_new_event = self.state is not RuntimeState.PAUSED or self.last_action != reason
            self.state = RuntimeState.PAUSED
            self.last_action = reason
        if is_new_event:
            logger.warning("已暂停：%s", reason)

    def toggle(self) -> None:
        if self.state in (RuntimeState.RUNNING, RuntimeState.PAUSED):
            self.stop()
        else:
            self.start()

    def handle_detected_state(self, detected_state: RuntimeState) -> None:
        if detected_state is RuntimeState.UNKNOWN:
            self.pause("pause_unknown_state")

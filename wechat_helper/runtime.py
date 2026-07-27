from enum import Enum
import threading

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
        with self._lock:
            self.state = RuntimeState.PAUSED
            self.last_action = reason

    def toggle(self) -> None:
        if self.state in (RuntimeState.RUNNING, RuntimeState.PAUSED):
            self.stop()
        else:
            self.start()

    def handle_detected_state(self, detected_state: RuntimeState) -> None:
        if detected_state is RuntimeState.UNKNOWN:
            self.pause("pause_unknown_state")

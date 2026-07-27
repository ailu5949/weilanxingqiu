from dataclasses import dataclass
import ctypes
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from PIL import Image, ImageGrab


user32 = ctypes.windll.user32


@dataclass(frozen=True)
class ClientBounds:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


def find_window_by_title(title: str) -> int | None:
    result: list[int] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if title in buffer.value and user32.IsWindowVisible(hwnd):
            result.append(hwnd)
            return False
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return result[0] if result else None


def get_client_bounds(hwnd: int) -> ClientBounds:
    client_rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
        raise OSError("无法读取微信游戏客户区")
    point = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(point)):
        raise OSError("无法换算微信游戏客户区坐标")
    return ClientBounds(
        left=point.x,
        top=point.y,
        right=point.x + client_rect.right,
        bottom=point.y + client_rect.bottom,
    )


def capture_client(hwnd: int) -> Image.Image:
    bounds = get_client_bounds(hwnd)
    return ImageGrab.grab(
        bbox=(bounds.left, bounds.top, bounds.right, bounds.bottom),
        include_layered_windows=True,
    )


def click_client_point(hwnd: int, x: int, y: int) -> None:
    bounds = get_client_bounds(hwnd)
    user32.SetCursorPos(bounds.left + x, bounds.top + y)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    user32.mouse_event(0x0004, 0, 0, 0, 0)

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

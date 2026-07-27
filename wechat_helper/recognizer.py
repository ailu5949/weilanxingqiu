from dataclasses import dataclass
from typing import Iterable

from PIL import Image, ImageChops, ImageStat


@dataclass(frozen=True)
class PageSignature:
    state: str
    reference: Image.Image
    region: tuple[int, int, int, int]
    threshold: float


class ImageMatcher:
    def score(
        self,
        frame: Image.Image,
        reference: Image.Image,
        region: tuple[int, int, int, int],
    ) -> float:
        left, top, right, bottom = region
        frame_crop = frame.crop(region).convert("RGB")
        reference_crop = reference.crop(region).convert("RGB")
        if frame_crop.size != reference_crop.size:
            reference_crop = reference_crop.resize(frame_crop.size, Image.Resampling.BILINEAR)
        difference = ImageChops.difference(frame_crop, reference_crop)
        mean_difference = sum(ImageStat.Stat(difference).mean) / 3
        return max(0.0, min(1.0, 1.0 - mean_difference / 255.0))


class StateRecognizer:
    def __init__(self, signatures: Iterable[PageSignature], matcher: ImageMatcher | None = None):
        self.signatures = list(signatures)
        self.matcher = matcher or ImageMatcher()

    def detect(self, frame: Image.Image) -> tuple[str, float]:
        best_state = "UNKNOWN"
        best_score = 0.0
        for signature in self.signatures:
            score = self.matcher.score(frame, signature.reference, signature.region)
            if score >= signature.threshold and score > best_score:
                best_state = signature.state
                best_score = score
        return best_state, best_score

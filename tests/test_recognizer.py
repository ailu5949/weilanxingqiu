import unittest
from pathlib import Path

from PIL import Image, ImageChops

from wechat_helper.recognizer import ImageMatcher, PageSignature, StateRecognizer


class RecognizerTests(unittest.TestCase):
    def test_identical_reference_region_has_perfect_score(self):
        image = Image.new("RGB", (20, 20), (20, 40, 60))
        matcher = ImageMatcher()

        score = matcher.score(image, image, (0, 0, 20, 20))

        self.assertEqual(score, 1.0)

    def test_different_reference_region_has_lower_score(self):
        image = Image.new("RGB", (20, 20), (20, 40, 60))
        other = Image.new("RGB", (20, 20), (200, 200, 200))
        matcher = ImageMatcher()

        score = matcher.score(image, other, (0, 0, 20, 20))

        self.assertLess(score, 0.5)

    def test_recognizer_returns_unknown_below_threshold(self):
        image = Image.new("RGB", (20, 20), (20, 40, 60))
        other = Image.new("RGB", (20, 20), (200, 200, 200))
        recognizer = StateRecognizer(
            [PageSignature("MAIN_CITY", other, (0, 0, 20, 20), 0.95)]
        )

        state, score = recognizer.detect(image)

        self.assertEqual(state, "UNKNOWN")
        self.assertLess(score, 0.95)

    def test_recognizer_returns_highest_matching_state(self):
        image = Image.new("RGB", (20, 20), (20, 40, 60))
        other = Image.new("RGB", (20, 20), (200, 200, 200))
        recognizer = StateRecognizer(
            [
                PageSignature("MAIN_CITY", image, (0, 0, 20, 20), 0.95),
                PageSignature("COOP_IDLE", other, (0, 0, 20, 20), 0.95),
            ]
        )

        state, score = recognizer.detect(image)

        self.assertEqual(state, "MAIN_CITY")
        self.assertEqual(score, 1.0)


if __name__ == "__main__":
    unittest.main()

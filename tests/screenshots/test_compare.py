"""Porównanie zrzutów na obrazach generowanych w teście, bez przeglądarki."""

import hashlib
import io

import pytest
from PIL import Image

from screenshots.compare import (
    DIFF_COLOR,
    PIXEL_TOLERANCE,
    compare_screenshots,
    image_hash,
    image_size,
)


def webp(width: int = 100, height: int = 50, color=(255, 255, 255), box=None, box_color=(0, 0, 0)):
    image = Image.new("RGB", (width, height), color)
    if box is not None:
        image.paste(Image.new("RGB", (box[2] - box[0], box[3] - box[1]), box_color), box[:2])
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", lossless=True)
    return buffer.getvalue()


def open_rgb(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "WEBP"
        return image.convert("RGB")


def test_identical_screenshots_have_zero_diff() -> None:
    page = webp(box=(10, 10, 30, 30))
    result = compare_screenshots(page, page)
    assert result.diff_percent == 0.0
    assert open_rgb(result.diff_webp).size == (100, 50)


def test_changed_block_gives_exact_percent_and_red_pixels() -> None:
    before = webp()
    after = webp(box=(0, 0, 25, 10))  # 250 z 5000 pikseli = 5%
    result = compare_screenshots(before, after)
    assert result.diff_percent == 5.0
    diff = open_rgb(result.diff_webp)
    assert diff.getpixel((5, 5)) == DIFF_COLOR
    # Niezmieniony piksel: wyszarzony i rozjaśniony, nie czerwony.
    assert diff.getpixel((80, 40)) != DIFF_COLOR


def test_small_rendering_noise_is_ignored() -> None:
    before = webp(color=(200, 200, 200))
    after = webp(color=(200 + PIXEL_TOLERANCE, 200, 200 - PIXEL_TOLERANCE))
    assert compare_screenshots(before, after).diff_percent == 0.0
    louder = webp(color=(200 + PIXEL_TOLERANCE + 1, 200, 200))
    assert compare_screenshots(before, louder).diff_percent == 100.0


def test_size_change_counts_new_area_as_changed() -> None:
    before = webp(100, 50)
    after = webp(100, 100)  # zrzut całej strony urósł o drugą połowę
    result = compare_screenshots(before, after)
    assert result.diff_percent == 50.0
    assert open_rgb(result.diff_webp).size == (100, 100)


def test_percent_is_rounded_to_two_places() -> None:
    before = webp(300, 100)
    after = webp(300, 100, box=(0, 0, 1, 1))  # 1 z 30000 pikseli
    assert compare_screenshots(before, after).diff_percent == pytest.approx(0.0, abs=0.01)


def test_hash_and_size() -> None:
    data = webp(64, 32)
    assert image_hash(data) == hashlib.sha256(data).hexdigest()
    assert image_size(data) == (64, 32)

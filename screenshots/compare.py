"""Porównanie zrzutu z poprzednim (F5): procent zmienionych pikseli i obraz różnicy.

Zrzuty są bezstratnym WebP, więc ta sama strona daje te same piksele. Mały próg na kanał
(PIXEL_TOLERANCE) odsiewa drobne różnice wygładzania czcionek między renderami.

Obraz różnicy: nowy zrzut wyszarzony i rozjaśniony, a zmienione piksele na czerwono, żeby
w panelu od razu było widać, gdzie strona się zmieniła.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageChops

# Różnica kanału (0–255), od której piksel uznajemy za zmieniony.
PIXEL_TOLERANCE = 16
DIFF_COLOR = (230, 30, 30)


@dataclass(frozen=True)
class Comparison:
    diff_percent: float
    """Odsetek zmienionych pikseli, 0–100, zaokrąglony do 2 miejsc."""
    diff_webp: bytes


def image_hash(webp: bytes) -> str:
    """Hash migawki `screenshot`: SHA-256 bajtów obrazu WebP (docs/api.md)."""
    return hashlib.sha256(webp).hexdigest()


def image_size(webp: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(webp)) as image:
        return image.size


def _load_rgb(data: bytes) -> Image.Image:
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGB")


def _on_canvas(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    if image.size == size:
        return image
    canvas = Image.new("RGB", size)
    canvas.paste(image, (0, 0))
    return canvas


def compare_screenshots(previous: bytes, current: bytes) -> Comparison:
    """Porównuje dwa zrzuty WebP. Obraz różnicy ma rozmiar większego z nich.

    Gdy rozmiary się różnią (np. zrzut całej strony urósł), obszar, który jest tylko
    w jednym z obrazów, liczymy jako zmieniony.
    """
    old, new = _load_rgb(previous), _load_rgb(current)
    width, height = max(old.width, new.width), max(old.height, new.height)
    size = (width, height)
    old_canvas, new_canvas = _on_canvas(old, size), _on_canvas(new, size)

    # Najwyższa różnica z trzech kanałów, potem próg: biały piksel = zmieniony.
    red, green, blue = ImageChops.difference(old_canvas, new_canvas).split()
    channel_max = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    mask = channel_max.point(lambda value: 255 if value > PIXEL_TOLERANCE else 0)

    # Obszar spoza wspólnej części obu obrazów jest zmieniony niezależnie od kolorów.
    common_w, common_h = min(old.width, new.width), min(old.height, new.height)
    if (common_w, common_h) != size:
        outside = Image.new("L", size, 255)
        outside.paste(0, (0, 0, common_w, common_h))
        mask = ImageChops.lighter(mask, outside)

    changed = mask.histogram()[255]
    diff_percent = round(100 * changed / (width * height), 2)

    background = ImageChops.blend(
        new_canvas.convert("L").convert("RGB"), Image.new("RGB", size, (255, 255, 255)), 0.6
    )
    background.paste(Image.new("RGB", size, DIFF_COLOR), (0, 0), mask)
    buffer = io.BytesIO()
    background.save(buffer, format="WEBP", lossless=True)
    return Comparison(diff_percent, buffer.getvalue())

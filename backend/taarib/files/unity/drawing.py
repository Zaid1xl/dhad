"""Draws letters the way TextMeshPro's own font maker does, and finds room for them in a texture."""

import io
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

_SDF, _MONO = 0x60, 0x02  # bits of Unity's GlyphRenderMode


@dataclass
class Letter:
    code: int
    left: int  # of the rectangle, from the pen, in pixels of the texture
    top: int  # above the baseline
    width: int
    height: int
    advance: float
    margin: int = 0
    pixels: np.ndarray | None = None  # with the margin around it, lowest row first


@lru_cache(8)
def _font(data: bytes, pixels: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(io.BytesIO(data), pixels, layout_engine=ImageFont.Layout.BASIC)


def letter(
    data: bytes, code: int, size: float, margin: int, mode: int, spread: float = 0, draw: bool = True
) -> Letter:
    """`size` is the height of an em and `margin` the empty border, both in pixels. `spread` is how far
    from the edge a distance reaches its limit."""
    # Distances are measured on a larger drawing, where a pixel is either inside or outside.
    fine = 16 if size < 24 else 8 if size < 64 else 4 if size < 128 else 2
    font, char = _font(data, max(1, round(size * fine))), chr(code)
    advance = font.getlength(char) / fine
    # Pillow's own box reaches from the pen to the next letter, so the ink is measured.
    x, y, right, bottom = font.getbbox(char, anchor="ls")
    image = Image.new("L", (max(1, right - x), max(1, bottom - y)))
    ImageDraw.Draw(image).text((-x, -y), char, font=font, fill=255, anchor="ls")
    if not (box := image.getbbox()):
        return Letter(code, 0, 0, 0, 0, advance, margin)
    left, top, right, bottom = box[0] + x, box[1] + y, box[2] + x, box[3] + y  # downwards from the baseline
    x0, x1 = left // fine, -(-right // fine)
    y0, y1 = top // fine, -(-bottom // fine)
    found = Letter(code, x0, -y0, x1 - x0, y1 - y0, advance, margin)
    if draw:
        edges = ((x0 - margin), (y0 - margin), (x1 + margin), (y1 + margin))
        cut = image.crop([edge * fine - (x, y)[n % 2] for n, edge in enumerate(edges)])
        found.pixels = _shade(np.asarray(cut), fine, mode, spread or margin + 1)[::-1]
    return found


def _shade(image: np.ndarray, fine: int, mode: int, spread: float) -> np.ndarray:
    high, wide = image.shape[0] // fine, image.shape[1] // fine

    def shrink(values: np.ndarray) -> np.ndarray:
        return values.reshape(high, fine, wide, fine).mean((1, 3))

    if not mode & _SDF:
        cover = shrink(image.astype(np.float32))
        return (np.where(cover >= 128, 255, 0) if mode & _MONO else cover.round()).astype(np.uint8)
    inside = (image >= 128).astype(np.uint8)
    distance = cv2.distanceTransform(inside, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - inside, cv2.DIST_L2, 5)
    # The edge lies between two pixels, half a pixel from the middle of both.
    distance = shrink(distance - np.where(inside, 0.5, -0.5)) / fine
    return (np.clip(0.5 + distance / (2 * spread), 0, 1) * 255).round().astype(np.uint8)


class Shelves:
    """Places rectangles in rows, in the free parts of a texture."""

    def __init__(self, free: list[tuple[int, int, int, int]]):
        self._free = [list(part) for part in free if part[2] > 0 and part[3] > 0]  # x, y, width, height
        self._rows: list[list[int]] = []  # x, y, width left, height

    def place(self, width: int, height: int) -> tuple[int, int] | None:
        for row in self._rows:
            if row[2] >= width and row[3] >= height:
                x, y = row[0], row[1]
                row[0] += width
                row[2] -= width
                return x, y
        for part in self._free:
            if part[2] >= width and part[3] >= height:
                x, y = part[0], part[1]
                self._rows.append([x + width, y, part[2] - width, height])
                part[1] += height
                part[3] -= height
                return x, y
        return None

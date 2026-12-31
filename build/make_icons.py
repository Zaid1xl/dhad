"""Makes every icon from build/logo.png. Run with `npm run icons` after changing the logo.

The logo is a dark square on a beige canvas. Its letter reaches past the square's right edge and is
beige too, so a plain crop would cut it. The square is widened around the whole letter instead.
"""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).parent
PUBLIC = HERE.parent / "app" / "renderer" / "public"
SQUARE = (152, 152, 348, 348)  # the dark square in logo.png
LETTER_RIGHT = 364  # where the letter ends, just inside its shadow
WORD = (158, 160, 230, 186)  # the small "DHAD"
RADIUS = 0.16
SCALE = 16  # drawn large, then reduced, so edges are smooth at every size


def letter_mask(logo: Image.Image, word: bool) -> Image.Image:
    """White where the logo's letter (and word) is, black everywhere else."""
    left, top, right, bottom = SQUARE
    light = np.array(logo.convert("L")).astype(float)
    dark, beige = light[top + 2, left + 2], light[2, 2]
    mask = np.clip((light - dark) / (beige - dark), 0, 1)
    # Past the square, only what its shadow encloses belongs to the letter.
    for y in range(light.shape[0]):
        shadow = np.flatnonzero(mask[y, right:] < 0.5) + right
        end = shadow[0] + 1 if len(shadow) and top <= y < 324 else right
        mask[y, end:] = 0
    mask[:top], mask[bottom:] = 0, 0
    if not word:
        x0, y0, x1, y1 = WORD
        mask[y0:y1, x0:x1] = 0
    return Image.fromarray((mask * 255).astype(np.uint8))


def bridge(logo: Image.Image) -> list[tuple[float, float]]:
    """The letter's edge between the square and its shadow, where it is beige on beige.

    A curve through the visible edge on both sides fills it in.
    """
    light = np.array(logo.convert("L")).astype(float)
    middle = (light[SQUARE[1] + 2, SQUARE[0] + 2] + light[2, 2]) / 2
    points = []
    for x in range(330, 346):  # the top edge, inside the square
        y = next(y for y in range(200, 260) if light[y, x] > middle)
        points.append((x + 0.5, y - (light[y, x] - middle) / (light[y, x] - light[y - 1, x]) + 0.5))
    for y in range(238, 262):  # the right edge, along the shadow
        x = next(x for x in range(349, 372) if light[y, x] < middle)
        points.append((x - (middle - light[y, x]) / (light[y, x - 1] - light[y, x]) + 0.5, y + 0.5))
    xs, ys = np.array(points).T
    centre = np.array([335.0, 250.0])
    angle = np.arctan2(ys - centre[1], xs - centre[0])
    radius = np.polyfit(angle, np.hypot(xs - centre[0], ys - centre[1]), 4)
    turn = np.linspace(angle.min(), angle.max(), 80)
    reach = np.polyval(radius, turn)
    return [tuple(centre), *zip(centre[0] + reach * np.cos(turn), centre[1] + reach * np.sin(turn))]


def icon(word: bool) -> Image.Image:
    logo = Image.open(HERE / "logo.png").convert("RGB")
    left, top, right, bottom = SQUARE
    colours = logo.getpixel((left + 2, top + 2)), logo.getpixel((2, 2))
    # The bar starts at the left edge, so the added width goes to the right, with an equal height.
    size = LETTER_RIGHT + 18 - left
    y = (top + bottom - size) // 2
    mask = letter_mask(logo, word).crop((left, y, left + size, y + size))
    big = size * SCALE
    mask = mask.resize((big, big), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(SCALE * 0.55))
    mask = mask.point(lambda v: max(0, min(255, (v - 128) * 6 + 128)))  # crisp edge again
    curve = [((px - left) * SCALE, (py - y) * SCALE) for px, py in bridge(logo)]
    ImageDraw.Draw(mask).polygon(curve, fill=255)
    art = Image.composite(Image.new("RGB", mask.size, colours[1]), Image.new("RGB", mask.size, colours[0]), mask)
    corners = Image.new("L", mask.size)
    ImageDraw.Draw(corners).rounded_rectangle((0, 0, big - 1, big - 1), big * RADIUS, fill=255)
    art.putalpha(corners)
    return art


def main() -> None:
    full, plain = icon(word=True), icon(word=False)

    def at(size: int) -> Image.Image:
        # The word is a smudge on small icons.
        return (full if size >= 96 else plain).resize((size, size), Image.Resampling.LANCZOS)

    PUBLIC.mkdir(exist_ok=True)
    at(512).save(HERE / "icon.png")
    at(256).save(PUBLIC / "logo.png")
    # The picture beside the installer's last page. Windows wants exactly this size and format.
    side = Image.new("RGB", (164, 314), "#161513")
    mark = at(108)
    side.paste(mark, (28, 103), mark)
    side.save(HERE / "installer.bmp")
    sizes = [256, 128, 96, 64, 48, 40, 32, 24, 20, 16]
    frames = [at(size) for size in sizes]
    frames[0].save(HERE / "icon.ico", sizes=[(s, s) for s in sizes], append_images=frames[1:])


if __name__ == "__main__":
    main()

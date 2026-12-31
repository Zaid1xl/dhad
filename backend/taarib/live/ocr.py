"""Finds and reads text in a picture, and groups it into the blocks a person sees."""

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache

import numpy as np

from .capture import Region

# One thread: the engine is not re-entrant, and two reads at once would only slow the game.
WORKER = ThreadPoolExecutor(1, thread_name_prefix="ocr")
MIN_CONFIDENCE = 0.7
# Left alone the engine takes every core and enlarges a thin subtitle strip to 6000 pixels.
_THREADS = 4
_MAX_SIDE = 1600


@dataclass(frozen=True)
class Text:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    line_height: float = 0.0

    @property
    def height(self) -> float:
        return self.line_height or self.y1 - self.y0

    @property
    def middle(self) -> float:
        return (self.y0 + self.y1) / 2


@cache
def _engine():
    from rapidocr import RapidOCR

    engine = RapidOCR(
        params={
            "Global.log_level": "critical",
            "Det.limit_type": "max",
            "Det.limit_side_len": _MAX_SIDE,
            "EngineConfig.onnxruntime.intra_op_num_threads": _THREADS,
        }
    )
    logging.getLogger("RapidOCR").setLevel(logging.CRITICAL)
    return engine


def warm_up() -> None:
    """Loading takes about a second, better spent before the first subtitle."""
    _engine()


def read(image: np.ndarray) -> list[Text]:
    """Lines of text, top to bottom. Slow, so run it on WORKER."""
    found = _engine()(image, use_cls=False)
    if found.boxes is None or not found.txts:
        return []
    lines = []
    for box, text, score in zip(found.boxes, found.txts, found.scores):
        if score < MIN_CONFIDENCE or not text.strip():
            continue
        x0, y0 = box.min(axis=0)
        x1, y1 = box.max(axis=0)
        lines.append(Text(text.strip(), float(x0), float(y0), float(x1), float(y1)))
    return _join_rows(lines, gap=0.5)


def _join_rows(lines: list[Text], gap: float) -> list[Text]:
    """Puts back together a row that was found in pieces, and sorts everything for reading."""
    rows: list[list[Text]] = []
    for line in sorted(lines, key=lambda n: n.middle):
        row = rows[-1] if rows else None
        if row and abs(line.middle - row[0].middle) < 0.5 * min(line.height, row[0].height):
            row.append(line)
        else:
            rows.append([line])
    result: list[Text] = []
    for row in rows:
        row.sort(key=lambda n: n.x0)
        merged = [row[0]]
        for line in row[1:]:
            last = merged[-1]
            if line.x0 - last.x1 < gap * min(last.height, line.height):
                merged[-1] = Text(
                    f"{last.text} {line.text}",
                    last.x0,
                    min(last.y0, line.y0),
                    max(last.x1, line.x1),
                    max(last.y1, line.y1),
                )
            else:
                merged.append(line)
        result += merged
    return result


def _glue(first: str, second: str) -> str:
    if re.search(r"[a-z]-$", first) and second[:1].islower():
        return first[:-1] + second
    return f"{first} {second}"


def subtitle(lines: list[Text]) -> str:
    """Everything in the region as one sentence: a subtitle wraps only because it is long."""
    text = ""
    for line in lines:
        text = _glue(text, line.text) if text else line.text
    return text


def bounds(lines: list[Text], image: np.ndarray) -> Region | None:
    """Where the text is, as fractions of the picture."""
    if not lines:
        return None
    height, width = image.shape[:2]
    x0, y0 = min(n.x0 for n in lines) / width, min(n.y0 for n in lines) / height
    x1, y1 = max(n.x1 for n in lines) / width, max(n.y1 for n in lines) / height
    return x0, y0, x1 - x0, y1 - y0


def blocks(lines: list[Text]) -> list[Text]:
    """Joins wrapped paragraphs, but keeps menu entries, headings and bullet lists apart."""
    done: list[list[Text]] = []
    for line in lines:
        home = next((b for b in reversed(done) if _continues(b, line)), None)
        if home:
            home.append(line)
        else:
            done.append([line])
    return [
        Text(
            subtitle(block),
            min(n.x0 for n in block),
            min(n.y0 for n in block),
            max(n.x1 for n in block),
            max(n.y1 for n in block),
            sum(n.height for n in block) / len(block),
        )
        for block in done
    ]


def _continues(block: list[Text], line: Text) -> bool:
    last = block[-1]
    small, large = sorted((last.height, line.height))
    if large > 1.4 * small or not -0.5 * small < line.y0 - last.y1 < 0.9 * small:
        return False
    aligned = abs(line.x0 - last.x0) < large or abs(line.x0 + line.x1 - last.x0 - last.x1) < 2 * large
    if not aligned:
        return False
    if line.text[0].islower():
        return True
    # A capital may still be mid-sentence ("... the / Ashen King"), when the line above is full.
    widest = max(line.x1 - line.x0, *(n.x1 - n.x0 for n in block))
    return (
        last.text[-1] not in ".!?:;"
        and len(last.text.split()) >= 4
        and last.x1 - last.x0 > 0.8 * widest
    )


def colours(image: np.ndarray, block: Text) -> tuple[str, str]:
    """The block's own background and text colours, so its translation looks at home."""
    x0, y0 = max(0, int(block.x0)), max(0, int(block.y0))
    area = image[y0 : int(block.y1) + 1, x0 : int(block.x1) + 1].reshape(-1, 3).astype(np.float32)
    if not len(area):
        return "#101010", "#ffffff"
    back = np.median(area, axis=0)
    distance = np.abs(area - back).sum(axis=1)
    ink = np.median(area[distance >= np.quantile(distance, 0.93)], axis=0)
    if _contrast(back, ink) < 4.5:
        black, white = np.zeros(3), np.full(3, 255.0)
        ink = max((black, white), key=lambda c: _contrast(back, c))
    return _hex(back), _hex(ink)


def _hex(bgr: np.ndarray) -> str:
    b, g, r = (int(round(float(c))) for c in bgr)
    return f"#{r:02x}{g:02x}{b:02x}"


def _contrast(one: np.ndarray, two: np.ndarray) -> float:
    """WCAG contrast ratio."""

    def light(bgr):
        c = np.asarray(bgr) / 255
        c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
        return float(c @ np.array([0.0722, 0.7152, 0.2126]))

    low, high = sorted((light(one), light(two)))
    return (high + 0.05) / (low + 0.05)

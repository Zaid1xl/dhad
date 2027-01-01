"""Finds and reads text in a picture, and groups it into the blocks a person sees."""

import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache

import numpy as np

from .diff import Region

# One thread: the engine is not re-entrant, and two reads at once would only slow the game.
WORKER = ThreadPoolExecutor(1, thread_name_prefix="ocr")
MIN_CONFIDENCE = 0.7
Recall = Callable[[float, float, float, float], str | None]
# Left alone the engine takes every core and enlarges a thin subtitle strip to 6000 pixels.
_THREADS = 4
# Text is looked for in a smaller copy and then read from the full picture. Looking takes most of
# the time, and measured at 1080p these sizes still find 8 point text.
STILL_SIDE = 1600  # one careful look, for snapshots
STRIP_SIDE = 768
SCREEN_SIDE = 960
_MARGIN = 0.02  # of the height, read around a change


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


_warm: list[bool] = []


@cache
def _engine():
    from rapidocr import RapidOCR
    from rapidocr.inference_engine.onnxruntime.main import OrtInferSession

    options = OrtInferSession._init_sess_opts

    def patient(cfg):
        # Idle threads would otherwise spin between readings and take the game's processor time.
        made = options(cfg)
        made.add_session_config_entry("session.intra_op.allow_spinning", "0")
        return made

    OrtInferSession._init_sess_opts = staticmethod(patient)
    engine = RapidOCR(
        params={
            "Global.log_level": "critical",
            "Det.limit_type": "max",
            "Det.limit_side_len": STILL_SIDE,
            "EngineConfig.onnxruntime.intra_op_num_threads": _THREADS,
        }
    )
    logging.getLogger("RapidOCR").setLevel(logging.CRITICAL)
    return engine


def warm_up() -> None:
    """Loading takes about a second, and so does the first reading. Better before the first line."""
    if not _warm:
        read(np.zeros((160, STRIP_SIDE, 3), np.uint8), STRIP_SIDE)
        _engine()._load_rec_model()
        _warm.append(True)


def read(image: np.ndarray, side: int = STILL_SIDE, recall: Recall | None = None) -> list[Text]:
    """Lines of text, top to bottom. Slow, so run it on WORKER.

    recall: gives the text of a box that is known to look as before, which saves reading it."""
    from rapidocr.ch_ppocr_rec import TextRecInput
    from rapidocr.utils.process_img import get_rotate_crop_image

    engine = _engine()
    engine._load_det_model().limit_side_len = side
    found = engine(image, use_det=True, use_cls=False, use_rec=False)
    if found.boxes is None or not len(found.boxes):
        return []
    lines, unread = [], []
    for corners in found.boxes:
        corners = np.asarray(corners, np.float32)
        x0, y0, x1, y1 = (float(v) for v in (*corners.min(axis=0), *corners.max(axis=0)))
        text = recall and recall(x0, y0, x1, y1)
        if text:
            lines.append(Text(text, x0, y0, x1, y1))
        else:
            unread.append((get_rotate_crop_image(image, corners.copy()), (x0, y0, x1, y1)))
    if unread:
        answer = engine._load_rec_model()(TextRecInput(img=[crop for crop, _ in unread]))
        for (_, box), text, score in zip(unread, answer.txts or (), answer.scores or ()):
            if score >= MIN_CONFIDENCE and text.strip():
                lines.append(Text(text.strip(), *box))
    return _join_rows(lines, gap=0.5)


def reread(
    image: np.ndarray, known: list[Text], area: Region, same: Callable[[Text], bool]
) -> list[Text]:
    """Like read, but looks only where the picture changed and keeps the known lines elsewhere.

    same: whether a known line still looks as it did, so that only its place is needed."""
    height, width = image.shape[:2]
    x, y, w, h = area
    margin = _MARGIN * height
    box = [x * width - margin, y * height - margin, (x + w) * width + margin, (y + h) * height + margin]
    kept = list(known)
    while touched := [n for n in kept if _touches(n, box)]:  # never cut a line in two
        kept = [n for n in kept if n not in touched]
        box = [
            min(box[0], *(n.x0 - 4 for n in touched)), min(box[1], *(n.y0 - 4 for n in touched)),
            max(box[2], *(n.x1 + 4 for n in touched)), max(box[3], *(n.y1 + 4 for n in touched)),
        ]  # fmt: skip
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(width, int(box[2])), min(height, int(box[3]))
    part = image[y0:y1, x0:x1]
    if part.size > 0.6 * image.size:
        x0, y0, part = 0, 0, image
    unchanged = [n for n in known if same(n)]

    def recall(*box: float) -> str | None:
        placed = (box[0] + x0, box[1] + y0, box[2] + x0, box[3] + y0)
        return next((n.text for n in unchanged if _fits(n, placed)), None)

    longest = max(part.shape[:2])
    found = read(part, max(320, round(longest * SCREEN_SIDE / max(width, height))), recall)
    if part is image:
        return found
    moved = [Text(n.text, n.x0 + x0, n.y0 + y0, n.x1 + x0, n.y1 + y0, n.line_height) for n in found]
    return sorted(kept + moved, key=lambda n: (n.middle, n.x0))


def _fits(line: Text, box: tuple) -> bool:
    slack = 0.35 * line.height
    return all(abs(p - q) < slack for p, q in zip((line.x0, line.y0, line.x1, line.y1), box))


def _touches(line: Text, box: list[float]) -> bool:
    return line.x0 < box[2] and line.x1 > box[0] and line.y0 < box[3] and line.y1 > box[1]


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

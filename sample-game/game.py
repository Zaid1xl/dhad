"""A tiny "game" for trying Dhad. Start it with `npm run sample`.

It reads its text and font from the files next to it, and draws like an old engine: one letter
after the other from left to right, with no idea of Arabic. It reloads when a file changes.
"""

import configparser
import csv
import io
import json
import re
import sys
import tkinter as tk
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageTk

HERE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
SIZE = (960, 600)
INK, SOFT, GOLD = "#e8e6df", "#8f95a3", "#ffd166"


def read(path: str) -> str:
    return (HERE / path).read_text(encoding="utf-8-sig")


def load() -> dict:
    # The game's JSON has comments and trailing commas, which the standard parser refuses.
    loose = re.sub(r"^\s*//.*$", "", read("Localization/dialogue.json"), flags=re.MULTILINE)
    lines = json.loads(re.sub(r",(\s*[\]}])", r"\1", loose))["lines"]
    menu = {r["Key"]: r["English"] for r in csv.DictReader(io.StringIO(read("Localization/menu.csv")))}
    items = ET.fromstring(read("Localization/items.xml").encode())
    hints = configparser.ConfigParser(interpolation=None)
    hints.optionxform = str
    hints.read_string(read("Config/tutorial.ini"))
    cues = re.split(r"\n\s*\n", read("Subtitles/intro.srt").replace("\r\n", "\n").strip())
    return {
        "lines": [(line["speaker"], line["text"]) for line in lines],
        "menu": [menu[k] for k in ("menu.new", "menu.continue", "menu.options", "menu.quit")],
        "gold": menu["hud.gold"].replace("{0}", "25").replace("{1}", "Kael"),
        "item": items.find("item/name").text,
        "hint": hints["Tutorial"]["Hide"].replace("\\n", "\n"),
        "subtitle": "\n".join(cues[0].split("\n")[2:]),
    }


def draw(scene: int) -> Image.Image:
    image = Image.new("RGB", SIZE, "#14161c")
    pen = ImageDraw.Draw(image)
    # Read into memory, so the file stays free to be replaced.
    font_file = (HERE / "Fonts/GameFont-Regular.ttf").read_bytes()

    def font(size: int):
        return ImageFont.truetype(io.BytesIO(font_file), size, layout_engine=ImageFont.Layout.BASIC)

    def text(x, y, value, size=22, color=INK):
        pen.multiline_text((x, y), re.sub(r"<[^>]*>", "", value), color, font(size), spacing=8)

    game = load()
    for number, entry in enumerate(game["menu"]):
        text(40, 40 + number * 40, entry)
    text(330, 40, game["gold"], 20, GOLD)
    text(330, 80, game["item"], 20, SOFT)
    text(330, 130, game["hint"], 20, SOFT)
    text(330, 250, game["subtitle"], 20)
    speaker, line = game["lines"][scene % len(game["lines"])]
    pen.rectangle((40, 400, 920, 540), "#1f232d")
    text(64, 418, speaker, 20, GOLD)
    text(64, 460, line, 26)
    return image


class Window:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Dhad sample game")
        self.root.resizable(False, False)
        self.label = tk.Label(self.root, borderwidth=0, background="#14161c", foreground=INK)
        self.label.pack()
        tk.Label(self.root, text="Click or press Space for the next line", foreground="#555").pack()
        self.root.bind("<space>", self.next)
        self.label.bind("<Button-1>", self.next)
        self.scene, self.seen = 0, None
        self.watch()

    def next(self, _event):
        self.scene += 1
        self.seen = None

    def watch(self):
        try:
            now = [p.stat().st_mtime_ns for p in sorted(HERE.rglob("*")) if p.is_file()], self.scene
            if now != self.seen:
                self.picture = ImageTk.PhotoImage(draw(self.scene))
                self.label.configure(image=self.picture)
                self.seen = now
        except Exception as error:  # a file may be half replaced; try again in a moment
            print(f"Could not read the game's files: {error}", file=sys.stderr)
        self.root.after(300, self.watch)


if __name__ == "__main__":
    if len(sys.argv) > 2:  # game.py <folder> <picture.png>: draw once, without a window
        draw(1).save(sys.argv[2])
    else:
        Window().root.mainloop()

"""A pretend game for trying live mode: npm run demo

Subtitles change by themselves over a moving background. M opens a menu, for snapshot translate.
Space holds the current line. F11 toggles full screen.
"""

import ctypes
import math
import tkinter as tk

DIALOGUE = [
    "Aria: Kael, wake up. The gate is open.",
    "Kael: You went in alone? Are you hurt?",
    "Aria: I am fine. But I saw her down there.",
    "Kael: Who did you see?",
    "Aria: My sister. She told me not to follow, and then she was gone.",
    "",
    "Kael: Then we follow her. Are you ready?",
    "Aria: I have been ready for ten years.",
]
MENU = [
    (0.08, 0.08, 30, "SKILL TREE"),
    (0.08, 0.22, 20, "Shadow Step"),
    (0.08, 0.28, 14, "Teleport behind an enemy within 10 metres and\nstrike before they can turn around."),
    (0.08, 0.46, 20, "Iron Will"),
    (0.08, 0.52, 14, "Reduces damage taken by 15% while your health\nis below half."),
    (0.58, 0.22, 20, "Old Letter"),
    (0.58, 0.28, 14, "If you are reading this, the keep has already\nfallen. Do not look for me. Take the lantern\nand go north before the snow comes."),
    (0.58, 0.60, 16, "New Game"),
    (0.58, 0.66, 16, "Continue"),
    (0.58, 0.72, 16, "Options"),
    (0.58, 0.78, 16, "Quit"),
]  # fmt: skip
LINE_MS = 5000
FONT = "Segoe UI"


class Game:
    def __init__(self):
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        self.root = tk.Tk()
        self.root.title("Dhad Demo Game")
        self.root.geometry("1280x720+120+120")
        self.canvas = tk.Canvas(self.root, bg="#18222e", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.index, self.time, self.menu, self.held, self.full = 0, 0.0, False, False, False
        self.root.bind("m", lambda _: self.set(menu=not self.menu))
        self.root.bind("<space>", lambda _: self.set(held=not self.held))
        self.root.bind("<F11>", self.toggle_full)
        self.root.after(LINE_MS, self.advance)
        self.draw()

    def set(self, **values):
        self.__dict__.update(values)

    def toggle_full(self, _):
        self.full = not self.full
        self.root.attributes("-fullscreen", self.full)

    def advance(self):
        if not self.held and not self.menu:
            self.index = (self.index + 1) % len(DIALOGUE)
        self.root.after(LINE_MS, self.advance)

    def text(self, x, y, size, text, **options):
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            self.canvas.create_text(x + dx, y + dy, text=text, font=(FONT, size), fill="black", **options)
        self.canvas.create_text(x, y, text=text, font=(FONT, size), fill="white", **options)

    def draw(self):
        canvas, w, h = self.canvas, self.canvas.winfo_width(), self.canvas.winfo_height()
        canvas.delete("all")
        if self.menu:
            for x, y, size, text in MENU:
                self.text(x * w, y * h, size, text, anchor="nw")
        else:
            self.time += 0.05
            for n in range(9):
                x = (n * w / 7 + self.time * (30 + 9 * n)) % (w + 300) - 150
                y = h * (0.45 + 0.3 * math.sin(self.time * 0.4 + n))
                shade = 40 + n * 12
                canvas.create_oval(x - 120, y - 90, x + 120, y + 90, outline="",
                                   fill=f"#{shade:02x}{shade + 20:02x}{shade + 40:02x}")  # fmt: skip
            self.text(w / 2, h * 0.86, 22, DIALOGUE[self.index], width=w * 0.7, justify="center")
        self.root.after(33, self.draw)


if __name__ == "__main__":
    Game().root.mainloop()

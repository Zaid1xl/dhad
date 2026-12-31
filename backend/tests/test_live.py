import asyncio

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont
from test_translate import FakeProvider, api, fake  # noqa: F401  (fixtures)

from taarib.live import service
from taarib.live import diff, ocr, session, windows
from taarib.live.capture import crop
from taarib.live.context import ContextMemory
from taarib.live.ocr import Text
from taarib.providers.base import ProviderError
from taarib.store import Store
from taarib.translator import Line, translate


def picture(*texts, size=(1000, 160), shade=40):
    """texts: (x, y, font size, text)"""
    image = Image.new("RGB", size, (shade, shade, shade))
    draw = ImageDraw.Draw(image)
    for x, y, points, text in texts:
        draw.text((x, y), text, font=ImageFont.truetype("segoeui.ttf", points), fill="white")
    return np.array(image)[:, :, ::-1].copy()


# Diffing


def test_picture_diff_sees_a_word_but_not_noise():
    base = picture((60, 60, 30, "Open the gate"))
    noise = np.random.default_rng(0).integers(-4, 5, base.shape)
    noisy = np.clip(base.astype(int) + noise, 0, 255).astype(np.uint8)
    old = diff.fingerprint(base)
    assert not diff.picture_changed(old, diff.fingerprint(noisy))
    assert diff.picture_changed(old, diff.fingerprint(picture((60, 60, 30, "Open the gates"))))
    assert diff.picture_changed(None, old)


@pytest.mark.parametrize(
    "old, new, same",
    [
        ("I will find lllya", "l wiII find Illya.", True),
        ("Take the lantern and go north", "Take the lanterm and go north", True),
        ("He is here", "She is here", False),
        ("You have 5 gold coins left", "You have 6 gold coins left", False),
        ("We go north at dawn today", "We go south at dawn today", False),
        ("Do not", "Do not open it", False),
        ("", "", True),
        ("", "Hello", False),
    ],
)
def test_same_text(old, new, same):
    assert diff.same_text(old, new) is same


def test_tracker_waits_for_typed_text_and_reports_once():
    tracker = diff.Tracker()
    typed = ["The", "The gate", "The gate is", "The gate is open."]
    assert [tracker.feed(t, n * 0.15) for n, t in enumerate(typed)] == [None] * 4
    assert tracker.feed("The gate is open.", 1.0) == "The gate is open."
    assert tracker.feed("The gate is open", 1.2) is None
    assert tracker.feed("", 2.0) is None  # one missed reading is not the end of the line
    assert tracker.feed("The gate is open.", 2.2) is None
    assert tracker.feed("", 3.0) is None
    assert tracker.feed("", 3.6) == ""


# Context memory


def test_context_keeps_the_last_four_in_spoken_order():
    memory = ContextMemory()
    for n in (1, 2, 3, 5, 4, 6):
        memory.add(n, f"line number {n}", str(n))
    assert [line["arabic"] for line in memory.lines()] == ["3", "4", "5", "6"]
    memory.clear()
    assert memory.lines() == []


def test_context_replaces_a_half_typed_line_and_skips_the_line_itself():
    memory = ContextMemory()
    memory.add(1, "Who did you see?", "a")
    memory.add(2, "My sister", "b")
    memory.add(3, "My sister. She is gone.", "c")
    assert [line["arabic"] for line in memory.lines()] == ["a", "c"]
    assert [line["arabic"] for line in memory.before("My sister. She is gone.")] == ["a"]


def test_context_switched_off_forgets_and_collects_nothing():
    memory = ContextMemory()
    memory.add(1, "Who did you see?", "a")
    memory.enable(False)
    memory.add(2, "My sister.", "b")
    assert memory.lines() == [] and memory.before("Where?") == []
    memory.enable(True)
    memory.add(3, "Where?", "c")
    assert len(memory.lines()) == 1


def test_history_reaches_the_model_and_the_cache_key(tmp_path):
    store, provider = Store(tmp_path / "t.db"), FakeProvider()
    past = [{"text": "Who did you see?", "arabic": "من رأيتِ؟"}]

    def go(history=None, **options):
        return asyncio.run(
            translate(store, provider, "m", "low", store.game(1), "novel", [Line("My sister.")],
                      history=history, **options)  # fmt: skip
        )[0]

    assert go()["status"] == "translated" and "previous" not in provider.requests[0]
    assert go(past)["status"] == "translated"
    assert provider.requests[1]["previous"] == past
    assert len(provider.requests[1]["lines"]) == 1
    assert go(past)["status"] == "cached"
    store.edit_translation(go(past)["id"], "أختي.")
    assert go([{"text": "x", "arabic": "y"}])["text"] == "أختي."  # an edit wins after any history
    assert go(past, force=True, keep_edits=True)["text"] == "أختي."
    assert len(provider.requests) == 2
    assert go(past, force=True)["status"] == "translated"
    store.close()


# Reading


def test_reads_a_subtitle():
    image = picture((60, 40, 30, "Kael: You went in alone?"), (60, 82, 30, "Are you hurt?"))
    assert ocr.subtitle(ocr.read(image)) == "Kael: You went in alone? Are you hurt?"
    assert ocr.read(picture()) == []


def test_blocks_join_paragraphs_but_not_menus():
    def line(text, x, y, width, height=20):
        return Text(text, x, y, x + width, y + height)

    paragraph = [
        line("Teleport behind an enemy within", 10, 100, 300),
        line("ten metres.", 10, 124, 110),
        line("Cooldown: 12 seconds.", 10, 148, 200),
    ]
    menu = [line(t, 600, 100 + 24 * n, 90) for n, t in enumerate(("New Game", "Continue", "Quit"))]
    heading = [line("Shadow Step", 10, 60, 180, 34)]
    found = [b.text for b in ocr.blocks(heading + paragraph + menu)]
    assert found == [
        "Shadow Step", "Teleport behind an enemy within ten metres.", "Cooldown: 12 seconds.",
        "New Game", "Continue", "Quit",
    ]  # fmt: skip


def test_snapshot_leaves_single_letters_alone(monkeypatch):
    texts = [Text("O", 10, 10, 90, 90), Text("Options", 10, 200, 150, 230)]
    monkeypatch.setattr(service.ocr, "read", lambda _: texts)
    found = service._read_blocks(np.zeros((300, 300, 3), np.uint8))
    assert [b["text"] for b in found] == ["Options"]


def test_block_colours():
    image = picture((20, 40, 40, "Options"), size=(300, 120), shade=20)
    back, ink = ocr.colours(image, Text("Options", 20, 45, 170, 95))
    assert back == "#141414" and int(ink[1:3], 16) > 200


def test_crop_skips_the_title_bar():
    frame = np.zeros((130, 110, 4), np.uint8)
    frame[30 + 50 :, 5:105] = 255  # lower half of a 100x100 picture under a 30 px title bar
    cut = crop(frame, (0, 0, 110, 130), (5, 30, 100, 100), (0, 0.5, 1, 0.5))
    assert cut.shape == (50, 100, 3) and cut.min() == 255


# A whole run, with a pretend window


class FakeCapture:
    closed = False
    stopped = False

    def __init__(self):
        self.image = None

    def stop(self):
        self.stopped = True


def live_run(monkeypatch, script, translate_line):
    """Runs `script(capture_text, session)` against a session whose window shows given text."""
    monkeypatch.setattr(windows, "exists", lambda _: True)
    monkeypatch.setattr(windows, "on_screen", lambda _: True)
    monkeypatch.setattr(windows, "client_rect", lambda _: (0, 0, 100, 100))
    monkeypatch.setattr(session, "reading_time", lambda _: 0.3)
    events, screen, reads = [], {"text": ""}, []

    def read(_):
        reads.append(screen["text"])
        return screen["text"], (0.25, 0.5, 0.5, 0.5)

    async def main():
        capture = FakeCapture()
        live = session.Session(
            windows.Window(1, "g", "g.exe"), (0, 0.5, 1, 0.5), capture, translate_line,
            ContextMemory(), events.append, read,
        )  # fmt: skip

        def show(text):
            screen["text"] = text
            shade = sum(map(ord, text)) % 200
            capture.image = np.full((40, 200, 3), shade, np.uint8)

        show("")
        task = asyncio.create_task(live.run())
        await script(show, live)
        capture.closed = True
        await asyncio.wait_for(task, 2)
        assert capture.stopped

    asyncio.run(main())
    return events, reads


def ok(text):
    return {"text": f"ar:{text}", "status": "translated", "error": None}


def test_session_translates_changes_only_and_passes_history(monkeypatch):
    calls = []

    async def translate_line(text, history, force):
        calls.append((text, [h["text"] for h in history], force))
        return ok(text)

    async def script(show, live):
        show("Who is there?")
        await asyncio.sleep(1.2)
        show("Only me, Aria.")
        await asyncio.sleep(1.0)
        live.force()
        await asyncio.sleep(0.4)
        live.set_paused(True)
        show("You should not see this.")
        await asyncio.sleep(0.7)
        live.set_paused(False)
        show("")
        await asyncio.sleep(0.9)

    events, reads = live_run(monkeypatch, script, translate_line)
    assert calls == [
        ("Who is there?", [], False),
        ("Only me, Aria.", ["Who is there?"], False),
        ("Only me, Aria.", ["Who is there?"], True),
    ]
    assert len(reads) <= 6  # still pictures are not read again
    assert [e["text"] for e in events if e["type"] == "line"][-1] == "ar:Only me, Aria."
    assert any(e["type"] == "clear" for e in events)
    # The box comes back as a fraction of the window, not of the region.
    assert next(e for e in events if e["type"] == "line")["box"] == (0.25, 0.75, 0.5, 0.25)


def test_session_never_goes_back_to_an_older_line(monkeypatch):
    async def translate_line(text, history, force):
        await asyncio.sleep(1.5 if text == "Slow line" else 0.05)
        return ok(text)

    async def script(show, live):
        show("Slow line")
        await asyncio.sleep(0.8)
        show("Quick answer")
        await asyncio.sleep(1.6)

    events, _ = live_run(monkeypatch, script, translate_line)
    assert [e["text"] for e in events if e["type"] == "line"] == ["ar:Quick answer"]


def test_session_reports_engine_errors_and_goes_on(monkeypatch):
    async def translate_line(text, history, force):
        if text == "First":
            raise ProviderError("rate_limit", "slow down")
        return ok(text)

    async def script(show, live):
        show("First")
        await asyncio.sleep(0.9)
        assert live.problem["code"] == "rate_limit"
        show("Second")
        await asyncio.sleep(0.9)
        assert live.problem is None

    events, _ = live_run(monkeypatch, script, translate_line)
    assert [(e["text"], e["error"]) for e in events if e["type"] == "line"] == [
        ("", "rate_limit"),
        ("ar:Second", None),
    ]


# Settings and routes


def test_live_settings_save_in_part(api):  # noqa: F811
    saved = api.patch("/api/settings", json={"live": {"size": 40, "hotkeys": {"pause": "F9"}}}).json()
    assert saved["live"]["size"] == 40 and saved["live"]["font"] == "IBM Plex Sans Arabic"
    assert saved["live"]["hotkeys"]["pause"] == "F9" and saved["live"]["hotkeys"]["snapshot"] == "Alt+T"
    assert api.patch("/api/settings", json={"live": {"size": 4}}).status_code == 422
    assert api.patch("/api/settings", json={"live": {"position": "middle"}}).status_code == 422


def test_live_routes_without_a_window(api):  # noqa: F811
    reply = api.post("/api/live/start", json={"hwnd": 1})
    assert reply.status_code == 409 and reply.json()["detail"]["code"] == "no_window"
    assert api.post("/api/live/pause").json()["running"] is False
    assert api.delete("/api/live/context").json()["context"] == []
    outside = api.put("/api/live/region", json={"hwnd": 1, "region": [0.9, 0.9, 0.5, 0.5]})
    assert outside.status_code == 422
    assert isinstance(api.get("/api/live/windows").json(), list)

import asyncio
import time

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont
from test_translate import FakeProvider, api, fake  # noqa: F401  (fixtures)

from taarib.live import diff, ocr, screen, service, session, windows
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


def test_changed_area_is_where_the_new_text_is():
    empty = diff.fingerprint(picture(size=(960, 540)), 960)
    text = diff.fingerprint(picture((600, 400, 30, "Continue"), size=(960, 540)), 960)
    x, y, width, height = diff.changed_area(empty, text)
    assert 0.55 < x < 0.63 and 0.68 < y < 0.8 and width < 0.2 and height < 0.15
    assert diff.changed_area(text, text) is None
    assert diff.changed_area(None, text) == (0, 0, 1, 1)


def test_a_text_is_recognised_over_a_moving_scene_but_not_when_replaced():
    def scene(text, shift):
        image = Image.new("RGB", (960, 540), (24, 34, 46))
        draw = ImageDraw.Draw(image)
        draw.ellipse((200 + shift, 380, 500 + shift, 560), fill=(90, 110, 130))
        font = ImageFont.truetype("segoeui.ttf", 28)
        draw.text((300, 450), text, font=font, fill="white", stroke_width=2, stroke_fill="black")
        return diff.fingerprint(np.array(image)[:, :, ::-1].copy(), 960)

    box = (300 / 960, 450 / 540, 330 / 960, 40 / 540)
    old = scene("Kael: Who did you see?", 0)
    assert diff.alike(old, scene("Kael: Who did you see?", 40), box)
    assert not diff.alike(old, scene("Aria: My sister is gone.", 0), box)
    assert not diff.alike(old, scene("", 40), box)
    assert not diff.settled(scene("Kael: Who", 0), scene("Kael: Who did", 0), (300 / 960, 450 / 540, 130 / 960, 40 / 540), 0.07)


def test_tracker_waits_for_typed_text_and_reports_once():
    tracker = diff.Tracker()
    typed = ["The", "The gate", "The gate is", "The gate is open."]
    assert [tracker.feed(t, n * 0.1, True, n * 0.1 - 0.1) for n, t in enumerate(typed) if n] == [None] * 3
    assert tracker.unsure
    assert tracker.feed("The gate is open.", 0.45) == "The gate is open."
    assert not tracker.unsure


def test_tracker_ignores_misreadings_of_the_same_line():
    tracker = diff.Tracker()
    tracker.accept("The gate is open, Aria.")
    for noisy in ("The gate is open Aria", "The gate is open, Aria..", "The  gate is 0pen, Aria.", "The gate is open, Arla."):
        assert tracker.feed(noisy, 9.0, True, 1.0) is None, noisy
        assert not tracker.unsure


def test_tracker_needs_one_reading_of_a_still_picture():
    tracker = diff.Tracker()
    assert tracker.feed("Who is there?", 1.0, True, 0.9) == "Who is there?"  # reading took 0.1 s
    assert tracker.feed("New Game", 2.0, True, 1.9) is None  # no full stop, so it may go on
    assert tracker.feed("New Game", 2.15, True, 1.9) == "New Game"
    assert tracker.feed("", 3.0) is None  # one missed reading is not the end of the line
    assert tracker.feed("", 3.2) == ""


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
        self.image, self.at = None, 0.0

    def stop(self):
        self.stopped = True


def live_run(monkeypatch, script, translate_line):
    """Runs `script(capture_text, session)` against a session whose window shows given text."""
    monkeypatch.setattr(windows, "exists", lambda _: True)
    monkeypatch.setattr(windows, "on_screen", lambda _: True)
    monkeypatch.setattr(windows, "client_rect", lambda _: (0, 0, 100, 100))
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
            capture.image, capture.at = np.full((40, 200, 3), shade, np.uint8), time.monotonic()

        show("")
        task = asyncio.create_task(live.run())
        await script(show, live)
        seen = list(events)  # before closing takes everything away
        capture.closed = True
        await asyncio.wait_for(task, 2)
        assert capture.stopped
        return seen

    return asyncio.run(main()), reads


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


def test_only_the_latest_line_counts(monkeypatch):
    """B speaks while A is being translated: A is stopped at once, and B does not wait for it."""
    started, stopped = {}, []

    async def translate_line(text, history, force):
        started[text] = time.monotonic()
        try:
            await asyncio.sleep(3 if text == "Slow line." else 0.05)
        except asyncio.CancelledError:
            stopped.append(text)
            raise
        return ok(text)

    async def script(show, live):
        show("Slow line.")
        await asyncio.sleep(0.5)
        script.switched = time.monotonic()
        show("Quick answer.")
        await asyncio.sleep(0.6)

    events, _ = live_run(monkeypatch, script, translate_line)
    assert stopped == ["Slow line."]
    assert [e["text"] for e in events if e["type"] == "line"] == ["ar:Quick answer."]
    assert started["Quick answer."] - script.switched < 0.4


def test_an_engine_that_cannot_be_stopped_is_ignored(monkeypatch):
    async def translate_line(text, history, force):
        if text == "Slow line.":
            try:
                await asyncio.sleep(3)
            except asyncio.CancelledError:
                pass  # swallows it and answers anyway
        return ok(text)

    async def script(show, live):
        show("Slow line.")
        await asyncio.sleep(0.5)
        show("Quick answer.")
        await asyncio.sleep(0.5)

    events, _ = live_run(monkeypatch, script, translate_line)
    assert [e["text"] for e in events if e["type"] == "line"] == ["ar:Quick answer."]


def test_the_old_line_goes_before_the_new_one_is_translated(monkeypatch):
    async def translate_line(text, history, force):
        await asyncio.sleep(0.3 if text == "Second." else 0)
        return ok(text)

    async def script(show, live):
        show("First.")
        await asyncio.sleep(0.5)
        show("Second.")
        await asyncio.sleep(0.8)
        show("")
        await asyncio.sleep(0.5)

    events, _ = live_run(monkeypatch, script, translate_line)
    seen = [e.get("text", "-") for e in events if e["type"] in ("line", "clear")]
    first, second = seen.index("ar:First."), seen.index("ar:Second.")
    assert "-" in seen[first:second] and seen[-1] == "-"


def test_misreadings_do_not_translate_again(monkeypatch):
    calls = []

    async def translate_line(text, history, force):
        calls.append(text)
        return ok(text)

    async def script(show, live):
        for text in ("The gate is open, Aria.", "The gate is open Aria", "The gate is 0pen, Aria.."):
            show(text)
            await asyncio.sleep(0.4)

    events, reads = live_run(monkeypatch, script, translate_line)
    assert len(reads) >= 3 and calls == ["The gate is open, Aria."]
    lines = [e["type"] for e in events if e["type"] in ("line", "clear")]
    assert lines[-1] == "line"  # and it never left the screen


def test_timings_are_kept(monkeypatch):
    async def translate_line(text, history, force):
        await asyncio.sleep(0.1)
        return ok(text)

    async def script(show, live):
        show("Who is there?")
        await asyncio.sleep(0.6)
        script.timings = list(live.timings)

    live_run(monkeypatch, script, translate_line)
    [row] = script.timings
    assert 90 <= row["translate"] < 300 and row["total"] >= row["translate"] + row["read"] - 2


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


# Full screen mode


def screen_run(monkeypatch, script, engine, chunk=1):
    """The game shows {text: (x, y)}. `engine(texts, force, cached_only)` translates."""
    monkeypatch.setattr(windows, "exists", lambda _: True)
    monkeypatch.setattr(windows, "on_screen", lambda _: True)
    monkeypatch.setattr(windows, "client_rect", lambda _: (0, 0, 960, 540))
    events, shown = [], {}

    def read(*_):
        return [Text(t, x, y, x + 12 * len(t), y + 24) for t, (x, y) in sorted(shown.items(), key=lambda n: n[1][1])]

    async def main():
        capture = FakeCapture()
        live = screen.ScreenSession(
            windows.Window(1, "g", "g.exe"), capture, engine, lambda: chunk, events.append, read, read
        )

        def show(**texts):
            shown.clear()
            shown.update({t.replace("_", " "): place for t, place in texts.items()})
            items = [(x, y, 20, t) for t, (x, y) in shown.items()]
            capture.image, capture.at = picture(*items, size=(960, 540)), time.monotonic()

        task = asyncio.create_task(live.run())
        await script(show, live)
        seen = list(events)  # before closing takes everything away
        capture.closed = True
        await asyncio.wait_for(task, 2)
        return seen

    events = asyncio.run(main())
    return [[n["text"] for n in e["labels"]] for e in events if e["type"] == "labels"], events


def engine_of(calls, delay=0.0, saved=()):
    async def engine(texts, force, cached_only):
        if cached_only:
            return [ok(t) if t in saved else None for t in texts]
        calls.append(texts)
        await asyncio.sleep(delay)
        return [ok(t) for t in texts]

    return engine


def test_screen_asks_only_for_new_texts_and_clears_what_left(monkeypatch):
    calls = []

    async def script(show, live):
        show(Health=(40, 30), New_Game=(600, 200))
        await asyncio.sleep(0.6)
        show(Health=(40, 30))  # the menu closed
        await asyncio.sleep(0.5)
        show(Health=(40, 30), New_Game=(600, 200), Quit=(600, 300))
        await asyncio.sleep(0.7)
        show()
        await asyncio.sleep(0.5)

    sets, _ = screen_run(monkeypatch, script, engine_of(calls))
    assert sorted(t for [t] in calls) == ["Health", "New Game", "Quit"]  # each one once
    assert ["ar:Health", "ar:New Game"] in sets
    assert ["ar:Health"] in sets[sets.index(["ar:Health", "ar:New Game"]) :]
    assert ["ar:Health", "ar:New Game", "ar:Quit"] in sets and sets[-1] == []


def test_screen_shows_saved_texts_first_and_each_new_one_as_it_comes(monkeypatch):
    calls = []

    async def engine(texts, force, cached_only):
        if cached_only:
            return [ok(t) if t == "Health" else None for t in texts]
        calls.append(texts)
        await asyncio.sleep(0.15 if texts == ["Options"] else 0.35)
        return [ok(t) for t in texts]

    async def script(show, live):
        show(Health=(40, 30), Options=(600, 200), Quit=(600, 300))
        await asyncio.sleep(1)

    sets, _ = screen_run(monkeypatch, script, engine)
    assert sets == [["ar:Health"], ["ar:Health", "ar:Options"], ["ar:Health", "ar:Options", "ar:Quit"]]
    assert ["Health"] not in calls


def test_screen_stops_translating_what_left_the_screen(monkeypatch):
    stopped = []

    async def engine(texts, force, cached_only):
        if cached_only:
            return [None] * len(texts)
        try:
            await asyncio.sleep(2)
        except asyncio.CancelledError:
            stopped.extend(texts)
            raise

    async def script(show, live):
        show(Old_menu_entry=(40, 30))
        await asyncio.sleep(0.6)
        show()
        await asyncio.sleep(0.5)

    sets, events = screen_run(monkeypatch, script, engine)
    assert stopped == ["Old menu entry"] and sets == []
    assert [e["on"] for e in events if e["type"] == "busy"] == [True, False]


def test_screen_counters_do_not_ask_for_every_number(monkeypatch):
    calls = []

    async def script(show, live):
        for number in (12, 11, 10, 9, 8):
            show(**{f"Arrows_left_{number}": (40, 30)})
            await asyncio.sleep(0.55)

    sets, _ = screen_run(monkeypatch, script, engine_of(calls))
    assert calls == [["Arrows left 12"], ["Arrows left {0}"]]
    assert sets[-1] == ["ar:Arrows left 8"]


def test_screen_groups_texts_for_paid_engines_and_pauses(monkeypatch):
    calls = []

    async def script(show, live):
        show(Health=(40, 30), Options=(600, 200), Quit=(600, 300))
        await asyncio.sleep(0.6)
        live.set_paused(True)
        await asyncio.sleep(0.4)
        live.set_paused(False)
        await asyncio.sleep(0.5)

    sets, _ = screen_run(monkeypatch, script, engine_of(calls), chunk=4)
    assert calls == [["Health", "Options", "Quit"]]
    full = ["ar:Health", "ar:Options", "ar:Quit"]
    assert sets == [full, [], full]


def test_screen_reports_an_engine_error_without_asking_again_and_again(monkeypatch):
    calls = []

    async def engine(texts, force, cached_only):
        if cached_only:
            return [None] * len(texts)
        calls.append(texts)
        raise ProviderError("auth", "bad key")

    async def script(show, live):
        show(Health=(40, 30))
        await asyncio.sleep(1.2)
        assert live.problem["code"] == "auth"

    _, events = screen_run(monkeypatch, script, engine)
    assert calls == [["Health"]]
    assert [e["error"] for e in events if e["type"] == "labels"] == ["auth"]


def test_rereading_a_part_keeps_the_rest():
    first = picture((40, 30, 24, "Lantern oil"), (300, 440, 26, "Who is there?"), size=(960, 540))
    second = picture((40, 30, 24, "Lantern oil"), (300, 440, 26, "Only me, Aria."), size=(960, 540))
    known = ocr.read(first, ocr.SCREEN_SIDE)
    old, new = (diff.fingerprint(p, 960) for p in (first, second))
    lines = ocr.reread(second, known, diff.changed_area(old, new), lambda _: False)
    assert [n.text for n in lines] == ["Lantern oil", "Only me, Aria."]
    assert lines[0] is known[0]  # it was not read again
    assert abs(lines[1].x0 - 300) < 12 and abs(lines[1].y0 - 445) < 14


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


def test_live_mode_is_saved_and_reported(api):  # noqa: F811
    assert api.get("/api/settings").json()["live"]["mode"] == "region"
    assert api.put("/api/live/mode", json={"mode": "full"}).json()["mode"] == "full"
    assert api.get("/api/settings").json()["live"]["mode"] == "full"
    assert api.put("/api/live/mode", json={"mode": "half"}).status_code == 422
    assert api.get("/api/live/timing").json() is None


def test_each_mode_starts_its_own_session(api, monkeypatch):  # noqa: F811
    made = []

    class Quiet(FakeCapture):
        def __init__(self, hwnd, region):
            super().__init__()
            made.append(region)

    window = windows.Window(5, "Game", "game.exe")
    monkeypatch.setattr(service, "Capture", Quiet)
    monkeypatch.setattr(ocr, "warm_up", lambda: None)
    for name, value in {"find": window, "minimized": False, "exists": True, "on_screen": True, "client_rect": (0, 0, 9, 9)}.items():
        monkeypatch.setattr(windows, name, lambda *_, value=value: value)
    assert api.post("/api/live/start", json={"hwnd": 5}).json()["mode"] == "region"
    state = api.put("/api/live/mode", json={"mode": "full"}).json()  # switches while running
    assert state["running"] and state["mode"] == "full"
    assert made == [service.DEFAULT_REGION, (0, 0, 1, 1)]
    api.post("/api/live/stop")


def test_live_requests_are_short_and_saved_lines_need_none(tmp_path):
    store, provider = Store(tmp_path / "t.db"), FakeProvider()

    def go(text, **options):
        return asyncio.run(
            translate(store, provider, "m", "low", store.game(1), "novel", [Line(text)], **options)
        )[0]

    assert go("Open the gate", cached_only=True) is None and provider.requests == []
    assert go("Open the gate", live=True)["status"] == "translated"
    assert provider.requests[0]["live"] is True
    assert go("Open the gate", cached_only=True)["status"] == "cached"
    go("Close the gate")
    assert len(provider.requests[0]["system"]) < len(provider.requests[1]["system"]) / 1.5
    provider.reply = lambda line: "بلا وسوم"
    assert go("Hold {0}", live=True)["status"] == "error"
    assert len(provider.requests) == 4  # one retry only: the line may be gone already
    store.close()


def test_auto_update_setting(api):  # noqa: F811
    assert api.get("/api/settings").json()["auto_update"] is True
    assert api.patch("/api/settings", json={"auto_update": False}).json()["auto_update"] is False


def test_starting_live_mode_warms_the_engine_up(api, monkeypatch):  # noqa: F811
    warmed = []

    async def warm_up(self, model, system):
        warmed.append((model, system))

    monkeypatch.setattr(FakeProvider, "warm_up", warm_up, raising=False)
    monkeypatch.setattr(service, "Capture", lambda *_: FakeCapture())
    monkeypatch.setattr(ocr, "warm_up", lambda: None)
    window = windows.Window(5, "Game", "game.exe")
    for name, value in {"find": window, "minimized": False, "exists": True, "on_screen": True, "client_rect": (0, 0, 9, 9)}.items():
        monkeypatch.setattr(windows, name, lambda *_, value=value: value)
    api.patch("/api/settings", json={"provider": "ollama", "models": {"ollama": "m"}})
    api.post("/api/live/start", json={"hwnd": 5})
    for _ in range(40):
        if warmed:
            break
        api.get("/api/live/timing")
        time.sleep(0.05)
    [(model, system)] = warmed
    assert model == "m"
    assert "Arabic" in system  # the very brief that the first subtitle will come with
    api.post("/api/live/stop")

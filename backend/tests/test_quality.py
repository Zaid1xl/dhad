"""Guards against what small models sometimes write, the time estimate, and the second Ollama."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from test_files import add, batch, ok
from test_translate import api, fake, run  # noqa: F401  (fixtures)

from taarib import ollama_fast, prompts, quality, ui_terms
from taarib.files import service
from taarib.files.pace import WINDOW, Pace
from taarib.providers import ollama as ollama_module
from taarib.providers.ollama import OllamaProvider
from taarib.store import Store
from taarib.translator import refresh_labels, small_groups

# Letters of another language


@pytest.mark.parametrize("source, good", [
    ("Your PDA and O2/RAM", "جهاز PDA و O2/RAM لديك"),
    ("Upgrade the GPU", "طوّر وحدة GPU"),
    ("All PDAs are broken", "كل أجهزة PDA معطلة"),
    ("The Café is 50m away", "يبعد Cafe مسافة 50 م"),
    ("Speed: 30 km/h", "السرعة: 30 km/h"),
    ("Press ⟦0⟧", "اضغط ⟦0⟧"),
])  # fmt: skip
def test_names_units_and_signs_of_the_original_are_fine(source, good):
    assert quality.foreign(good, [source]) == [] and quality.gibberish(source, good) == ""


def test_other_letters_are_not():
    assert quality.foreign("هذا sistري", ["This system"]) == ["sist"]
    assert quality.foreign("重启 اللعبة", ["Restart the game"]) == ["重启"]
    assert quality.acronyms("Your PDA, O2, GPUs, GeForce and The Door A") == ["PDA", "O2", "GPUs", "GeForce"]


def test_a_sentence_given_back_in_english():
    assert quality.untranslated("Open the door now", "Open the door now")
    assert not quality.untranslated("Subnautica", "Subnautica")
    assert not quality.untranslated("PDA / O2", "PDA / O2")


# Nonsense


@pytest.mark.parametrize("text", [
    "مَسْتَوَى الْأُكْسُجِينِ/الْهَوَاءِ مُنْخَفِضٌ",  # every letter marked
    "مستوىَُِّ الأكسجين منخفض",  # a pile of marks
    "نص نص نص نص نص",
    "في الباب في الباب في الباب في الباب",
    "مرحباااااااا",
    "حامل ال\ufffdائلة",
    "(*)(*) الطاقم",
    "نعم " + "هذا كلام طويل جدا ومختلف تماما عن الأصل " * 3,
])  # fmt: skip
def test_gibberish_is_noticed(text):
    assert quality.gibberish("O2/air level is low", text)


@pytest.mark.parametrize("source, text", [
    ("Oxygen level is low", "مستوى الأكسجين منخفض"),
    ("He taught the student", "علّم الطالبَ جيدًا"),  # a few marks are normal
    ("No, no, no, no, no!", "لا، لا، لا، لا، لا!"),
    ("Nooooooooo!", "لاااااااااا!"),
    ("Yes", "نعم بالتأكيد"),
    ("50% * 2", "50% * 2 تقريبا"),
])  # fmt: skip
def test_good_arabic_is_left_alone(source, text):
    assert quality.gibberish(source, text) == ""


QUICKSLOTS = "{0}, {1}, {2}, {3}, {4} to select corresponding quick slot"


@pytest.mark.parametrize("source, text", [
    (QUICKSLOTS, "⟦0⟧ ، ⟦1⟧ ، ⟦2⟧ ، ⟦3⟧ ، ⟦4⟧ لاختيار الخانة السريعة المقابلة"),
    (QUICKSLOTS, "{0} ، {1} ، {2} ، {3} ، {4} لاختيار الخانة السريعة المقابلة"),
    (QUICKSLOTS, "⟦0⟧ أو ⟦1⟧ أو ⟦2⟧ أو ⟦3⟧ أو ⟦4⟧ لاختيار الخانة السريعة"),
    ("%s - %s - %s - %s - %s", "%s - %s - %s - %s - %s فقط"),
    ("<b>1</b> <b>2</b> <b>3</b> <b>4</b> <b>5</b> keys", "<b>1</b> <b>2</b> <b>3</b> <b>4</b> <b>5</b> مفاتيح"),
    ("Wait . . . . . . what", "انتظر . . . . . . ماذا"),
    ("Code 7 7 7 7 7 7", "الرمز 7 7 7 7 7 7"),
    ("Deck1 to deck5", "طابق1 طابق2 طابق3 طابق4 طابق5"),
])  # fmt: skip
def test_variables_signs_and_numbers_do_not_repeat(source, text):
    assert quality.gibberish(source, text) == ""


@pytest.mark.parametrize("text", [
    "⟦0⟧، ⟦1⟧ لاختيار الخانة الخانة الخانة الخانة الخانة",
    "اختر، اختر، اختر، اختر، اختر، اختر",
    "⟦0⟧ اختر الخانة. اختر الخانة. اختر الخانة. اختر الخانة. اختر الخانة.",
])  # fmt: skip
def test_repeated_words_are_still_noticed(text):
    assert quality.gibberish(QUICKSLOTS, text) == "it repeated itself"


# Texts a game garbled on purpose

AURORA = (
    ".a,...REC.rffly0zqqgyfcqbaNflaqrfyraf,rrubjzryrfst,:tfsrfegAttqf5ft01 S2GfBBVPGEBNGA  3PFNP E$ JT RHGF  G "
    "nbVvnbhbhnvnnnnvv vvvvvrrgg vpr yczzkgppppe epvch f kf bbcsbrhbrrbrnphrgrzeagnggaxe  rvvvo lb  b  e a ffa eh"
)


def test_garbled_text_is_skipped_unchanged(api, fake):  # noqa: F811
    [line] = run(api, AURORA)
    assert line["status"] == "skipped" and line["text"] == AURORA and fake.requests == []


@pytest.mark.parametrize("text", [
    "Please observe safety protocol CSP21 before handling classified cargo.",
    "P.R.A.W.N. safety instructions appendix A14: Don't climb on or get off equipment while it's moving.",
    "Wirtschaftlichkeitsprognose und Fahrzeugverbesserungskonsole",  # German
    "Pelastuskapseli ja miehistö pyytänyt kulkulupaa radioaktiiviselle alueelle",  # Finnish
    "...help... kzzzt... can anyone... brrrzzt... hear me... kssshhh... please",
    "Aaaaaaaargh! Nooooooo! Hmmmmmm... Grrrrrrr! Pffffffft! Brrrrrrr! Shhhhhhh!",
    "CPU GPU RAM HDD SSD USB HDMI DLSS FSR MSAA TXAA SMAA FXAA NVIDIA DXGI HLSL",
    "Ph'nglui mglw'nafh Cthulhu R'lyeh wgah'nagl fhtagn",  # words of an invented language
    "xkcd qwrtpsdf",  # too short to be sure
])  # fmt: skip
def test_texts_that_say_something_are_not_garbled(text):
    assert not quality.garbled(text)


# Menu labels


@pytest.mark.parametrize("text, arabic", [
    ("Quit", "خروج"), ("QUIT", "خروج"), (" exit ", " خروج "), ("Quit Game", "الخروج من اللعبة"),
    ("Exit to menu", "العودة للقائمة الرئيسية"), ("Quit to Desktop", "الخروج إلى سطح المكتب"),
    ("Credits", "طاقم العمل"), ("Play", "لعب"), ("Load Game", "تحميل لعبة"), ("Save game", "حفظ اللعبة"),
    ("Settings", "الإعدادات"), ("Options", "الإعدادات"), ("Video", "الرسوميات"), ("Sound", "الصوت"),
    ("Read more...", "اقرأ المزيد..."), ("Read more…", "اقرأ المزيد…"), ("Single-player", "اللعب الفردي"),
    ("Are you sure?", "هل أنت متأكد؟"), ("Language:", "اللغة:"), ("<b>Reset</b>", "<b>إعادة ضبط</b>"),
    ("On", "تشغيل"), ("OFF", "إيقاف"), ("Yes", "نعم"), ("No", "لا"), ("Pause", "إيقاف مؤقت"),
])  # fmt: skip
def test_menu_labels_need_no_engine(api, fake, text, arabic):  # noqa: F811
    [line] = run(api, text)
    assert line["text"] == arabic and line["status"] == "translated" and fake.requests == []
    assert run(api, text)[0]["status"] == "cached"


@pytest.mark.parametrize("arabic, names", [
    ("اللعب الفردي", ["Singleplayer", "Single Player", "Play Singleplayer", "Play Single Player"]),
    ("لعبة فردية جديدة", ["New Singleplayer Game", "New Single Player Game"]),
    ("الأثاث والديكور", ["Furniture&Decor", "Furniture & Decor", "FURNITURE&DÉCOR", "Furniture and Décor"]),
    ("حفظ وخروج", ["Save & Quit", "Save&Quit", "Save and Exit"]), ("الزراعة", ["Farming"]),
    ("فتحة دخول", ["Hatch"]), ("حوض القمر", ["Moonpool", "Moon Pool"]), ("فواصل داخلية", ["Divisional"]),
    ("ركن", ["Nook"]), ("عناصر أساسية", ["Standard Elements"]),
])  # fmt: skip
def test_spellings_of_one_label(arabic, names):
    assert {ui_terms.label(name) for name in names} == {arabic}


@pytest.mark.parametrize("text, sent", [
    ("Tools&Equipment", "Tools & Equipment"), ("Q&A", "Q&A"), ("R&D lab", "R&D lab"), ("AT&T", "AT&T"),
    ("Tools&amp;Equipment", "Tools&amp;Equipment"), ("Tools & Equipment", "Tools & Equipment"),
])  # fmt: skip
def test_words_around_an_ampersand_are_sent_apart(api, fake, text, sent):  # noqa: F811
    run(api, text)
    assert fake.requests[0]["lines"][0]["text"] == sent


def test_half_translated_words_are_rejected():
    assert quality.foreign("مفروشات وdécor", ["Furniture & Decor"]) == ["décor"]
    assert quality.foreign("مفروشات وDECOR", ["Furniture & Decor"]) == ["DECOR"]
    assert quality.foreign("جهاز الPDA وNoA", ["PDAs of NoA"]) == []
    assert quality.foreign("جهاز noa", ["NoA"]) == []  # on its own it is only another way to write it


# Compass


@pytest.mark.parametrize("text", ["N", "NE", "E", "SE", "S", "SW", "W", "NW", " N "])
def test_compass_directions_stay(api, fake, text):  # noqa: F811
    [line] = run(api, text)
    assert line["status"] == "skipped" and line["text"] == text and fake.requests == []


@pytest.mark.parametrize("text", ["North", "No", "New", "ne", "WE", "Sw"])
def test_other_short_texts_are_no_directions(text):
    assert not quality.compass(text)


def test_own_word_for_a_direction(api, fake):  # noqa: F811
    api.post("/api/games/1/glossary", json={"source": "N", "target": "ش"})
    assert run(api, "N", "S")[1]["status"] == "skipped" and len(fake.requests) == 1


@pytest.mark.parametrize("text", ["Quit {0}", "Play the tape", "No way", "Save yourself", "Back off", "Exit Base"])
def test_sentences_are_no_labels(api, fake, text):  # noqa: F811
    run(api, text)
    assert len(fake.requests) == 1


def test_every_label_is_clean_arabic():
    for english, arabic in ui_terms.TERMS.items():
        assert quality.foreign(arabic, [english]) == [] and quality.gibberish(english, arabic) == ""
        assert ui_terms.label(english) == arabic


def test_no_label_is_listed_twice():
    names = [ui_terms._key(n) for line in ui_terms._TERMS.strip().splitlines() for n in line.split(" = ")[0].split("|")]
    assert len(names) == len(set(names)) == len(ui_terms.TERMS)


@pytest.mark.parametrize("text", [
    # Graphics
    "Fullscreen", "Borderless", "Windowed", "V-Sync", "VSYNC", "FOV", "Motion Blur", "Anti-Aliasing", "Shadows",
    "Texture Quality", "Frame Rate", "Brightness", "Gamma",
    # Controls
    "Sensitivity", "Invert Y", "Invert X", "Invert Y-Axis", "Keybindings", "Sprint", "Crouch", "Jump", "Interact",
    "Reload", "Toggle", "Hold", "Move Forward", "Move Left", "Move Right", "D-pad Up",
    # Audio
    "Master Volume", "Music", "SFX", "Voice", "Mute",
    # Gameplay and menus
    "Difficulty", "Autosave", "Quick Save", "Overwrite", "Checkpoint", "Respawn", "Tutorial", "HUD", "Crosshair",
    "Restore Defaults", "Discard", "Unsaved Changes",
])  # fmt: skip
def test_standard_terms_of_games_are_known(text):
    assert ui_terms.label(text) and ui_terms.label(text.upper()) == ui_terms.label(text)


# Words Dhad knows inside a sentence


@pytest.mark.parametrize("text, arabic", [
    ("Shaders", "المظلّلات"), ("SHADER", "مظلّل"), ("Shading", "التظليل"), ("Viral", "فيروسي"), ("Co-op", "اللعب التعاوني"),
    ("Host Multiplayer", "استضافة لعب جماعي"), ("Single-player", "اللعب الفردي"), ("Early Access", "الوصول المبكر"),
])  # fmt: skip
def test_new_labels(text, arabic):
    assert ui_terms.label(text) == arabic


@pytest.mark.parametrize("text, found", [
    ("Loading Shaders... ⟦0⟧", {"Shaders": "المظلّلات"}),
    ("Caution. VIRAL bloom.", {"VIRAL": "فيروسي"}),
    ("'Host multiplayer' or single-player", {"Host multiplayer": "استضافة لعب جماعي", "single-player": "اللعب الفردي"}),
    ("Ray-tracing lowers the frame rate", {"Ray-tracing": "تتبع الأشعة", "frame rate": "معدل الإطارات"}),
    ("Retroviral. Shadersmith.", {}), ("The guards at the checkpoint", {}), ("Trees shading the path", {}),
    ("60 FPS", {}), ("The chicken coop", {}), ("Play the tape, then go back", {}),
])  # fmt: skip
def test_common_words_in_a_sentence(text, found):
    assert {t["source"]: t["target"] for t in ui_terms.common(text)} == found


def test_own_glossary_goes_before_common_words():
    text = "Viral Bloom broke the shaders in multiplayer"
    own = [{"source": "viral bloom", "target": "الإزهار"}, {"source": "Shaders", "target": "الشيدرز"}]
    assert [t["source"] for t in ui_terms.common(text, own)] == ["multiplayer"]


def test_common_words_are_sent_only_with_texts_that_have_them(api, fake):  # noqa: F811
    run(api, "The reactor is cold")
    assert "glossary" not in fake.requests[0]  # not one letter more than before
    [line] = run(api, "Viral bloom ahead")
    assert fake.requests[1]["glossary"] == [{"term": "Viral", "arabic": "فيروسي"}]
    assert line["missed_terms"] == []  # the user never agreed on it, so it is nothing to check


def test_common_words_are_not_for_translation_services(api, fake):  # noqa: F811
    fake.uses_history = False  # they would put the word in as it is
    run(api, "Viral bloom ahead")
    assert "glossary" not in fake.requests[0]


def test_common_words_reach_the_right_paragraph(api, fake):  # noqa: F811
    fake.short_brief, fake.together, fake.reply = True, 12, lambda _: "نص"
    run(api, "Viral bloom ahead.\n\nThe reactor is cold.")
    sent = {n["text"]: [t["term"] for t in r.get("glossary", [])] for r in fake.requests for n in r["lines"]}
    assert set(sent) == {"Viral bloom ahead.", "The reactor is cold."} and ["Viral"] in sent.values()


def test_an_update_with_new_words_leaves_glossary_and_saved_lines_alone(api, fake, monkeypatch):  # noqa: F811
    api.post("/api/games/1/glossary", json={"source": "Shaders", "target": "الشيدرز"})
    before = api.get("/api/games/1/glossary").json()
    with monkeypatch.context() as older:
        older.setattr("taarib.ui_terms.common", lambda *_: [])
        [line] = run(api, "Viral bloom ahead")
    assert run(api, "Viral bloom ahead")[0] == line | {"status": "cached"}
    assert run(api, "Shaders")[0]["text"] == "الشيدرز"
    assert api.get("/api/games/1/glossary").json() == before and len(fake.requests) == 1


def test_saved_labels_get_the_arabic_of_today(tmp_path):
    store = Store(tmp_path / "t.db")
    saga = store.db.execute("INSERT INTO games (name) VALUES ('Saga') RETURNING id").fetchone()["id"]
    store.db.execute("INSERT INTO glossary (game_id, source, target) VALUES (?, 'Quit', 'مغادرة')", (saga,))

    def save(key, source, target, game=1, speaker=""):
        row = dict.fromkeys(("line_key", "context", "style", "provider", "model"), "")
        return store.remember({**row, "key": key, "game_id": game, "source": source, "target": target, "speaker": speaker})

    old = {
        save("a", "Resolution", "الحلولية"): "دقة الشاشة",
        save("b", "<b>Move backward</b>", "<b>الرجوع للأمام</b>"): "<b>التحرك للخلف</b>",
        save("c", "Resolution is everything", "الدقة هي كل شيء"): "الدقة هي كل شيء",
        save("d", "Jump", "اقفز", speaker="Kael"): "اقفز",
        save("e", "Quit", "أخلع اللعبة", game=saga): "مغادرة",
        (mine := save("f", "Credits", "الاعترافات")): "فريقنا",
    }
    store.edit_translation(mine, "فريقنا")
    assert refresh_labels(store) == 3
    assert {n: store.translation(n)["target"] for n in old} == old
    assert refresh_labels(store) == 0
    store.close()


def test_the_users_glossary_goes_before_the_built_in_one(api, fake):  # noqa: F811
    assert run(api, "Quit")[0]["text"] == "خروج"
    api.post("/api/games/1/glossary", json={"source": "quit", "target": "مغادرة"})
    assert run(api, "Quit")[0]["text"] == "مغادرة"
    assert fake.requests == []
    run(api, "Quit Game")  # holds the user's word, so the engine puts it in
    assert fake.requests[0]["glossary"][0]["arabic"] == "مغادرة"


def test_a_label_corrected_by_hand_stays(api, fake):  # noqa: F811
    row = run(api, "Credits")[0]["id"]
    api.patch(f"/api/memory/{row}", json={"target": "فريق العمل"})
    assert run(api, "Credits")[0]["text"] == "فريق العمل"


def test_a_spoken_word_is_no_label(api, fake):  # noqa: F811
    run(api, {"text": "Play", "speaker": "Aria"})
    assert len(fake.requests) == 1


# What the name of a string says


@pytest.mark.parametrize("key, text, words", [
    ("DeleteConfirmButton", "Delete it", "button"),
    ("WorkbenchMenu_BatteryMenu", "Battery Upgrades", "menu"),
    ("OptionMoveForward", "Move forward", "options"),
    ("ui.hud.power", "POWER: ⟦0⟧", "screen"),
    ("ControllerButtonLeftStick", "Left Stick Click", "controller"),
    ("Tooltip_Uranium", "Dense metal", ""),
    ("ButtonHelp", "Press this to open the door", ""),  # a sentence speaks for itself
    ("Abutment", "Old stone", ""),
    ("", "Sprint", ""),
])  # fmt: skip
def test_hint_from_the_key(key, text, words):
    hint = ui_terms.hint(key, text)
    assert words in hint and bool(words) == bool(hint)


def test_prompts_ask_for_the_terms_of_games():
    for local in (True, False):
        brief = prompts.system_prompt("novel", "", "", local)
        assert "خروج" in brief and "طاقم العمل" in brief
    assert any("Quit" in english for english, _ in prompts.LOCAL_EXAMPLES)
    assert any("Credits" in english for english, _ in prompts.LOCAL_EXAMPLES)


def test_half_a_translation_is_noticed():
    source = 'The crew is "calm", or so they say. I hear them whispering at night about the lights.'
    assert quality.gibberish(source, "الطاقم ")


@pytest.mark.parametrize("text", ["1920x1080", "v1.2.3", "60 FPS", "ITEM_ID", "https://a.b/c", "ui/menu/start.png",
                                  "C:\\Games\\x", "100%"])  # fmt: skip
def test_technical_texts_are_never_sent(text, api, fake):  # noqa: F811
    assert run(api, text)[0]["status"] == "skipped" and fake.requests == []


@pytest.mark.parametrize("text", ["Yes/No/Maybe", "On/Off", "Level 5", "O2 LOW", "3 coins", "Mr. X"])
def test_ordinary_texts_are(text):
    assert not quality.technical(text)


def test_gibberish_is_tried_again_and_reported(api, fake):  # noqa: F811
    answers = iter(["مَسْتَوَى الْأُكْسُجِينِ مُنْخَفِضٌ", "مستوى O2/الهواء منخفض"])
    fake.reply = lambda _: next(answers)
    assert run(api, "O2/air level is low")[0]["text"] == "مستوى O2/الهواء منخفض"
    fix = fake.requests[1]["lines"][0]["fix"]
    assert "without diacritics" in fix and "Arabic letters" not in fix
    fake.reply = lambda _: "نص نص نص نص نص نص"
    assert run(api, "Something else")[0]["error"]["code"] == "gibberish"


def test_foreign_letters_hint_names_what_may_stay(api, fake):  # noqa: F811
    fake.reply = lambda _: "جهاز дом"
    run(api, "Your PDA needs O2")
    assert "except PDA, O2." in fake.requests[1]["lines"][0]["fix"]


# Groups


def test_only_short_plain_lines_share_a_request():
    def job(text, tokens=(), speaker="", hint=""):
        line = SimpleNamespace(text=text, speaker=speaker, context="")
        return SimpleNamespace(line=line, protected=SimpleNamespace(tokens=tokens), terms=[], hint=hint)

    jobs = [job(str(n)) for n in range(8)] + [job("{0}", ("x",)), job("a"), job("b"), job("c", speaker="Kael"), job("x" * 99)]
    groups = small_groups(jobs, 6)
    assert sorted(map(len, groups)) == [1, 1, 5, 6]  # others between them do not end a group
    assert groups[0] == [jobs[-1]] and {id(j) for g in groups for j in g} == {id(j) for j in jobs}
    assert [len(g) for g in small_groups([job("x" * 50) for _ in range(9)], 12)] == [8, 1]
    assert [len(g) for g in small_groups([job("a\nb", ("\n",)), job("a")], 12)] == [1, 1]
    mixed = [job("a"), job("b", hint="menu"), job("c", hint="menu"), job("d")]
    assert [len(g) for g in small_groups(mixed, 6)] == [2, 2]  # one note for the whole group


# Time left


def test_time_left_follows_letters_and_not_lines():
    now = [0.0]
    pace = Pace(30 * 10 + 10 * 1000, lambda: now[0])
    assert pace.seconds_left() is None
    for _ in range(30):  # short labels, 10 letters a second
        now[0] += 1
        pace.add(10)
    assert pace.seconds_left() == 1000  # by lines it would have been 10 seconds
    for _ in range(5):
        now[0] += 100
        pace.add(1000)
    assert pace.seconds_left() == pytest.approx(500, rel=0.1)


def test_time_left_uses_only_the_last_strings():
    now = [0.0]
    pace = Pace(100_000, lambda: now[0])
    for seconds, count in ((50, 40), (1, WINDOW)):  # slow while the model loads, then quick
        for _ in range(count):
            now[0] += seconds
            pace.add(100)
    assert pace.seconds_left() == round((100_000 - 100 * (40 + WINDOW)) / 100)


def test_strings_that_arrive_together_do_not_look_faster():
    now = [0.0]
    pace = Pace(60_000, lambda: now[0])
    for group in range(20):  # 6 strings of 100 letters every 3 seconds
        now[0] += 3
        for _ in range(6):
            pace.add(100)
        if group > 0:
            assert pace.seconds_left() == round((60_000 - 600 * (group + 1)) / 200)


def test_batch_counts_repeated_lines_once(api, tmp_path):  # noqa: F811
    seen = []

    class Spy(Pace):
        def __init__(self, letters):
            seen.append(letters)
            super().__init__(letters)

    texts = {"a": "Open the door", "b": "Open the door", "c": "Close the door"}
    (tmp_path / "g").mkdir()
    (tmp_path / "g/a.json").write_text(json.dumps(texts))
    project = ok(api.post("/api/files/folder", json={"path": str(tmp_path / "g")}))["id"]
    add(api, project, "a.json")
    original, service.Pace = service.Pace, Spy
    try:
        job = batch(api, project)
    finally:
        service.Pace = original
    assert seen[0] == len("Open the door") + len("Close the door")
    assert job["done"] == 3 and job["seconds_left"] == 0


# The second Ollama


class Program:
    def __init__(self, command, **options):
        Program.last, self.pid, self.env = self, 7, options["env"]

    def poll(self):
        return None


@pytest.fixture
def second(monkeypatch):
    """Stands in for both Ollamas. `state` says how the second one behaves."""
    state = SimpleNamespace(models=["m:latest"], vram=100, asked=[], ended=[])

    def answer(request):
        state.asked.append((request.url.port, request.url.path, json.loads(request.content or b"null")))
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": n} for n in state.models]})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"size": 100, "size_vram": state.vram}]})
        return httpx.Response(200, json={"message": {"content": "مرحبا"}, "done_reason": "stop"})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **o: real(transport=httpx.MockTransport(answer), **o))
    monkeypatch.setattr(ollama_fast.subprocess, "Popen", Program)
    monkeypatch.setattr(ollama_fast.subprocess, "run", lambda command, **_: state.ended.append(command))
    monkeypatch.setattr(ollama_fast, "find_program", lambda: "ollama.exe")
    monkeypatch.setattr(ollama_fast, "_end_together", lambda _: None)
    monkeypatch.delenv("OLLAMA_NUM_PARALLEL", raising=False)
    return state


def open_lane(letters=5000, url="http://127.0.0.1:11434"):
    async def go():
        lane, engine = ollama_fast.FastLane(), OllamaProvider(url)
        opened = await lane.open(engine, url, "m", letters)
        user = json.dumps({"lines": [{"id": 0, "text": "Hello"}]})
        await engine.complete("rules", user, prompts.SCHEMA, "m", "low")
        await engine.complete("rules", user, prompts.SCHEMA, "m", "low", live=True)
        lane.close()
        await engine.complete("rules", user, prompts.SCHEMA, "m", "low")
        return opened, engine

    return asyncio.run(go())


def test_large_batches_use_a_second_ollama_and_subtitles_do_not(second):
    opened, engine = open_lane()
    assert opened and engine.lane is None
    assert Program.last.env["OLLAMA_NUM_PARALLEL"] == "4" and Program.last.env["OLLAMA_HOST"].startswith("127.0.0.1:")
    chats = [port for port, path, _ in second.asked if path == "/api/chat"]
    own = 11434
    assert chats[0] != own and chats[1:] == [own, own]
    assert (own, "/api/generate", {"model": "m", "keep_alive": 0}) in second.asked  # makes room
    sizes = {body["options"]["num_ctx"] for _, path, body in second.asked if body and "options" in body}
    assert sizes == {ollama_module._CONTEXT_TOKENS}  # another size would load the model again
    assert second.ended == [["taskkill", "/f", "/t", "/pid", "7"]]


@pytest.mark.parametrize("change, letters, url", [
    ({"vram": 60}, 5000, "http://127.0.0.1:11434"),  # does not fit on the graphics card
    ({"models": ["other:latest"]}, 5000, "http://127.0.0.1:11434"),
    ({}, 200, "http://127.0.0.1:11434"),  # not worth it
    ({}, 5000, "http://192.168.1.5:11434"),  # another PC
])  # fmt: skip
def test_otherwise_the_users_ollama_does_it(second, change, letters, url):
    vars(second).update(change)
    opened, _ = open_lane(letters, url)
    port = httpx.URL(url).port
    assert not opened and {p for p, path, _ in second.asked if path == "/api/chat"} == {port}
    started = letters > 1000 and "127" in url
    assert len(second.ended) == started, "what was started is ended"


def test_a_broken_second_ollama_is_left_behind(monkeypatch):
    engine = OllamaProvider("http://own")

    def refuse(request):
        raise httpx.ConnectError("gone")

    own = httpx.MockTransport(lambda _: httpx.Response(200, json={"message": {"content": "مرحبا"}}))
    engine.client = httpx.AsyncClient(base_url="http://own", transport=own)
    engine.lane = httpx.AsyncClient(base_url="http://lane", transport=httpx.MockTransport(refuse))
    user = json.dumps({"lines": [{"id": 0, "text": "Hello"}]})
    done = asyncio.run(engine.complete("rules", user, prompts.SCHEMA, "m", "low"))
    assert done.data["translations"][0]["text"] == "مرحبا" and engine.lane is None



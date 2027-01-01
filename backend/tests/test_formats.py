"""Every format: finds the right strings, changes only them, and reads its own output back."""

import json
from pathlib import Path

import pytest

from taarib.files import formats
from taarib.files.scan import scan
from taarib.files.text import FileError, decode, encode, is_prose, language, languages
from taarib.protect import DEFAULT

# A copy of sample-game, because that folder changes whenever someone tries the app on it.
SAMPLE = Path(__file__).with_name("sample_game")


def strings(name, text):
    entries = formats.parse(text, formats.detect(name, text))
    return {e.key: e.source for e in entries if e.include}


def write(name, text, arabic):
    return formats.render(text, formats.detect(name, text), arabic)


def test_json_changes_only_the_text():
    text = """{ // comment
  "id": "start_01", "icon": "ui/start.png", "n": 1.50,
  "menu": {"start":"Start \\"now\\"", "list": ["First one", "sword_01"],},
  "say": {"speaker": "Aria", "text": "Line\\nbreak"}
}"""
    found = strings("a.json", text)
    assert found == {
        "menu.start": 'Start "now"',
        "menu.list[0]": "First one",
        "say.speaker": "Aria",
        "say.text": "Line\nbreak",
    }
    result = write("a.json", text, {"menu.start": 'ابدأ "الآن"', "say.text": "سطر\nآخر"})
    assert result == text.replace('Start \\"now\\"', 'ابدأ \\"الآن\\"').replace("Line\\nbreak", "سطر\\nآخر")


def test_json_speaker_is_passed_along():
    text = '{"speaker": "Aria", "text": "I am ready"}'
    entry = [e for e in formats.parse(text, {"format": "json"}) if e.key == "text"][0]
    assert entry.speaker == "Aria"


def test_json_with_several_languages_uses_english():
    text = '{"greet": {"en": "Hello there", "fr": "Bonjour toi", "ar": ""}, "x": {"en": "Bye now", "de": "Tschau du"}}'
    assert strings("a.json", text) == {"greet.en": "Hello there", "x.en": "Bye now"}
    result = json.loads(write("a.json", text, {"greet.en": "مرحبا", "x.en": "وداعا"}))
    assert result["greet"] == {"en": "Hello there", "fr": "Bonjour toi", "ar": "مرحبا"}
    assert result["x"] == {"en": "وداعا", "de": "Tschau du"}


def test_json_keeps_ascii_files_ascii():
    text = '{"a": "Caf\\u00e9 is open", "b": "Closed now"}'
    result = write("a.json", text, {"b": "مغلق"})
    assert result.isascii() and json.loads(result)["b"] == "مغلق"


def test_unreal_archive_writes_the_translation():
    node = {"Source": {"Text": "Old Lantern"}, "Translation": {"Text": "Old Lantern"}, "Key": "K1"}
    text = json.dumps({"FormatVersion": 2, "Subnamespaces": [{"Namespace": "Items", "Children": [node]}]})
    [key] = strings("Game.archive", text)
    child = json.loads(write("Game.archive", text, {key: "فانوس"}))["Subnamespaces"][0]["Children"][0]
    assert child["Source"]["Text"] == "Old Lantern" and child["Translation"]["Text"] == "فانوس"


@pytest.mark.parametrize("bad", ['{"a": "x"', '{"a" "x"}', '{"a": "x"} y', "[" * 5000, '{"a": "\\q"}'])
def test_broken_json_is_refused(bad):
    with pytest.raises(formats.ParseError):
        formats.parse(bad, {"format": "json"})


def test_csv_writes_the_arabic_column():
    text = 'Key,Id,English(en),Arabic(ar)\r\na,1,"Hi, you",\r\nb,2,Bye now\r\nc,3,"Say ""hi"" now",x\r\n'
    assert strings("t.csv", text) == {"a": "Hi, you", "b": "Bye now", "c": 'Say "hi" now'}
    result = write("t.csv", text, {"a": "أهلا، بك", "b": "وداعا", "c": 'قل "أهلا", الآن'})
    assert result.split("\r\n") == [
        "Key,Id,English(en),Arabic(ar)",
        'a,1,"Hi, you",أهلا، بك',
        "b,2,Bye now,وداعا",  # its missing cell was added
        'c,3,"Say ""hi"" now","قل ""أهلا"", الآن"',
        "",
    ]


@pytest.mark.parametrize(
    "header, source, target",
    [
        ("Key,SourceString", 1, 1),  # Unreal string table
        ("key,source,target", 1, 2),  # UnrealLocres
        ("id;speaker;text", 2, 2),
        ("Key\tFrench\tEnglish", 2, 2),
    ],
)
def test_csv_columns_are_recognised(header, source, target):
    mark = next(m for m in ";\t," if m in header)
    row = mark.join(["k1", "Some words", "Other words"][: header.count(mark) + 1])
    options = formats.detect("t.csv", f"{header}\n{row}\n{row}")
    assert (options["source"], options["target"]) == (source, target)


def test_csv_line_breaks_inside_cells():
    text = 'Key,English\na,"Two\nlines"\nb,One line\n'
    assert strings("t.csv", text) == {"a": "Two\nlines", "b": "One line"}
    assert write("t.csv", text, {"a": "سطر\nسطر"}) == 'Key,English\na,"سطر\nسطر"\nb,One line\n'


def test_xml_text_attributes_and_markup():
    text = """<?xml version="1.0"?>
<root><s name="a">Salt &amp; stone</s><s name="b">Press <b>A</b> now</s><s name="e"></s>
<s name="c"><![CDATA[Wait <here>]]></s><line id="x" text="Say &quot;hi&quot;" icon="My Icon"/>
<icon>Some Thing</icon></root>"""
    assert strings("a.xml", text) == {
        "root/s[a]": "Salt & stone",
        "root/s[b]": "Press <b>A</b> now",
        "root/s[c]": "Wait <here>",
        "root/line[x]@text": 'Say "hi"',
    }
    result = write(
        "a.xml",
        text,
        {"root/s[a]": "ملح & <حجر>", "root/s[b]": "اضغط <b>A</b> الآن", "root/line[x]@text": 'قل "أهلا"'},
    )
    assert "ملح &amp; &lt;حجر&gt;" in result and "اضغط <b>A</b> الآن" in result
    assert 'text="قل &quot;أهلا&quot;"' in result


def test_xml_that_would_break_is_refused():
    with pytest.raises(formats.ParseError):
        write("a.xml", "<r><s>Press <b>A</b> now</s></r>", {"r/s[0]": "اضغط <b>A الآن"})


def test_ini():
    text = '; note\r\n[UI]\r\nsize=10\r\nstart = Start the game \r\nquit="Leave now"\r\npath=C:\\Games\\x\r\n'
    assert strings("a.ini", text) == {"UI/start": "Start the game", "UI/quit": "Leave now"}
    result = write("a.ini", text, {"UI/start": "ابدأ\nاللعبة", "UI/quit": 'غادر "الآن"'})
    assert "start = ابدأ\\nاللعبة \r\n" in result and "quit=\"غادر 'الآن'\"\r\n" in result


def test_xunity_translator_file():
    text = "// comment\nHello there\\nyou=Hello there\\nyou\nPrice \\= 5=\nr:\"^Lv (\\d+)$\"=Level $1\n"
    assert formats.detect("t.txt", text)["format"] == "xunity"
    assert strings("t.txt", text) == {"Hello there\nyou": "Hello there\nyou", "Price = 5": "Price = 5"}
    result = write("t.txt", text, {"Hello there\nyou": "أهلا\nبك", "Price = 5": "السعر = 5"})
    assert "Hello there\\nyou=أهلا\\nبك\n" in result and "Price \\= 5=السعر \\= 5\n" in result


def test_unity_dump():
    text = (SAMPLE / "UnityDump/letter.txt").read_text(encoding="utf8")
    found = strings("letter.txt", text)
    assert list(found.values())[0] == "Old Letter" and "\n" in list(found.values())[1]
    assert not any("Letter_OldKeep" in v for v in found.values())
    result = write("letter.txt", text, {list(found)[1]: 'سطر "أول"\nثان'})
    assert '1 string body = "سطر "أول"\\nثان"\n' in result


def test_po():
    text = (SAMPLE / "Localization/quests.po").read_text(encoding="utf8")
    found = strings("quests.po", text)
    assert list(found.values()) == [
        "The Lost Sister", "Find the hidden stairs below the keep.", "%d torch left", "%d torches left"
    ]  # fmt: skip
    result = write("quests.po", text, {k: f"نص {n}" for n, k in enumerate(found)})
    assert 'msgid "The Lost Sister"\nmsgstr "نص 0"\n' in result and 'msgstr[1] "نص 3"' in result
    assert 'msgid ""\nmsgstr ""\n"Content-Type' in result  # the header is untouched


def test_po_strings_over_several_lines():
    text = 'msgid ""\n"One "\n"two"\nmsgstr ""\n"old "\n"text"\n\nmsgid "Three four"\nmsgstr ""\n'
    assert list(strings("a.po", text).values()) == ["One two", "Three four"]
    result = write("a.po", text, {"|One two": 'واحد\n"اثنان"'})
    assert 'msgstr "واحد\\n\\"اثنان\\""\n\nmsgid "Three' in result


def test_subtitles():
    text = (SAMPLE / "Subtitles/intro.srt").read_bytes().decode()
    assert strings("intro.srt", text)["1"] == "Ten years ago, the snow\nburied our village."
    result = write("intro.srt", text, {"1": "قبل عشر سنين\n\nدفن الثلج قريتنا", "3": "ولم يلتفت"})
    assert "04,000\r\nقبل عشر سنين\r\nدفن الثلج قريتنا\r\n\r\n2\r\n" in result
    vtt = "WEBVTT\n\nNOTE hidden words\n\nintro\n00:01.000 --> 00:02.000 align:start\n<v Aria>Hello there</v>\n"
    assert strings("a.vtt", vtt) == {"1": "<v Aria>Hello there</v>"}


def test_every_sample_file_survives_a_full_translation():
    """Written with awkward text, then read back by the same parser."""
    awkward = 'نص "مقتبس" & <b>مهم</b>، \\ ثم = سطر\nثان'
    for path in [p for p in SAMPLE.rglob("*") if p.suffix in formats.SUFFIXES and p.name != "OFL.txt"]:
        text, encoding = decode(path.read_bytes())
        options = formats.detect(path.name, text)
        entries = [e for e in formats.parse(text, options) if e.include]
        assert entries, path
        assert formats.render(text, options, {}) == text
        result = formats.render(text, options, {e.key: awkward for e in entries})
        after = formats.parse(result, options, with_arabic=True)
        assert len(after) == len(formats.parse(text, options, with_arabic=True))
        assert encode(text, encoding) == path.read_bytes()


def test_arabic_text_is_not_translated_again():
    text = '{"a": "ابدأ اللعبة", "b": "Start the game"}'
    assert strings("a.json", text) == {"b": "Start the game"}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-be"])
def test_encodings_are_kept(encoding):
    data = "Start the game مرحبا".encode(encoding)
    text, name = decode(data)
    assert text == "Start the game مرحبا" and encode(text, name) == data


def test_old_windows_files_become_utf8():
    text, name = decode("Café is open".encode("cp1252"))
    assert text == "Café is open" and encode(text + " مرحبا", name).decode() == "Café is open مرحبا"
    with pytest.raises(FileError):
        decode(b"\x89PNG\r\n\x00\x00\x01\x02\x00\xff")


@pytest.mark.parametrize("text", ["Start", "QUIT!", "New Game", "Press {0} to jump", "wait..."])
def test_prose(text):
    assert is_prose(text)


@pytest.mark.parametrize(
    "text", ["", "npc", "sword_01", "ui/a.png", "#ff00aa", "{0}/{1}", "true", "camelCase", "1920x1080",
             "http://a.b/c d", "A", "مرحبا"]
)  # fmt: skip
def test_not_prose(text):
    assert not is_prose(text)


def test_language_names():
    assert [language(n) for n in ("English(en)", "ar-SA", "zh_CN", "Key")] == ["en", "ar", "other", None]
    assert languages(["id", "en", "text"]) == {}  # "id" is no proof of Indonesian


def test_scan_suggests_text_and_not_other_languages(tmp_path):
    files = {
        "loc/en.json": '{"a": "Hello there"}',
        "loc/fr.json": '{"a": "Bonjour toi"}',
        "engine.json": '{"a": "Some words"}',
        "engine.ini": "[a]\nx=1\n",
        "broken.json": "{",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    found = {f["path"]: f["suggested"] for f in scan(tmp_path, set())["files"]}
    assert found == {"loc/en.json": True, "loc/fr.json": False, "engine.json": False}
    assert len(scan(SAMPLE, set())["files"]) >= 7 and DEFAULT

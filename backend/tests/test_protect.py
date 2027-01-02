import pytest

from taarib.protect import TagError, check, compile_patterns, protect, restore


@pytest.mark.parametrize(
    "text, tokens",
    [
        ("Hello {0}, you have {1:N2} gold", ["{0}", "{1:N2}"]),
        ("%s deals %d damage", ["%s", "%d"]),
        ("%1$s hits %.2f%%", ["%1$s", "%.2f", "%%"]),
        ("%ds left", ["%d"]),
        ("50%damage boost", []),
        ("100% sure", []),
        ("+{0}% crit", ["{0}"]),
        ("%PLAYER% joined", ["%PLAYER%"]),
        ("<color=#fff>Run</color>", ["<color=#fff>", "</color>"]),
        ('<sprite name="coin"> 5', ['<sprite name="coin">']),
        ("<#ff0000>Hot</color>", ["<#ff0000>", "</color>"]),
        ("<Rich>Danger</>", ["<Rich>", "</>"]),
        ("I <3 you", []),
        (r"One\nTwo", [r"\n"]),
        ("One\r\nTwo\nThree", ["\r\n", "\n"]),
        ("Press [Button_A] or [E] or [Space]", ["[Button_A]", "[E]", "[Space]"]),
        ("[door opens] Who's there?", []),
        ("[Narrator: calm] Once", []),
        ("[color=red]Hi[/color]", ["[color=red]", "[/color]"]),
        ("${name} and {{user}}", ["${name}", "{{user}}"]),
        ("{n, plural, one {# item} other {# items}}", ["{n, plural, one {# item} other {# items}}"]),
        ("literal ⟦0⟧ and {0}", ["⟦0⟧", "{0}"]),
    ],
)
def test_locks_exactly_the_tags(text, tokens):
    locked = protect(text)
    assert list(locked.tokens) == tokens
    assert restore(locked.text, locked) == text


@pytest.mark.parametrize("text", ["{0}/{1}", "100%", "---", "", "<b>%d</b>", "12:30"])
def test_nothing_to_translate(text):
    assert not protect(text).translatable


def test_markers_may_move_and_use_arabic_digits():
    locked = protect("{0} took {1}")
    assert restore("أخذ ⟦1⟧ من ⟦٠⟧", locked) == "أخذ {1} من {0}"


@pytest.mark.parametrize("reply", ["أخذ ⟦0⟧", "⟦0⟧ ⟦1⟧ ⟦1⟧", "⟦0⟧ ⟦1⟧ ⟦2⟧", "⟦0⟧ ⟦1⟧ ⟦", "{0} {1}"])
def test_damaged_markers_are_rejected(reply):
    with pytest.raises(TagError):
        restore(reply, protect("{0} took {1}"))


def test_swapped_pair_is_rejected():
    locked = protect("<b>Run</b> now")
    with pytest.raises(TagError):
        restore("⟦1⟧اركض⟦0⟧ الآن", locked)
    crossed = protect("<b><i>Run</i></b>")
    with pytest.raises(TagError):
        restore("⟦0⟧⟦1⟧اركض⟦3⟧⟦2⟧", crossed)


def test_unpaired_tags_do_not_block():
    locked = protect("A<br>B <b>C</b>")
    assert restore("⟦1⟧ج⟦2⟧ أ⟦0⟧ب", locked) == "<b>ج</b> أ<br>ب"


ARTICLE = "First part. {0}\n\n1. Second part.\nThird part.\n\nFourth part.\n\nLast part."


@pytest.mark.parametrize("reply, arabic", [
    ("أ. ⟦0⟧⟦1⟧⟦2⟧1. ب.⟦3⟧ج.⟦4⟧⟦5⟧د.⟦6⟧⟦7⟧ه.", "أ. {0}\n\n1. ب.\nج.\n\nد.\n\nه."),
    ("أ. ⟦0⟧⟦1⟧1. ب.⟦3⟧ج.⟦5⟧د.⟦6⟧⟦7⟧ه.", "أ. {0}\n\n1. ب.\nج.\n\nد.\n\nه."),  # halves of empty lines lost
    ("أ. ⟦0⟧⟦1⟧⟦2⟧1. ب.⟦3⟧ج.⟦4⟧⟦5⟧⟦5⟧د.⟦6⟧⟦7⟧⟦3⟧ه.", "أ. {0}\n\n1. ب.\nج.\n\nد.\n\nه."),  # doubled
    ("أ. ⟦0⟧\n\n1. ب.\nج.\n\nد.\n\nه.", "أ. {0}\n\n1. ب.\nج.\n\nد.\n\nه."),  # written as line breaks
])  # fmt: skip
def test_lost_line_breaks_are_put_back(reply, arabic):
    assert restore(reply, protect(ARTICLE)) == arabic


def test_one_lost_line_break_goes_to_the_nearest_sentence():
    locked = protect("The storm is very close now. Stay here.\nDo not open the door to anyone.")
    assert restore("العاصفة قريبة جدا الآن. ابق هنا. لا تفتح الباب لأحد أبدا.", locked).split("\n") == [
        "العاصفة قريبة جدا الآن. ابق هنا.", "لا تفتح الباب لأحد أبدا.",
    ]  # fmt: skip


@pytest.mark.parametrize("reply", [
    "أ.⟦1⟧⟦2⟧1. ب.⟦3⟧ج.⟦4⟧⟦5⟧د.⟦6⟧⟦7⟧ه.",  # the variable is missing
    "أ. ⟦0⟧⟦0⟧⟦1⟧⟦2⟧1. ب.⟦3⟧ج.⟦4⟧⟦5⟧د.⟦6⟧⟦7⟧ه.",
    "أ. ⟦0⟧ ب. ج. د. ه.",  # no paragraphs at all
    "أ. ⟦0⟧⟦1⟧⟦2⟧1. ب.⟦3⟧ج.⟦4⟧⟦5⟧د.⟦6⟧⟦7⟧ه.⟦8⟧",
])  # fmt: skip
def test_anything_more_is_still_rejected(reply):
    with pytest.raises(TagError):
        restore(reply, protect(ARTICLE))


def test_button_names_are_locked():
    assert protect("Pin ([InventoryActionSecondary])").tokens == ("[InventoryActionSecondary]",)
    assert protect("[Collector leviathan roar] [laughing] [Redacted]").tokens == ()


def test_manual_edit_check():
    check("Hi {0}", "أهلًا {0}")
    with pytest.raises(TagError, match=r"missing \{0\}"):
        check("Hi {0}", "أهلًا")


def test_game_specific_patterns():
    assert protect("Go @hero@", compile_patterns(["@\\w+@"])).tokens == ("@hero@",)
    with pytest.raises(ValueError):
        compile_patterns(["x*"])

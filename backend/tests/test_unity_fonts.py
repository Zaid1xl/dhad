"""Fonts inside the files of Unity games: found, replaced, and put back exactly."""

import random
import zipfile
import zlib

import numpy as np
import pytest
import unity_sample as sample
from test_files import fake, api, game, ok, post, project  # noqa: F401

from taarib.files import fonts
from taarib.files.text import FileError
from taarib.files.unity import checksum, embedded, layouts, peek, search

LATIN = None
BUNDLE = "Sample_Data/StreamingAssets/aa/fonts.bundle"
ASSETS = "Sample_Data/resources.assets"


def latin() -> bytes:
    """A font with English letters only."""
    global LATIN
    if not LATIN:
        import io

        from fontTools import subset
        from fontTools.ttLib import TTFont

        font = TTFont(io.BytesIO(fonts.replacement("cairo", "")))
        cut = subset.Subsetter()
        cut.populate(unicodes=range(0x20, 0x7F))
        cut.subset(font)
        out = io.BytesIO()
        font.save(out)
        LATIN = out.getvalue()
    return LATIN


def dynamic() -> dict:
    return {
        1: sample.font("Game-Bold", latin()),
        2: sample.texture("Game Atlas", 64, 64),
        3: sample.material("Game Material", 2, 64, 64),
        4: sample.tmp("Game SDF", 2, 64, source=1),
        5: sample.material("Other", 9, 64, 64),
        6: sample.font("Second", latin()),
    }


def static(**change) -> dict:
    return {
        1: sample.texture("Atlas", 64, 64, **change),
        2: sample.material("Material", 1, 64, 64),
        3: sample.tmp("First SDF", 1, 64),
        4: sample.tmp("Same Atlas SDF", 1, 64),
    }


@pytest.fixture
def unity(game):  # noqa: F811
    for path, data in {
        "Sample_Data/globalgamemanagers": sample.serialized({1: sample.texture("x", 1, 1)}),
        BUNDLE: sample.bundle({"CAB-1": sample.serialized(dynamic())}),
        ASSETS: sample.serialized(static()),
    }.items():
        (game / path).parent.mkdir(parents=True, exist_ok=True)
        (game / path).write_bytes(data)
    return game


def listed(api, project) -> dict[str, dict]:  # noqa: F811
    found = ok(api.get(f"/api/files/projects/{project}/fonts"))
    return {f["name"]: f for f in found if f["kind"] != "file"}


def replace(api, project, paths, font="cairo"):  # noqa: F811
    return ok(api.post(f"/api/files/projects/{project}/fonts", json={"paths": paths, "font": str(font)}))


def objects(data: bytes) -> dict[int, object]:
    _, [asset] = embedded._load(data, "")
    return asset.objects


@pytest.mark.parametrize("layout", layouts.LAYOUTS)
def test_every_layout_is_recognised_by_its_bytes(layout):
    values = sample.blank_layout(layout) | {"m_Name": "خط SDF", "m_Enabled": 1}
    if "m_Version" in values:
        values["m_Version"] = "1.1.0"
    data = layouts.write(values, layout)
    found, which = layouts.read(data)
    assert layouts.write(found, which) == data and found["m_Name"] == "خط SDF"
    assert layouts.read(data + b"\0") is None and layouts.read(data[:-1]) is None


def test_checksum_can_be_kept():
    make = random.Random(5)
    for size in (0, 1, 7, 5000):
        parts = [make.randbytes(50), make.randbytes(20) + bytes(4) + make.randbytes(size), make.randbytes(size)]
        new = checksum.keep(parts, 1, 20, 0x12345678)
        assert zlib.crc32(parts[0] + new + parts[2]) == 0x12345678
        assert new[:20] == parts[1][:20] and new[24:] == parts[1][24:]


def test_fonts_are_found(api, project, unity):  # noqa: F811
    found = listed(api, project)
    assert {n: f["kind"] for n, f in found.items()} == {
        "Game-Bold": "font", "Game SDF": "tmp_dynamic", "Second": "font",
        "First SDF": "tmp_static", "Same Atlas SDF": "tmp_static",
    }  # fmt: skip
    assert found["Game SDF"]["linked"] == [found["Game-Bold"]["path"]]
    assert found["Game SDF"]["path"].startswith(BUNDLE + "|")
    assert not any(f["arabic"] or f["error"] for f in found.values())
    assert found["Game SDF"]["suggested"] and found["Game-Bold"]["suggested"]


def test_dynamic_font_is_replaced_and_restored(api, project, unity):  # noqa: F811
    before = (unity / BUNDLE).read_bytes()
    path = listed(api, project)["Game SDF"]["path"]
    assert replace(api, project, [path])[0]["error"] is None
    now = listed(api, project)
    assert now["Game SDF"]["arabic"] and now["Game SDF"]["shapes"] and now["Game SDF"]["state"] == "applied"
    assert now["Game-Bold"]["state"] == "applied"  # goes along, or the game would draw wrong letters
    assert now["Second"]["state"] == "none" and not now["Second"]["arabic"]

    data = (unity / BUNDLE).read_bytes()
    assert data != before and peek.checksum(data) == peek.checksum(before)
    inside = objects(data)
    bold = fonts.replacement("cairo", "x-Bold.ttf")
    assert embedded._font_data(inside[1].read()) == bold
    values, _ = layouts.read(inside[4].get_raw_data())
    assert values["m_GlyphTable"] == values["m_CharacterTable"] == values["m_UsedGlyphRects"] == []
    assert values["m_AtlasWidth"] == 2048 and values["m_AtlasPopulationMode"] == 1
    assert values["m_FaceInfo"]["m_LineHeight"] == 40
    texture = inside[2].read_typetree()
    assert (texture["m_Width"], texture["m_Height"]) == (2048, 2048) and not any(texture["image data"])
    size = dict(embedded._pairs(inside[3].read_typetree()["m_SavedProperties"]["m_Floats"]))
    assert size == {"_GradientScale": 6, "_TextureHeight": 2048, "_TextureWidth": 2048}
    assert inside[5].get_raw_data() == dynamic()[5][1] and inside[6].get_raw_data() == dynamic()[6][1]

    ok(post(api, project, "restore"))
    assert (unity / BUNDLE).read_bytes() == before
    assert listed(api, project)["Game SDF"]["state"] == "none"


def test_static_fonts_on_one_texture_keep_their_letters(api, project, unity):  # noqa: F811
    before = (unity / ASSETS).read_bytes()
    found = listed(api, project)
    replace(api, project, [found["First SDF"]["path"], found["Same Atlas SDF"]["path"]])
    inside = objects((unity / ASSETS).read_bytes())
    texture = inside[1].read_typetree()
    wide, high = texture["m_Width"], texture["m_Height"]
    pixels = np.frombuffer(bytes(texture["image data"]), np.uint8).reshape(high, wide)
    assert (pixels[:64, :64] == 9).all() and wide > 64
    places = []
    for number in (3, 4):
        values, _ = layouts.read(inside[number].get_raw_data())
        assert (values["m_AtlasWidth"], values["m_AtlasHeight"]) == (wide, high)
        glyphs = {g["m_Index"]: g for g in values["m_GlyphTable"]}
        letters = {c["m_Unicode"]: glyphs[c["m_GlyphIndex"]] for c in values["m_CharacterTable"]}
        assert len(glyphs) == len(values["m_GlyphTable"]) == len(letters)
        assert letters[65]["m_GlyphRect"] == {"m_X": 8, "m_Y": 8, "m_Width": 8, "m_Height": 8}  # the game's own A
        assert all(ord(c) in letters for c in "aZ09.!? ابتثجحخدذرزسشصضطظعغفقكلمنهويىةءأإآؤئ،؟ﺑﺒﺐﻻﻼﷲ")
        for code, glyph in letters.items():
            x, y, w, h = glyph["m_GlyphRect"].values()
            if w and code != 65:
                assert x - 5 >= 0 and y - 5 >= 0 and x + w + 5 <= wide and y + h + 5 <= high
                assert pixels[y : y + h, x : x + w].max() > 127  # something is drawn there
                places.append((x - 5, y - 5, w + 10, h + 10))
    used = np.zeros((high, wide), np.uint8)
    used[:64, :64] = 1
    for x, y, w, h in places:
        used[y : y + h, x : x + w] += 1
    assert used.max() == 1  # no letter touches another

    ok(post(api, project, "restore", paths=[found["First SDF"]["path"]]))
    now = listed(api, project)
    assert now["First SDF"]["state"] == "none" and now["Same Atlas SDF"]["state"] == "applied"
    assert not now["First SDF"]["arabic"] and now["Same Atlas SDF"]["arabic"]
    ok(post(api, project, "restore", paths=[found["Same Atlas SDF"]["path"]]))
    assert (unity / ASSETS).read_bytes() == before


def test_fonts_replaced_one_after_another_start_from_the_original(api, project, unity, tmp_path):  # noqa: F811
    before = (unity / BUNDLE).read_bytes()
    found = listed(api, project)
    own = tmp_path / "mine.ttf"
    own.write_bytes(fonts.replacement("tajawal", ""))
    replace(api, project, [found["Second"]["path"]], own)
    own.unlink()  # a copy is kept
    replace(api, project, [found["Game SDF"]["path"]])
    now = listed(api, project)
    assert now["Second"]["state"] == now["Game SDF"]["state"] == "applied"
    assert now["Second"]["arabic"] and now["Game SDF"]["arabic"]
    view = ok(api.get(f"/api/files/projects/{project}"))
    assert [(f["path"], f["kind"], f["detail"]) for f in view["installed"]] == [(BUNDLE, "unity", "")]
    ok(post(api, project, "restore", paths=[BUNDLE]))
    assert (unity / BUNDLE).read_bytes() == before


def test_an_updated_game_is_not_overwritten(api, project, unity):  # noqa: F811
    path = listed(api, project)["Second"]["path"]
    replace(api, project, [path])
    new = sample.bundle({"CAB-1": sample.serialized(dynamic() | {8: sample.texture("new", 4, 4)})})
    (unity / BUNDLE).write_bytes(new)
    assert listed(api, project)["Second"]["state"] == "changed"
    assert replace(api, project, [path])[0]["error"]["code"] == "font_changed"
    assert (unity / BUNDLE).read_bytes() == new
    ok(post(api, project, "accept", path=BUNDLE))
    assert replace(api, project, [path])[0]["error"] is None
    ok(post(api, project, "restore"))
    assert (unity / BUNDLE).read_bytes() == new


def test_a_shared_zip_has_the_new_fonts(api, project, unity, tmp_path):  # noqa: F811
    replace(api, project, [listed(api, project)["Second"]["path"]])
    ok(post(api, project, "export", path=str(tmp_path / "a.zip")))
    with zipfile.ZipFile(tmp_path / "a.zip") as archive:
        assert archive.read(f"Game files/{BUNDLE}") == (unity / BUNDLE).read_bytes()
        assert "Font licences/Cairo-OFL.txt" in archive.namelist()


def test_font_without_arabic_is_refused(api, project, unity, tmp_path):  # noqa: F811
    (tmp_path / "latin.ttf").write_bytes(latin())
    before = (unity / BUNDLE).read_bytes()
    [result] = replace(api, project, [listed(api, project)["Second"]["path"]], tmp_path / "latin.ttf")
    assert result["error"]["code"] == "font_no_arabic" and (unity / BUNDLE).read_bytes() == before


def test_texture_in_a_file_beside(tmp_path):
    stream = {"offset": 16, "size": 64 * 64, "path": "resources.assets.resS"}
    data = sample.serialized(static(**{"image data": b"", "m_StreamData": stream}))
    path = tmp_path / "resources.assets"
    chosen = {"#3": fonts.replacement("cairo", "")}
    with pytest.raises(FileError) as error:
        embedded.patch(path, data, chosen)
    assert error.value.code == "file_missing"
    (tmp_path / "resources.assets.resS").write_bytes(bytes(16) + bytes([7]) * (64 * 64))
    texture = objects(embedded.patch(path, data, chosen))[1].read_typetree()
    assert set(bytes(texture["image data"])[:64]) == {7} and texture["m_StreamData"]["size"] == 0


@pytest.mark.parametrize("which", range(len(layouts.LAYOUTS)))
def test_every_version_of_textmeshpro(tmp_path, which):
    things = static() | {3: sample.tmp("Old", 1, 64, which=which), 4: sample.material("m", 1, 64, 64)}
    data = sample.serialized(things)
    new = embedded.patch(tmp_path / "a.assets", data, {"#3": fonts.replacement("cairo", "")})
    [font] = embedded.read(new)
    assert font.arabic and font.shapes and font.name == "Old"
    values, _ = layouts.read(objects(new)[3].get_raw_data())
    if "m_GlyphTable" not in values:  # measured from the top, so the game's own A moves with the height
        high = values["m_fontInfo"]["AtlasHeight"]
        assert values["m_glyphInfoList"][0]["y"] == 8 + high - 64


def test_unknown_and_broken_files_are_left_alone(tmp_path):
    def holds(data: bytes) -> bool:
        (tmp_path / "f").write_bytes(data)
        return peek.holds_fonts(tmp_path / "f")

    plain = {1: sample.texture("x", 4, 4)}
    assert not holds(sample.serialized(plain)) and not holds(sample.bundle({"CAB-1": sample.serialized(plain)}))
    assert holds(sample.serialized(static())) and holds(sample.bundle({"CAB-1": sample.serialized(static())}))
    assert not holds(b"") and not holds(b"text" * 100) and not holds(bytes(200))
    kind, raw = sample.tmp("Strange", 1, 64)
    data = sample.serialized(static() | {3: (kind, raw + bytes(8))})
    strange = next(f for f in embedded.read(data) if f.name == "Strange")
    assert strange.problem == "font_layout"
    with pytest.raises(FileError):
        embedded.patch(tmp_path / "a", data, {strange.key: fonts.replacement("cairo", "")})
    whole = sample.bundle({"CAB-1": sample.serialized(static())})
    for size in (100, len(whole) // 2, len(whole) - 20):
        (tmp_path / "cut").write_bytes(whole[:size])
        assert search.look(tmp_path / "cut") == []


def test_fonts_of_other_scripts_are_not_suggested():
    assert embedded._suggest(False, {ord("a")})
    assert not embedded._suggest(False, {ord("a"), 0x4E00}) and not embedded._suggest(True, {ord("a")})
    assert not embedded._suggest(False, {0xE000})


def test_version_comes_from_the_game(tmp_path):
    (tmp_path / "data.unity3d").write_bytes(sample.bundle({"a": b"x" * 99}, "2021.3.5f1"))
    assert peek.version(tmp_path / "deep" / "file.bundle") == "2021.3.5f1"
    data = sample.bundle({"CAB-1": sample.serialized(dynamic(), "0.0.0")}, "0.0.0")
    assert len(embedded.read(data, sample.VERSION)) == 3

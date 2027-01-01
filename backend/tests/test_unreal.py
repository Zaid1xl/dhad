"""Unreal games: .locres files, archives in every layout, and the patch that is added beside them."""

import hashlib
import io
import json
import sqlite3
import struct
import subprocess
import sys
import zipfile
import zlib

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fontTools import subset
from fontTools.ttLib import TTFont
from test_files import add, batch, ok, post, rows
from test_translate import api, fake  # noqa: F401  (fixtures)

from taarib.files import fonts
from taarib.files.scan import close_text, open_text, scan
from taarib.files.text import FileError
from taarib.files.unreal import game as unreal
from taarib.files.unreal import fonts as pak_fonts
from taarib.files.unreal import iostore, locres, pak
from taarib.files.unreal.binary import string
from taarib.store import Store

KEY = bytes(range(32))
INNER = "Diver/Content/Localization/Game/en/Game.locres"
BASE = "Diver/Content/Paks/Diver-Windows.pak"
PATCH = "Diver/Content/Paks/~mods/Dhad_Arabic_P.pak"
TEXT = f"{BASE}|{INNER}"
LINES = {
    "start": "Start the game",
    "gas": 'Your "O2" is low.\nSurface now!',
    "coins": "You have <b>{count}</> coins",
    "code": "ITEM_ID",
    "empty": "",
    "name": "Café “Déjà vu” 🌊",
}


def table(lines: dict[str, str], version: int = 3, namespace: str = "UI") -> bytes:
    """A .locres file."""
    found = [["locres", version], [namespace, 111, len(lines)]]
    found += [[key, 1000 + n, zlib.crc32(text.encode()), text] for n, (key, text) in enumerate(lines.items())]
    return locres.to_bytes("".join(json.dumps(row) + "\n" for row in found))


def texts(data: bytes) -> dict[str, str]:
    found = [json.loads(line) for line in locres.to_text(data).splitlines()]
    return {row[0]: row[3] for row in found if len(row) == 4}


def encrypt(data: bytes) -> bytes:
    encryptor = Cipher(algorithms.AES(KEY), modes.ECB()).encryptor()
    return encryptor.update(data + bytes(-len(data) % 16)) + encryptor.finalize()


def archive(files: dict[str, bytes], version: int, packed=False, locked=False, method=b"Zlib") -> bytes:
    """An archive as Unreal 4 writes them, compressed and encrypted on demand."""
    out, index = bytearray(), string("../../../") + struct.pack("<I", len(files))
    for name, data in files.items():
        blocks = [data[n : n + 1000] for n in range(0, len(data), 1000)] if packed else []
        squeezed = [zlib.compress(b) for b in blocks]
        offset, at = len(out), 53 + (4 + 16 * len(blocks) if packed else 0)
        places, body = [], b""
        for part in squeezed or [data]:
            start = at + len(body) + (offset if version < 5 else 0)
            places.append((start, start + len(part)))
            body += encrypt(part) if locked else part
        size = sum(map(len, squeezed)) if packed else len(data)
        rest = struct.pack("<QQI", size, len(data), int(packed)) + hashlib.sha1(body).digest()
        if packed:
            rest += struct.pack("<I", len(places)) + b"".join(struct.pack("<QQ", *p) for p in places)
        rest += struct.pack("<BI", locked, 1000 if packed else 0)
        out += struct.pack("<Q", 0) + rest + body
        index += string(name) + struct.pack("<Q", offset) + rest
    index += bytes(-len(index) % 16) if locked else b""
    digest, start = hashlib.sha1(index).digest(), len(out)
    out += encrypt(index) if locked else index
    footer = (bytes(16) if version >= 7 else b"") + (bytes([locked]) if version >= 4 else b"")
    footer += struct.pack("<IIQQ", pak.MAGIC, version, start, len(index)) + digest
    footer += method.ljust(32, b"\0") + bytes(4 * 32) if version >= 8 else b""
    return bytes(out + footer)


@pytest.fixture
def game(tmp_path):
    """An Unreal 5 game whose text is in an archive."""
    root = tmp_path / "Diver"
    path = root / BASE
    path.parent.mkdir(parents=True)
    other = table({"start": "Spiel starten"})
    files = {INNER: table(LINES), INNER.replace("/en/", "/de/"): other, "Diver/Config/Game.ini": b"[a]"}
    path.write_bytes(pak.build(files, 11))
    return root


@pytest.fixture
def project(api, game):  # noqa: F811
    return ok(api.post("/api/files/folder", json={"path": str(game)}))["id"]


def look(api, project):  # noqa: F811
    return ok(api.get(f"/api/files/projects/{project}/scan"))


def view(api, project):  # noqa: F811
    return ok(api.get(f"/api/files/projects/{project}"))


# .locres


@pytest.mark.parametrize("version", [0, 1, 2, 3])
def test_locres_reads_back_in_every_version(version):
    data = table(LINES, version)
    assert data.startswith(locres.MAGIC) == (version > 0)
    assert texts(data) == LINES
    text, encoding = open_text(data, "Game.locres")
    assert close_text(text, encoding) == data
    row = json.loads(text.splitlines()[3])
    assert row[2] == zlib.crc32(LINES["gas"].encode())  # Unreal ignores a text whose hash is wrong
    assert row[1] == (1001 if version >= 2 else 0)


def test_locres_shares_equal_texts():
    data = table({"a": "Yes", "b": "Yes", "c": "No"})
    start = struct.unpack_from("<q", data, 17)[0]
    assert struct.unpack_from("<i", data, start)[0] == 2
    assert texts(data) == {"a": "Yes", "b": "Yes", "c": "No"}


@pytest.mark.parametrize("version", [0, 3])
def test_damaged_locres_is_refused(version):
    data = table(LINES, version)
    for broken in (data[:-9], data[: len(data) // 2], data[:20], b"", locres.MAGIC + b"\x09" + bytes(40)):
        with pytest.raises(FileError) as caught:
            open_text(broken, "a.locres")
        assert caught.value.code == "parse"


# Archives


@pytest.mark.parametrize("version", [3, 4, 5, 6, 7, 8, 11, 12])
def test_written_archive_reads_back(tmp_path, version):
    files = {INNER: table(LINES), "Diver/Config/a.ini": b"x" * 70000, "top.txt": b"1", "é/ش.txt": b"2"}
    path = tmp_path / "a.pak"
    path.write_bytes(pak.build(files, version))
    found = pak.Pak(path)
    assert found.version == version and found.mount == pak.ROOT
    assert {found.full(n): found.read(n) for n in found.names()} == files


@pytest.mark.parametrize("version", [3, 4, 5, 7, 8])
@pytest.mark.parametrize("locked", [False, True])
def test_compressed_and_encrypted_archives(tmp_path, version, locked):
    if locked and version < 4:
        pytest.skip("the list of files could not be encrypted yet")
    files = {INNER: table({str(n): f"Line number {n}" for n in range(300)}), "b/c.txt": b"short"}
    path = tmp_path / "a.pak"
    path.write_bytes(archive(files, version, packed=True, locked=locked))
    if locked:
        for key, code in ((None, "locked"), (bytes(32), "bad_key")):
            with pytest.raises(pak.PakError) as caught:
                pak.Pak(path, key)
            assert caught.value.code == code
    found = pak.Pak(path, KEY if locked else None)
    assert {found.full(n): found.read(n) for n in found.names()} == files


def test_version_12_names_files_without_a_closing_zero(tmp_path):
    # The layout of Subnautica 2 (Unreal 5): folders keep the zero, files lose it.
    data = pak.build({INNER: table(LINES)}, 12)
    folder, _, file = INNER.rpartition("/")
    named = struct.pack("<i", len(folder) + 2) + folder.encode() + b"/\0" + struct.pack("<i", 1)
    assert named + struct.pack("<i", len(file)) + file.encode() + struct.pack("<i", 0) in data
    path = tmp_path / "a.pak"
    path.write_bytes(data)
    assert pak.Pak(path).names() == [INNER]
    assert pak.version_for(pak.Pak(path)) == 12


def test_text_in_a_version_12_archive_is_found(game):
    (game / BASE).write_bytes(pak.build({INNER: table(LINES)}, 12))
    found = scan(game, set())
    assert [(f["path"], f["suggested"]) for f in found["files"]] == [(TEXT, True)]
    assert found["notices"] == []
    packed = unreal.pack(game / BASE, "", {INNER: table({"start": "ابدأ"})})
    (game / PATCH).parent.mkdir()
    (game / PATCH).write_bytes(packed)
    patch = pak.Pak(game / PATCH)
    assert patch.version == 12 and texts(patch.read(INNER)) == {"start": "ابدأ"}


def test_hash_of_a_path_is_the_one_unreal_uses():
    # Taken from an archive that Unreal 5 wrote.
    assert pak.path_hash("", 0) == 0xCBF29CE484222325
    assert pak.path_hash("A/B.txt", 7) == pak.path_hash("a/b.TXT", 7) != pak.path_hash("a/b.txt", 8)


def test_unknown_compression_and_damage_are_told_apart(tmp_path):
    path = tmp_path / "a.pak"
    path.write_bytes(archive({INNER: table(LINES)}, 8, packed=True, method=b"Mystery"))
    with pytest.raises(pak.PakError) as caught:
        pak.Pak(path).read(INNER)
    assert caught.value.code == "compression"
    path.write_bytes(archive({INNER: table(LINES)}, 8, packed=True, method=b"Oodle"))  # it is zlib
    with pytest.raises(pak.PakError) as caught:
        pak.Pak(path).read(INNER)
    assert caught.value.code == "damaged"
    data = bytearray(pak.build({INNER: table(LINES)}, 11))
    data[-400] ^= 1  # within the lists
    path.write_bytes(data)
    with pytest.raises(pak.PakError) as caught:
        pak.Pak(path)
    assert caught.value.code == "damaged"
    path.write_bytes(b"just some other kind of archive" * 20)
    with pytest.raises(pak.PakError) as caught:
        pak.Pak(path)
    assert caught.value.code == "not_pak"


def test_lz4():
    assert pak._lz4(b"\x35abc\x03\x00\x10!", 13) == b"abcabcabcabc!"


def test_the_oodle_program_runs_apart_from_the_app():
    """It is under the GPL, so the app must never import it."""
    code = "import sys, taarib.api; sys.exit('ooz' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=pak.Path(pak.__file__).parents[3]).returncode == 0
    assert "GNU GENERAL PUBLIC LICENSE" in (pak._OODLE.parent / "LICENSE.txt").read_text(encoding="utf-8")
    assert pak._oodle([]) == b""


@pytest.mark.parametrize("text", [KEY.hex(), "0x" + KEY.hex().upper(), f" {KEY.hex()}\n",
                                  "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="])  # fmt: skip
def test_ways_to_write_a_key(text):
    assert pak.parse_key(text) == KEY


def test_later_archives_win():
    names = ["P/pakchunk10-Win_2_P.pak", "P/a_P.pak", "P/z.pak", "P/b_1_P.pak"]
    assert sorted(names, key=unreal.order) == ["P/z.pak", "P/a_P.pak", "P/b_1_P.pak", "P/pakchunk10-Win_2_P.pak"]
    assert unreal.patch_for("G/Content/Paks/sub/x.pak") == "G/Content/Paks/~mods/Dhad_Arabic_P.pak"


# Through the app


def test_translate_install_restore(api, project, game):  # noqa: F811
    base = (game / BASE).read_bytes()
    found = {f["path"]: f for f in look(api, project)["files"]}
    assert found[TEXT]["suggested"] and found[TEXT]["strings"] == 4  # not the code, nor the empty one
    german = found[TEXT.replace("/en/", "/de/")]
    assert german["other_language"] and not german["suggested"]

    add(api, project, TEXT)
    assert batch(api, project)["status"] == "finished"
    assert view(api, project)["files"][0]["state"] == "none"
    assert ok(post(api, project, "install")) == [{"path": TEXT, "error": None}]

    now = view(api, project)
    assert now["files"][0]["state"] == "applied"
    assert [(p["path"], p["kind"], p["state"]) for p in now["installed"]] == [(PATCH, "pak", "applied")]
    assert (game / BASE).read_bytes() == base, "the game's own archive is never touched"
    added = pak.Pak(game / PATCH)
    assert [added.full(n) for n in added.names()] == [INNER]  # the same path, so it covers the original
    arabic = texts(added.read(INNER))
    assert arabic["start"] == "ترجمة" and arabic["coins"] == "ترجمة <b> {count} </>"
    assert arabic["code"] == "ITEM_ID" and list(arabic) == list(LINES)
    assert api.delete(f"/api/files/{now['files'][0]['id']}").json()["detail"]["code"] == "restore_first"

    assert ok(post(api, project, "restore"))[0]["error"] is None
    assert not (game / PATCH).parent.exists(), "the folder goes as well"
    assert view(api, project)["installed"] == [] and (game / BASE).read_bytes() == base


def test_restoring_leaves_other_mods_alone(api, project, game):  # noqa: F811
    other = game / "Diver/Content/Paks/~mods/Other_P.pak"
    other.parent.mkdir()
    other.write_bytes(b"someone else's")
    add(api, project, TEXT)
    batch(api, project)
    ok(post(api, project, "install"))
    ok(post(api, project, "restore"))
    assert [p.name for p in other.parent.iterdir()] == ["Other_P.pak"]


def test_edits_make_the_patch_outdated_until_installed_again(api, project, game):  # noqa: F811
    [file] = add(api, project, TEXT)
    batch(api, project)
    ok(post(api, project, "install"))
    row = next(r for r in rows(api, file["id"]) if r["key"] == "UI/start")
    assert api.patch(f"/api/files/strings/{row['id']}", json={"target": "ابدأ"}).status_code == 204
    assert view(api, project)["files"][0]["state"] == "outdated"
    ok(post(api, project, "install"))
    assert view(api, project)["files"][0]["state"] == "applied"
    assert texts(pak.Pak(game / PATCH).read(INNER))["start"] == "ابدأ"


def test_patch_changed_or_deleted_by_hand(api, project, game):  # noqa: F811
    add(api, project, TEXT)
    batch(api, project)
    ok(post(api, project, "install"))
    (game / PATCH).write_bytes(b"something else")
    assert view(api, project)["installed"][0]["state"] == "changed"
    assert ok(post(api, project, "install"))[0]["error"]["code"] == "pak_changed"
    assert ok(post(api, project, "restore"))[0]["error"]["code"] == "changed"
    assert ok(post(api, project, "restore", force=True))[0]["error"] is None
    assert not (game / PATCH).exists()

    ok(post(api, project, "install"))
    (game / PATCH).unlink()
    assert view(api, project)["installed"] == []
    assert ok(post(api, project, "install"))[0]["error"] is None


def test_a_friends_patch_comes_back_after_restoring(api, project, game):  # noqa: F811
    (game / PATCH).parent.mkdir()
    (game / PATCH).write_bytes(b"from a friend")
    add(api, project, TEXT)
    batch(api, project)
    ok(post(api, project, "install"))
    assert (game / PATCH).read_bytes() != b"from a friend"
    ok(post(api, project, "restore"))
    assert (game / PATCH).read_bytes() == b"from a friend"


def test_encrypted_game_asks_for_its_key(api, project, game):  # noqa: F811
    (game / BASE).write_bytes(archive({INNER: table(LINES)}, 8, packed=True, locked=True))
    notice = {"code": "encrypted", "files": [BASE]}
    assert look(api, project) == {"files": [], "notices": [notice]}
    path = f"/api/files/projects/{project}"
    assert api.patch(path, json={"aes_key": "nonsense"}).json()["detail"]["code"] == "pak_key"
    assert ok(api.patch(path, json={"aes_key": "0x" + "00" * 32}))["has_key"]
    assert look(api, project)["notices"] == [{**notice, "code": "key"}]
    answer = ok(api.patch(path, json={"aes_key": "0x" + KEY.hex()}))
    assert "aes_key" not in answer and answer["has_key"]
    found = look(api, project)
    assert found["notices"] == [] and found["files"][0]["suggested"]
    add(api, project, TEXT)
    batch(api, project)
    assert ok(post(api, project, "install"))[0]["error"] is None
    added = pak.Pak(game / PATCH)  # not encrypted, which the engine accepts
    assert added.version == 8 and texts(added.read(INNER))["start"] == "ترجمة"
    assert not ok(api.patch(path, json={"aes_key": ""}))["has_key"]


def test_loose_locres_is_changed_in_place(api, project, game):  # noqa: F811
    loose = game / INNER
    loose.parent.mkdir(parents=True)
    loose.write_bytes(table(LINES, 1))
    add(api, project, INNER)
    batch(api, project)
    ok(post(api, project, "install"))
    assert texts(loose.read_bytes())["start"] == "ترجمة" and not (game / PATCH).exists()
    ok(post(api, project, "restore"))
    assert loose.read_bytes() == table(LINES, 1)


def test_shared_zip_only_adds_the_patch(api, project, game, tmp_path):  # noqa: F811
    add(api, project, TEXT)
    batch(api, project)
    ok(post(api, project, "export", path=str(tmp_path / "a.zip")))
    with zipfile.ZipFile(tmp_path / "a.zip") as shared:
        assert f"Game files/{PATCH}" in shared.namelist()
        guide = shared.read("README.txt").decode("utf-8-sig")
        assert not any("locres" in name for name in shared.namelist())
    assert "Delete the following" in guide and "احذف ما يلي" in guide
    assert "agree to replace" not in guide and "{" not in guide


# The container beside the patch


def global_table(version: int) -> bytes:
    return iostore.MAGIC + bytes([version]) + bytes(127)


@pytest.fixture
def iostore_game(game):
    (game / BASE).with_name("global.utoc").write_bytes(global_table(8))
    return game


def beside(game):
    return [(game / PATCH).with_suffix(end) for end in (".ucas", ".utoc")]


def test_empty_container_is_consistent(iostore_game):
    made = iostore.beside(iostore_game / BASE)
    table, held = made[".utoc"], made[".ucas"]
    entries, blocks, block_size, methods = struct.unpack_from("<4I", table, 24)
    container = table[56:64]
    seeds = struct.unpack_from("<I", table, 84)[0]
    assert (entries, blocks, block_size, methods, seeds) == (1, 1, 12, 0, 1)
    assert len(table) == 144 + (12 + 10 + 24) * entries + 4 * seeds + 12 * blocks
    assert table[144:156] == container + b"\0\0\0\x06"
    assert int.from_bytes(table[161:166], "big") == len(held) == 64
    assert held[:4] == b"nCoI" and held[8:16] == container
    offset, size = struct.unpack_from("<qq", held, 44)
    assert offset + size == len(held)


@pytest.mark.parametrize("version, needed", [(7, False), (8, True), (9, True)])
def test_container_is_added_only_where_its_layout_is_known(game, version, needed):
    assert iostore.beside(game / BASE) == {}
    (game / BASE).with_suffix(".utoc").write_bytes(global_table(version))
    assert bool(iostore.beside(game / BASE)) == needed


def test_container_comes_and_goes_with_the_patch(api, project, iostore_game, tmp_path):  # noqa: F811
    add(api, project, TEXT)
    batch(api, project)
    assert ok(post(api, project, "install")) == [{"path": TEXT, "error": None}]
    assert {p.name: p.read_bytes() for p in beside(iostore_game)} == {
        f"Dhad_Arabic_P{end}": data for end, data in iostore.beside(iostore_game / BASE).items()
    }
    now = view(api, project)
    assert now["files"][0]["state"] == "applied" and len(now["installed"]) == 3
    ok(post(api, project, "export", path=str(tmp_path / "a.zip")))
    with zipfile.ZipFile(tmp_path / "a.zip") as shared:
        assert sum("Dhad_Arabic_P." in name for name in shared.namelist()) == 3
    assert all(r["error"] is None for r in ok(post(api, project, "restore")))
    assert not (iostore_game / PATCH).parent.exists()


def test_patch_from_an_older_dhad_gets_its_container(api, project, game):  # noqa: F811
    add(api, project, TEXT)
    batch(api, project)
    ok(post(api, project, "install"))  # as before: the archive alone
    assert not any(p.exists() for p in beside(game))
    (game / BASE).with_name("global.utoc").write_bytes(global_table(8))
    assert view(api, project)["files"][0]["state"] == "outdated"
    ok(post(api, project, "install"))
    assert view(api, project)["files"][0]["state"] == "applied" and all(p.exists() for p in beside(game))
    beside(game)[1].unlink()
    assert view(api, project)["files"][0]["state"] == "outdated"
    ok(post(api, project, "install"))
    ok(post(api, project, "restore"))
    assert not (game / PATCH).parent.exists()


# Arabic letters for the fonts in archives

HEADING = "Diver/Content/Fonts/Heading.ufont"
BODY = "Diver/Content/Fonts/Body.ufont"


def lettered(arabic: bool, weight: int = 400, **changes) -> bytes:
    """A font with English letters, and Arabic ones on demand."""
    font = TTFont(fonts._FOLDER / ("Cairo-Bold.ttf" if weight > 500 else "Cairo-Regular.ttf"))
    if not arabic:
        cut = subset.Subsetter(subset.Options(layout_features=["kern"], notdef_outline=True))
        cut.populate(unicodes=[*range(32, 127), 0xC9])
        cut.subset(font)
    font["OS/2"].usWeightClass = weight
    for name, value in changes.items():
        setattr(font["hhea"], name, value)
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()


def ufont(font: bytes) -> bytes:
    return struct.pack("<I", len(font)) + font + bytes(4)


def shaped(data: bytes) -> set[str]:
    return {r.ScriptTag for r in TTFont(io.BytesIO(data))["GSUB"].table.ScriptList.ScriptRecord}


def paks(tmp_path, files: dict[str, bytes]):
    (tmp_path / "Paks").mkdir()
    (tmp_path / "Paks/a.pak").write_bytes(pak.build(files, 12))
    return tmp_path / "Paks"


@pytest.mark.parametrize("wrap", [ufont, bytes])
def test_heading_font_gets_arabic_letters(tmp_path, wrap):
    plain = lettered(False, 700, ascent=900)
    folder = paks(tmp_path, {HEADING: wrap(plain), BODY: wrap(lettered(True))})
    made, failed = pak_fonts.arabic(folder, "", False)
    assert list(made) == [HEADING] and failed == []
    data = made[HEADING]
    if wrap is ufont:
        assert struct.unpack_from("<I", data)[0] == len(data) - 8 and data.endswith(bytes(4))
        data = data[4:-4]
    old, new = TTFont(io.BytesIO(plain)), TTFont(io.BytesIO(data))
    assert fonts.describe(data)["arabic"] and "arab" in shaped(data)  # letters join
    assert (new["hhea"].ascent, new["OS/2"].usWeightClass) == (900, 700)
    for code, name in old.getBestCmap().items():
        assert new["hmtx"][new.getBestCmap()[code]] == old["hmtx"][name]
        assert new["glyf"][new.getBestCmap()[code]].numberOfContours == old["glyf"][name].numberOfContours


def test_legacy_fix_needs_the_joined_shapes(tmp_path):
    cut = TTFont(io.BytesIO(lettered(True)))
    for table in cut["cmap"].tables:
        table.cmap = {c: n for c, n in table.cmap.items() if c < 0xFB50}
    out = io.BytesIO()
    cut.save(out)
    folder = paks(tmp_path, {BODY: ufont(out.getvalue())})
    assert pak_fonts.arabic(folder, "", False) == ({}, [])
    made, failed = pak_fonts.arabic(folder, "", True)  # Cairo steps in
    assert failed == [] and fonts.describe(made[BODY][4:-4])["shapes"]


def test_fonts_that_cannot_or_need_not_change(tmp_path):
    plain = ufont(lettered(False))
    folder = paks(tmp_path, {
        "Engine/Content/Slate/Fonts/Roboto.ttf": plain, "Diver/Content/Fonts/GameIcons.ufont": plain,
        "Diver/Content/Fonts/Broken.ufont": plain[:200], "Diver/Content/Fonts/Done.ufont": ufont(lettered(True)),
    })  # fmt: skip
    assert pak_fonts.arabic(folder, "", False) == ({}, [])
    (folder / "b.pak").write_bytes(pak.build({HEADING: plain}, 12))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pak_fonts, "extend", lambda *_: 1 / 0)
        assert pak_fonts.arabic(folder, "", False) == ({}, [HEADING])


def test_fonts_are_installed_restored_and_not_shared(api, project, iostore_game, tmp_path):  # noqa: F811
    heading = ufont(lettered(False, 700))
    (iostore_game / BASE).with_name("Fonts.pak").write_bytes(pak.build({HEADING: heading}, 12))
    add(api, project, TEXT)
    batch(api, project)
    assert view(api, project)["pak_fonts"] == {"added": [], "failed": []}
    assert ok(post(api, project, "install")) == [{"path": TEXT, "error": None}]
    patch = pak.Pak(iostore_game / PATCH)
    assert sorted(patch.names()) == [HEADING, INNER]
    assert fonts.describe(patch.read(HEADING)[4:-4])["arabic"]
    now = view(api, project)
    assert now["pak_fonts"] == {"added": ["Heading"], "failed": []} and now["files"][0]["state"] == "applied"
    answer = ok(post(api, project, "export", path=str(tmp_path / "a.zip")))
    assert answer["left_out"] == 1
    with zipfile.ZipFile(tmp_path / "a.zip") as shared:
        (tmp_path / "shared.pak").write_bytes(shared.read(f"Game files/{PATCH}"))
    assert pak.Pak(tmp_path / "shared.pak").names() == [INNER]
    ok(post(api, project, "restore"))
    assert view(api, project)["pak_fonts"] == {"added": [], "failed": []}
    assert not (iostore_game / PATCH).parent.exists()


@pytest.mark.parametrize("name, engine", [
    ("Diver/Content/Paks/global.utoc", "unreal"), ("Diver_Data/globalgamemanagers", "unity"),
])  # fmt: skip
def test_packed_engines_are_explained(tmp_path, name, engine):
    path = tmp_path / name
    path.parent.mkdir(parents=True)
    path.write_bytes(b"x")
    for junk in ("Legal/PrivacyPolicy_en.txt", "Smoketest/menu.json"):
        (tmp_path / junk).parent.mkdir()
        (tmp_path / junk).write_text('{"text": "We respect your privacy"}')
    (tmp_path / "Legal/PrivacyPolicy_en.txt").write_text("title=We respect your privacy\nb=Some more words\n")
    found = scan(tmp_path, set())
    assert found["notices"] == [{"code": "packed", "engine": engine, "files": []}]
    assert found["files"] and not any(f["suggested"] for f in found["files"])
    (tmp_path / "Localization").mkdir()
    (tmp_path / "Localization/English.json").write_text('{"start": "Start the game"}')
    assert scan(tmp_path, set())["notices"] == []


def test_engine_texts_and_signed_archives(tmp_path):
    folder = tmp_path / "G/Content/Paks"
    folder.mkdir(parents=True)
    engine = "Engine/Content/Localization/Engine/en/Engine.locres"
    (folder / "G.pak").write_bytes(pak.build({engine: table(LINES)}, 11))
    found = scan(tmp_path, set())
    assert not found["files"][0]["suggested"] and found["notices"][0]["code"] == "packed"
    (folder / "G.pak").write_bytes(pak.build({INNER: table(LINES)}, 11))
    (folder / "G.sig").write_bytes(b"x")
    assert [n["code"] for n in scan(tmp_path, set())["notices"]] == ["signed"]


def test_older_database_gets_the_new_column(tmp_path):
    old = sqlite3.connect(tmp_path / "t.db")
    old.execute(
        "CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT, folder TEXT, game_id INTEGER, "
        "legacy INTEGER NOT NULL DEFAULT 0, wrap INTEGER NOT NULL DEFAULT 0)"
    )
    old.execute("INSERT INTO projects (name, folder, game_id) VALUES ('a', 'b', 1)")
    old.commit()
    old.close()
    for _ in range(2):
        store = Store(tmp_path / "t.db")
        assert store._one("SELECT * FROM projects")["aes_key"] == ""
        store.close()

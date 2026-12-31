"""Projects through the API: translate, install, restore, fonts, export. All in temporary folders."""

import shutil
import time
import zipfile

import pytest
from test_formats import SAMPLE
from test_translate import api, fake  # noqa: F401  (fixtures)

from taarib.files import fonts, shaping
from taarib.files.estimate import tokens
from taarib.files.service import FileService
from taarib.files.workspace import Workspace, sha
from taarib.providers.base import ProviderError

DIALOGUE = "Localization/dialogue.json"


@pytest.fixture
def game(tmp_path):
    folder = tmp_path / "Sample Game"
    shutil.copytree(SAMPLE, folder)
    return folder


@pytest.fixture
def project(api, game):  # noqa: F811
    return ok(api.post("/api/files/folder", json={"path": str(game)}))["id"]


def ok(reply):
    assert reply.status_code < 300, reply.text
    return reply.json() if reply.content else None


def add(api, project, *paths):  # noqa: F811
    return ok(api.post(f"/api/files/projects/{project}/files", json={"paths": paths}))["files"]


def batch(api, project, **body):  # noqa: F811
    ok(api.post(f"/api/files/projects/{project}/translate", json=body))
    for _ in range(200):
        job = ok(api.get("/api/files/job"))
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    raise AssertionError(job)


def post(api, project, what, **body):  # noqa: F811
    return api.post(f"/api/files/projects/{project}/{what}", json=body)


def rows(api, file_id, **query):  # noqa: F811
    return ok(api.get(f"/api/files/{file_id}/strings", params=query))["rows"]


def test_translate_install_restore(api, project, game):  # noqa: F811
    original = {p: p.read_bytes() for p in game.rglob("*") if p.is_file()}
    found = ok(api.get(f"/api/files/projects/{project}/scan"))
    paths = [f["path"] for f in found if f["suggested"]]
    assert len(paths) == 7
    assert sum(f["strings"] for f in add(api, project, *paths)) == sum(f["strings"] for f in found if f["suggested"])

    job = batch(api, project)
    assert job["status"] == "finished" and job["errors"] == 0 and job["done"] == job["total"]
    assert {p: p.read_bytes() for p in original} == original  # nothing is written until asked

    results = ok(post(api, project, "install"))
    assert len(results) == 7 and not any(r["error"] for r in results)
    assert "ترجمة" in (game / DIALOGUE).read_text(encoding="utf8")
    view = ok(api.get(f"/api/files/projects/{project}"))
    assert {f["state"] for f in view["files"]} == {"applied"} and len(view["installed"]) == 7

    assert not any(r["error"] for r in ok(post(api, project, "restore")))
    assert {p: p.read_bytes() for p in game.rglob("*") if p.is_file()} == original  # and no leftovers
    assert ok(api.get(f"/api/files/projects/{project}"))["installed"] == []


def test_installing_twice_starts_from_the_original(api, project, game):  # noqa: F811
    before = (game / DIALOGUE).read_bytes()
    [file] = add(api, project, DIALOGUE)
    batch(api, project)
    ok(post(api, project, "install"))
    row = rows(api, file["id"], q="gate is open")[0]
    assert row["source"].startswith("Kael, wake up")  # English still, though the file is Arabic now
    ok(api.patch(f"/api/files/strings/{row['id']}", json={"target": "انهض يا كايل"}))
    assert ok(api.get(f"/api/files/projects/{project}"))["files"][0]["state"] == "outdated"
    ok(post(api, project, "install"))
    assert "انهض يا كايل" in (game / DIALOGUE).read_text(encoding="utf8")
    ok(post(api, project, "restore"))
    assert (game / DIALOGUE).read_bytes() == before


def test_game_update_is_noticed_and_not_overwritten(api, project, game):  # noqa: F811
    [file] = add(api, project, DIALOGUE)
    batch(api, project)
    ok(post(api, project, "install"))
    updated = '{"lines": [{"text": "A new line"}, {"id": "gate_04", "text": "Who did you see?"}]}'
    (game / DIALOGUE).write_text(updated)
    assert ok(api.get(f"/api/files/projects/{project}"))["files"][0]["state"] == "changed"
    assert ok(post(api, project, "install"))[0]["error"]["code"] == "changed"
    assert ok(post(api, project, "restore"))[0]["error"]["code"] == "changed"
    assert (game / DIALOGUE).read_text() == updated
    view = ok(post(api, project, "accept", path=DIALOGUE))
    assert view["files"][0]["state"] == "none"
    assert [r["source"] for r in rows(api, file["id"], only="todo")] == ["A new line", "Who did you see?"]
    batch(api, project)
    assert ok(post(api, project, "install"))[0]["error"] is None
    ok(post(api, project, "restore"))
    assert (game / DIALOGUE).read_text() == updated


def test_original_put_back_by_the_launcher(api, project, game):  # noqa: F811
    before = (game / DIALOGUE).read_bytes()
    add(api, project, DIALOGUE)
    batch(api, project)
    ok(post(api, project, "install"))
    (game / DIALOGUE).write_bytes(before)
    view = ok(api.get(f"/api/files/projects/{project}"))
    assert view["installed"] == [] and view["files"][0]["state"] == "none"


def test_a_file_that_cannot_be_written_stays_intact(api, project, game, monkeypatch):  # noqa: F811
    add(api, project, DIALOGUE, "Localization/menu.csv")
    batch(api, project)
    before, write = (game / DIALOGUE).read_bytes(), Workspace.write

    def refuse(self, path, data):
        from taarib.files.text import FileError

        if path == DIALOGUE:
            raise FileError("access_denied")
        write(self, path, data)

    monkeypatch.setattr(Workspace, "write", refuse)
    results = {r["path"]: r["error"] for r in ok(post(api, project, "install"))}
    assert results[DIALOGUE]["code"] == "access_denied" and results["Localization/menu.csv"] is None
    assert (game / DIALOGUE).read_bytes() == before
    installed = ok(api.get(f"/api/files/projects/{project}"))["installed"]
    assert [p["path"] for p in installed] == ["Localization/menu.csv"]


def test_damaged_backup_is_never_restored(api, project, game):  # noqa: F811
    add(api, project, DIALOGUE)
    batch(api, project)
    ok(post(api, project, "install"))
    now = (game / DIALOGUE).read_bytes()
    view = ok(api.get(f"/api/files/projects/{project}"))
    from pathlib import Path

    (Path(view["backups"]) / DIALOGUE).write_text("damaged")
    assert ok(post(api, project, "restore"))[0]["error"]["code"] == "backup_missing"
    assert (game / DIALOGUE).read_bytes() == now


@pytest.mark.parametrize("path", ["../secret.json", "C:/Windows/win.ini", "Localization/../../x.json"])
def test_paths_outside_the_game_are_refused(api, project, path):  # noqa: F811
    reply = post(api, project, "files", paths=[path])
    assert reply.status_code == 409 and reply.json()["detail"]["code"] == "outside"


def test_a_whole_drive_is_refused(api):  # noqa: F811
    assert api.post("/api/files/folder", json={"path": "C:\\"}).json()["detail"]["code"] == "too_broad"


def test_project_with_installed_files_cannot_be_removed(api, project, game):  # noqa: F811
    [file] = add(api, project, DIALOGUE)
    batch(api, project)
    ok(post(api, project, "install"))
    assert api.delete(f"/api/files/projects/{project}").json()["detail"]["code"] == "restore_first"
    assert api.delete(f"/api/files/{file['id']}").json()["detail"]["code"] == "restore_first"
    ok(post(api, project, "restore"))
    ok(api.delete(f"/api/files/projects/{project}"))
    assert ok(api.get("/api/files/projects")) == []


# Editor


def test_editing_searching_and_excluding(api, fake, project):  # noqa: F811
    [file] = add(api, project, "Localization/menu.csv")
    row = rows(api, file["id"], q="gold")[0]
    assert row["tags"] == ["{0}", "{1}"] and row["key"] == "hud.gold"
    bad = api.patch(f"/api/files/strings/{row['id']}", json={"target": "وجدت {0}"})
    assert bad.json()["detail"]["code"] == "tags"
    ok(api.patch(f"/api/files/strings/{row['id']}", json={"target": "وجدت {0} يا {1}"}))
    quit_row = rows(api, file["id"], q="Quit")[0]
    ok(api.patch(f"/api/files/strings/{quit_row['id']}", json={"included": False}))
    batch(api, project)
    assert [r["target"] for r in rows(api, file["id"], only="edited")] == ["وجدت {0} يا {1}"]
    assert [r["source"] for r in rows(api, file["id"], only="excluded")] == ["Quit"]
    assert rows(api, file["id"], only="todo") == []
    ok(api.patch(f"/api/files/strings/{row['id']}", json={"target": ""}))
    assert rows(api, file["id"], only="todo")[0]["key"] == "hud.gold"


def test_a_correction_reaches_the_same_line_everywhere(api, project, game):  # noqa: F811
    (game / "Localization/more.json").write_text('{"a": "Quit", "b": "Continue"}')
    files = add(api, project, "Localization/menu.csv", "Localization/more.json")
    batch(api, project)
    row = rows(api, files[0]["id"], q="Quit")[0]
    ok(api.patch(f"/api/files/strings/{row['id']}", json={"target": "خروج"}))
    assert rows(api, files[1]["id"], q="Quit")[0]["target"] == "خروج"
    assert api.get("/api/memory", params={"q": "خروج"}).json()["total"] == 1  # live mode uses it too


def test_translating_one_string_again(api, fake, project):  # noqa: F811
    [file] = add(api, project, "Localization/menu.csv")
    batch(api, project)
    fake.reply = lambda line: "جديد"
    row = rows(api, file["id"], q="Quit")[0]
    ok(api.post(f"/api/files/strings/{row['id']}/translate"))
    assert rows(api, file["id"], q="Quit")[0]["target"] == "جديد"


def test_csv_columns_can_be_changed(api, project):  # noqa: F811
    [file] = add(api, project, "Localization/menu.csv")
    ok(api.put(f"/api/files/{file['id']}/columns", json={"source": 2, "target": 2}))
    assert rows(api, file["id"])[0]["source"] == "Nouvelle partie"


def test_existing_arabic_is_taken_over(api, project, game):  # noqa: F811
    (game / "a.csv").write_text("Key,English,Arabic\na,Start now,ابدأ\nb,Stop now,\n", encoding="utf8")
    [file] = add(api, project, "a.csv")
    assert (file["strings"], file["done"]) == (2, 1)


# Batches and cost


def test_batch_stops_when_the_engine_does(api, fake, project):  # noqa: F811
    add(api, project, DIALOGUE)
    fake.error = ProviderError("rate_limit", "slow down")
    job = batch(api, project)
    assert job["status"] == "failed" and job["problem"]["code"] == "rate_limit"
    fake.error = None
    assert batch(api, project)["status"] == "finished"


def test_broken_lines_do_not_stop_the_batch(api, fake, project):  # noqa: F811
    [file] = add(api, project, "Localization/menu.csv")
    fake.reply = lambda line: "نص بلا وسوم"
    job = batch(api, project)
    assert job["status"] == "finished" and job["errors"] == 2
    assert job["done"] == job["total"] - 2  # a failure is not a translation
    [view] = ok(api.get(f"/api/files/projects/{project}"))["files"]
    assert (view["done"], view["errors"]) == (job["done"], 2)
    assert rows(api, file["id"], only="error")[0]["error"]["code"] == "tags"


def test_estimate(api, fake, project, game):  # noqa: F811
    (game / "twice.json").write_text('{"a": "The same line", "b": "The same line", "c": "Another line"}')
    [file] = add(api, project, "twice.json")
    api.patch("/api/settings", json={"provider": "claude"})
    first = ok(post(api, project, "estimate"))
    assert (first["strings"], first["repeated"], first["to_translate"], first["cached"]) == (3, 1, 2, 0)
    assert first["words"] == 8 and first["input_tokens"] > 500
    low, high = first["cost_usd"]
    assert 0 < low < high < 0.1
    assert fake.requests == []  # nothing was sent to find out

    api.post("/api/translate", json={"lines": [{"text": "The same line"}]})
    second = ok(post(api, project, "estimate"))
    assert (second["cached"], second["to_translate"]) == (2, 1)
    assert api.get("/api/stats").json()["hits"] == 0  # looking is not using
    batch(api, project, file_ids=[file["id"]])
    assert ok(post(api, project, "estimate"))["strings"] == 0


def test_estimate_for_free_and_unpriced_engines(api, project):  # noqa: F811
    add(api, project, DIALOGUE)
    api.patch("/api/settings", json={"provider": "free"})
    free = ok(post(api, project, "estimate"))
    assert free["free"] and free["cost_usd"] == [0, 0] and free["characters"] > 100
    api.patch("/api/settings", json={"provider": "openai", "models": {"openai": "some-model"}})
    assert ok(post(api, project, "estimate"))["cost_usd"] is None
    api.patch("/api/settings", json={"prices": {"some-model": [1, 10]}})
    assert ok(post(api, project, "estimate"))["cost_usd"][0] > 0


def test_estimate_learns_from_a_finished_batch(api, fake, project):  # noqa: F811
    add(api, project, *[f"Localization/{n}" for n in ("dialogue.json", "menu.csv", "items.xml", "quests.po")])
    api.patch("/api/settings", json={"provider": "claude"})
    before = ok(post(api, project, "estimate"))
    assert not before["calibrated"]
    job = batch(api, project)
    assert job["tokens"] > 0 and job["cost_usd"] > 0
    add(api, project, "Config/tutorial.ini")
    after = ok(post(api, project, "estimate"))
    assert after["calibrated"] and after["cost_usd"][0] == after["cost_usd"][1]


def test_tokens_count_arabic_as_denser():
    assert tokens("مرحبا بك") > tokens("Hello yo")


# Arabic for old engines


def test_legacy_fix_joins_and_reverses():
    assert shaping.legacy("سلام") == "مﻼﺳ"  # a letter standing alone has its plain form
    assert shaping.legacy("خذ 100 ذهب").split() == ["ﺐﻫذ", "100", "ﺬﺧ"]
    assert shaping.legacy("Only English") == "Only English"


def test_legacy_fix_keeps_tags_whole_and_in_order():
    text = shaping.legacy("خذ <color=#fff><b>الآن</b></color> {0:N2}")
    assert text.startswith("{0:N2} <color=#fff><b>") and "</b></color>" in text


def test_legacy_fix_works_line_by_line():
    first, second = shaping.legacy("سلام\\nأهلا").split("\\n")
    assert first == shaping.legacy("سلام") and second == shaping.legacy("أهلا")
    wrapped = shaping.legacy("واحد اثنان ثلاثة أربعة", wrap=12).split("\n")
    assert wrapped == [shaping.legacy("واحد اثنان"), shaping.legacy("ثلاثة أربعة")]


def test_legacy_text_has_glyphs_in_the_bundled_fonts():
    from io import BytesIO

    from fontTools.ttLib import TTFont

    text = shaping.legacy("ءآأؤإئابةتثجحخدذرزسشصضطظعغفقكلمنهويى لا لأ لإ لآ بببب ييي ههه الله، نعم؟")
    for choice in fonts.BUNDLED:
        letters = TTFont(BytesIO(fonts.replacement(choice, "x.ttf"))).getBestCmap()
        assert [hex(ord(c)) for c in text if ord(c) not in letters] == [], choice


def test_legacy_fix_is_written_to_the_file_only(api, project, game):  # noqa: F811
    [file] = add(api, project, "Localization/menu.csv")
    batch(api, project)
    ok(api.patch(f"/api/files/projects/{project}", json={"legacy": True}))
    ok(post(api, project, "install"))
    assert "ﺔﻤﺟﺮﺗ" in (game / "Localization/menu.csv").read_text(encoding="utf8")
    assert rows(api, file["id"])[0]["target"].startswith("ترجمة")


# Fonts and sharing


def test_fonts_are_replaced_and_restored(api, project, game):  # noqa: F811
    font = game / "Fonts/GameFont-Regular.ttf"
    before = font.read_bytes()
    [found] = ok(api.get(f"/api/files/projects/{project}/fonts"))
    assert found["path"] == "Fonts/GameFont-Regular.ttf" and not found["arabic"]
    reply = api.post(f"/api/files/projects/{project}/fonts", json={"paths": [found["path"]], "font": "cairo"})
    assert ok(reply)[0]["error"] is None
    [found] = ok(api.get(f"/api/files/projects/{project}/fonts"))
    assert found["arabic"] and found["shapes"] and found["family"] == "Cairo" and found["state"] == "applied"
    ok(post(api, project, "restore", paths=[found["path"]]))
    assert font.read_bytes() == before


def test_a_font_without_arabic_is_refused(api, project, game):  # noqa: F811
    font = game / "Fonts/GameFont-Regular.ttf"
    body = {"paths": ["Fonts/GameFont-Regular.ttf"], "font": str(font)}
    [result] = ok(api.post(f"/api/files/projects/{project}/fonts", json=body))
    assert result["error"]["code"] == "font_no_arabic"
    body["paths"] = [DIALOGUE]
    assert ok(api.post(f"/api/files/projects/{project}/fonts", json=body))[0]["error"]["code"] == "bad_font"


def test_export(api, project, game, tmp_path):  # noqa: F811
    target = tmp_path / "patch.zip"
    assert post(api, project, "export", path=str(target)).json()["detail"]["code"] == "nothing_translated"
    add(api, project, DIALOGUE, "Subtitles/intro.srt")
    batch(api, project)
    api.post(
        f"/api/files/projects/{project}/fonts",
        json={"paths": ["Fonts/GameFont-Regular.ttf"], "font": "tajawal"},
    )
    assert ok(post(api, project, "export", path=str(target)))["files"] == 2
    with zipfile.ZipFile(target) as archive:
        assert sorted(archive.namelist()) == [
            "Font licences/Tajawal-OFL.txt",
            "Game files/Fonts/GameFont-Regular.ttf",
            f"Game files/{DIALOGUE}",
            "Game files/Subtitles/intro.srt",
            "README.txt",
        ]
        readme = archive.read("README.txt").decode("utf-8-sig")
        assert "Sample Game" in readme and DIALOGUE in readme and str(tmp_path) not in readme
        exported = archive.read(f"Game files/{DIALOGUE}")
    ok(post(api, project, "install"))
    assert exported == (game / DIALOGUE).read_bytes()
    assert post(api, project, "export", path="patch.exe").status_code == 409


def test_backup_of_an_older_version_is_kept(tmp_path):
    space = Workspace(tmp_path, tmp_path / "b")
    space.keep("a.txt", b"one")
    space.keep("a.txt", b"two")
    assert space.read_backup("a.txt") == b"two"
    assert (tmp_path / "b" / f"a.txt.{sha(b'one')[:8]}.old").read_bytes() == b"one"


def test_one_file_can_be_opened_directly(api, game):  # noqa: F811
    view = ok(api.post("/api/files/file", json={"path": str(game / DIALOGUE)}))
    assert view["files"][0]["path"] == "dialogue.json" and FileService

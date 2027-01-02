"""Projects end to end: scan, translate, edit, install into the game, restore, share."""

import asyncio
import json
import re
from pathlib import Path

from .. import quality, ui_terms
from ..protect import TagError, check, compile_patterns, protect, restore
from ..providers.base import ProviderError
from ..store import Store
from ..translator import Line, forget_parts, stays
from . import fonts, formats, scan, shaping
from .estimate import _answer, estimate, fresh_jobs
from .export import write_zip
from .pace import Pace
from .records import Records
from .text import FileError
from .unity import embedded, peek
from .unity import search as unity
from .unreal import fonts as pak_fonts
from .unreal import game as unreal
from .workspace import Workspace, sha

# Failures of one line. Any other means the rest would fail too, so the batch stops.
_LINE_ERRORS = ("tags", "foreign", "no_reply", "bad_output", "refusal", "truncated", "gibberish")
_SLICE = 90  # three requests at a time for AI engines
_LOCAL_SLICE = 300  # answers arrive one by one, and the next slice waits for the last of them
_SMALL_SLICE = 10  # engines that take one line at a time report progress more often


class FileService:
    """`run(game, lines, force=False)` translates with the engine in use, and `engine()` names it:
    (provider, model, effort). `hurry(letters)` prepares it for a batch of that size, and `relax()`
    ends that."""

    def __init__(self, store: Store, run, engine, hurry=None, relax=None):
        self._store = store
        self._run = run
        self._engine = engine
        self._hurry, self._relax = hurry, relax
        self._records = Records(store)
        self._task: asyncio.Task | None = None
        self._settled: set[int] = set()  # projects whose menu labels were looked at
        self._job: dict | None = None

    # Projects

    def projects(self) -> list[dict]:
        return [
            {**p, "exists": Path(p["folder"]).is_dir()} for p in self._records.projects()
        ]

    def open_folder(self, folder: str) -> dict:
        root = Path(folder).resolve()
        if not root.is_dir():
            raise FileError("folder_missing", folder)
        if root == Path(root.anchor):
            raise FileError("too_broad")
        project = self._records.project_at(str(root))
        project_id = project["id"] if project else self._records.add_project(root.name, str(root))
        return self.view(project_id)

    async def open_file(self, path: str) -> dict:
        full = Path(path).resolve()
        project = self.open_folder(str(full.parent))
        await self.add_files(project["id"], [full.name])
        return self.view(project["id"])

    def _project(self, project_id: int) -> dict:
        if not (project := self._records.project(project_id)):
            raise FileError("not_found")
        return project

    def _workspace(self, project: dict) -> Workspace:
        name = re.sub(r"[^\w\- ]", "", project["name"])[:40].strip() or "game"
        # The number alone finds the folder again after the project is renamed.
        base = self._store.folder / "backups"
        existing = next(iter(base.glob(f"{project['id']} *")), None) if base.is_dir() else None
        return Workspace(Path(project["folder"]), existing or base / f"{project['id']} {name}")

    def view(self, project_id: int) -> dict:
        project = self._project(project_id)
        space, patches = self._workspace(project), self._records.patches(project_id)
        exists = space.root.is_dir()
        files = []
        for file in self._records.files(project_id):
            if not exists:
                state = "missing"
            elif unreal.split(file["path"])[1]:
                state = self._packed_state(space, project_id, file, patches)
            else:
                state = self._state(space, project_id, file["path"], patches)
                if state == "applied" and patches[file["path"]]["revision"] != file["revision"]:
                    state = "outdated"
            files.append({**file, "state": state})
        installed = [
            {"path": p["path"], "kind": p["kind"], "detail": p["detail"] if p["kind"] in ("text", "font") else "",
             "state": self._state(space, project_id, p["path"], patches) if exists else "missing"}
            for p in patches.values()
        ]  # fmt: skip
        return {
            **{k: v for k, v in project.items() if k != "aes_key"},
            "has_key": bool(project["aes_key"]),
            "exists": exists,
            "files": files,
            "installed": [p for p in installed if p["state"] != "none"],
            "pak_fonts": _pak_fonts(patches),
            "backups": str(space.backups),
        }

    def _state(self, space: Workspace, project_id: int, path: str, patches: dict) -> str:
        """none, applied, changed (by an update or another program) or missing"""
        patch = patches.get(path)
        try:
            now = sha(space.read(path))
        except FileError as error:
            if patch and not patch["original_sha"] and error.code == "file_missing":
                # A file the game never had was deleted by hand, which is the same as restoring.
                self._records.delete_patch(project_id, path)
                return "none"
            return "missing"
        if not patch:
            return "none"
        if now == patch["applied_sha"]:
            return "applied"
        if now == patch["original_sha"]:  # put back by the game's launcher
            self._records.delete_patch(project_id, path)
            return "none"
        return "changed"

    def _packed_state(self, space: Workspace, project_id: int, file: dict, patches: dict) -> str:
        """The same for a file inside an archive. The archive itself is never changed."""
        archive, _ = unreal.split(file["path"])
        if not space.live(archive).is_file():
            return "missing"
        patch = patches.get(target := unreal.patch_for(archive))
        revision = _held(patch).get(file["path"])
        complete = patch and "fonts" in json.loads(patch["detail"])  # patches of older versions are not
        if revision is None or self._state(space, project_id, target, patches) != "applied":
            return "none"
        whole = all(
            self._state(space, project_id, path, patches) == "applied"
            for path in unreal.added(target, space.live(archive))
        )
        return "applied" if whole and complete and revision == file["revision"] else "outdated"

    async def settle_labels(self, project_id: int) -> None:
        """Menu labels from before Dhad knew them get the usual Arabic, and compass directions the original
        back, once after each start. Those that someone changed by hand stay."""
        if project_id in self._settled or (self._task and not self._task.done()):
            return
        self._settled.add(project_id)
        game = self._store.game(self._project(project_id)["game_id"])
        pattern, glossary = compile_patterns(game["tag_patterns"]), self._store.glossary(game["id"])
        for row in self._records.short_answers(project_id):
            if quality.compass(row["source"]) and stays(row["source"], row["source"], glossary):
                self._records.set_string(row, "", "excluded", None)
                continue
            text = protect(row["source"], pattern)
            label = None if row["speaker"] else ui_terms.label(text.text, text.tokens, glossary)
            if label is not None and restore(label, text) != row["target"]:
                try:
                    [result] = await self._run(game, [_line(row)])
                except ProviderError:  # no engine is set up yet
                    self._settled.discard(project_id)
                    return
                if result["text"] != row["target"] and not result["error"]:
                    self._records.set_string(row, result["text"], "translated", result["id"])

    def update_project(self, project_id: int, changes: dict) -> dict:
        old = self._project(project_id)
        new = {**old, **changes}
        new["aes_key"] = unreal.check_key(new["aes_key"])
        if not self._store.game(new["game_id"]):
            raise FileError("not_found")
        self._records.update_project(new)
        if (old["legacy"], old["wrap"]) != (new["legacy"], new["wrap"]):
            self._records.touch_files(project_id)  # what is installed no longer matches
        return self.view(project_id)

    def start_over(self, project_id: int) -> dict:
        """Back to 0%. What is installed in the game stays until it is restored or updated."""
        self._project(project_id)
        if self._task and not self._task.done():
            raise FileError("busy")
        self._job = None
        self._records.forget_translations(project_id)
        forget_parts()
        return self.view(project_id)

    def delete_project(self, project_id: int, forget: bool = False) -> None:
        """forget: also delete its saved translations, which otherwise wait for the game to come back."""
        if self.view(project_id)["installed"]:
            raise FileError("restore_first")
        self._stop_if(project_id)
        if forget:
            self._records.forget_translations(project_id)
            forget_parts()
        self._workspace(self._project(project_id)).forget()
        self._records.delete_project(project_id)

    # Files

    async def scan(self, project_id: int) -> dict:
        project = self._project(project_id)
        if not Path(project["folder"]).is_dir():
            raise FileError("folder_missing", project["folder"])
        known = {f["path"] for f in self._records.files(project_id)}
        return await asyncio.to_thread(scan.scan, Path(project["folder"]), known, project["aes_key"])

    def _original(self, space: Workspace, project_id: int, path: str) -> bytes:
        """The file as the game shipped it, also while a translated one is installed."""
        archive, inner = unreal.split(path)
        if inner:
            return unreal.read(space.live(archive), inner, self._project(project_id)["aes_key"])
        patch = self._records.patches(project_id).get(path)
        return space.read_backup(path) if patch else space.read(path)

    async def add_files(self, project_id: int, paths: list[str]) -> dict:
        project = self._project(project_id)
        space = self._workspace(project)
        for path in paths:
            archive, inner = unreal.split(path)
            path = space.live(archive).relative_to(space.root.resolve()).as_posix()
            if inner:
                path += unreal.SEPARATOR + inner
            await self._load(space, project_id, path)
        return self.view(project_id)

    async def _load(self, space, project_id: int, path: str, options: dict | None = None) -> None:
        data = self._original(space, project_id, path)
        _, encoding, options, entries = await asyncio.to_thread(scan.read, data, unreal.split(path)[1] or path, options)
        self._records.save_file(project_id, path, options, encoding, sha(data), entries)

    def _file(self, file_id: int) -> tuple[dict, dict, Workspace]:
        if not (file := self._records.file(file_id)):
            raise FileError("not_found")
        project = self._project(file["project_id"])
        return file, project, self._workspace(project)

    async def refresh(self, file_id: int) -> dict:
        """Reads the file again if the game's copy changed since."""
        file, project, space = self._file(file_id)
        data = self._original(space, project["id"], file["path"])
        if sha(data) != file["sha"]:
            await self._load(space, project["id"], file["path"], file["options"])
        return self._records.file(file_id)

    async def set_columns(self, file_id: int, source: int, target: int) -> None:
        file, project, space = self._file(file_id)
        options = file["options"]
        if options["format"] != "csv" or max(source, target) >= len(options["columns"]):
            raise FileError("not_found")
        options = {**options, "source": source, "target": target}
        await self._load(space, project["id"], file["path"], options)

    async def accept_update(self, project_id: int, path: str) -> dict:
        """The game was updated: its new file becomes the original. The old one stays in backups."""
        project = self._project(project_id)
        space = self._workspace(project)
        space.read(path)
        self._records.delete_patch(project_id, path)
        for file in self._records.files(project_id):
            if file["path"] == path:
                await self._load(space, project_id, path, file["options"])
        return self.view(project_id)

    def delete_file(self, file_id: int) -> dict:
        file, project, _ = self._file(file_id)
        patches = self._records.patches(project["id"])
        if file["path"] in patches or any(file["path"] in _held(p) for p in patches.values()):
            raise FileError("restore_first")
        self._records.delete_file(file_id)
        return self.view(project["id"])

    # Strings

    def _pattern(self, project: dict):
        return compile_patterns(self._store.game(project["game_id"])["tag_patterns"])

    def strings(self, file_id: int, only: str, query: str, limit: int, offset: int) -> dict:
        _, project, _ = self._file(file_id)
        page = self._records.strings(file_id, only, query, limit, offset)
        pattern = self._pattern(project)
        for row in page["rows"]:
            row["tags"] = [m[0] for m in pattern.finditer(row["source"])]
            row["error"] = json.loads(row["error"]) if row["error"] else None
        return page

    def _string(self, string_id: int) -> tuple[dict, dict]:
        if not (row := self._records.string(string_id)):
            raise FileError("not_found")
        return row, self._file(row["file_id"])[1]

    def edit(self, string_id: int, target: str) -> None:
        row, project = self._string(string_id)
        target = target.strip()
        if not target:
            self._records.set_string(row, "", "new", None)
            return
        try:
            check(row["source"], target, self._pattern(project))
        except TagError as error:
            raise FileError("tags", str(error))
        if row["memory_id"] and not self._store.edit_translation(row["memory_id"], target):
            row["memory_id"] = None  # deleted from the saved translations meanwhile
        self._records.set_string(row, target, "edited", row["memory_id"])
        self._records.spread(row, project["id"], target)

    def include(self, string_id: int, included: bool) -> None:
        row, _ = self._string(string_id)
        status = ("translated" if row["target"] else "new") if included else "excluded"
        self._records.set_string(row, row["target"], status, row["memory_id"])

    async def translate_one(self, string_id: int) -> None:
        """A fresh attempt, whatever is saved."""
        row, project = self._string(string_id)
        game = self._store.game(project["game_id"])
        [result] = await self._run(game, [_line(row)], force=True)
        if result["error"]:
            raise ProviderError(result["error"]["code"], result["error"]["message"])
        if result["status"] == "skipped":
            self._records.set_string(row, "", "excluded", None)
        else:
            self._records.set_string(row, result["text"], "translated", result["id"])

    # Batches

    def _chosen(self, project_id: int, file_ids: list[int] | None) -> list[int]:
        own = [f["id"] for f in self._records.files(project_id)]
        return [f for f in own if file_ids is None or f in file_ids]

    def estimate(self, project_id: int, file_ids: list[int] | None) -> dict:
        game = self._store.game(self._project(project_id)["game_id"])
        rows = self._records.waiting(self._chosen(project_id, file_ids))
        return estimate(self._store, *self._engine(), game, [_line(r) for r in rows])

    def start(self, project_id: int, file_ids: list[int] | None) -> dict:
        if self._task and not self._task.done():
            raise FileError("busy")
        project = self._project(project_id)
        rows = self._records.waiting(self._chosen(project_id, file_ids))
        self._job = {
            "project_id": project_id, "status": "running", "total": len(rows), "done": 0,
            "errors": 0, "seconds_left": None, "problem": None, "tokens": 0, "cost_usd": 0.0,
        }  # fmt: skip
        self._task = asyncio.create_task(self._work(self._job, project, rows))
        return self.job()

    def job(self) -> dict | None:
        return self._job

    def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()

    def _stop_if(self, project_id: int) -> None:
        if self._job and self._job["project_id"] == project_id:
            self.stop()
            self._job = None

    async def _work(self, job: dict, project: dict, rows: list[dict]) -> None:
        name, model, effort = self._engine()
        size = {"free": _SMALL_SLICE, "offline": _SMALL_SLICE, "ollama": _LOCAL_SLICE}.get(name, _SLICE)
        before = self._store.last_usage()
        answered = 0.0
        game = self._store.game(project["game_id"])
        # Repeated and saved lines take no time, so only the first of each new one counts.
        letters = {
            job.slots[0]: len(job.line.text)
            for job in fresh_jobs(self._store, name, model, game, [_line(r) for r in rows])
        }
        pace = Pace(sum(letters.values()))
        try:
            if self._hurry:
                await self._hurry(sum(letters.values()))
                pace = Pace(sum(letters.values()))
            for at in range(0, len(rows), size):
                part = rows[at : at + size]
                game = self._store.game(project["game_id"])

                def keep(ready: dict[int, dict], part=part, at=at) -> None:
                    """Saves lines the moment they are answered, so that stopping loses none."""
                    nonlocal answered
                    # Lines that failed only because the engine stopped answering stay "new".
                    kept = {
                        n: r for n, r in ready.items() if not r["error"] or r["error"]["code"] in _LINE_ERRORS
                    }
                    self._records.set_results([part[n] for n in kept], list(kept.values()))
                    failed = sum(r["error"] is not None for r in kept.values())
                    job["done"] += len(kept) - failed  # translated, so a failure never counts as done
                    job["errors"] += failed
                    for n, result in kept.items():
                        if at + n in letters:
                            pace.add(letters[at + n])
                            if result["status"] == "translated":
                                answered += _answer(part[n]["source"])
                    job["seconds_left"] = pace.seconds_left()

                results = await self._run(game, [_line(r) for r in part], on_result=keep)
                fatal = next(
                    (r["error"] for r in results if r["error"] and r["error"]["code"] not in _LINE_ERRORS),
                    None,
                )
                if fatal:
                    job.update(status="failed", problem=fatal)
                    break
            else:
                job["status"] = "finished"
        except asyncio.CancelledError:
            job["status"] = "stopped"
        except ProviderError as error:
            job.update(status="failed", problem={"code": error.code, "message": str(error)})
        except Exception as error:  # the interface must not wait for a batch that is gone
            job.update(status="failed", problem={"code": "unknown", "message": str(error)})
        finally:
            if self._relax:
                self._relax()
        usage = self._store.usage_since(before)
        job["tokens"] = usage["input_tokens"] + usage["output_tokens"]
        job["cost_usd"] = usage["cost_usd"]
        if name not in ("free", "offline") and answered > 200 and job["status"] == "finished":
            ratio = round(usage["output_tokens"] / answered, 2)
            self._store.save_settings({"calibration": {f"{model}|{effort}": ratio}})

    # Installing and restoring

    async def _translated(self, project: dict, space: Workspace) -> tuple[dict, list[dict]]:
        """Every file with translations, rendered: {path: (bytes, file)}, and what failed."""
        ready, failed = {}, []
        pattern = self._pattern(project)
        for file in self._records.files(project["id"]):
            try:
                file = {**file, **await self.refresh(file["id"])}
                arabic = self._records.translations(file["id"])
                if not arabic:
                    continue
                original = self._original(space, project["id"], file["path"])
                args = (original, file, arabic, project, pattern)
                ready[file["path"]] = (await asyncio.to_thread(_render, *args), file)
            except FileError as error:
                failed.append(_failure(file["path"], error))
        return ready, failed

    async def install(self, project_id: int) -> list[dict]:
        """One result per file. A file that fails leaves the others, and itself, intact."""
        project = self._project(project_id)
        space = self._workspace(project)
        ready, results = await self._translated(project, space)
        if not ready and not results:
            raise FileError("nothing_translated")
        loose, packed = _sorted_out(ready)
        for target, held in packed.items():
            try:
                extra = await self._pak_fonts(space, project, target)
                self._put_pak(space, project, target, held, {r["path"] for r in results}, *extra)
                results += [{"path": path, "error": None} for path in held]
            except FileError as error:
                results += [_failure(path, error) for path in held]
        for path, (data, file) in loose.items():
            try:
                self._put(space, project_id, path, data, "text", revision=file["revision"])
                results.append({"path": path, "error": None})
            except FileError as error:
                results.append(_failure(path, error))
        return results

    def _put(self, space, project_id, path, data, kind, detail="", revision=0) -> None:
        patches = self._records.patches(project_id)
        state = self._state(space, project_id, path, patches)
        if state in ("changed", "missing"):
            raise FileError("changed" if state == "changed" else "file_missing", path)
        if state == "none":
            original = space.read(path)
            space.keep(path, original)
            original_sha = sha(original)
        else:
            original_sha = patches[path]["original_sha"]
            if original_sha and sha(space.read_backup(path)) != original_sha:
                raise FileError("backup_missing", path)
        patch = {
            "project_id": project_id, "path": path, "kind": kind, "detail": detail,
            "original_sha": original_sha, "applied_sha": sha(data), "revision": revision,
        }  # fmt: skip
        # Recorded first: if the app dies in between, the file still equals its original, which
        # reads as "not installed". The other way round it would look like a foreign change.
        self._records.save_patch(patch)
        try:
            space.write(path, data)
        except FileError:
            if state == "none":
                self._records.delete_patch(project_id, path)
            else:
                self._records.save_patch(patches[path])
            raise

    async def _pak_fonts(self, space: Workspace, project: dict, target: str) -> tuple[dict[str, bytes], list[str]]:
        folder = space.live(target).parent.parent
        args = (folder, project["aes_key"], bool(project["legacy"]))
        return await asyncio.to_thread(pak_fonts.arabic, *args)

    def _put_pak(
        self, space: Workspace, project: dict, target: str, held: dict, failed: set[str],
        letters: dict[str, bytes], without: list[str],
    ) -> None:  # fmt: skip
        """Adds an archive of Dhad's own beside the game's, which stay as they are. `letters` are fonts
        that got Arabic letters, and `without` the ones that could not."""
        project_id = project["id"]
        archive = space.live(unreal.split(next(iter(held)))[0])
        beside = unreal.added(target, archive)
        for path in (target, *beside):
            if self._state(space, project_id, path, self._records.patches(project_id)) == "changed":
                raise FileError("pak_changed", path)
        patch = self._records.patches(project_id).get(target)  # gone if the file is
        revisions = {path: file["revision"] for path, (_, file) in held.items()}
        contents = {unreal.split(path)[1]: data for path, (data, _) in held.items()}
        for path in failed & _held(patch).keys():  # keep what is installed of it
            inner = unreal.split(path)[1]
            contents[inner] = unreal.read(space.live(target), inner, "")
            revisions[path] = _held(patch)[path]
        data = unreal.pack(archive, project["aes_key"], {**letters, **contents})
        folder = json.loads(patch["detail"])["folder"] if patch else not space.live(target).parent.exists()
        for path, content in beside.items():
            self._add(space, project_id, path, content, {"files": {}, "folder": folder})
        self._add(space, project_id, target, data, {
            "files": revisions, "folder": folder, "fonts": {"added": sorted(letters), "failed": sorted(without)},
        })  # fmt: skip

    def _add(self, space: Workspace, project_id: int, target: str, data: bytes, about: dict) -> None:
        """Writes a file that the game itself does not have."""
        detail = json.dumps(about)
        if target in self._records.patches(project_id) or space.live(target).exists():
            self._put(space, project_id, target, data, "pak", detail)  # backs up a friend's copy
            return
        self._records.save_patch(
            {"project_id": project_id, "path": target, "kind": "pak", "detail": detail,
             "original_sha": "", "applied_sha": sha(data), "revision": 0}
        )  # fmt: skip
        try:
            space.create(target, data)
        except FileError:
            self._records.delete_patch(project_id, target)
            raise

    async def restore(self, project_id: int, paths: list[str] | None, force: bool) -> list[dict]:
        """`force` also overwrites files that something else changed since."""
        space, patches = self._workspace(self._project(project_id)), self._records.patches(project_id)
        results = []
        if paths is not None:  # single fonts inside a file of Unity
            paths = list(paths)
            for file, keys in _by_file([p for p in paths if unity.split(p)[1]]).items():
                inside = await asyncio.to_thread(unity.look, space.live(file))
                keys += [key for font in inside if font.key in keys for key in font.linked]
                keys += [key for font in inside if font.key in keys for key in font.linked]  # others of that font
                left = {k: v for k, v in _fonts_in(patches.get(file)).items() if k not in keys}
                if not left:
                    paths.append(file)
                    continue
                try:
                    await self._put_unity(space, project_id, file, left)
                    results += [{"path": p, "error": None} for p in paths if unity.split(p)[0] == file]
                except FileError as error:
                    results.append(_failure(file, error))
        for path, patch in patches.items():
            if paths is not None and path not in paths:
                continue
            try:
                state = self._state(space, project_id, path, patches)
                if state == "changed" and not force:
                    raise FileError("changed", path)
                if not patch["original_sha"]:
                    space.remove(path, json.loads(patch["detail"])["folder"])
                    self._records.delete_patch(project_id, path)
                    results.append({"path": path, "error": None})
                    continue
                original = space.read_backup(path)
                if sha(original) != patch["original_sha"]:
                    raise FileError("backup_missing", path)
                if state != "none":
                    space.write(path, original)
                    if sha(space.read(path)) != patch["original_sha"]:
                        raise FileError("write_failed", path)
                self._records.delete_patch(project_id, path)
                results.append({"path": path, "error": None})
            except FileError as error:
                results.append(_failure(path, error))
        return results

    # Fonts

    async def fonts(self, project_id: int) -> list[dict]:
        project = self._project(project_id)
        space, patches = self._workspace(project), self._records.patches(project_id)
        found = []
        for path in await asyncio.to_thread(fonts.find, space.root):
            row = {"path": path, "name": "", "kind": "file", "family": "", "arabic": False, "shapes": False,
                   "linked": [], "error": None}  # fmt: skip
            row["state"] = self._state(space, project_id, path, patches)
            try:
                row |= await asyncio.to_thread(lambda p=path: fonts.describe(space.read(p)))
            except FileError as error:
                row["error"] = {"code": error.code, "message": str(error)}
            row["suggested"] = not row["arabic"] and not row["error"]
            found.append(row)
        for file, inside in (await asyncio.to_thread(unity.find, space.root)).items():
            state = self._state(space, project_id, file, patches) if file in patches else "none"
            replaced = _fonts_in(patches.get(file))
            for font in sorted(inside, key=lambda f: (not (f.suggested or f.key in replaced), f.name.lower())):
                found.append({
                    "path": f"{file}{unity.SEPARATOR}{font.key}", "name": font.name, "kind": font.kind,
                    "family": font.family, "arabic": font.arabic, "shapes": font.shapes,
                    "linked": [f"{file}{unity.SEPARATOR}{key}" for key in font.linked],
                    "suggested": font.suggested and not font.problem,
                    "error": {"code": font.problem, "message": ""} if font.problem else None,
                    "state": state if state != "applied" or font.key in replaced else "none",
                })  # fmt: skip
        return found

    async def replace_fonts(self, project_id: int, paths: list[str], choice: str) -> list[dict]:
        space, results = self._workspace(self._project(project_id)), []
        detail = choice if choice in fonts.BUNDLED else Path(choice).name
        for path in [p for p in paths if not unity.split(p)[1]]:
            try:
                if not path.lower().endswith(fonts.SUFFIXES):
                    raise FileError("bad_font", path)
                data = fonts.replacement(choice, path)
                self._put(space, project_id, path, data, "font", detail)
                results.append({"path": path, "error": None})
            except FileError as error:
                results.append(_failure(path, error))
        for file, keys in _by_file(paths).items():
            try:
                if choice not in fonts.BUNDLED:  # kept, for when other fonts of this file change later
                    choice = space.keep_font(fonts.replacement(choice, ""))
                old = _fonts_in(self._records.patches(project_id).get(file))
                await self._put_unity(space, project_id, file, {**old, **dict.fromkeys(keys, choice)})
                results += [{"path": f"{file}{unity.SEPARATOR}{key}", "error": None} for key in keys]
            except FileError as error:
                results.append(_failure(file, error))
        return results

    async def _put_unity(self, space: Workspace, project_id: int, file: str, chosen: dict[str, str]) -> None:
        """Writes a file of Unity with the fonts `chosen` names, always starting from the original."""
        patches = self._records.patches(project_id)
        state = self._state(space, project_id, file, patches) if file in patches else "none"
        if state == "changed":
            raise FileError("font_changed", file)
        original = space.read(file) if state == "none" else space.read_backup(file)
        if state != "none" and sha(original) != patches[file]["original_sha"]:
            raise FileError("backup_missing", file)
        path = space.live(file)

        def build() -> bytes:
            inside = {font.key: font for font in embedded.read(original, peek.version(path))}
            for _ in range(2):  # fonts that only work when changed together
                for key, choice in list(chosen.items()):
                    for other in inside[key].linked if key in inside else ():
                        chosen.setdefault(other, choice)
            names = {key: inside[key].name if key in inside else "" for key in chosen}
            new = {key: space.font(choice, names[key]) for key, choice in chosen.items()}
            return embedded.patch(path, original, new)

        data = await asyncio.to_thread(build)
        self._put(space, project_id, file, data, "unity", json.dumps(chosen))

    # Sharing

    async def export(self, project_id: int, target: str) -> dict:
        project = self._project(project_id)
        space = self._workspace(project)
        goal = Path(target)
        if goal.suffix.lower() != ".zip" or not goal.is_absolute():
            raise FileError("write_failed", target)
        ready, failed = await self._translated(project, space)
        if failed:
            raise FileError(failed[0]["error"]["code"], failed[0]["path"])
        replaced = {
            p["path"]: (p["detail"], space.read(p["path"]))
            for p in self.view(project_id)["installed"]
            if p["kind"] == "font" and p["state"] == "applied"
        }
        for file, patch in self._records.patches(project_id).items():
            if patch["kind"] == "unity" and self._state(space, project_id, file, {file: patch}) == "applied":
                replaced[file] = (" ".join(set(_fonts_in(patch).values())), space.read(file))
        if not ready and not replaced:
            raise FileError("nothing_translated")
        files = self._records.files(project_id)
        done, total = sum(f["done"] for f in files), sum(f["strings"] for f in files)
        loose, packed = _sorted_out(ready)
        texts = {path: data for path, (data, _) in loose.items()}
        added, left_out = {}, 0
        for path, held in packed.items():
            # The game's own fonts are not ours to pass on, not even with more letters.
            left_out += len((await self._pak_fonts(space, project, path))[0])
            archive = space.live(unreal.split(next(iter(held)))[0])
            contents = {unreal.split(p)[1]: data for p, (data, _) in held.items()}
            added[path] = await asyncio.to_thread(unreal.pack, archive, project["aes_key"], contents)
            added |= unreal.added(path, archive)
        await asyncio.to_thread(write_zip, goal, project["name"], texts, replaced, done, total, added)
        return {"path": str(goal), "files": len(ready), "fonts": len(replaced), "left_out": left_out}


def _line(row: dict) -> Line:
    return Line(row["source"], row["speaker"], row["context"], row["key"])


def _held(patch: dict | None) -> dict[str, int]:
    """What an added archive holds: {path: revision of its translation}"""
    return json.loads(patch["detail"])["files"] if patch and patch["kind"] == "pak" else {}


def _pak_fonts(patches: dict[str, dict]) -> dict[str, list[str]]:
    """Names of the fonts in Unreal archives that got Arabic letters, and of those that could not."""
    found = {"added": [], "failed": []}
    for patch in patches.values():
        if patch["kind"] == "pak":
            for kind, paths in json.loads(patch["detail"]).get("fonts", {}).items():
                found[kind] += [Path(path).stem for path in paths]
    return found


def _fonts_in(patch: dict | None) -> dict[str, str]:
    """The replaced fonts inside a file of Unity: {key: bundled id, or the name of a kept font}"""
    return json.loads(patch["detail"]) if patch and patch["kind"] == "unity" else {}


def _by_file(paths: list[str]) -> dict[str, list[str]]:
    """{file: keys} of the fonts that lie inside other files."""
    found = {}
    for path in paths:
        file, key = unity.split(path)
        if key:
            found.setdefault(file, []).append(key)
    return found


def _sorted_out(ready: dict) -> tuple[dict, dict[str, dict]]:
    """Ordinary files, and those for each archive to add."""
    loose, packed = {}, {}
    for path, item in ready.items():
        archive, inner = unreal.split(path)
        if inner:
            packed.setdefault(unreal.patch_for(archive), {})[path] = item
        else:
            loose[path] = item
    return loose, packed


def _failure(path: str, error: FileError) -> dict:
    return {"path": path, "error": {"code": error.code, "message": str(error)}}


def _render(original: bytes, file: dict, arabic: dict[str, str], project: dict, pattern) -> bytes:
    text, encoding = scan.open_text(original, unreal.split(file["path"])[1] or file["path"])
    if project["legacy"]:
        arabic = {k: shaping.legacy(v, pattern, project["wrap"]) for k, v in arabic.items()}
    try:
        return scan.close_text(formats.render(text, file["options"], arabic), encoding)
    except formats.ParseError as error:
        raise FileError("parse", str(error))

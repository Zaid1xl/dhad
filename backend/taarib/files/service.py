"""Projects end to end: scan, translate, edit, install into the game, restore, share."""

import asyncio
import json
import re
import time
from pathlib import Path

from ..protect import TagError, check, compile_patterns
from ..providers.base import ProviderError
from ..store import Store
from ..translator import Line
from . import fonts, formats, scan, shaping
from .estimate import _answer, estimate
from .export import write_zip
from .records import Records
from .text import FileError, decode, encode
from .workspace import Workspace, sha

# Failures of one line. Any other means the rest would fail too, so the batch stops.
_LINE_ERRORS = ("tags", "foreign", "no_reply", "bad_output", "refusal", "truncated")
_SLICE = 90  # three requests at a time for AI engines
_SMALL_SLICE = 10  # engines that take one line at a time report progress more often


class FileService:
    """`run(game, lines, force=False)` translates with the engine in use, and `engine()` names it:
    (provider, model, effort)."""

    def __init__(self, store: Store, run, engine):
        self._store = store
        self._run = run
        self._engine = engine
        self._records = Records(store)
        self._task: asyncio.Task | None = None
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
            state = self._state(space, project_id, file["path"], patches) if exists else "missing"
            if state == "applied" and patches[file["path"]]["revision"] != file["revision"]:
                state = "outdated"
            files.append({**file, "state": state})
        installed = [
            {"path": p["path"], "kind": p["kind"], "detail": p["detail"],
             "state": self._state(space, project_id, p["path"], patches) if exists else "missing"}
            for p in patches.values()
        ]  # fmt: skip
        return {
            **project,
            "exists": exists,
            "files": files,
            "installed": [p for p in installed if p["state"] != "none"],
            "backups": str(space.backups),
        }

    def _state(self, space: Workspace, project_id: int, path: str, patches: dict) -> str:
        """none, applied, changed (by an update or another program) or missing"""
        patch = patches.get(path)
        try:
            now = sha(space.read(path))
        except FileError:
            return "missing"
        if not patch:
            return "none"
        if now == patch["applied_sha"]:
            return "applied"
        if now == patch["original_sha"]:  # put back by the game's launcher
            self._records.delete_patch(project_id, path)
            return "none"
        return "changed"

    def update_project(self, project_id: int, changes: dict) -> dict:
        old = self._project(project_id)
        new = {**old, **changes}
        if not self._store.game(new["game_id"]):
            raise FileError("not_found")
        self._records.update_project(new)
        if (old["legacy"], old["wrap"]) != (new["legacy"], new["wrap"]):
            self._records.touch_files(project_id)  # what is installed no longer matches
        return self.view(project_id)

    def delete_project(self, project_id: int) -> None:
        if self.view(project_id)["installed"]:
            raise FileError("restore_first")
        self._stop_if(project_id)
        self._workspace(self._project(project_id)).forget()
        self._records.delete_project(project_id)

    # Files

    async def scan(self, project_id: int) -> list[dict]:
        project = self._project(project_id)
        if not Path(project["folder"]).is_dir():
            raise FileError("folder_missing", project["folder"])
        known = {f["path"] for f in self._records.files(project_id)}
        return await asyncio.to_thread(scan.scan, Path(project["folder"]), known)

    def _original(self, space: Workspace, project_id: int, path: str) -> bytes:
        """The file as the game shipped it, also while a translated one is installed."""
        patch = self._records.patches(project_id).get(path)
        return space.read_backup(path) if patch else space.read(path)

    async def add_files(self, project_id: int, paths: list[str]) -> dict:
        project = self._project(project_id)
        space = self._workspace(project)
        for path in paths:
            path = space.live(path).relative_to(space.root.resolve()).as_posix()
            await self._load(space, project_id, path)
        return self.view(project_id)

    async def _load(self, space, project_id: int, path: str, options: dict | None = None) -> None:
        data = self._original(space, project_id, path)
        _, encoding, options, entries = await asyncio.to_thread(scan.read, data, path, options)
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
        if file["path"] in self._records.patches(project["id"]):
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
        if result["status"] != "skipped":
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
        size = _SMALL_SLICE if name in ("free", "offline") else _SLICE
        started, before = time.monotonic(), self._store.last_usage()
        answered = 0.0
        try:
            for at in range(0, len(rows), size):
                part = rows[at : at + size]
                game = self._store.game(project["game_id"])
                results = await self._run(game, [_line(r) for r in part])
                fatal = next(
                    (r["error"] for r in results if r["error"] and r["error"]["code"] not in _LINE_ERRORS),
                    None,
                )
                # Lines that failed only because the engine stopped answering stay "new".
                kept = [
                    (row, r) for row, r in zip(part, results)
                    if not r["error"] or r["error"]["code"] in _LINE_ERRORS
                ]  # fmt: skip
                self._records.set_results([k[0] for k in kept], [k[1] for k in kept])
                # Repeated lines were answered once.
                fresh = {(row["source"], row["speaker"]) for row, r in kept if r["status"] == "translated"}
                answered += sum(_answer(source) for source, _ in fresh)
                failed = sum(r["error"] is not None for _, r in kept)
                job["done"] += len(kept) - failed  # translated, so a failure never counts as done
                job["errors"] += failed
                seen = job["done"] + job["errors"]
                spent = time.monotonic() - started
                job["seconds_left"] = round(spent / max(seen, 1) * (job["total"] - seen))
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
        for path, (data, file) in ready.items():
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
            if sha(space.read_backup(path)) != original_sha:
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

    def restore(self, project_id: int, paths: list[str] | None, force: bool) -> list[dict]:
        """`force` also overwrites files that something else changed since."""
        space, patches = self._workspace(self._project(project_id)), self._records.patches(project_id)
        results = []
        for path, patch in patches.items():
            if paths is not None and path not in paths:
                continue
            try:
                state = self._state(space, project_id, path, patches)
                if state == "changed" and not force:
                    raise FileError("changed", path)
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
            row = {"path": path, "family": "", "arabic": False, "shapes": False, "error": None}
            row["state"] = self._state(space, project_id, path, patches)
            row["detail"] = patches[path]["detail"] if row["state"] == "applied" else ""
            try:
                row |= await asyncio.to_thread(lambda p=path: fonts.describe(space.read(p)))
            except FileError as error:
                row["error"] = {"code": error.code, "message": str(error)}
            found.append(row)
        return found

    def replace_fonts(self, project_id: int, paths: list[str], choice: str) -> list[dict]:
        space, results = self._workspace(self._project(project_id)), []
        detail = choice if choice in fonts.BUNDLED else Path(choice).name
        for path in paths:
            try:
                if not path.lower().endswith(fonts.SUFFIXES):
                    raise FileError("bad_font", path)
                data = fonts.replacement(choice, path)
                self._put(space, project_id, path, data, "font", detail)
                results.append({"path": path, "error": None})
            except FileError as error:
                results.append(_failure(path, error))
        return results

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
        if not ready and not replaced:
            raise FileError("nothing_translated")
        files = self._records.files(project_id)
        done, total = sum(f["done"] for f in files), sum(f["strings"] for f in files)
        texts = {path: data for path, (data, _) in ready.items()}
        await asyncio.to_thread(write_zip, goal, project["name"], texts, replaced, done, total)
        return {"path": str(goal), "files": len(texts), "fonts": len(replaced)}


def _line(row: dict) -> Line:
    return Line(row["source"], row["speaker"], row["context"])


def _failure(path: str, error: FileError) -> dict:
    return {"path": path, "error": {"code": error.code, "message": str(error)}}


def _render(original: bytes, file: dict, arabic: dict[str, str], project: dict, pattern) -> bytes:
    text, encoding = decode(original)
    if project["legacy"]:
        arabic = {k: shaping.legacy(v, pattern, project["wrap"]) for k, v in arabic.items()}
    try:
        return encode(formats.render(text, file["options"], arabic), encoding)
    except formats.ParseError as error:
        raise FileError("parse", str(error))

"""Projects, their files and strings, in the app's database."""

import json
from contextlib import contextmanager

from ..store import Store, _like
from .formats import Entry
from .text import has_arabic

_FILTERS = {
    "all": "status <> 'excluded'",
    "todo": "status IN ('new', 'error')",
    "done": "status IN ('translated', 'edited')",
    "edited": "status = 'edited'",
    "error": "status = 'error'",
    "excluded": "status = 'excluded'",
}


class Records:
    def __init__(self, store: Store):
        self._store = store
        self._db = store.db
        self._all = store._all
        self._one = store._one

    @contextmanager
    def together(self):
        """One transaction: thousands of rows in a moment, and all or none of them."""
        self._db.execute("BEGIN")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    # Projects

    def projects(self) -> list[dict]:
        return self._all(
            "SELECT p.*, COALESCE(SUM(s.status <> 'excluded'), 0) AS strings, "
            "COALESCE(SUM(s.status IN ('translated', 'edited')), 0) AS done FROM projects p "
            "LEFT JOIN project_files f ON f.project_id = p.id "
            "LEFT JOIN file_strings s ON s.file_id = f.id GROUP BY p.id ORDER BY p.id DESC"
        )

    def project(self, project_id: int) -> dict | None:
        return self._one("SELECT * FROM projects WHERE id = ?", (project_id,))

    def project_at(self, folder: str) -> dict | None:
        return self._one("SELECT * FROM projects WHERE folder = ?", (folder,))

    def add_project(self, name: str, folder: str) -> int:
        return self._db.execute(
            "INSERT INTO projects (name, folder) VALUES (?, ?)", (name, folder)
        ).lastrowid

    def update_project(self, project: dict) -> None:
        self._db.execute(
            "UPDATE projects SET name = :name, game_id = :game_id, legacy = :legacy, wrap = :wrap, "
            "aes_key = :aes_key "
            "WHERE id = :id",
            project,
        )

    def touch_files(self, project_id: int) -> None:
        self._db.execute(
            "UPDATE project_files SET revision = revision + 1 WHERE project_id = ?", (project_id,)
        )

    def forget_translations(self, project_id: int) -> None:
        """Deletes what is saved for the strings of a project, corrections by hand included, and starts
        the strings over. Those the user left out stay left out."""
        own = "SELECT id FROM project_files WHERE project_id = :id"
        args = {"id": project_id}
        with self.together():
            self._db.execute(
                f"DELETE FROM translations WHERE id IN (SELECT memory_id FROM file_strings WHERE file_id IN ({own})) "
                "OR (game_id = (SELECT game_id FROM projects WHERE id = :id) "
                f"AND source IN (SELECT source FROM file_strings WHERE file_id IN ({own})))",
                args,
            )
            self._db.execute(
                "UPDATE file_strings SET target = '', error = '', memory_id = NULL, "
                f"status = CASE status WHEN 'excluded' THEN status ELSE 'new' END WHERE file_id IN ({own})",
                args,
            )
            self.touch_files(project_id)

    def delete_project(self, project_id: int) -> None:
        self._db.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    # Files

    @staticmethod
    def _file(row: dict | None) -> dict | None:
        return row and {**row, "options": json.loads(row["options"])}

    def files(self, project_id: int) -> list[dict]:
        rows = self._all(
            "SELECT f.*, COALESCE(SUM(s.status <> 'excluded'), 0) AS strings, "
            "COALESCE(SUM(s.status IN ('translated', 'edited')), 0) AS done, "
            "COALESCE(SUM(s.status = 'error'), 0) AS errors, "
            "COALESCE(SUM(s.status = 'excluded'), 0) AS excluded "
            "FROM project_files f LEFT JOIN file_strings s ON s.file_id = f.id "
            "WHERE f.project_id = ? GROUP BY f.id ORDER BY f.path",
            (project_id,),
        )
        return [self._file(row) for row in rows]

    def file(self, file_id: int) -> dict | None:
        return self._file(self._one("SELECT * FROM project_files WHERE id = ?", (file_id,)))

    def save_file(
        self, project_id: int, path: str, options: dict, encoding: str, sha: str, entries: list[Entry]
    ) -> int:
        """Adds a file or reads it again. Strings that did not change keep their translation."""
        with self.together():
            file_id = self._db.execute(
                "INSERT INTO project_files (project_id, path, options, encoding, sha) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT (project_id, path) DO UPDATE SET "
                "options = excluded.options, encoding = excluded.encoding, sha = excluded.sha, "
                "revision = revision + 1 RETURNING id",
                (project_id, path, json.dumps(options), encoding, sha),
            ).fetchone()["id"]
            old = {
                (r["key"], r["source"]): r
                for r in self._all("SELECT * FROM file_strings WHERE file_id = ?", (file_id,))
            }
            self._db.execute("DELETE FROM file_strings WHERE file_id = ?", (file_id,))
            rows = []
            for position, entry in enumerate(entries):
                kept = old.get((entry.key, entry.source))
                already = entry.current if has_arabic(entry.current) else ""
                rows.append(
                    {
                        "file_id": file_id,
                        "key": entry.key,
                        "position": position,
                        "source": entry.source,
                        "speaker": entry.speaker,
                        "context": entry.context,
                        "target": kept["target"] if kept else already,
                        "status": kept["status"]
                        if kept
                        else "translated"
                        if already
                        else "new"
                        if entry.include
                        else "excluded",
                        "error": kept["error"] if kept else "",
                        "memory_id": kept["memory_id"] if kept else None,
                    }
                )
            self._db.executemany(
                "INSERT INTO file_strings (file_id, key, position, source, speaker, context, target, "
                "status, error, memory_id) VALUES (:file_id, :key, :position, :source, :speaker, "
                ":context, :target, :status, :error, :memory_id)",
                rows,
            )
        return file_id

    def delete_file(self, file_id: int) -> None:
        self._db.execute("DELETE FROM project_files WHERE id = ?", (file_id,))

    # Strings

    def strings(self, file_id: int, only: str, query: str, limit: int, offset: int) -> dict:
        """Failed ones first: they are why most people come here."""
        where, args = f"file_id = ? AND {_FILTERS[only]}", [file_id]
        if query:
            where += (
                " AND (source LIKE ? ESCAPE '\\' OR target LIKE ? ESCAPE '\\' "
                "OR key LIKE ? ESCAPE '\\')"
            )
            args += [_like(query)] * 3
        return {
            "total": self._one(f"SELECT COUNT(*) AS n FROM file_strings WHERE {where}", args)["n"],
            "failed": self._one(
                "SELECT COUNT(*) AS n FROM file_strings WHERE file_id = ? AND status = 'error'", (file_id,)
            )["n"],
            "rows": self._all(
                f"SELECT * FROM file_strings WHERE {where} "
                "ORDER BY status <> 'error', position LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ),
        }

    def string(self, string_id: int) -> dict | None:
        return self._one("SELECT * FROM file_strings WHERE id = ?", (string_id,))

    def waiting(self, file_ids: list[int]) -> list[dict]:
        marks = ",".join("?" * len(file_ids))
        return self._all(
            "SELECT s.* FROM file_strings s JOIN project_files f ON f.id = s.file_id "
            f"WHERE s.file_id IN ({marks}) AND s.status IN ('new', 'error') "
            "ORDER BY f.path, s.position",
            file_ids,
        )

    def short_answers(self, project_id: int) -> list[dict]:
        """Short strings that an engine translated and nobody changed."""
        return self._all(
            "SELECT s.* FROM file_strings s JOIN project_files f ON f.id = s.file_id WHERE f.project_id = ? "
            "AND s.status = 'translated' AND s.memory_id IS NOT NULL AND length(s.source) < 60",
            (project_id,),
        )

    def translations(self, file_id: int) -> dict[str, str]:
        rows = self._all(
            "SELECT key, target FROM file_strings WHERE file_id = ? AND target <> '' "
            "AND status IN ('translated', 'edited')",
            (file_id,),
        )
        return {r["key"]: r["target"] for r in rows}

    def set_results(self, rows: list[dict], results: list[dict]) -> None:
        """Rows the user changed while the batch was running are left alone."""
        with self.together():
            for row, result in zip(rows, results):
                status, target, error = "translated", result["text"], ""
                if result["status"] == "skipped":
                    status, target = "excluded", ""
                elif result["error"]:
                    status, target, error = "error", "", json.dumps(result["error"])
                self._db.execute(
                    "UPDATE file_strings SET status = ?, target = ?, error = ?, memory_id = ? "
                    "WHERE id = ? AND status IN ('new', 'error')",
                    (status, target, error, result["id"], row["id"]),
                )
            for file_id in {r["file_id"] for r in rows}:
                self._touch(file_id)

    def set_string(self, row: dict, target: str, status: str, memory_id: int | None) -> None:
        self._db.execute(
            "UPDATE file_strings SET target = ?, status = ?, error = '', memory_id = ? WHERE id = ?",
            (target, status, memory_id, row["id"]),
        )
        self._touch(row["file_id"])

    def spread(self, row: dict, project_id: int, target: str) -> None:
        """The same line elsewhere in the project gets the same correction."""
        with self.together():
            changed = self._all(
                "UPDATE file_strings SET target = ?, status = 'edited', error = '', memory_id = ? "
                "WHERE source = ? AND speaker = ? AND id <> ? "
                "AND status IN ('new', 'error', 'translated') "
                "AND file_id IN (SELECT id FROM project_files WHERE project_id = ?) RETURNING file_id",
                (target, row["memory_id"], row["source"], row["speaker"], row["id"], project_id),
            )
            for file_id in {r["file_id"] for r in changed}:
                self._touch(file_id)

    def _touch(self, file_id: int) -> None:
        self._db.execute("UPDATE project_files SET revision = revision + 1 WHERE id = ?", (file_id,))

    # Patches

    def patches(self, project_id: int) -> dict[str, dict]:
        rows = self._all("SELECT * FROM patches WHERE project_id = ? ORDER BY path", (project_id,))
        return {r["path"]: r for r in rows}

    def save_patch(self, patch: dict) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO patches (project_id, path, kind, detail, original_sha, "
            "applied_sha, revision) VALUES (:project_id, :path, :kind, :detail, :original_sha, "
            ":applied_sha, :revision)",
            patch,
        )

    def delete_patch(self, project_id: int, path: str) -> None:
        self._db.execute("DELETE FROM patches WHERE project_id = ? AND path = ?", (project_id, path))

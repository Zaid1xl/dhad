"""SQLite storage: settings, games, glossaries, translation memory and usage.

All access happens on the event-loop thread, so one connection is enough.
"""

import hashlib
import json
import sqlite3
from pathlib import Path

GENERAL_GAME = 1

DEFAULT_SETTINGS = {
    "ui_language": "ar",
    "provider": None,  # not chosen yet: an engine that has a key, else the free one
    "free_email": "",  # optional, raises MyMemory's daily limit
    # Only Claude has a preset. For the others the user picks from the provider's live list.
    "models": {
        "free": "free",
        "offline": "opus-mt-tc-big",
        "claude": "claude-opus-5-6",
        "openai": "",
        "gemini": "",
        "ollama": "",
    },
    # Dollars per million tokens, [input, output], typed by the user for models without a known price.
    "prices": {},
    # "model|effort" -> real output tokens per estimated one, learned from finished batches.
    "calibration": {},
    "ollama_url": "http://127.0.0.1:11434",
    "effort": "medium",
    "auto_update": True,  # look for a new version in the background
    "live": {
        "mode": "region",  # or "full": every text in the window
        "game_id": GENERAL_GAME,
        "context": True,
        "font": "IBM Plex Sans Arabic",
        "size": 32,
        "opacity": 95,  # of the panel behind the text, percent
        "position": "over",
        "hotkeys": {
            "toggle": "Alt+L",
            "pause": "Alt+P",
            "force": "Alt+F",
            "snapshot": "Alt+T",
            "region": "Alt+B",
        },
        "regions": {},  # program name -> [x, y, width, height] as fractions of its picture
    },
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    style TEXT NOT NULL DEFAULT 'novel',
    notes TEXT NOT NULL DEFAULT '',
    tag_patterns TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS glossary (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    source TEXT NOT NULL COLLATE NOCASE,
    target TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'term',
    gender TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    UNIQUE (game_id, source)
);

CREATE TABLE IF NOT EXISTS translations (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    line_key TEXT NOT NULL,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    target TEXT NOT NULL,
    speaker TEXT NOT NULL DEFAULT '',
    context TEXT NOT NULL DEFAULT '',
    style TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    edited INTEGER NOT NULL DEFAULT 0,
    hits INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS translations_line ON translations (line_key, edited);
CREATE INDEX IF NOT EXISTS translations_game ON translations (game_id, updated_at);

CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    folder TEXT NOT NULL COLLATE NOCASE UNIQUE,
    game_id INTEGER NOT NULL DEFAULT 1 REFERENCES games(id) ON DELETE SET DEFAULT,
    legacy INTEGER NOT NULL DEFAULT 0,
    wrap INTEGER NOT NULL DEFAULT 0,
    aes_key TEXT NOT NULL DEFAULT ''        -- opens an Unreal game's encrypted archives
);

CREATE TABLE IF NOT EXISTS project_files (
    id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    options TEXT NOT NULL,
    encoding TEXT NOT NULL,
    sha TEXT NOT NULL,                      -- of the original the strings were read from
    revision INTEGER NOT NULL DEFAULT 0,    -- grows with every change to its translations
    UNIQUE (project_id, path)
);

CREATE TABLE IF NOT EXISTS file_strings (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    position INTEGER NOT NULL,
    source TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,                   -- new, translated, edited, error, excluded
    error TEXT NOT NULL DEFAULT '',
    memory_id INTEGER,
    speaker TEXT NOT NULL DEFAULT '',
    context TEXT NOT NULL DEFAULT '',
    UNIQUE (file_id, key)
);
CREATE INDEX IF NOT EXISTS file_strings_order ON file_strings (file_id, position);

-- Files in the game folder that now differ from their backed-up original.
CREATE TABLE IF NOT EXISTS patches (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    kind TEXT NOT NULL,                     -- text, font, unity or pak
    detail TEXT NOT NULL DEFAULT '',        -- the font used, or what a pak or unity file holds
    original_sha TEXT NOT NULL,             -- empty: the game never had this file
    applied_sha TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (project_id, path)
);
"""


def digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _merge(old: dict, new: dict) -> dict:
    """Settings groups may be saved in part: {"live": {"size": 40}} leaves the font alone."""
    return {
        **old,
        **{
            key: _merge(old[key], value) if isinstance(value, dict) and key in old else value
            for key, value in new.items()
        },
    }


def _like(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class Store:
    def __init__(self, path: Path | str):
        self.folder = Path(path).parent
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = NORMAL")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(_SCHEMA)
        # Version 1.3.0 added this. Older databases have the table without it.
        if "aes_key" not in {r["name"] for r in self.db.execute("PRAGMA table_info(projects)")}:
            self.db.execute("ALTER TABLE projects ADD COLUMN aes_key TEXT NOT NULL DEFAULT ''")
        self.db.execute(
            "INSERT OR IGNORE INTO games (id, name) VALUES (?, 'General')", (GENERAL_GAME,)
        )

    def close(self) -> None:
        self.db.close()

    def _all(self, sql: str, args=()) -> list[dict]:
        return [dict(row) for row in self.db.execute(sql, args)]

    def _one(self, sql: str, args=()) -> dict | None:
        row = self.db.execute(sql, args).fetchone()
        return dict(row) if row else None

    # Settings

    def settings(self) -> dict:
        saved = {r["key"]: json.loads(r["value"]) for r in self._all("SELECT * FROM settings")}
        return _merge(DEFAULT_SETTINGS, saved)

    def save_settings(self, changes: dict) -> dict:
        merged = _merge(self.settings(), changes)
        changes = {key: merged[key] for key in changes}
        self.db.executemany(
            "INSERT INTO settings VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            [(k, json.dumps(v)) for k, v in changes.items()],
        )
        return self.settings()

    def forget_setting(self, key: str) -> None:
        self.db.execute("DELETE FROM settings WHERE key = ?", (key,))

    # Games

    @staticmethod
    def _game(row: dict | None) -> dict | None:
        return row and {**row, "tag_patterns": json.loads(row["tag_patterns"])}

    def games(self) -> list[dict]:
        rows = self._all(
            "SELECT g.*, (SELECT COUNT(*) FROM glossary WHERE game_id = g.id) AS terms "
            "FROM games g ORDER BY g.id <> 1, g.name"
        )
        return [self._game(row) for row in rows]

    def game(self, game_id: int) -> dict | None:
        return self._game(self._one("SELECT * FROM games WHERE id = ?", (game_id,)))

    def save_game(self, data: dict, game_id: int | None = None) -> dict:
        values = (data["name"], data["style"], data["notes"], json.dumps(data["tag_patterns"]))
        if game_id is None:
            game_id = self.db.execute(
                "INSERT INTO games (name, style, notes, tag_patterns) VALUES (?, ?, ?, ?)", values
            ).lastrowid
        else:
            self.db.execute(
                "UPDATE games SET name = ?, style = ?, notes = ?, tag_patterns = ? WHERE id = ?",
                (*values, game_id),
            )
        return self.game(game_id)

    def delete_game(self, game_id: int) -> None:
        self.db.execute("DELETE FROM games WHERE id = ?", (game_id,))

    # Glossary

    def glossary(self, game_id: int) -> list[dict]:
        return self._all("SELECT * FROM glossary WHERE game_id = ? ORDER BY source", (game_id,))

    def save_term(self, game_id: int, data: dict, term_id: int | None = None) -> dict | None:
        values = (data["source"], data["target"], data["kind"], data["gender"], data["notes"])
        if term_id is None:
            term_id = self.db.execute(
                "INSERT INTO glossary (source, target, kind, gender, notes, game_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (*values, game_id),
            ).lastrowid
        else:
            self.db.execute(
                "UPDATE glossary SET source = ?, target = ?, kind = ?, gender = ?, notes = ? "
                "WHERE id = ? AND game_id = ?",
                (*values, term_id, game_id),
            )
        return self._one("SELECT * FROM glossary WHERE id = ? AND game_id = ?", (term_id, game_id))

    def delete_term(self, game_id: int, term_id: int) -> None:
        self.db.execute("DELETE FROM glossary WHERE id = ? AND game_id = ?", (term_id, game_id))

    # Translation memory

    def find(self, key: str, line_key: str, count: bool = True) -> dict | None:
        """A line corrected by hand wins whatever model or glossary is in use now."""
        row = self._one(
            "SELECT * FROM translations WHERE key = ? OR (line_key = ? AND edited = 1) "
            "ORDER BY edited DESC, updated_at DESC LIMIT 1",
            (key, line_key),
        )
        if row and count:
            self.db.execute("UPDATE translations SET hits = hits + 1 WHERE id = ?", (row["id"],))
        return row

    def remember(self, row: dict) -> int:
        return self.db.execute(
            "INSERT INTO translations "
            "(key, line_key, game_id, source, target, speaker, context, style, provider, model) "
            "VALUES (:key, :line_key, :game_id, :source, :target, :speaker, :context, :style, "
            ":provider, :model) "
            "ON CONFLICT (key) DO UPDATE SET target = excluded.target, edited = 0, "
            "updated_at = CURRENT_TIMESTAMP RETURNING id",
            row,
        ).fetchone()["id"]

    def short_lines(self, game_id: int) -> list[dict]:
        """Saved lines that could be labels: short, spoken by nobody and not corrected by hand."""
        return self._all(
            "SELECT id, source, target FROM translations "
            "WHERE game_id = ? AND edited = 0 AND speaker = '' AND length(source) < 60",
            (game_id,),
        )

    def correct(self, changes: list[tuple[str, int]]) -> None:
        """[(target, id)], all or none."""
        if changes:
            self.db.execute("BEGIN")
            try:
                self.db.executemany("UPDATE translations SET target = ? WHERE id = ?", changes)
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def forget_edits(self, line_key: str) -> None:
        self.db.execute("UPDATE translations SET edited = 0 WHERE line_key = ?", (line_key,))

    def translation(self, row_id: int) -> dict | None:
        return self._one("SELECT * FROM translations WHERE id = ?", (row_id,))

    def edit_translation(self, row_id: int, target: str) -> dict | None:
        self.db.execute(
            "UPDATE translations SET target = ?, edited = 1, updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ?",
            (target, row_id),
        )
        return self.translation(row_id)

    def translations(self, game_id: int | None, query: str, limit: int, offset: int) -> dict:
        where, args = ["1 = 1"], []
        if game_id is not None:
            where.append("game_id = ?")
            args.append(game_id)
        if query:
            where.append("(source LIKE ? ESCAPE '\\' OR target LIKE ? ESCAPE '\\')")
            args += [_like(query)] * 2
        clause = " AND ".join(where)
        return {
            "total": self._one(f"SELECT COUNT(*) AS n FROM translations WHERE {clause}", args)["n"],
            "rows": self._all(
                f"SELECT * FROM translations WHERE {clause} "
                "ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ),
        }

    def delete_translation(self, row_id: int) -> None:
        self.db.execute("DELETE FROM translations WHERE id = ?", (row_id,))

    def clear_translations(self, game_id: int | None, keep_edited: bool) -> int:
        return self.db.execute(
            "DELETE FROM translations WHERE (? IS NULL OR game_id = ?) AND edited <= ?",
            (game_id, game_id, 0 if keep_edited else 1),
        ).rowcount

    def move_translations(self, rows: list[dict]) -> None:
        """[{"id", "key", "line_key", "edited"}]: to the general game. One that is there already stays,
        unless this one was corrected by hand."""
        self.db.execute("BEGIN")
        try:
            for row in rows:
                if row["edited"]:
                    self.db.execute("DELETE FROM translations WHERE key = ? AND edited = 0", (row["key"],))
                self.db.execute(
                    "UPDATE OR IGNORE translations SET game_id = ?, key = ?, line_key = ? WHERE id = ?",
                    (GENERAL_GAME, row["key"], row["line_key"], row["id"]),
                )
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    # Usage

    def add_usage(self, provider: str, model: str, usage: dict) -> None:
        self.db.execute(
            "INSERT INTO usage (provider, model, input_tokens, output_tokens, cost_usd) "
            "VALUES (?, ?, ?, ?, ?)",
            (provider, model, usage["input_tokens"], usage["output_tokens"], usage["cost_usd"]),
        )

    def last_usage(self) -> int:
        return self._one("SELECT COALESCE(MAX(id), 0) AS id FROM usage")["id"]

    def usage_since(self, usage_id: int) -> dict:
        """cost_usd is None when some of it has no known price."""
        return self._one(
            "SELECT COALESCE(SUM(input_tokens), 0) AS input_tokens, "
            "COALESCE(SUM(output_tokens), 0) AS output_tokens, "
            "CASE WHEN COUNT(*) = COUNT(cost_usd) THEN COALESCE(SUM(cost_usd), 0) END AS cost_usd "
            "FROM usage WHERE id > ?",
            (usage_id,),
        )

    def stats(self) -> dict:
        memory = self._one(
            "SELECT COUNT(*) AS lines, COALESCE(SUM(hits), 0) AS hits, "
            "COALESCE(SUM(edited), 0) AS edited FROM translations"
        )
        spent = self._one(
            "SELECT COALESCE(SUM(input_tokens), 0) AS input_tokens, "
            "COALESCE(SUM(output_tokens), 0) AS output_tokens, "
            "COALESCE(SUM(cost_usd), 0) AS cost_usd, "
            "COALESCE(SUM(cost_usd IS NULL AND provider <> 'ollama'), 0) AS unpriced FROM usage"
        )
        return {**memory, **spent}

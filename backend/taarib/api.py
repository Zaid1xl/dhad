"""Local HTTP API used by the desktop shell."""

import hmac
import re
import sqlite3
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator

from . import prompts, providers
from .files.routes import file_routes
from .files.service import FileService
from .files.text import FileError
from .live.routes import live_routes
from .live.service import LiveError, LiveService
from .offline_model import OfflineModel
from .ollama_fast import FastLane
from .ollama_setup import OllamaSetup
from .protect import TagError, check, compile_patterns, protect
from .providers.base import ProviderError
from .store import GENERAL_GAME, Store
from .translator import Line, keep_for_general, translate

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ProviderName = Literal["free", "offline", "claude", "openai", "gemini", "ollama"]
CloudProvider = Literal["claude", "openai", "gemini"]
Style = Literal["novel", "modern", "colloquial"]


Price = Annotated[float, Field(ge=0, le=10000)]  # dollars per million tokens
Hotkey = Annotated[str, StringConstraints(pattern=r"^$|^[\w+]{1,60}$")]  # "" turns it off


class HotkeysIn(BaseModel):
    toggle: Hotkey | None = None
    pause: Hotkey | None = None
    force: Hotkey | None = None
    snapshot: Hotkey | None = None
    region: Hotkey | None = None


class LiveSettingsIn(BaseModel):
    game_id: int | None = None
    context: bool | None = None
    font: Name | None = None
    size: int | None = Field(None, ge=12, le=96)
    opacity: int | None = Field(None, ge=0, le=100)
    position: Literal["over", "above", "below"] | None = None
    hotkeys: HotkeysIn | None = None


class SettingsIn(BaseModel):
    ui_language: Literal["ar", "en"] | None = None
    provider: ProviderName | None = None
    models: dict[ProviderName, str] | None = None
    free_email: Annotated[str, StringConstraints(pattern=r"^$|^[^@\s]+@[^@\s]+$")] | None = None
    ollama_url: Annotated[str, StringConstraints(pattern=r"^https?://\S+$")] | None = None
    effort: Literal["low", "medium", "high"] | None = None
    live: LiveSettingsIn | None = None
    auto_update: bool | None = None
    prices: dict[Name, tuple[Price, Price]] | None = None


class KeyIn(BaseModel):
    key: Name


class PullIn(BaseModel):
    model: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[\w.:/-]{1,200}$")]


class GameIn(BaseModel):
    name: Name
    style: Style = "novel"
    notes: str = Field("", max_length=8000)
    tag_patterns: list[str] = []

    @field_validator("tag_patterns")
    @classmethod
    def valid_patterns(cls, value: list[str]) -> list[str]:
        value = [p for p in value if p.strip()]
        try:
            compile_patterns(value)
        except re.error as error:
            raise ValueError(f"invalid pattern: {error}")
        return value


class TermIn(BaseModel):
    source: Name
    target: Name
    kind: Literal["character", "place", "item", "term"] = "term"
    gender: Literal["", "male", "female"] = ""
    notes: str = Field("", max_length=1000)


class LineIn(BaseModel):
    text: str = Field(max_length=6000)
    speaker: str = Field("", max_length=200)
    context: str = Field("", max_length=1000)


class TranslateIn(BaseModel):
    game_id: int = GENERAL_GAME
    lines: list[LineIn] = Field(min_length=1, max_length=2000)
    style: Style | None = None  # defaults to the game's own
    force: bool = False  # ignore the cache


class EditIn(BaseModel):
    target: str = Field(min_length=1, max_length=12000)


def fail(status: int, code: str, message: str = "") -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


def create_app(
    store: Store, secrets, token: str, make_provider=providers.create, shell_pid: int = 0
) -> FastAPI:
    engines: dict[str, providers.Provider] = {}  # keeps connections open between requests

    def offline_installed() -> None:
        store.save_settings({"provider": "offline"})  # what the user downloaded it for
        live.settings_changed()

    offline = OfflineModel(store.folder / "offline-en-ar", offline_installed)

    def ollama_pulled(model: str) -> None:
        # The user chose this model and waited for it, so it is what they want to use.
        store.save_settings({"provider": "ollama", "models": {"ollama": model}})
        engines.pop("offline", None)
        live.settings_changed()

    ollama = OllamaSetup(ollama_pulled)

    async def authorize(authorization: Annotated[str, Header()] = "") -> None:
        # Any program or web page on this PC can reach a localhost port. Only our shell has the token.
        if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise fail(401, "unauthorized")

    @asynccontextmanager
    async def lifespan(_):
        yield
        offline.stop()
        await ollama.close()
        files.stop()
        lane.close()
        await live.stop()

    app = FastAPI(
        title="Dhad",
        dependencies=[Depends(authorize)],
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.exception_handler(ProviderError)
    async def provider_failed(_, error: ProviderError):
        return JSONResponse({"detail": {"code": error.code, "message": str(error)}}, 502)

    @app.exception_handler(FileError)
    async def file_failed(_, error: FileError):
        return JSONResponse({"detail": {"code": error.code, "message": str(error)}}, 409)

    @app.exception_handler(LiveError)
    async def live_failed(_, error: LiveError):
        return JSONResponse({"detail": {"code": error.code, "message": str(error)}}, 409)

    @app.exception_handler(sqlite3.IntegrityError)
    async def duplicate(_, error):
        return JSONResponse({"detail": {"code": "duplicate", "message": str(error)}}, 409)

    def provider(name: str) -> providers.Provider:
        if name not in engines:
            settings = store.settings()
            key = secrets.get(name) if name in providers.CLOUD else None
            engines[name] = make_provider(
                name, key, settings["ollama_url"], settings["free_email"], offline.folder
            )
        return engines[name]

    def chosen(settings: dict) -> str:
        """The user's engine. Before they pick one: the first that is ready, or a free one."""
        if settings["provider"] and (settings["provider"] != "offline" or offline.ready):
            return settings["provider"]
        ready = (n for n in providers.CLOUD if settings["models"][n] and secrets.get(n))
        return next(ready, "offline" if offline.ready else "free")

    # Earlier versions saved an engine even without a key, which would now hide the free one.
    if (saved := store.settings()["provider"]) in providers.CLOUD and not secrets.get(saved):
        store.forget_setting("provider")

    def game_or_404(game_id: int) -> dict:
        if not (game := store.game(game_id)):
            raise fail(404, "not_found")
        return game

    def settings_view() -> dict:
        settings = store.settings()
        return {
            **settings,
            "provider": chosen(settings),
            "offline": offline.state(),
            "ollama_pull": ollama.pull_state(),
            "has_key": {name: bool(secrets.get(name)) for name in providers.CLOUD},
        }

    @app.get("/api/settings")
    async def get_settings():
        return settings_view()

    @app.patch("/api/settings")
    async def patch_settings(body: SettingsIn):
        store.save_settings(body.model_dump(exclude_none=True))
        if body.ollama_url:
            engines.pop("ollama", None)
        if body.free_email is not None:
            engines.pop("free", None)
        if chosen(store.settings()) != "offline":
            engines.pop("offline", None)  # frees its memory; it loads again in a moment
        live.settings_changed()
        return settings_view()

    @app.put("/api/keys/{name}")
    async def put_key(name: CloudProvider, body: KeyIn):
        secrets.set(name, body.key)
        engines.pop(name, None)
        return settings_view()

    @app.delete("/api/keys/{name}")
    async def delete_key(name: CloudProvider):
        secrets.delete(name)
        if store.settings()["provider"] == name:
            store.forget_setting("provider")
        engines.pop(name, None)
        return settings_view()

    @app.post("/api/offline")
    async def download_offline():
        offline.start()
        return settings_view()

    @app.delete("/api/offline")
    async def remove_offline():
        """Stops a download, or deletes the installed model."""
        engines.pop("offline", None)
        if store.settings()["provider"] == "offline":
            store.forget_setting("provider")
        offline.remove()
        return settings_view()

    @app.get("/api/ollama")
    async def ollama_state():
        return await ollama.state(store.settings()["ollama_url"])

    @app.post("/api/ollama/install")
    async def install_ollama():
        ollama.install()
        return await ollama_state()

    @app.post("/api/ollama/start")
    async def start_ollama():
        await ollama.start(store.settings()["ollama_url"])
        return await ollama_state()

    @app.post("/api/ollama/pull")
    async def pull_model(body: PullIn):
        ollama.pull(store.settings()["ollama_url"], body.model)
        return settings_view()

    @app.delete("/api/ollama/pull")
    async def stop_pull():
        await ollama.stop_pull()
        return settings_view()

    @app.get("/api/models/{name}")
    async def list_models(name: ProviderName):
        return await provider(name).models()

    @app.get("/api/games")
    async def list_games():
        return store.games()

    @app.post("/api/games", status_code=201)
    async def add_game(body: GameIn):
        return store.save_game(body.model_dump())

    @app.put("/api/games/{game_id}")
    async def update_game(game_id: int, body: GameIn):
        game_or_404(game_id)
        return store.save_game(body.model_dump(), game_id)

    @app.delete("/api/games/{game_id}", status_code=204)
    async def delete_game(game_id: int, keep_translations: bool = False):
        if game_id == GENERAL_GAME:
            raise fail(409, "protected_game")
        if keep_translations:
            keep_for_general(store, game_id)
        store.delete_game(game_id)

    @app.get("/api/games/{game_id}/glossary")
    async def list_terms(game_id: int):
        return store.glossary(game_id)

    @app.post("/api/games/{game_id}/glossary", status_code=201)
    async def add_term(game_id: int, body: TermIn):
        game_or_404(game_id)
        return store.save_term(game_id, body.model_dump())

    @app.put("/api/games/{game_id}/glossary/{term_id}")
    async def update_term(game_id: int, term_id: int, body: TermIn):
        if not (term := store.save_term(game_id, body.model_dump(), term_id)):
            raise fail(404, "not_found")
        return term

    @app.delete("/api/games/{game_id}/glossary/{term_id}", status_code=204)
    async def delete_term(game_id: int, term_id: int):
        store.delete_term(game_id, term_id)

    async def run(game: dict, lines: list[Line], style=None, effort=None, **options) -> list[dict]:
        settings = store.settings()
        name = chosen(settings)
        if not (model := settings["models"][name]):
            raise ProviderError("no_model")
        return await translate(
            store,
            provider(name),
            model,
            effort or settings["effort"],
            game,
            style or game["style"],
            lines,
            **options,
        )

    @app.post("/api/translate")
    async def translate_lines(body: TranslateIn):
        lines = [Line(**line.model_dump()) for line in body.lines]
        return await run(game_or_404(body.game_id), lines, body.style, force=body.force)

    class LiveEngine:
        """The user's engine, set up for text that is on screen right now."""

        @staticmethod
        async def _run(texts: list[str], **options) -> list[dict | None]:
            game = store.game(store.settings()["live"]["game_id"]) or store.game(GENERAL_GAME)
            # Low effort: a subtitle is only useful while its scene is still on screen.
            lines = [Line(text) for text in texts]
            return await run(game, lines, effort="low", keep_edits=True, live=True, **options)

        async def subtitle(self, text: str, history: list[dict], force: bool) -> dict:
            return (await self._run([text], force=force, history=history))[0]

        async def texts(self, texts: list[str], force: bool, cached_only: bool) -> list[dict | None]:
            return await self._run(texts, force=force, cached_only=cached_only)

        @staticmethod
        def chunk_size() -> int:
            """Paid engines read their brief once for each request, so they get a few texts at a
            time. The others answer one by one anyway, and each answer is shown as it comes."""
            return 4 if chosen(store.settings()) in providers.CLOUD else 1

        @staticmethod
        async def warm_up() -> None:
            settings = store.settings()
            name = chosen(settings)
            if model := settings["models"][name]:
                lane.close()  # the game and the subtitles need the graphics memory more than a batch
                engine = provider(name)
                game = store.game(settings["live"]["game_id"]) or store.game(GENERAL_GAME)
                brief = prompts.system_prompt(
                    game["style"], game["name"], game["notes"], engine.short_brief, live=True
                )
                await engine.warm_up(model, brief)

        @staticmethod
        async def cool_down() -> None:
            settings = store.settings()
            name = chosen(settings)
            if model := settings["models"][name]:
                await provider(name).cool_down(model)

    live = LiveService(store, LiveEngine(), shell_pid)
    app.include_router(live_routes(live))

    def engine() -> tuple[str, str, str]:
        settings = store.settings()
        name = chosen(settings)
        return name, settings["models"][name], settings["effort"]

    lane = FastLane()

    async def hurry(letters: int) -> None:
        settings = store.settings()
        if chosen(settings) == "ollama" and not live.state()["running"] and settings["models"]["ollama"]:
            await lane.open(provider("ollama"), settings["ollama_url"], settings["models"]["ollama"], letters)

    files = FileService(store, run, engine, hurry, lane.close)
    app.include_router(file_routes(files))

    @app.get("/api/memory")
    async def list_memory(
        game_id: int | None = None,
        q: str = "",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        page = store.translations(game_id, q.strip(), limit, offset)
        patterns = {g["id"]: compile_patterns(g["tag_patterns"]) for g in store.games()}
        for row in page["rows"]:
            row["tags"] = protect(row["source"], patterns[row["game_id"]]).tokens
        return page

    @app.patch("/api/memory/{row_id}")
    async def edit_memory(row_id: int, body: EditIn):
        if not (row := store.translation(row_id)):
            raise fail(404, "not_found")
        try:
            check(row["source"], body.target, compile_patterns(store.game(row["game_id"])["tag_patterns"]))
        except TagError as error:
            raise fail(422, "tags", str(error))
        return store.edit_translation(row_id, body.target)

    @app.delete("/api/memory/{row_id}", status_code=204)
    async def delete_memory(row_id: int):
        store.delete_translation(row_id)

    @app.delete("/api/memory")
    async def clear_memory(game_id: int | None = None, keep_edited: bool = True):
        return {"deleted": store.clear_translations(game_id, keep_edited)}

    @app.get("/api/stats")
    async def stats():
        return store.stats()

    return app

"""HTTP routes for game files, under /api/files."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from .service import FileService

Path_ = Annotated[str, Field(min_length=1, max_length=1000)]
Filter = Literal["all", "todo", "done", "edited", "error", "excluded"]


class PathIn(BaseModel):
    path: Path_


class PathsIn(BaseModel):
    paths: list[Path_] = Field(min_length=1, max_length=1000)


class ProjectIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    game_id: int | None = None
    legacy: bool | None = None
    wrap: int | None = Field(None, ge=0, le=500)
    aes_key: str | None = Field(None, max_length=200)  # empty: forget it


class BatchIn(BaseModel):
    file_ids: list[int] | None = None  # None: every file


class ColumnsIn(BaseModel):
    source: int = Field(ge=0)
    target: int = Field(ge=0)


class StringIn(BaseModel):
    target: str | None = Field(None, max_length=20000)
    included: bool | None = None


class RestoreIn(BaseModel):
    paths: list[Path_] | None = None
    force: bool = False


class FontsIn(PathsIn):
    font: Path_


def file_routes(files: FileService) -> APIRouter:
    routes = APIRouter(prefix="/api/files")

    @routes.get("/projects")
    async def projects():
        return files.projects()

    @routes.post("/folder")
    async def open_folder(body: PathIn):
        return files.open_folder(body.path)

    @routes.post("/file")
    async def open_file(body: PathIn):
        return await files.open_file(body.path)

    @routes.get("/projects/{project_id}")
    async def project(project_id: int):
        await files.settle_labels(project_id)
        return files.view(project_id)

    @routes.patch("/projects/{project_id}")
    async def update(project_id: int, body: ProjectIn):
        return files.update_project(project_id, body.model_dump(exclude_none=True))

    @routes.delete("/projects/{project_id}", status_code=204)
    async def delete(project_id: int, forget: bool = False):
        files.delete_project(project_id, forget)

    @routes.delete("/projects/{project_id}/translations")
    async def start_over(project_id: int):
        return files.start_over(project_id)

    @routes.get("/projects/{project_id}/scan")
    async def scan(project_id: int):
        return await files.scan(project_id)

    @routes.post("/projects/{project_id}/files")
    async def add(project_id: int, body: PathsIn):
        return await files.add_files(project_id, body.paths)

    @routes.post("/projects/{project_id}/accept")
    async def accept(project_id: int, body: PathIn):
        return await files.accept_update(project_id, body.path)

    @routes.post("/projects/{project_id}/estimate")
    async def estimate(project_id: int, body: BatchIn):
        return files.estimate(project_id, body.file_ids)

    @routes.post("/projects/{project_id}/translate")
    async def translate(project_id: int, body: BatchIn):
        return files.start(project_id, body.file_ids)

    @routes.get("/job")
    async def job():
        return files.job()

    @routes.delete("/job")
    async def stop():
        files.stop()

    @routes.post("/projects/{project_id}/install")
    async def install(project_id: int):
        return await files.install(project_id)

    @routes.post("/projects/{project_id}/restore")
    async def restore(project_id: int, body: RestoreIn):
        return await files.restore(project_id, body.paths, body.force)

    @routes.get("/projects/{project_id}/fonts")
    async def fonts(project_id: int):
        return await files.fonts(project_id)

    @routes.post("/projects/{project_id}/fonts")
    async def replace_fonts(project_id: int, body: FontsIn):
        return await files.replace_fonts(project_id, body.paths, body.font)

    @routes.post("/projects/{project_id}/export")
    async def export(project_id: int, body: PathIn):
        return await files.export(project_id, body.path)

    @routes.delete("/{file_id}")
    async def remove(file_id: int):
        return files.delete_file(file_id)

    @routes.put("/{file_id}/columns", status_code=204)
    async def columns(file_id: int, body: ColumnsIn):
        await files.set_columns(file_id, body.source, body.target)

    @routes.get("/{file_id}/strings")
    async def strings(
        file_id: int,
        only: Filter = "all",
        q: str = "",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        await files.refresh(file_id)
        return files.strings(file_id, only, q.strip(), limit, offset)

    @routes.patch("/strings/{string_id}", status_code=204)
    async def edit(string_id: int, body: StringIn):
        if body.included is not None:
            files.include(string_id, body.included)
        if body.target is not None:
            files.edit(string_id, body.target)

    @routes.post("/strings/{string_id}/translate", status_code=204)
    async def translate_one(string_id: int):
        await files.translate_one(string_id)

    return routes

"""HTTP routes for live mode. The shell also keeps /api/live/events open to follow along."""

import json
from typing import Annotated, Literal

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from .service import LiveService

Fraction = Annotated[float, Field(ge=0, le=1)]
MIN_SIDE = 0.01


class TargetIn(BaseModel):
    hwnd: int | None = None  # the last window used, or the one in front


class RegionIn(BaseModel):
    hwnd: int
    region: tuple[Fraction, Fraction, Fraction, Fraction]

    @model_validator(mode="after")
    def inside(self):
        x, y, width, height = self.region
        if min(width, height) < MIN_SIDE or x + width > 1.001 or y + height > 1.001:
            raise ValueError("the region is empty or outside the window")
        return self


class ModeIn(BaseModel):
    mode: Literal["region", "full"]


def live_routes(live: LiveService) -> APIRouter:
    routes = APIRouter(prefix="/api/live")

    @routes.get("/events")
    async def events():
        async def lines():
            async for event in live.events():
                yield json.dumps(event, ensure_ascii=False) + "\n"

        return StreamingResponse(lines(), media_type="application/x-ndjson")

    @routes.get("/windows")
    async def list_windows():
        return live.list_windows()

    @routes.post("/start")
    async def start(body: TargetIn):
        return await live.start(body.hwnd)

    @routes.post("/stop")
    async def stop():
        return await live.stop()

    @routes.post("/toggle")
    async def toggle():
        return await live.toggle()

    @routes.post("/pause")
    async def pause():
        return live.pause()

    @routes.post("/force")
    async def force():
        return live.force()

    @routes.delete("/context")
    async def clear_context():
        return live.clear_context()

    @routes.get("/picture")
    async def picture(hwnd: int | None = None):
        return await live.picture(hwnd)

    @routes.put("/region")
    async def set_region(body: RegionIn):
        return await live.set_region(body.hwnd, body.region)

    @routes.put("/mode")
    async def set_mode(body: ModeIn):
        return await live.set_mode(body.mode)

    @routes.get("/timing")
    async def timing():
        return live.timing()

    @routes.post("/snapshot")
    async def snapshot():
        return await live.snapshot()

    return routes

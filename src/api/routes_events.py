"""
FastAPI Server-Sent Events (SSE) Router.
"""

import asyncio
import queue
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from src.services.event_bus import format_sse_message

router = APIRouter()


@router.get("/events")
async def stream_events(request: Request):
    """Stream privacy-safe real-time safety updates (`dataset_updated`, `report_verified`)."""
    bus = request.app.state.event_bus
    sub_q = bus.subscribe()

    async def event_generator():
        try:
            yield format_sse_message("connected", {"status": "subscribed"})
            while True:
                if await request.is_disconnected():
                    break
                try:
                    evt = sub_q.get_nowait()
                    yield format_sse_message(evt["type"], evt["data"])
                except queue.Empty:
                    yield b": heartbeat\n\n"
                    await asyncio.sleep(1.0)
        finally:
            bus.unsubscribe(sub_q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache, no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

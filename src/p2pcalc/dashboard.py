"""Dashboard API endpoints and SSE event stream for the P2PCalc status UI."""

from __future__ import annotations

import json
import time
from collections import deque
from importlib.resources import files
from typing import Any

import trio
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from .config import TOPIC_PREFIX


# ---------------------------------------------------------------------------
# Event bus — collects events, fans out to SSE subscribers
# ---------------------------------------------------------------------------


class EventBus:
    """In-process pub-sub for dashboard SSE events."""

    def __init__(self, max_history: int = 200):
        self._subscribers: list[trio.MemorySendChannel] = []
        self.history: deque[dict] = deque(maxlen=max_history)
        self._ops_timestamps: deque[float] = deque(maxlen=500)

    def publish(self, event: dict) -> None:
        event.setdefault("ts", time.time())
        self.history.append(event)

        if event.get("type") == "op" and not event.get("lww"):
            self._ops_timestamps.append(event["ts"])

        dead: list[trio.MemorySendChannel] = []
        for ch in self._subscribers:
            try:
                ch.send_nowait(event)
            except (trio.WouldBlock, trio.ClosedResourceError):
                dead.append(ch)
        for ch in dead:
            self._subscribers.remove(ch)

    def subscribe(self) -> tuple[trio.MemorySendChannel, trio.MemoryReceiveChannel]:
        send, recv = trio.open_memory_channel[dict](64)
        self._subscribers.append(send)
        return send, recv

    def ops_per_second(self, window: float = 30.0) -> float:
        now = time.time()
        cutoff = now - window
        count = sum(1 for t in self._ops_timestamps if t > cutoff)
        return round(count / window, 2)


# Singleton — shared across the adapter
event_bus = EventBus()


# ---------------------------------------------------------------------------
# Helper to extract data from the adapter's components
# ---------------------------------------------------------------------------


def _build_status(adapter: Any) -> dict:
    p2p = adapter.p2p
    store = adapter.store
    resolver = adapter.resolver

    try:
        peers_raw = list(p2p.host.get_network().connections.keys())
    except Exception:
        peers_raw = []

    topic = f"{TOPIC_PREFIX}{adapter.sheet_id}"
    try:
        mesh_raw = list(p2p.gossipsub.mesh.get(topic, set()))
    except Exception:
        mesh_raw = []

    peers = [str(pid) for pid in peers_raw]
    mesh = [str(pid) for pid in mesh_raw]

    cells_meta = resolver.get_all_meta()
    cells = [
        {
            "cell_ref": m.cell_ref,
            "peer_id": m.peer_id,
            "timestamp": m.timestamp,
        }
        for m in cells_meta.values()
    ]

    return {
        "peer_id": p2p.peer_id_str,
        "sheet_id": adapter.sheet_id,
        "adapter_port": adapter.adapter_port,
        "libp2p_port": p2p.libp2p_port,
        "mdns_enabled": p2p.mdns_enabled,
        "connected_peers": peers,
        "mesh_peers": mesh,
        "total_ops": store.get_op_count(adapter.sheet_id),
        "ops_per_second": event_bus.ops_per_second(),
        "cells": cells,
    }


# ---------------------------------------------------------------------------
# Starlette endpoint handlers
# ---------------------------------------------------------------------------


async def handle_dashboard_page(request: Request) -> HTMLResponse:
    """Serve the single-page dashboard HTML."""
    html = files("p2pcalc").joinpath("dashboard.html").read_text("utf-8")
    return HTMLResponse(content=html)


async def handle_dashboard_status(request: Request) -> JSONResponse:
    """Return a full status snapshot as JSON."""
    adapter = request.app.state.adapter
    return JSONResponse(_build_status(adapter))


async def handle_dashboard_activity(request: Request) -> JSONResponse:
    """Return recent activity from the event bus history."""
    limit = int(request.query_params.get("limit", "50"))
    events = list(event_bus.history)[-limit:]
    return JSONResponse(events)


async def handle_dashboard_events(request: Request) -> Response:
    """SSE endpoint — streams live events to the dashboard."""

    async def event_generator():
        _send, recv = event_bus.subscribe()
        try:
            # Send initial snapshot
            adapter = request.app.state.adapter
            snapshot = _build_status(adapter)
            yield _sse_format("snapshot", snapshot)

            # Stream events as they arrive
            async for event in recv:
                yield _sse_format(event.get("type", "unknown"), event)
        except trio.ClosedResourceError:
            pass
        finally:
            _send.close()
            await recv.aclose()
            try:
                event_bus._subscribers.remove(_send)
            except ValueError:
                pass

    return _StreamingSSEResponse(event_generator())


def _sse_format(event_type: str, data: dict) -> bytes:
    """Format a dict as an SSE message."""
    payload = json.dumps(data)
    return f"event: {event_type}\ndata: {payload}\n\n".encode("utf-8")


class _StreamingSSEResponse(Response):
    """Starlette-compatible streaming SSE response for trio."""

    def __init__(self, body_gen):
        self.body_gen = body_gen

    async def __call__(self, scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    [b"content-type", b"text/event-stream"],
                    [b"cache-control", b"no-cache"],
                    [b"connection", b"keep-alive"],
                    [b"x-accel-buffering", b"no"],
                ],
            }
        )
        try:
            async for chunk in self.body_gen:
                await send(
                    {
                        "type": "http.response.body",
                        "body": chunk,
                        "more_body": True,
                    }
                )
        finally:
            await send(
                {
                    "type": "http.response.body",
                    "body": b"",
                    "more_body": False,
                }
            )

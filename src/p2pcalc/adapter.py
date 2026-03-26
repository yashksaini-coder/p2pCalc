"""HTTP proxy adapter: intercepts EtherCalc REST, bridges P2P.

Starlette ASGI app served by hypercorn[trio].
"""

from __future__ import annotations

import json
import logging
from collections import OrderedDict

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route, Mount

from .config import DEFAULT_ADAPTER_PORT, DEFAULT_ETHERCALC_PORT, MAX_SEEN_OPS
from .dashboard import (
    event_bus,
    handle_dashboard_events,
    handle_dashboard_page,
    handle_dashboard_status,
    handle_dashboard_activity,
)
from .messages import OperationMessage
from .p2p_node import P2PNode
from .conflict import ConflictResolver
from .persistence import PersistenceStore

logger = logging.getLogger("p2pcalc")


class Adapter:
    """Bridges EtherCalc REST API with the P2P network."""

    def __init__(
        self,
        p2p_node: P2PNode,
        store: PersistenceStore,
        resolver: ConflictResolver,
        sheet_id: str = "default",
        ethercalc_port: int = DEFAULT_ETHERCALC_PORT,
        ethercalc_host: str = "127.0.0.1",
        adapter_port: int = DEFAULT_ADAPTER_PORT,
    ):
        self.p2p = p2p_node
        self.store = store
        self.resolver = resolver
        self.sheet_id = sheet_id
        self.adapter_port = adapter_port
        self.ethercalc_base = f"http://{ethercalc_host}:{ethercalc_port}"
        self._seen_op_ids: OrderedDict[str, None] = OrderedDict()

    def _mark_seen(self, op_id: str) -> None:
        if op_id in self._seen_op_ids:
            return
        self._seen_op_ids[op_id] = None
        while len(self._seen_op_ids) > MAX_SEEN_OPS:
            self._seen_op_ids.popitem(last=False)

    def _is_seen(self, op_id: str) -> bool:
        return op_id in self._seen_op_ids

    async def handle_peer_id(self, request: Request) -> Response:
        """Return this peer's libp2p peer ID (used for Docker peer discovery)."""
        return Response(content=self.p2p.peer_id_str, media_type="text/plain")

    async def handle_post_command(self, request: Request) -> Response:
        """Intercept POST /_/{sheet_id}: forward to EtherCalc + broadcast."""
        sheet_id = request.path_params.get("sheet_id", self.sheet_id)
        body = await request.body()

        # Try to parse as JSON with a "command" field
        command = ""
        try:
            data = json.loads(body)
            command = data.get("command", "")
        except (json.JSONDecodeError, ValueError):
            # Raw body might be the command itself
            command = body.decode("utf-8", errors="replace").strip()

        # Forward to local EtherCalc
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as client:
                ec_resp = await client.post(
                    f"{self.ethercalc_base}/_/{sheet_id}",
                    content=body,
                    headers={
                        "Content-Type": request.headers.get(
                            "content-type", "application/json"
                        )
                    },
                )
        except Exception as e:
            logger.error(f"Failed to forward to EtherCalc: {e}")
            return Response(content=b"EtherCalc unavailable", status_code=502)

        if command:
            op = OperationMessage.create(
                peer_id=self.p2p.peer_id_str,
                sheet_id=sheet_id,
                command=command,
            )
            self._mark_seen(op.op_id)

            # Persist
            self.store.save_op(op)
            if op.cell_ref:
                self.resolver.record(op.cell_ref, op.timestamp, op.peer_id)
                self.store.save_cell_meta(
                    sheet_id, op.cell_ref, op.timestamp, op.peer_id
                )

            # Broadcast to peers
            await self.p2p.publish(sheet_id, op)

            # Dashboard event
            event_bus.publish(
                {
                    "type": "op",
                    "peer_id": op.peer_id,
                    "cell_ref": op.cell_ref,
                    "command": op.command,
                }
            )

        return Response(
            content=ec_resp.content,
            status_code=ec_resp.status_code,
            headers=dict(ec_resp.headers),
        )

    async def handle_proxy(self, request: Request) -> Response:
        """Transparent reverse proxy for all other requests."""
        path = request.url.path
        query = str(request.url.query)
        url = f"{self.ethercalc_base}{path}"
        if query:
            url += f"?{query}"

        body = await request.body()

        # socket.io long-poll requests hold the connection open waiting for
        # events; use a longer read timeout so they don't crash the proxy.
        timeout = httpx.Timeout(10.0, read=120.0)

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                ec_resp = await client.request(
                    method=request.method,
                    url=url,
                    content=body,
                    headers={
                        k: v
                        for k, v in request.headers.items()
                        if k.lower() not in ("host", "transfer-encoding")
                    },
                )
        except httpx.TimeoutException:
            return Response(content=b"EtherCalc timeout", status_code=504)

        return Response(
            content=ec_resp.content,
            status_code=ec_resp.status_code,
            headers=dict(ec_resp.headers),
        )

    async def on_remote_message(self, op: OperationMessage) -> None:
        """Called when a GossipSub message arrives from another peer."""
        if self._is_seen(op.op_id):
            return
        self._mark_seen(op.op_id)

        # Conflict resolution
        if op.cell_ref:
            if not self.resolver.should_apply(op.cell_ref, op.timestamp, op.peer_id):
                logger.debug(f"Rejected op {op.op_id} for {op.cell_ref} (LWW)")
                event_bus.publish(
                    {
                        "type": "op",
                        "peer_id": op.peer_id,
                        "cell_ref": op.cell_ref,
                        "command": op.command,
                        "lww": "rejected",
                    }
                )
                return

        # Apply to local EtherCalc
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as client:
                await client.post(
                    f"{self.ethercalc_base}/_/{op.sheet_id}",
                    json={"command": op.command},
                )
        except Exception as e:
            logger.error(f"Failed to apply remote op to EtherCalc: {e}")
            return

        # Record
        self.store.save_op(op)
        if op.cell_ref:
            self.resolver.record(op.cell_ref, op.timestamp, op.peer_id)
            self.store.save_cell_meta(
                op.sheet_id, op.cell_ref, op.timestamp, op.peer_id
            )

        logger.info(f"Applied remote op: {op.command[:60]}")

        event_bus.publish(
            {
                "type": "op",
                "peer_id": op.peer_id,
                "cell_ref": op.cell_ref,
                "command": op.command,
            }
        )

    def build_app(self) -> Starlette:
        """Build the Starlette ASGI application."""
        routes = [
            Route(
                "/_p2pcalc/peer-id",
                endpoint=self.handle_peer_id,
                methods=["GET"],
            ),
            Route(
                "/_p2pcalc/dashboard",
                endpoint=handle_dashboard_page,
                methods=["GET"],
            ),
            Route(
                "/_p2pcalc/dashboard/status",
                endpoint=handle_dashboard_status,
                methods=["GET"],
            ),
            Route(
                "/_p2pcalc/dashboard/activity",
                endpoint=handle_dashboard_activity,
                methods=["GET"],
            ),
            Route(
                "/_p2pcalc/dashboard/events",
                endpoint=handle_dashboard_events,
                methods=["GET"],
            ),
            Route(
                "/_/{sheet_id:path}",
                endpoint=self.handle_post_command,
                methods=["POST"],
            ),
            Mount("/", app=self._catch_all_app),
        ]
        app = Starlette(routes=routes)
        app.state.adapter = self
        return app

    async def _catch_all_app(self, scope, receive, send):
        """ASGI app that proxies everything else."""
        if scope["type"] != "http":
            return
        request = Request(scope, receive, send)
        response = await self.handle_proxy(request)
        await response(scope, receive, send)

"""py-libp2p host + GossipSub + stream handler for P2PCalc."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable, Awaitable

import trio
from multiaddr import Multiaddr

from libp2p import new_host
from libp2p.crypto.secp256k1 import create_new_key_pair
from libp2p.peer.id import ID
from libp2p.peer.peerinfo import info_from_p2p_addr
from libp2p.pubsub.gossipsub import GossipSub
from libp2p.pubsub.pubsub import Pubsub
from libp2p.tools.async_service.trio_service import background_trio_service

from .config import (
    DEFAULT_LIBP2P_PORT,
    GOSSIPSUB_PROTOCOL_ID,
    GOSSIPSUB_DEGREE,
    GOSSIPSUB_DEGREE_LOW,
    GOSSIPSUB_DEGREE_HIGH,
    GOSSIPSUB_HEARTBEAT_INTERVAL,
    GOSSIPSUB_HEARTBEAT_INITIAL_DELAY,
    GOSSIPSUB_TIME_TO_LIVE,
    GOSSIPSUB_GOSSIP_WINDOW,
    GOSSIPSUB_GOSSIP_HISTORY,
    SYNC_PROTOCOL_ID,
    TOPIC_PREFIX,
)
from .messages import OperationMessage

logger = logging.getLogger("p2pcalc")


def load_or_create_key(data_dir: str, port: int):
    """Load an existing key pair or create a new one."""
    key_file = Path(data_dir) / f"peer_key_{port}.json"
    key_file.parent.mkdir(parents=True, exist_ok=True)

    if key_file.exists():
        try:
            with open(key_file) as f:
                data = json.load(f)
            secret = bytes.fromhex(data["private_key"])
            return create_new_key_pair(secret)
        except Exception as e:
            logger.warning(f"Could not load key: {e}, creating new one")

    key_pair = create_new_key_pair()
    with open(key_file, "w") as f:
        json.dump({"private_key": key_pair.private_key.to_bytes().hex()}, f)
    return key_pair


OnMessageCallback = Callable[[OperationMessage], Awaitable[None]]
OnSyncRequestCallback = Callable[[str], Awaitable[dict]]


class P2PNode:
    """Manages the libp2p host, GossipSub topic, and stream-based sync."""

    def __init__(
        self,
        libp2p_port: int = DEFAULT_LIBP2P_PORT,
        data_dir: str = "./p2pcalc_data",
    ):
        self.libp2p_port = libp2p_port
        self.data_dir = data_dir

        self.host: Any = None
        self.gossipsub: Any = None
        self.pubsub: Any = None
        self.peer_id_str: str = ""
        self.subscriptions: dict[str, Any] = {}

        self._on_message: OnMessageCallback | None = None
        self._on_sync_request: OnSyncRequestCallback | None = None

    def set_on_message(self, cb: OnMessageCallback) -> None:
        self._on_message = cb

    def set_on_sync_request(self, cb: OnSyncRequestCallback) -> None:
        self._on_sync_request = cb

    async def setup(self) -> None:
        """Initialize the libp2p host and GossipSub."""
        key_pair = load_or_create_key(self.data_dir, self.libp2p_port)

        listen_addr = Multiaddr(f"/ip4/0.0.0.0/tcp/{self.libp2p_port}/ws")
        self.host = new_host(key_pair=key_pair, listen_addrs=[listen_addr])
        self.peer_id_str = str(self.host.get_id())

        self.gossipsub = GossipSub(
            protocols=[GOSSIPSUB_PROTOCOL_ID],
            degree=GOSSIPSUB_DEGREE,
            degree_low=GOSSIPSUB_DEGREE_LOW,
            degree_high=GOSSIPSUB_DEGREE_HIGH,
            time_to_live=GOSSIPSUB_TIME_TO_LIVE,
            gossip_window=GOSSIPSUB_GOSSIP_WINDOW,
            gossip_history=GOSSIPSUB_GOSSIP_HISTORY,
            heartbeat_initial_delay=GOSSIPSUB_HEARTBEAT_INITIAL_DELAY,
            heartbeat_interval=GOSSIPSUB_HEARTBEAT_INTERVAL,
        )

        self.pubsub = Pubsub(
            self.host,
            self.gossipsub,
            strict_signing=False,
        )

        self.host.set_stream_handler(SYNC_PROTOCOL_ID, self._handle_sync_stream)

    async def subscribe(self, sheet_id: str) -> None:
        """Subscribe to the GossipSub topic for a sheet."""
        topic = f"{TOPIC_PREFIX}{sheet_id}"
        subscription = await self.pubsub.subscribe(topic)
        self.subscriptions[sheet_id] = subscription

    async def publish(self, sheet_id: str, op: OperationMessage) -> None:
        """Publish an OperationMessage to the sheet's topic."""
        topic = f"{TOPIC_PREFIX}{sheet_id}"
        await self.pubsub.publish(topic, op.serialize())

    async def connect_to_peer(self, multiaddr_str: str) -> ID:
        """Connect to a peer by multiaddr string."""
        info = info_from_p2p_addr(Multiaddr(multiaddr_str))
        await self.host.connect(info)
        logger.info(f"Connected to peer: {info.peer_id}")
        return info.peer_id

    async def request_sync(self, peer_id: ID, sheet_id: str) -> dict | None:
        """Request state sync from a remote peer via stream protocol."""
        try:
            stream = await self.host.new_stream(peer_id, [SYNC_PROTOCOL_ID])
            request = json.dumps(
                {
                    "type": "STATE_REQUEST",
                    "sheet_id": sheet_id,
                }
            )
            await stream.write(request.encode("utf-8"))

            data = await stream.read(10 * 1024 * 1024)  # 10MB max
            await stream.close()

            if data:
                return json.loads(data.decode("utf-8"))
        except Exception as e:
            logger.error(f"Sync request failed: {e}")
        return None

    async def _handle_sync_stream(self, stream) -> None:
        """Respond to a sync request with snapshot + recent ops."""
        try:
            data = await stream.read(4096)
            if not data:
                await stream.close()
                return

            msg = json.loads(data.decode("utf-8"))
            if msg.get("type") == "STATE_REQUEST" and self._on_sync_request:
                sheet_id = msg.get("sheet_id", "default")
                response = await self._on_sync_request(sheet_id)
                await stream.write(json.dumps(response).encode("utf-8"))

            await stream.close()
        except Exception as e:
            logger.error(f"Sync stream error: {e}")

    async def handle_pubsub_messages(self, sheet_id: str) -> None:
        """Process incoming GossipSub messages for a sheet (runs forever)."""
        subscription = self.subscriptions.get(sheet_id)
        if not subscription:
            return

        while True:
            try:
                msg = await subscription.get()
                sender = msg.from_id
                sender_str = (
                    str(ID(sender)) if isinstance(sender, bytes) else str(sender)
                )
                if sender_str == self.peer_id_str:
                    continue

                op = OperationMessage.deserialize(msg.data)
                if self._on_message:
                    await self._on_message(op)

            except Exception as e:
                logger.error(f"PubSub message error: {e}")

    async def run_in_nursery(
        self,
        nursery: trio.Nursery,
        connect_addr: str | None = None,
        sheet_id: str = "default",
        on_ready: Callable[[ID | None], Awaitable[None]] | None = None,
    ) -> None:
        """Start host+pubsub with proper async context nesting, then run forever."""
        listen_addr = Multiaddr(f"/ip4/0.0.0.0/tcp/{self.libp2p_port}/ws")

        async with self.host.run(listen_addrs=[listen_addr]):
            async with background_trio_service(self.pubsub):
                await self.subscribe(sheet_id)

                host_addr = (
                    f"/ip4/127.0.0.1/tcp/{self.libp2p_port}/ws/p2p/{self.host.get_id()}"
                )
                print()
                print("=" * 60)
                print("  P2PCalc — Decentralized Spreadsheet Collaboration")
                print("=" * 60)
                print(f"  Sheet    : {sheet_id}")
                print(f"  Peer ID  : {self.host.get_id()}")
                print(f"  libp2p   : ws://0.0.0.0:{self.libp2p_port}")
                print(f"  Connect  : {host_addr}")
                print("=" * 60)
                print()

                peer_id_for_sync = None
                if connect_addr:
                    try:
                        peer_id_for_sync = await self.connect_to_peer(connect_addr)
                        print(f"Connected to peer: {peer_id_for_sync}")
                        await trio.sleep(1)
                    except Exception as e:
                        print(f"Connection failed: {e}")

                nursery.start_soon(self.handle_pubsub_messages, sheet_id)

                if on_ready:
                    await on_ready(peer_id_for_sync)

                # Keep running until nursery is cancelled
                await trio.sleep_forever()

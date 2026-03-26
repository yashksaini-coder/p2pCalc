"""py-libp2p host + GossipSub + stream handler for P2PCalc."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Awaitable

import trio
from multiaddr import Multiaddr

from libp2p import new_host
from libp2p.crypto.secp256k1 import create_new_key_pair
from libp2p.discovery.events.peerDiscovery import peerDiscovery
from libp2p.discovery.mdns.mdns import MDNSDiscovery
from libp2p.kad_dht.kad_dht import KadDHT, DHTMode
from libp2p.peer.id import ID
from libp2p.peer.peerinfo import PeerInfo, info_from_p2p_addr
from libp2p.pubsub.gossipsub import GossipSub
from libp2p.pubsub.pubsub import Pubsub
from libp2p.tools.async_service.trio_service import background_trio_service

from .config import (
    DEFAULT_LIBP2P_PORT,
    DHT_ENABLED_DEFAULT,
    GOSSIPSUB_PROTOCOL_ID,
    GOSSIPSUB_DEGREE,
    GOSSIPSUB_DEGREE_LOW,
    GOSSIPSUB_DEGREE_HIGH,
    GOSSIPSUB_HEARTBEAT_INTERVAL,
    GOSSIPSUB_HEARTBEAT_INITIAL_DELAY,
    GOSSIPSUB_TIME_TO_LIVE,
    GOSSIPSUB_GOSSIP_WINDOW,
    GOSSIPSUB_GOSSIP_HISTORY,
    MDNS_ENABLED_DEFAULT,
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
    fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"private_key": key_pair.private_key.to_bytes().hex()}, f)
    return key_pair


OnMessageCallback = Callable[[OperationMessage], Awaitable[None]]
OnSyncRequestCallback = Callable[[str], Awaitable[dict]]
OnSyncApplyCallback = Callable[[dict], Awaitable[None]]


class P2PNode:
    """Manages the libp2p host, GossipSub topic, and stream-based sync."""

    def __init__(
        self,
        libp2p_port: int = DEFAULT_LIBP2P_PORT,
        data_dir: str = "./p2pcalc_data",
        mdns_enabled: bool = MDNS_ENABLED_DEFAULT,
        dht_enabled: bool = DHT_ENABLED_DEFAULT,
        bootstrap_peers: list[str] | None = None,
    ):
        self.libp2p_port = libp2p_port
        self.data_dir = data_dir
        self.mdns_enabled = mdns_enabled
        self.dht_enabled = dht_enabled
        self.bootstrap_peers = bootstrap_peers or []

        self.host: Any = None
        self.gossipsub: Any = None
        self.pubsub: Any = None
        self.kad_dht: KadDHT | None = None
        self.peer_id_str: str = ""
        self.subscriptions: dict[str, Any] = {}

        self._on_message: OnMessageCallback | None = None
        self._on_sync_request: OnSyncRequestCallback | None = None
        self._on_sync_apply: OnSyncApplyCallback | None = None

        # mDNS state
        self._mdns: MDNSDiscovery | None = None
        self._mdns_send: trio.MemorySendChannel[PeerInfo] | None = None
        self._mdns_recv: trio.MemoryReceiveChannel[PeerInfo] | None = None

    def set_on_message(self, cb: OnMessageCallback) -> None:
        self._on_message = cb

    def set_on_sync_request(self, cb: OnSyncRequestCallback) -> None:
        self._on_sync_request = cb

    def set_on_sync_apply(self, cb: OnSyncApplyCallback) -> None:
        self._on_sync_apply = cb

    async def setup(self) -> None:
        """Initialize the libp2p host and GossipSub."""
        key_pair = load_or_create_key(self.data_dir, self.libp2p_port)

        self.host = new_host(key_pair=key_pair)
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

        if self.dht_enabled:
            self.kad_dht = KadDHT(
                self.host,
                mode=DHTMode.SERVER,
                enable_random_walk=True,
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
        stream = None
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

            if data:
                return json.loads(data.decode("utf-8"))
        except Exception as e:
            logger.error(f"Sync request failed: {e}")
        finally:
            if stream:
                await stream.close()
        return None

    async def _handle_sync_stream(self, stream) -> None:
        """Respond to a sync request with snapshot + recent ops."""
        try:
            data = await stream.read(4096)
            if not data:
                return

            msg = json.loads(data.decode("utf-8"))
            if msg.get("type") == "STATE_REQUEST" and self._on_sync_request:
                sheet_id = msg.get("sheet_id", "default")
                response = await self._on_sync_request(sheet_id)
                await stream.write(json.dumps(response).encode("utf-8"))
        except Exception as e:
            logger.error(f"Sync stream error: {e}")
        finally:
            await stream.close()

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

            except trio.ClosedResourceError:
                break
            except Exception as e:
                logger.error(f"PubSub message error: {e}")

    def _start_mdns(self, trio_token: trio.lowlevel.TrioToken) -> None:
        """Initialize and start mDNS discovery."""
        send, recv = trio.open_memory_channel[PeerInfo](16)
        self._mdns_send = send
        self._mdns_recv = recv

        self._mdns = MDNSDiscovery(self.host.get_network(), self.libp2p_port)

        def _on_discovered(peer_info: PeerInfo) -> None:
            """Called from zeroconf thread — bridge into trio."""
            try:
                trio.from_thread.run_sync(
                    self._mdns_send.send_nowait,  # type: ignore[union-attr]
                    peer_info,
                    trio_token=trio_token,
                )
            except (trio.WouldBlock, trio.ClosedResourceError):
                pass

        peerDiscovery.register_peer_discovered_handler(_on_discovered)
        self._mdns.start()
        logger.info("mDNS discovery started")

    def _stop_mdns(self) -> None:
        """Stop mDNS discovery and clean up."""
        if self._mdns:
            self._mdns.stop()
            self._mdns = None
            logger.info("mDNS discovery stopped")
        if self._mdns_send:
            self._mdns_send.close()

    async def _mdns_consumer(self, sheet_id: str) -> None:
        """Consume mDNS discovery events and auto-connect to peers."""
        assert self._mdns_recv is not None
        async for peer_info in self._mdns_recv:
            await self._handle_discovered_peer(peer_info, sheet_id)

    async def _handle_discovered_peer(self, peer_info: PeerInfo, sheet_id: str) -> None:
        """Auto-connect to a discovered peer and trigger state sync."""
        if str(peer_info.peer_id) == self.peer_id_str:
            return  # skip self

        if peer_info.peer_id in self.host.get_network().connections:
            return  # already connected

        # The mDNS listener builds /ip4/.../tcp/... addrs but we use /ws.
        # Transform addrs to append /ws so the connection uses WebSocket.
        ws_addrs = [addr.encapsulate(Multiaddr("/ws")) for addr in peer_info.addrs]
        ws_peer_info = PeerInfo(peer_id=peer_info.peer_id, addrs=ws_addrs)

        try:
            self.host.get_peerstore().add_addrs(
                ws_peer_info.peer_id, ws_peer_info.addrs, 10
            )
            await self.host.connect(ws_peer_info)
            logger.info(f"mDNS: auto-connected to {peer_info.peer_id}")

            # Trigger state sync with new peer
            response = await self.request_sync(peer_info.peer_id, sheet_id)
            if response and self._on_sync_apply:
                await self._on_sync_apply(response)
                logger.info(f"mDNS: synced state from {peer_info.peer_id}")
        except Exception as e:
            logger.debug(f"mDNS: could not connect to {peer_info.peer_id}: {e}")

    async def _run_dht_context(self, nursery, sheet_id, connect_addr, on_ready):
        """Inner logic shared by DHT and non-DHT paths."""
        await self.subscribe(sheet_id)

        mdns_status = "disabled"
        if self.mdns_enabled:
            try:
                token = trio.lowlevel.current_trio_token()
                self._start_mdns(token)
                nursery.start_soon(self._mdns_consumer, sheet_id)
                mdns_status = "enabled (LAN auto-discovery)"
            except Exception as e:
                logger.warning(f"mDNS failed to start: {e}")
                mdns_status = f"failed ({e})"

        dht_status = "disabled"
        if self.dht_enabled and self.kad_dht:
            dht_status = "enabled (Kademlia)"

        host_addr = f"/ip4/127.0.0.1/tcp/{self.libp2p_port}/ws/p2p/{self.host.get_id()}"
        print()
        print("=" * 60)
        print("  P2PCalc — Decentralized Spreadsheet Collaboration")
        print("=" * 60)
        print(f"  Sheet    : {sheet_id}")
        print(f"  Peer ID  : {self.host.get_id()}")
        print(f"  libp2p   : ws://0.0.0.0:{self.libp2p_port}")
        print(f"  mDNS     : {mdns_status}")
        print(f"  DHT      : {dht_status}")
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

        # Connect to bootstrap peers for DHT seeding
        for bp_addr in self.bootstrap_peers:
            try:
                bp_id = await self.connect_to_peer(bp_addr)
                if self.kad_dht:
                    await self.kad_dht.add_peer(bp_id)
                logger.info(f"DHT: bootstrapped from {bp_id}")
            except Exception as e:
                logger.warning(f"DHT: bootstrap failed for {bp_addr}: {e}")

        # Advertise this peer in the DHT
        if self.kad_dht:
            try:
                await self.kad_dht.provide(f"p2pcalc/{sheet_id}")
                logger.info(f"DHT: advertised on p2pcalc/{sheet_id}")
            except Exception as e:
                logger.debug(f"DHT: provide failed: {e}")

            # Discover peers via DHT
            nursery.start_soon(self._dht_discovery_loop, sheet_id)

        nursery.start_soon(self.handle_pubsub_messages, sheet_id)

        if on_ready:
            await on_ready(peer_id_for_sync)

        try:
            await trio.sleep_forever()
        finally:
            self._stop_mdns()

    async def _dht_discovery_loop(self, sheet_id: str) -> None:
        """Periodically discover peers via DHT and auto-connect."""
        while True:
            await trio.sleep(30)
            if not self.kad_dht:
                return
            try:
                providers = await self.kad_dht.find_providers(
                    f"p2pcalc/{sheet_id}", count=10
                )
                for peer_info in providers:
                    if str(peer_info.peer_id) == self.peer_id_str:
                        continue
                    if peer_info.peer_id in self.host.get_network().connections:
                        continue
                    try:
                        await self.host.connect(peer_info)
                        logger.info(f"DHT: connected to {peer_info.peer_id}")
                        response = await self.request_sync(peer_info.peer_id, sheet_id)
                        if response and self._on_sync_apply:
                            await self._on_sync_apply(response)
                    except Exception as e:
                        logger.debug(f"DHT: connect failed {peer_info.peer_id}: {e}")
            except Exception as e:
                logger.debug(f"DHT: discovery round failed: {e}")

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
            async with background_trio_service(self.gossipsub):
                async with background_trio_service(self.pubsub):
                    if self.kad_dht:
                        async with background_trio_service(self.kad_dht):
                            await self._run_dht_context(
                                nursery, sheet_id, connect_addr, on_ready
                            )
                    else:
                        await self._run_dht_context(
                            nursery, sheet_id, connect_addr, on_ready
                        )

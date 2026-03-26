"""Entry point for P2PCalc: argparse, trio.run, wires everything together."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import trio
from hypercorn.config import Config as HypercornConfig
from hypercorn.trio import serve

from .config import (
    DEFAULT_ADAPTER_PORT,
    DEFAULT_ETHERCALC_PORT,
    DEFAULT_LIBP2P_PORT,
    DEFAULT_SHEET_ID,
    DATA_DIR,
)
from .p2p_node import P2PNode
from .adapter import Adapter
from .conflict import ConflictResolver
from .persistence import PersistenceStore
from .state_sync import build_sync_response, apply_sync_response


def parse_args():
    parser = argparse.ArgumentParser(
        description="P2PCalc — Decentralized Spreadsheet Collaboration"
    )
    parser.add_argument(
        "--libp2p-port",
        type=int,
        default=DEFAULT_LIBP2P_PORT,
        help=f"libp2p listen port (default: {DEFAULT_LIBP2P_PORT})",
    )
    parser.add_argument(
        "--adapter-port",
        type=int,
        default=DEFAULT_ADAPTER_PORT,
        help=f"HTTP adapter port (default: {DEFAULT_ADAPTER_PORT})",
    )
    parser.add_argument(
        "--ethercalc-port",
        type=int,
        default=DEFAULT_ETHERCALC_PORT,
        help=f"EtherCalc port (default: {DEFAULT_ETHERCALC_PORT})",
    )
    parser.add_argument(
        "--sheet",
        type=str,
        default=DEFAULT_SHEET_ID,
        help=f"Sheet ID (default: {DEFAULT_SHEET_ID})",
    )
    parser.add_argument(
        "--data-dir",
        type=str,
        default=DATA_DIR,
        help=f"Data directory (default: {DATA_DIR})",
    )
    parser.add_argument(
        "--ethercalc-host",
        type=str,
        default=None,
        help="EtherCalc hostname (default: $ETHERCALC_HOST or 127.0.0.1)",
    )
    parser.add_argument(
        "--connect",
        type=str,
        default=None,
        help="Multiaddr of a peer to connect to on startup",
    )
    parser.add_argument(
        "--no-mdns",
        action="store_true",
        default=False,
        help="Disable mDNS peer discovery (enabled by default)",
    )
    parser.add_argument(
        "--dht",
        action="store_true",
        default=False,
        help="Enable Kademlia DHT for WAN peer discovery",
    )
    parser.add_argument(
        "--bootstrap",
        type=str,
        action="append",
        default=[],
        help="Bootstrap peer multiaddr for DHT (repeatable)",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level (default: INFO)",
    )
    return parser.parse_args()


async def run(args) -> None:
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )

    data_dir = args.data_dir
    sheet_id = args.sheet
    ethercalc_host = args.ethercalc_host or os.environ.get(
        "ETHERCALC_HOST", "127.0.0.1"
    )
    ethercalc_base = f"http://{ethercalc_host}:{args.ethercalc_port}"

    # Initialize components
    store = PersistenceStore(Path(data_dir) / "p2pcalc.db")
    resolver = ConflictResolver()

    # Load cell metadata from DB
    cell_rows = store.load_cell_meta(sheet_id)
    resolver.load_from_rows(cell_rows)

    p2p = P2PNode(
        libp2p_port=args.libp2p_port,
        data_dir=data_dir,
        mdns_enabled=not args.no_mdns,
        dht_enabled=args.dht,
        bootstrap_peers=args.bootstrap,
    )
    await p2p.setup()

    adapter = Adapter(
        p2p_node=p2p,
        store=store,
        resolver=resolver,
        sheet_id=sheet_id,
        ethercalc_port=args.ethercalc_port,
        ethercalc_host=ethercalc_host,
    )

    # Wire callbacks
    p2p.set_on_message(adapter.on_remote_message)

    async def handle_sync_request(req_sheet_id: str) -> dict:
        return await build_sync_response(req_sheet_id, ethercalc_base, store)

    p2p.set_on_sync_request(handle_sync_request)

    async def handle_sync_apply(response: dict) -> None:
        await apply_sync_response(response, ethercalc_base, store, resolver)

    p2p.set_on_sync_apply(handle_sync_apply)

    # Build Starlette app
    app = adapter.build_app()

    # Hypercorn config
    hc_config = HypercornConfig()
    hc_config.bind = [f"0.0.0.0:{args.adapter_port}"]
    hc_config.accesslog = None  # quiet

    async def on_p2p_ready(peer_id_for_sync):
        # If we connected to a peer, request sync
        if peer_id_for_sync:
            response = await p2p.request_sync(peer_id_for_sync, sheet_id)
            if response:
                await apply_sync_response(response, ethercalc_base, store, resolver)
                print("State synced from peer")

        # Start HTTP adapter
        print(f"  Adapter  : http://0.0.0.0:{args.adapter_port}")
        print(
            f"  Point your browser to: http://localhost:{args.adapter_port}/{sheet_id}"
        )
        print()

        nursery.start_soon(serve, app, hc_config)

        # CLI loop (only if running with a TTY)
        if sys.stdin.isatty():
            nursery.start_soon(
                _cli_loop, nursery, p2p, store, resolver, sheet_id, ethercalc_base
            )

    try:
        async with trio.open_nursery() as nursery:
            nursery.start_soon(
                p2p.run_in_nursery,
                nursery,
                args.connect,
                sheet_id,
                on_p2p_ready,
            )
    finally:
        store.close()


async def _cli_loop(
    nursery: trio.Nursery,
    p2p: P2PNode,
    store: PersistenceStore,
    resolver: ConflictResolver,
    sheet_id: str,
    ethercalc_base: str = "http://127.0.0.1:8000",
) -> None:
    """Handle CLI commands from stdin."""
    while True:
        try:
            user_input = await trio.to_thread.run_sync(input)
            cmd = user_input.strip().lower()

            if cmd == "/quit":
                print("Shutting down...")
                nursery.cancel_scope.cancel()
                break
            elif cmd == "/status":
                peers = list(p2p.host.get_network().connections.keys())
                mesh = list(p2p.gossipsub.mesh.get(f"/p2pcalc/sheet/{sheet_id}", set()))
                print()
                print(f"  Peer ID  : {p2p.host.get_id()}")
                print(f"  Sheet    : {sheet_id}")
                print(f"  Peers    : {len(peers)} connected")
                print(f"  Mesh     : {len(mesh)} in topic mesh")
                print(f"  Ops      : {store.get_op_count(sheet_id)} stored")
                print()
            elif cmd == "/peers":
                peers = list(p2p.host.get_network().connections.keys())
                print(f"\nConnected peers: {len(peers)}")
                for p in peers:
                    print(f"  - {p}")
                print()
            elif cmd.startswith("/connect "):
                addr = user_input.strip().split(" ", 1)[1]
                try:
                    peer_id = await p2p.connect_to_peer(addr)
                    print(f"Connected to: {peer_id}")
                    response = await p2p.request_sync(peer_id, sheet_id)
                    if response:
                        await apply_sync_response(
                            response, ethercalc_base, store, resolver
                        )
                        print("State synced from peer")
                except Exception as e:
                    print(f"Connection failed: {e}")
            elif user_input.strip():
                print("Commands: /status /peers /connect <addr> /quit")

        except (KeyboardInterrupt, EOFError):
            nursery.cancel_scope.cancel()
            break


def main():
    args = parse_args()
    trio.run(run, args)


if __name__ == "__main__":
    main()

<p align="center">
  <h1 align="center">P2PCalc</h1>
</p>

<p align="center">
  <em>Decentralized spreadsheet collaboration powered by py-libp2p GossipSub</em>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License"></a>
  <a href="https://www.python.org"><img src="https://img.shields.io/badge/python-3.10+-3776AB.svg?logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="https://github.com/libp2p/py-libp2p"><img src="https://img.shields.io/badge/libp2p-py--libp2p-blue.svg" alt="py-libp2p"></a>
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg" alt="PRs Welcome"></a>
</p>

---

## Why P2PCalc?

EtherCalc is a great collaborative spreadsheet — but it depends on a central server for WebSocket sync. **P2PCalc replaces that with peer-to-peer GossipSub**, so every peer is equal and there's no single point of failure.

- **Fully decentralized** — no central server, every peer syncs directly via GossipSub pub-sub
- **Zero UI changes** — the EtherCalc/SocialCalc browser interface stays untouched
- **Conflict-safe** — Last-Write-Wins resolution with deterministic per-cell tiebreaks
- **Late-join friendly** — new peers catch up automatically via stream-based state sync
- **Offline-resilient** — SQLite persistence lets peers disconnect and rejoin seamlessly

---

## Tech Stack

<p align="center">
  <a href="https://skillicons.dev">
    <img src="https://skillicons.dev/icons?i=py,sqlite,linux,git,github,vscode&theme=dark&perline=6" alt="Tech Stack Icons" />
  </a>
</p>

| Component | Technology | Role |
|---|---|---|
| **P2P Networking** | [py-libp2p](https://github.com/libp2p/py-libp2p) | GossipSub pub-sub mesh for operation broadcast |
| **Async Runtime** | [Trio](https://trio.readthedocs.io/) | Structured concurrency (required by py-libp2p) |
| **HTTP Proxy** | [Starlette](https://www.starlette.io/) + [Hypercorn](https://github.com/pgjones/hypercorn) | ASGI adapter layer between browser and EtherCalc |
| **HTTP Client** | [httpx](https://www.python-httpx.org/) | Async requests to local EtherCalc REST API |
| **Persistence** | SQLite (WAL mode) | Snapshots, operation log, per-cell conflict metadata |
| **Spreadsheet UI** | [EtherCalc](https://github.com/audreyt/ethercalc) | Unmodified browser-based spreadsheet |

---

## Architecture

<img src="assets/architecture.png" alt="Architecture Diagram">

For a detailed breakdown of every port, process, protocol, data flow, and persistence layer, see the [Architecture Guide](docs/Architecture.md).

---

## Ports

P2PCalc uses three ports per peer:

| Port | Service | Description |
|---|---|---|
| `8000` | EtherCalc | Spreadsheet engine (stores and renders cells) |
| `8001` | Adapter (HTTP) | Proxy your browser talks to; intercepts edits and broadcasts them to peers |
| `9000` | libp2p (WebSocket) | P2P mesh network where peers discover each other and exchange operations via GossipSub |

> [!NOTE]
> Your browser only connects to the **Adapter** port. EtherCalc and libp2p ports are used internally.

---

## Quick Start

There are three ways to run P2PCalc, from simplest to most flexible:

### Option 1: One-command local demo (recommended)

Starts 2 peers, connects them, and opens both sheets in your browser:

```bash
git clone https://github.com/yashksaini-coder/p2pcalc.git
cd p2pcalc
uv sync
./demo.sh
```

This script will:
1. Build the EtherCalc Docker image (cached after first run)
2. Start two EtherCalc containers (ports `8000` and `8010`)
3. Start Peer 1 (adapter `8001`, libp2p `9000`)
4. Auto-discover Peer 1's ID and start Peer 2 (adapter `8011`, libp2p `9010`) connected to it
5. Open both sheets in your browser

```
Real-time collab (same EtherCalc, socket.io):
  Adapter:  http://localhost:8001/my-sheet
  Raw EC:   http://localhost:8000/my-sheet

P2P sync (separate EtherCalc, synced via libp2p):
  Peer 2:   http://localhost:8011/my-sheet
```

Press `Ctrl+C` to stop everything.

> [!NOTE]
> Requires [Docker](https://docs.docker.com/get-docker/) (for EtherCalc), Python 3.10+, and [uv](https://docs.astral.sh/uv/).

---

### Option 2: Docker Compose

Run everything inside Docker — no Python or uv needed on the host.

**Single peer:**

```bash
docker compose up --build -d
# → http://localhost:8001/demo-sheet
```

**3-peer demo:**

```bash
docker compose --profile demo up --build -d
# → Peer 1: http://localhost:8001/demo-sheet
# → Peer 2: http://localhost:8011/demo-sheet
# → Peer 3: http://localhost:8021/demo-sheet
```

**Stop:**

```bash
docker compose --profile demo down -v
```

> [!NOTE]
> Requires [Docker](https://docs.docker.com/get-docker/) and Docker Compose v2.

---

### Option 3: Manual setup (full control)

Run each component yourself for maximum flexibility.

**Prerequisites:** Python 3.10+, [uv](https://docs.astral.sh/uv/), Docker (for EtherCalc)

#### 1. Install dependencies

```bash
git clone https://github.com/yashksaini-coder/p2pcalc.git
cd p2pcalc
uv sync
```

#### 2. Start EtherCalc

```bash
# Build the image (only needed once)
docker build -f ethercalc.Dockerfile -t ethercalc .

# Run it
docker run --rm -p 8000:8000 ethercalc
```

<details>
<summary>Alternative: run EtherCalc via npm (no Docker)</summary>

```bash
# Option A: npx (no install needed)
npx ethercalc --host 0.0.0.0 --port 8000

# Option B: global install
npm install -g ethercalc
ethercalc --host 0.0.0.0 --port 8000
```

Requires Node.js installed.
</details>

#### 3. Start P2PCalc (in a new terminal)

```bash
uv run p2pcalc
```

Or with custom options:

```bash
uv run p2pcalc \
  --adapter-port 8001 \
  --ethercalc-port 8000 \
  --libp2p-port 9000 \
  --sheet my-sheet
```

#### 4. Open in browser

```
http://localhost:8001/my-sheet
```

On startup, P2PCalc prints a **Connect** multiaddr — copy it to connect other peers:

```
Connect  : /ip4/127.0.0.1/tcp/9000/ws/p2p/16Uiu2HAm...
```

---

## Connecting Peers Manually

To connect two peers running on the same machine:

```bash
# Terminal 1 — Start EtherCalc for Peer A
docker run --rm -p 8000:8000 --name ec-a ethercalc

# Terminal 2 — Start Peer A
uv run p2pcalc --adapter-port 8001 --ethercalc-port 8000 --libp2p-port 9000 --sheet demo
# Note the Connect address: /ip4/127.0.0.1/tcp/9000/ws/p2p/<PEER_A_ID>

# Terminal 3 — Start EtherCalc for Peer B
docker run --rm -p 8010:8000 --name ec-b ethercalc

# Terminal 4 — Start Peer B, connecting to Peer A
uv run p2pcalc --adapter-port 8011 --ethercalc-port 8010 --libp2p-port 9010 --sheet demo \
  --connect /ip4/127.0.0.1/tcp/9000/ws/p2p/<PEER_A_ID>
```

Edit a cell at `http://localhost:8001/demo` — it appears at `http://localhost:8011/demo`.

---

## CLI Options

```
uv run p2pcalc [OPTIONS]
```

| Option | Default | Description |
|---|---|---|
| `--adapter-port` | `8001` | HTTP adapter port (what your browser connects to) |
| `--ethercalc-port` | `8000` | EtherCalc port |
| `--ethercalc-host` | `127.0.0.1` | EtherCalc hostname (or set `ETHERCALC_HOST` env var) |
| `--libp2p-port` | `9000` | libp2p WebSocket listen port |
| `--sheet` | `default` | Sheet ID |
| `--data-dir` | `./p2pcalc_data` | Data directory for keys and SQLite DB |
| `--connect` | — | Multiaddr of a peer to connect to on startup |
| `--no-mdns` | — | Disable mDNS LAN auto-discovery |
| `--dht` | — | Enable Kademlia DHT for WAN peer discovery |
| `--bootstrap` | — | Bootstrap peer multiaddr for DHT (repeatable) |
| `--log-level` | `INFO` | Log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |

## CLI Commands

Once running, type these in the peer's terminal:

| Command | Description |
|---|---|
| `/status` | Show peer ID, connections, mesh size, op count |
| `/peers` | List connected libp2p peers |
| `/connect <multiaddr>` | Connect to another peer at runtime |
| `/quit` | Shut down gracefully |

---

## mDNS Peer Discovery

P2PCalc automatically discovers other peers on the local network using mDNS (multicast DNS). When two peers are on the same LAN with the same sheet ID, they find and connect to each other without needing `--connect`.

```bash
# Terminal 1 — just start, no --connect needed
uv run p2pcalc --sheet demo

# Terminal 2 — auto-discovers Terminal 1 via mDNS
uv run p2pcalc --adapter-port 8011 --ethercalc-port 8010 --libp2p-port 9010 --sheet demo
```

The banner shows mDNS status:

```
  mDNS     : enabled (LAN auto-discovery)
```

To disable: `--no-mdns`

---

## DHT Peer Discovery (WAN)

For peers across the internet (not on the same LAN), enable Kademlia DHT with `--dht`. Peers advertise themselves on the DHT and periodically discover others sharing the same sheet.

```bash
# Peer A — acts as bootstrap node
uv run p2pcalc --dht --sheet demo

# Peer B — on another machine, bootstrap from Peer A
uv run p2pcalc --dht --sheet demo \
  --bootstrap /ip4/<PEER_A_IP>/tcp/9000/ws/p2p/<PEER_A_ID>
```

DHT uses the standard libp2p Kademlia protocol with random walk for routing table refresh. It works alongside mDNS — LAN peers are found instantly via mDNS, while WAN peers are discovered through the DHT.

---

## Offline-Reconnect

Peers persist all operations in SQLite. When a peer disconnects and later reconnects (via `--connect` or mDNS), state syncs automatically:

Start two peers with `./demo.sh`, disconnect one (Ctrl+C its process), edit on the other, then restart — state syncs automatically on reconnect.

---

## Benchmarks

Measure P2P propagation latency vs direct EtherCalc:

```bash
# Start 2-peer demo first
./demo.sh

# In another terminal
uv run python benchmarks/bench_latency.py
uv run python benchmarks/bench_sync.py
```

See [`benchmarks/README.md`](benchmarks/README.md) for details.

---

## How It Works

1. **Local edit** — Browser sends `POST /_/{sheet_id}` → Adapter intercepts → forwards to EtherCalc + broadcasts `OperationMessage` via GossipSub
2. **Remote edit** — GossipSub delivers message → Adapter checks dedup cache → runs LWW conflict resolution → `POST`s winning command to local EtherCalc
3. **Late join** — New peer opens a `/p2pcalc/sync/1.0.0` stream → existing peer responds with full EtherCalc snapshot + last 200 ops → new peer applies snapshot via `PUT`, replays ops in timestamp order
4. **Conflict resolution** — Each cell tracks `(timestamp, peer_id)`. Higher timestamp wins; on ties, lexicographically larger peer_id wins. Structural ops (insertrow, deletecolumn) always apply.

---

## Development

```bash
uv run ruff check src/ tests/                        # Lint
uv run ruff format src/ tests/                        # Auto-format
uv run ruff format --check src/ tests/                # Check formatting (CI)
uv run mypy src/p2pcalc/ --ignore-missing-imports     # Type-check
uv run pytest tests/ -x -q                            # Run tests
```

Or use Make shortcuts:

```bash
make lint        # Lint
make fmt         # Auto-format
make typecheck   # Type-check
make test        # Run tests
make ci          # All checks (lint + fmt-check + typecheck + test)
make clean       # Remove caches and data dirs
```

> [!TIP]
> Run `make ci` before opening a pull request to catch all issues locally.

---

## Contributing

Contributions are welcome! Please read the [Contributing Guide](CONTRIBUTING.md) before submitting a PR.

Looking for a place to start? Check issues labeled [`good first issue`](https://github.com/yashksaini-coder/p2pcalc/labels/good%20first%20issue) or [`help wanted`](https://github.com/yashksaini-coder/p2pcalc/labels/help%20wanted).

---

## Acknowledgments

- [py-libp2p](https://github.com/libp2p/py-libp2p) — Python implementation of the libp2p networking stack
- [EtherCalc](https://github.com/audreyt/ethercalc) — Web-based collaborative spreadsheet
- **NSUT x SEETA x AIC** — Project organization
- Mentors: [@seetadev](https://github.com/seetadev), [@johannamoran](https://github.com/johannamoran), [@aspiringsecurity](https://github.com/aspiringsecurity), [@yashksaini-coder](https://github.com/yashksaini-coder), [@prithagupta](https://github.com/prithagupta), [@acul71](https://github.com/acul71)

---

## License

Distributed under the MIT License. See [`LICENSE`](LICENSE) for details.

---

<p align="center">
  <a href="https://github.com/yashksaini-coder/p2pcalc/issues">Report Bug</a> ·
  <a href="https://github.com/yashksaini-coder/p2pcalc/issues">Request Feature</a>
</p>

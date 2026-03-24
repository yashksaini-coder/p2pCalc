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

<p align="center">
  <a href="#quick-start">Quick Start</a> ·
  <a href="#how-it-works">How It Works</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="https://github.com/yashksaini-coder/p2pcalc/issues">Report Bug</a>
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

---

## Quick Start

### Option A: Docker (recommended)

The fastest way — Docker handles EtherCalc for you:

```bash
git clone https://github.com/yashksaini-coder/p2pcalc.git
cd p2pcalc

# Start a single peer (EtherCalc + adapter)
make up
# → http://localhost:8001/default

# Or start a full 3-peer demo
make up
# → Peer 1: http://localhost:8001/demo-sheet
# → Peer 2: http://localhost:8011/demo-sheet
# → Peer 3: http://localhost:8021/demo-sheet
```

> [!NOTE]
> Requires [Docker](https://docs.docker.com/get-docker/) and Docker Compose.

### Option B: Local development

<details>
<summary><strong>Manual setup (Python + EtherCalc)</strong></summary>

**Prerequisites:** Python 3.10+, [uv](https://docs.astral.sh/uv/), Node.js

#### 1. Install

```bash
git clone https://github.com/yashksaini-coder/p2pcalc.git
cd p2pcalc
uv sync
```

#### 2. Start EtherCalc

```bash
# Option 1: npx (no install needed)
npx ethercalc

# Option 2: global install
npm install -g ethercalc
ethercalc

# → http://localhost:8000
```

#### 3. Start P2PCalc

```bash
make run
# or with custom ports:
uv run python main.py \
  --libp2p-port 9000 \
  --adapter-port 8001 \
  --ethercalc-port 8000 \
  --sheet demo-sheet
```

#### 4. Open in Browser

```
http://localhost:8001/demo-sheet
```

</details>

> [!NOTE]
> On startup, P2PCalc prints a `Connect` multiaddr — copy it to connect other peers.

---

## Connect Two Peers

```bash
# Terminal 1 — Peer A
uv run python main.py --libp2p-port 9000 --adapter-port 8001 --ethercalc-port 8000
# Note the Connect address: /ip4/127.0.0.1/tcp/9000/ws/p2p/<PEER_A_ID>

# Terminal 2 — Peer B
uv run python main.py --libp2p-port 9010 --adapter-port 8011 --ethercalc-port 8010 \
  --connect /ip4/127.0.0.1/tcp/9000/ws/p2p/<PEER_A_ID>
```

Edit a cell in Peer A's browser — it appears in Peer B's browser.

<details>
<summary><strong>Run a 3-peer demo (Docker)</strong></summary>

```bash
make up-demo
# → Peer 1: http://localhost:8001/demo-sheet
# → Peer 2: http://localhost:8011/demo-sheet
# → Peer 3: http://localhost:8021/demo-sheet
```

</details>

---

## CLI Commands

Once running, type these in the peer's terminal:

| Command | Description |
|---|---|
| `/status` | Show peer ID, connections, mesh size, op count |
| `/peers` | List connected libp2p peers |
| `/connect <multiaddr>` | Connect to another peer |
| `/quit` | Shut down gracefully |

---

## How It Works

1. **Local edit** — Browser sends `POST /_/{sheet_id}` → Adapter intercepts → forwards to EtherCalc + broadcasts `OperationMessage` via GossipSub
2. **Remote edit** — GossipSub delivers message → Adapter checks dedup cache → runs LWW conflict resolution → `POST`s winning command to local EtherCalc
3. **Late join** — New peer opens a `/p2pcalc/sync/1.0.0` stream → existing peer responds with full EtherCalc snapshot + last 200 ops → new peer applies snapshot via `PUT`, replays ops in timestamp order
4. **Conflict resolution** — Each cell tracks `(timestamp, peer_id)`. Higher timestamp wins; on ties, lexicographically larger peer_id wins. Structural ops (insertrow, deletecolumn) always apply.

---

## Project Structure

```
p2pcalc/
├── src/p2pcalc/           # Source package
│   ├── config.py          #   Constants, ports, GossipSub params
│   ├── messages.py        #   OperationMessage + JSON serialization
│   ├── p2p_node.py        #   py-libp2p host + GossipSub + stream handler
│   ├── adapter.py         #   Starlette HTTP proxy: REST ↔ P2P bridge
│   ├── conflict.py        #   LWW conflict resolution
│   ├── persistence.py     #   SQLite store (snapshots, op_log, cell_meta)
│   ├── state_sync.py      #   Late-joiner sync via stream protocol
│   └── main.py            #   Entry point: argparse, trio.run
├── tests/                 # Unit tests
│   ├── test_messages.py
│   ├── test_conflict.py
│   └── test_persistence.py
├── assets/                # Images (architecture diagram)
├── docker-compose.yml     # Single peer + 3-peer demo (profiles)
├── Dockerfile
├── pyproject.toml
└── Makefile
```

---

## Development

```bash
make test        # Run test suite
make lint        # Check code with ruff
make fmt         # Auto-format with ruff
make typecheck   # Type-check with mypy
make ci          # Run all checks (lint + fmt-check + typecheck + test)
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

# P2PCalc Architecture

This document describes every process, port, protocol, and data flow in P2PCalc.

---

## High-Level Overview

P2PCalc turns EtherCalc (a centralized collaborative spreadsheet) into a **fully decentralized** system. Each peer runs three co-operating services:

![Peer Overview](../assets/peer-overview.png)

**Summary:**
- **Browser** talks only to the **Adapter** (`:8001`) via HTTP
- **Adapter** proxies reads/writes to **EtherCalc** (`:8000`) and broadcasts edits to the P2P mesh
- **libp2p** (`:9000/ws`) handles GossipSub pub-sub and stream-based state sync
- **mDNS** (`224.0.0.251:5353`) auto-discovers peers on the LAN
- **SQLite** persists ops, snapshots, and conflict metadata for offline resilience

---

## Ports & Processes

Each P2PCalc peer uses **three configurable ports** plus one system-level multicast group:

### Port Table (single peer, defaults)

| Port | Process | Protocol | CLI Flag | What It Does |
|------|---------|----------|----------|--------------|
| `8000` | **EtherCalc** | HTTP + WebSocket | `--ethercalc-port` | Spreadsheet engine. Stores cells, renders the SocialCalc browser UI. Runs as a Docker container (or via npm), **not** started by P2PCalc itself. |
| `8001` | **Adapter** (Hypercorn/Starlette) | HTTP | `--adapter-port` | Reverse proxy between your browser and EtherCalc. Intercepts cell edits, applies conflict resolution, persists ops to SQLite, and broadcasts them to the P2P mesh via GossipSub. |
| `9000` | **libp2p host** | WebSocket (`/tcp/9000/ws`) | `--libp2p-port` | P2P mesh networking. Runs two sub-protocols: GossipSub for real-time edit broadcast, and the sync stream for full state transfer on join/reconnect. |
| `5353` | **mDNS** (zeroconf) | UDP multicast | `--no-mdns` to disable | LAN peer auto-discovery. Joins the standard mDNS multicast group (`224.0.0.251:5353`) and broadcasts/listens for `_p2p._udp.local.` service records. This is **not** a port P2PCalc opens — it is a system-level multicast group managed by zeroconf. |

### 2-Peer Demo Ports (`run-local-demo.sh`)

| Peer | EtherCalc | Adapter | libp2p |
|------|-----------|---------|--------|
| **Peer A** | `:8000` | `:8001` | `:9000` |
| **Peer B** | `:8010` | `:8011` | `:9010` |

### Offline-Reconnect Demo Ports (`demo-offline-reconnect.sh`)

Uses a separate range to avoid conflicts with the main demo:

| Peer | EtherCalc | Adapter | libp2p |
|------|-----------|---------|--------|
| **Peer A** | `:8100` | `:8101` | `:9100` |
| **Peer B** | `:8110` | `:8111` | `:9110` |

---

## Process Details

### 1. EtherCalc (`:8000`)

**Source:** External Docker image (`ethercalc.Dockerfile`)
**Role:** Spreadsheet storage and rendering engine

EtherCalc provides:
- A REST API for reading/writing cell data (`GET/PUT/POST /_/{sheet_id}`)
- A WebSocket endpoint for the SocialCalc live browser UI
- An in-memory cell model with persistence via Redis (inside the container)

Your browser **never talks to EtherCalc directly**. All traffic goes through the Adapter. EtherCalc is effectively a local data store that the Adapter reads from and writes to.

**Key API endpoints consumed by P2PCalc:**

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/_/{sheet_id}` | Fetch full sheet snapshot (SocialCalc format) |
| `PUT` | `/_/{sheet_id}` | Replace entire sheet (used during state sync) |
| `POST` | `/_/{sheet_id}` | Execute a SocialCalc command (e.g., `set A1 value n 42`) |
| `GET` | `/_/{sheet_id}/cells/{cell}` | Read a single cell's value |

---

### 2. Adapter (`:8001`)

**Source:** `src/p2pcalc/adapter.py` — Starlette ASGI app served by Hypercorn (Trio worker)
**Role:** HTTP proxy + P2P bridge

The Adapter is the **central coordinator** within each peer. It sits between the browser and EtherCalc, intercepting every edit to inject P2P behavior.

**Request routing:**

| Route | Method | Handler | Action |
|-------|--------|---------|--------|
| `/_p2pcalc/peer-id` | `GET` | `handle_peer_id` | Returns the libp2p Peer ID as plain text (used by scripts for auto-connect) |
| `/_/{sheet_id}` | `POST` | `handle_post_command` | **The core path.** Forwards the command to EtherCalc, creates an `OperationMessage`, runs LWW conflict resolution, saves to SQLite, and publishes to GossipSub. |
| Everything else | `*` | `handle_proxy` | Transparent reverse proxy to EtherCalc (serves the UI, static assets, WebSocket upgrade, etc.) |

**On receiving a remote GossipSub message** (`on_remote_message`):
1. Dedup check (LRU of last 10,000 `op_id`s)
2. LWW conflict resolution against local cell metadata
3. If accepted: POST the command to local EtherCalc, persist to SQLite, update conflict metadata

---

### 3. libp2p Host (`:9000`)

**Source:** `src/p2pcalc/p2p_node.py` — py-libp2p host with WebSocket transport
**Role:** P2P mesh networking

The libp2p host manages all peer-to-peer communication. It listens on a **WebSocket** transport (`/ip4/0.0.0.0/tcp/9000/ws`) and runs two sub-protocols:

#### 3a. GossipSub (`/meshsub/1.1.0`)

**Purpose:** Real-time broadcast of individual cell edits

- Topic pattern: `/p2pcalc/sheet/{sheet_id}`
- Each peer subscribes to the topic for its sheet
- When the Adapter intercepts a local edit, it publishes an `OperationMessage` to the topic
- When a remote message arrives, the Adapter's `on_remote_message` callback processes it
- GossipSub maintains a mesh of `D=6` peers (low=4, high=8) with 1s heartbeat

**GossipSub parameters** (from `config.py`):

| Parameter | Value | Meaning |
|-----------|-------|---------|
| `degree` | 6 | Target mesh size |
| `degree_low` | 4 | Minimum mesh peers before grafting |
| `degree_high` | 8 | Maximum mesh peers before pruning |
| `heartbeat_interval` | 1s | Mesh maintenance frequency |
| `time_to_live` | 60 | Message hop limit |
| `gossip_window` | 3 | Heartbeat ticks to gossip about |
| `gossip_history` | 5 | Heartbeat ticks to keep message IDs |

#### 3b. Sync Stream (`/p2pcalc/sync/1.0.0`)

**Purpose:** Full state transfer for late-joining or reconnecting peers

This is a request/response stream protocol:

1. **Requester** opens a stream to a peer, sends `{"type": "STATE_REQUEST", "sheet_id": "..."}`
2. **Responder** replies with a `STATE_RESPONSE`:
   - `snapshot`: Full SocialCalc sheet data (fetched from local EtherCalc via `GET /_/{sheet_id}`)
   - `op_log_tail`: Last 200 operations from SQLite
3. **Requester** applies the response:
   - `PUT`s the snapshot to its local EtherCalc (replaces entire sheet)
   - Replays `op_log_tail` in timestamp order, skipping ops already in local SQLite

**When sync is triggered:**
- On startup with `--connect` (connects to peer, then requests sync)
- Via the `/connect` CLI command at runtime
- Automatically when mDNS discovers a new peer

---

### 4. mDNS Discovery (multicast `224.0.0.251:5353`)

**Source:** py-libp2p's `libp2p.discovery.mdns` module (uses the `zeroconf` library)
**Role:** Automatic LAN peer discovery

mDNS lets peers on the same local network find each other without `--connect`. When enabled (default), each peer:

1. **Broadcasts** a `_p2p._udp.local.` service record containing its Peer ID and port
2. **Listens** for other peers' service records
3. **On discovery**: auto-connects and triggers state sync

**Thread bridging:** zeroconf runs its listener callbacks in a background thread, not in Trio's event loop. P2PCalc bridges this via a `trio.MemoryChannel`:
- The zeroconf callback uses `trio.from_thread.run_sync()` to push `PeerInfo` into the channel
- A Trio task consumes from the channel and performs the async connect + sync

**WebSocket address fix:** The mDNS listener in py-libp2p constructs TCP-only multiaddrs (`/ip4/.../tcp/...`), but P2PCalc listens on WebSocket. The discovery handler appends `/ws` to each discovered address before connecting:

```
Discovered:  /ip4/192.168.1.5/tcp/9000       (from mDNS)
Transformed: /ip4/192.168.1.5/tcp/9000/ws    (what we actually connect to)
```

---

## Data Flow

### Local Edit (user types in browser)

![Local Edit Flow](../assets/local-edit-flow.png)

**Steps:**
1. Browser sends `POST /_/{sheet} {"command": "set A1 value n 42"}` to the Adapter
2. Adapter forwards the POST to local EtherCalc
3. EtherCalc returns 200 OK
4. Adapter creates an `OperationMessage`, runs LWW check, saves to SQLite
5. Adapter publishes the message to GossipSub topic `/p2pcalc/sheet/{sheet_id}`
6. Browser receives 200 OK

### Remote Edit (arrives via GossipSub)

![Remote Edit Flow](../assets/remote-edit-flow.png)

**Steps:**
1. Remote peer publishes a GossipSub message
2. Local libp2p delivers it to the Adapter's `on_remote_message` callback
3. Adapter checks dedup (LRU of 10k op IDs) and runs LWW conflict resolution
4. If accepted: POST the command to local EtherCalc
5. Save op to SQLite, update cell metadata

### Late Join / Reconnect (state sync)

![State Sync Flow](../assets/state-sync-flow.png)

**Steps:**
1. New peer opens a `/p2pcalc/sync/1.0.0` stream to the existing peer
2. Sends `STATE_REQUEST` with sheet ID
3. Existing peer fetches snapshot from its local EtherCalc + last 200 ops from SQLite
4. Returns `STATE_RESPONSE` with `{snapshot, op_log_tail}`
5. New peer PUTs the snapshot to its own local EtherCalc
6. Replays op_log_tail in timestamp order, skipping ops already in local SQLite

Triggered by: `--connect` at startup, `/connect` at runtime, or mDNS auto-discovery.

### mDNS Auto-Discovery

![mDNS Discovery Flow](../assets/mdns-discovery-flow.png)

**Steps:**
1. Peer A broadcasts a `_p2p._udp.local.` service record with its Peer ID and port
2. LAN multicast delivers it to Peer B's zeroconf listener
3. Peer B's zeroconf callback fires in a background thread; it pushes `PeerInfo` through a `trio.MemoryChannel` to bridge into Trio
4. The Trio consumer appends `/ws` to the discovered TCP multiaddrs
5. Peer B opens a WebSocket connection to Peer A
6. Peer B requests and applies state sync
7. Both peers are now in sync and subscribed to the same GossipSub topic

---

## Persistence Layer

**Source:** `src/p2pcalc/persistence.py` — SQLite in WAL mode
**File:** `{data_dir}/p2pcalc.db` (default: `./p2pcalc_data/p2pcalc.db`)

### Tables

#### `snapshots`
| Column | Type | Purpose |
|--------|------|---------|
| `sheet_id` | TEXT (PK) | Sheet identifier |
| `data` | TEXT | Full SocialCalc snapshot |
| `timestamp` | REAL | When the snapshot was saved |

Stores the most recent full sheet state received during sync. One row per sheet.

#### `op_log`
| Column | Type | Purpose |
|--------|------|---------|
| `op_id` | TEXT (PK) | UUID, globally unique per operation |
| `sheet_id` | TEXT | Which sheet this op belongs to |
| `peer_id` | TEXT | libp2p Peer ID of the originator |
| `timestamp` | REAL | Unix timestamp (float, sub-ms precision) |
| `command` | TEXT | SocialCalc command string (e.g., `set A1 value n 42`) |
| `cell_ref` | TEXT | Extracted cell reference (e.g., `A1`), empty for structural ops |

Indexed by `(sheet_id, timestamp)` for efficient recent-ops queries. Used to build sync responses (last 200 ops) and for dedup on sync receive.

#### `cell_meta`
| Column | Type | Purpose |
|--------|------|---------|
| `sheet_id` | TEXT | Sheet identifier |
| `cell_ref` | TEXT | Cell reference (e.g., `A1`) |
| `timestamp` | REAL | Timestamp of last accepted write |
| `peer_id` | TEXT | Peer ID of last accepted write |

Primary key: `(sheet_id, cell_ref)`. Loaded into the in-memory `ConflictResolver` on startup so LWW decisions persist across restarts.

---

## Conflict Resolution

**Source:** `src/p2pcalc/conflict.py`
**Strategy:** Last-Write-Wins (LWW) with deterministic tiebreaking

For each cell, the system tracks `(timestamp, peer_id)`. When an incoming operation arrives:

1. If no prior metadata for this cell: **accept**
2. If `incoming_timestamp > existing_timestamp`: **accept**
3. If `incoming_timestamp == existing_timestamp`: lexicographically larger `peer_id` wins
4. Otherwise: **reject**

Structural operations (e.g., `insertrow`, `deletecolumn`) have no `cell_ref` and always apply.

This ensures **all peers converge to the same state** regardless of message arrival order, because the resolution rule is deterministic and commutative.

---

## Message Format

**Source:** `src/p2pcalc/messages.py`

Every cell edit is wrapped in an `OperationMessage`:

```json
{
  "op_id": "550e8400-e29b-41d4-a716-446655440000",
  "peer_id": "16Uiu2HAm...",
  "timestamp": 1711468800.123,
  "sheet_id": "my-sheet",
  "command": "set A1 value n 42",
  "cell_ref": "A1",
  "msg_type": "OPERATION"
}
```

| Field | Source | Purpose |
|-------|--------|---------|
| `op_id` | UUID4 | Global dedup key |
| `peer_id` | libp2p Peer ID | Identifies originator, used in LWW tiebreak |
| `timestamp` | `time.time()` | Unix seconds (float), used for LWW ordering |
| `sheet_id` | CLI `--sheet` flag | Scopes the operation to a sheet/topic |
| `command` | SocialCalc command | The actual edit (e.g., `set A1 value n 42`) |
| `cell_ref` | Extracted from command | Used for per-cell conflict resolution |
| `msg_type` | Always `"OPERATION"` | Distinguishes from sync messages |

Serialized as UTF-8 JSON for GossipSub transport.

---

## Module Map

```
src/p2pcalc/
├── main.py          Entry point: argparse, trio.run, wires everything together
├── config.py        All constants: ports, GossipSub params, protocol IDs
├── p2p_node.py      libp2p host + GossipSub + sync stream + mDNS integration
├── adapter.py       Starlette HTTP proxy: browser <-> EtherCalc <-> P2P bridge
├── messages.py      OperationMessage dataclass + JSON serialization
├── conflict.py      LWW conflict resolver (per-cell timestamp + peer_id)
├── persistence.py   SQLite storage: snapshots, op_log, cell_meta
└── state_sync.py    Build and apply STATE_RESPONSE (snapshot + op_log_tail)
```

---

## Startup Sequence

When you run `uv run p2pcalc --sheet my-sheet`:

1. **Parse CLI args** (`main.py:parse_args`)
2. **Open SQLite** and create tables if needed (`PersistenceStore.__init__`)
3. **Load cell metadata** from `cell_meta` table into in-memory `ConflictResolver`
4. **Create libp2p host** with secp256k1 key pair (loaded from disk or generated)
5. **Create GossipSub** router and Pubsub service
6. **Register sync stream handler** (`/p2pcalc/sync/1.0.0`)
7. **Create Adapter** (Starlette app) and wire callbacks
8. **Start host** (opens WebSocket listener on `:9000`)
9. **Start Pubsub** (begins GossipSub heartbeat)
10. **Subscribe** to GossipSub topic `/p2pcalc/sheet/my-sheet`
11. **Start mDNS** (if enabled): broadcast service, begin listening for peers
12. **Connect to peer** (if `--connect` provided): connect + request state sync
13. **Start Hypercorn** HTTP server on `:8001`
14. **Start CLI loop** (if running with a TTY)
15. **Run forever** until Ctrl+C or `/quit`

---

## Benchmarks

Two benchmark scripts measure P2P performance against centralized EtherCalc:

| Script | What It Measures |
|--------|-----------------|
| `benchmarks/bench_latency.py` | Per-edit propagation time (Peer A adapter POST -> Peer B EtherCalc has the value). Also measures direct EtherCalc POST as baseline. Reports p50/p95/p99/min/max/ops-sec. |
| `benchmarks/bench_sync.py` | Full state sync time vs operation count (100, 500, 1000 ops). Pre-populates Peer A, then measures how long until Peer B has all values. |

See [`benchmarks/README.md`](../benchmarks/README.md) for usage.

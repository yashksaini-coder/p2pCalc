# P2PCalc Benchmarks

Measure P2P propagation latency and state sync performance against centralized EtherCalc.

## Prerequisites

Start the 2-peer demo (needs Docker for EtherCalc):

```bash
./scripts/run-local-demo.sh
```

This starts:
- **Peer A**: adapter `:8001`, EtherCalc `:8000`, libp2p `:9000`
- **Peer B**: adapter `:8011`, EtherCalc `:8010`, libp2p `:9010`

## Latency Benchmark

Measures per-edit propagation time from Peer A to Peer B, compared to direct EtherCalc POST baseline.

```bash
uv run python benchmarks/bench_latency.py          # 50 ops (default)
uv run python benchmarks/bench_latency.py --ops 100
```

Reports: min, p50, p95, p99, max, avg, ops/sec for both P2P and baseline.

## State Sync Benchmark

Pre-populates Peer A with N operations, then measures how long Peer B takes to receive them all via state sync.

```bash
uv run python benchmarks/bench_sync.py                       # 100, 500, 1000 ops
uv run python benchmarks/bench_sync.py --counts 50,200,500
```

Reports: sync time vs operation count.

## Expected Results

On localhost (same-machine demo):

| Metric | Baseline (direct) | P2P propagation |
|---|---|---|
| p50 latency | ~5-15 ms | ~50-200 ms |
| p95 latency | ~10-25 ms | ~100-500 ms |
| ops/sec | ~50-100 | ~10-30 |

P2P overhead comes from GossipSub broadcast + proxy forwarding. Actual numbers depend on hardware and EtherCalc responsiveness.

## Results

Both benchmarks automatically save JSON results to `results/` in the project root:

- `results/latency_<timestamp>.json` — per-op raw latencies + summary stats
- `results/propagation_<timestamp>.json` — propagation times per op count

The `results/` directory is gitignored.

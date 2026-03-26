"""Benchmark: P2P propagation latency vs direct EtherCalc baseline.

Prerequisites:
    Start the 2-peer demo first:  ./scripts/run-local-demo.sh

Usage:
    uv run python benchmarks/bench_latency.py [--ops 50]
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import trio

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"

# Default endpoints matching run-local-demo.sh
PEER_A_ADAPTER = "http://127.0.0.1:8001"
PEER_B_ETHERCALC = "http://127.0.0.1:8010"
PEER_A_ETHERCALC = "http://127.0.0.1:8000"

SHEET = "my-sheet"
POLL_INTERVAL = 0.01  # 10ms
POLL_TIMEOUT = 10.0  # seconds


def compute_stats(results_ms: list[float]) -> dict:
    """Compute latency statistics from a list of ms values."""
    if not results_ms:
        return {}
    results_ms.sort()
    n = len(results_ms)
    total_sec = sum(results_ms) / 1000
    return {
        "count": n,
        "min_ms": round(min(results_ms), 2),
        "p50_ms": round(results_ms[min(n // 2, n - 1)], 2),
        "p95_ms": round(results_ms[min(int(n * 0.95), n - 1)], 2),
        "p99_ms": round(results_ms[min(int(n * 0.99), n - 1)], 2),
        "max_ms": round(max(results_ms), 2),
        "avg_ms": round(statistics.mean(results_ms), 2),
        "ops_sec": round(n / total_sec if total_sec > 0 else 0, 2),
        "raw_ms": [round(v, 2) for v in results_ms],
    }


def report(label: str, results_ms: list[float]) -> None:
    """Print latency statistics."""
    stats = compute_stats(results_ms)
    if not stats:
        print(f"  {label}: no results")
        return

    print(f"\n  {label} ({stats['count']} ops)")
    print(f"  {'─' * 40}")
    print(f"  min    : {stats['min_ms']:8.1f} ms")
    print(f"  p50    : {stats['p50_ms']:8.1f} ms")
    print(f"  p95    : {stats['p95_ms']:8.1f} ms")
    print(f"  p99    : {stats['p99_ms']:8.1f} ms")
    print(f"  max    : {stats['max_ms']:8.1f} ms")
    print(f"  avg    : {stats['avg_ms']:8.1f} ms")
    print(f"  ops/sec: {stats['ops_sec']:8.1f}")


async def measure_propagation(
    peer_a_url: str,
    peer_b_ethercalc: str,
    sheet_id: str,
    n_ops: int,
) -> list[float]:
    """POST to peer A's adapter, poll peer B's EtherCalc until value appears."""
    results: list[float] = []
    async with httpx.AsyncClient(timeout=30) as client:
        for i in range(n_ops):
            cell = f"A{i + 1}"
            value = 1000 + i
            cmd = f"set {cell} value n {value}"

            t0 = time.monotonic()
            await client.post(f"{peer_a_url}/_/{sheet_id}", json={"command": cmd})

            # Poll peer B for the value
            t1 = None
            deadline = t0 + POLL_TIMEOUT
            while time.monotonic() < deadline:
                resp = await client.get(f"{peer_b_ethercalc}/_/{sheet_id}/cells/{cell}")
                if resp.status_code == 200:
                    data = resp.text
                    if str(value) in data:
                        t1 = time.monotonic()
                        break
                await trio.sleep(POLL_INTERVAL)
            else:
                print(f"  TIMEOUT waiting for {cell}={value} on peer B")
                continue

            results.append((t1 - t0) * 1000)

            if (i + 1) % 10 == 0:
                print(f"  propagation: {i + 1}/{n_ops} done")

    return results


async def measure_baseline(
    ethercalc_url: str,
    sheet_id: str,
    n_ops: int,
) -> list[float]:
    """POST directly to EtherCalc (no P2P), measure round-trip."""
    results: list[float] = []
    async with httpx.AsyncClient(timeout=30) as client:
        for i in range(n_ops):
            cmd = f"set B{i + 1} value n {2000 + i}"

            t0 = time.monotonic()
            await client.post(f"{ethercalc_url}/_/{sheet_id}", json={"command": cmd})
            t1 = time.monotonic()
            results.append((t1 - t0) * 1000)

            if (i + 1) % 10 == 0:
                print(f"  baseline: {i + 1}/{n_ops} done")

    return results


async def main(n_ops: int) -> None:
    print("=" * 50)
    print("  P2PCalc Latency Benchmark")
    print("=" * 50)

    # Verify endpoints are reachable
    async with httpx.AsyncClient(timeout=5) as client:
        for label, url in [
            ("Peer A adapter", PEER_A_ADAPTER),
            ("Peer A EtherCalc", PEER_A_ETHERCALC),
            ("Peer B EtherCalc", PEER_B_ETHERCALC),
        ]:
            try:
                resp = await client.get(url)
                print(f"  {label}: OK ({resp.status_code})")
            except Exception as e:
                print(f"  {label}: UNREACHABLE ({e})")
                print("\n  Start the demo first: ./scripts/run-local-demo.sh")
                return

    print(f"\n  Running {n_ops} ops per test...\n")

    # Baseline: direct EtherCalc
    print("  [1/2] Baseline (direct EtherCalc POST)...")
    baseline = await measure_baseline(PEER_A_ETHERCALC, SHEET, n_ops)

    # P2P propagation
    print("  [2/2] P2P propagation (Peer A → Peer B)...")
    propagation = await measure_propagation(
        PEER_A_ADAPTER, PEER_B_ETHERCALC, SHEET, n_ops
    )

    print("\n" + "=" * 50)
    print("  Results")
    print("=" * 50)
    report("Baseline (direct EtherCalc)", baseline)
    report("P2P propagation (A → B)", propagation)

    overhead = None
    if baseline and propagation:
        overhead = round(statistics.mean(propagation) - statistics.mean(baseline), 2)
        print(f"\n  P2P overhead: {overhead:+.1f} ms (avg)")

    print()

    # Save results to file
    save_results(baseline, propagation, overhead, n_ops)


def save_results(
    baseline: list[float],
    propagation: list[float],
    overhead: float | None,
    n_ops: int,
) -> None:
    """Save benchmark results as JSON to results/ directory."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = RESULTS_DIR / f"latency_{ts}.json"

    data = {
        "benchmark": "latency",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ops_requested": n_ops,
        "baseline": compute_stats(baseline),
        "propagation": compute_stats(propagation),
        "overhead_ms": overhead,
    }

    out_path.write_text(json.dumps(data, indent=2) + "\n")
    print(f"  Results saved to: {out_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="P2PCalc latency benchmark")
    parser.add_argument(
        "--ops", type=int, default=50, help="Number of ops (default: 50)"
    )
    args = parser.parse_args()
    trio.run(main, args.ops)

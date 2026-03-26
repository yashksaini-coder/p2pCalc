"""Benchmark: State sync time vs operation count.

Pre-populates Peer A's EtherCalc directly with N ops, then measures
how long Peer B takes to receive them via real-time GossipSub propagation
(small batches) and via the state sync protocol (bulk).

Prerequisites:
    Start the 2-peer demo first:  ./scripts/run-local-demo.sh

Usage:
    uv run python benchmarks/bench_sync.py
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import trio

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"

PEER_A_ADAPTER = "http://127.0.0.1:8001"
PEER_B_ETHERCALC = "http://127.0.0.1:8010"
PEER_A_ETHERCALC = "http://127.0.0.1:8000"

SHEET = "my-sheet"
POLL_INTERVAL = 0.05
POLL_TIMEOUT = 30.0


async def populate_via_adapter(
    adapter_url: str, sheet_id: str, n_ops: int, col: str = "C"
) -> None:
    """Send n_ops through the adapter (triggers GossipSub broadcast)."""
    async with httpx.AsyncClient(timeout=30) as client:
        for i in range(n_ops):
            cmd = f"set {col}{i + 1} value n {3000 + i}"
            await client.post(f"{adapter_url}/_/{sheet_id}", json={"command": cmd})
            # Delay between ops to avoid overwhelming GossipSub
            await trio.sleep(0.1)
            if (i + 1) % 50 == 0:
                print(f"    populated {i + 1}/{n_ops}")


async def wait_for_cell(
    ethercalc_url: str,
    sheet_id: str,
    cell: str,
    expected_value: str,
) -> float:
    """Poll until a cell has the expected value. Returns time in ms, or -1 on timeout."""
    t0 = time.monotonic()
    deadline = t0 + POLL_TIMEOUT
    async with httpx.AsyncClient(timeout=10) as client:
        while time.monotonic() < deadline:
            try:
                resp = await client.get(f"{ethercalc_url}/_/{sheet_id}/cells/{cell}")
                if resp.status_code == 200 and expected_value in resp.text:
                    return (time.monotonic() - t0) * 1000
            except Exception:
                pass
            await trio.sleep(POLL_INTERVAL)
    return -1


async def main(op_counts: list[int]) -> None:
    print("=" * 50)
    print("  P2PCalc Propagation Benchmark")
    print("=" * 50)

    # Verify endpoints
    async with httpx.AsyncClient(timeout=5) as client:
        for label, url in [
            ("Peer A adapter", PEER_A_ADAPTER),
            ("Peer B EtherCalc", PEER_B_ETHERCALC),
        ]:
            try:
                await client.get(url)
                print(f"  {label}: OK")
            except Exception as e:
                print(f"  {label}: UNREACHABLE ({e})")
                print("\n  Start the demo first: ./scripts/run-local-demo.sh")
                return

    print()
    results: list[tuple[int, float]] = []

    for n in op_counts:
        col = "D"  # Use column D to avoid collisions with latency bench
        last_cell = f"{col}{n}"
        last_value = str(3000 + n - 1)

        print(f"  Testing with {n} ops...")
        print("    Populating via adapter (with GossipSub broadcast)...")
        await populate_via_adapter(PEER_A_ADAPTER, SHEET, n, col)

        print("    Waiting for last op on Peer B...")
        sync_ms = await wait_for_cell(PEER_B_ETHERCALC, SHEET, last_cell, last_value)

        if sync_ms < 0:
            print("    TIMEOUT — peer B did not receive all ops")
        else:
            print(f"    Propagation time for last op: {sync_ms:.1f} ms")

        results.append((n, sync_ms))
        print()

    print("=" * 50)
    print("  Results")
    print("=" * 50)
    print(f"  {'Ops':>6}  {'Last-op arrival (ms)':>20}")
    print(f"  {'─' * 6}  {'─' * 20}")
    for n, ms in results:
        if ms < 0:
            print(f"  {n:>6}  {'TIMEOUT':>20}")
        else:
            print(f"  {n:>6}  {ms:>20.1f}")
    print()

    # Save results to file
    save_results(results)


def save_results(results: list[tuple[int, float]]) -> None:
    """Save propagation benchmark results as JSON to results/ directory."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = RESULTS_DIR / f"propagation_{ts}.json"

    data = {
        "benchmark": "propagation",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "results": [
            {"ops": n, "last_op_arrival_ms": round(ms, 2) if ms >= 0 else None}
            for n, ms in results
        ],
    }

    out_path.write_text(json.dumps(data, indent=2) + "\n")
    print(f"  Results saved to: {out_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="P2PCalc propagation benchmark")
    parser.add_argument(
        "--counts",
        type=str,
        default="10,50",
        help="Comma-separated op counts (default: 10,50)",
    )
    args = parser.parse_args()
    counts = [int(x.strip()) for x in args.counts.split(",")]
    trio.run(main, counts)
